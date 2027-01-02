"""Declarative functions: data, not code, and never a way around a marking."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.ontology import (  # noqa: E402
    MAX_EXPRESSION_DEPTH, MAX_EXPRESSION_NODES, OntologyError)


def _sum_costs(link="has_part"):
    return {"op": "link_sum", "link": link, "property": "cost"}


class FunctionTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.brain = support.make_brain(Path(self.temp.name) / "brain.db")
        self.brain.ensure_project("lab", "Lab")
        self.brain.companion.grant("lab", "ontology_write")
        self.ontology = self.brain.ontology
        self.ontology.define_object_type("lab", "Part", {
            "cost": {"type": "number"},
            "secret_cost": {"type": "number", "marking": "finance"}})
        self.ontology.define_object_type("lab", "Machine", {
            "name": {"type": "string", "required": True},
            "hourly": {"type": "number"},
            "label": {"type": "string"}})
        self.ontology.define_link_type("lab", "has_part", "Machine", "Part")
        self.ontology.grant_marking("lab", "finance")
        self.ontology.upsert_object("lab", "Machine", "m1",
                                    {"name": "Pump", "hourly": 2.0})
        for index, cost in enumerate((10.0, 32.5)):
            self.ontology.upsert_object(
                "lab", "Part", f"p{index}",
                {"cost": cost, "secret_cost": 100.0})
            self.ontology.link_objects("lab", "has_part", "Machine:m1",
                                       f"Part:p{index}")

    def tearDown(self):
        self.temp.cleanup()

    def define(self, name, expression, target="Machine"):
        return self.brain.ontology_define_function("lab", name, target,
                                                   expression)

    def test_a_function_is_declared_and_listed(self):
        self.define("parts_cost", _sum_costs())
        listed = self.brain.ontology_functions("lab")
        self.assertEqual([item["function_name"] for item in listed],
                         ["parts_cost"])
        self.assertEqual(listed[0]["target_type"], "Machine")

    def test_arithmetic_over_an_object_and_its_links(self):
        self.define("parts_cost", {"op": "mul", "args": [
            _sum_costs(), {"op": "prop", "name": "hourly"}]})
        result = self.brain.ontology_compute("lab", "parts_cost", "Machine:m1")
        self.assertEqual(result["value"], 85.0)
        self.assertFalse(result["withheld"])

    def test_computed_values_appear_on_the_object_itself(self):
        self.define("parts_cost", _sum_costs())
        self.define("part_count", {"op": "link_count", "link": "has_part"})
        machine = self.brain.ontology_object("lab", "Machine:m1")
        self.assertEqual(machine["computed"], {"parts_cost": 42.5,
                                               "part_count": 2})
        self.assertEqual(machine["computed_withheld"], [])

    def test_a_typo_is_refused_when_the_function_is_defined(self):
        with self.assertRaises(OntologyError) as caught:
            self.define("broken", {"op": "prop", "name": "hourly_rate"})
        self.assertIn("hourly_rate", str(caught.exception))

    def test_an_unknown_operation_is_refused(self):
        with self.assertRaises(OntologyError):
            self.define("shell", {"op": "exec", "code": "import os"})

    def test_extra_fields_are_refused_so_nothing_rides_along(self):
        with self.assertRaises(OntologyError) as caught:
            self.define("sneaky", {"op": "prop", "name": "name",
                                   "eval": "__import__('os')"})
        self.assertIn("eval", str(caught.exception))

    def test_an_aggregate_must_name_a_real_property_of_the_target_type(self):
        with self.assertRaises(OntologyError):
            self.define("bad", {"op": "link_sum", "link": "has_part",
                                "property": "price"})

    def test_a_link_that_does_not_start_here_is_refused(self):
        with self.assertRaises(OntologyError):
            self.define("bad", {"op": "link_count", "link": "has_part"},
                        target="Part")

    def test_depth_and_size_are_bounded(self):
        deep: dict = {"op": "prop", "name": "hourly"}
        for _ in range(MAX_EXPRESSION_DEPTH + 1):
            deep = {"op": "add", "args": [deep, {"op": "const", "value": 1}]}
        with self.assertRaises(OntologyError):
            self.define("deep", deep)
        wide = {"op": "add", "args": [
            {"op": "prop", "name": "hourly"}, {"op": "prop", "name": "hourly"}]}
        for _ in range(MAX_EXPRESSION_NODES):
            wide = {"op": "add", "args": [wide, {"op": "const", "value": 1}]}
        with self.assertRaises(OntologyError):
            self.define("wide", wide)

    def test_a_function_that_reads_a_marked_property_withholds_the_value(self):
        self.define("secret", {"op": "prop", "name": "secret_cost"},
                    target="Part")
        self.assertEqual(
            self.brain.ontology_compute("lab", "secret", "Part:p0")["value"],
            100.0)
        self.ontology.revoke_marking("lab", "finance")
        outcome = self.brain.ontology_compute("lab", "secret", "Part:p0")
        self.assertIsNone(outcome["value"])
        self.assertTrue(outcome["withheld"])
        self.assertIn("finance", outcome["reason"])

    def test_a_withheld_input_does_not_leak_through_arithmetic(self):
        self.define("secret", {"op": "prop", "name": "secret_cost"},
                    target="Part")
        self.define("secret_doubled", {"op": "mul", "args": [
            {"op": "prop", "name": "secret_cost"},
            {"op": "const", "value": 2}]}, target="Part")
        self.ontology.revoke_marking("lab", "finance")
        self.assertTrue(self.brain.ontology_compute(
            "lab", "secret_doubled", "Part:p0")["withheld"])
        self.assertNotIn("secret_doubled",
                         self.brain.ontology_object("lab", "Part:p0")["computed"])

    def test_missing_values_are_null_and_propagate(self):
        self.ontology.upsert_object("lab", "Part", "p9", {"cost": 1.0})
        self.define("doubled", {"op": "mul", "args": [
            {"op": "prop", "name": "hourly"}, {"op": "const", "value": 2}]})
        self.ontology.upsert_object("lab", "Machine", "m2", {"name": "Dry"})
        self.assertIsNone(self.brain.ontology_compute(
            "lab", "doubled", "Machine:m2")["value"])

    def test_division_by_zero_is_reported_not_raised(self):
        self.define("ratio", {"op": "div", "args": [
            {"op": "prop", "name": "hourly"}, {"op": "const", "value": 0}]})
        outcome = self.brain.ontology_compute("lab", "ratio", "Machine:m1")
        self.assertIsNone(outcome["value"])
        self.assertIn("ноль", outcome["error"])

    def test_a_runtime_error_does_not_break_the_object_view(self):
        self.define("ratio", {"op": "div", "args": [
            {"op": "prop", "name": "hourly"}, {"op": "const", "value": 0}]})
        machine = self.brain.ontology_object("lab", "Machine:m1")
        self.assertEqual(machine["computed"], {})
        self.assertIn("ratio", machine["computed_errors"])

    def test_conditions_and_comparisons(self):
        self.define("expensive", {"op": "cmp", "cmp": "gt", "args": [
            _sum_costs(), {"op": "const", "value": 40}]})
        self.define("verdict", {"op": "if", "cond": {"op": "cmp", "cmp": "gt",
                                                     "args": [_sum_costs(),
                                                              {"op": "const",
                                                               "value": 40}]},
                                "then": {"op": "const", "value": "review"},
                                "else": {"op": "const", "value": "ok"}})
        machine = self.brain.ontology_object("lab", "Machine:m1")
        self.assertTrue(machine["computed"]["expensive"])
        self.assertEqual(machine["computed"]["verdict"], "review")

    def test_coalesce_picks_the_first_present_value(self):
        self.define("label_or_name", {"op": "coalesce", "args": [
            {"op": "prop", "name": "label"},
            {"op": "prop", "name": "name"}]})
        self.assertEqual(self.brain.ontology_compute(
            "lab", "label_or_name", "Machine:m1")["value"], "Pump")

    def test_a_function_is_bound_to_its_target_type(self):
        self.define("parts_cost", _sum_costs())
        with self.assertRaises(OntologyError):
            self.brain.ontology_compute("lab", "parts_cost", "Part:p0")

    def test_defining_needs_the_consent(self):
        self.brain.companion.revoke("lab", "ontology_write")
        with self.assertRaises(Exception):
            self.define("parts_cost", _sum_costs())

    def test_defining_and_deleting_are_audited(self):
        self.define("parts_cost", _sum_costs())
        self.brain.ontology_delete_function("lab", "parts_cost")
        events = [row["event_type"]
                  for row in self.brain.store.audit_events("lab")]
        self.assertIn("ontology_function_defined", events)
        self.assertIn("ontology_function_deleted", events)
        self.assertEqual(self.brain.ontology_functions("lab"), [])

    def test_summary_counts_functions(self):
        self.define("parts_cost", _sum_costs())
        self.assertEqual(self.brain.ontology_summary("lab")["functions"], 1)

    def test_deleting_an_unknown_function_says_so(self):
        with self.assertRaises(OntologyError):
            self.brain.ontology_delete_function("lab", "nothing")

    def test_a_function_cannot_be_defined_on_an_unknown_type(self):
        with self.assertRaises(OntologyError):
            self.define("x", _sum_costs(), target="Ghost")


if __name__ == "__main__":
    unittest.main()
