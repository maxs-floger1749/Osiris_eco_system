import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from osiris_autonomous_developer.store import StateStore


class WorkerLeaseGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = StateStore(Path(self.temp.name) / "state.sqlite3")
        self.store.add_task("WORK-001", "Guard worker side effects")
        self.store.set_enabled(True)
        self.task = self.store.claim_next_task("worker-A", lease_seconds=30)

    def tearDown(self):
        self.temp.cleanup()

    def test_active_owner_passes_guard(self):
        self.store.assert_active_lease("WORK-001", "worker-A", self.task["fencing_token"])

    def test_boolean_fencing_token_is_rejected(self):
        with self.assertRaises(ValueError):
            self.store.assert_active_lease("WORK-001", "worker-A", True)

    def test_wrong_owner_is_rejected(self):
        with self.assertRaises(PermissionError):
            self.store.assert_active_lease("WORK-001", "worker-B", self.task["fencing_token"])

    def test_kill_switch_blocks_even_a_live_lease(self):
        self.store.set_enabled(False)
        with self.assertRaises(PermissionError):
            self.store.assert_active_lease("WORK-001", "worker-A", self.task["fencing_token"])

    def test_expired_lease_is_rejected(self):
        with patch("osiris_autonomous_developer.store.time.time",
                   return_value=self.task["lease_expires_at"] + 1):
            with self.assertRaises(PermissionError):
                self.store.assert_active_lease("WORK-001", "worker-A", self.task["fencing_token"])

    def test_missing_task_lease_is_rejected(self):
        with self.assertRaises(PermissionError):
            self.store.assert_active_lease("missing", "worker-A", self.task["fencing_token"])


if __name__ == "__main__":
    unittest.main()
