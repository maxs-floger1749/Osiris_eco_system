import tempfile
import unittest
from pathlib import Path

from osiris_autonomous_developer.store import StateStore


class LeaseKillSwitchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = StateStore(Path(self.temp.name) / "state.sqlite3")
        self.store.add_task("LEASE-001", "Check kill switch at claim boundary")

    def tearDown(self):
        self.temp.cleanup()

    def test_claim_is_blocked_when_kill_switch_is_disabled(self):
        with self.assertRaises(PermissionError):
            self.store.claim_next_task("worker-1")
        self.assertEqual(self.store.next_queued_task()["task_id"], "LEASE-001")

    def test_claim_succeeds_after_kill_switch_is_enabled(self):
        self.store.set_enabled(True)
        task = self.store.claim_next_task("worker-1")
        self.assertEqual(task["task_id"], "LEASE-001")
        self.assertEqual(task["lease_owner"], "worker-1")


if __name__ == "__main__":
    unittest.main()
