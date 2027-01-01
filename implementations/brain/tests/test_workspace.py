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
    _scrub_url,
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


class WorkspacePushTestCase(unittest.TestCase):
    """Delivery is a push of exactly one branch, verified against the remote."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.repo = make_repo(self.root)
        self.bare = self.root / "origin.git"
        git("clone", "--quiet", "--bare", str(self.repo), str(self.bare),
            cwd=self.root)
        self.work = self.root / "work"

    def tearDown(self):
        self._tmp.cleanup()

    def committed(self, value: int = 5) -> DomainWorkspace:
        man = manifest()
        sandbox = CommandSandbox(self.work,
                                 allowlist=man.test_command_executables())
        workspace = DomainWorkspace.prepare(man, self.work, "t1", source=self.repo,
                                            sandbox=sandbox)
        patch = ("--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n"
                 f"-VALUE = 1\n+VALUE = {value}\n")
        workspace.apply_patch(patch)
        workspace.commit(f"value {value}")
        return workspace

    def test_the_branch_lands_on_the_remote_and_the_sha_matches(self):
        workspace = self.committed()
        result = workspace.push(remote=str(self.bare))
        self.assertTrue(result["verified"])
        self.assertEqual(result["branch"], "osiris/demo/t1")
        local = git("rev-parse", "HEAD", cwd=workspace.checkout).strip()
        remote = git("rev-parse", "refs/heads/osiris/demo/t1", cwd=self.bare).strip()
        self.assertEqual(local, remote)
        self.assertEqual(result["head_commit"], local)

    def test_nothing_to_push_is_refused(self):
        man = manifest()
        sandbox = CommandSandbox(self.work,
                                 allowlist=man.test_command_executables())
        workspace = DomainWorkspace.prepare(man, self.work, "t2", source=self.repo,
                                            sandbox=sandbox)
        with self.assertRaises(WorkspaceError) as caught:
            workspace.push(remote=str(self.bare))
        self.assertIn("nothing to push", str(caught.exception))

    def test_an_https_push_without_a_token_is_refused(self):
        workspace = self.committed()
        with self.assertRaises(WorkspaceError) as caught:
            workspace.push()
        self.assertIn("OSIRIS_WORKSPACE_PUSH_TOKEN", str(caught.exception))

    def test_credentials_inside_the_url_are_refused(self):
        workspace = self.committed()
        with self.assertRaises(WorkspaceError) as caught:
            workspace.push(remote="https://user:secret@example.com/x.git")
        self.assertIn("must not embed credentials", str(caught.exception))

    def test_a_relative_or_missing_push_target_is_refused(self):
        workspace = self.committed()
        for remote in ("relative/path.git", str(self.root / "ghost.git")):
            with self.assertRaises(WorkspaceError):
                workspace.push(remote=remote)

    def test_a_failed_push_never_leaks_the_token(self):
        workspace = self.committed()
        not_a_repo = self.root / "not-a-repo.git"
        not_a_repo.write_text("not a git repository\n", encoding="utf-8")
        with self.assertRaises(WorkspaceError) as caught:
            workspace.push(remote=str(not_a_repo), token="ghp_do_not_leak")
        self.assertNotIn("ghp_do_not_leak", str(caught.exception))
        self.assertTrue(workspace.push(remote=str(self.bare))["verified"])

    def test_secrets_are_scrubbed_from_what_a_push_reports(self):
        self.assertEqual(DomainWorkspace._scrub("fatal: ghp_x rejected", "ghp_x"),
                         "fatal: *** rejected")
        self.assertEqual(_scrub_url("https://user:pw@example.com/a/b.git"),
                         "https://example.com/a/b.git")

    def test_the_workspace_branch_is_the_only_ref_pushed(self):
        workspace = self.committed()
        workspace.push(remote=str(self.bare))
        heads = git("for-each-ref", "--format=%(refname)", "refs/heads", cwd=self.bare)
        self.assertEqual(heads.split(), ["refs/heads/main", "refs/heads/osiris/demo/t1"])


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


class DeliveryTestCase(unittest.TestCase):
    """Delivery pushes one branch and opens one pull request, both gated."""

    def setUp(self):
        from implementations.brain.config import BrainConfig
        from implementations.brain.github import GitHubClient, GitHubScope
        from implementations.brain.orchestrator import BrainCore

        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.repo = make_repo(self.root)
        self.bare = self.root / "origin.git"
        git("clone", "--quiet", "--bare", str(self.repo), str(self.bare),
            cwd=self.root)
        config = BrainConfig(sqlite_path=self.root / "brain.db",
                             workspace_root=self.root / "spaces", offline=True)
        self.brain = BrainCore(config)
        self.patches = []
        brain = self.brain

        class FakeTransport:
            def __init__(self):
                self.calls = []

            def __call__(self, method, url, body, headers, timeout):
                self.calls.append({"method": method, "url": url,
                                   "body": body.decode() if body else "",
                                   "headers": dict(headers)})
                brain.pull_request_calls = self.calls
                return 201, json.dumps({"html_url": "https://github.com/example/demo/pull/7",
                                        "number": 7}).encode()

        self.transport = FakeTransport()
        self.brain.github = GitHubClient(
            transport=self.transport, token_provider=lambda: "ghp_test")
        self.brain.github.grant("demo-proj", GitHubScope(("example/demo",), write=True))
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
        params = {"purpose": "ship the value", "title": "Set the value to 4",
                  "source": str(self.repo),
                  "patch": ("--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n"
                            "-VALUE = 1\n+VALUE = 4\n"),
                  "message": "value 4", "body": "Why: the value.",
                  "push_remote": str(self.bare)}
        params.update(overrides)
        return self.brain.request_delivery("demo-proj", "demo", "t1", **params)

    def approve(self, request):
        self.brain.store.decide_approval("demo-proj", request["approval_id"],
                                        approved=True, decided_by="operator",
                                        note="ok")

    def test_a_delivery_waits_for_approval_and_then_pushes_and_opens_a_pr(self):
        from implementations.brain.store import ApprovalRequired

        request = self.request()
        self.assertEqual(request["status"], "pending")
        with self.assertRaises(ApprovalRequired):
            self.brain.run_delivery("demo-proj", request["approval_id"])
        self.assertEqual(git("for-each-ref", "--format=%(refname)", "refs/heads",
                              cwd=self.bare).split(), ["refs/heads/main"])

        self.approve(request)
        result = self.brain.run_delivery("demo-proj", request["approval_id"])
        self.assertTrue(result["evidence"]["tests_ok"])
        self.assertEqual(result["push"]["branch"], "osiris/demo/t1")
        remote = git("rev-parse", "refs/heads/osiris/demo/t1", cwd=self.bare).strip()
        self.assertEqual(remote, result["push"]["head_commit"])
        self.assertEqual(result["pull_request"]["url"],
                         "https://github.com/example/demo/pull/7")
        call = self.transport.calls[0]
        self.assertEqual(call["method"], "POST")
        self.assertTrue(call["url"].endswith("/repos/example/demo/pulls"))
        body = json.loads(call["body"])
        self.assertEqual(body["head"], "osiris/demo/t1")
        self.assertEqual(body["base"], "main")
        self.assertEqual(body["title"], "Set the value to 4")
        # the checkout is gone and the evidence survives in memory
        self.assertEqual([p.name for p in (self.root / "spaces").glob("demo-*")], [])
        artifacts = self.brain.memory.recall(project_id="demo-proj",
                                            kind="delivery_evidence")
        self.assertIn("osiris/demo/t1", artifacts[0]["content"])

    def test_an_approval_is_spent_once(self):
        from implementations.brain.store import ApprovalRequired

        request = self.request()
        self.approve(request)
        delivered = self.brain.run_delivery("demo-proj", request["approval_id"])
        with self.assertRaises(ApprovalRequired):
            self.brain.run_delivery("demo-proj", request["approval_id"])
        opened = [call for call in self.transport.calls
                  if call["method"] == "POST"]
        self.assertEqual(len(opened), 1)
        self.assertTrue(delivered["ci"]["collected"])
        self.assertEqual(delivered["merge"], "human")

    def test_a_change_whose_tests_fail_is_never_pushed(self):
        request = self.request(patch=("--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n"
                                      "-VALUE = 1\n+VALUE = (\n"))
        self.approve(request)
        with self.assertRaises(WorkspaceError) as caught:
            self.brain.run_delivery("demo-proj", request["approval_id"])
        self.assertIn("not verified", str(caught.exception))
        self.assertEqual(git("for-each-ref", "--format=%(refname)", "refs/heads",
                             cwd=self.bare).split(), ["refs/heads/main"])
        self.assertEqual(self.transport.calls, [])

    def test_a_project_without_write_scope_cannot_even_request_delivery(self):
        from implementations.brain.github import GitHubDenied, GitHubScope

        self.brain.github.grant("demo-proj", GitHubScope(("example/demo",)))
        with self.assertRaises(GitHubDenied):
            self.request()
        self.assertEqual(self.brain.store.list_approvals("demo-proj"), [])

    def test_an_approval_cannot_move_to_another_base_branch(self):
        with self.assertRaises(ValueError):
            self.request(base="release")

    def test_a_delivery_without_a_patch_is_refused(self):
        with self.assertRaises(ValueError):
            self.request(patch="")

    def test_a_failed_pull_request_says_what_was_pushed(self):
        from implementations.brain.github import GitHubTransportError

        request = self.request()
        self.approve(request)

        def boom(method, url, body, headers, timeout):
            raise GitHubTransportError("network down")

        self.brain.github.transport = boom
        with self.assertRaises(WorkspaceError) as caught:
            self.brain.run_delivery("demo-proj", request["approval_id"])
        message = str(caught.exception)
        self.assertIn("osiris/demo/t1", message)
        self.assertIn("was pushed", message)

    def test_the_push_token_is_never_written_to_the_audit_chain(self):
        request = self.request()
        self.approve(request)
        result = self.brain.run_delivery("demo-proj", request["approval_id"])
        events = json.dumps([dict(row) for row in
                             self.brain.store.audit_events("demo-proj")])
        self.assertNotIn("ghp_test", events)
        self.assertIn("domain_delivered", events)
        self.assertEqual(result["push"]["branch"], "osiris/demo/t1")


class DeliveryApiTestCase(unittest.TestCase):
    """Delivery over HTTP: request, approve, run, refused the second time."""

    HEADERS = {"Authorization": "Bearer test-token"}

    def setUp(self):
        try:
            from fastapi.testclient import TestClient
        except ImportError:  # pragma: no cover - stdlib-only hosts
            self.skipTest("fastapi is not installed")
        from implementations.brain import server
        from implementations.brain.github import GitHubClient, GitHubScope
        from implementations.brain.tests import support

        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.repo = make_repo(self.root)
        self.bare = self.root / "origin.git"
        git("clone", "--quiet", "--bare", str(self.repo), str(self.bare),
            cwd=self.root)
        self.brain = support.make_brain(self.root / "brain.db")
        self.calls = []

        def transport(method, url, body, headers, timeout):
            self.calls.append({"method": method, "url": url,
                               "body": json.loads(body) if body else None})
            return 201, json.dumps({"html_url": "https://example.invalid/pull/1"}).encode()

        self.brain.github = GitHubClient(transport=transport,
                                         token_provider=lambda: "ghp_api")
        self.brain.github.grant("demo-proj", GitHubScope(("example/demo",), write=True))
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

    def body(self, **overrides):
        payload = {"project_id": "demo-proj", "domain": "demo", "task_id": "t1",
                   "purpose": "ship the value", "title": "Set the value to 9",
                   "source": str(self.repo), "push_remote": str(self.bare),
                   "patch": ("--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n"
                             "-VALUE = 1\n+VALUE = 9\n"),
                   "message": "value 9", "body": "Why: because."}
        payload.update(overrides)
        return payload

    def test_request_approve_then_deliver(self):
        requested = self.client.post("/delivery/request", json=self.body(),
                                     headers=self.HEADERS)
        self.assertEqual(requested.status_code, 200, requested.text)
        approval_id = requested.json()["approval_id"]

        denied = self.client.post("/delivery/run", headers=self.HEADERS,
                                  json={"project_id": "demo-proj",
                                        "approval_id": approval_id})
        self.assertEqual(denied.status_code, 403, denied.text)
        self.assertEqual(self.calls, [])

        self.brain.store.decide_approval("demo-proj", approval_id, True,
                                         decided_by="operator", note="ok")
        delivered = self.client.post("/delivery/run", headers=self.HEADERS,
                                     json={"project_id": "demo-proj",
                                           "approval_id": approval_id})
        self.assertEqual(delivered.status_code, 200, delivered.text)
        body = delivered.json()
        self.assertEqual(body["push"]["branch"], "osiris/demo/t1")
        self.assertEqual(body["pull_request"]["url"], "https://example.invalid/pull/1")
        self.assertEqual(self.calls[0]["body"]["head"], "osiris/demo/t1")

        self.assertEqual(body["merge"], "human")
        self.assertIn("ci", body)

        replayed = self.client.post("/delivery/run", headers=self.HEADERS,
                                    json={"project_id": "demo-proj",
                                          "approval_id": approval_id})
        self.assertEqual(replayed.status_code, 403, replayed.text)
        self.assertEqual(len([call for call in self.calls
                              if call["method"] == "POST"]), 1)

    def test_a_delivery_without_write_scope_is_a_403(self):
        from implementations.brain.github import GitHubScope

        self.brain.github.grant("demo-proj", GitHubScope(("other/repo",), write=True))
        response = self.client.post("/delivery/request", json=self.body(),
                                    headers=self.HEADERS)
        self.assertEqual(response.status_code, 403, response.text)

    def test_a_patch_too_large_for_approval_is_a_422(self):
        response = self.client.post("/delivery/request",
                                    json=self.body(patch="+" * 300_000),
                                    headers=self.HEADERS)
        self.assertIn(response.status_code, (400, 422), response.text)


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

    def test_deliver_refuses_a_project_without_a_github_scope(self):
        patch_file = self.root / "ok.diff"
        patch_file.write_text("--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n"
                              "-VALUE = 1\n+VALUE = 2\n", encoding="utf-8")
        self.run_cli("ecosystem", "--register", str(self.manifest))
        code, _, err = self.run_cli(
            "deliver", "--domain", "demo", "--task", "d1",
            "--source", str(self.repo), "--patch", str(patch_file),
            "--message", "value 2", "--title", "Set the value", "--request-only")
        self.assertEqual(code, 2)
        self.assertIn("no GitHub scope", err)

    def test_deliver_requests_an_approval_bound_to_the_change(self):
        patch_file = self.root / "ok.diff"
        patch_file.write_text("--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n"
                              "-VALUE = 1\n+VALUE = 2\n", encoding="utf-8")
        self.run_cli("ecosystem", "--register", str(self.manifest))
        self.run_cli("deliver", "--domain", "demo", "--task", "d1",
                     "--source", str(self.repo), "--patch", str(patch_file),
                     "--message", "value 2", "--title", "Set the value",
                     "--request-only")  # creates the project
        code, _, err = self.run_cli("github", "--project", "domain-demo", "--grant",
                                    "--repos", "example/demo", "--write")
        self.assertEqual(code, 0, err)
        code, request, err = self.run_cli(
            "deliver", "--domain", "demo", "--task", "d1",
            "--source", str(self.repo), "--patch", str(patch_file),
            "--message", "value 2", "--title", "Set the value",
            "--body", "Why: the value.", "--request-only")
        self.assertEqual(code, 0, err)
        payload = request["details"]["payload"]
        self.assertEqual(payload["head"], "osiris/demo/d1")
        self.assertEqual(payload["base"], "main")
        self.assertEqual(payload["title"], "Set the value")
        self.assertFalse(payload["keep"])
        self.assertTrue(payload["run_tests"])
        code, approved, err = self.run_cli("approve", "domain-demo",
                                           request["approval_id"])
        self.assertEqual(code, 0, err)
        self.assertEqual(approved["status"], "approved")

    def test_deliver_without_a_title_is_refused(self):
        patch_file = self.root / "ok.diff"
        patch_file.write_text("--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n"
                              "-VALUE = 1\n+VALUE = 2\n", encoding="utf-8")
        self.run_cli("ecosystem", "--register", str(self.manifest))
        with self.assertRaises(SystemExit):
            self.run_cli("deliver", "--domain", "demo", "--task", "d1",
                         "--source", str(self.repo), "--patch", str(patch_file),
                         "--message", "value 2")

    def test_a_domain_error_is_a_clean_cli_failure(self):
        self.run_cli("ecosystem", "--register", str(self.manifest))
        code, _, err = self.run_cli("workspace", "--domain", "unknown", "--task", "t1",
                                    "--source", str(self.repo))
        self.assertEqual(code, 2)
        self.assertIn("error:", err)


if __name__ == "__main__":
    unittest.main()
