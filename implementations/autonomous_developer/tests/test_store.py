import tempfile
import unittest
from pathlib import Path

from osiris_autonomous_developer.orchestrator import Orchestrator
from osiris_autonomous_developer.store import StateStore


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = StateStore(Path(self.temp.name) / "state.sqlite3")

    def tearDown(self):
        self.temp.cleanup()

    def test_kill_switch_defaults_to_disabled(self):
        self.assertFalse(self.store.is_enabled())

    def test_kill_switch_stops_cycle(self):
        self.store.set_enabled(False)
        result = Orchestrator(self.store).run_one_cycle()
        self.assertEqual(result.status, "stopped")

    def test_task_persists_and_is_claimed_by_the_cycle(self):
        self.store.set_enabled(True)
        self.store.add_task("T-001", "Implement durable queue")
        result = Orchestrator(self.store).run_one_cycle()
        # Without a reviewed execution adapter the cycle claims the task and
        # blocks it for human review instead of silently pretending to work.
        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.task_id, "T-001")
        with self.store._connect() as db:
            row = db.execute("SELECT status FROM tasks WHERE task_id='T-001'").fetchone()
        self.assertEqual(row["status"], "blocked")

    def test_audit_events_are_appended(self):
        self.store.add_task("T-002", "Audit trail test")
        self.store.set_enabled(False)
        events = self.store.audit_events()
        self.assertEqual([e["event_type"] for e in events],
                         ["task_queued", "runtime_control_changed"])
        self.assertEqual(events[1]["previous_hash"], events[0]["event_hash"])

    def test_approval_requires_explicit_one_time_decision(self):
        self.store.request_approval("A-001", "architecture_change", {"area": "core"})
        pending = self.store.list_approvals("pending")
        self.assertEqual(len(pending), 1)
        self.store.decide_approval("A-001", True, "human-operator", "Reviewed")
        self.assertEqual(self.store.list_approvals("approved")[0]["decided_by"],
                         "human-operator")
        with self.assertRaises(ValueError):
            self.store.decide_approval("A-001", False, "human-operator")

    def test_audit_chain_verifies(self):
        self.store.add_task("T-004", "Integrity check")
        self.store.set_enabled(False)
        self.assertTrue(self.store.verify_audit_chain())

    def test_audit_chain_detects_payload_tampering(self):
        self.store.add_task("T-005", "Tamper detection")
        with self.store._connect() as db:
            db.execute(
                "UPDATE audit_events SET payload_json=? WHERE sequence=1",
                ('{"task_id":"T-005","title":"changed"}',),
            )
        self.assertFalse(self.store.verify_audit_chain())

    def test_duplicate_task_is_rejected(self):
        self.store.add_task("T-003", "One")
        with self.assertRaises(Exception):
            self.store.add_task("T-003", "Duplicate")


if __name__ == "__main__":
    unittest.main()
