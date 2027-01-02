"""Clarification with the human, and discussion of alternative designs."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.dialogue import Dialogue, DialogueError  # noqa: E402

OPTIONS = [
    {"key": "servo", "title": "Сервопривод", "tradeoff": "дорого, точно"},
    {"key": "stepper", "title": "Шаговый", "tradeoff": "дешевле, шумно"},
]


class DialogueTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.brain = support.make_brain(Path(self.temp.name) / "brain.db")
        self.brain.ensure_project("p1", "Проект")
        self.dialogue = Dialogue(self.brain.store, self.brain.memory)

    def tearDown(self):
        self.temp.cleanup()

    def _ask(self, **kwargs):
        return self.brain.ask_human("p1", "Какой привод ставим?", **kwargs)

    def test_a_plain_question_keeps_its_reason_and_closes_with_an_answer(self):
        question = self._ask(because="нужен для критерия вылета")
        self.assertEqual(question["status"], "open")
        self.assertEqual(question["because"], "нужен для критерия вылета")
        self.assertEqual(question["options"], [])
        answered = self.brain.answer_human("p1", question["id"],
                                           "Пока не решили, нужен расчёт момента.")
        self.assertEqual(answered["status"], "answered")
        self.assertIn("расчёт момента", answered["resolution"])
        self.assertIsNone(answered["decision_id"])
        threads = self.brain.dialogue_threads("p1")
        self.assertEqual(threads["open"], [])
        self.assertEqual(len(threads["answered"]), 1)
        self.assertFalse(threads["blocked"])

    def test_the_answer_lives_on_the_question_so_they_cannot_drift(self):
        question = self._ask()
        self.brain.answer_human("p1", question["id"], "Берём сервопривод.")
        stored = self.dialogue.question("p1", question["id"])
        self.assertEqual(stored["status"], "answered")
        self.assertEqual(stored["resolution"], "Берём сервопривод.")
        self.assertEqual(self.brain.memory.list_open_questions("p1"), [])

    def test_choosing_an_option_records_a_decision_and_the_rejections(self):
        question = self._ask(options=OPTIONS)
        answered = self.brain.answer_human(
            "p1", question["id"], "Берём сервопривод: нужна точность.",
            chosen="servo", reason="Точность важнее цены")
        self.assertIsNotNone(answered["decision_id"])
        decisions = self.brain.memory.list_decisions("p1")
        decision = [item for item in decisions
                    if item["id"] == answered["decision_id"]][0]
        self.assertIn("Сервопривод", decision["decision"])
        self.assertIn("Шаговый", decision["alternatives"])
        self.assertIn("точно", decision["rationale"])
        self.assertEqual(decision["reason"], "Точность важнее цены")

        rejected = self.brain.memory.list_spec("p1", kind="rejected_option")
        self.assertEqual([item["title"] for item in rejected], ["Шаговый"])
        self.assertIn("шумно", rejected[0]["detail"])
        self.assertIn("rejected in favour of Сервопривод", rejected[0]["detail"])
        self.assertEqual(rejected[0]["status"], "standing")

    def test_rejecting_every_option_needs_a_reason_and_keeps_no_decision(self):
        question = self._ask(options=OPTIONS)
        with self.assertRaises(DialogueError) as caught:
            self.brain.answer_human("p1", question["id"], "Ни один не годится.",
                                    chosen=None)
        self.assertIn("needs a reason", str(caught.exception))
        self.assertEqual(self.dialogue.question("p1", question["id"])["status"],
                         "open")

        answered = self.brain.answer_human(
            "p1", question["id"], "Ни один не годится: нужен линейный привод.",
            reason="оба не держат момент")
        self.assertIsNone(answered["decision_id"])
        rejected = self.brain.memory.list_spec("p1", kind="rejected_option")
        self.assertEqual(len(rejected), 2)
        self.assertTrue(all("rejected: оба не держат момент" in item["detail"]
                            for item in rejected))

    def test_an_unknown_option_is_refused_by_name(self):
        question = self._ask(options=OPTIONS)
        with self.assertRaises(DialogueError) as caught:
            self.brain.answer_human("p1", question["id"], "беру гидравлику",
                                    chosen="hydraulic")
        self.assertIn("servo", str(caught.exception))
        self.assertEqual(self.dialogue.question("p1", question["id"])["status"],
                         "open")

    def test_a_single_option_is_not_a_discussion(self):
        with self.assertRaises(DialogueError):
            self._ask(options=[{"key": "only", "title": "Единственный"}])

    def test_a_duplicate_option_key_is_refused(self):
        with self.assertRaises(DialogueError) as caught:
            self._ask(options=[{"key": "a", "title": "A"},
                               {"key": "a", "title": "B"}])
        self.assertIn("listed twice", str(caught.exception))

    def test_answering_twice_is_refused(self):
        question = self._ask()
        self.brain.answer_human("p1", question["id"], "первый ответ")
        with self.assertRaises(DialogueError) as caught:
            self.brain.answer_human("p1", question["id"], "второй ответ")
        self.assertIn("not open", str(caught.exception))
        self.assertEqual(self.dialogue.question("p1", question["id"])["resolution"],
                         "первый ответ")

    def test_only_a_question_can_be_answered(self):
        criterion = self.brain.memory.add_acceptance_criterion("p1", "Критерий")
        with self.assertRaises(DialogueError) as caught:
            self.brain.answer_human("p1", criterion, "ответ")
        self.assertIn("not a question", str(caught.exception))

    def test_an_answer_is_not_evidence_for_a_criterion(self):
        draft = self.brain.draft_spec("p1", "Собрать узел")
        applied = self.brain.apply_spec("p1", draft["draft_id"])
        question = self._ask(because=f"критерий {applied['spec_ids']['a1']}")
        self.brain.answer_human("p1", question["id"], "Да, собираем.")
        coverage = self.brain.spec_coverage("p1")
        self.assertEqual(coverage["met"], 0)
        self.assertFalse(coverage["honest"])
        self.assertEqual(coverage["pending"], 1)

    def test_the_threads_list_links_each_answer_to_its_decision(self):
        chosen_question = self._ask(options=OPTIONS)
        self.brain.answer_human("p1", chosen_question["id"], "Берём сервопривод.",
                                chosen="servo", reason="точность")
        plain = self.brain.ask_human("p1", "Когда нужен расчёт?")
        self.brain.answer_human("p1", plain["id"], "Позже.")
        threads = self.brain.dialogue_threads("p1")
        answered = {item["question"]: item for item in threads["answered"]}
        self.assertIsNotNone(answered["Какой привод ставим?"]["decision_id"])
        self.assertEqual(answered["Какой привод ставим?"]["resolution"],
                         "Берём сервопривод.")
        self.assertIsNone(answered["Когда нужен расчёт?"]["decision_id"])
        self.assertEqual(len(threads["questions"]), 2)
        self.assertEqual(len(threads["rejected_options"]), 1)

    def test_open_questions_block_the_discussion(self):
        self._ask()
        self.assertTrue(self.brain.dialogue_threads("p1")["blocked"])
        coverage = self.brain.spec_coverage("p1")
        self.assertEqual(len(coverage["blockers"]), 1)

    def test_the_conversation_is_project_scoped(self):
        self.brain.ensure_project("p2", "Другой")
        question = self._ask(options=OPTIONS)
        self.assertEqual(self.brain.dialogue_threads("p2")["questions"], [])
        with self.assertRaises(KeyError):
            self.dialogue.question("p2", question["id"])
        with self.assertRaises(KeyError):
            self.brain.answer_human("p2", question["id"], "чужой ответ")
        self.assertEqual(self.dialogue.question("p1", question["id"])["status"],
                         "open")

    def test_the_conversation_is_audited_and_survives_a_restart(self):
        question = self._ask(options=OPTIONS)
        self.brain.answer_human("p1", question["id"], "Берём сервопривод.",
                                chosen="servo", reason="точность")
        events = [item["event_type"] for item in self.brain.store.audit_events("p1")]
        self.assertIn("question_asked", events)
        self.assertIn("question_answered", events)
        self.assertTrue(self.brain.store.verify_audit_chain())

        reopened = support.make_brain(Path(self.temp.name) / "brain.db")
        threads = reopened.dialogue_threads("p1")
        self.assertEqual(threads["answered"][0]["resolution"], "Берём сервопривод.")
        self.assertIsNotNone(threads["answered"][0]["decision_id"])
        self.assertEqual(len(threads["rejected_options"]), 1)
        self.assertTrue(reopened.store.verify_audit_chain())


class DialogueCliTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"

    def tearDown(self):
        self.temp.cleanup()

    def _json(self, text):
        import json
        return json.loads(text)

    def _run(self, *args):
        import contextlib
        import io

        from implementations.brain.cli import main
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--db", str(self.db), "--offline", *args])
        return code, out.getvalue()

    def test_ask_choose_and_read_the_threads(self):
        code, _ = self._run("init", "arm", "--name", "Arm")
        self.assertEqual(code, 0)
        code, out = self._run(
            "dialogue", "arm", "--ask", "Какой привод?",
            "--because", "влияет на момент",
            "--option", "servo=Сервопривод:дорого, точно",
            "--option", "stepper=Шаговый:дешевле, шумно")
        self.assertEqual(code, 0)
        asked = self._json(out)
        self.assertEqual([item["key"] for item in asked["options"]],
                         ["servo", "stepper"])
        self.assertEqual(asked["options"][0]["tradeoff"], "дорого, точно")

        code, out = self._run("dialogue", "arm", "--answer", str(asked["id"]),
                              "--text", "Берём сервопривод.", "--choose", "servo",
                              "--reason", "точность")
        self.assertEqual(code, 0)
        answered = self._json(out)
        self.assertEqual(answered["status"], "answered")
        self.assertIsNotNone(answered["decision_id"])

        code, out = self._run("dialogue", "arm", "--threads")
        self.assertEqual(code, 0)
        threads = self._json(out)
        self.assertEqual(threads["open"], [])
        self.assertEqual(len(threads["rejected_options"]), 1)

    def test_a_bad_choice_exits_two_with_a_message(self):
        self._run("init", "arm", "--name", "Arm")
        _, out = self._run("dialogue", "arm", "--ask", "Какой привод?",
                           "--option", "servo=Сервопривод",
                           "--option", "stepper=Шаговый")
        question_id = self._json(out)["id"]
        code, _ = self._run("dialogue", "arm", "--answer", str(question_id),
                            "--text", "беру гидравлику", "--choose", "hydraulic")
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
