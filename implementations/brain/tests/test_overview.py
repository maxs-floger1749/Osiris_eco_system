"""One operator view assembled from the modules that own each number."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.companion import HealthObservation  # noqa: E402
from implementations.brain.monitoring import overview  # noqa: E402


class OverviewTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.brain = support.make_brain(Path(self.temp.name) / "brain.db")
        self.brain.ensure_project("lab", "Lab")
        self.brain.ensure_project("other", "Other")

    def tearDown(self):
        self.temp.cleanup()

    def test_a_fresh_project_reports_its_whole_state(self):
        view = overview(self.brain, "lab")
        self.assertEqual(view["project_id"], "lab")
        for key in ("queue", "approvals", "audit", "money", "budget",
                    "ontology", "retention", "consent", "eva", "fitness",
                    "providers", "attention"):
            self.assertIn(key, view)
        self.assertTrue(view["audit"]["chain_valid"])
        self.assertEqual(view["queue"]["total"], 0)
        self.assertEqual(view["approvals"]["pending"], 0)
        self.assertEqual(view["budget"]["booked_spend"], 0.0)

    def _reading(self, kind="resting_hr", value=58.0):
        return HealthObservation(kind=kind, value=value, unit="bpm",
                                 measured_at="2027-01-01T08:00:00+00:00")

    def test_personal_data_is_withheld_without_consent(self):
        self.brain.companion.grant("lab", "health_reading")
        self.brain.companion.record_observation("lab", self._reading())
        self.brain.companion.revoke("lab", "health_reading")
        view = overview(self.brain, "lab")
        self.assertTrue(view["eva"]["withheld"])
        self.assertIn("health_reading", view["eva"]["reason"])
        self.assertTrue(view["fitness"]["withheld"])
        self.assertNotIn("resting_hr", str(view["eva"]))

    def test_granted_consent_shows_the_count_but_not_the_values(self):
        self.brain.companion.grant("lab", "health_reading")
        self.brain.companion.record_observation("lab", self._reading())
        view = overview(self.brain, "lab")
        self.assertEqual(view["eva"]["observations"], 1)
        self.assertEqual(view["eva"]["kinds"], ["resting_hr"])
        self.assertNotIn("58", str(view["eva"]))

    def test_an_overrun_appears_in_attention(self):
        self.brain.record_money("lab", "expense", 120)
        view = overview(self.brain, "lab", budget=100)
        self.assertTrue(view["budget"]["over_budget"])
        names = [item["name"] for item in view["attention"]]
        self.assertIn("budget_exceeded", names)

    def test_a_paused_brain_appears_in_attention(self):
        self.brain.pause("operator check")
        view = overview(self.brain, "lab")
        self.assertTrue(view["paused"])
        self.assertIn("brain_paused", [item["name"] for item in view["attention"]])

    def test_another_project_is_not_counted(self):
        self.brain.record_money("other", "expense", 500)
        self.brain.companion.grant("other", "health_reading")
        self.brain.companion.record_observation("other", self._reading())
        view = overview(self.brain, "lab")
        self.assertEqual(view["budget"]["booked_spend"], 0.0)
        self.assertTrue(view["eva"]["withheld"])

    def test_retention_shows_what_may_age_and_what_never_will(self):
        view = overview(self.brain, "lab")
        self.assertIn("events", view["retention"]["protected_domains"])
        self.assertEqual(view["retention"]["purgeable_rows"], 0)

    def test_ontology_counts_come_from_the_ontology_itself(self):
        self.brain.companion.grant("lab", "ontology_write")
        self.brain.ontology_define_object_type(
            "lab", "Asset", {"name": {"type": "string", "required": True}})
        self.brain.ontology_put_object("lab", "Asset", "pump-1",
                                       {"name": "Pump 1"})
        view = overview(self.brain, "lab")
        self.assertGreaterEqual(view["ontology"]["objects"], 1)

    def test_an_unknown_project_is_refused(self):
        with self.assertRaises(Exception):
            overview(self.brain, "ghost")


if __name__ == "__main__":
    unittest.main()
