import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.sim_scenarios import (  # noqa: E402
    EXAMPLE_SCENARIO, ScenarioError, load_scenario, validate_scenario)
from implementations.brain.simulation_adapters import REALITY_NOTICE  # noqa: E402


def scenario(**overrides):
    base = {
        "schema_version": 1,
        "name": "demo",
        "description": "Two steps and one assertion.",
        "steps": [
            {"id": "reach", "adapter": "units",
             "parameters": {"expression": "40 cm + 5 cm", "value": "45 cm"}},
            {"id": "cost", "adapter": "budget", "depends_on": ["reach"],
             "parameters": {"tasks": 2, "tokens_per_task": 1000,
                            "price_per_1k_tokens": 0.5}},
        ],
        "expect": [{"step": "reach", "output": "value", "close_to": 0.45},
                   {"step": "cost", "output": "total_cost", "equals": 1.0}],
    }
    base.update(overrides)
    return base


class ScenarioValidationTestCase(unittest.TestCase):
    def test_a_well_formed_scenario_validates(self):
        parsed = validate_scenario(scenario())
        self.assertEqual(parsed["name"], "demo")
        self.assertEqual([step["id"] for step in parsed["steps"]], ["reach", "cost"])
        self.assertEqual(len(parsed["expect"]), 2)

    def test_the_example_scenario_is_valid_and_uses_a_reference(self):
        parsed = validate_scenario(EXAMPLE_SCENARIO)
        cost = [step for step in parsed["steps"] if step["id"] == "cost"][0]
        self.assertEqual(cost["parameters"]["hours_per_task"],
                         {"$ref": "plan.wall_clock_hours"})

    def test_an_unknown_key_anywhere_is_refused(self):
        cases = (
            scenario(surprise=1),
            scenario(steps=[{"id": "a", "adapter": "units", "parameters": {},
                             "retries": 2}]),
            scenario(expect=[{"step": "reach", "output": "value", "equals": 1,
                              "tolerance": 0.1}]),
        )
        for definition in cases:
            with self.assertRaises(ScenarioError, msg=str(definition)):
                validate_scenario(definition)

    def test_a_scenario_needs_a_stable_name_and_steps(self):
        for definition in (scenario(name=""), scenario(name="Not A Name"),
                           scenario(name="x" * 65), scenario(steps=[])):
            with self.assertRaises(ScenarioError, msg=str(definition)):
                validate_scenario(definition)

    def test_a_wrong_schema_version_is_refused(self):
        with self.assertRaises(ScenarioError) as caught:
            validate_scenario(scenario(schema_version=2))
        self.assertIn("schema_version", str(caught.exception))

    def test_dependencies_and_cycles_are_checked(self):
        with self.assertRaises(ScenarioError) as caught:
            validate_scenario(scenario(steps=[
                {"id": "a", "adapter": "units", "depends_on": ["ghost"],
                 "parameters": {}}]))
        self.assertIn("unknown step", str(caught.exception))
        with self.assertRaises(ScenarioError) as caught:
            validate_scenario(scenario(steps=[
                {"id": "a", "adapter": "units", "parameters": {}, "depends_on": ["b"]},
                {"id": "b", "adapter": "units", "parameters": {}, "depends_on": ["a"]}]))
        self.assertIn("cycle", str(caught.exception))
        with self.assertRaises(ScenarioError):
            validate_scenario(scenario(steps=[
                {"id": "a", "adapter": "units", "parameters": {}, "depends_on": ["a"]}]))

    def test_duplicate_step_ids_are_refused(self):
        with self.assertRaises(ScenarioError):
            validate_scenario(scenario(steps=[
                {"id": "a", "adapter": "units", "parameters": {}},
                {"id": "a", "adapter": "units", "parameters": {}}]))

    def test_an_assertion_needs_one_comparison_and_a_known_step(self):
        with self.assertRaises(ScenarioError):
            validate_scenario(scenario(expect=[{"step": "reach", "output": "value"}]))
        with self.assertRaises(ScenarioError):
            validate_scenario(scenario(expect=[{"step": "ghost", "output": "value",
                                                "equals": 1}]))
        with self.assertRaises(ScenarioError):
            validate_scenario(scenario(expect=[{"step": "reach", "output": "value",
                                                "equals": 1, "close_to": 1}]))

    def test_a_reference_must_be_declared_as_a_dependency(self):
        with self.assertRaises(ScenarioError) as caught:
            validate_scenario(scenario(steps=[
                {"id": "reach", "adapter": "units",
                 "parameters": {"expression": "1 m", "value": "1 m"}},
                {"id": "cost", "adapter": "budget",
                 "parameters": {"tasks": 1, "tokens_per_task": 1,
                                "price_per_1k_tokens": 1,
                                "hours_per_task": {"$ref": "reach.value"}}}]))
        self.assertIn("does not declare", str(caught.exception))

    def test_a_reference_cannot_be_mixed_with_other_keys(self):
        with self.assertRaises(ScenarioError):
            validate_scenario(scenario(steps=[
                {"id": "reach", "adapter": "units",
                 "parameters": {"expression": "1 m", "value": "1 m"}},
                {"id": "cost", "adapter": "budget", "depends_on": ["reach"],
                 "parameters": {"tasks": {"$ref": "reach.value", "extra": 1}}}]))
        with self.assertRaises(ScenarioError):
            validate_scenario(scenario(steps=[
                {"id": "reach", "adapter": "units",
                 "parameters": {"expression": "1 m", "value": "1 m"}},
                {"id": "cost", "adapter": "budget", "depends_on": ["reach"],
                 "parameters": {"tasks": {"$ref": 5}}}]))
        with self.assertRaises(ScenarioError):
            validate_scenario(scenario(steps=[
                {"id": "reach", "adapter": "units",
                 "parameters": {"expression": "1 m", "value": "1 m"}},
                {"id": "cost", "adapter": "budget", "depends_on": ["reach"],
                 "parameters": {"tasks": {"$ref": "reach"}}}]))
        with self.assertRaises(ScenarioError):
            validate_scenario(scenario(steps=[
                {"id": "reach", "adapter": "units",
                 "parameters": {"expression": "1 m", "value": "1 m"}},
                {"id": "cost", "adapter": "budget", "depends_on": ["reach"],
                 "parameters": {"tasks": {"$ref": "ghost.value"}}}]))

    def test_a_file_and_json_text_are_both_accepted(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "s.json"
        path.write_text(json.dumps(scenario()), encoding="utf-8")
        self.assertEqual(load_scenario(path)["name"], "demo")
        self.assertEqual(load_scenario(json.dumps(scenario()))["name"], "demo")
        bad = Path(temp.name) / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        with self.assertRaises(ScenarioError):
            load_scenario(bad)
        with self.assertRaises(ScenarioError):
            load_scenario(123)


class ScenarioRunTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.store.create_project("robotics", "Robotics")
        self.brain.store.create_project("other", "Other")

    def tearDown(self):
        self.temp.cleanup()

    def test_a_scenario_runs_its_steps_and_checks_them(self):
        result = self.brain.run_scenario("robotics", scenario())
        self.assertTrue(result["ok"], result["checks"])
        self.assertEqual(result["failed"], 0)
        self.assertEqual([step["id"] for step in result["steps"]], ["reach", "cost"])
        self.assertEqual(len(result["run_ids"]), 2)
        self.assertEqual(result["notice"], REALITY_NOTICE)
        self.assertTrue(result["scenario_run_id"].startswith("scn-"))

    def test_a_failing_assertion_makes_the_scenario_fail(self):
        result = self.brain.run_scenario("robotics", scenario(
            expect=[{"step": "reach", "output": "value", "equals": 0.5}]))
        self.assertFalse(result["ok"])
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["checks"][0]["actual"], 0.45)

    def test_an_assertion_on_a_missing_output_fails_with_a_reason(self):
        result = self.brain.run_scenario("robotics", scenario(
            expect=[{"step": "reach", "output": "no_such_output", "equals": 1}]))
        self.assertFalse(result["ok"])
        self.assertIn("no output named", result["checks"][0]["error"])

    def test_a_step_can_read_a_previous_step_output(self):
        result = self.brain.run_scenario("robotics", EXAMPLE_SCENARIO)
        self.assertTrue(result["ok"], result["checks"])
        cost = [step for step in result["steps"] if step["id"] == "cost"][0]
        # 2 tasks x 10 h x 40 = 800 labour, plus 2 x 5000 tokens at 0.4/1k
        self.assertEqual(cost["outputs"]["labour_cost"], 800.0)
        self.assertEqual(cost["outputs"]["total_cost"], 804.0)

    def test_a_reference_to_a_missing_output_stops_the_scenario(self):
        definition = scenario(steps=[
            {"id": "reach", "adapter": "units",
             "parameters": {"expression": "1 m", "value": "1 m"}},
            {"id": "cost", "adapter": "budget", "depends_on": ["reach"],
             "parameters": {"tasks": {"$ref": "reach.missing"}}}], expect=[])
        with self.assertRaises(ScenarioError) as caught:
            self.brain.run_scenario("robotics", definition)
        self.assertIn("no output named", str(caught.exception))

    def test_an_unknown_adapter_in_a_step_is_refused_before_anything_runs(self):
        definition = scenario(steps=[
            {"id": "a", "adapter": "orbital", "parameters": {}}], expect=[])
        with self.assertRaises(ScenarioError) as caught:
            self.brain.run_scenario("robotics", definition)
        self.assertIn("unknown adapter", str(caught.exception))
        self.assertEqual(self.brain.simulation_runs("robotics"), [])
        self.assertEqual(self.brain.scenario_runs("robotics"), [])

    def test_a_step_that_the_adapter_refuses_stops_the_scenario(self):
        definition = scenario(steps=[
            {"id": "a", "adapter": "units",
             "parameters": {"expression": "1 m + 1 s", "value": "2 m"}}], expect=[])
        with self.assertRaises(ScenarioError) as caught:
            self.brain.run_scenario("robotics", definition)
        self.assertIn("step a", str(caught.exception))
        self.assertIn("dimension mismatch", str(caught.exception))

    def test_the_run_is_persisted_with_its_definition(self):
        result = self.brain.run_scenario("robotics", scenario())
        stored = self.brain.store.get_scenario_run("robotics",
                                                  result["scenario_run_id"])
        self.assertEqual(stored["name"], "demo")
        self.assertTrue(stored["ok"])
        self.assertEqual(stored["definition"]["name"], "demo")
        self.assertEqual(len(stored["result"]["checks"]), 2)
        listed = self.brain.scenario_runs("robotics")
        self.assertEqual([item["run_id"] for item in listed],
                         [result["scenario_run_id"]])

    def test_a_replay_reproduces_the_recorded_result(self):
        result = self.brain.run_scenario("robotics", scenario())
        replay = self.brain.replay_scenario("robotics", result["scenario_run_id"])
        self.assertTrue(replay["matches"])
        self.assertEqual(replay["drift"], [])
        self.assertTrue(replay["ok"])
        self.assertNotEqual(replay["new_scenario_run_id"], result["scenario_run_id"])

    def test_a_replay_of_a_failing_scenario_is_not_a_match(self):
        result = self.brain.run_scenario("robotics", scenario(
            expect=[{"step": "reach", "output": "value", "equals": 0.5}]))
        replay = self.brain.replay_scenario("robotics", result["scenario_run_id"])
        self.assertFalse(replay["matches"])
        self.assertFalse(replay["ok"])
        self.assertFalse(replay["recorded_ok"])

    def test_scenarios_are_project_scoped(self):
        result = self.brain.run_scenario("robotics", scenario())
        self.assertEqual(self.brain.scenario_runs("other"), [])
        with self.assertRaises(KeyError):
            self.brain.store.get_scenario_run("other", result["scenario_run_id"])
        with self.assertRaises(Exception):
            self.brain.run_scenario("missing", scenario())

    def test_every_scenario_run_is_written_to_the_audit_log(self):
        result = self.brain.run_scenario("robotics", scenario())
        events = [item for item in self.brain.store.audit_events("robotics")
                  if item["event_type"] == "scenario_run_recorded"]
        self.assertEqual(len(events), 1)
        self.assertIn(result["scenario_run_id"], events[0]["payload_json"])
        self.assertTrue(self.brain.store.verify_audit_chain())


class ScenarioCliTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        support.make_brain(self.db).store.create_project("robotics", "Robotics")
        self.file = Path(self.temp.name) / "demo.json"
        self.file.write_text(json.dumps(scenario()), encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def cli(self, *args):
        import contextlib
        import io

        from implementations.brain.cli import main

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--db", str(self.db), "--offline", *args])
        return code, out.getvalue().strip(), err.getvalue().strip()

    def test_the_example_can_be_written_and_then_run(self):
        code, body, err = self.cli("scenario", "--project", "robotics", "--example")
        self.assertEqual(code, 0, err)
        example = Path(self.temp.name) / "example.json"
        example.write_text(body, encoding="utf-8")
        code, body, err = self.cli("scenario", "--project", "robotics",
                                   "--file", str(example))
        self.assertEqual(code, 0, err)
        run = json.loads(body)
        self.assertTrue(run["ok"], run["checks"])
        code, body, err = self.cli("scenario", "--project", "robotics",
                                   "--replay", run["scenario_run_id"])
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(body)["matches"])
        code, body, err = self.cli("scenario", "--project", "robotics", "--list")
        self.assertEqual(code, 0, err)
        self.assertGreaterEqual(len(json.loads(body)["runs"]), 2)

    def test_a_broken_scenario_file_exits_non_zero(self):
        broken = Path(self.temp.name) / "broken.json"
        broken.write_text(json.dumps({"name": "x"}), encoding="utf-8")
        code, _body, err = self.cli("scenario", "--project", "robotics",
                                    "--file", str(broken))
        self.assertEqual(code, 2, err)
        self.assertIn("steps", err)


if __name__ == "__main__":
    unittest.main()
