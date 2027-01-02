"""Cost estimation and budget modelling."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.benchmark import BenchmarkTask  # noqa: E402
from implementations.brain.config import ProviderSpec  # noqa: E402
from implementations.brain.economics import (  # noqa: E402
    CostAssumptions,
    budget_vs_ledger,
    affordable_tasks,
    compare_providers,
    estimate_plan,
    estimate_task_tokens,
    project_budget,
)
from implementations.brain.plan import Plan, PlannedTask  # noqa: E402


def _provider(name: str, cost: float) -> ProviderSpec:
    return ProviderSpec(name=name, kind="openai_compatible", model=f"{name}-1",
                        base_url=f"http://{name}.test/v1", api_key="k",
                        cost_per_1k_tokens=cost)


def _plan() -> Plan:
    return Plan(goal="g", summary="s", source="test", tasks=(
        PlannedTask("t1", "analysis", "Проанализировать требования"),
        PlannedTask("t2", "coding", "Написать код", depends_on=("t1",)),
    ))


class EconomicsTestCase(unittest.TestCase):
    def test_assumptions_are_validated(self):
        with self.assertRaises(ValueError):
            CostAssumptions(retry_factor=0.5)
        with self.assertRaises(ValueError):
            CostAssumptions(output_tokens_per_task=-1)
        with self.assertRaises(ValueError):
            CostAssumptions(human_review_minutes=-1)

    def test_estimate_grows_with_price_and_retries(self):
        cheap = estimate_plan(_plan(), _provider("cheap", 0.0))
        paid = estimate_plan(_plan(), _provider("paid", 2.0))
        self.assertEqual(cheap["total_cost"], 0.0)
        self.assertGreater(paid["total_cost"], 0.0)
        retried = estimate_plan(_plan(), _provider("paid", 2.0),
                                CostAssumptions(retry_factor=2.0))
        self.assertGreater(retried["total_cost"], paid["total_cost"])

    def test_estimate_lists_every_task(self):
        estimate = estimate_plan(_plan(), _provider("paid", 1.0))
        self.assertEqual([item["task_id"] for item in estimate["tasks"]],
                         ["t1", "t2"])
        self.assertEqual(estimate["total_tokens"],
                         sum(item["tokens"] for item in estimate["tasks"]))

    def test_affordable_tasks_reports_shortfall(self):
        estimate = estimate_plan(_plan(), _provider("paid", 100.0))
        inside = affordable_tasks(estimate, 10.0)
        self.assertFalse(inside["fits"])
        self.assertLess(inside["affordable_tasks"], estimate["total_tasks"])
        self.assertGreater(inside["shortfall"], 0.0)
        generous = affordable_tasks(estimate, estimate["total_cost"])
        self.assertTrue(generous["fits"])
        self.assertEqual(generous["shortfall"], 0.0)
        with self.assertRaises(ValueError):
            affordable_tasks(estimate, -1.0)

    def test_compare_providers_prefers_cheapest_successful_task(self):
        tasks = (BenchmarkTask("t", "coding", "Напиши функцию"),)
        rows = compare_providers(tasks, (_provider("paid", 4.0),
                                         _provider("free", 0.0)))
        self.assertEqual([item["provider"] for item in rows], ["free", "paid"])
        self.assertEqual(rows[0]["cost_per_successful_task"], 0.0)

    def test_failing_provider_has_no_success_price(self):
        tasks = (BenchmarkTask("t", "coding", "Напиши функцию"),)
        rows = compare_providers(tasks, (_provider("bad", 1.0),),
                                 observed={"bad": {"pass_rate": 0.0, "tokens": 100}})
        self.assertIsNone(rows[0]["cost_per_successful_task"])

    def test_measured_data_is_used_when_available(self):
        tasks = (BenchmarkTask("t", "coding", "Напиши функцию"),)
        rows = compare_providers(tasks, (_provider("paid", 1.0),),
                                 observed={"paid": {"pass_rate": 0.5, "tokens": 400}})
        row = rows[0]
        self.assertEqual(row["source"], "measured")
        self.assertEqual(row["tokens_per_task"], 400)
        self.assertAlmostEqual(row["cost_per_successful_task"], 0.8, places=6)

    def test_invalid_pass_rate_is_rejected(self):
        with self.assertRaises(ValueError):
            compare_providers((BenchmarkTask("t", "coding", "p"),),
                              (_provider("paid", 1.0),),
                              observed={"paid": {"pass_rate": 2.0}})

    def test_project_budget_uses_recorded_spend(self):
        with tempfile.TemporaryDirectory() as tmp:
            brain = support.make_brain(Path(tmp) / "brain.db")
            brain.ensure_project("p1")
            brain.store.record_usage("p1", "sim", 100, 0.25)
            report = project_budget(brain.store, "p1", budget=1.0)
            self.assertAlmostEqual(report["spent"]["cost"], 0.25)
            self.assertAlmostEqual(report["remaining"], 0.75)
            self.assertFalse(report["over_budget"])
            tight = project_budget(brain.store, "p1", budget=0.1)
            self.assertTrue(tight["over_budget"])

    def test_budget_is_compared_with_booked_costs_not_with_estimates(self):
        with tempfile.TemporaryDirectory() as tmp:
            brain = support.make_brain(Path(tmp) / "brain.db")
            brain.ensure_project("shop")
            brain.record_money("shop", "expense", 250)
            brain.record_money("shop", "infrastructure", 100)
            brain.record_money("shop", "revenue", 1000)
            brain.store.record_usage("shop", "sim", 100, 0.25)
            report = brain.budget("shop", 1000)
            ledger = report["ledger"]
            self.assertEqual(ledger["booked_spend"], 350.0)
            self.assertEqual(ledger["remaining"], 650.0)
            self.assertEqual(ledger["spent_percent"], 35.0)
            self.assertEqual(ledger["metered_model_spend"]["cost"], 0.25)
            self.assertFalse(ledger["metered_model_spend"]["included_in_booked"])
            self.assertFalse(ledger["over_budget"])
            self.assertIn("в бюджет не зачтено", report["text"])

    def test_an_over_budget_project_is_reported_as_over_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            brain = support.make_brain(Path(tmp) / "brain.db")
            brain.ensure_project("shop")
            brain.record_money("shop", "expense", 500)
            report = brain.budget("shop", 300)
            self.assertTrue(report["ledger"]["over_budget"])
            self.assertEqual(report["ledger"]["remaining"], -200.0)
            self.assertIn("БЮДЖЕТ ПРЕВЫШЕН", report["text"])

    def test_another_currency_is_named_but_not_compared(self):
        with tempfile.TemporaryDirectory() as tmp:
            brain = support.make_brain(Path(tmp) / "brain.db")
            brain.ensure_project("shop")
            brain.record_money("shop", "expense", 250, currency="RUB")
            brain.record_money("shop", "expense", 40, currency="USD")
            report = brain.budget("shop", 1000, currency="RUB")
            ledger = report["ledger"]
            self.assertEqual(ledger["booked_spend"], 250.0)
            self.assertEqual(ledger["other_currencies_not_compared"], ["USD"])
            self.assertIn("не сравнивались другие валюты: USD", report["text"])

    def test_a_budget_without_booked_costs_reports_zero_spend(self):
        statement = {"currencies": []}
        result = budget_vs_ledger(statement, budget=100.0, currency="rub",
                                  metered_cost=0.0, metered_basis="estimate")
        self.assertEqual(result["currency"], "RUB")
        self.assertEqual(result["booked_spend"], 0.0)
        self.assertEqual(result["remaining"], 100.0)

    def test_an_empty_currency_is_refused(self):
        with self.assertRaises(ValueError):
            budget_vs_ledger({"currencies": []}, budget=1.0, currency="",
                             metered_cost=0.0, metered_basis="estimate")

    def test_task_token_estimate_counts_payload(self):
        small = estimate_task_tokens("t")
        large = estimate_task_tokens("t", {"body": "x" * 400})
        self.assertGreater(large, small)


if __name__ == "__main__":
    unittest.main()
