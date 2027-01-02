"""GitHub connector: repository scopes, approval-gated writes, offline transport."""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

import support  # noqa: E402
from implementations.brain.github import (  # noqa: E402
    GitHubClient,
    GitHubDenied,
    GitHubError,
    GitHubScope,
    GitHubTransportError,
    OPERATIONS,
)
from implementations.brain.store import ApprovalRequired  # noqa: E402

TOKEN = "ghp_" + "Q" * 36


class FakeTransport:
    """Records calls and replays scripted responses; never touches the network."""

    def __init__(self, status=200, body=b'{"number": 7}', headers_seen=None):
        self.status = status
        self.body = body
        self.calls = []
        self.headers_seen = headers_seen if headers_seen is not None else []

    def __call__(self, method, url, body, headers, timeout):
        self.calls.append({"method": method, "url": url, "body": body,
                           "headers": dict(headers), "timeout": timeout})
        self.headers_seen.append(dict(headers))
        if isinstance(self.status, Exception):
            raise self.status
        return self.status, self.body


class ScopeTestCase(unittest.TestCase):
    def test_scope_requires_a_repository_and_validates_names(self):
        with self.assertRaises(GitHubError):
            GitHubScope(())
        with self.assertRaises(GitHubError):
            GitHubScope(("no-slash",))
        with self.assertRaises(GitHubError):
            GitHubScope(("-leading/acme",))
        scope = GitHubScope(("acme/app", "acme/lib"), write=True)
        self.assertTrue(scope.allows("acme/app"))
        self.assertFalse(scope.allows("acme/other"))
        self.assertEqual(scope.to_dict(), {"repos": ["acme/app", "acme/lib"],
                                           "write": True})
        self.assertTrue(GitHubScope(("*",)).allows("any/repo"))

    def test_unknown_operation_and_missing_scope_are_denied(self):
        client = GitHubClient(transport=FakeTransport())
        with self.assertRaises(GitHubDenied):
            client.authorize("alpha", "list_issues", "acme/app")
        client.grant("alpha", GitHubScope(("acme/app",)))
        with self.assertRaises(GitHubError):
            client.authorize("alpha", "delete_repo", "acme/app")

    def test_read_scope_cannot_write_and_foreign_repo_is_denied(self):
        client = GitHubClient(transport=FakeTransport())
        client.grant("alpha", GitHubScope(("acme/app",)))
        with self.assertRaises(GitHubDenied):
            client.authorize("alpha", "comment_issue", "acme/app")
        with self.assertRaises(GitHubDenied):
            client.authorize("alpha", "list_issues", "acme/other")
        with self.assertRaises(GitHubError):
            client.authorize("alpha", "comment_issue", "acme/app", write=False)

    def test_parameters_are_validated_per_operation(self):
        client = GitHubClient(transport=FakeTransport())
        client.grant("alpha", GitHubScope(("acme/app",), write=True))
        with self.assertRaises(GitHubError):
            client.build_request("get_issue", {"repo": "acme/app"})
        with self.assertRaises(GitHubError):
            client.build_request("get_issue", {"repo": "acme/app", "number": 0})
        with self.assertRaises(GitHubError):
            client.build_request("list_issues", {"repo": "acme/app",
                                                 "per_page": 500})
        with self.assertRaises(GitHubError):
            client.build_request("list_issues", {"repo": "acme/app",
                                                 "unexpected": "x"})
        with self.assertRaises(GitHubError):
            client.build_request("comment_issue", {"repo": "acme/app",
                                                   "number": 1})
        spec, path, payload = client.build_request(
            "create_pull_request", {"repo": "acme/app", "title": "T",
                                    "head": "feat", "base": "main", "draft": True})
        self.assertTrue(spec.write)
        self.assertEqual(path, "/repos/acme/app/pulls")
        self.assertEqual(payload["draft"], True)

    def test_reads_become_query_strings_without_a_body(self):
        transport = FakeTransport()
        client = GitHubClient(transport=transport)
        client.grant("alpha", GitHubScope(("acme/app",)))
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}):
            result = client.call("alpha", "list_issues", "acme/app",
                                 {"state": "open", "per_page": 5})
        self.assertTrue(result["ok"])
        self.assertEqual(transport.calls[0]["method"], "GET")
        self.assertTrue(transport.calls[0]["url"].endswith(
            "/repos/acme/app/issues?per_page=5&state=open"))
        self.assertIsNone(transport.calls[0]["body"])

    def test_missing_token_blocks_the_call_before_the_transport(self):
        transport = FakeTransport()
        client = GitHubClient(transport=transport)
        client.grant("alpha", GitHubScope(("acme/app",)))
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": ""}):
            with self.assertRaises(GitHubTransportError):
                client.call("alpha", "list_issues", "acme/app", {})
        self.assertEqual(transport.calls, [])

    def test_token_is_sent_as_a_header_and_never_returned(self):
        transport = FakeTransport(body=json.dumps({"login": TOKEN}).encode())
        client = GitHubClient(transport=transport)
        client.grant("alpha", GitHubScope(("acme/app",)))
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}):
            result = client.call("alpha", "list_issues", "acme/app", {})
        self.assertEqual(transport.calls[0]["headers"]["Authorization"],
                         f"Bearer {TOKEN}")
        self.assertNotIn(TOKEN, json.dumps(result))

    def test_transport_failure_is_reported_without_the_token(self):
        client = GitHubClient(transport=FakeTransport(status=RuntimeError("boom")))
        client.grant("alpha", GitHubScope(("acme/app",)))
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}):
            with self.assertRaises(GitHubTransportError) as ctx:
                client.call("alpha", "list_issues", "acme/app", {})
        self.assertNotIn(TOKEN, str(ctx.exception))

    def test_error_statuses_are_returned_not_raised(self):
        transport = FakeTransport(status=404, body=b'{"message": "Not Found"}')
        client = GitHubClient(transport=transport)
        client.grant("alpha", GitHubScope(("acme/app",)))
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}):
            result = client.call("alpha", "get_issue", "acme/app", {"number": 9})
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], 404)
        self.assertEqual(result["data"]["message"], "Not Found")

    def test_non_json_body_is_captured_as_raw_text(self):
        client = GitHubClient(transport=FakeTransport(body=b"<html>nope</html>"))
        client.grant("alpha", GitHubScope(("acme/app",)))
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN}):
            result = client.call("alpha", "list_commits", "acme/app", {})
        self.assertEqual(result["data"]["raw"], "<html>nope</html>")

    def test_every_declared_operation_has_a_required_parameter_set(self):
        from implementations.brain.github import _REQUIRED

        self.assertEqual(set(_REQUIRED), set(OPERATIONS))


class BrainGitHubTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.brain = support.make_brain(pathlib.Path(self.tmp.name) / "brain.db")
        self.brain.ensure_project("alpha")
        self.brain.ensure_project("beta")
        self.transport = FakeTransport(status=201, body=b'{"number": 11}')
        self.brain.github = GitHubClient(transport=self.transport,
                                         db_path=self.brain.config.sqlite_path)
        self.env = mock.patch.dict(os.environ, {"GITHUB_TOKEN": TOKEN})
        self.env.start()
        self.addCleanup(self.env.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_requires_an_approval_bound_to_the_payload(self):
        self.brain.grant_github("alpha", ["acme/app"], write=True)
        request = self.brain.request_github(
            "alpha", "create_pull_request", "acme/app",
            {"title": "T", "head": "feat", "base": "main"})
        self.assertEqual(request["status"], "pending")
        self.assertEqual(request["details"]["payload"]["payload"],
                         {"title": "T", "head": "feat", "base": "main"})
        with self.assertRaises(ApprovalRequired):
            self.brain.run_github("alpha", request["approval_id"])
        self.assertEqual(self.transport.calls, [])

        self.brain.store.decide_approval("alpha", request["approval_id"], True,
                                        decided_by="operator", note="ok")
        result = self.brain.run_github("alpha", request["approval_id"])
        self.assertEqual(result["status"], 201)
        self.assertTrue(result["ok"])
        self.assertEqual(self.transport.calls[0]["method"], "POST")
        with self.assertRaises(ApprovalRequired):
            self.brain.run_github("alpha", request["approval_id"])

    def test_rejected_approval_never_reaches_the_transport(self):
        self.brain.grant_github("alpha", ["acme/app"], write=True)
        request = self.brain.request_github("alpha", "comment_issue", "acme/app",
                                            {"number": 3, "body": "hi"})
        self.brain.store.decide_approval("alpha", request["approval_id"], False,
                                        decided_by="operator", note="no")
        with self.assertRaises(ApprovalRequired):
            self.brain.run_github("alpha", request["approval_id"])
        self.assertEqual(self.transport.calls, [])

    def test_read_needs_no_approval_but_is_still_scoped(self):
        self.brain.grant_github("alpha", ["acme/app"])
        result = self.brain.run_github("alpha", "", operation="list_issues",
                                      repo="acme/app", params={"state": "open"})
        self.assertEqual(result["status"], 201)
        self.assertEqual(len(self.transport.calls), 1)
        with self.assertRaises(GitHubDenied):
            self.brain.run_github("alpha", "", operation="list_issues",
                                  repo="acme/other")
        with self.assertRaises(GitHubDenied):
            self.brain.run_github("beta", "", operation="list_issues",
                                  repo="acme/app")

    def test_revoked_scope_stops_further_calls(self):
        self.brain.grant_github("alpha", ["acme/app"])
        self.brain.revoke_github("alpha")
        with self.assertRaises(GitHubDenied):
            self.brain.run_github("alpha", "", operation="list_issues",
                                  repo="acme/app")

    def test_scope_survives_a_restart(self):
        self.brain.grant_github("alpha", ["acme/app"], write=True)
        reopened = support.make_brain(self.brain.config.sqlite_path)
        self.assertEqual(reopened.github.scopes["alpha"].to_dict(),
                         {"repos": ["acme/app"], "write": True})
        self.assertNotIn("beta", reopened.github.scopes)

    def test_calls_are_audited_without_secrets(self):
        self.brain.grant_github("alpha", ["acme/app"], write=True)
        request = self.brain.request_github("alpha", "comment_issue", "acme/app",
                                            {"number": 3, "body": "привет"})
        self.brain.store.decide_approval("alpha", request["approval_id"], True,
                                        decided_by="operator")
        self.brain.run_github("alpha", request["approval_id"])
        events = [event["event_type"] for event in self.brain.store.audit_events("alpha")]
        self.assertIn("github_scope_granted", events)
        self.assertIn("github_call", events)
        dumped = json.dumps(self.brain.store.audit_events("alpha"))
        self.assertNotIn(TOKEN, dumped)
        self.assertTrue(self.brain.store.verify_audit_chain())

    def test_token_provider_replaces_the_environment(self):
        client = GitHubClient(transport=FakeTransport(),
                              token_provider=lambda: "provided-token")
        client.grant("p1", GitHubScope(repos=("acme/app",)))
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": ""}):
            self.assertEqual(client.token(), "provided-token")
            result = client.call("p1", "list_issues", "acme/app", {})
        self.assertTrue(result["ok"])

    def test_empty_token_provider_still_refuses_to_call(self):
        client = GitHubClient(transport=FakeTransport(),
                              token_provider=lambda: "")
        client.grant("p1", GitHubScope(repos=("acme/app",)))
        with self.assertRaises(GitHubTransportError):
            client.call("p1", "list_issues", "acme/app", {})


if __name__ == "__main__":
    unittest.main()
