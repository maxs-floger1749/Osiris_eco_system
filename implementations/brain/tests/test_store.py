import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from implementations.brain.store import (
    ApprovalRequired,
    BrainStore,
    LeaseError,
    ProjectMismatch,
    ProjectNotFound,
    TaskNotFound,
    approval_scope,
)


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.store = BrainStore(self.db)
        self.store.create_project("p1", "Project one")
        self.store.create_project("p2", "Project two")

    def tearDown(self):
        self.temp.cleanup()

    def test_dependencies_gate_claims_and_unlock_in_order(self):
        self.store.add_tasks("p1", [
            {"task_id": "t1", "kind": "status_report", "title": "first"},
            {"task_id": "t2", "kind": "status_report", "title": "second",
             "depends_on": ["t1"]},
        ])
        ready = [task["task_id"] for task in self.store.ready_tasks("p1")]
        self.assertEqual(ready, ["t1"])
        with self.assertRaises(LeaseError):
            self.store.claim_task("p1", "t2", "w1")
        claimed = self.store.claim_task("p1", "t1", "w1")
        self.assertEqual(claimed["attempts"], 1)
        self.store.finish_task("p1", "t1", "w1", claimed["fencing_token"], "completed",
                               result={"output": "ok"})
        self.assertEqual([t["task_id"] for t in self.store.ready_tasks("p1")], ["t2"])
        self.assertEqual(self.store.get_task("p1", "t2")["depends_on"], ["t1"])

    def test_claim_requires_lease_owner_and_current_fencing_token(self):
        self.store.add_task("p1", "t1", "status_report", "only task")
        claimed = self.store.claim_task("p1", "t1", "worker-a")
        with self.assertRaises(LeaseError):
            self.store.claim_task("p1", "t1", "worker-b")
        with self.assertRaises(LeaseError):
            self.store.finish_task("p1", "t1", "worker-b", claimed["fencing_token"],
                                   "completed")
        with self.assertRaises(LeaseError):
            self.store.finish_task("p1", "t1", "worker-a", claimed["fencing_token"] + 99,
                                   "completed")
        with self.assertRaises(LeaseError):
            self.store.assert_active_lease("p1", "t1", "worker-a",
                                           claimed["fencing_token"] + 99)
        self.store.assert_active_lease("p1", "t1", "worker-a", claimed["fencing_token"])

    def test_concurrent_claims_hand_out_one_lease(self):
        self.store.add_task("p1", "t1", "status_report", "contended")
        results: list[str] = []
        lock = threading.Lock()

        def claim(worker: str) -> None:
            try:
                self.store.claim_task("p1", "t1", worker)
            except LeaseError:
                with lock:
                    results.append("lost")
            else:
                with lock:
                    results.append("won")

        threads = [threading.Thread(target=claim, args=(f"w{i}",)) for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(results.count("won"), 1)
        self.assertEqual(results.count("lost"), 7)

    def test_failed_task_retries_then_blocks_dependents(self):
        self.store.add_tasks("p1", [
            {"task_id": "t1", "kind": "status_report", "title": "flaky",
             "max_attempts": 2},
            {"task_id": "t2", "kind": "status_report", "title": "downstream",
             "depends_on": ["t1"]},
        ])
        first = self.store.claim_task("p1", "t1", "w1")
        requeued = self.store.finish_task("p1", "t1", "w1", first["fencing_token"],
                                          "failed", error="boom")
        self.assertEqual(requeued["status"], "queued")
        second = self.store.claim_task("p1", "t1", "w1")
        self.assertEqual(second["attempts"], 2)
        blocked = self.store.finish_task("p1", "t1", "w1", second["fencing_token"],
                                         "failed", error="boom")
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(self.store.get_task("p1", "t2")["status"], "blocked")

    def test_expired_lease_is_recovered_after_restart(self):
        self.store.add_task("p1", "t1", "status_report", "crashed worker")
        claimed = self.store.claim_task("p1", "t1", "dead-worker")
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE brain_task_leases SET expires_at=0 WHERE task_id='t1'")
        recovered = self.store.recover_expired_leases("p1")
        self.assertEqual(recovered["requeued"], ["t1"])
        again = self.store.claim_task("p1", "t1", "worker-b")
        self.assertEqual(again["attempts"], claimed["attempts"] + 1)

    def test_recovery_blocks_after_max_attempts(self):
        self.store.add_task("p1", "t1", "status_report", "always crashing",
                            max_attempts=1)
        self.store.claim_task("p1", "t1", "dead")
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE brain_task_leases SET expires_at=0 WHERE task_id='t1'")
        recovered = self.store.recover_expired_leases("p1")
        self.assertEqual(recovered["blocked"], ["t1"])
        self.assertEqual(self.store.get_task("p1", "t1")["status"], "blocked")

    def test_project_isolation_blocks_cross_project_access(self):
        self.store.add_task("p1", "t1", "status_report", "private")
        with self.assertRaises(ProjectMismatch):
            self.store.get_task("p2", "t1")
        with self.assertRaises(ProjectMismatch):
            self.store.claim_task("p2", "t1", "w1")
        with self.assertRaises(ProjectMismatch):
            self.store.add_task("p2", "t2", "status_report", "dep", depends_on=["t1"])
        with self.assertRaises(ProjectNotFound):
            self.store.list_tasks("unknown-project")
        self.assertEqual(self.store.list_tasks("p2"), [])
        with self.assertRaises(TaskNotFound):
            self.store.get_task("p1", "missing")

    def test_cycles_and_bad_batches_are_rejected_atomically(self):
        with self.assertRaises(ValueError):
            self.store.add_tasks("p1", [
                {"task_id": "a", "kind": "status_report", "title": "a",
                 "depends_on": ["b"]},
                {"task_id": "b", "kind": "status_report", "title": "b",
                 "depends_on": ["a"]},
            ])
        self.assertEqual(self.store.list_tasks("p1"), [])
        with self.assertRaises(ValueError):
            self.store.add_task("p1", "solo", "status_report", "solo",
                                depends_on=["solo"])
        with self.assertRaises(ValueError):
            self.store.add_task("p1", "t9", "status_report", "x", depends_on=["nope"])

    def test_pause_blocks_claims(self):
        self.store.add_task("p1", "t1", "status_report", "paused")
        self.store.set_paused(True)
        with self.assertRaises(Exception):
            self.store.claim_task("p1", "t1", "w1")
        self.store.set_paused(False)
        self.assertEqual(self.store.claim_task("p1", "t1", "w1")["task_id"], "t1")

    def test_approval_gate_is_required_and_single_use(self):
        scope = approval_scope("publish_artifact", "status_report", "publish report")
        self.store.request_approval("p1", "ap-1", "publish_artifact", scope)
        self.store.add_task("p1", "t1", "status_report", "publish report",
                            approval_id="ap-1", approval_action="publish_artifact")
        with self.assertRaises(ApprovalRequired):
            self.store.claim_task("p1", "t1", "w1")
        self.store.decide_approval("p1", "ap-1", True, "human")
        claimed = self.store.claim_task("p1", "t1", "w1")
        self.assertEqual(claimed["status"], "in_progress")
        self.assertEqual(self.store.get_approval("p1", "ap-1")["status"], "consumed")

        self.store.add_task("p1", "t2", "status_report", "publish report",
                            approval_id="ap-1", approval_action="publish_artifact")
        with self.assertRaises(ApprovalRequired):
            self.store.claim_task("p1", "t2", "w1")

    def test_approval_scope_mismatch_is_rejected(self):
        scope = approval_scope("publish_artifact", "status_report", "original title")
        self.store.request_approval("p1", "ap-2", "publish_artifact", scope)
        self.store.decide_approval("p1", "ap-2", True, "human")
        self.store.add_task("p1", "t1", "status_report", "different title",
                            approval_id="ap-2", approval_action="publish_artifact")
        with self.assertRaises(ApprovalRequired):
            self.store.claim_task("p1", "t1", "w1")

    def test_audit_chain_detects_tampering(self):
        self.store.add_task("p1", "t1", "status_report", "audited")
        self.assertTrue(self.store.verify_audit_chain())
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE brain_events SET payload_json='{\"tampered\":true}' "
                       "WHERE event_type='task_queued'")
        self.assertFalse(self.store.verify_audit_chain())

    def test_audit_chain_detects_a_truncated_tail(self):
        self.store.add_task("p1", "t1", "status_report", "audited")
        self.store.add_task("p1", "t2", "status_report", "audited as well")
        self.assertTrue(self.store.verify_audit_chain())
        with sqlite3.connect(self.db) as db:
            db.execute("DELETE FROM brain_events WHERE event_type='task_queued' "
                       "AND payload_json LIKE '%t2%'")
        # Dropping the newest event leaves every remaining link intact, so only
        # the recorded head can show that the log lost its tail.
        self.assertFalse(self.store.verify_audit_chain())

    def test_audit_chain_requires_the_head_anchor(self):
        self.store.add_task("p1", "t1", "status_report", "audited")
        with sqlite3.connect(self.db) as db:
            db.execute("DELETE FROM brain_audit_head")
        self.assertFalse(self.store.verify_audit_chain())

    def test_an_unanchored_log_is_adopted_once_on_open(self):
        self.store.add_task("p1", "t1", "status_report", "audited")
        with sqlite3.connect(self.db) as db:
            db.execute("DELETE FROM brain_audit_head")
        reopened = BrainStore(self.db)
        self.assertTrue(reopened.verify_audit_chain())
        with sqlite3.connect(self.db) as db:
            db.execute("DELETE FROM brain_events WHERE event_type='task_queued'")
        self.assertFalse(reopened.verify_audit_chain())

    def test_legacy_memory_approvals_table_is_migrated(self):
        legacy_db = Path(self.temp.name) / "legacy.db"
        with sqlite3.connect(legacy_db) as db:
            db.execute(
                "CREATE TABLE brain_approvals (id INTEGER PRIMARY KEY, domain TEXT, "
                "action TEXT, details TEXT, status TEXT, created TEXT)"
            )
            db.execute("INSERT INTO brain_approvals(domain, action, details, status, created)"
                       " VALUES('general','old','x','pending','2026-01-01')")
        migrated = BrainStore(legacy_db)
        migrated.create_project("p1", "Migrated")
        migrated.request_approval("p1", "ap-new", "publish_artifact", {})
        with sqlite3.connect(legacy_db) as db:
            tables = {row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            legacy_rows = db.execute(
                "SELECT COUNT(*) FROM brain_approvals_legacy").fetchone()[0]
        self.assertIn("brain_approvals", tables)
        self.assertIn("brain_approvals_legacy", tables)
        self.assertEqual(legacy_rows, 1)
        self.assertEqual(migrated.get_approval("p1", "ap-new")["status"], "pending")

    def test_idempotency_key_prevents_duplicate_tasks(self):
        first, created = self.store.add_task_once(
            "p1", "t1", "status_report", "goal task", idempotency_key="goal-1")
        self.assertTrue(created)
        again, created_again = self.store.add_task_once(
            "p1", "t2", "status_report", "goal task", idempotency_key="goal-1")
        self.assertFalse(created_again)
        self.assertEqual(again["task_id"], "t1")
        self.assertEqual(len(self.store.list_tasks("p1")), 1)
        with self.assertRaises(ValueError):
            self.store.add_task("p1", "t3", "status_report", "x",
                                idempotency_key="  ")
        with self.assertRaises(ValueError):
            self.store.add_task("p1", "t4", "status_report", "x",
                                idempotency_key="k" * 129)
        self.assertEqual(self.store.tasks_by_idempotency("p1", "goal-1")[0]["task_id"],
                         "t1")
        self.assertEqual(self.store.tasks_by_idempotency("p1", "other"), [])

    def test_idempotency_keys_are_scoped_per_project(self):
        self.store.add_task("p1", "t1", "status_report", "x", idempotency_key="shared")
        self.store.add_task("p2", "t2", "status_report", "y", idempotency_key="shared")
        self.assertEqual([task["task_id"] for task in self.store.list_tasks("p2")],
                         ["t2"])

    def test_requeue_task_returns_blocked_work_to_the_queue(self):
        self.store.add_task("p1", "t1", "status_report", "one")
        self.store.block_task("p1", "t1", "provider outage")
        self.assertEqual(self.store.task_counts("p1")["blocked"], 1)

        requeued = self.store.requeue_task("p1", "t1", actor="operator", note="retry")
        self.assertEqual(requeued["status"], "queued")
        self.assertEqual(requeued["attempts"], 0)
        self.assertIsNone(requeued["result"])
        self.assertEqual(self.store.task_counts("p1")["queued"], 1)
        self.assertEqual([event["event_type"] for event in self.store.audit_events("p1")],
                         ["project_created", "task_queued", "task_blocked",
                          "task_requeued"])
        self.assertTrue(self.store.verify_audit_chain())

    def test_audit_events_since_supports_cursors_limits_and_project_scope(self):
        self.store.add_task("p1", "t1", "status_report", "one")
        self.store.add_task("p2", "t2", "status_report", "two")
        every = self.store.audit_events()
        self.assertEqual([event["sequence"] for event in every],
                         sorted(event["sequence"] for event in every))

        first_two = self.store.audit_events_since(after=0, limit=2)
        self.assertEqual([event["sequence"] for event in first_two],
                         [event["sequence"] for event in every[:2]])
        tail = self.store.audit_events_since(after=first_two[-1]["sequence"])
        self.assertEqual([event["sequence"] for event in tail],
                         [event["sequence"] for event in every[2:]])
        self.assertEqual(self.store.audit_events_since(after=every[-1]["sequence"]), [])
        self.assertLessEqual(len(self.store.audit_events_since(after=0, limit=10_000)), 500)
        self.assertEqual(len(self.store.audit_events_since(after=0, limit=0)), 1)

        scoped = self.store.audit_events_since("p1", after=0, limit=500)
        self.assertTrue(all(event["project_id"] in ("p1", None) for event in scoped))
        self.assertIn("project_created",
                      [event["event_type"] for event in scoped])
        self.assertFalse([event for event in scoped if '"t2"' in event["payload_json"]])
        self.assertTrue(self.store.verify_audit_chain())

    def test_requeue_rejects_running_and_completed_tasks(self):
        self.store.add_task("p1", "t1", "status_report", "one")
        with self.assertRaises(ValueError):
            self.store.requeue_task("p1", "t1")
        with self.assertRaises(TaskNotFound):
            self.store.requeue_task("p1", "missing")
        with self.assertRaises(ValueError):
            self.store.requeue_task("p1", "t1", actor="")

    def test_requeue_blocked_clears_the_whole_project(self):
        self.store.add_tasks("p1", [
            {"task_id": "t1", "kind": "status_report", "title": "one"},
            {"task_id": "t2", "kind": "status_report", "title": "two"},
        ])
        self.store.block_task("p1", "t1", "outage")
        self.store.block_task("p1", "t2", "outage")
        result = self.store.requeue_blocked("p1", actor="operator")
        self.assertEqual(result["requeued"], ["t1", "t2"])
        counts = self.store.task_counts("p1")
        self.assertEqual(counts["queued"], 2)
        self.assertEqual(counts["blocked"], 0)
        self.assertEqual(self.store.requeue_blocked("p1")["requeued"], [])

    def test_counts_and_cancellation(self):
        self.store.add_tasks("p1", [
            {"task_id": "t1", "kind": "status_report", "title": "one"},
            {"task_id": "t2", "kind": "status_report", "title": "two"},
        ])
        self.store.cancel_task("p1", "t2", "operator stop")
        counts = self.store.task_counts("p1")
        self.assertEqual(counts["queued"], 1)
        self.assertEqual(counts["cancelled"], 1)
        with self.assertRaises(ValueError):
            self.store.cancel_task("p1", "t2")

    def test_release_claim_requeues_without_spending_an_attempt(self):
        self.store.create_project("p1", "Release")
        self.store.add_task("p1", "t1", "status_report", "work")
        claimed = self.store.claim_task("p1", "t1", "worker-1", 60)
        released = self.store.release_claim(
            "p1", "t1", "worker-1", claimed["fencing_token"], reason="budget")
        self.assertEqual(released["status"], "queued")
        self.assertEqual(released["attempts"], 0)
        self.assertEqual(self.store.task_counts("p1")["queued"], 1)
        events = [event["event_type"] for event in self.store.audit_events("p1")]
        self.assertIn("task_released", events)
        self.assertNotIn("task_finished", events)
        again = self.store.claim_task("p1", "t1", "worker-2", 60)
        self.assertEqual(again["lease_owner"], "worker-2")
        self.assertGreater(again["fencing_token"], claimed["fencing_token"])

    def test_release_claim_rejects_a_stale_fencing_token(self):
        self.store.create_project("p1", "Release")
        self.store.add_task("p1", "t1", "status_report", "work")
        claimed = self.store.claim_task("p1", "t1", "worker-1", 60)
        with self.assertRaises(LeaseError):
            self.store.release_claim("p1", "t1", "worker-1",
                                     claimed["fencing_token"] + 1)
        with self.assertRaises(LeaseError):
            self.store.release_claim("p1", "t1", "worker-2",
                                     claimed["fencing_token"])
        self.assertEqual(self.store.get_task("p1", "t1")["status"], "in_progress")


if __name__ == "__main__":
    unittest.main()
