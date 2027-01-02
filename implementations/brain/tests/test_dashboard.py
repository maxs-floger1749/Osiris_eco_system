"""The fleet view: every project, one history, money never mixed across codes."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.companion import HealthObservation  # noqa: E402
from implementations.brain.monitoring import dashboard  # noqa: E402


class DashboardTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.brain = support.make_brain(Path(self.temp.name) / "brain.db")
        for project in ("alpha", "beta"):
            self.brain.ensure_project(project, project.title())

    def tearDown(self):
        self.temp.cleanup()

    def test_every_registered_project_appears(self):
        view = dashboard(self.brain)
        self.assertEqual([row["project_id"] for row in view["projects"]],
                         ["alpha", "beta"])
        self.assertEqual(view["fleet"]["project_count"], 2)

    def test_a_subset_can_be_asked_for(self):
        view = dashboard(self.brain, ["beta"])
        self.assertEqual([row["project_id"] for row in view["projects"]],
                         ["beta"])

    def test_money_is_summed_inside_a_currency_only(self):
        self.brain.record_money("alpha", "expense", 50)
        self.brain.record_money("beta", "expense", 70, currency="USD")
        fleet = dashboard(self.brain)["fleet"]["money"]
        self.assertEqual(fleet["RUB"]["spend"], 50.0)
        self.assertEqual(fleet["USD"]["spend"], 70.0)
        self.assertEqual(fleet["RUB"]["net"], -50.0)
        self.assertNotIn("total", fleet)

    def test_task_counts_add_up_across_projects(self):
        self.brain.store.add_task("alpha", "t-1", "analysis", "One", {})
        self.brain.store.add_task("beta", "t-2", "analysis", "Two", {})
        self.brain.store.add_task("beta", "t-3", "analysis", "Three", {})
        tasks = dashboard(self.brain)["fleet"]["tasks"]
        self.assertEqual(tasks["queued"], 3)
        self.assertEqual(tasks["total"], 3)

    def test_a_paused_project_is_named_in_the_fleet_summary(self):
        self.brain.pause("operator check")
        fleet = dashboard(self.brain)["fleet"]
        self.assertEqual(fleet["paused"], ["alpha", "beta"])
        names = {item["name"] for item in dashboard(self.brain)["attention"]}
        self.assertIn("brain_paused", names)

    def test_an_overrun_names_the_project_that_overspent(self):
        self.brain.record_money("alpha", "expense", 500)
        view = dashboard(self.brain, budget=100)
        self.assertEqual(view["fleet"]["over_budget"], ["alpha"])
        overrun = [item for item in view["attention"]
                   if item["name"] == "budget_exceeded"]
        self.assertEqual([item["project"] for item in overrun], ["alpha"])

    def test_history_counts_the_events_of_the_last_days(self):
        self.brain.store.add_task("alpha", "t-1", "analysis", "One", {})
        history = dashboard(self.brain, history_days=7)["history"]
        self.assertEqual(history["days"], 7)
        self.assertGreater(history["total"], 0)
        self.assertTrue(all(item["count"] > 0 for item in history["series"]))

    def test_a_chain_that_does_not_verify_is_named(self):
        self.brain.store.add_task("alpha", "t-1", "analysis", "One", {})
        db = self.brain.store._connect()
        try:
            row = db.execute("SELECT project_id FROM brain_events"
                             " ORDER BY sequence DESC LIMIT 1").fetchone()
            db.execute("UPDATE brain_events SET payload_json='{}'"
                       " WHERE sequence=(SELECT MAX(sequence) FROM brain_events)")
            db.commit()
        finally:
            db.close()
        view = dashboard(self.brain)
        # One log, one chain: a break anywhere invalidates every project's
        # verdict, which is what makes the fleet view worth looking at.
        self.assertEqual(view["fleet"]["broken_chains"], ["alpha", "beta"])
        self.assertIn(row["project_id"], view["fleet"]["broken_chains"])
        self.assertFalse(any(item["audit_chain_valid"]
                             for item in view["projects"]))

    def test_personal_data_never_reaches_the_fleet_view(self):
        self.brain.companion.grant("alpha", "health_reading")
        self.brain.companion.record_observation(
            "alpha", HealthObservation(kind="resting_hr", value=58, unit="bpm",
                                       measured_at="2027-01-01T08:00:00+00:00"))
        text = str(dashboard(self.brain))
        self.assertNotIn("resting_hr", text)
        self.assertNotIn("bpm", text)

    def test_the_notes_say_what_the_view_refuses_to_do(self):
        notes = " ".join(dashboard(self.brain)["notes"])
        self.assertIn("персональные данные", notes)
        self.assertIn("валюты", notes)


if __name__ == "__main__":
    unittest.main()
