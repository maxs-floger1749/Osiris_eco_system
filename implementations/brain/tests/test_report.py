"""Progress reports, clarification questions and the decision log."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.plan import Plan, PlannedTask  # noqa: E402
from implementations.brain.report import (  # noqa: E402
    clarification_questions,
    progress_report,
    render_markdown,
)


class ReportTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.brain = support.make_brain(Path(self.temp.name) / "brain.db")
        self.brain.ensure_project("p1", "Проект")

    def tearDown(self):
        self.temp.cleanup()

    def _report(self):
        return progress_report(self.brain.store, self.brain.memory, "p1")

    def _questions(self):
        return clarification_questions(self.brain.store, self.brain.memory, "p1")

    def _submit(self, tasks, goal="Цель"):
        return self.brain.submit_goal("p1", goal, plan=Plan(
            goal=goal, summary="s", source="test", tasks=tuple(tasks)))

    def test_empty_project_reports_gaps(self):
        report = self._report()
        self.assertEqual(report["status"], "empty")
        self.assertEqual(report["total_tasks"], 0)
        topics = [item["topic"] for item in self._questions()]
        self.assertIn("requirements", topics)
        self.assertIn("acceptance", topics)
        self.assertIn("planning", topics)

    def test_milestone_progress_tracks_linked_tasks(self):
        milestone_id = self.brain.add_milestone("p1", "M1")
        self._submit([
            PlannedTask("t1", "status_report", "one",
                        payload={"milestone": str(milestone_id)}),
            PlannedTask("t2", "status_report", "two",
                        payload={"milestone": "m1"}),
            PlannedTask("t3", "status_report", "three"),
        ])
        report = self._report()
        milestone = report["milestones"][0]
        self.assertEqual(milestone["tasks"], {"total": 2, "completed": 0,
                                              "failed": 0, "open": 2})
        self.brain.run("p1")
        milestone = self._report()["milestones"][0]
        self.assertEqual(milestone["tasks"]["completed"], 2)

    def test_status_moves_from_active_to_done(self):
        self.brain.add_milestone("p1", "M1")
        self._submit([PlannedTask("t1", "status_report", "one")])
        self.assertEqual(self._report()["status"], "active")
        self.brain.run("p1")
        self.assertEqual(self._report()["status"], "done")

    def test_blocked_task_shows_up_as_blocker_and_next_step(self):
        self.brain.add_acceptance_criterion("p1", "AC1")
        self._submit([PlannedTask("t1", "analysis", "нужен провайдер")])
        self.brain.run("p1")
        report = self._report()
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["blockers"][0]["task_id"], "t1")
        self.assertIn("no agent registered", report["blockers"][0]["error"])
        self.assertTrue(any("t1" in step for step in report["next_steps"]))

    def test_pending_approval_is_a_next_step(self):
        self._submit([PlannedTask("t1", "command", "run",
                                  payload={"argv": ["python", "-c", "print(1)"]},
                                  approval_action="run_command")])
        self.brain.run("p1")
        report = self._report()
        self.assertEqual(len(report["pending_approvals"]), 1)
        self.assertIn("approval", report["next_steps"][0])

    def test_failed_acceptance_criterion_blocks_the_report(self):
        criterion_id = self.brain.add_acceptance_criterion("p1", "AC1")
        self.brain.run("p1")
        self.brain.memory.set_spec_status("p1", criterion_id, "failed")
        self.assertEqual(self._report()["status"], "blocked")

    def test_recorded_question_is_answered_and_disappears(self):
        record_id = self.brain.ask_question("p1", "Нужен ли Android?")
        questions = self._questions()
        self.assertEqual(questions[0]["source"], "project")
        self.assertEqual(questions[0]["question"], "Нужен ли Android?")
        self.brain.answer_question("p1", record_id, "Да, позже")
        self.assertNotIn("recorded_question",
                         [item["topic"] for item in self._questions()])
        answers = [item for item in self.brain.memory.recall(project_id="p1")
                   if item["kind"] == "answer"]
        self.assertEqual(answers[0]["content"], "Да, позже")

    def test_questions_are_sorted_by_priority(self):
        self.brain.ask_question("p1", "Срочный вопрос")
        self.brain.add_constraint("p1", "Без сети")
        priorities = [item["priority"] for item in self._questions()]
        self.assertEqual(priorities, sorted(priorities))

    def test_decision_log_keeps_alternatives_and_rationale(self):
        decision_id = self.brain.record_decision(
            "p1", "SQLite как основное хранилище", reason="локальный запуск",
            alternatives="Postgres, файлы JSON", rationale="нет демона в Termux")
        stored = self.brain.memory.list_decisions("p1")[0]
        self.assertEqual(stored["id"], decision_id)
        self.assertEqual(stored["alternatives"], "Postgres, файлы JSON")
        self.assertEqual(stored["rationale"], "нет демона в Termux")

    def test_report_lists_recent_decisions(self):
        self.brain.record_decision("p1", "SQLite", alternatives="Postgres")
        decisions = self._report()["recent_decisions"]
        self.assertEqual(decisions[0]["decision"], "SQLite")
        self.assertEqual(decisions[0]["alternatives"], "Postgres")

    def test_markdown_contains_every_section(self):
        self.brain.record_decision("p1", "SQLite", alternatives="Postgres")
        self.brain.add_milestone("p1", "M1")
        self.brain.add_acceptance_criterion("p1", "AC1")
        self.brain.ask_question("p1", "Вопрос?")
        self._submit([PlannedTask("t1", "analysis", "нужен провайдер")])
        self.brain.run("p1")
        text = render_markdown(self._report())
        for section in ("# Отчёт: p1", "## Вехи", "## Критерии приёмки",
                        "## Решения", "## Блокеры", "## Открытые вопросы",
                        "## Следующие шаги", "Аудит целостен: True"):
            self.assertIn(section, text)

    def test_unknown_project_is_rejected(self):
        with self.assertRaises(Exception):
            progress_report(self.brain.store, self.brain.memory, "ghost")


class DeliverableTestCase(unittest.TestCase):
    """The whole project as one document, with evidence and a citable hash."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.brain = support.make_brain(Path(self.temp.name) / "brain.db")
        self.brain.ensure_project("p1", "Проект")

    def tearDown(self):
        self.temp.cleanup()

    def test_a_bare_brain_reports_empty_evidence_not_missing_sections(self):
        report = self.brain.progress_report("p1")
        self.assertTrue(report["research"]["available"])
        self.assertEqual(report["research"]["sources"], 0)
        self.assertEqual(report["research"]["briefs"], [])
        self.assertTrue(report["simulations"]["available"])
        self.assertEqual(report["simulations"]["scenario_runs"], 0)
        self.assertEqual(report["simulations"]["failed_scenarios"], [])
        self.assertEqual(report["proposals"], [])

    def test_the_deliverable_is_the_same_document_as_the_report(self):
        document = self.brain.deliverable("p1")
        self.assertFalse(document["saved"])
        self.assertIsNone(document["artifact_id"])
        self.assertIn("# Отчёт: p1", document["markdown"])
        self.assertEqual(len(document["sha256"]), 64)
        again = self.brain.deliverable("p1")
        self.assertEqual(document["sha256"], again["sha256"])

    def test_saving_keeps_the_exact_revision_and_logs_it(self):
        saved = self.brain.deliverable("p1", save=True)
        self.assertTrue(saved["saved"])
        artifacts = self.brain.memory.recall(project_id="p1", kind="artifact")
        kept = [item for item in artifacts if item["id"] == saved["artifact_id"]]
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["content"], saved["markdown"])
        events = [item for item in self.brain.store.audit_events("p1")
                  if item["event_type"] == "deliverable_saved"]
        self.assertEqual(len(events), 1)
        self.assertIn(saved["sha256"], events[0]["payload_json"])
        self.assertTrue(self.brain.store.verify_audit_chain())

    def test_evidence_reaches_the_document(self):
        source = self.brain.research_source(
            "p1", "https://bench.example.org/reach",
            content="The arm reaches 45 cm at full extension.")
        brief = self.brain.create_research_brief("p1", "Какой вылет?")
        self.brain.add_research_finding("p1", brief["brief_id"], "Вылет 45 см",
                                        kind="sourced", quote="reaches 45 cm",
                                        cite=[source["source_id"]])
        scenario = self.brain.run_scenario("p1", {
            "name": "reach",
            "steps": [{"id": "a", "adapter": "units",
                       "parameters": {"expression": "40 cm + 5 cm", "value": "45 cm"}}],
            "expect": [{"step": "a", "output": "value", "close_to": 0.45}]})
        proposal = self.brain.propose_change(
            "p1", "self_modification", "Поднять лимит", "Нужен ещё прогон",
            ["implementations/brain/dispatch.py"], requested_by="agent-1")
        draft = self.brain.draft_spec("p1", "Собрать узел. Не более 5 кг.")
        applied = self.brain.apply_spec("p1", draft["draft_id"])
        self.brain.satisfy_criterion("p1", applied["spec_ids"]["a1"],
                                     evidence={"kind": "scenario",
                                               "id": scenario["scenario_run_id"]})

        report = self.brain.progress_report("p1")
        self.assertTrue(report["research"]["available"])
        self.assertEqual(report["research"]["sources"], 1)
        self.assertEqual(report["research"]["briefs"][0]["findings"], 1)
        self.assertTrue(report["simulations"]["available"])
        self.assertEqual(report["simulations"]["scenario_runs"], 1)
        self.assertIn("units", report["simulations"]["adapters"])
        self.assertEqual(report["simulations"]["failed_scenarios"], [])
        self.assertEqual([item["proposal_id"] for item in report["proposals"]],
                         [proposal["proposal_id"]])
        criterion = report["acceptance_criteria"][0]
        self.assertEqual(criterion["status"], "met")
        self.assertIn("scenario:", criterion["evidence"])

        text = self.brain.deliverable("p1")["markdown"]
        self.assertIn("## Требования и ограничения", text)
        self.assertIn("требование: Собрать узел", text)
        self.assertIn("ограничение: Не более 5 кг", text)
        self.assertIn("## Исследование", text)
        self.assertIn("## Симуляции", text)
        self.assertIn("## Предложения изменений", text)
        self.assertIn("scenario:", text)
        self.assertIn("Собрать узел", text)

    def test_a_failed_scenario_is_named_in_the_document(self):
        self.brain.run_scenario("p1", {
            "name": "will-fail",
            "steps": [{"id": "a", "adapter": "units",
                       "parameters": {"expression": "1 m", "value": "1 m"}}],
            "expect": [{"step": "a", "output": "value", "equals": 2.0}]})
        report = self.brain.progress_report("p1")
        self.assertEqual(report["simulations"]["failed_scenarios"], ["will-fail"])
        self.assertIn("провалено: 1", self.brain.deliverable("p1")["markdown"])

    def test_the_document_shows_the_discussion_and_the_dropped_options(self):
        self.brain.ask_human("p1", "Какой привод?", because="влияет на момент",
                             options=[{"key": "servo", "title": "Сервопривод",
                                       "tradeoff": "дорого"},
                                      {"key": "stepper", "title": "Шаговый",
                                       "tradeoff": "шумно"}])
        report = self.brain.progress_report("p1")
        question = report["open_questions"][0]
        self.assertEqual(question["because"], "влияет на момент")
        self.assertEqual(question["options"], ["Сервопривод", "Шаговый"])
        text = self.brain.deliverable("p1")["markdown"]
        self.assertIn("варианты: Сервопривод, Шаговый", text)

        self.brain.answer_human("p1", question["id"], "Берём сервопривод.",
                                chosen="servo", reason="точность")
        report = self.brain.progress_report("p1")
        self.assertEqual(report["open_questions"], [])
        self.assertEqual([item["title"] for item in report["rejected_options"]],
                         ["Шаговый"])
        text = self.brain.deliverable("p1")["markdown"]
        self.assertIn("## Отклонённые варианты", text)
        self.assertIn("Шаговый — trade-off: шумно", text)
        self.assertIn("## Решения", text)

    def test_next_steps_agree_with_the_count(self):
        draft = self.brain.draft_spec("p1", "Собрать узел")
        self.brain.apply_spec("p1", draft["draft_id"])
        for _ in range(2):
            self.brain.memory.ask_question("p1", "Вопрос?")
        steps = self.brain.progress_report("p1")["next_steps"]
        self.assertIn("Ответить на 2 открытых вопроса", steps)
        self.assertIn("Проверить 1 критерий приёмки", steps)

    def test_a_deliverable_does_not_leak_between_projects(self):
        self.brain.ensure_project("p2", "Другой")
        saved = self.brain.deliverable("p1", save=True)
        self.assertEqual(
            [item for item in self.brain.memory.recall(project_id="p2",
                                                       kind="artifact")], [])
        self.assertEqual(self.brain.deliverable("p2")["sha256"] != saved["sha256"], True)


if __name__ == "__main__":
    unittest.main()
