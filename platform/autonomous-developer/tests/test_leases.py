import tempfile
import unittest
from pathlib import Path

from osiris_autonomous_developer.store import StateStore


class TaskLeaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = StateStore(Path(self.temp.name) / "state.sqlite3")
        self.store.add_task("LEASE-1", "Lease recovery")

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
        with self.assertRaises(ValueError):
            self.store.finish_leased_task("LEASE-1", "worker-b", "completed")
        self.store.finish_leased_task("LEASE-1", "worker-a", "completed")
        self.assertIsNone(self.store.next_queued_task())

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

    def test_lease_renewal_requires_current_owner(self):
        self.store.claim_next_task("worker-a", lease_seconds=30)
        with self.assertRaises(ValueError):
            self.store.renew_task_lease("LEASE-1", "worker-b")
        self.store.renew_task_lease("LEASE-1", "worker-a", lease_seconds=60)

    def test_invalid_lease_limits_are_rejected(self):
        with self.assertRaises(ValueError):
            self.store.claim_next_task("worker-a", lease_seconds=1)
        with self.assertRaises(ValueError):
            self.store.claim_next_task("worker-a", max_attempts=0)


if __name__ == "__main__":
    unittest.main()
