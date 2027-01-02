"""Retention removes operational rows and refuses to touch evidence."""
import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.cli import main  # noqa: E402
from implementations.brain.retention import (  # noqa: E402
    DEFAULT_DAYS, PROTECTED, PURGEABLE, RetentionError)


class RetentionTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("lab", "Lab")
        self.brain.ensure_project("other", "Other")

    def tearDown(self):
        self.temp.cleanup()

    def backdate(self, table, column, project="lab", value="2020-01-01T00:00:00"):
        with self.brain.store._tx() as db:
            db.execute(f"UPDATE {table} SET {column}=? WHERE project_id=?",
                       (value, project))

    def a_run(self, project="lab"):
        return self.brain.run_simulation(project, "units", {
            "expression": "2 kg * 3 m/s^2", "value": "6 N"})

    def test_the_policy_names_what_it_protects_and_why(self):
        policies = self.brain.retention_policies()
        purgeable = {item["domain"] for item in policies["purgeable"]}
        protected = {item["domain"] for item in policies["protected"]}
        self.assertIn("simulation_runs", purgeable)
        self.assertIn("events", protected)
        self.assertIn("research_sources", protected)
        self.assertIn("approvals", protected)
        self.assertEqual(policies["default_days"], DEFAULT_DAYS)
        self.assertFalse(purgeable & protected)
        for item in policies["protected"]:
            self.assertTrue(item["reason"], item)

    def test_a_fresh_run_is_not_in_the_plan(self):
        self.a_run()
        plan = self.brain.retention_plan("lab", 30)
        runs = next(item for item in plan["purgeable"]
                    if item["domain"] == "simulation_runs")
        self.assertEqual(runs["rows"], 0)
        self.assertIn("ничего не удалено", plan["note"])

    def test_an_old_run_appears_in_the_plan_and_is_removed_on_apply(self):
        self.a_run()
        self.backdate("brain_simulation_runs", "created")
        plan = self.brain.retention_plan("lab", 30)
        runs = next(item for item in plan["purgeable"]
                    if item["domain"] == "simulation_runs")
        self.assertEqual(runs["rows"], 1)
        self.assertEqual(runs["oldest"], "2020-01-01T00:00:00")
        with self.assertRaises(RetentionError):
            self.brain.retention_apply("lab", 30)
        report = self.brain.retention_apply("lab", 30, confirm=True)
        self.assertEqual(report["removed"]["simulation_runs"], 1)
        self.assertEqual(self.brain.simulation_runs("lab"), [])

    def test_an_archive_is_written_and_hashed_before_the_delete(self):
        self.a_run()
        self.backdate("brain_simulation_runs", "created")
        archive_dir = Path(self.temp.name) / "archive"
        report = self.brain.retention_apply("lab", 30, confirm=True,
                                            archive_dir=str(archive_dir))
        archive = report["archive"]
        self.assertEqual(archive["total"], 1)
        data = Path(archive["file"]).read_text(encoding="utf-8")
        manifest = json.loads(Path(archive["manifest"]).read_text(encoding="utf-8"))
        digest = hashlib.sha256(data.encode("utf-8")).hexdigest()
        self.assertEqual(manifest["sha256"], digest)
        self.assertEqual(manifest["rows"]["simulation_runs"], 1)
        self.assertEqual(json.loads(data.splitlines()[0])["domain"],
                         "simulation_runs")
        self.assertEqual(self.brain.simulation_runs("lab"), [])

    def test_a_failed_archive_leaves_every_row_in_place(self):
        self.a_run()
        self.backdate("brain_simulation_runs", "created")
        blocked = Path(self.temp.name) / "not-a-directory"
        blocked.write_text("file, not a directory", encoding="utf-8")
        with self.assertRaises((OSError, RetentionError)):
            self.brain.retention_apply("lab", 30, confirm=True,
                                       archive_dir=str(blocked))
        self.assertEqual(len(self.brain.simulation_runs("lab")), 1)

    def test_an_apply_without_an_archive_says_so(self):
        self.a_run()
        self.backdate("brain_simulation_runs", "created")
        report = self.brain.retention_apply("lab", 30, confirm=True)
        self.assertIsNone(report["archive"])
        self.assertIn("без архива", report["archive_hint"])

    def test_the_archive_name_cannot_leave_its_directory(self):
        self.brain.ensure_project("odd..name", "Odd")
        self.brain.run_simulation("odd..name", "units",
                                  {"expression": "1 m", "value": "1 m"})
        self.backdate("brain_simulation_runs", "created", project="odd..name")
        archive_dir = Path(self.temp.name) / "archive"
        report = self.brain.retention_apply("odd..name", 30, confirm=True,
                                            archive_dir=str(archive_dir))
        written = Path(report["archive"]["file"])
        self.assertEqual(written.parent.resolve(), archive_dir.resolve())
        self.assertNotIn("..", written.name)

    def test_the_archive_event_records_the_hash_not_the_rows(self):
        self.a_run()
        self.backdate("brain_simulation_runs", "created")
        archive_dir = Path(self.temp.name) / "archive"
        report = self.brain.retention_apply("lab", 30, confirm=True,
                                            archive_dir=str(archive_dir))
        events = [event for event in self.brain.store.audit_events("lab")
                  if event["event_type"] == "retention_archived"]
        self.assertEqual(len(events), 1)
        payload = json.loads(events[0]["payload_json"])
        self.assertEqual(payload["sha256"], report["archive"]["sha256"])
        self.assertNotIn("6 N", events[0]["payload_json"])
        self.assertTrue(self.brain.store.verify_audit_chain())

    def test_the_event_log_is_protected(self):
        self.a_run()
        before = {event["event_hash"] for event in
                  self.brain.store.audit_events("lab")}
        self.assertGreater(len(before), 0)
        plan = self.brain.retention_plan("lab", 1)
        self.assertNotIn("events", [item["domain"] for item in plan["purgeable"]])
        self.brain.retention_apply("lab", 1, confirm=True)
        # the retention event is appended; no earlier event may disappear
        after = {event["event_hash"] for event in
                 self.brain.store.audit_events("lab")}
        self.assertTrue(before <= after)
        self.assertTrue(self.brain.store.verify_audit_chain())

    def test_touching_an_event_row_is_what_the_chain_detects(self):
        """Why retention refuses: editing a stored event is visible, deleting is worse."""
        self.a_run()
        self.assertTrue(self.brain.store.verify_audit_chain())
        self.backdate("brain_events", "timestamp")
        self.assertFalse(self.brain.store.verify_audit_chain())

    def test_another_project_is_untouched(self):
        self.a_run("lab")
        self.a_run("other")
        self.backdate("brain_simulation_runs", "created", project="lab")
        self.backdate("brain_simulation_runs", "created", project="other")
        self.brain.retention_apply("lab", 30, confirm=True)
        self.assertEqual(len(self.brain.simulation_runs("lab")), 0)
        self.assertEqual(len(self.brain.simulation_runs("other")), 1)

    def test_health_observations_are_purged_by_policy_without_consent(self):
        self.brain.eva_consent("lab", "health_reading", grant=True)
        self.brain.record_health_observation("lab", {
            "kind": "resting_hr", "value": 58, "unit": "bpm",
            "measured_at": "2020-01-01T00:00:00Z"})
        self.brain.record_health_observation("lab", {
            "kind": "resting_hr", "value": 60, "unit": "bpm",
            "measured_at": "2026-12-30T00:00:00Z"})
        self.brain.eva_consent("lab", "health_reading", revoke=True)

        plan = self.brain.retention_plan("lab", 365)
        self.assertEqual(plan["health"]["rows"], 1)
        report = self.brain.retention_apply("lab", 365, confirm=True)
        self.assertEqual(report["removed"]["eva_observations"], 1)
        self.brain.eva_consent("lab", "health_reading", grant=True)
        remaining = self.brain.health_timeline("lab")["observations"]
        self.assertEqual([item["value"] for item in remaining], [60.0])
        actions = [item["action"] for item in self.brain.eva_audit("lab")]
        self.assertIn("observations_purged", actions)
        detail = next(item["detail"] for item in self.brain.eva_audit("lab")
                      if item["action"] == "observations_purged")
        self.assertIn("1 removed", detail)
        self.assertNotIn("58", detail)

    def test_the_apply_is_recorded_in_the_event_log(self):
        self.a_run()
        self.backdate("brain_simulation_runs", "created")
        self.brain.retention_apply("lab", 30, confirm=True)
        events = [event for event in self.brain.store.audit_events("lab")
                  if event["event_type"] == "retention_applied"]
        self.assertEqual(len(events), 1)
        payload = json.loads(events[0]["payload_json"])
        self.assertEqual(payload["removed"]["simulation_runs"], 1)
        self.assertEqual(payload["days"], 30)

    def test_a_nonsense_window_is_refused(self):
        for days in (0, -5, "soon", 10 ** 6):
            with self.assertRaises(RetentionError):
                self.brain.retention_plan("lab", days)

    def test_an_unknown_project_is_refused(self):
        with self.assertRaises(Exception):
            self.brain.retention_plan("nobody", 30)

    def test_the_cli_shows_a_plan_and_refuses_an_unconfirmed_apply(self):
        self.a_run()
        self.backdate("brain_simulation_runs", "created")
        argv = ["--db", str(self.db), "--offline", "retention", "--project",
                "lab", "--days", "30"]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(argv)
        self.assertEqual(code, 0, out.getvalue())
        plan = json.loads(out.getvalue())
        self.assertGreater(plan["total_purgeable"], 0)

        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(argv + ["--apply"])
        self.assertEqual(code, 2, err.getvalue())
        self.assertIn("подтверждения", err.getvalue())
        self.assertEqual(len(self.brain.simulation_runs("lab")), 1)

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(argv + ["--apply", "--confirm"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertEqual(json.loads(out.getvalue())["total_removed"], 1)


class RetentionPolicyIntegrityTestCase(unittest.TestCase):
    def test_every_policy_is_named_once(self):
        purgeable = [policy.domain for policy in PURGEABLE]
        protected = [policy.domain for policy in PROTECTED]
        self.assertEqual(len(purgeable), len(set(purgeable)))
        self.assertEqual(len(protected), len(set(protected)))
        self.assertFalse(set(purgeable) & set(protected))


if __name__ == "__main__":
    unittest.main()
