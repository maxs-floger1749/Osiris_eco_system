"""Unattended runs only execute the task kinds an operator approved."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.plan import Plan, PlannedTask  # noqa: E402
from implementations.brain.runtime import BrainRuntime  # noqa: E402
from implementations.brain.worker import WorkerPool  # noqa: E402


class ApprovedKindTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        answer = "Подробный ответ модели с шагами, рисками и проверяемыми данными."
        router = support.make_router(
            support.ScriptedTransport([answer] * 40))
        self.brain = support.make_brain(self.db, router=router)
        plan = Plan(
            goal="Отчёт и анализ",
            summary="Две независимые задачи разных видов",
            source="test",
            tasks=(
                PlannedTask("analysis-1", "analysis", "Проанализировать цель"),
                PlannedTask("report-1", "summarization", "Собрать отчёт"),
            ),
        )
        self.brain.submit_goal("alpha", "Отчёт и анализ", plan=plan)

    def tearDown(self):
        self.temp.cleanup()

    def _kinds(self):
        return {task["task_id"]: task["kind"]
                for task in self.brain.store.list_tasks("alpha")}

    def test_only_the_approved_kind_runs(self):
        report = self.brain.run("alpha", kinds=["summarization"])
        self.assertEqual(report["completed"], 1)
        statuses = {task["task_id"]: task["status"]
                    for task in self.brain.store.list_tasks("alpha")}
        self.assertEqual(statuses["report-1"], "completed")
        self.assertEqual(statuses["analysis-1"], "queued")
        self.assertEqual(self.brain.store.get_task("alpha", "analysis-1")["attempts"], 0)

    def test_a_fully_unapproved_queue_stops_with_a_reason(self):
        report = self.brain.run("alpha", kinds=["coding"])
        self.assertEqual(report["stop_reason"], "kind_not_approved")
        self.assertEqual(report["completed"], 0)
        self.assertEqual(sorted(report["unapproved"]), ["analysis-1", "report-1"])
        events = [event["event_type"] for event in self.brain.store.audit_events()]
        self.assertIn("task_policy_skipped", events)

    def test_no_scope_means_every_kind(self):
        report = self.brain.run("alpha")
        self.assertEqual(report["completed"], 2, report)
        self.assertEqual(report["unapproved"], [])

    def test_a_dependency_outside_the_scope_keeps_its_dependent_queued(self):
        plan = Plan(
            goal="Цепочка",
            summary="Проверка зависит от анализа",
            source="test",
            tasks=(
                PlannedTask("analysis-1", "analysis", "Проанализировать цель"),
                PlannedTask("verify-1", "verification", "Проверить вывод",
                            depends_on=("analysis-1",)),
            ),
        )
        self.brain.submit_goal("beta", "Цепочка", plan=plan)
        scoped = self.brain.run("beta", kinds=["verification"])
        self.assertEqual(scoped["completed"], 0, scoped)
        self.assertEqual(scoped["stop_reason"], "kind_not_approved")
        self.assertEqual(self.brain.store.get_task("beta", "verify-1")["status"],
                         "queued")
        full = self.brain.run("beta")
        self.assertEqual(full["completed"], 2, full)
        finished = {event["event_type"]: event for event in
                    self.brain.store.audit_events() if event["event_type"] ==
                    "task_finished"}
        self.assertTrue(finished)

    def test_the_worker_pool_honours_the_scope(self):
        pool = WorkerPool(self.brain.dispatcher, "alpha", workers=2,
                          idle_sleep=0.0, allowed_kinds=["summarization"])
        report = pool.run_until_idle()
        self.assertEqual(report.completed, 1, report.to_dict())
        self.assertEqual(report.stop_reason, "kind_not_approved")
        self.assertEqual(self.brain.store.get_task("alpha", "analysis-1")["status"],
                         "queued")

    def test_the_runtime_scope_reaches_the_dispatcher_and_the_audit(self):
        runtime = BrainRuntime(self.brain, interval_sec=0,
                               allowed_kinds=["summarization"])
        runtime.run_forever(["alpha"], max_cycles=1)
        self.assertEqual(self.brain.store.get_task("alpha", "report-1")["status"],
                         "completed")
        self.assertEqual(self.brain.store.get_task("alpha", "analysis-1")["status"],
                         "queued")
        started = [event for event in self.brain.store.audit_events()
                   if event["event_type"] == "runtime_started"]
        payload = json.loads(started[-1]["payload_json"])
        self.assertEqual(payload["allowed_kinds"], ["summarization"])
        self.assertEqual(runtime.status()["allowed_kinds"], ["summarization"])

    def test_the_store_filter_matches_claim_next(self):
        ready = self.brain.store.ready_tasks("alpha", kinds=["summarization"])
        self.assertEqual([task["task_id"] for task in ready], ["report-1"])
        self.assertEqual(len(self.brain.store.ready_tasks("alpha")), 2)
        self.assertEqual(len(self.brain.store.ready_tasks("alpha", kinds=[])), 2)


if __name__ == "__main__":
    unittest.main()
