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


if __name__ == "__main__":
    unittest.main()
