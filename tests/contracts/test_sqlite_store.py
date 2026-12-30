import tempfile
import unittest
from pathlib import Path

from contracts.v1 import (
    ApprovalGateError,
    ApprovalRecord,
    ApprovalStatus,
    ProjectSpec,
    SqliteApprovalStore,
    SqliteTaskQueue,
    TaskEnvelope,
    TaskState,
    new_id,
)


class SqlitePhase1StoreTests(unittest.TestCase):
    def test_persistence_across_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "phase1.sqlite3"
            proj = ProjectSpec(project_id=new_id("prj"), title="P", goal="G")
            t1 = TaskEnvelope(
                task_id=new_id("tsk"),
                project_id=proj.project_id,
                idempotency_key="idem-1",
                capability="brain.plan",
                payload={"step": 1},
            )
            t2 = TaskEnvelope(
                task_id=new_id("tsk"),
                project_id=proj.project_id,
                idempotency_key="idem-1",
                capability="brain.plan",
                payload={"step": 2},
            )
            q1 = SqliteTaskQueue(db_path)
            stored, created = q1.enqueue(t1)
            dup, created_dup = q1.enqueue(t2)
            self.assertTrue(created)
            self.assertFalse(created_dup)
            q1.transition(stored.task_id, TaskState.RUNNING, increment_attempt=True)

            q2 = SqliteTaskQueue(db_path)
            reloaded = q2.get(stored.task_id)
            self.assertIsNotNone(reloaded)
            self.assertIs(reloaded.state, TaskState.RUNNING)
            self.assertEqual(reloaded.attempt, 1)
            self.assertEqual(reloaded.payload, {"step": 1})

            rec = ApprovalRecord(
                approval_id=new_id("apr"),
                task_id=stored.task_id,
                action_scope="publish_report",
                requester_principal_id="u1",
                expires_at="2099-01-01T00:00:00+00:00",
            )
            a1 = SqliteApprovalStore(db_path)
            a1.submit(rec)
            a1.decide(rec.approval_id, approve=True, decided_by="owner")

            a2 = SqliteApprovalStore(db_path)
            ok = a2.revalidate_for_execution(rec.approval_id, stored.task_id, "publish_report", "u1", now_iso="2026-12-30T16:00:00+00:00")
            self.assertIs(ok.status, ApprovalStatus.APPROVED)
            a2.revoke(rec.approval_id, revoked_by="owner")
            with self.assertRaises(ApprovalGateError):
                a2.revalidate_for_execution(rec.approval_id, stored.task_id, "publish_report", "u1", now_iso="2026-12-30T16:00:00+00:00")


if __name__ == "__main__":
    unittest.main()
