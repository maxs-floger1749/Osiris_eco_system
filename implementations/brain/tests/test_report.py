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


if __name__ == "__main__":
    unittest.main()
