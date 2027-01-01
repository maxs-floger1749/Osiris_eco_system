"""Domain workspaces: an isolated checkout, a feature branch, and real evidence."""
from __future__ import annotations

import dataclasses
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from implementations.brain.ecosystem import (  # noqa: E402
    CONTRACT_VERSION,
    ProjectManifest,
)
from implementations.brain.sandbox import CommandSandbox, SandboxError  # noqa: E402
from implementations.brain.workspace import (  # noqa: E402
    DomainWorkspace,
    WorkspaceError,
    branch_name,
)

GIT_ENV = {
    "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    "GIT_TERMINAL_PROMPT": "0",
    "HOME": tempfile.mkdtemp(prefix="git-home-"),
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
}


def git(*args: str, cwd: pathlib.Path) -> str:
    done = subprocess.run(["git", *args], cwd=str(cwd), env=GIT_ENV,
                          capture_output=True, check=True)
    return done.stdout.decode()


def make_repo(root: pathlib.Path, name: str = "demo") -> pathlib.Path:
    repo = root / name
    repo.mkdir()
    git("init", "--quiet", "-b", "main", cwd=repo)
    (repo / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_app.py").write_text(
        "def test_value():\n    assert True\n", encoding="utf-8")
    git("add", "--all", cwd=repo)
    git("commit", "--quiet", "-m", "initial", cwd=repo)
    return repo


def manifest(**overrides) -> ProjectManifest:
    data = {
        "contract_version": CONTRACT_VERSION,
        "name": "Demo",
        "domain": "demo",
        "repository": "https://github.com/example/demo",
        "default_branch": "main",
        "owner": "example",
        "license": "",
        "integration": "adapter",
        "permission_profile": "branch_write",
        "test_commands": ["python -m pytest -q"],
    }
    data.update(overrides)
    return ProjectManifest.from_dict(data)


class WorkspaceTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.repo = make_repo(self.root)
        self.work = self.root / "work"

    def tearDown(self):
        self._tmp.cleanup()

    def prepare(self, man: ProjectManifest | None = None, task_id: str = "t1",
                **kwargs) -> DomainWorkspace:
        man = man or manifest()
        sandbox = kwargs.pop("sandbox", None) or CommandSandbox(
            self.work, allowlist=man.test_command_executables() or ("python", "python3"))
        return DomainWorkspace.prepare(
            man, self.work, task_id, source=self.repo, sandbox=sandbox, **kwargs)

    # ---------------------------------------------------------------- branch
    def test_prepare_creates_a_feature_branch_off_the_default(self):
        space = self.prepare()
        self.addCleanup(space.cleanup)
        self.assertEqual(space.branch, "osiris/demo/t1")
        self.assertEqual(git("rev-parse", "--abbrev-ref", "HEAD", cwd=space.checkout).strip(),
                         "osiris/demo/t1")
        self.assertEqual(space.base_commit,
                         git("rev-parse", "main", cwd=space.checkout).strip())
        self.assertTrue((space.checkout / "app.py").is_file())

    def test_a_branch_name_is_validated_before_git_sees_it(self):
        for bad in ("Demo", "../x", "a b", "", "x" * 80, "-rf"):
            with self.subTest(bad=bad):
                with self.assertRaises(WorkspaceError):
                    branch_name("demo", bad)

    def test_a_read_only_domain_gets_no_workspace(self):
        with self.assertRaises(WorkspaceError) as caught:
            self.prepare(manifest(permission_profile="read_only"))
        self.assertIn("does not allow a writable workspace", str(caught.exception))

    def test_the_default_branch_is_never_the_workspace_branch(self):
        man = manifest(default_branch="osiris/demo/t1")
        with self.assertRaises(WorkspaceError) as caught:
            self.prepare(man)
        self.assertIn("default branch", str(caught.exception))

    def test_a_remote_clone_needs_the_explicit_opt_in(self):
        with self.assertRaises(WorkspaceError) as caught:
            DomainWorkspace.prepare(manifest(), self.work, "t1")
        self.assertIn("local checkout is required", str(caught.exception))

    def test_a_remote_clone_refuses_a_non_https_repository(self):
        # from_dict already refuses this; the guard must hold even for a
        # manifest built by hand, because the workspace is the last gate.
        man = dataclasses.replace(manifest(), repository="git://example.invalid/x")
        with self.assertRaises(WorkspaceError) as caught:
            DomainWorkspace.prepare(man, self.work, "t1", allow_remote=True)
        self.assertIn("only ('https://',) remotes", str(caught.exception))

    def test_a_missing_source_directory_is_refused(self):
        with self.assertRaises(WorkspaceError) as caught:
            DomainWorkspace.prepare(manifest(), self.work, "t1",
                                    source=self.root / "nowhere")
        self.assertIn("is not a directory", str(caught.exception))

    # ----------------------------------------------------------------- patch
    def test_an_allowed_patch_is_applied_and_committed(self):
        space = self.prepare()
        self.addCleanup(space.cleanup)
        patch = ("--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n"
                 "-VALUE = 1\n+VALUE = 2\n")
        applied = space.apply_patch(patch)
        self.assertEqual(applied["changed_paths"], ["app.py"])
        self.assertEqual((space.checkout / "app.py").read_text().strip(), "VALUE = 2")
        head = space.commit("raise the value")
        self.assertNotEqual(head, space.base_commit)
        # a committed change is still evidence; the tree is clean but not empty
        self.assertEqual(space.working_paths(), [])
        self.assertEqual(space.changed_paths(), ["app.py"])
        self.assertEqual(space.evidence()["changed_paths"], ["app.py"])

    def test_a_patch_outside_the_policy_is_reverted_and_refused(self):
        man = manifest(policy={"allowed_paths": ["src/*"], "writes_to_main": False})
        space = self.prepare(man)
        self.addCleanup(space.cleanup)
        patch = ("--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n"
                 "-VALUE = 1\n+VALUE = 3\n")
        with self.assertRaises(WorkspaceError) as caught:
            space.apply_patch(patch)
        self.assertIn("outside", str(caught.exception))
        self.assertEqual((space.checkout / "app.py").read_text().strip(), "VALUE = 1")
        self.assertEqual(space.changed_paths(), [])

    def test_a_new_file_is_tracked_as_a_change(self):
        man = manifest(policy={"allowed_paths": ["src/*"], "writes_to_main": False})
        space = self.prepare(man)
        self.addCleanup(space.cleanup)
        patch = ("--- /dev/null\n+++ b/src/new.py\n@@ -0,0 +1 @@\n"
                 "+NEW = True\n")
        applied = space.apply_patch(patch)
        self.assertEqual(applied["changed_paths"], ["src/new.py"])

    def test_an_empty_or_oversized_patch_is_refused(self):
        space = self.prepare()
        self.addCleanup(space.cleanup)
        with self.assertRaises(WorkspaceError):
            space.apply_patch("   ")
        with self.assertRaises(WorkspaceError) as caught:
            space.apply_patch("x" * (4 * 1024 * 1024 + 1))
        self.assertIn("larger than", str(caught.exception))

    def test_a_broken_patch_leaves_the_tree_alone(self):
        space = self.prepare()
        self.addCleanup(space.cleanup)
        with self.assertRaises(WorkspaceError):
            space.apply_patch("this is not a diff\n")
        self.assertEqual(space.changed_paths(), [])

    # ----------------------------------------------------------------- tests
    def test_tests_run_inside_the_checkout_and_record_hashes(self):
        space = self.prepare()
        self.addCleanup(space.cleanup)
        (space.checkout / "probe.py").write_text("print('inside')\n", encoding="utf-8")
        space.manifest = ProjectManifest.from_dict({
            "contract_version": CONTRACT_VERSION, "name": "Demo", "domain": "demo",
            "repository": "https://github.com/example/demo", "default_branch": "main",
            "owner": "example", "license": "", "integration": "adapter",
            "permission_profile": "branch_write",
            "test_commands": ["python probe.py"],
        })
        runs = space.run_tests()
        self.assertEqual(len(runs), 1)
        self.assertTrue(runs[0].ok)
        self.assertEqual(len(runs[0].stdout_sha256), 64)
        evidence = space.evidence(tests=runs, task_id="t1")
        self.assertTrue(evidence["ok"])
        self.assertTrue(evidence["tests_ok"])
        self.assertEqual(evidence["branch"], "osiris/demo/t1")
        self.assertEqual(evidence["domain"], "demo")

    def test_a_failing_test_makes_the_evidence_negative(self):
        space = self.prepare()
        self.addCleanup(space.cleanup)
        space.manifest = ProjectManifest.from_dict({
            "contract_version": CONTRACT_VERSION, "name": "Demo", "domain": "demo",
            "repository": "https://github.com/example/demo", "default_branch": "main",
            "owner": "example", "license": "", "integration": "adapter",
            "permission_profile": "branch_write",
            "test_commands": ["python -c 'raise SystemExit(3)'"],
        })
        runs = space.run_tests()
        self.assertFalse(runs[0].ok)
        self.assertEqual(runs[0].exit_code, 3)
        self.assertFalse(space.evidence(tests=runs)["ok"])

    def test_shell_metacharacters_never_reach_a_shell(self):
        space = self.prepare()
        self.addCleanup(space.cleanup)
        canary = self.root / "pwned"
        space.manifest = ProjectManifest.from_dict({
            "contract_version": CONTRACT_VERSION, "name": "Demo", "domain": "demo",
            "repository": "https://github.com/example/demo", "default_branch": "main",
            "owner": "example", "license": "", "integration": "adapter",
            "permission_profile": "branch_write",
            "test_commands": [f"python -c print(1) ; touch {canary}"],
        })
        space.run_tests()
        # ';' and 'touch' arrive as argv words, so python receives them as args
        self.assertFalse(canary.exists())

    def test_an_undeclared_executable_is_refused_by_the_sandbox(self):
        man = manifest(test_commands=["bash -c 'echo hi'"])
        sandbox = CommandSandbox(self.work, allowlist=("python",))
        space = self.prepare(man, sandbox=sandbox)
        self.addCleanup(space.cleanup)
        with self.assertRaises(SandboxError):
            space.run_tests()

    def test_a_manifest_cannot_declare_a_path_executable(self):
        with self.assertRaises(ValueError) as caught:
            manifest(test_commands=["./scripts/test.sh"]).test_command_executables()
        self.assertIn("bare", str(caught.exception))

    # ------------------------------------------------------------- lifecycle
    def test_cleanup_removes_the_checkout(self):
        space = self.prepare()
        result = space.cleanup()
        self.assertTrue(result["removed"])
        self.assertFalse(space.checkout.exists())
        self.assertTrue(self.repo.exists())

    def test_evidence_reports_paths_outside_the_policy(self):
        space = self.prepare()
        self.addCleanup(space.cleanup)
        space.manifest = ProjectManifest.from_dict({
            "contract_version": CONTRACT_VERSION, "name": "Demo", "domain": "demo",
            "repository": "https://github.com/example/demo", "default_branch": "main",
            "owner": "example", "license": "", "integration": "adapter",
            "permission_profile": "branch_write",
            "policy": {"allowed_paths": ["src/*"], "writes_to_main": False},
        })
        (space.checkout / "stray.txt").write_text("x", encoding="utf-8")
        evidence = space.evidence()
        self.assertEqual(evidence["paths_outside_policy"], ["stray.txt"])
        self.assertFalse(evidence["ok"])


class BrainWorkspaceTestCase(unittest.TestCase):
    """The Brain wires the workspace to the registry, memory and the audit chain."""

    def setUp(self):
        from implementations.brain.config import BrainConfig
        from implementations.brain.orchestrator import BrainCore

        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.repo = make_repo(self.root)
        config = BrainConfig(sqlite_path=self.root / "brain.db",
                             workspace_root=self.root / "spaces", offline=True)
        self.brain = BrainCore(config)
        manifest_path = self.root / "demo.json"
        manifest_path.write_text(json.dumps({
            "contract_version": CONTRACT_VERSION, "name": "Demo", "domain": "demo",
            "repository": "https://github.com/example/demo", "default_branch": "main",
            "owner": "example", "license": "", "integration": "adapter",
            "permission_profile": "branch_write",
            "allowed_paths": ["app.py"],
            "test_commands": ["python -m pytest -q"],
        }), encoding="utf-8")
        self.brain.register_domain(manifest_path)
        self.brain.store.create_project("demo-proj", "Demo")

    def tearDown(self):
        self._tmp.cleanup()

    def patch(self, value: int) -> str:
        return ("--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n"
                f"-VALUE = 1\n+VALUE = {value}\n")

    def test_a_domain_task_records_evidence_in_memory_and_the_audit_chain(self):
        evidence = self.brain.run_domain_task(
            "demo-proj", "demo", "t1", source=self.repo,
            patch=self.patch(5), message="bump", run_tests=False)
        self.assertTrue(evidence["patch_applied"])
        self.assertEqual(evidence["changed_paths"], ["app.py"])
        self.assertEqual(evidence["branch"], "osiris/demo/t1")
        self.assertFalse(evidence["kept"])
        self.assertFalse(pathlib.Path(evidence["head_commit"]) == "")

        artifacts = self.brain.memory.recall(project_id="demo-proj", kind="domain_evidence")
        self.assertTrue(artifacts)
        self.assertIn("osiris/demo/t1", artifacts[0]["content"])

        events = self.brain.store.audit_events("demo-proj")
        kinds = [e["event_type"] for e in events]
        self.assertIn("domain_evidence", kinds)

    def test_skipping_the_declared_tests_is_not_reported_as_ok(self):
        evidence = self.brain.run_domain_task(
            "demo-proj", "demo", "t6", source=self.repo,
            patch=self.patch(9), message="untested", run_tests=False)
        self.assertEqual(evidence["tests_declared"], 1)
        self.assertIsNone(evidence["tests_ok"])
        self.assertFalse(evidence["verified"])
        self.assertFalse(evidence["ok"])

    def test_evidence_survives_when_the_checkout_is_kept(self):
        evidence = self.brain.run_domain_task(
            "demo-proj", "demo", "t2", source=self.repo, run_tests=False, keep=True)
        self.assertTrue(evidence["kept"])
        kept = sorted((self.root / "spaces").glob("demo-t2-*"))
        self.assertEqual(len(kept), 1)
        self.assertTrue((kept[0] / "app.py").is_file())

    def test_a_patch_outside_the_manifest_lands_no_evidence(self):
        bad = ("--- a/tests/test_app.py\n+++ b/tests/test_app.py\n@@ -1,2 +1,2 @@\n"
               " def test_value():\n-    assert True\n+    assert False\n")
        with self.assertRaises(WorkspaceError):
            self.brain.run_domain_task("demo-proj", "demo", "t3",
                                       source=self.repo, patch=bad, message="break")
        self.assertEqual(
            self.brain.memory.recall(project_id="demo-proj", kind="domain_evidence"), [])

    def test_an_unknown_domain_is_refused(self):
        with self.assertRaises(KeyError):
            self.brain.run_domain_task("demo-proj", "nope", "t4", source=self.repo)

    def test_an_unknown_project_is_refused(self):
        with self.assertRaises(KeyError):
            self.brain.run_domain_task("nope", "demo", "t5", source=self.repo)


class GatedWorkspaceTestCase(unittest.TestCase):
    """A workspace run over the API needs an approval that covers exactly it."""

    def setUp(self):
        from implementations.brain.config import BrainConfig
        from implementations.brain.orchestrator import BrainCore

        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.repo = make_repo(self.root)
        config = BrainConfig(sqlite_path=self.root / "brain.db",
                             workspace_root=self.root / "spaces", offline=True)
        self.brain = BrainCore(config)
        manifest_path = self.root / "demo.json"
        manifest_path.write_text(json.dumps({
            "contract_version": CONTRACT_VERSION, "name": "Demo", "domain": "demo",
            "repository": "https://github.com/example/demo", "default_branch": "main",
            "owner": "example", "license": "", "integration": "adapter",
            "permission_profile": "branch_write",
            "allowed_paths": ["app.py"],
            "test_commands": ["python -c 'import app; print(app.VALUE)'"],
        }), encoding="utf-8")
        self.brain.register_domain(manifest_path)
        self.brain.store.create_project("demo-proj", "Demo")

    def tearDown(self):
        self._tmp.cleanup()

    def request(self, **overrides):
        params = {"purpose": "fix the value", "source": str(self.repo),
                  "patch": ("--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n"
                            "-VALUE = 1\n+VALUE = 4\n"),
                  "message": "value 4"}
        params.update(overrides)
        return self.brain.request_domain_workspace("demo-proj", "demo", "t1", **params)

    def test_an_unapproved_request_cannot_run(self):
        request = self.request()
        self.assertEqual(request["status"], "pending")
        from implementations.brain.store import ApprovalRequired

        with self.assertRaises(ApprovalRequired):
            self.brain.run_domain_workspace("demo-proj", request["approval_id"])
        self.assertEqual(sorted(p.name for p in (self.root / "spaces").glob("*")
                                if not p.name.startswith(".")), [])

    def test_the_approved_run_executes_once_and_records_evidence(self):
        request = self.request()
        self.brain.store.decide_approval("demo-proj", request["approval_id"], True,
                                         decided_by="operator", note="ok")
        result = self.brain.run_domain_workspace("demo-proj", request["approval_id"])
        self.assertEqual(result["domain"], "demo")
        self.assertEqual(result["evidence"]["branch"], "osiris/demo/t1")
        self.assertEqual(result["evidence"]["changed_paths"], ["app.py"])
        self.assertTrue(result["evidence"]["tests_ok"])
        from implementations.brain.store import ApprovalRequired

        with self.assertRaises(ApprovalRequired):
            self.brain.run_domain_workspace("demo-proj", request["approval_id"])

    def test_an_approval_that_skips_the_tests_cannot_run(self):
        request = self.request(run_tests=False)
        self.brain.store.decide_approval("demo-proj", request["approval_id"], True,
                                         decided_by="operator", note="ok")
        from implementations.brain.store import ApprovalRequired

        with self.assertRaises(ApprovalRequired):
            self.brain.run_domain_workspace("demo-proj", request["approval_id"])

    def test_the_approved_scope_binds_patch_domain_and_task(self):
        request = self.request()
        details = self.brain.store.get_approval("demo-proj", request["approval_id"])
        scope = json.loads(details["details_json"])
        self.assertEqual(scope["action"], "domain_workspace")
        self.assertEqual(scope["payload"]["domain"], "demo")
        self.assertEqual(scope["payload"]["task_id"], "t1")
        self.assertIn("VALUE = 4", scope["payload"]["patch"])
        self.assertEqual(scope["payload"]["default_branch"], "main")

    def test_a_patch_over_the_approval_cap_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            self.request(patch="x" * (256 * 1024 + 1))
        self.assertIn("limited to", str(caught.exception))

    def test_a_purpose_is_required(self):
        with self.assertRaises(ValueError):
            self.request(purpose="  ")


class WorkspaceApiTestCase(unittest.TestCase):
    """The same gate is reachable over HTTP."""

    HEADERS = {"Authorization": "Bearer test-token"}

    def setUp(self):
        try:
            from fastapi.testclient import TestClient
        except ImportError:  # pragma: no cover - stdlib-only hosts
            self.skipTest("fastapi is not installed")
        from implementations.brain import server
        from implementations.brain.tests import support

        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.repo = make_repo(self.root)
        self.brain = support.make_brain(self.root / "brain.db")
        manifest_path = self.root / "demo.json"
        manifest_path.write_text(json.dumps({
            "contract_version": CONTRACT_VERSION, "name": "Demo", "domain": "demo",
            "repository": "https://github.com/example/demo", "default_branch": "main",
            "owner": "example", "license": "", "integration": "adapter",
            "permission_profile": "branch_write",
            "allowed_paths": ["app.py"],
            "test_commands": ["python -c 'import app; print(app.VALUE)'"],
        }), encoding="utf-8")
        self.brain.register_domain(manifest_path)
        self.brain.store.create_project("demo-proj", "Demo")
        server.set_brain(self.brain)
        self.client = TestClient(server.app)

    def tearDown(self):
        self._tmp.cleanup()

    def test_request_approve_then_run(self):
        body = {"project_id": "demo-proj", "domain": "demo", "task_id": "t1",
                "purpose": "fix the value", "source": str(self.repo),
                "patch": ("--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n"
                          "-VALUE = 1\n+VALUE = 6\n"),
                "message": "value 6"}
        requested = self.client.post("/workspace/request", json=body,
                                     headers=self.HEADERS)
        self.assertEqual(requested.status_code, 200, requested.text)
        approval_id = requested.json()["approval_id"]
        denied = self.client.post("/workspace/run", headers=self.HEADERS,
                                  json={"project_id": "demo-proj",
                                        "approval_id": approval_id})
        self.assertEqual(denied.status_code, 403, denied.text)
        self.brain.store.decide_approval("demo-proj", approval_id, True,
                                         decided_by="operator", note="ok")
        ran = self.client.post("/workspace/run", headers=self.HEADERS,
                               json={"project_id": "demo-proj",
                                     "approval_id": approval_id})
        self.assertEqual(ran.status_code, 200, ran.text)
        evidence = ran.json()["evidence"]
        self.assertEqual(evidence["branch"], "osiris/demo/t1")
        self.assertTrue(evidence["tests_ok"])

    def test_an_ungated_run_is_refused(self):
        response = self.client.post("/workspace/request", headers=self.HEADERS,
                                    json={"project_id": "demo-proj", "domain": "demo",
                                          "task_id": "t1", "purpose": ""})
        self.assertEqual(response.status_code, 422)

    def test_the_routes_need_a_token(self):
        response = self.client.post("/workspace/request", json={})
        self.assertIn(response.status_code, (401, 403, 422))


class DispatchedWorkspaceTestCase(unittest.TestCase):
    """A queued task reaches another repository, and verification decides."""

    def setUp(self):
        from implementations.brain.config import BrainConfig
        from implementations.brain.orchestrator import BrainCore

        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.repo = make_repo(self.root)
        config = BrainConfig(sqlite_path=self.root / "brain.db",
                             workspace_root=self.root / "spaces", offline=True)
        self.brain = BrainCore(config)
        manifest_path = self.root / "demo.json"
        manifest_path.write_text(json.dumps({
            "contract_version": CONTRACT_VERSION, "name": "Demo", "domain": "demo",
            "repository": "https://github.com/example/demo", "default_branch": "main",
            "owner": "example", "license": "", "integration": "adapter",
            "permission_profile": "branch_write",
            "allowed_paths": ["app.py"],
            "test_commands": ["python -c 'import app; print(app.VALUE)'"],
        }), encoding="utf-8")
        self.brain.register_domain(manifest_path)
        self.brain.store.create_project("demo-proj", "Demo")

    def tearDown(self):
        self._tmp.cleanup()

    def enqueue(self, task_id: str, value: int, **overrides) -> dict:
        payload = {"domain": "demo", "source": str(self.repo),
                   "message": f"value {value}",
                   "patch": ("--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n"
                             f"-VALUE = 1\n+VALUE = {value}\n")}
        payload.update(overrides)
        return self.brain.store.add_task("demo-proj", task_id, "domain_change",
                                         f"set VALUE to {value}", payload,
                                         max_attempts=1)

    def test_a_queued_domain_change_runs_through_the_dispatcher(self):
        self.assertIn("domain_change", self.brain.registry.kinds())
        self.enqueue("d1", 2)
        run = self.brain.run("demo-proj")
        self.assertEqual(run["completed"], 1, run)
        task = self.brain.store.get_task("demo-proj", "d1")
        self.assertEqual(task["status"], "completed")
        self.assertIn("osiris/demo/d1", task["result"]["output"])
        kinds = [e["kind"] for e in task["result"].get("evidence") or []]
        self.assertIn("domain_evidence", kinds)
        events = [e["event_type"] for e in self.brain.store.audit_events("demo-proj")]
        self.assertIn("domain_evidence", events)

    def test_a_change_whose_tests_fail_does_not_complete(self):
        self.enqueue("d2", 3, test_commands=["python -c 'raise SystemExit(4)'"])
        self.brain.register_domain(
            ProjectManifest.from_dict(self._manifest_with(
                "python -c 'raise SystemExit(4)'")), replace=True)
        run = self.brain.run("demo-proj")
        self.assertEqual(run["completed"], 0, run)
        task = self.brain.store.get_task("demo-proj", "d2")
        self.assertEqual(task["status"], "blocked")
        self.assertIn("verification", (task.get("error") or "").lower())

    def test_a_task_without_a_patch_is_refused_before_any_clone(self):
        self.brain.store.add_task("demo-proj", "d3", "domain_change", "no patch",
                                  {"domain": "demo", "source": str(self.repo)},
                                  max_attempts=1)
        run = self.brain.run("demo-proj")
        self.assertEqual(run["completed"], 0, run)
        task = self.brain.store.get_task("demo-proj", "d3")
        self.assertEqual(task["status"], "blocked")
        self.assertIn("patch", (task.get("error") or "").lower())
        self.assertEqual(sorted(p.name for p in (self.root / "spaces").glob("*")
                                if not p.name.startswith(".")), [])

    def test_a_read_only_domain_refuses_the_mutating_kind(self):
        self.brain.register_domain(
            ProjectManifest.from_dict(self._manifest_with(
                "python -c 'pass'", permission_profile="read_only")), replace=True)
        self.enqueue("d4", 2)
        run = self.brain.run("demo-proj")
        self.assertEqual(run["completed"], 0, run)
        task = self.brain.store.get_task("demo-proj", "d4")
        self.assertEqual(task["status"], "blocked")
        self.assertIn("read_only", task.get("error") or "")

    def _manifest_with(self, command: str, **overrides):
        data = {
            "contract_version": CONTRACT_VERSION, "name": "Demo", "domain": "demo",
            "repository": "https://github.com/example/demo", "default_branch": "main",
            "owner": "example", "license": "", "integration": "adapter",
            "permission_profile": "branch_write",
            "allowed_paths": ["app.py"],
            "test_commands": [command],
        }
        data.update(overrides)
        return data


class WorkspaceCliTestCase(unittest.TestCase):
    """The operator CLI reaches the same machinery in one command."""

    def setUp(self):
        import io
        import contextlib

        self._io = io
        self._ctx = contextlib
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.repo = make_repo(self.root)
        self.db = str(self.root / "brain.db")
        manifest_path = self.root / "demo.json"
        manifest_path.write_text(json.dumps({
            "contract_version": CONTRACT_VERSION, "name": "Demo", "domain": "demo",
            "repository": "https://github.com/example/demo", "default_branch": "main",
            "owner": "example", "license": "", "integration": "adapter",
            "permission_profile": "branch_write",
            "allowed_paths": ["app.py"],
            "test_commands": ["python -c 'import app; print(app.VALUE)'"],
        }), encoding="utf-8")
        self.manifest = manifest_path

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, *args: str) -> tuple[int, dict | list | None, str]:
        from implementations.brain.cli import main

        out, err = self._io.StringIO(), self._io.StringIO()
        with self._ctx.redirect_stdout(out), self._ctx.redirect_stderr(err):
            code = main(["--db", self.db, "--offline", *args])
        text = out.getvalue().strip()
        return code, (json.loads(text) if text else None), err.getvalue().strip()

    def test_the_workspace_command_runs_tests_and_prints_evidence(self):
        patch_file = self.root / "ok.diff"
        patch_file.write_text("--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n"
                              "-VALUE = 1\n+VALUE = 7\n", encoding="utf-8")
        code, _, _ = self.run_cli("ecosystem", "--register", str(self.manifest))
        self.assertEqual(code, 0)
        code, evidence, _ = self.run_cli(
            "workspace", "--domain", "demo", "--task", "t1",
            "--source", str(self.repo), "--patch", str(patch_file),
            "--message", "value 7")
        self.assertEqual(code, 0)
        self.assertTrue(evidence["patch_applied"])
        self.assertEqual(evidence["changed_paths"], ["app.py"])
        self.assertTrue(evidence["tests_ok"], evidence["tests"])
        self.assertEqual(len(evidence["tests"]), 1)

    def test_a_patch_without_a_message_is_refused(self):
        patch_file = self.root / "ok.diff"
        patch_file.write_text("--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n"
                              "-VALUE = 1\n+VALUE = 7\n", encoding="utf-8")
        self.run_cli("ecosystem", "--register", str(self.manifest))
        with self.assertRaises(SystemExit):
            self.run_cli("workspace", "--domain", "demo", "--task", "t1",
                         "--source", str(self.repo), "--patch", str(patch_file))

    def test_the_workspace_command_can_queue_and_run_the_task(self):
        patch_file = self.root / "ok.diff"
        patch_file.write_text("--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n"
                              "-VALUE = 1\n+VALUE = 8\n", encoding="utf-8")
        self.run_cli("ecosystem", "--register", str(self.manifest))
        code, queued, err = self.run_cli(
            "workspace", "--domain", "demo", "--task", "q1",
            "--source", str(self.repo), "--patch", str(patch_file),
            "--message", "value 8", "--queue")
        self.assertEqual(code, 0, err)
        self.assertEqual((queued["kind"], queued["status"]), ("domain_change", "queued"))
        code, queued, err = self.run_cli(
            "workspace", "--domain", "demo", "--task", "q2",
            "--source", str(self.repo), "--patch", str(patch_file),
            "--message", "value 8", "--queue", "--run")
        self.assertEqual(code, 0, err)
        self.assertEqual(queued["run"]["completed"], 2, queued)
        self.assertEqual(queued["task"]["status"], "completed")
        self.assertIn("osiris/demo/q2", queued["task"]["result"]["output"])

    def test_queueing_without_a_patch_is_refused(self):
        self.run_cli("ecosystem", "--register", str(self.manifest))
        with self.assertRaises(SystemExit):
            self.run_cli("workspace", "--domain", "demo", "--task", "q3",
                         "--source", str(self.repo), "--queue")

    def test_a_domain_error_is_a_clean_cli_failure(self):
        self.run_cli("ecosystem", "--register", str(self.manifest))
        code, _, err = self.run_cli("workspace", "--domain", "unknown", "--task", "t1",
                                    "--source", str(self.repo))
        self.assertEqual(code, 2)
        self.assertIn("error:", err)


if __name__ == "__main__":
    unittest.main()
