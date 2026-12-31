"""Provider benchmark and routing evaluation."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from implementations.brain.benchmark import (  # noqa: E402
    BenchmarkTask,
    DEFAULT_TASKS,
    run_benchmark,
)
from implementations.brain.config import ProviderSpec  # noqa: E402
from implementations.brain.router import ModelRouter, RouterError  # noqa: E402

GOOD = {
    "planning": "Шаг 1: снять дамп. Шаг 2: восстановить во временную базу. "
                "Шаг 3: сравнить контрольные суммы и записать результат.",
    "coding": "Деление на ноль: в f(x) знаменатель равен нулю, нужно проверить "
              "x != 0 и поднять ValueError вместо исключения.",
    "reasoning": "SQLite проще и работает офлайн, Postgres мощнее для "
                 "многопользовательских нагрузок; для офлайн-приложения "
                 "достаточно SQLite.",
    "research": "Детерминированная симуляция повторяет один и тот же прогон "
                "при одинаковых входах, поэтому результат можно сравнивать.",
    "verification": "Неверно: бесплатность не гарантирована, лимиты и "
                    "условия задаёт провайдер.",
}
STUB = "TODO: implement later. as an ai language model I cannot help."


def _spec(name: str, cost: float, capabilities=("reasoning", "planning", "coding",
                                                "research", "verification")):
    return ProviderSpec(name=name, kind="openai_compatible", model=f"{name}-1",
                        base_url=f"http://{name}.test/v1", api_key="k",
                        capabilities=capabilities, cost_per_1k_tokens=cost)


def _transport_for(answers):
    def transport(url, payload, headers, timeout, max_bytes):
        capability = payload["messages"][-1]["content"]
        text = answers.get(capability, STUB)
        return {"choices": [{"message": {"content": text}}]}
    return transport


def _routed_transport():
    """Route the fixed benchmark prompts to good answers, anything else to a stub."""
    def transport(url, payload, headers, timeout, max_bytes):
        prompt = payload["messages"][-1]["content"]
        for task in DEFAULT_TASKS:
            if task.prompt == prompt:
                return {"choices": [{"message": {"content": GOOD[task.capability]}}]}
        return {"choices": [{"message": {"content": STUB}}]}
    return transport


class BenchmarkTestCase(unittest.TestCase):
    def test_good_provider_scores_full_marks(self):
        router = ModelRouter((_spec("good", 0.0),), transport=_routed_transport())
        report = run_benchmark(router)
        self.assertTrue(report["ok"])
        self.assertEqual(report["best"], "good")
        self.assertEqual(report["providers"][0]["pass_rate"], 1.0)
        self.assertEqual(report["providers"][0]["total"], len(DEFAULT_TASKS))

    def test_stub_provider_fails_every_task(self):
        router = ModelRouter((_spec("stub", 0.0),),
                             transport=_transport_for({}))
        report = run_benchmark(router)
        self.assertFalse(report["ok"])
        provider = report["providers"][0]
        self.assertEqual(provider["passed"], 0)
        for item in provider["results"]:
            self.assertFalse(item["ok"])
            self.assertTrue(any("stub marker" in reason for reason in item["reasons"]),
                            item)

    def test_ranking_prefers_quality_then_cost(self):
        def transport(url, payload, headers, timeout, max_bytes):
            prompt = payload["messages"][-1]["content"]
            answer = STUB
            if "cheap" in url:
                for task in DEFAULT_TASKS:
                    if task.prompt == prompt:
                        answer = GOOD[task.capability]
            return {"choices": [{"message": {"content": answer}}]}
        router = ModelRouter((_spec("cheap", 0.0), _spec("premium", 5.0)),
                             transport=transport)
        report = run_benchmark(router)
        self.assertEqual(report["ranking"], ["cheap", "premium"])
        cheap, premium = report["providers"]
        self.assertEqual(cheap["passed"], len(DEFAULT_TASKS))
        self.assertEqual(premium["passed"], 0)
        self.assertGreater(premium["cost"], cheap["cost"])

    def test_cost_and_latency_are_measured(self):
        router = ModelRouter((_spec("paid", 2.0),), transport=_routed_transport())
        provider = run_benchmark(router)["providers"][0]
        self.assertGreater(provider["cost"], 0.0)
        self.assertGreater(provider["tokens"], 0)
        self.assertGreaterEqual(provider["avg_latency_ms"], 0.0)

    def test_missing_provider_is_rejected(self):
        router = ModelRouter((_spec("only", 0.0),), transport=_routed_transport())
        with self.assertRaises(RouterError):
            run_benchmark(router, providers=["ghost"])

    def test_no_providers_is_rejected(self):
        with self.assertRaises(RouterError):
            run_benchmark(ModelRouter(()))

    def test_empty_suite_is_rejected(self):
        router = ModelRouter((_spec("only", 0.0),), transport=_routed_transport())
        with self.assertRaises(ValueError):
            run_benchmark(router, tasks=())

    def test_task_evaluation_is_deterministic(self):
        task = BenchmarkTask("t", "coding", "p", required_terms=("sqlite",),
                             min_chars=20)
        self.assertEqual(task.evaluate("SQLite достаточно для офлайн-запуска."),
                         (True, []))
        ok, reasons = task.evaluate("коротко")
        self.assertFalse(ok)
        self.assertEqual(len(reasons), 2)


if __name__ == "__main__":
    unittest.main()
