import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.catalog import Capability  # noqa: E402
from implementations.brain.plan import Plan, PlannedTask  # noqa: E402
from implementations.brain.store import ApprovalRequired  # noqa: E402


class CapabilityTrialTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.brain = support.make_brain(Path(self.temp.name) / "brain.db")
        self.brain.ensure_project("p1")

    def tearDown(self):
        self.temp.cleanup()

    def _register(self):
        return self.brain.register_capability(Capability(
            name="echo-tool", kind="tool", version="1.0", license="MIT",
            source_url="https://example.org/repo",
            entrypoint=("python3", "-c", "print(7)"),
            description="Печатает число"))

    def test_trial_requires_approval_then_records_evidence(self):
        self._register()
        approval = self.brain.request_capability_trial("p1", "echo-tool")
        self.assertEqual(approval["status"], "pending")
        with self.assertRaises(ApprovalRequired):
            self.brain.run_capability_trial("p1", approval["approval_id"])
        self.brain.store.decide_approval("p1", approval["approval_id"], True,
                                         "operator", "ок")
        result = self.brain.run_capability_trial("p1", approval["approval_id"])
        self.assertEqual(result["sandbox"]["stdout"].strip(), "7")
        self.assertEqual(result["catalog"]["status"], "trialled")
        with self.assertRaises(ApprovalRequired):
            self.brain.run_capability_trial("p1", approval["approval_id"])

    def test_approval_is_project_scoped(self):
        self._register()
        self.brain.ensure_project("p2")
        approval = self.brain.request_capability_trial("p1", "echo-tool")
        self.brain.store.decide_approval("p1", approval["approval_id"], True,
                                         "operator", "ок")
        with self.assertRaises(PermissionError):
            self.brain.run_capability_trial("p2", approval["approval_id"])

    def test_capability_without_entrypoint_cannot_be_trialled(self):
        self.brain.register_capability(Capability(
            name="skill-x", kind="skill", version="0.1", license="MIT",
            source_url="https://example.org/skill", requires_approval=False))
        with self.assertRaises(ValueError):
            self.brain.request_capability_trial("p1", "skill-x")

    def test_catalog_summary_is_exposed(self):
        self._register()
        summary = self.brain.catalog.summary()
        self.assertEqual(summary["by_kind"]["tool"], 1)
        self.assertEqual(len(self.brain.capabilities(kind="tool")), 1)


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

    def _command_plan(self):
        return Plan(
            goal="Выполнить проверку",
            summary="Одна команда под approval.",
            tasks=(
                PlannedTask(
                    "t1", "command", "Запустить проверку окружения",
                    payload={"argv": ["python", "-c", "print('ok: python available')"]},
                    approval_action="run_command",
                ),
            ),
            source="test",
        )

    def test_command_task_waits_for_approval_then_runs_in_the_sandbox(self):
        brain = support.make_brain(self.db)
        submission = brain.submit_goal("alpha", "Выполнить проверку",
                                       plan=self._command_plan())
        self.assertEqual(len(submission["approval_ids"]), 1)

        blocked = brain.run("alpha")
        self.assertEqual(blocked["completed"], 0)
        self.assertEqual(blocked["awaiting_approval"], ["t1"])
        self.assertEqual(brain.store.get_task("alpha", "t1")["status"], "queued")

        approval_id = submission["approval_ids"][0]
        brain.approve("alpha", approval_id, True, "operator", "проверено")

        run = brain.run("alpha")
        self.assertEqual(run["completed"], 1, run)
        task = brain.store.get_task("alpha", "t1")
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["result"]["evidence"][0]["kind"], "sandbox_command")
        self.assertIn("ok: python available", task["result"]["output"])
        self.assertTrue(brain.store.verify_audit_chain())

    def test_command_task_is_not_run_when_the_approval_is_denied(self):
        brain = support.make_brain(self.db)
        submission = brain.submit_goal("alpha", "Выполнить проверку",
                                       plan=self._command_plan())
        brain.approve("alpha", submission["approval_ids"][0], False, "operator", "нет")
        run = brain.run("alpha")
        self.assertEqual(run["completed"], 0)
        task = brain.store.get_task("alpha", "t1")
        self.assertIn(task["status"], {"blocked", "failed", "cancelled"})
        self.assertIsNone(task["result"])

    def test_command_kind_cannot_be_planned_without_the_run_command_gate(self):
        brain = support.make_brain(self.db)
        bad = {"summary": "Плохой план", "tasks": [
            {"id": "t1", "kind": "command", "title": "Запустить",
             "argv": ["python", "-c", "print(1)"]},
        ]}
        with self.assertRaises(Exception):
            brain.planner.validate(bad)
        bad_gate = {"summary": "Плохой план", "tasks": [
            {"id": "t1", "kind": "command", "title": "Запустить",
             "argv": ["python", "-c", "print(1)"], "approval_action": "publish_artifact"},
        ]}
        with self.assertRaises(Exception):
            brain.planner.validate(bad_gate)
        argv_on_other_kind = {"summary": "Плохой план", "tasks": [
            {"id": "t1", "kind": "status_report", "title": "Отчёт",
             "argv": ["python", "-c", "print(1)"]},
        ]}
        with self.assertRaises(Exception):
            brain.planner.validate(argv_on_other_kind)

    def test_repeated_submission_with_idempotency_key_is_a_noop(self):
        brain = support.make_brain(self.db)
        first = brain.submit_goal("alpha", "Подготовить план", idempotency_key="req-1")
        self.assertFalse(first["duplicate"])
        second = brain.submit_goal("alpha", "Подготовить план", idempotency_key="req-1")
        self.assertTrue(second["duplicate"])
        self.assertEqual(second["task_ids"], first["task_ids"])
        self.assertEqual(len(brain.store.list_tasks("alpha")), 2)
        brain.run("alpha")
        again = brain.submit_goal("alpha", "Подготовить план", idempotency_key="req-1",
                                  use_model=False)
        self.assertTrue(again["duplicate"])
        self.assertEqual(len(brain.store.list_tasks("alpha")), 2)

    def test_project_spec_reaches_agent_context(self):
        brain = support.make_brain(self.db)
        brain.ensure_project("alpha")
        brain.add_requirement("alpha", "Работать офлайн")
        brain.add_constraint("alpha", "Только стандартная библиотека")
        brain.reject_option("alpha", "Docker", "тяжело")
        brief = brain.export_project("alpha")["memory"]["specs"]
        self.assertEqual(len(brief), 3)
        status = brain.project_status("alpha")
        self.assertIn("spec", status)
        self.assertEqual(len(status["spec"]["requirements"]), 1)

    def test_cancel_task_stops_pending_work(self):
        brain = support.make_brain(self.db)
        submission = brain.submit_goal("alpha", "Отменить задачу")
        brain.cancel_task("alpha", submission["task_ids"][0])
        report = brain.run("alpha")
        self.assertEqual(report["completed"], 0)
        self.assertEqual(brain.store.get_task("alpha", "t1")["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
