import unittest

from contracts.v1 import (
    ApprovalGateError,
    ApprovalRecord,
    ApprovalStatus,
    ApprovalStore,
    IdempotentTaskQueue,
    ProjectSpec,
    TaskEnvelope,
    TaskState,
    new_id,
)


class Phase1ContractsTests(unittest.TestCase):
    def test_idempotent_enqueue_and_retry_transition(self):
        q = IdempotentTaskQueue()
        proj = ProjectSpec(project_id=new_id("prj"), title="P", goal="G")
        t1 = TaskEnvelope(task_id=new_id("tsk"), project_id=proj.project_id, idempotency_key="same", capability="brain.plan")
        t2 = TaskEnvelope(task_id=new_id("tsk"), project_id=proj.project_id, idempotency_key="same", capability="brain.plan")
        stored, created = q.enqueue(t1)
        dup, created_dup = q.enqueue(t2)
        self.assertTrue(created)
        self.assertFalse(created_dup)
        self.assertEqual(dup.task_id, stored.task_id)
        running = q.transition(stored.task_id, TaskState.RUNNING, increment_attempt=True)
        self.assertIs(running.state, TaskState.RUNNING)
        self.assertEqual(running.attempt, 1)

    def test_approval_scope_expiry_and_revocation(self):
        store = ApprovalStore()
        tid = new_id("tsk")
        rec = ApprovalRecord(
            approval_id=new_id("apr"),
            task_id=tid,
            action_scope="publish_report",
            requester_principal_id="u1",
            expires_at="2099-01-01T00:00:00+00:00",
        )
        store.submit(rec)
        store.decide(rec.approval_id, approve=True, decided_by="owner")
        ok = store.revalidate_for_execution(rec.approval_id, tid, "publish_report", "u1", now_iso="2026-12-30T16:00:00+00:00")
        self.assertIs(ok.status, ApprovalStatus.APPROVED)
        with self.assertRaises(ApprovalGateError):
            store.revalidate_for_execution(rec.approval_id, tid, "spend_funds", "u1", now_iso="2026-12-30T16:00:00+00:00")
        store.revoke(rec.approval_id, revoked_by="owner")
        with self.assertRaises(ApprovalGateError):
            store.revalidate_for_execution(rec.approval_id, tid, "publish_report", "u1", now_iso="2026-12-30T16:00:00+00:00")


if __name__ == "__main__":
    unittest.main()
