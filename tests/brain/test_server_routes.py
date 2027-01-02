import importlib.util
import os
import unittest
from unittest.mock import patch

from core.brain.server_auth import AuthError, TokenAuthPolicy
from core.brain.voice import VoiceConfig, VoiceEngine

HAS_FASTAPI = importlib.util.find_spec("fastapi") is not None


class ServerRoutesTests(unittest.TestCase):
    def test_token_auth_policy_enforces_bearer(self):
        policy = TokenAuthPolicy(env_var="OSIRIS_BRAIN_TOKEN", allow_dev_loopback=False)
        with patch.dict(os.environ, {"OSIRIS_BRAIN_TOKEN": "top-secret"}):
            with self.assertRaises(AuthError):
                policy.require_bearer(None)
            with self.assertRaises(AuthError):
                policy.require_bearer("Bearer wrong")
            policy.require_bearer("Bearer top-secret")

    @unittest.skipUnless(HAS_FASTAPI, "fastapi is not installed in current test venv")
    def test_server_voice_speak_returns_fallback_text(self):
        from core.brain import server

        with patch.dict(os.environ, {"OSIRIS_BRAIN_TOKEN": "top-secret"}):
            out = server.voice_speak(
                server.SpeakRequest(text="Готов"),
                authorization="Bearer top-secret",
            )
            self.assertEqual(out["mode"], "text-fallback")
            self.assertEqual(out["text"], "Готов")

    def test_voice_engine_fallback_without_fastapi(self):
        engine = VoiceEngine(VoiceConfig(provider="text-fallback"))
        reply = engine.speak("Готов")
        self.assertEqual(reply.mode, "text-fallback")
        self.assertEqual(reply.text, "Готов")


if __name__ == "__main__":
    unittest.main()
