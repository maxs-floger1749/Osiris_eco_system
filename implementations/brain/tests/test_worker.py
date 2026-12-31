"""Worker pool: real concurrency, lease recovery, clean shutdown."""
from __future__ import annotations

import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

import support  # noqa: E402
from implementations.brain.agents import TaskAgent  # noqa: E402
from implementations.brain.worker import PoolReport, WorkerPool  # noqa: E402


class SlowAgent(TaskAgent):
    """Deterministic agent that records how many tasks ran at the same time."""

    kinds = frozenset({"slow"})

    def __init__(self, delay: float = 0.15) -> None:
        self.delay = delay
        self.lock = threading.Lock()
        self.running = 0
        self.peak = 0
        self.ran: list[str] = []

    def run(self, task, context):
        with self.lock:
            self.running += 1
            self.peak = max(self.peak, self.running)
        try:
            time.sleep(self.delay)
            with self.lock:
                self.ran.append(task["task_id"])
            return {
                "output": (f"Задача {task['task_id']} выполнена параллельным "
                           f"воркером в тесте пула; результат детерминирован."),
                "evidence": [{"kind": "note", "task_id": task["task_id"],
                              "detail": "slow agent completed the task"}],
            }
        finally:
            with self.lock:
                self.running -= 1


class PoolTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.tmp.name) / "pool.db"
        self.brain = support.make_brain(self.db, max_parallel=1)
        self.brain.ensure_project("alpha", "Alpha")

    def tearDown(self):
        self.tmp.cleanup()

    def _enqueue(self, count: int, kind: str = "status_report",
                 project: str = "alpha") -> list[str]:
        ids = []
        for index in range(count):
            task_id = f"{kind}-{index}"
            self.brain.store.add_task(project, task_id, kind, f"T{index}",
                                      {"goal": "drain the queue"})
            ids.append(task_id)
        return ids

    def test_pool_drains_the_queue_and_stops(self):
        ids = self._enqueue(5)
        pool = WorkerPool(self.brain.dispatcher, "alpha", workers=2,
                          idle_sleep=0.0)
        report = pool.run_until_idle()
        self.assertIsInstance(report, PoolReport)
        self.assertEqual(report.completed, len(ids), report.to_dict())
        self.assertEqual(report.stop_reason, "no_ready_tasks")
        for task_id in ids:
            self.assertEqual(self.brain.store.get_task("alpha", task_id)["status"],
                             "completed")

    def test_tasks_really_run_in_parallel(self):
        self.brain.registry.register(SlowAgent(delay=0.2))
        self._enqueue(4, kind="slow")
        pool = WorkerPool(self.brain.dispatcher, "alpha", workers=4,
                          idle_sleep=0.0)
        started = time.monotonic()
        report = pool.run_until_idle()
        elapsed = time.monotonic() - started
        agent = self.brain.registry.get("slow")
        self.assertEqual(report.completed, 4)
        self.assertGreater(agent.peak, 1, "workers never overlapped")
        self.assertLess(elapsed, 4 * 0.2, "tasks did not overlap in time")
        self.assertEqual(len(agent.ran), 4)

    def test_expired_lease_is_recovered_and_retried(self):
        ids = self._enqueue(1)
        # Simulate a worker that claimed the task and died without finishing.
        claimed = self.brain.store.claim_next("alpha", "dead-worker", 10)
        self.assertIsNotNone(claimed)
        self.assertEqual(self.brain.store.get_task("alpha", ids[0])["status"],
                         "in_progress")
        with sqlite3.connect(str(self.db)) as db:
            db.execute("UPDATE brain_task_leases SET expires_at=0")
        pool = WorkerPool(self.brain.dispatcher, "alpha", workers=1,
                          idle_sleep=0.0)
        report = pool.run_until_idle()
        self.assertIn(ids[0], report.recovered.get("requeued", []))
        self.assertEqual(self.brain.store.get_task("alpha", ids[0])["status"],
                         "completed")
        self.assertEqual(report.completed, 1)

    def test_failed_task_is_retried_then_blocked(self):
        self.brain.ensure_project("beta", "Beta")
        task = "bad-1"
        self.brain.store.add_task("beta", task, "missing_kind", "bad",
                                  {"goal": "x"}, max_attempts=1)
        pool = WorkerPool(self.brain.dispatcher, "beta", workers=1,
                          idle_sleep=0.0)
        report = pool.run_until_idle()
        self.assertGreaterEqual(report.failed + report.blocked, 1,
                                report.to_dict())
        final = self.brain.store.get_task("beta", task)
        self.assertIn(final["status"], {"blocked", "failed"})
        self.assertGreaterEqual(final["attempts"], 1)

    def test_stop_is_respected(self):
        self.brain.registry.register(SlowAgent(delay=0.3))
        self._enqueue(6, kind="slow")
        pool = WorkerPool(self.brain.dispatcher, "alpha", workers=1,
                          idle_sleep=0.0, poll_interval=0.01)
        pool.stop()
        report = pool.run_until_idle()
        self.assertIn(report.stop_reason, {"stopped", "no_ready_tasks"})
        self.assertEqual(report.completed, 0)

    def test_status_reports_live_workers(self):
        pool = WorkerPool(self.brain.dispatcher, "alpha", workers=3)
        status = pool.status()
        self.assertEqual(status["workers"], 3)
        self.assertEqual(status["claims"], 0)
        self.assertFalse(status["stopping"])

    def test_invalid_worker_count_is_rejected(self):
        with self.assertRaises(ValueError):
            WorkerPool(self.brain.dispatcher, "alpha", workers=0)
        with self.assertRaises(ValueError):
            WorkerPool(self.brain.dispatcher, "alpha", workers=99)

    def test_run_forever_stops_after_idle_cycles(self):
        self._enqueue(1)
        pool = WorkerPool(self.brain.dispatcher, "alpha", workers=1,
                          idle_sleep=0.0)
        report = pool.run_forever(max_cycles=3, idle_cycles_before_stop=1)
        self.assertEqual(report.completed, 1)
        self.assertEqual(report.stop_reason, "idle")

    def test_two_processes_on_one_database_execute_each_task_once(self):
        """The pool must be safe across processes, not only across threads."""
        db = pathlib.Path(self.tmp.name) / "multi.db"
        brain = support.make_brain(db)
        brain.ensure_project("mp", "Multi process")
        brain.store.add_tasks("mp", [
            {"task_id": f"t{i}", "kind": "status_report", "title": f"step {i}"}
            for i in range(1, 13)
        ])
        repo = pathlib.Path(__file__).resolve().parents[3]
        env = dict(os.environ)
        env["OSIRIS_BRAIN_DB"] = str(db)
        command = [sys.executable, "-m", "implementations.brain", "--offline",
                   "worker", "--project", "mp", "--workers", "2",
                   "--max-tasks", "20"]
        processes = [
            subprocess.Popen(command, cwd=str(repo), env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True)
            for _ in range(2)
        ]
        outputs = [process.communicate(timeout=180) for process in processes]
        for process, (out, err) in zip(processes, outputs):
            self.assertEqual(process.returncode, 0, err or out)

        counts = brain.store.task_counts("mp")
        self.assertEqual(counts["completed"], 12, counts)
        self.assertEqual(counts["in_progress"], 0)
        finished: dict[str, int] = {}
        for event in brain.store.audit_events("mp"):
            if event["event_type"] == "task_finished":
                task_id = json.loads(event["payload_json"])["task_id"]
                finished[task_id] = finished.get(task_id, 0) + 1
        self.assertEqual(len(finished), 12, finished)
        self.assertEqual({k: v for k, v in finished.items() if v > 1}, {})
        self.assertTrue(brain.store.verify_audit_chain())

    def test_two_worker_processes_drain_one_queue_without_duplicates(self):
        ids = self._enqueue(8)
        root = pathlib.Path(__file__).resolve().parents[3]
        command = [sys.executable, "-m", "implementations.brain", "--offline",
                   "--db", str(self.db), "worker", "--project", "alpha",
                   "--workers", "1", "--max-tasks", "8"]
        processes = [subprocess.Popen(command, cwd=str(root), text=True,
                                      stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE)
                     for _ in range(2)]
        outputs = []
        for process in processes:
            out, err = process.communicate(timeout=180)
            self.assertEqual(process.returncode, 0, err[-2000:])
            outputs.append(json.loads(out))
        self.assertEqual(sum(item["completed"] for item in outputs), len(ids),
                         outputs)
        self.assertEqual(sum(item["failed"] + item["blocked"]
                             for item in outputs), 0, outputs)

        for task_id in ids:
            task = self.brain.store.get_task("alpha", task_id)
            self.assertEqual(task["status"], "completed", task)
            self.assertEqual(task["attempts"], 1, task)
        finished = [event for event in self.brain.store.audit_events("alpha")
                    if event["event_type"] == "task_finished"]
        self.assertEqual(sorted(json.loads(event["payload_json"])["task_id"]
                                for event in finished), sorted(ids))

    def test_a_transient_write_lock_is_waited_out_not_fatal(self):
        ids = self._enqueue(3)
        brain = support.make_brain(self.db, max_parallel=1, max_attempts=1,
                                   db_busy_timeout_ms=50)
        holder = subprocess.Popen(
            [sys.executable, "-c",
             "import sqlite3, sys, time\n"
             f"db = {str(self.db)!r}\n"
             "connection = sqlite3.connect(db, isolation_level=None)\n"
             "connection.execute('BEGIN IMMEDIATE')\n"
             "print('held', flush=True)\n"
             "time.sleep(0.7)\n"
             "connection.execute('COMMIT')\n"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(holder.stdout.readline().strip(), "held")
        try:
            pool = WorkerPool(brain.dispatcher, "alpha", workers=1,
                              idle_sleep=0.0, lock_retries=20)
            report = pool.run_until_idle()
        finally:
            holder.communicate(timeout=60)

        self.assertEqual(report.stop_reason, "no_ready_tasks", report.to_dict())
        self.assertEqual(report.completed, len(ids), report.to_dict())
        for task_id in ids:
            self.assertEqual(
                brain.store.get_task("alpha", task_id)["status"], "completed")

    def test_a_lock_that_never_clears_stops_the_run_without_data_loss(self):
        ids = self._enqueue(1)
        brain = support.make_brain(self.db, max_parallel=1, max_attempts=1,
                                   db_busy_timeout_ms=20)
        holder = subprocess.Popen(
            [sys.executable, "-c",
             "import sqlite3, sys, time\n"
             f"db = {str(self.db)!r}\n"
             "connection = sqlite3.connect(db, isolation_level=None)\n"
             "connection.execute('BEGIN IMMEDIATE')\n"
             "print('held', flush=True)\n"
             "time.sleep(1.5)\n"
             "connection.execute('COMMIT')\n"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(holder.stdout.readline().strip(), "held")
        try:
            pool = WorkerPool(brain.dispatcher, "alpha", workers=1,
                              idle_sleep=0.0, lock_retries=1)
            report = pool.run_until_idle()
        finally:
            holder.communicate(timeout=60)

        self.assertTrue(report.stop_reason.startswith("worker_error"), report.to_dict())
        self.assertIn("locked", report.stop_reason)
        self.assertEqual(brain.store.get_task("alpha", ids[0])["status"], "queued")


if __name__ == "__main__":
    unittest.main()
