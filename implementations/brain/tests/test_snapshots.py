"""Stored fleet snapshots: a trend you can verify, not a number you must trust."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain import monitoring  # noqa: E402

DAY = 86400.0
T0 = 1_800_000_000.0


class CaptureTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.brain = support.make_brain(Path(self.temp.name) / "brain.db")
        for project in ("alpha", "beta"):
            self.brain.ensure_project(project, project.title())

    def tearDown(self):
        self.temp.cleanup()

    def capture(self, day=0.0, **kwargs):
        return monitoring.capture(self.brain, now=T0 + day * DAY, **kwargs)

    def test_a_capture_is_stored_and_returned(self):
        stored = self.capture()
        self.assertTrue(stored["snapshot_id"].startswith("snap-"))
        self.assertEqual(stored["prev_digest"], "")
        listed = monitoring.captures(self.brain, now=T0)
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["digest"], stored["digest"])

    def test_each_capture_chains_to_the_previous_digest(self):
        first = self.capture(0)
        second = self.capture(1)
        self.assertEqual(second["prev_digest"], first["digest"])
        self.assertNotEqual(second["digest"], first["digest"])

    def test_the_series_verifies_when_nothing_was_touched(self):
        self.capture(0)
        self.capture(1)
        verdict = monitoring.verify_captures(self.brain)
        self.assertTrue(verdict["ok"])
        self.assertEqual(verdict["captures"], 2)
        self.assertEqual(verdict["broken"], [])

    def test_an_edited_payload_is_detected(self):
        first = self.capture(0)
        second = self.capture(1)
        db = self.brain.store._connect()
        try:
            db.execute("UPDATE brain_snapshots SET payload_json="
                       "REPLACE(payload_json, '\"tasks_total\":0',"
                       " '\"tasks_total\":99')")
            db.commit()
        finally:
            db.close()
        verdict = monitoring.verify_captures(self.brain)
        self.assertFalse(verdict["ok"])
        # The edit breaks its own capture and every link that trusted it.
        self.assertIn(first["snapshot_id"], verdict["broken"])
        self.assertIn(second["snapshot_id"], verdict["broken"])

    def test_a_removed_capture_in_the_middle_is_detected(self):
        for day in (0, 1, 2):
            self.capture(day)
        db = self.brain.store._connect()
        try:
            db.execute("DELETE FROM brain_snapshots WHERE captured < ?",
                       (T0 + 0.5 * DAY,))
            db.commit()
        finally:
            db.close()
        self.assertFalse(monitoring.verify_captures(self.brain)["ok"])

    def test_the_trend_says_what_changed_between_the_ends(self):
        self.brain.record_money("alpha", "expense", 50)
        self.brain.store.add_task("alpha", "t-1", "analysis", "One", {})
        self.capture(0)
        self.brain.record_money("alpha", "expense", 25)
        self.brain.store.add_task("beta", "t-2", "analysis", "Two", {})
        self.capture(7)
        trend = monitoring.trend(self.brain, days=30, now=T0 + 7 * DAY)
        self.assertEqual(trend["captures"], 2)
        self.assertEqual(trend["delta"]["spend"], {"RUB": 25.0})
        self.assertEqual(trend["delta"]["tasks_total"], 1)
        self.assertEqual(trend["delta"]["span_seconds"], 7 * DAY)
        self.assertTrue(trend["verified"]["ok"])

    def test_currencies_are_compared_one_by_one(self):
        self.brain.record_money("alpha", "expense", 50)
        self.capture(0)
        self.brain.record_money("beta", "expense", 70, currency="USD")
        self.capture(1)
        delta = monitoring.trend(self.brain, days=30,
                                 now=T0 + DAY)["delta"]["spend"]
        self.assertEqual(delta, {"RUB": 0.0, "USD": 70.0})

    def test_a_single_capture_admits_it_cannot_show_a_change(self):
        self.capture(0)
        trend = monitoring.trend(self.brain, days=30, now=T0)
        self.assertIsNone(trend["delta"])
        self.assertIn("минимум два снимка", trend["note"])

    def test_a_project_can_be_tracked_on_its_own(self):
        self.brain.record_money("alpha", "expense", 10)
        self.brain.record_money("beta", "expense", 99)
        self.capture(0)
        self.brain.record_money("alpha", "expense", 5)
        self.capture(1)
        trend = monitoring.trend(self.brain, days=30, project_id="alpha",
                                 now=T0 + DAY)
        self.assertEqual(trend["delta"]["spend"], {"RUB": 5.0})
        self.assertEqual(trend["project_id"], "alpha")

    def test_the_window_excludes_old_captures(self):
        self.capture(0)
        self.capture(40)
        trend = monitoring.trend(self.brain, days=7, now=T0 + 40 * DAY)
        self.assertEqual(trend["captures"], 1)

    def test_pruning_keeps_the_chain_verifiable_through_an_anchor(self):
        for day in (0, 1, 2):
            self.capture(day)
        removed = monitoring.prune_captures(self.brain, keep_days=1.5,
                                            now=T0 + 2 * DAY)
        self.assertEqual(removed["removed"], 1)
        verdict = monitoring.verify_captures(self.brain)
        self.assertTrue(verdict["ok"])
        self.assertTrue(verdict["anchored"])

    def test_pruning_is_audited(self):
        self.capture(0)
        self.capture(10)
        monitoring.prune_captures(self.brain, keep_days=1, now=T0 + 10 * DAY)
        kinds = [row["event_type"]
                 for row in self.brain.store.audit_events()]
        self.assertIn("fleet_snapshots_pruned", kinds)

    def test_a_capture_is_audited_without_its_numbers(self):
        self.brain.record_money("alpha", "expense", 1234.5)
        stored = self.capture(0)
        events = [row for row in self.brain.store.audit_events()
                  if row["event_type"] == "fleet_snapshot_captured"]
        self.assertEqual(len(events), 1)
        self.assertIn(stored["digest"], events[0]["payload_json"])
        self.assertNotIn("1234.5", events[0]["payload_json"])

    def test_personal_data_never_enters_a_capture(self):
        self.brain.companion.grant("alpha", "health_reading")
        from implementations.brain.companion import HealthObservation
        self.brain.companion.record_observation(
            "alpha", HealthObservation(kind="resting_hr", value=58, unit="bpm",
                                       measured_at="2027-01-01T08:00:00+00:00"))
        stored = self.capture(0)
        text = str(stored["payload"])
        self.assertNotIn("resting_hr", text)
        self.assertNotIn("bpm", text)

    def test_the_dashboard_reports_how_fresh_the_series_is(self):
        before = monitoring.dashboard(self.brain, now=T0)["snapshots"]
        self.assertEqual(before["count"], 0)
        self.assertIsNone(before["latest_age_seconds"])
        self.capture(0)
        after = monitoring.dashboard(self.brain, now=T0 + DAY)["snapshots"]
        self.assertEqual(after["count"], 1)
        self.assertEqual(after["latest_age_seconds"], DAY)
        self.assertTrue(after["chain_ok"])

    def test_a_capture_can_be_limited_to_a_subset_of_projects(self):
        stored = self.capture(0, projects=["beta"])
        self.assertEqual([row["project_id"]
                          for row in stored["payload"]["projects"]], ["beta"])

    def test_a_series_that_was_never_started_is_not_an_alarm(self):
        names = {item["name"]
                 for item in monitoring.alerts(self.brain, now=T0)["alerts"]}
        self.assertNotIn("snapshot_stale", names)

    def test_a_stale_series_is_reported(self):
        self.capture(0)
        result = monitoring.alerts(self.brain, now=T0 + 3 * DAY)
        stale = [item for item in result["alerts"]
                 if item["name"] == "snapshot_stale"]
        self.assertEqual(len(stale), 1)
        self.assertEqual(stale[0]["value"], 3 * DAY)
        self.assertEqual(result["thresholds"]["snapshot_stale_seconds"],
                         172800.0)

    def test_a_fresh_series_is_not_reported(self):
        self.capture(0)
        names = {item["name"]
                 for item in monitoring.alerts(self.brain,
                                               now=T0 + 3600)["alerts"]}
        self.assertNotIn("snapshot_stale", names)

    def test_the_stale_threshold_can_be_raised(self):
        self.capture(0)
        names = {item["name"] for item in monitoring.alerts(
            self.brain, thresholds={"snapshot_stale_seconds": 10 * DAY},
            now=T0 + 3 * DAY)["alerts"]}
        self.assertNotIn("snapshot_stale", names)

    def test_a_series_that_does_not_reconcile_is_reported(self):
        self.capture(0)
        db = self.brain.store._connect()
        try:
            db.execute("UPDATE brain_snapshots SET payload_json='{}'")
            db.commit()
        finally:
            db.close()
        names = {item["name"]
                 for item in monitoring.alerts(self.brain, now=T0)["alerts"]}
        self.assertIn("snapshot_chain_broken", names)

    def test_an_overrun_is_recorded_in_the_capture(self):
        self.brain.record_money("alpha", "expense", 500)
        stored = monitoring.capture(self.brain, budget=100, now=T0)
        self.assertEqual(stored["payload"]["fleet"]["over_budget"], ["alpha"])
        self.assertEqual(stored["payload"]["fleet"]["spend"], {"RUB": 500.0})


if __name__ == "__main__":
    unittest.main()
