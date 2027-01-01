import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.simulation_adapters import (  # noqa: E402
    REALITY_NOTICE, SCHEMA_VERSION, SimulationError, SimulationLab,
    SimulationResult, UnitsAdapter)

SCHEDULE = [
    {"id": "design", "hours": 4},
    {"id": "build", "hours": 6, "depends_on": ["design"]},
    {"id": "docs", "hours": 2},
]


class SimulationLabTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.store.create_project("robotics", "Robotics")
        self.brain.store.create_project("other", "Other")

    def tearDown(self):
        self.temp.cleanup()

    # ---------------------------------------------------------------- schedule
    def test_the_critical_path_is_the_longest_chain(self):
        run = self.brain.run_simulation("robotics", "schedule",
                                        {"tasks": SCHEDULE, "parallel": 1})
        self.assertEqual(run["outputs"]["critical_path_hours"], 10.0)
        self.assertEqual(run["outputs"]["total_work_hours"], 12.0)
        self.assertEqual(run["outputs"]["wall_clock_hours"], 12.0)
        self.assertEqual(run["outputs"]["order"][0], "design")
        self.assertEqual(run["outputs"]["start"]["build"], 4.0)

    def test_two_lanes_shorten_the_wall_clock_to_the_chain(self):
        serial = self.brain.run_simulation("robotics", "schedule",
                                           {"tasks": SCHEDULE})
        parallel = self.brain.run_simulation("robotics", "schedule",
                                             {"tasks": SCHEDULE, "parallel": 2})
        self.assertEqual(serial["outputs"]["wall_clock_hours"], 12.0)
        self.assertEqual(parallel["outputs"]["wall_clock_hours"], 10.0)
        self.assertLess(parallel["outputs"]["wall_clock_hours"],
                        serial["outputs"]["wall_clock_hours"])
        wide = self.brain.run_simulation("robotics", "schedule",
                                         {"tasks": SCHEDULE, "parallel": 3})
        self.assertEqual(wide["outputs"]["wall_clock_hours"], 10.0)
        # The chain, not the lanes, is the limit here.
        self.assertEqual(wide["outputs"]["critical_path_hours"], 10.0)

    def test_a_dependency_cycle_is_refused(self):
        cyclic = [{"id": "a", "hours": 1, "depends_on": ["b"]},
                  {"id": "b", "hours": 1, "depends_on": ["a"]}]
        with self.assertRaises(SimulationError) as caught:
            self.brain.run_simulation("robotics", "schedule", {"tasks": cyclic})
        self.assertIn("cycle", str(caught.exception))
        self.assertEqual(self.brain.simulation_runs("robotics"), [])

    def test_a_broken_schedule_is_refused(self):
        cases = (
            {"tasks": []},
            {"tasks": [{"hours": 1}]},
            {"tasks": [{"id": "a", "hours": 1, "depends_on": ["missing"]}]},
            {"tasks": [{"id": "a", "hours": 1, "depends_on": ["a"]}]},
            {"tasks": [{"id": "a", "hours": 1}, {"id": "a", "hours": 2}]},
            {"tasks": [{"id": "a", "hours": -1}]},
            {"tasks": [{"id": "a", "hours": "soon"}]},
            {"tasks": [{"id": "a", "hours": 1}], "parallel": 0},
        )
        for parameters in cases:
            with self.assertRaises(SimulationError, msg=str(parameters)):
                self.brain.run_simulation("robotics", "schedule", parameters)

    # ------------------------------------------------------------------ budget
    def test_the_budget_model_adds_model_and_labour_cost(self):
        run = self.brain.run_simulation("robotics", "budget", {
            "tasks": 10, "tokens_per_task": 2000, "price_per_1k_tokens": 0.5,
            "hours_per_task": 0.5, "hourly_rate": 40})
        outputs = run["outputs"]
        self.assertEqual(outputs["total_tokens"], 20000.0)
        self.assertAlmostEqual(outputs["model_cost"], 10.0)
        self.assertAlmostEqual(outputs["labour_cost"], 200.0)
        self.assertAlmostEqual(outputs["total_cost"], 210.0)
        self.assertAlmostEqual(outputs["cost_per_task"], 21.0)

    def test_a_negative_budget_parameter_is_refused(self):
        with self.assertRaises(SimulationError):
            self.brain.run_simulation("robotics", "budget", {
                "tasks": -1, "tokens_per_task": 1, "price_per_1k_tokens": 1})

    def test_an_ignored_parameter_is_refused_rather_than_dropped(self):
        with self.assertRaises(SimulationError) as caught:
            self.brain.run_simulation("robotics", "budget", {
                "tasks": 1, "tokens_per_task": 1, "price_per_1k_tokens": 1,
                "discount": 0.5})
        self.assertIn("discount", str(caught.exception))
        with self.assertRaises(SimulationError):
            self.brain.run_simulation("robotics", "schedule", {})

    def test_an_unknown_adapter_is_refused(self):
        with self.assertRaises(SimulationError) as caught:
            self.brain.run_simulation("robotics", "orbital", {})
        self.assertIn("unknown adapter", str(caught.exception))

    # ------------------------------------------------------------------- units
    def test_the_units_adapter_recomputes_the_expression(self):
        run = self.brain.run_simulation("robotics", "units", {
            "expression": "10 kg * 9.81 m/s^2", "value": "98.1 N"})
        self.assertAlmostEqual(run["outputs"]["value"], 98.1, places=6)
        self.assertEqual(run["outputs"]["unit"], "N")
        with self.assertRaises(SimulationError):
            self.brain.run_simulation("robotics", "units", {
                "expression": "1 m + 1 s", "value": "2 m"})

    # ------------------------------------------------------- runs and replay
    def test_a_run_is_persisted_with_its_model_version_and_limits(self):
        run = self.brain.run_simulation("robotics", "schedule", {"tasks": SCHEDULE})
        self.assertTrue(run["run_id"].startswith("run-"))
        self.assertEqual(run["schema_version"], SCHEMA_VERSION)
        self.assertEqual(run["notice"], REALITY_NOTICE)
        self.assertTrue(run["assumptions"])
        self.assertTrue(run["limitations"])
        stored = self.brain.store.get_simulation_run("robotics", run["run_id"])
        self.assertEqual(stored["adapter"], "schedule")
        self.assertEqual(stored["adapter_version"], "1")
        self.assertEqual(stored["parameters"]["tasks"], SCHEDULE)
        self.assertEqual(stored["outputs"], run["outputs"])
        self.assertEqual(stored["schema_version"], SCHEMA_VERSION)

    def test_a_replay_of_an_unchanged_model_matches(self):
        run = self.brain.run_simulation("robotics", "schedule", {"tasks": SCHEDULE})
        replay = self.brain.replay_simulation("robotics", run["run_id"])
        self.assertTrue(replay["comparable"])
        self.assertTrue(replay["matches"])
        self.assertEqual(replay["drift"], [])

    def test_a_replay_against_a_newer_model_is_not_reported_as_a_match(self):
        run = self.brain.run_simulation("robotics", "schedule", {"tasks": SCHEDULE})

        class ScheduleV2:
            name = "schedule"
            version = "2"
            required = ("tasks",)
            optional = ("parallel",)

            def run(self, parameters):
                return SimulationResult(
                    adapter=self.name, version=self.version,
                    parameters=parameters, outputs={"wall_clock_hours": 99.0})

        lab = SimulationLab(self.brain.store, adapters=(ScheduleV2(),))
        self.brain.simlab = lab
        replay = self.brain.replay_simulation("robotics", run["run_id"])
        self.assertFalse(replay["comparable"])
        self.assertFalse(replay["matches"])
        self.assertEqual(replay["recorded_version"], "1")
        self.assertEqual(replay["current_version"], "2")
        self.assertIn("wall_clock_hours", replay["drift"])

    def test_replay_and_runs_are_project_scoped(self):
        run = self.brain.run_simulation("robotics", "schedule", {"tasks": SCHEDULE})
        self.assertEqual(self.brain.simulation_runs("other"), [])
        with self.assertRaises(KeyError):
            self.brain.store.get_simulation_run("other", run["run_id"])
        with self.assertRaises(Exception):
            self.brain.run_simulation("missing", "units", {
                "expression": "1 m", "value": "1 m"})

    def test_the_summary_counts_runs_per_adapter(self):
        self.brain.run_simulation("robotics", "schedule", {"tasks": SCHEDULE})
        self.brain.run_simulation("robotics", "units",
                                  {"expression": "1 m + 1 m", "value": "2 m"})
        summary = self.brain.simulation_summary("robotics")
        self.assertEqual(summary["runs"], 2)
        self.assertEqual(summary["by_adapter"], {"schedule": 1, "units": 1})
        self.assertEqual(summary["notice"], REALITY_NOTICE)
        self.assertIn("units", [item["name"] for item in summary["adapters"]])

    def test_the_run_is_written_to_the_audit_log(self):
        run = self.brain.run_simulation("robotics", "schedule", {"tasks": SCHEDULE})
        events = self.brain.store.audit_events("robotics")
        recorded = [item for item in events
                    if item["event_type"] == "simulation_run_recorded"]
        self.assertEqual(len(recorded), 1)
        self.assertIn(run["run_id"], recorded[0]["payload_json"])
        self.assertTrue(self.brain.store.verify_audit_chain())

    def test_an_adapter_can_be_added_without_touching_the_lab(self):
        class Doubling:
            name = "double"
            version = "1"
            required = ("value",)
            optional = ()

            def run(self, parameters):
                return SimulationResult(
                    adapter=self.name, version=self.version,
                    parameters=parameters,
                    outputs={"value": float(parameters["value"]) * 2},
                    limitations=("only doubles",))

        lab = SimulationLab(self.brain.store, adapters=(Doubling(), UnitsAdapter()))
        run = lab.run("robotics", "double", {"value": 21})
        self.assertEqual(run["outputs"]["value"], 42.0)
        self.assertEqual([item["name"] for item in lab.adapters()],
                         ["double", "units"])
        with self.assertRaises(SimulationError):
            lab.run("robotics", "schedule", {"tasks": SCHEDULE})


class SimulationCliTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        support.make_brain(self.db).store.create_project("robotics", "Robotics")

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

    def test_a_model_can_be_run_and_replayed_from_the_shell(self):
        tasks = json.dumps(SCHEDULE)
        code, body, err = self.cli("sim", "--project", "robotics",
                                   "--adapter", "schedule",
                                   "--param", f"tasks={tasks}",
                                   "--param", "parallel=2")
        self.assertEqual(code, 0, err)
        run = json.loads(body)
        self.assertEqual(run["outputs"]["critical_path_hours"], 10.0)
        code, body, err = self.cli("sim", "--project", "robotics",
                                   "--replay", run["run_id"])
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(body)["matches"])
        code, body, err = self.cli("sim", "--project", "robotics", "--summary")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(body)["runs"], 1)

    def test_a_bad_parameter_flag_is_refused(self):
        code, _body, err = self.cli("sim", "--project", "robotics",
                                    "--adapter", "budget", "--param", "tasks")
        self.assertEqual(code, 2, err)
        self.assertIn("expected key=value", err)


if __name__ == "__main__":
    unittest.main()
