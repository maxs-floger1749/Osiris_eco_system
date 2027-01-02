import tempfile
import unittest
from pathlib import Path

from osiris_autonomous_developer.store import StateStore


class TaskLeaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = StateStore(Path(self.temp.name) / "state.sqlite3")
        self.store.add_task("LEASE-1", "Lease recovery")
        self.store.set_enabled(True)

    def tearDown(self):
        self.temp.cleanup()

    def expire(self, task_id):
        with self.store._connect() as db:
            db.execute(
                "UPDATE task_leases SET lease_expires_at=0 WHERE task_id=?",
                (task_id,),
            )

    def test_claim_is_atomic_and_owner_scoped(self):
        claimed = self.store.claim_next_task("worker-a", lease_seconds=30)
        self.assertEqual(claimed["task_id"], "LEASE-1")
        self.assertEqual(claimed["attempt_count"], 1)
        self.assertIsNone(self.store.claim_next_task("worker-b"))
        with self.assertRaises(PermissionError):
            self.store.finish_leased_task("LEASE-1", "worker-b", 1, "completed")
        self.store.finish_leased_task(
            "LEASE-1", "worker-a", claimed["fencing_token"], "completed"
        )
        self.assertIsNone(self.store.next_queued_task())

    def test_stale_fencing_token_cannot_finish_a_task(self):
        claimed = self.store.claim_next_task("worker-a", lease_seconds=30)
        self.expire("LEASE-1")
        newer = self.store.claim_next_task("worker-b", lease_seconds=30)
        self.assertGreater(newer["fencing_token"], claimed["fencing_token"])
        with self.assertRaises(PermissionError):
            self.store.finish_leased_task(
                "LEASE-1", "worker-a", claimed["fencing_token"], "completed"
            )
        self.store.finish_leased_task(
            "LEASE-1", "worker-b", newer["fencing_token"], "completed"
        )

    def test_expired_lease_is_requeued_and_attempts_persist(self):
        first = self.store.claim_next_task("worker-a", lease_seconds=30, max_attempts=2)
        self.assertEqual(first["attempt_count"], 1)
        self.expire("LEASE-1")
        second = self.store.claim_next_task("worker-b", lease_seconds=30, max_attempts=2)
        self.assertEqual(second["attempt_count"], 2)
        self.expire("LEASE-1")
        self.assertIsNone(
            self.store.claim_next_task("worker-c", lease_seconds=30, max_attempts=2)
        )
        with self.store._connect() as db:
            row = db.execute(
                "SELECT status FROM tasks WHERE task_id='LEASE-1'"
            ).fetchone()
        self.assertEqual(row["status"], "blocked")

    def test_lease_renewal_requires_current_owner_and_token(self):
        claimed = self.store.claim_next_task("worker-a", lease_seconds=30)
        token = claimed["fencing_token"]
        with self.assertRaises(ValueError):
            self.store.renew_task_lease("LEASE-1", "worker-b", token)
        with self.assertRaises(ValueError):
            self.store.renew_task_lease("LEASE-1", "worker-a", token + 1)
        self.store.renew_task_lease("LEASE-1", "worker-a", token, lease_seconds=60)

    def test_invalid_lease_limits_are_rejected(self):
        with self.assertRaises(ValueError):
            self.store.claim_next_task("worker-a", lease_seconds=1)
        with self.assertRaises(ValueError):
            self.store.claim_next_task("worker-a", max_attempts=0)


if __name__ == "__main__":
    unittest.main()
