import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402


class BrainOrchestratorTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"

    def tearDown(self):
        self.temp.cleanup()

    def test_end_to_end_goal_without_any_model(self):
        brain = support.make_brain(self.db)
        outcome = brain.submit_and_run("alpha", "Подготовить план проекта")
        run = outcome["run"]
        self.assertEqual(run["completed"], 2, run)
        tasks = brain.store.list_tasks("alpha")
        self.assertEqual({task["status"] for task in tasks}, {"completed"})
        artifacts = brain.memory.recall(project_id="alpha", kind="artifact")
        self.assertEqual(len(artifacts), 2)
        status = brain.project_status("alpha")
        self.assertEqual(status["tasks"]["completed"], 2)
        self.assertTrue(status["audit_chain_valid"])
        self.assertEqual(status["pending_approvals"], [])

    def test_model_plan_runs_analysis_then_verification(self):
        plan_reply = json.dumps({
            "summary": "проанализировать и проверить",
            "tasks": [
                {"id": "t1", "kind": "analysis", "title": "Проанализировать цель"},
                {"id": "t2", "kind": "verification", "title": "Проверить вывод",
                 "depends_on": ["t1"]},
            ],
        })
        answer = "Подробный ответ модели с шагами, рисками и проверяемыми данными."
        transport = support.ScriptedTransport([plan_reply, answer, answer])
        brain = support.make_brain(self.db, router=support.make_router(transport))
        submission = brain.submit_goal("beta", "Спланировать запуск проекта")
        self.assertEqual(submission["plan"]["source"], "model:fake")
        report = brain.run("beta")
        self.assertEqual(report["completed"], 2, report)
        result = brain.store.get_task("beta", "t2")["result"]
        self.assertEqual(result["evidence"][0]["provider"], "fake")
        self.assertIn("prompt_sha256", result["evidence"][0])
        self.assertGreaterEqual(len(transport.calls), 3)

    def test_invalid_model_plan_falls_back_to_deterministic_tasks(self):
        answer = "Подробный ответ модели с шагами, рисками и проверяемыми данными."
        transport = support.ScriptedTransport(["не json", answer, answer])
        brain = support.make_brain(self.db, router=support.make_router(transport))
        submission = brain.submit_goal("gamma", "Цель без плана")
        self.assertEqual(submission["plan"]["source"], "deterministic")
        self.assertTrue(submission["plan"]["notes"])
        report = brain.run("gamma")
        self.assertEqual(report["completed"], 2, report)

    def test_think_persists_memory_and_supports_local_fallback(self):
        brain = support.make_brain(self.db, router=support.make_router(
            support.static_transport("ответ модели")))
        brain.ensure_project("delta")
        result = brain.think("Что дальше?", project_id="delta")
        self.assertEqual(result.mode, "model")
        self.assertEqual(result.project_id, "delta")
        self.assertTrue(brain.memory.recall(project_id="delta", kind="thought"))

        local = support.make_brain(self.db)
        local.ensure_project("epsilon")
        offline = local.think("Что дальше?", project_id="epsilon")
        self.assertEqual(offline.mode, "local-fallback")
        self.assertIn("Локальный режим", offline.answer)

    def test_high_risk_question_creates_pending_approval(self):
        brain = support.make_brain(self.db)
        brain.ensure_project("zeta")
        result = brain.think("Оплати подписку завтра", project_id="zeta",
                             use_model=False)
        self.assertIsNotNone(result.approval_id)
        pending = brain.pending_approvals("zeta")
        self.assertEqual(len(pending), 1)
        brain.approve("zeta", pending[0]["approval_id"], True, "human")
        self.assertEqual(brain.pending_approvals("zeta"), [])

    def test_projects_are_isolated_from_each_other(self):
        brain = support.make_brain(self.db)
        brain.submit_goal("alpha", "Цель A")
        brain.ensure_project("beta")
        self.assertEqual(brain.store.list_tasks("beta"), [])
        with self.assertRaises(PermissionError):
            brain.store.get_task("beta", "t1")
        with self.assertRaises(PermissionError):
            brain.store.claim_task("beta", "t1", "worker")
        with self.assertRaises(KeyError):
            brain.store.list_tasks("unknown-project")

    def test_export_and_delete_memory(self):
        brain = support.make_brain(self.db)
        brain.submit_and_run("alpha", "Экспортировать проект")
        exported = brain.export_project("alpha")
        self.assertEqual(len(exported["memory"]["memory"]), 3)
        self.assertEqual(len(exported["tasks"]), 2)
        deleted = brain.delete_project_data("alpha", "owner")
        self.assertEqual(deleted["deleted"]["memory"], 3)
        self.assertEqual(brain.memory.recall(project_id="alpha", kind="artifact"), [])
        with self.assertRaises(ValueError):
            brain.delete_project_data("alpha", "   ")

    def test_cancel_task_stops_pending_work(self):
        brain = support.make_brain(self.db)
        submission = brain.submit_goal("alpha", "Отменить задачу")
        brain.cancel_task("alpha", submission["task_ids"][0])
        report = brain.run("alpha")
        self.assertEqual(report["completed"], 0)
        self.assertEqual(brain.store.get_task("alpha", "t1")["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
