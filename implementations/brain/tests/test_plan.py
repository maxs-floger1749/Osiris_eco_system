import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.agents import AgentRegistry, StatusReportAgent  # noqa: E402
from implementations.brain.plan import Planner, PlanningError  # noqa: E402


class PlannerTestCase(unittest.TestCase):
    def setUp(self):
        self.registry = AgentRegistry()
        self.registry.register(StatusReportAgent())
        self.planner = Planner(self.registry, router=None, max_tasks=3)

    def plan_json(self, tasks, summary="план"):
        return json.dumps({"summary": summary, "tasks": tasks})

    def test_deterministic_plan_without_model(self):
        plan = self.planner.plan("Подготовить проект", use_model=False)
        self.assertEqual(plan.source, "deterministic")
        self.assertEqual([task.task_id for task in plan.tasks], ["t1", "t2"])
        self.assertEqual(plan.tasks[1].depends_on, ("t1",))

    def test_model_plan_is_validated_and_accepted(self):
        reply = self.plan_json([
            {"id": "t1", "kind": "status_report", "title": "Снимок"},
            {"id": "t2", "kind": "status_report", "title": "Сводка",
             "depends_on": ["t1"]},
        ])
        planner = Planner(self.registry, router=support.make_router(
            support.static_transport(reply)), max_tasks=3)
        plan = planner.plan("Цель")
        self.assertTrue(plan.source.startswith("model:"))
        self.assertEqual(len(plan.tasks), 2)
        self.assertEqual(plan.tasks[1].depends_on, ("t1",))

    def test_a_patch_carrying_kind_cannot_be_planned(self):
        class FakeAgent:
            kinds = frozenset({"domain_change"})

            def run(self, task, context):  # pragma: no cover - never called
                return {"output": ""}

        registry = AgentRegistry()
        registry.register(StatusReportAgent())
        registry.register(FakeAgent())
        planner = Planner(registry, router=None, max_tasks=3)
        self.assertNotIn("domain_change", planner.plannable_kinds())
        with self.assertRaises(PlanningError) as caught:
            planner.validate({"summary": "s", "tasks": [
                {"id": "t1", "kind": "domain_change", "title": "Патч"},
            ]})
        self.assertIn("cannot be planned", str(caught.exception))

    def test_invalid_model_plan_falls_back_with_note(self):
        planner = Planner(self.registry, router=support.make_router(
            support.static_transport("это не json")), max_tasks=3)
        plan = planner.plan("Цель")
        self.assertEqual(plan.source, "deterministic")
        self.assertTrue(any("rejected" in note for note in plan.notes))

    def test_cycles_unknown_kinds_and_commands_are_rejected(self):
        with self.assertRaises(PlanningError):
            self.planner.validate({"summary": "s", "tasks": [
                {"id": "a", "kind": "status_report", "title": "a", "depends_on": ["b"]},
                {"id": "b", "kind": "status_report", "title": "b", "depends_on": ["a"]},
            ]})
        with self.assertRaises(PlanningError):
            self.planner.validate({"summary": "s", "tasks": [
                {"id": "a", "kind": "unknown_kind", "title": "a"},
            ]})
        with self.assertRaises(PlanningError):
            self.planner.validate({"summary": "s", "tasks": [
                {"id": "a", "kind": "status_report", "title": "run rm -rf /"},
            ]})
        with self.assertRaises(PlanningError):
            self.planner.validate({"summary": "s", "tasks": [
                {"id": "a", "kind": "status_report", "title": "a",
                 "approval_action": "not_a_gated_action"},
            ]})
        with self.assertRaises(PlanningError):
            self.planner.validate({"summary": "s", "tasks": [
                {"id": "a", "kind": "status_report", "title": "a", "payload": {}},
            ]})
        with self.assertRaises(PlanningError):
            self.planner.validate({"summary": "s", "extra": 1, "tasks": [
                {"id": "a", "kind": "status_report", "title": "a"},
            ]})
        with self.assertRaises(PlanningError):
            self.planner.validate({"summary": "s", "tasks": [
                {"id": "a", "kind": "status_report", "title": "a"},
                {"id": "b", "kind": "status_report", "title": "b"},
                {"id": "c", "kind": "status_report", "title": "c"},
                {"id": "d", "kind": "status_report", "title": "d"},
            ]})
        with self.assertRaises(PlanningError):
            self.planner.validate({"summary": "s", "tasks": [
                {"id": "a", "kind": "status_report", "title": "a",
                 "depends_on": ["missing"]},
            ]})

    def test_empty_and_oversized_goals_are_rejected(self):
        with self.assertRaises(ValueError):
            self.planner.plan("   ", use_model=False)
        with self.assertRaises(ValueError):
            Planner(self.registry, router=None, max_goal_chars=16).plan("x" * 50,
                                                                        use_model=False)


if __name__ == "__main__":
    unittest.main()
