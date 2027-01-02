"""Cost accounting and hard project spend quotas."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.config import BrainConfig, ProviderSpec  # noqa: E402
from implementations.brain.orchestrator import BrainCore  # noqa: E402
from implementations.brain.plan import Plan, PlannedTask  # noqa: E402
from implementations.brain.router import ModelRouter  # noqa: E402

PAID_CAPABILITIES = ("reasoning", "planning", "coding", "research",
                     "verification", "summarization")


def paid_brain(db_path: Path, quota: float) -> BrainCore:
    providers = (
        ProviderSpec(name="fake", kind="openai_compatible", model="fake-1",
                     base_url="http://fake.local/v1", capabilities=PAID_CAPABILITIES,
                     cost_per_1k_tokens=5.0),
    )
    router = ModelRouter(providers,
                         transport=support.static_transport(
                             "Подробный ответ модели: подтверждённые данные, расчёты и гипотезы."))
    config = BrainConfig(
        sqlite_path=db_path,
        providers=router.providers,
        max_parallel=1,
        max_attempts=1,
        backoff_seconds=0.0,
        max_tasks_per_run=20,
        max_plan_tasks=6,
        auth_token="test-token",
        require_auth=True,
        max_cost_per_project=quota,
    )
    return BrainCore(config=config, router=router)


def single_task_plan(title: str = "Анализ задачи") -> Plan:
    return Plan(goal="Цель", summary="Одна задача", source="test", tasks=(
        PlannedTask("t1", "analysis", title),),)


class UsageTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"

    def tearDown(self):
        self.temp.cleanup()

    def test_successful_model_call_records_tokens_and_cost(self):
        brain = paid_brain(self.db, quota=0.0)
        brain.submit_goal("alpha", "Цель", plan=single_task_plan())
        run = brain.run("alpha")
        self.assertEqual(run["completed"], 1, run)

        usage = brain.store.usage_summary("alpha")
        self.assertEqual(usage["requests"], 1)
        self.assertGreater(usage["tokens"], 0)
        self.assertGreater(usage["cost"], 0.0)
        self.assertEqual(usage["by_provider"][0]["provider"], "fake")
        self.assertEqual(brain.project_status("alpha")["usage"]["requests"], 1)
        self.assertEqual(brain.metrics("alpha")["usage"]["cost"], usage["cost"])

    def test_the_exact_model_is_recorded_with_the_spend(self):
        brain = paid_brain(self.db, quota=0.0)
        brain.submit_goal("alpha", "Цель", plan=single_task_plan())
        self.assertEqual(brain.run("alpha")["completed"], 1)
        usage = brain.store.usage_summary("alpha")
        self.assertEqual(usage["by_model"][0]["model"], "fake-1")
        self.assertEqual(usage["by_model"][0]["provider"], "fake")
        self.assertEqual(usage["by_model"][0]["requests"], 1)
        evidence = brain.store.get_task("alpha", "t1")["result"]["evidence"]
        self.assertEqual(evidence[0]["model"], "fake-1")

    def test_quota_stops_the_run_before_the_next_task(self):
        brain = paid_brain(self.db, quota=0.000001)
        brain.submit_goal("alpha", "Цель", plan=Plan(
            goal="Цель", summary="Две задачи", source="test", tasks=(
                PlannedTask("t1", "analysis", "Первый анализ"),
                PlannedTask("t2", "analysis", "Второй анализ", depends_on=("t1",)),
            )))
        run = brain.run("alpha")
        self.assertEqual(run["stop_reason"], "quota_exceeded")
        self.assertEqual(run["completed"], 1)
        self.assertEqual(brain.store.task_counts("alpha")["queued"], 1)
        self.assertEqual(brain.store.task_counts("alpha")["completed"], 1)
        self.assertGreater(brain.store.usage_summary("alpha")["cost"], 0.0)

    def test_zero_quota_means_unlimited(self):
        brain = paid_brain(self.db, quota=0.0)
        brain.submit_goal("alpha", "Цель", plan=Plan(
            goal="Цель", summary="Две задачи", source="test", tasks=(
                PlannedTask("t1", "analysis", "Первый анализ"),
                PlannedTask("t2", "analysis", "Второй анализ", depends_on=("t1",)),
            )))
        run = brain.run("alpha")
        self.assertEqual(run["completed"], 2, run)
        self.assertEqual(brain.store.usage_summary("alpha")["requests"], 2)

    def test_deterministic_tasks_record_no_usage(self):
        brain = support.make_brain(self.db)
        brain.submit_and_run("alpha", "План", use_model=False)
        usage = brain.store.usage_summary("alpha")
        self.assertEqual(usage["requests"], 0)
        self.assertEqual(usage["cost"], 0.0)

    def test_usage_is_project_scoped_and_validated(self):
        brain = support.make_brain(self.db)
        brain.ensure_project("alpha")
        brain.ensure_project("beta")
        brain.store.record_usage("alpha", "fake", 10, 0.01)
        self.assertEqual(brain.store.usage_summary("beta")["requests"], 0)
        with self.assertRaises(ValueError):
            brain.store.record_usage("alpha", "", 1, 0.0)
        with self.assertRaises(ValueError):
            brain.store.record_usage("alpha", "fake", -1, 0.0)
        with self.assertRaises(ValueError):
            brain.store.record_usage("alpha", "fake", 1, -1.0)
        with self.assertRaises(Exception):
            brain.store.usage_summary("ghost")


if __name__ == "__main__":
    unittest.main()
