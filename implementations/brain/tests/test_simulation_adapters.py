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


class ModelComparisonTestCase(unittest.TestCase):
    """Comparing candidates on recorded metrics, with a published rule."""

    CANDIDATES = [
        {"name": "big", "metrics": {"quality": 0.92, "cost": 0.02, "latency": 9}},
        {"name": "small", "metrics": {"quality": 0.71, "cost": 0.001, "latency": 2}},
    ]
    CRITERIA = [
        {"metric": "quality", "weight": 3},
        {"metric": "cost", "weight": 1, "direction": "min"},
        {"metric": "latency", "weight": 1, "direction": "min"},
    ]

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.brain = support.make_brain(Path(self.temp.name) / "brain.db")
        self.brain.ensure_project("p1", "Проект")

    def tearDown(self):
        self.temp.cleanup()

    def _run(self, candidates=None, criteria=None):
        return self.brain.run_simulation("p1", "compare", {
            "candidates": candidates or self.CANDIDATES,
            "criteria": criteria or self.CRITERIA})

    def test_the_ranking_follows_the_weights_and_publishes_the_rule(self):
        outputs = self._run()["outputs"]
        self.assertEqual(outputs["winner"], "big")
        self.assertEqual([item["name"] for item in outputs["ranking"]],
                         ["big", "small"])
        self.assertAlmostEqual(outputs["ranking"][0]["score"], 0.6, places=6)
        self.assertAlmostEqual(outputs["margin"], 0.2, places=6)
        self.assertEqual(outputs["tied"], [])
        rule = outputs["rule"]
        self.assertEqual(rule["normalisation"], "min-max per metric")
        self.assertEqual([item["metric"] for item in rule["criteria"]],
                         ["quality", "cost", "latency"])
        self.assertEqual(rule["criteria"][0]["weight"], 3.0)

    def test_the_same_inputs_give_the_same_ranking(self):
        first = self._run()["outputs"]
        second = self._run()["outputs"]
        self.assertEqual(first["ranking"], second["ranking"])

    def test_a_missing_metric_is_refused_by_name(self):
        with self.assertRaises(SimulationError) as caught:
            self._run(candidates=[{"name": "big",
                                   "metrics": {"quality": 0.9, "cost": 0.02}},
                                  {"name": "small", "metrics": {"quality": 0.7}}],
                      criteria=[{"metric": "quality"}, {"metric": "cost",
                                                        "direction": "min"}])
        self.assertIn("candidate small has no cost", str(caught.exception))

    def test_a_non_numeric_metric_is_refused(self):
        with self.assertRaises(SimulationError):
            self._run(candidates=[
                {"name": "a", "metrics": {"quality": "высокое", "cost": 1,
                                          "latency": 1}},
                {"name": "b", "metrics": {"quality": 0.5, "cost": 2,
                                          "latency": 2}}])

    def test_a_bad_criterion_is_refused(self):
        with self.assertRaises(SimulationError):
            self._run(criteria=[{"metric": "quality", "direction": "sideways"}])
        with self.assertRaises(SimulationError):
            self._run(criteria=[{"metric": "quality", "weight": 0}])
        with self.assertRaises(SimulationError):
            self._run(criteria=[{"metric": "quality"},
                                {"metric": "quality", "weight": 2}])

    def test_a_single_candidate_is_not_a_comparison(self):
        with self.assertRaises(SimulationError):
            self._run(candidates=[{"name": "only", "metrics": {"quality": 1,
                                                               "cost": 1,
                                                               "latency": 1}}])

    def test_a_duplicate_candidate_is_refused(self):
        with self.assertRaises(SimulationError):
            self._run(candidates=[{"name": "same",
                                   "metrics": {"quality": 1, "cost": 1,
                                               "latency": 1}},
                                  {"name": "same",
                                   "metrics": {"quality": 2, "cost": 2,
                                               "latency": 2}}])

    def test_a_flat_metric_is_reported_as_not_discriminating(self):
        result = self._run(
            candidates=[{"name": "a", "metrics": {"quality": 1, "cost": 5}},
                        {"name": "b", "metrics": {"quality": 0, "cost": 5}}],
            criteria=[{"metric": "quality"}, {"metric": "cost",
                                              "direction": "min"}])
        self.assertTrue(any("no candidate differs on cost" in item
                            for item in result["limitations"]))
        self.assertEqual(result["outputs"]["winner"], "a")

    def test_identical_candidates_are_reported_as_tied(self):
        outputs = self._run(candidates=[
            {"name": "a", "metrics": {"quality": 1, "cost": 1, "latency": 1}},
            {"name": "b", "metrics": {"quality": 1, "cost": 1, "latency": 1}}]
        )["outputs"]
        self.assertEqual(outputs["tied"], ["a", "b"])
        self.assertEqual(outputs["margin"], 0.0)

    def test_the_comparison_is_a_stored_run_with_a_replay(self):
        run = self._run()
        self.assertEqual(run["adapter"], "compare")
        self.assertIn("weighted sum", run["outputs"]["rule"]["aggregation"])
        replayed = self.brain.replay_simulation("p1", run["run_id"])
        self.assertTrue(replayed["comparable"])
        self.assertEqual(replayed["outputs"]["winner"], "big")


class ModelChoiceTestCase(unittest.TestCase):
    """Ranking candidates is one step; recording the choice is another."""

    CANDIDATES = [
        {"name": "big", "metrics": {"quality": 0.92, "cost": 0.02}},
        {"name": "small", "metrics": {"quality": 0.71, "cost": 0.001}},
    ]
    CRITERIA = [{"metric": "quality", "weight": 3},
                {"metric": "cost", "weight": 1, "direction": "min"}]

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.brain = support.make_brain(Path(self.temp.name) / "brain.db")
        self.brain.ensure_project("p1", "Проект")

    def tearDown(self):
        self.temp.cleanup()

    def test_ranking_alone_records_no_decision(self):
        result = self.brain.compare_models("p1", self.CANDIDATES, self.CRITERIA)
        self.assertEqual(result["winner"], "big")
        self.assertIsNone(result["decision_id"])
        self.assertEqual(self.brain.memory.list_decisions("p1"), [])
        self.assertIn("не доказывает", result["note"])

    def test_recording_the_choice_writes_a_decision_with_the_alternatives(self):
        result = self.brain.compare_models("p1", self.CANDIDATES, self.CRITERIA,
                                           record=True)
        self.assertIsNotNone(result["decision_id"])
        decision = self.brain.memory.list_decisions("p1")[0]
        self.assertIn("big", decision["decision"])
        self.assertEqual(decision["alternatives"], "small")
        self.assertIn("score", decision["rationale"])
        events = [item["event_type"] for item in self.brain.store.audit_events("p1")]
        self.assertIn("model_choice_recorded", events)
        self.assertTrue(self.brain.store.verify_audit_chain())

    def test_the_choice_appears_in_the_document(self):
        self.brain.compare_models("p1", self.CANDIDATES, self.CRITERIA, record=True)
        text = self.brain.deliverable("p1")["markdown"]
        self.assertIn("Выбор модели: big", text)
        self.assertIn("альтернативы: small", text)

    def test_a_comparison_without_evidence_is_refused(self):
        with self.assertRaises(SimulationError):
            self.brain.compare_models("p1", [{"name": "big", "metrics": {}},
                                             {"name": "small", "metrics": {}}],
                                      self.CRITERIA)


class CostModelTestCase(unittest.TestCase):
    """The budget model now answers the economic question, not just the cost."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.brain = support.make_brain(Path(self.temp.name) / "brain.db")
        self.brain.ensure_project("p1", "Проект")

    def tearDown(self):
        self.temp.cleanup()

    def _run(self, **extra):
        parameters = {"tasks": 10, "tokens_per_task": 1000,
                      "price_per_1k_tokens": 0.5, "hours_per_task": 0.5,
                      "hourly_rate": 20}
        parameters.update(extra)
        return self.brain.run_simulation("p1", "budget", parameters)

    def test_margin_and_margin_percent_come_from_revenue(self):
        outputs = self._run(revenue_per_task=40)["outputs"]
        self.assertEqual(outputs["total_cost"], 105.0)
        self.assertEqual(outputs["revenue"], 400.0)
        self.assertEqual(outputs["margin"], 295.0)
        self.assertAlmostEqual(outputs["margin_percent"], 73.75, places=4)
        self.assertTrue(outputs["profitable"])

    def test_a_loss_is_reported_as_a_loss(self):
        outputs = self._run(revenue_per_task=5)["outputs"]
        self.assertEqual(outputs["margin"], -55.0)
        self.assertFalse(outputs["profitable"])
        self.assertLess(outputs["margin_percent"], 0)

    def test_without_revenue_no_profit_is_claimed(self):
        outputs = self._run()["outputs"]
        self.assertEqual(outputs["margin"], -105.0)
        self.assertFalse(outputs["profitable"])
        self.assertIn("no discount, churn, refund or payment delay is modelled",
                      self._run()["limitations"])

    def test_negative_revenue_is_refused(self):
        with self.assertRaises(SimulationError):
            self._run(revenue_per_task=-1)


class ThermalAdapterTestCase(unittest.TestCase):
    """Heat a mass needs, in the units the caller actually gave."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("oven", "Oven")

    def tearDown(self):
        self.temp.cleanup()

    def run_thermal(self, **extra):
        parameters = {"mass": "4 kg", "specific_heat": "4186 J/kg/K",
                      "delta_t": "20 K"}
        parameters.update(extra)
        return self.brain.run_simulation("oven", "thermal", parameters)

    def test_the_heat_of_a_water_batch_is_computed(self):
        run = self.run_thermal()
        self.assertEqual(run["outputs"]["heat"]["as_text"], "334880 J")
        self.assertEqual(run["evidence"][0]["kind"], "model")
        self.assertIn("J/kg/K", run["evidence"][0]["expression"])

    def test_a_power_gives_the_heat_up_time(self):
        run = self.run_thermal(power="1500 W")
        self.assertEqual(run["outputs"]["heat_up_time"]["as_text"], "223.253 s")

    def test_a_wall_gives_a_rate_and_a_resistance(self):
        run = self.run_thermal(area="2 m^2", thickness="0.1 m",
                               conductivity="2 W/m/K")
        self.assertEqual(run["outputs"]["conduction_rate"]["as_text"], "800 W")
        self.assertEqual(run["outputs"]["thermal_resistance"]["as_text"],
                         "0.025 K/W")

    def test_half_a_wall_is_refused_instead_of_assumed(self):
        with self.assertRaises(SimulationError) as caught:
            self.run_thermal(area="2 m^2")
        self.assertIn("thickness", str(caught.exception))

    def test_a_mass_in_the_wrong_dimension_is_refused(self):
        with self.assertRaises(SimulationError) as caught:
            self.run_thermal(mass="4 K")
        self.assertIn("must be a kg quantity", str(caught.exception))

    def test_a_temperature_difference_cannot_be_given_in_degc(self):
        with self.assertRaises(SimulationError) as caught:
            self.run_thermal(delta_t="20 degC")
        self.assertIn("difference wrong", str(caught.exception))

    def test_a_negative_mass_is_refused(self):
        with self.assertRaises(SimulationError):
            self.run_thermal(mass="-4 kg")

    def test_the_run_carries_its_own_limits(self):
        run = self.run_thermal(power="1500 W")
        self.assertTrue(any("фазовых переходов" in item
                            for item in run["limitations"]))
        self.assertEqual(run["notice"], REALITY_NOTICE)

    def test_a_thermal_run_replays_to_the_same_numbers(self):
        run = self.run_thermal(power="1500 W")
        replay = self.brain.replay_simulation("oven", run["run_id"])
        self.assertTrue(replay["matches"], replay)

    def test_the_adapter_is_listed(self):
        names = [item["name"] for item in self.brain.simulation_adapters()]
        self.assertIn("thermal", names)
        self.assertIn("fluid", names)


class FluidAdapterTestCase(unittest.TestCase):
    """One straight pipe: continuity, mass flow, regime and pressure drop."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("pipe", "Pipe")
        self.base = {"density": "1000 kg/m^3", "velocity": "2 m/s",
                     "diameter": "0.05 m", "viscosity": "0.001 Pa*s"}

    def tearDown(self):
        self.temp.cleanup()

    def run_fluid(self, **extra):
        parameters = dict(self.base)
        parameters.update(extra)
        return self.brain.run_simulation("pipe", "fluid", parameters)

    def test_flow_and_mass_flow_follow_the_area(self):
        outputs = self.run_fluid()["outputs"]
        self.assertEqual(outputs["area"]["as_text"], "0.0019635 m^2")
        self.assertEqual(outputs["flow_rate"]["as_text"], "0.00392699 m^3/s")
        self.assertEqual(outputs["mass_flow"]["as_text"], "3.92699 kg/s")

    def test_the_regime_comes_from_the_reynolds_number(self):
        self.assertEqual(self.run_fluid()["outputs"]["reynolds"]["as_text"],
                         "100000")
        self.assertEqual(self.run_fluid()["outputs"]["regime"], "turbulent")
        slow = self.run_fluid(velocity="0.04 m/s")
        self.assertEqual(slow["outputs"]["regime"], "laminar")

    def test_a_pressure_drop_needs_its_friction_factor(self):
        with self.assertRaises(SimulationError) as caught:
            self.run_fluid(length="10 m")
        self.assertIn("friction_factor", str(caught.exception))
        with self.assertRaises(SimulationError):
            self.run_fluid(friction_factor="0.02")

    def test_a_pressure_drop_is_computed_when_both_are_given(self):
        run = self.run_fluid(length="10 m", friction_factor="0.02")
        self.assertEqual(run["outputs"]["pressure_drop"]["as_text"], "8000 Pa")

    def test_a_zero_viscosity_is_refused_rather_than_dividing_by_it(self):
        with self.assertRaises(SimulationError) as caught:
            self.run_fluid(viscosity="0 Pa*s")
        self.assertIn("greater than zero", str(caught.exception))

    def test_a_velocity_as_a_length_is_refused(self):
        with self.assertRaises(SimulationError) as caught:
            self.run_fluid(velocity="2 m")
        self.assertIn("must be a m/s quantity", str(caught.exception))

    def test_the_run_says_what_it_does_not_model(self):
        limitations = self.run_fluid()["limitations"]
        self.assertTrue(any("нет местных сопротивлений" in item
                            for item in limitations))


class PackSolverTestCase(unittest.TestCase):
    """A knowledge pack runs as a solver, with the pack's own validity notes."""

    VALUES = {"mass": "2 kg", "gravity": "9.81 m/s^2",
              "acceleration": "3 m/s^2", "distance": "0.4 m",
              "time": "2 s", "area": "0.01 m^2"}

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("arm", "Arm")

    def tearDown(self):
        self.temp.cleanup()

    def test_the_pack_adapter_is_listed(self):
        names = [item["name"] for item in self.brain.simulation_adapters()]
        self.assertIn("pack", names)

    def test_a_pack_produces_checked_outputs(self):
        run = self.brain.run_simulation("arm", "pack", {
            "pack": "mechanics", "values": self.VALUES})
        outputs = {key: item["as_text"] for key, item in run["outputs"].items()}
        self.assertEqual(outputs["weight"], "19.62 N")
        self.assertEqual(outputs["work"], "2.4 J")
        self.assertEqual(outputs["power"], "1.2 W")
        self.assertEqual(run["adapter"], "pack")
        self.assertEqual(run["schema_version"], SCHEMA_VERSION)
        self.assertTrue(run["limitations"][0])
        evidence = run["evidence"][0]
        self.assertEqual(evidence["kind"], "pack")
        self.assertEqual(len(evidence["validity"]), 7)
        self.assertTrue(evidence["validity"][0]["validity"])

    def test_a_pack_run_replays_to_the_same_numbers(self):
        run = self.brain.run_simulation("arm", "pack", {
            "pack": "electronics",
            "values": {"voltage": "12 V", "current": "0.5 A", "time": "2 s"}})
        replay = self.brain.replay_simulation("arm", run["run_id"])
        self.assertTrue(replay["comparable"])
        self.assertTrue(replay["matches"], replay)
        self.assertEqual(replay["outputs"]["power"]["as_text"], "6 W")

    def test_an_unknown_pack_is_refused_with_the_known_ones(self):
        with self.assertRaises(SimulationError) as caught:
            self.brain.run_simulation("arm", "pack",
                                      {"pack": "astrology", "values": {}})
        self.assertIn("mechanics", str(caught.exception))

    def test_a_missing_input_is_refused(self):
        with self.assertRaises(SimulationError) as caught:
            self.brain.run_simulation("arm", "pack", {
                "pack": "mechanics", "values": {"mass": "2 kg"}})
        self.assertIn("gravity", str(caught.exception))

    def test_a_wrong_dimension_is_refused(self):
        values = dict(self.VALUES, mass="2 m")
        with self.assertRaises(SimulationError) as caught:
            self.brain.run_simulation("arm", "pack", {
                "pack": "mechanics", "values": values})
        self.assertIn("mass must be a kg quantity", str(caught.exception))

    def test_values_must_be_an_object(self):
        with self.assertRaises(SimulationError) as caught:
            self.brain.run_simulation("arm", "pack", {
                "pack": "mechanics", "values": "mass=2 kg"})
        self.assertIn("object of quantities", str(caught.exception))

    def test_a_refused_run_is_not_recorded(self):
        with self.assertRaises(SimulationError):
            self.brain.run_simulation("arm", "pack",
                                      {"pack": "astrology", "values": {}})
        self.assertEqual(self.brain.simulation_runs("arm"), [])

    def test_the_solver_and_the_notebook_agree(self):
        run = self.brain.run_simulation("arm", "pack", {
            "pack": "electronics",
            "values": {"voltage": "12 V", "current": "0.5 A", "time": "2 s"}})
        notebook = self.brain.calculate_from_pack(
            "arm", "electronics",
            {"voltage": "12 V", "current": "0.5 A", "time": "2 s"})
        stored = {item["name"]: item["as_text"]
                  for item in notebook["results"]}
        for key, item in run["outputs"].items():
            self.assertEqual(item["as_text"], stored[key], key)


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
