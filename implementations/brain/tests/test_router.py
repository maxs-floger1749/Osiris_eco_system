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


class HealthResetTestCase(unittest.TestCase):
    def _router(self):
        config = support.BrainConfig(providers=(support.ProviderSpec(
            name="sim", kind="openai_compatible", model="sim-1",
            base_url="http://sim.local/v1",
            capabilities=support.ALL_CAPABILITIES),))
        router = support.ModelRouter(config.providers, transport=lambda *a, **k: {})
        return router

    def test_reset_health_clears_cool_down(self):
        router = self._router()
        for _ in range(3):
            router._record_failure("sim", "boom")
        self.assertFalse(router.health_snapshot()["sim"]["available"])
        snapshot = router.reset_health()
        self.assertTrue(snapshot["sim"]["available"])
        self.assertEqual(snapshot["sim"]["failures"], 0)
        self.assertEqual(snapshot["sim"]["last_error"], "")

    def test_reset_health_rejects_unknown_provider(self):
        router = self._router()
        with self.assertRaises(KeyError):
            router.reset_health("ghost")


class CostAwareRoutingTestCase(unittest.TestCase):
    def _router(self, transport, preference="free_first"):
        providers = (
            ProviderSpec(name="cloud", kind="openai_compatible", model="big-1",
                         base_url="http://cloud.local/v1", api_key="k",
                         capabilities=("reasoning",), cost_per_1k_tokens=2.0),
            ProviderSpec(name="local", kind="openai_compatible", model="small-1",
                         base_url="http://local.local/v1",
                         capabilities=("reasoning",), cost_per_1k_tokens=0.0),
        )
        return ModelRouter(providers, transport=transport, preference=preference)

    def test_free_provider_is_preferred_when_both_are_healthy(self):
        calls: list[str] = []

        def transport(url, payload, headers, timeout, max_bytes):
            calls.append(url)
            return {"choices": [{"message": {"content": "ответ модели"}}]}

        result = self._router(transport).complete("sys", "prompt", capability="reasoning")
        self.assertTrue(result.ok)
        self.assertEqual(result.provider, "local")
        self.assertEqual(len(calls), 1)
        self.assertEqual(result.estimated_cost, 0.0)
        self.assertGreater(result.estimated_tokens, 0)

    def test_configured_order_can_be_forced(self):
        def transport(url, payload, headers, timeout, max_bytes):
            return {"choices": [{"message": {"content": "ответ модели"}}]}

        result = self._router(transport, preference="configured").complete(
            "sys", "prompt", capability="reasoning")
        self.assertEqual(result.provider, "cloud")
        self.assertGreater(result.estimated_cost, 0.0)

    def test_failed_cheap_provider_falls_back_to_the_paid_one(self):
        def transport(url, payload, headers, timeout, max_bytes):
            if "//local.local" in url:
                raise OSError("connection refused")
            return {"choices": [{"message": {"content": "ответ большой модели"}}]}

        router = self._router(transport)
        result = router.complete("sys", "prompt", capability="reasoning")
        self.assertTrue(result.ok)
        self.assertEqual(result.provider, "cloud")
        health = router.health_snapshot()
        self.assertEqual(health["local"]["failures"], 2)
        self.assertEqual(health["cloud"]["requests"], 1)
        self.assertGreater(health["cloud"]["estimated_cost"], 0.0)

    def test_unknown_preference_is_rejected(self):
        with self.assertRaises(ValueError):
            self._router(lambda *a, **k: {}, preference="cheapest")

    def test_capability_filter_respects_cost_order(self):
        router = self._router(lambda *a, **k: {})
        self.assertEqual(router.providers_for("reasoning"), ["local", "cloud"])
        self.assertEqual(router.providers_for("vision"), [])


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
        self.assertIn("no provider declares the 'reasoning' capability",
                      result.error)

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

    def test_an_empty_candidate_list_explains_itself(self):
        router = ModelRouter(providers=())
        result = router.complete("system", "prompt", capability="planning")
        self.assertFalse(result.ok)
        self.assertIn("no providers are configured", result.error)

    def test_a_missing_capability_names_the_capability(self):
        router = ModelRouter((spec("local", capabilities=("coding",)),))
        result = router.complete("system", "prompt", capability="planning")
        self.assertFalse(result.ok)
        self.assertIn("no provider declares the 'planning' capability",
                      result.error)
        self.assertIn("coding", result.error)


if __name__ == "__main__":
    unittest.main()
