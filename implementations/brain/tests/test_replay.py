import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import support  # noqa: E402

from implementations.brain import replay  # noqa: E402
from implementations.brain.cli import main  # noqa: E402
from implementations.brain.worker import WorkerPool  # noqa: E402


class ReplayTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / "brain.db"
        self.brain = support.make_brain(self.db, max_attempts=2)
        self.brain.ensure_project("demo", "Demo")
        self.store = self.brain.store

    def tearDown(self):
        self.temp.cleanup()

    def _run_queue(self, count=4):
        self.store.add_tasks("demo", [
            {"task_id": f"t{i}", "kind": "status_report", "title": f"task {i}"}
            for i in range(1, count + 1)
        ])
        WorkerPool(self.brain.dispatcher, "demo", workers=2).run_until_idle()

    def test_a_finished_queue_replays_to_the_stored_state(self):
        self._run_queue()
        report = replay.reconcile(self.store, "demo")
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["tasks_replayed"], 4)
        self.assertEqual(report["tasks_stored"], 4)
        self.assertEqual(report["mismatches"], [])
        self.assertTrue(report["audit_chain_ok"])

    def test_a_row_changed_behind_the_log_is_reported(self):
        self._run_queue(count=2)
        connection = sqlite3.connect(self.db)
        try:
            connection.execute("UPDATE brain_tasks SET status='queued' "
                               "WHERE task_id='t1'")
            connection.commit()
        finally:
            connection.close()
        report = replay.reconcile(self.store, "demo")
        self.assertFalse(report["ok"])
        self.assertTrue(report["audit_chain_ok"])
        kinds = {item["kind"] for item in report["mismatches"]}
        self.assertEqual(kinds, {"status_mismatch"})
        mismatch = report["mismatches"][0]
        self.assertEqual(mismatch["task_id"], "t1")
        self.assertEqual(mismatch["replayed_status"], "completed")
        self.assertEqual(mismatch["stored_status"], "queued")

    def test_a_released_claim_replays_as_no_attempt(self):
        self.store.add_task("demo", "t1", "status_report", "one")
        claimed = self.store.claim_task("demo", "t1", "w1", lease_seconds=60)
        self.assertEqual(claimed["attempts"], 1)
        # A released claim never ran, so the store gives the attempt back.
        self.store.release_claim("demo", "t1", "w1", claimed["fencing_token"])
        states, _ = replay.replay_tasks(self.store.audit_events("demo"))
        self.assertEqual(states["t1"].status, "queued")
        self.assertEqual(states["t1"].attempts, 0)
        claimed = self.store.claim_task("demo", "t1", "w2", lease_seconds=60)
        self.store.finish_task("demo", "t1", "w2", claimed["fencing_token"],
                               status="completed", result={"output": "готово"})
        report = replay.reconcile(self.store, "demo")
        self.assertTrue(report["ok"], report)
        states, _ = replay.replay_tasks(self.store.audit_events("demo"))
        self.assertEqual(states["t1"].status, "completed")
        self.assertEqual(states["t1"].attempts, 1)

    def test_a_retried_task_replays_its_final_attempt_count(self):
        self.store.add_task("demo", "t1", "status_report", "one", max_attempts=3)
        first = self.store.claim_task("demo", "t1", "w1", lease_seconds=10)
        # A crashed worker leaves its lease behind; age it past its expiry.
        connection = sqlite3.connect(self.db)
        try:
            connection.execute("UPDATE brain_task_leases SET expires_at=0")
            connection.commit()
        finally:
            connection.close()
        self.assertEqual(self.store.recover_expired_leases("demo")["requeued"], ["t1"])
        second = self.store.claim_task("demo", "t1", "w2", lease_seconds=60)
        self.assertEqual(second["attempts"], 2)
        self.store.finish_task("demo", "t1", "w2", second["fencing_token"],
                               status="completed", result={"output": "готово"})
        self.assertNotEqual(first["fencing_token"], second["fencing_token"])
        report = replay.reconcile(self.store, "demo")
        self.assertTrue(report["ok"], report)
        states, _ = replay.replay_tasks(self.store.audit_events("demo"))
        self.assertEqual(states["t1"].attempts, 2)
        self.assertEqual(states["t1"].status, "completed")

    def test_reset_attempts_is_replayed(self):
        self.store.add_task("demo", "t1", "status_report", "one")
        self.store.block_task("demo", "t1", "cannot proceed")
        self.store.requeue_task("demo", "t1", actor="operator", reset_attempts=True)
        report = replay.reconcile(self.store, "demo")
        self.assertTrue(report["ok"], report)
        states, _ = replay.replay_tasks(self.store.audit_events("demo"))
        self.assertEqual(states["t1"].attempts, 0)
        self.assertEqual(states["t1"].status, "queued")

    def test_a_deleted_event_shows_up_as_a_status_mismatch(self):
        self._run_queue(count=1)
        connection = sqlite3.connect(self.db)
        try:
            connection.execute("DELETE FROM brain_events WHERE event_type='task_finished'")
            connection.commit()
        finally:
            connection.close()
        report = replay.reconcile(self.store, "demo")
        self.assertFalse(report["ok"])
        self.assertFalse(report["audit_chain_ok"])
        self.assertIn("status_mismatch",
                      {item["kind"] for item in report["mismatches"]})

    def test_an_unrecognised_task_event_is_reported(self):
        self.store.add_task("demo", "t1", "status_report", "one")
        self.store.log_event("demo", "task_exploded", {"task_id": "t1"})
        report = replay.reconcile(self.store, "demo")
        self.assertFalse(report["ok"])
        self.assertEqual(report["unknown_events"], 1)
        self.assertEqual(report["mismatches"][0]["kind"], "unrecognised task event")

    def test_a_repair_event_does_not_disturb_the_replay(self):
        self.store.add_task("demo", "t1", "status_report", "one")
        self.store.log_event("demo", "task_repair",
                             {"task_id": "t1", "attempt": 1, "reason": "short"})
        report = replay.reconcile(self.store, "demo")
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["unknown_events"], 0)

    def test_a_policy_skip_does_not_disturb_the_replay(self):
        self.store.add_task("demo", "t1", "status_report", "one")
        self.store.log_event("demo", "task_policy_skipped",
                             {"tasks": ["t1"], "approved_kinds": ["summarization"]})
        report = replay.reconcile(self.store, "demo")
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["unknown_events"], 0)

    def test_a_task_that_never_entered_the_log_is_reported(self):
        self.store.add_task("demo", "t1", "status_report", "one")
        connection = sqlite3.connect(self.db)
        try:
            connection.execute(
                "INSERT INTO brain_tasks (task_id, project_id, kind, title, status,"
                " attempts, available_at, created, updated)"
                " VALUES ('ghost', 'demo', 'status_report', 'ghost', 'queued', 0,"
                " 0, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')")
            connection.commit()
        finally:
            connection.close()
        report = replay.reconcile(self.store, "demo")
        self.assertFalse(report["ok"])
        self.assertEqual([item["kind"] for item in report["mismatches"]],
                         ["task_missing_in_log"])
        self.assertEqual(report["mismatches"][0]["task_id"], "ghost")

    def test_reconcile_all_covers_every_project(self):
        self.brain.ensure_project("other", "Other")
        self._run_queue(count=1)
        self.store.add_task("other", "o1", "status_report", "other task")
        report = replay.reconcile_all(self.store)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["projects"], 2)
        connection = sqlite3.connect(self.db)
        try:
            connection.execute("UPDATE brain_tasks SET status='blocked' "
                               "WHERE task_id='o1'")
            connection.commit()
        finally:
            connection.close()
        report = replay.reconcile_all(self.store)
        self.assertFalse(report["ok"])
        self.assertEqual(report["mismatches"], 1)

    def test_cli_reconcile_exit_codes_follow_the_report(self):
        self._run_queue(count=1)
        self.assertEqual(main(["--db", str(self.db), "--offline", "reconcile",
                               "--project", "demo"]), 0)
        self.assertEqual(main(["--db", str(self.db), "--offline", "reconcile"]), 0)
        connection = sqlite3.connect(self.db)
        try:
            connection.execute("UPDATE brain_tasks SET status='failed' "
                               "WHERE task_id='t1'")
            connection.commit()
        finally:
            connection.close()
        self.assertEqual(main(["--db", str(self.db), "--offline", "reconcile",
                               "--project", "demo"]), 1)


if __name__ == "__main__":
    unittest.main()
