"""CI evidence for a delivery, overlap warnings, and the explicit no-merge rule."""
import json
import tempfile
import unittest
from pathlib import Path

from implementations.brain.github import OPERATIONS, GitHubClient, GitHubDenied
from implementations.brain.tests import support


class FakeGitHub:
    """A transport that answers the two CI endpoints and nothing else."""

    def __init__(self, checks=(), state="pending", status=200):
        self.checks = list(checks)
        self.state = state
        self.status = status
        self.calls: list[tuple[str, str]] = []

    def __call__(self, method, url, body, headers, timeout):
        self.calls.append((method, url))
        if "/check-runs" in url:
            if self.status != 200:
                return self.status, b'{"message": "not found"}'
            return 200, json.dumps({"check_runs": self.checks}).encode()
        if "/status" in url:
            return 200, json.dumps({"state": self.state}).encode()
        return 404, b"{}"


def check(name, status="completed", conclusion="success"):
    return {"name": name, "status": status, "conclusion": conclusion}


class CiEvidenceTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.brain = support.make_brain(self.root / "brain.db")
        self.brain.ensure_project("p1", "Project one")

    def tearDown(self):
        self._tmp.cleanup()

    def use(self, transport):
        self.brain.github = GitHubClient(transport=transport,
                                        token_provider=lambda: "ghp_ci")
        self.brain.grant_github("p1", ["example/demo"], write=True)

    def test_green_checks_are_recorded_as_ok(self):
        self.use(FakeGitHub([check("build"), check("tests")], state="success"))
        evidence = self.brain.collect_ci_evidence("p1", "example/demo", "abc123")
        self.assertTrue(evidence["collected"])
        self.assertTrue(evidence["ok"])
        self.assertEqual([item["name"] for item in evidence["checks"]],
                         ["build", "tests"])
        self.assertEqual(evidence["combined_state"], "success")

    def test_pending_checks_are_not_reported_as_success(self):
        self.use(FakeGitHub([check("build"), check("tests", status="in_progress",
                                                  conclusion="")], state="pending"))
        evidence = self.brain.collect_ci_evidence("p1", "example/demo", "abc123")
        self.assertIsNone(evidence["ok"], evidence)

    def test_a_failed_check_is_reported_as_failure(self):
        self.use(FakeGitHub([check("build", conclusion="failure")], state="failure"))
        self.assertFalse(self.brain.collect_ci_evidence(
            "p1", "example/demo", "abc123")["ok"])

    def test_no_checks_at_all_stays_unknown(self):
        self.use(FakeGitHub([], state="pending"))
        evidence = self.brain.collect_ci_evidence("p1", "example/demo", "abc123")
        self.assertTrue(evidence["collected"])
        self.assertIsNone(evidence["ok"])

    def test_an_unreadable_repository_is_reported_not_guessed(self):
        self.use(FakeGitHub([], status=404))
        evidence = self.brain.collect_ci_evidence("p1", "example/demo", "abc123")
        self.assertTrue(evidence["collected"])
        self.assertIsNone(evidence["ok"])
        self.assertIn("404", evidence["reason"])

    def test_a_project_without_scope_cannot_read_ci(self):
        self.use(FakeGitHub([check("build")]))
        self.brain.revoke_github("p1")
        with self.assertRaises(GitHubDenied):
            self.brain.collect_ci_evidence("p1", "example/demo", "abc123")

    def test_the_connector_has_no_merge_operation(self):
        self.assertNotIn("merge", OPERATIONS)
        self.assertNotIn("merge_pull_request", OPERATIONS)
        for spec in OPERATIONS.values():
            self.assertNotIn("/merge", spec.path, spec)
        self.assertFalse(OPERATIONS["create_pull_request"].path.endswith("/merge"))

    def test_overlapping_paths_between_two_projects_are_reported(self):
        for project, branch in (("p1", "osiris/one/t1"), ("p2", "osiris/two/t2")):
            if project == "p2":
                self.brain.ensure_project("p2", "Project two")
            self.brain.memory.record_artifact(project, "t1", {
                "domain": "demo",
                "evidence": {"domain": "demo", "repository": "example/demo",
                             "changed_paths": ["app.py", f"{project}.py"]},
                "push": {"branch": branch},
            }, kind="delivery_evidence")
        report = self.brain.delivery_overlaps()
        self.assertEqual(report["deliveries"], 2)
        self.assertEqual(report["count"], 1)
        overlap = report["overlaps"][0]
        self.assertEqual(overlap["path"], "app.py")
        self.assertEqual(overlap["projects"], ["p1", "p2"])
        self.assertFalse(overlap["same_project"])

    def test_deliveries_touching_different_files_do_not_overlap(self):
        self.brain.memory.record_artifact("p1", "t1", {
            "domain": "demo",
            "evidence": {"repository": "example/demo", "changed_paths": ["a.py"]},
            "push": {"branch": "osiris/demo/t1"},
        }, kind="delivery_evidence")
        report = self.brain.delivery_overlaps(["p1"])
        self.assertEqual(report["count"], 0)
        self.assertEqual(report["deliveries"], 1)


class CiCliTestCase(unittest.TestCase):
    """The operator can read CI and overlaps from the same CLI."""

    def setUp(self):
        import contextlib
        import io

        self._io, self._ctx = io, contextlib
        self._tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self._tmp.name) / "brain.db")
        self.brain = support.make_brain(Path(self.db))
        self.brain.ensure_project("p1", "Project one")
        self.brain.github = GitHubClient(
            transport=FakeGitHub([check("build")], state="success"),
            token_provider=lambda: "ghp_ci")
        self.brain.grant_github("p1", ["example/demo"], write=True)

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, *args):
        from implementations.brain.cli import main

        out, err = self._io.StringIO(), self._io.StringIO()
        with self._ctx.redirect_stdout(out), self._ctx.redirect_stderr(err):
            code = main(["--db", self.db, "--offline", *args])
        text = out.getvalue().strip()
        return code, (json.loads(text) if text else None), err.getvalue().strip()

    def test_the_cli_refuses_ci_for_a_project_without_scope(self):
        code, _body, err = self.run_cli("ci", "--project", "p1",
                                        "--repo", "example/demo", "--ref", "abc")
        self.assertEqual(code, 2, err)
        self.assertIn("no GitHub scope", err)

    def test_overlaps_are_reported_from_the_cli(self):
        for project, branch in (("p1", "osiris/a/t1"), ("p2", "osiris/b/t2")):
            if project == "p2":
                self.brain.ensure_project("p2", "Project two")
            self.brain.memory.record_artifact(project, "t", {
                "evidence": {"repository": "example/demo",
                             "changed_paths": ["app.py"]},
                "push": {"branch": branch}}, kind="delivery_evidence")
        code, body, err = self.run_cli("overlaps")
        self.assertEqual(code, 0, err)
        self.assertEqual(body["count"], 1)
        self.assertEqual(body["overlaps"][0]["path"], "app.py")


class CiApiTestCase(unittest.TestCase):
    HEADERS = {"Authorization": "Bearer test-token"}

    def setUp(self):
        try:
            from fastapi.testclient import TestClient
        except ImportError:  # pragma: no cover - stdlib-only hosts
            self.skipTest("fastapi is not installed")
        from implementations.brain import server

        self._tmp = tempfile.TemporaryDirectory()
        self.brain = support.make_brain(Path(self._tmp.name) / "brain.db")
        self.brain.ensure_project("p1", "Project one")
        self.brain.github = GitHubClient(
            transport=FakeGitHub([check("build")], state="success"),
            token_provider=lambda: "ghp_ci")
        self.brain.grant_github("p1", ["example/demo"], write=True)
        server.set_brain(self.brain)
        self.client = TestClient(server.app)

    def tearDown(self):
        self._tmp.cleanup()

    def test_ci_and_overlaps_are_served_over_http(self):
        response = self.client.get(
            "/delivery/ci?project=p1&repo=example/demo&ref=abc",
            headers=self.HEADERS)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["ok"])
        overlaps = self.client.get("/delivery/overlaps", headers=self.HEADERS)
        self.assertEqual(overlaps.status_code, 200, overlaps.text)
        self.assertEqual(overlaps.json()["count"], 0)

    def test_a_project_without_scope_is_denied(self):
        self.brain.revoke_github("p1")
        response = self.client.get(
            "/delivery/ci?project=p1&repo=example/demo&ref=abc",
            headers=self.HEADERS)
        self.assertEqual(response.status_code, 403, response.text)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
