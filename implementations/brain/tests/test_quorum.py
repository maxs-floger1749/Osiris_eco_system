"""Approval quorum: several humans must agree before a gated action runs."""
from __future__ import annotations

import pathlib
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

import support  # noqa: E402


class QuorumTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.tmp.name) / "quorum.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("alpha")
        self.store = self.brain.store

    def tearDown(self):
        self.tmp.cleanup()

    def _scope(self, target: str = "prod") -> dict:
        from implementations.brain.store import approval_scope

        return approval_scope("deploy", "deploy", "t", {"target": target})

    def _request(self, required: int, approval_id: str = "ap-q",
                 target: str = "prod") -> dict:
        return self.store.request_approval(
            "alpha", approval_id, "deploy", details=self._scope(target),
            required_approvals=required)

    def test_two_of_three_approvals_are_required(self):
        record = self._request(2)
        self.assertEqual(record["required_approvals"], 2)
        first = self.store.decide_approval("alpha", "ap-q", True, "alice")
        self.assertEqual(first["status"], "pending")
        self.assertEqual(len(self.store.approval_votes("alpha", "ap-q")), 1)
        second = self.store.decide_approval("alpha", "ap-q", True, "bob")
        self.assertEqual(second["status"], "approved")
        self.assertEqual(second["decided_by"], "bob")

    def test_single_rejection_vetoes_the_request(self):
        self._request(3)
        self.store.decide_approval("alpha", "ap-q", True, "alice")
        rejected = self.store.decide_approval("alpha", "ap-q", False, "bob",
                                             note="wrong window")
        self.assertEqual(rejected["status"], "rejected")
        with self.assertRaises(ValueError):
            self.store.decide_approval("alpha", "ap-q", True, "carol")

    def test_same_voter_cannot_vote_twice(self):
        self._request(2)
        self.store.decide_approval("alpha", "ap-q", True, "alice")
        with self.assertRaises(ValueError):
            self.store.decide_approval("alpha", "ap-q", True, "alice")
        votes = self.store.approval_votes("alpha", "ap-q")
        self.assertEqual([vote["voter"] for vote in votes], ["alice"])

    def test_consumption_requires_the_full_quorum(self):
        from implementations.brain.store import ApprovalRequired

        scope = self._scope()
        self._request(2)
        self.store.decide_approval("alpha", "ap-q", True, "alice")
        with self.assertRaises(ApprovalRequired):
            self.store.consume_approval("alpha", "ap-q", scope)
        self.store.decide_approval("alpha", "ap-q", True, "bob")
        self.store.consume_approval("alpha", "ap-q", scope)
        self.assertEqual(self.store.get_approval("alpha", "ap-q")["status"],
                         "consumed")

    def test_concurrent_votes_cannot_exceed_the_threshold(self):
        self._request(2)
        errors: list[Exception] = []

        def vote(name: str) -> None:
            try:
                self.store.decide_approval("alpha", "ap-q", True, name)
            except Exception as exc:  # losing voters must fail, not corrupt
                errors.append(exc)

        threads = [threading.Thread(target=vote, args=(f"v{index}",))
                   for index in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        record = self.store.get_approval("alpha", "ap-q")
        self.assertEqual(record["status"], "approved")
        self.assertEqual(len(self.store.approval_votes("alpha", "ap-q")), 2)
        self.assertEqual(len(errors), 4)

    def test_expired_quorum_request_is_marked_and_refused(self):
        self.store.request_approval("alpha", "ap-q", "deploy",
                                    details=self._scope(),
                                    required_approvals=2, ttl_seconds=60)
        import sqlite3
        import time

        with sqlite3.connect(str(self.db)) as db:
            db.execute("UPDATE brain_approvals SET expires_at=? WHERE approval_id=?",
                       (time.time() - 1, "ap-q"))
        with self.assertRaises(ValueError):
            self.store.decide_approval("alpha", "ap-q", True, "alice")
        self.assertEqual(self.store.get_approval("alpha", "ap-q")["status"],
                         "expired")

    def test_votes_and_decisions_are_audited(self):
        self._request(2)
        self.store.decide_approval("alpha", "ap-q", True, "alice", note="ok")
        self.store.decide_approval("alpha", "ap-q", True, "bob")
        events = [event["event_type"] for event in self.store.audit_events("alpha")]
        self.assertEqual(events.count("approval_vote"), 2)
        self.assertIn("approval_decided", events)
        self.assertTrue(self.store.verify_audit_chain())

    def test_default_request_stays_single_decision(self):
        record = self.store.request_approval("alpha", "ap-1", "deploy",
                                             details=self._scope("dev"))
        self.assertEqual(record["required_approvals"], 1)
        decided = self.store.decide_approval("alpha", "ap-1", True, "alice")
        self.assertEqual(decided["status"], "approved")
        self.assertEqual(self.store.approval_votes("alpha", "ap-1"), [])

    def test_required_approvals_is_validated(self):
        for bad in (0, 11, -1):
            with self.assertRaises(ValueError):
                self.store.request_approval("alpha", f"ap-{bad}", "deploy",
                                            required_approvals=bad)

    def test_votes_are_project_scoped(self):
        self.brain.ensure_project("beta")
        self._request(2)
        self.store.decide_approval("alpha", "ap-q", True, "alice")
        with self.assertRaises(PermissionError):
            self.store.approval_votes("beta", "ap-q")

    def test_vote_count_is_reported_while_the_request_is_pending(self):
        approval = self.store.request_approval(
            "alpha", "ap-votes", "publish_artifact", details={"artifact": "a.md"},
            required_approvals=2)
        first = self.store.decide_approval("alpha", approval["approval_id"], True,
                                           "alice")
        self.assertEqual(first["status"], "pending")
        self.assertEqual(first["votes_cast"], 1)
        second = self.store.decide_approval("alpha", approval["approval_id"], True,
                                            "bob")
        self.assertEqual(second["status"], "approved")
        self.assertEqual(second["votes_cast"], 2)
        fetched = self.store.get_approval("alpha", approval["approval_id"])
        self.assertEqual(fetched["votes_cast"], 2)

    def test_the_requester_cannot_decide_its_own_approval(self):
        approval = self.store.request_approval(
            "alpha", "ap-sod", "publish_artifact", details={"artifact": "a.md"},
            requested_by="agent")
        self.assertEqual(approval["requested_by"], "agent")
        with self.assertRaises(ValueError):
            self.store.decide_approval("alpha", "ap-sod", True, "agent")
        decided = self.store.decide_approval("alpha", "ap-sod", True, "operator")
        self.assertEqual(decided["status"], "approved")

    def test_requester_may_not_vote_in_a_quorum_either(self):
        self.store.request_approval(
            "alpha", "ap-sod-q", "publish_artifact", details={"artifact": "a.md"},
            required_approvals=2, requested_by="agent")
        with self.assertRaises(ValueError):
            self.store.decide_approval("alpha", "ap-sod-q", True, "agent")
        self.assertEqual(self.store.decide_approval("alpha", "ap-sod-q", True,
                                                   "alice")["votes_cast"], 1)

    def test_an_empty_requester_keeps_the_old_behaviour(self):
        self.store.request_approval("alpha", "ap-open", "publish_artifact",
                                    details={"artifact": "a.md"})
        record = self.store.get_approval("alpha", "ap-open")
        self.assertEqual(record["requested_by"], "")
        decided = self.store.decide_approval("alpha", "ap-open", True, "operator")
        self.assertEqual(decided["status"], "approved")


if __name__ == "__main__":
    unittest.main()
