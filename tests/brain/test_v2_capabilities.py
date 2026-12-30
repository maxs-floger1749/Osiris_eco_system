import tempfile
import unittest
from pathlib import Path

from core.brain.dispatcher import MultiModelDispatcher
from core.brain.self_heal import SelfHealRunner
from core.brain.voice import VoiceConfig, VoiceEngine


class BrainV2Tests(unittest.TestCase):
    def test_dispatcher_decomposes_and_delegates(self):
        seen = []

        def worker(subtask, ctx):
            seen.append((subtask.subtask_id, subtask.role, "web_evidence" in ctx))
            return f"ok:{subtask.subtask_id}"

        disp = MultiModelDispatcher(
            workers={"default": worker},
            web_fetcher=lambda q: "snippet",
        )
        rep = disp.run("Build self-heal loop", allow_web=True)
        self.assertEqual(len(rep.subtasks), 4)
        self.assertEqual(rep.errors, {})
        self.assertEqual(seen[1], ("t2_research", "researcher", True))

    def test_voice_falls_back_to_text_on_error(self):
        def broken_tts(text, cfg):
            raise RuntimeError("tts down")

        engine = VoiceEngine(VoiceConfig(provider="elevenlabs"), tts_synth=broken_tts)
        reply = engine.speak("Привет")
        self.assertEqual(reply.mode, "text-fallback")
        self.assertIsNone(reply.audio_path)
        self.assertIn("RuntimeError", reply.error or "")

    def test_self_heal_detects_syntax_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad = root / "bad.py"
            bad.write_text("def broken(:\n    pass\n", encoding="utf-8")
            runner = SelfHealRunner(root)
            res = runner.diagnose_python_syntax(["bad.py"])
            self.assertEqual(len(res), 1)
            self.assertFalse(res[0].ok)


if __name__ == "__main__":
    unittest.main()
