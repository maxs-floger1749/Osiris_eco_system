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
    ProjectMismatch,
    approval_scope,
)


class ApprovalGateTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.store = BrainStore(self.db)
        self.store.create_project("alpha", "Alpha")
        self.store.create_project("beta", "Beta")

    def tearDown(self):
        self.temp.cleanup()

    def scope(self, title="publish report"):
        return approval_scope("publish_artifact", "status_report", title)

    def test_decide_once_only(self):
        self.store.request_approval("alpha", "ap-1", "publish_artifact", self.scope())
        self.store.decide_approval("alpha", "ap-1", True, "human")
        with self.assertRaises(ValueError):
            self.store.decide_approval("alpha", "ap-1", False, "human")
        self.assertEqual(self.store.get_approval("alpha", "ap-1")["status"], "approved")

    def test_cross_project_decisions_are_denied(self):
        self.store.request_approval("alpha", "ap-1", "publish_artifact", self.scope())
        with self.assertRaises(ProjectMismatch):
            self.store.decide_approval("beta", "ap-1", True, "human")
        with self.assertRaises(ProjectMismatch):
            self.store.get_approval("beta", "ap-1")
        self.assertEqual(self.store.list_approvals("beta"), [])

    def test_expired_request_cannot_be_approved(self):
        self.store.request_approval("alpha", "ap-1", "publish_artifact",
                                    self.scope(), ttl_seconds=60)
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE brain_approvals SET expires_at=1 WHERE approval_id='ap-1'")
        with self.assertRaises(ValueError):
            self.store.decide_approval("alpha", "ap-1", True, "human")
        self.assertEqual(self.store.get_approval("alpha", "ap-1")["status"], "expired")

    def test_expired_approvals_are_swept(self):
        self.store.request_approval("alpha", "ap-1", "publish_artifact",
                                    self.scope(), ttl_seconds=60)
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE brain_approvals SET expires_at=1 WHERE approval_id='ap-1'")
        self.assertEqual(self.store.expire_approvals("alpha"), ["ap-1"])
        self.assertEqual(self.store.get_approval("alpha", "ap-1")["status"], "expired")

    def test_approval_is_consumed_by_exactly_one_task(self):
        scope = self.scope()
        self.store.request_approval("alpha", "ap-1", "publish_artifact", scope)
        self.store.decide_approval("alpha", "ap-1", True, "human")
        for task_id in ("t1", "t2"):
            self.store.add_task("alpha", task_id, "status_report", scope["title"],
                                approval_id="ap-1", approval_action="publish_artifact")
        outcomes: list[str] = []
        lock = threading.Lock()

        def claim(task_id: str) -> None:
            try:
                self.store.claim_task("alpha", task_id, f"worker-{task_id}")
            except ApprovalRequired:
                with lock:
                    outcomes.append("denied")
            else:
                with lock:
                    outcomes.append("claimed")

        threads = [threading.Thread(target=claim, args=(task_id,))
                   for task_id in ("t1", "t2")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(outcomes), ["claimed", "denied"])

    def test_rejected_approval_blocks_the_task(self):
        self.store.request_approval("alpha", "ap-1", "publish_artifact", self.scope())
        self.store.decide_approval("alpha", "ap-1", False, "human", "not now")
        self.store.add_task("alpha", "t1", "status_report", "publish report",
                            approval_id="ap-1", approval_action="publish_artifact")
        with self.assertRaises(ApprovalRequired):
            self.store.claim_task("alpha", "t1", "worker")
        self.assertEqual(self.store.get_task("alpha", "t1")["status"], "queued")


if __name__ == "__main__":
    unittest.main()
