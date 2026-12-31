"""The legacy assistant facade, exercised against a real Brain on a temp database."""
import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
for path in (str(HERE), str(ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from assistant_core import AssistantUnavailable  # noqa: E402
from facade import AssistantFacade  # noqa: E402
from implementations.brain.config import BrainConfig  # noqa: E402
from implementations.brain.orchestrator import BrainCore  # noqa: E402


def run(coroutine):
    return asyncio.run(coroutine)


class AssistantFacadeTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        config = BrainConfig(root_dir=self.dir, sqlite_path=self.dir / "brain.db",
                             offline=True, providers=(), require_auth=False,
                             sandbox_enabled=False)
        self.brain = BrainCore(config=config)
        self.facade = AssistantFacade(brain=self.brain)

    def tearDown(self):
        self.temp.cleanup()

    def test_the_facade_imports_and_answers_a_command(self):
        result = run(self.facade.handle_command("Как дела с проектом?"))
        self.assertIn("answer", result)
        self.assertTrue(result["answer"])
        self.assertEqual(result["profile"], "default")
        self.assertEqual(result["language"], "ru")

    def test_stored_knowledge_wins_over_the_model(self):
        run(self.facade.add_knowledge("который час", "Сейчас полдень"))
        result = run(self.facade.handle_command("Скажи, который час?"))
        self.assertEqual(result["source"], "knowledge")
        self.assertEqual(result["answer"], "Сейчас полдень")

    def test_notes_survive_a_restart_and_deletion_is_recorded(self):
        run(self.facade.create_note("План", "Написать отчёт"))
        restarted = AssistantFacade(brain=BrainCore(config=self.brain.config))
        notes = run(restarted.get_notes())
        self.assertEqual([note["title"] for note in notes], ["План"])
        self.assertEqual(run(restarted.delete_note("План")), {"ok": True,
                                                              "deleted": 1})
        markers = self.brain.memory.recall(limit=10, project_id="assistant",
                                           kind="note_deleted")
        self.assertEqual(len(markers), 1)
        self.assertEqual([note["title"] for note in run(restarted.get_notes())],
                         ["План"])

    def test_reminders_alarms_and_events_are_kept(self):
        run(self.facade.set_reminder("Позвонить", "2026-01-01 09:00"))
        run(self.facade.set_alarm("2026-01-01 07:00"))
        run(self.facade.create_calendar_event("Встреча", "2026-01-02 10:00"))
        reminders = run(self.facade.get_reminders())
        self.assertEqual(reminders[0]["text"], "Позвонить")
        self.assertEqual(reminders[0]["time"], "2026-01-01 09:00")
        events = run(self.facade.get_calendar_events())
        self.assertEqual(events[0]["name"], "Встреча")

    def test_empty_input_is_refused_rather_than_stored(self):
        with self.assertRaises(ValueError):
            run(self.facade.handle_command("   "))
        with self.assertRaises(ValueError):
            run(self.facade.create_note("", "текст"))
        with self.assertRaises(ValueError):
            run(self.facade.set_reminder("", "сейчас"))

    def test_switching_profile_and_language_is_visible_in_the_answer(self):
        self.assertEqual(self.facade.switch_profile("analytical"),
                         {"ok": True, "profile": "analytical"})
        self.assertEqual(self.facade.switch_language("en"),
                         {"ok": True, "language": "en"})
        result = run(self.facade.handle_command("Статус"))
        self.assertEqual(result["profile"], "analytical")
        self.assertEqual(result["language"], "en")

    def test_audio_capture_says_it_is_unavailable(self):
        from assistant_core import AssistantUnavailable

        with self.assertRaises(AssistantUnavailable):
            run(self.facade.record_audio_text())

    def test_the_knowledge_file_is_imported_once(self):
        path = self.dir / "knowledge.json"
        path.write_text(json.dumps({"привет": "Здравствуйте!"},
                                   ensure_ascii=False), encoding="utf-8")
        AssistantFacade(brain=self.brain, knowledge_file=str(path))
        second = AssistantFacade(brain=self.brain, knowledge_file=str(path))
        rows = self.brain.memory.recall(limit=50, project_id="assistant",
                                        kind="knowledge")
        self.assertEqual(len(rows), 1)
        result = run(second.handle_command("привет"))
        self.assertEqual(result["answer"], "Здравствуйте!")



    def test_voice_capability_is_reported_before_it_is_used(self):
        status = self.facade.voice_status()
        self.assertFalse(status["available"])
        self.assertIn("text commands work", status["reason"])

    def test_a_voice_attempt_raises_one_typed_error(self):
        with self.assertRaises(AssistantUnavailable):
            run(self.facade.record_audio_text())

    def test_text_commands_still_work_after_a_voice_failure(self):
        with self.assertRaises(AssistantUnavailable):
            run(self.facade.record_audio_text())
        result = run(self.facade.handle_command("Как дела с проектом?"))
        self.assertTrue(result["answer"])

    def test_a_broken_voice_backend_cannot_crash_the_facade(self):
        async def broken() -> str:
            raise RuntimeError("microphone device disappeared")

        self.facade.assistant.record_audio_text = broken
        with self.assertRaises(AssistantUnavailable) as caught:
            run(self.facade.record_audio_text())
        self.assertIn("microphone device disappeared", str(caught.exception))
        self.assertTrue(run(self.facade.handle_command("Напомни про отчёт"))["answer"])


if __name__ == "__main__":
    unittest.main()
