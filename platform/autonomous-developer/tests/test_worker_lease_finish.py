import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from osiris_autonomous_developer.store import StateStore


class WorkerLeaseFinishTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = StateStore(Path(self.temp.name) / "state.sqlite3")
        self.store.add_task("FINISH-001", "Finish only with active lease")
        self.store.set_enabled(True)
        self.task = self.store.claim_next_task("worker-A", lease_seconds=30)

    def tearDown(self):
        self.temp.cleanup()

    def test_finish_requires_kill_switch_enabled(self):
        self.store.set_enabled(False)
        with self.assertRaises(PermissionError):
            self.store.finish_leased_task("FINISH-001", "worker-A", self.task["fencing_token"], "completed")
        self.assertEqual(self.store.next_queued_task(), None)
        with self.store._connect() as db:
            row = db.execute(
                "SELECT status FROM tasks WHERE task_id='FINISH-001'"
            ).fetchone()
        self.assertEqual(row["status"], "in_progress")

    def test_finish_rejects_expired_lease_without_mutating_task(self):
        with patch("osiris_autonomous_developer.store.time.time",
                   return_value=self.task["lease_expires_at"] + 1):
            with self.assertRaises(PermissionError):
                self.store.finish_leased_task("FINISH-001", "worker-A", self.task["fencing_token"], "completed")
        with self.store._connect() as db:
            row = db.execute(
                "SELECT status FROM tasks WHERE task_id='FINISH-001'"
            ).fetchone()
        self.assertEqual(row["status"], "in_progress")

    def test_finish_with_active_lease_records_completion(self):
        self.store.finish_leased_task("FINISH-001", "worker-A", self.task["fencing_token"], "completed")
        with self.store._connect() as db:
            row = db.execute(
                "SELECT status FROM tasks WHERE task_id='FINISH-001'"
            ).fetchone()
            lease = db.execute(
                "SELECT 1 FROM task_leases WHERE task_id='FINISH-001'"
            ).fetchone()
        self.assertEqual(row["status"], "completed")
        self.assertIsNone(lease)
        self.assertTrue(self.store.verify_audit_chain())


if __name__ == "__main__":
    unittest.main()
