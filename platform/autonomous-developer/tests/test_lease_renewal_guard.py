import tempfile
import unittest
from pathlib import Path

from osiris_autonomous_developer.store import StateStore


class LeaseRenewalGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = StateStore(Path(self.temp.name) / "state.sqlite3")
        self.store.add_task("RENEW-001", "Renew only while enabled")
        self.store.set_enabled(True)
        self.task = self.store.claim_next_task("worker-A", lease_seconds=30)

    def tearDown(self):
        self.temp.cleanup()

    def test_renewal_is_blocked_by_kill_switch(self):
        self.store.set_enabled(False)
        with self.assertRaises(PermissionError):
            self.store.renew_task_lease("RENEW-001", "worker-A", self.task["fencing_token"], 30)
        with self.store._connect() as db:
            row = db.execute(
                "SELECT lease_expires_at FROM task_leases WHERE task_id='RENEW-001'"
            ).fetchone()
        self.assertEqual(row["lease_expires_at"], self.task["lease_expires_at"])

    def test_renewal_succeeds_when_enabled(self):
        self.store.renew_task_lease("RENEW-001", "worker-A", self.task["fencing_token"], 30)
        with self.store._connect() as db:
            row = db.execute(
                "SELECT lease_expires_at FROM task_leases WHERE task_id='RENEW-001'"
            ).fetchone()
        self.assertGreaterEqual(row["lease_expires_at"], self.task["lease_expires_at"])
        self.assertTrue(self.store.verify_audit_chain())


if __name__ == "__main__":
    unittest.main()
