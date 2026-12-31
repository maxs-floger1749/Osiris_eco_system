import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.config import ProviderSpec  # noqa: E402
from implementations.brain.router import (  # noqa: E402
    ModelRouter,
    RouterError,
    validated_endpoint,
)


def spec(name, capabilities=("reasoning",)):
    return ProviderSpec(name=name, kind="openai_compatible", model="m",
                        base_url=f"http://{name}.local/v1",
                        capabilities=capabilities)


class RouterTestCase(unittest.TestCase):
    def test_falls_back_to_the_next_healthy_provider(self):
        first = support.ScriptedTransport([RouterError("boom"), RouterError("boom")])
        second = support.ScriptedTransport(["резервный ответ"])
        router = ModelRouter((spec("primary"), spec("backup")))
        router._adapters["primary"]._transport = first
        router._adapters["backup"]._transport = second
        result = router.complete("system", "prompt")
        self.assertTrue(result.ok)
        self.assertEqual(result.provider, "backup")
        self.assertEqual(result.text, "резервный ответ")
        self.assertEqual(len(first.calls), 2)

    def test_capability_routing_skips_incompatible_providers(self):
        router = support.make_router(capabilities=("coding",))
        self.assertEqual(router.providers_for("reasoning"), [])
        self.assertEqual(router.providers_for("coding"), ["fake"])
        result = router.complete("s", "p", capability="reasoning")
        self.assertFalse(result.ok)
        self.assertIn("No providers", result.error)

    def test_repeated_failures_cool_a_provider_down(self):
        transport = support.ScriptedTransport([RouterError("down")] * 6)
        router = ModelRouter((spec("flaky"),), transport=transport,
                             failure_threshold=2, cool_down_sec=120)
        router.complete("s", "p")
        self.assertFalse(router.health_snapshot()["flaky"]["available"])
        second = router.complete("s", "p")
        self.assertFalse(second.ok)
        self.assertIn("cooling down", second.error)
        self.assertEqual(len(transport.calls), 2)

    def test_all_providers_failing_returns_structured_error(self):
        router = ModelRouter((spec("only"),),
                             transport=support.ScriptedTransport([RouterError("x")] * 2))
        result = router.complete("s", "p")
        self.assertFalse(result.ok)
        self.assertIn("only", result.error)
        self.assertEqual(result.provider, "local-heuristic")

    def test_endpoint_validation_blocks_unsafe_urls(self):
        self.assertEqual(validated_endpoint("http://127.0.0.1:11434/v1/"),
                         "http://127.0.0.1:11434/v1")
        for unsafe in ("file:///etc/passwd", "javascript:alert(1)",
                       "http://user:pass@host/v1", "https://host/v1?token=1",
                       "https://host/v1#fragment", "ftp://host/v1"):
            with self.assertRaises(ValueError):
                validated_endpoint(unsafe)

    def test_invalid_provider_configuration_is_not_routable(self):
        broken = ProviderSpec(name="broken", kind="openai_compatible", model="m",
                              base_url="file:///tmp/x")
        router = ModelRouter((broken,))
        self.assertEqual(router.adapter_names(), [])
        self.assertFalse(router.complete("s", "p").ok)

    def test_empty_prompt_is_rejected(self):
        with self.assertRaises(ValueError):
            support.make_router().complete("system", "  ")

    def test_gemini_adapter_parses_candidates(self):
        def transport(url, payload, headers, timeout, max_bytes):
            self.assertIn(":generateContent", url)
            return {"candidates": [{"content": {"parts": [{"text": "gemini text"}]}}]}
        gemini = ProviderSpec(name="g", kind="gemini", model="gemini-2.5-flash",
                              base_url="https://generativelanguage.googleapis.com/v1beta",
                              api_key="key", capabilities=("reasoning",))
        router = ModelRouter((gemini,), transport=transport)
        result = router.complete("s", "p")
        self.assertTrue(result.ok)
        self.assertEqual(result.text, "gemini text")


if __name__ == "__main__":
    unittest.main()
