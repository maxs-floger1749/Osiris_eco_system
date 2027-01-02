"""Formula packs: a domain workflow that ends in a checked notebook."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.knowledge import (  # noqa: E402
    PACKS, Knowledge, KnowledgeError)

MECHANICS = {"mass": "2 kg", "gravity": "9.81 m/s^2", "acceleration": "3 m/s^2",
             "distance": "0.4 m", "time": "2 s", "area": "0.01 m^2"}


class KnowledgeTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("arm", "Arm")
        self.knowledge = Knowledge(self.brain.store, self.brain.notebook)

    def tearDown(self):
        self.temp.cleanup()

    def test_every_pack_lists_its_formulas_and_its_limits(self):
        packs = {item["name"]: item for item in self.brain.knowledge_packs()}
        self.assertEqual(sorted(packs), ["electronics", "materials", "mechanics",
                                         "robotics"])
        for item in packs.values():
            self.assertGreater(item["formulas"], 0)
            self.assertTrue(item["limits"])
            self.assertTrue(item["description"])

    def test_every_formula_names_its_inputs_and_its_validity(self):
        pattern = r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}"
        for name, pack in PACKS.items():
            derived = {formula["key"] for formula in pack["formulas"]}
            inputs = {token for formula in pack["formulas"]
                      for token in re.findall(pattern, formula["expression"])
                      if token not in derived}
            seen: set[str] = set()
            for formula in pack["formulas"]:
                self.assertTrue(formula["title"], name)
                self.assertTrue(formula["validity"], formula["key"])
                self.assertTrue(formula["assumptions"], formula["key"])
                referenced = set(re.findall(pattern, formula["expression"]))
                # a formula may only use caller inputs or results defined above it
                self.assertTrue(referenced <= seen | inputs, formula["key"])
                self.assertFalse(formula["key"] in seen, formula["key"])
                seen.add(formula["key"])

    def test_required_inputs_are_the_ones_the_caller_must_supply(self):
        self.assertEqual(self.brain.knowledge_pack("electronics")["name"],
                         "electronics")
        required = self.knowledge.required_inputs("electronics")
        self.assertEqual(required, ["voltage", "current", "time"])
        self.assertNotIn("power", required)
        self.assertIn("power", self.knowledge.computed("electronics"))

    def test_a_pack_becomes_a_notebook_with_checked_numbers(self):
        notebook = self.brain.calculate_from_pack("arm", "mechanics", MECHANICS)
        values = {item["name"]: item["as_text"] for item in notebook["results"]}
        self.assertEqual(values["weight"], "19.62 N")
        self.assertEqual(values["force"], "6 N")
        self.assertEqual(values["work"], "2.4 J")
        self.assertEqual(values["power"], "1.2 W")
        self.assertEqual(values["pressure"], "600 Pa")
        self.assertEqual(values["speed"], "0.2 m/s")
        self.assertEqual(notebook["pack"], "mechanics")
        self.assertIn("weight", notebook["formula_keys"])
        self.assertTrue(notebook["pack_limits"])

    def test_the_pack_notebook_is_reproducible(self):
        saved = self.brain.calculate_from_pack("arm", "electronics",
                                               {"voltage": "12 V",
                                                "current": "0.5 A",
                                                "time": "2 s"})
        run = self.brain.run_notebook("arm", saved["notebook_id"])
        self.assertTrue(run["reproducible"], run)
        values = {item["name"]: item["recomputed"] for item in run["steps"]}
        self.assertEqual(values["power"], "6 W")
        self.assertEqual(values["resistance"], "24 V/A")
        self.assertEqual(values["charge"], "1 A*s")
        self.assertEqual(values["energy"], "12 J")

    def test_a_missing_input_is_refused_by_name(self):
        with self.assertRaises(KnowledgeError) as caught:
            self.brain.calculate_from_pack("arm", "mechanics",
                                           {"mass": "2 kg"})
        self.assertIn("gravity", str(caught.exception))
        self.assertIn("required inputs", str(caught.exception))
        self.assertEqual(self.brain.list_notebooks("arm"), [])

    def test_supplying_a_computed_value_is_refused(self):
        with self.assertRaises(KnowledgeError) as caught:
            self.brain.calculate_from_pack("arm", "electronics",
                                           {"voltage": "12 V", "current": "0.5 A",
                                            "time": "2 s", "power": "6 W"})
        self.assertIn("computes power itself", str(caught.exception))

    def test_an_unused_value_is_refused(self):
        with self.assertRaises(KnowledgeError) as caught:
            self.brain.calculate_from_pack("arm", "electronics",
                                           {"voltage": "12 V", "current": "0.5 A",
                                            "time": "2 s", "mass": "1 kg"})
        self.assertIn("does not use mass", str(caught.exception))

    def test_a_value_with_the_wrong_dimension_is_refused_by_the_pack(self):
        # the arithmetic engine alone would accept 2 m * 9.81 m/s^2 as a number
        bad = dict(MECHANICS, mass="2 m")
        with self.assertRaises(KnowledgeError) as caught:
            self.brain.calculate_from_pack("arm", "mechanics", bad)
        self.assertIn("mass must be a kg quantity, got m",
                      str(caught.exception))
        self.assertEqual(self.brain.list_notebooks("arm"), [])

    def test_a_value_that_is_not_a_quantity_is_refused(self):
        with self.assertRaises(KnowledgeError):
            self.brain.calculate_from_pack("arm", "mechanics",
                                           dict(MECHANICS, mass="тяжёлый"))

    def test_every_pack_input_has_a_declared_dimension(self):
        for name in PACKS:
            declared = set(self.knowledge.pack(name)["inputs"])
            self.assertEqual(set(self.knowledge.required_inputs(name)), declared,
                             name)

    def test_an_unknown_pack_is_refused_with_the_known_names(self):
        with self.assertRaises(KnowledgeError) as caught:
            self.brain.knowledge_pack("astrology")
        self.assertIn("mechanics", str(caught.exception))
        with self.assertRaises(KnowledgeError):
            self.brain.calculate_from_pack("arm", "astrology", {})

    def test_the_use_is_audited_and_survives_a_restart(self):
        saved = self.brain.calculate_from_pack("arm", "robotics", {
            "force": "20 N", "radius": "0.15 m", "circumference": "0.5 m",
            "revolutions": "10", "charge": "7200 A*s", "current": "2 A",
            "ratio": "3"})
        events = [item["event_type"] for item in self.brain.store.audit_events("arm")]
        self.assertIn("knowledge_pack_used", events)
        reopened = support.make_brain(self.db)
        run = reopened.run_notebook("arm", saved["notebook_id"])
        self.assertTrue(run["reproducible"])
        values = {item["name"]: item["recomputed"] for item in run["steps"]}
        self.assertEqual(values["torque"], "3 J")
        self.assertEqual(values["gear"], "9 J")
        self.assertEqual(values["runtime"], "3600 s")

    def test_a_pack_notebook_is_project_scoped(self):
        self.brain.ensure_project("other", "Other")
        saved = self.brain.calculate_from_pack("arm", "materials", {
            "mass": "5 kg", "volume": "0.002 m^3", "force": "10 N",
            "area": "4 m^2", "elongation": "0.001 m", "length": "2 m",
            "strength": "200 Pa"})
        self.assertEqual(self.brain.list_notebooks("other"), [])
        with self.assertRaises(KeyError):
            self.brain.notebook.get("other", saved["notebook_id"])
        self.assertEqual(len(self.brain.list_notebooks("arm")), 1)


class KnowledgeCliTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"

    def tearDown(self):
        self.temp.cleanup()

    def _run(self, *args):
        import contextlib
        import io

        from implementations.brain.cli import main
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--db", str(self.db), "--offline", *args])
        return code, out.getvalue()

    def test_list_show_and_calculate(self):
        self._run("init", "arm", "--name", "Arm")
        code, out = self._run("knowledge")
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out)["packs"]), 4)

        code, out = self._run("knowledge", "--pack", "electronics")
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out)["formulas"]), 4)

        code, out = self._run(
            "knowledge", "arm", "--pack", "electronics",
            "--value", "voltage=12 V", "--value", "current=0.5 A",
            "--value", "time=2 s")
        self.assertEqual(code, 0, out)
        notebook = json.loads(out)
        values = {item["name"]: item["as_text"] for item in notebook["results"]}
        self.assertEqual(values["power"], "6 W")

        code, out = self._run("notebook", "arm")
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out)), 1)

    def test_a_missing_value_exits_two(self):
        self._run("init", "arm", "--name", "Arm")
        code, _ = self._run("knowledge", "arm", "--pack", "mechanics",
                            "--value", "mass=2 kg")
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
