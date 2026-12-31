import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from osiris_autonomous_developer.ai_engine import (
    AIConfig, AIProviderError, GeminiTextProvider,
)


class FakeResponse:
    def __init__(self, payload):
        self.raw = json.dumps(payload).encode()
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self, size=-1):
        return self.raw if size < 0 else self.raw[:size]


class AIEngineTests(unittest.TestCase):
    def test_extracts_text_without_executing_it(self):
        requests = []
        def opener(request, timeout):
            requests.append(request)
            return FakeResponse({
                "candidates": [{"content": {"parts": [{"text": "proposal only"}]}}]
            })
        provider = GeminiTextProvider(
            AIConfig("gemini", "gemini-2.5-flash"), "fake-key", opener
        )
        self.assertEqual(provider.generate("Analyze this task"), "proposal only")
        self.assertEqual(requests[0].method, "POST")
        self.assertNotIn("fake-key", requests[0].full_url)
        self.assertEqual(requests[0].get_header("X-goog-api-key"), "fake-key")

    def test_rejects_empty_prompt(self):
        provider = GeminiTextProvider(AIConfig("gemini", "gemini-2.5-flash"),
                                      "fake-key", lambda *a, **k: self.fail())
        with self.assertRaises(ValueError):
            provider.generate(" ")

    def test_rejects_missing_key(self):
        with self.assertRaises(ValueError):
            GeminiTextProvider(AIConfig("gemini", "gemini-2.5-flash"), "")


if __name__ == "__main__":
    unittest.main()
