import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.plan import Plan, PlannedTask  # noqa: E402

OUTPUT = "Проверенный результат задачи: собраны шаги, риски и зависимости проекта."


class BarrierAgent:
    """Agent that only finishes when all workers run at the same time."""

    kinds = frozenset({"analysis"})

    def __init__(self, parties: int) -> None:
        self.barrier = threading.Barrier(parties, timeout=10)
        self.seen: list[str] = []
        self.lock = threading.Lock()

    def run(self, task, context):
        with self.lock:
            self.seen.append(task["task_id"])
        self.barrier.wait()
        return {"output": OUTPUT, "evidence": [{"kind": "barrier", "provider": "test"}]}


class FlakyAgent:
    kinds = frozenset({"coding"})

    def __init__(self, failures: int) -> None:
        self.remaining = failures
        self.calls = 0
        self.lock = threading.Lock()

    def run(self, task, context):
        with self.lock:
            self.calls += 1
            if self.remaining > 0:
                self.remaining -= 1
                raise RuntimeError("temporary agent failure")
        return {"output": OUTPUT, "evidence": [{"kind": "model_call"}]}


class StubAgent:
    kinds = frozenset({"research"})

    def run(self, task, context):
        return {"output": "placeholder response", "evidence": []}


class RecordingTransport:
    """Records every request payload so tests can inspect the real prompt."""

    def __init__(self, replies: list[str]) -> None:
        self.replies = list(replies)
        self.payloads: list[dict] = []

    def __call__(self, url, payload, headers, timeout, max_bytes):
        self.payloads.append(payload)
        reply = self.replies.pop(0) if self.replies else "готово"
        return support.openai_reply(reply)

class RepairingAgent:
    """Fails verification until it receives the verifier's reasons."""

    kinds = frozenset({"review"})

    def __init__(self, rejections: int = 1) -> None:
        self.rejections = rejections
        self.calls: list[dict] = []

    def run(self, task, context):
        self.calls.append(dict(context.get("repair") or {}))
        if len(self.calls) <= self.rejections:
            return {"output": "todo", "evidence": []}
        return {"output": OUTPUT, "evidence": [{"kind": "model_call",
                                                "provider": "test"}]}


class BlockingAgent:
    """Stays inside run() until the test releases it, then reports success."""

    kinds = frozenset({"analysis"})

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()

    def run(self, task, context):
        self.entered.set()
        self.release.wait(timeout=10)
        return {"output": OUTPUT, "evidence": [{"kind": "model_call",
                                                "provider": "test"}]}


class SlowAgent:
    """Takes measurable wall-clock time, so a deadline has something to hit."""

    kinds = frozenset({"analysis"})

    def __init__(self, seconds: float = 0.35) -> None:
        self.seconds = seconds
        self.calls = 0

    def run(self, task, context):
        self.calls += 1
        time.sleep(self.seconds)
        return {"output": OUTPUT, "evidence": [{"kind": "model_call",
                                                "provider": "test"}]}


class DispatcherTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"

    def tearDown(self):
        self.temp.cleanup()

    def brain_with(self, *agents, max_parallel=3, max_attempts=2):
        registry = support.registry_with(*agents)
        return support.make_brain(self.db, registry=registry,
                                  max_parallel=max_parallel,
                                  max_attempts=max_attempts)

    def test_a_run_stops_at_its_time_limit_and_leaves_the_rest_queued(self):
        agent = SlowAgent(seconds=0.3)
        brain = self.brain_with(agent, max_parallel=1)
        brain.store.create_project("p1", "Deadline")
        brain.store.add_tasks("p1", [
            {"task_id": f"t{i}", "kind": "analysis", "title": f"slow {i}"}
            for i in range(1, 5)
        ])
        started = time.monotonic()
        report = brain.run("p1", max_seconds=0.4)
        elapsed = time.monotonic() - started
        self.assertEqual(report["stop_reason"], "time_limit", report)
        self.assertLess(elapsed, 5.0)
        self.assertGreaterEqual(report["completed"], 1)
        self.assertLess(report["completed"], 4)
        statuses = [task["status"] for task in brain.store.list_tasks("p1")]
        self.assertIn("queued", statuses)
        self.assertNotIn("in_progress", statuses)

    def test_an_invalid_time_limit_is_refused(self):
        brain = self.brain_with(SlowAgent(), max_parallel=1)
        brain.store.create_project("p1", "Deadline")
        for value in (0, -1, 90000):
            with self.assertRaises(ValueError):
                brain.run("p1", max_seconds=value)

    def test_independent_tasks_run_in_parallel(self):
        agent = BarrierAgent(parties=3)
        brain = self.brain_with(agent, max_parallel=3)
        brain.store.create_project("p1", "Parallel")
        brain.store.add_tasks("p1", [
            {"task_id": f"t{i}", "kind": "analysis", "title": f"parallel {i}"}
            for i in range(1, 4)
        ])
        started = time.monotonic()
        report = brain.run("p1")
        elapsed = time.monotonic() - started
        self.assertEqual(report["completed"], 3, report)
        self.assertEqual(sorted(agent.seen), ["t1", "t2", "t3"])
        self.assertLess(elapsed, 8.0)
        self.assertEqual(brain.store.task_counts("p1")["completed"], 3)

    def test_dependencies_execute_in_order(self):
        brain = self.brain_with()
        brain.store.create_project("p1", "Ordered")
        brain.store.add_tasks("p1", [
            {"task_id": "t1", "kind": "status_report", "title": "first"},
            {"task_id": "t2", "kind": "status_report", "title": "second"},
            {"task_id": "t3", "kind": "status_report", "title": "merge",
             "depends_on": ["t1", "t2"]},
        ])
        report = brain.run("p1", max_parallel=2)
        self.assertEqual(report["completed"], 3, report)
        finished = [event["payload_json"] for event in brain.store.audit_events("p1")
                    if event["event_type"] == "task_finished"]
        order = [payload.split('"task_id":"')[1].split('"')[0] for payload in finished]
        self.assertEqual(order[-1], "t3")
        merge_result = brain.store.get_task("p1", "t3")["result"]
        self.assertIn("t1", merge_result["output"])
        self.assertIn("t2", merge_result["output"])

    def test_transient_failure_is_retried_and_completed(self):
        agent = FlakyAgent(failures=1)
        brain = self.brain_with(agent, max_attempts=2)
        brain.store.create_project("p1", "Retry")
        brain.store.add_task("p1", "t1", "coding", "retry me")
        report = brain.run("p1")
        self.assertEqual(report["reports"][-1]["status"], "completed", report)
        self.assertEqual(report["reports"][-1]["attempts"], 2)
        self.assertEqual(agent.calls, 2)

    def test_persistent_failure_blocks_task_and_dependents(self):
        agent = FlakyAgent(failures=99)
        brain = self.brain_with(agent, max_attempts=2)
        brain.store.create_project("p1", "Failure")
        brain.store.add_tasks("p1", [
            {"task_id": "t1", "kind": "coding", "title": "always fails",
             "max_attempts": 2},
            {"task_id": "t2", "kind": "status_report", "title": "downstream",
             "depends_on": ["t1"]},
        ])
        report = brain.run("p1")
        self.assertEqual(report["reports"][-1]["status"], "blocked", report)
        self.assertEqual(brain.store.get_task("p1", "t1")["status"], "blocked")
        self.assertEqual(brain.store.get_task("p1", "t2")["status"], "blocked")
        self.assertEqual(agent.calls, 2)

    def test_verification_failure_prevents_acceptance(self):
        brain = self.brain_with(StubAgent(), max_attempts=1)
        brain.store.create_project("p1", "Verify")
        brain.store.add_task("p1", "t1", "research", "research the market")
        report = brain.run("p1")
        task = brain.store.get_task("p1", "t1")
        self.assertEqual(task["status"], "blocked")
        self.assertIsNone(task["result"])
        self.assertIn("verification failed", task["error"])
        self.assertEqual(report["reports"][0]["verification"]["ok"], False)

    def test_gated_task_waits_for_approval_then_runs(self):
        brain = self.brain_with()
        plan = Plan(
            goal="publish the report",
            summary="publish with approval",
            source="test",
            tasks=(
                PlannedTask("t1", "status_report", "publish report",
                            approval_action="publish_artifact"),
            ),
        )
        submission = brain.submit_goal("p1", "publish the report", plan=plan)
        approval_id = submission["approval_ids"][0]
        first = brain.run("p1")
        self.assertEqual(first["stop_reason"], "awaiting_approval")
        self.assertEqual(first["awaiting_approval"], ["t1"])
        self.assertEqual(brain.store.get_task("p1", "t1")["status"], "queued")
        brain.approve("p1", approval_id, True, "human-reviewer")
        second = brain.run("p1")
        self.assertEqual(second["completed"], 1, second)
        self.assertEqual(brain.store.get_approval("p1", approval_id)["status"],
                         "consumed")

    def test_rejected_approval_blocks_the_gated_task(self):
        brain = self.brain_with()
        plan = Plan(goal="publish", summary="s", source="test",
                    tasks=(PlannedTask("t1", "status_report", "publish report",
                                       approval_action="publish_artifact"),))
        submission = brain.submit_goal("p1", "publish", plan=plan)
        brain.approve("p1", submission["approval_ids"][0], False, "human", "no")
        report = brain.run("p1")
        self.assertEqual(brain.store.get_task("p1", "t1")["status"], "blocked")
        self.assertEqual(report["completed"], 0)

    def test_pause_stops_the_run_and_recovery_requeues_crashed_tasks(self):
        brain = self.brain_with()
        brain.store.create_project("p1", "Paused")
        brain.store.add_task("p1", "t1", "status_report", "paused task")
        brain.pause(True)
        self.assertEqual(brain.run("p1")["stop_reason"], "paused")
        brain.pause(False)
        claimed = brain.store.claim_task("p1", "t1", "crashed-worker")
        import sqlite3
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE brain_task_leases SET expires_at=0")
        report = brain.run("p1")
        self.assertEqual(report["completed"], 1, report)
        self.assertEqual(brain.store.get_task("p1", "t1")["attempts"],
                         claimed["attempts"] + 1)

    def test_rejected_result_is_repaired_with_verifier_feedback(self):
        agent = RepairingAgent(rejections=1)
        brain = self.brain_with(agent, max_parallel=1, max_attempts=1)
        brain.store.create_project("p1", "Repair")
        brain.store.add_task("p1", "t1", "review", "review the plan",
                             {"goal": "repair"}, max_attempts=1)
        report = brain.run("p1")
        self.assertEqual(report["completed"], 1, report)
        self.assertEqual(len(agent.calls), 2)
        self.assertEqual(agent.calls[0], {})
        repair = agent.calls[1]
        self.assertEqual(repair["attempt"], 1)
        self.assertTrue(repair["reasons"])
        self.assertIn("todo", str(repair["previous_output"]))
        events = [event["event_type"] for event in brain.store.audit_events("p1")]
        self.assertIn("task_repair", events)
        self.assertEqual(brain.store.get_task("p1", "t1")["status"], "completed")

    def test_repairs_are_bounded_and_the_task_still_fails(self):
        agent = RepairingAgent(rejections=99)
        brain = self.brain_with(agent, max_parallel=1, max_attempts=1)
        brain.dispatcher.max_repairs = 2
        brain.store.create_project("p1", "Repair bound")
        brain.store.add_task("p1", "t1", "review", "never good", {"goal": "x"},
                             max_attempts=1)
        report = brain.run("p1")
        self.assertEqual(len(agent.calls), 3, "one run plus two repairs")
        self.assertEqual(report["completed"], 0)
        self.assertIn(brain.store.get_task("p1", "t1")["status"],
                      {"blocked", "failed"})

    def test_zero_repairs_keeps_the_old_single_attempt_behaviour(self):
        agent = RepairingAgent(rejections=99)
        brain = self.brain_with(agent, max_parallel=1, max_attempts=1)
        brain.dispatcher.max_repairs = 0
        brain.store.create_project("p1", "No repair")
        brain.store.add_task("p1", "t1", "review", "once", {"goal": "x"},
                             max_attempts=1)
        brain.run("p1")
        self.assertEqual(len(agent.calls), 1)

    def test_max_repairs_is_validated(self):
        brain = self.brain_with()
        with self.assertRaises(ValueError):
            type(brain.dispatcher)(brain.store, brain.registry, brain.verifier,
                                   brain.memory, max_repairs=4)

    def test_repair_feedback_reaches_the_model_prompt(self):
        answer = ("Подробный исправленный ответ: шаги, риски, зависимости и "
                  "проверяемые данные проекта.")
        transport = RecordingTransport(["todo", answer])
        brain = support.make_brain(self.db, router=support.make_router(transport))
        brain.store.create_project("p1", "Model repair")
        brain.store.add_task("p1", "t1", "analysis", "разобрать цель",
                             {"goal": "repair via model"}, max_attempts=1)
        report = brain.run("p1")
        self.assertEqual(report["completed"], 1, report)
        self.assertEqual(len(transport.payloads), 2)
        first = json.dumps(transport.payloads[0], ensure_ascii=False)
        second = json.dumps(transport.payloads[1], ensure_ascii=False)
        self.assertNotIn("Предыдущая попытка отклонена", first)
        self.assertIn("Предыдущая попытка отклонена", second)
        self.assertIn("Отклонённый ответ", second)

    def test_cancelling_a_running_task_discards_the_agents_result(self):
        agent = BlockingAgent()
        brain = self.brain_with(agent, max_parallel=1)
        brain.store.create_project("p1", "Cancel")
        brain.store.add_task("p1", "t1", "analysis", "long job")
        report: dict = {}

        def run() -> None:
            report.update(brain.run("p1"))

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        self.assertTrue(agent.entered.wait(timeout=10), "agent never started")
        brain.store.cancel_task("p1", "t1", note="operator stopped it")
        agent.release.set()
        worker.join(timeout=20)
        self.assertFalse(worker.is_alive(), "run did not finish")

        task = brain.store.get_task("p1", "t1")
        self.assertEqual(task["status"], "cancelled")
        self.assertIsNone(task["result"])
        self.assertEqual(brain.store.task_counts("p1")["completed"], 0)
        self.assertEqual(report["reports"][-1]["status"], "lease_lost")
        self.assertNotIn("task_finished",
                         [e["event_type"] for e in brain.store.audit_events("p1")])
        self.assertTrue(brain.store.verify_audit_chain())

    def test_budget_exhaustion_releases_the_task_without_burning_an_attempt(self):
        brain = self.brain_with(max_parallel=1)
        brain.store.create_project("p1", "Budget")
        brain.store.add_task("p1", "t1", "status_report", "cheap work")
        brain.dispatcher.max_cost_per_project = 0.01
        brain.store.record_usage("p1", "test-provider", 100, 0.02)
        claimed = brain.store.claim_task("p1", "t1", "worker-1", 60)
        report = brain.dispatcher.execute_claimed("p1", claimed)
        self.assertEqual(report.status, "skipped_budget", report.to_dict())
        task = brain.store.get_task("p1", "t1")
        self.assertEqual(task["status"], "queued")
        self.assertEqual(task["attempts"], 0)
        self.assertIsNone(task["result"])
        self.assertIn("task_released",
                      [event["event_type"] for event in brain.store.audit_events("p1")])

        brain.dispatcher.max_cost_per_project = 0.0
        finished = brain.run("p1")
        self.assertEqual(finished["completed"], 1, finished)
        self.assertEqual(brain.store.get_task("p1", "t1")["status"], "completed")

    def test_a_run_that_hits_the_cap_reports_quota_exceeded(self):
        brain = self.brain_with(max_parallel=1)
        brain.store.create_project("p1", "Cap")
        brain.store.add_tasks("p1", [
            {"task_id": f"t{i}", "kind": "status_report", "title": f"job {i}"}
            for i in range(1, 4)
        ])
        brain.dispatcher.max_cost_per_project = 0.01
        brain.store.record_usage("p1", "test-provider", 100, 0.02)
        report = brain.run("p1")
        self.assertEqual(report["stop_reason"], "quota_exceeded", report)
        self.assertEqual(report["completed"], 0)
        self.assertEqual(brain.store.task_counts("p1")["queued"], 3)

    def _lock_holder(self, seconds: float):
        import subprocess
        return subprocess.Popen(
            [sys.executable, "-c",
             "import sqlite3, time\n"
             f"db = {str(self.db)!r}\n"
             "connection = sqlite3.connect(db, isolation_level=None)\n"
             "connection.execute('BEGIN IMMEDIATE')\n"
             "print('held', flush=True)\n"
             f"time.sleep({seconds!r})\n"
             "connection.execute('COMMIT')\n"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def test_a_transient_write_lock_is_waited_out(self):
        brain = support.make_brain(self.db, max_parallel=1, max_attempts=1,
                                   db_busy_timeout_ms=50)
        brain.store.create_project("p1", "Locked")
        brain.store.add_task("p1", "t1", "status_report", "job")
        holder = self._lock_holder(0.6)
        self.assertEqual(holder.stdout.readline().strip(), "held")
        try:
            report = brain.run("p1")
        finally:
            holder.communicate(timeout=60)
        self.assertEqual(report["completed"], 1, report)
        self.assertEqual(brain.store.get_task("p1", "t1")["status"], "completed")

    def test_a_persistent_write_lock_stops_the_run_and_keeps_the_task(self):
        brain = support.make_brain(self.db, max_parallel=1, max_attempts=1,
                                   db_busy_timeout_ms=20)
        brain.store.create_project("p1", "Locked")
        brain.store.add_task("p1", "t1", "status_report", "job")
        holder = self._lock_holder(3.0)
        self.assertEqual(holder.stdout.readline().strip(), "held")
        try:
            report = brain.run("p1")
        finally:
            holder.communicate(timeout=60)
        self.assertEqual(report["stop_reason"], "database_locked", report)
        task = brain.store.get_task("p1", "t1")
        self.assertEqual(task["status"], "queued")
        self.assertEqual(task["attempts"], 0)


if __name__ == "__main__":
    unittest.main()
