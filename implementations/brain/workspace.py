"""Bounded workspaces: do domain work on an isolated checkout, then show evidence.

The Brain never edits a domain in place. A task gets its own clone, its own
feature branch, its own sandboxed test run, and an evidence record that names the
domain, the branch, the commits and what the tests actually did. Everything the
domain policy refuses at submission time is refused again here, because a
workspace is the last place before bytes touch another project's tree.
"""

from __future__ import annotations

import hashlib
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from .ecosystem import ProjectManifest
from .sandbox import CommandSandbox

BRANCH_PREFIX = "osiris/"
ALLOWED_REMOTE_SCHEMES = ("https://",)
# A gated run stores its patch in the approval record, so it is capped lower
# than a local CLI patch: an approval is not the place for a megabyte diff.
MAX_APPROVED_PATCH_BYTES = 256 * 1024
_MAX_PATCH_BYTES = 4 * 1024 * 1024
_MAX_CHANGED_FILES = 500
_SAFE_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_GIT_TIMEOUT_SEC = 120.0
#: Environment variable a delivery may read a push token from. Never a manifest.
PUSH_TOKEN_ENV = "OSIRIS_WORKSPACE_PUSH_TOKEN"


class WorkspaceError(RuntimeError):
    """The workspace refused an action the domain policy does not allow."""


@dataclass(frozen=True)
class TestRun:
    argv: tuple[str, ...]
    exit_code: int | None
    ok: bool
    timed_out: bool
    truncated: bool
    duration_sec: float
    stdout_sha256: str
    stderr_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "argv": list(self.argv),
            "exit_code": self.exit_code,
            "ok": self.ok,
            "timed_out": self.timed_out,
            "truncated": self.truncated,
            "duration_sec": round(self.duration_sec, 3),
            "stdout_sha256": self.stdout_sha256,
            "stderr_sha256": self.stderr_sha256,
        }


def _scrub_url(url: str) -> str:
    """A URL safe to print: no userinfo, no query."""
    if "://" not in url:
        return url
    scheme, rest = url.split("://", 1)
    host, _, path = rest.partition("/")
    host = host.rsplit("@", 1)[-1]
    return f"{scheme}://{host}/{path}".rstrip("/")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def branch_name(domain: str, task_id: str,
                prefix: str = BRANCH_PREFIX) -> str:
    """The only branch shape a workspace will ever create."""
    for part, label in ((domain, "domain"), (task_id, "task_id")):
        if not isinstance(part, str) or not _SAFE_ID.match(part):
            raise WorkspaceError(
                f"{label} must match {_SAFE_ID.pattern}, got {part!r}")
    return f"{prefix}{domain}/{task_id}"


class DomainWorkspace:
    """A checkout of one domain on one feature branch."""

    def __init__(self, manifest: ProjectManifest, checkout: Path, *, branch: str,
                 base_commit: str, sandbox: CommandSandbox, git: str = "git",
                 allow_remote: bool = False, created_at: float | None = None) -> None:
        self.manifest = manifest
        self.checkout = Path(checkout).resolve()
        self.branch = branch
        self.base_commit = base_commit
        self.sandbox = sandbox
        self.git = git
        self.allow_remote = allow_remote
        self.created_at = time.time() if created_at is None else float(created_at)

    # ------------------------------------------------------------- creation
    @classmethod
    def prepare(cls, manifest: ProjectManifest, root: Path, task_id: str, *,
                source: Path | str | None = None,
                branch_prefix: str = BRANCH_PREFIX,
                sandbox: CommandSandbox | None = None,
                git: str = "git", allow_remote: bool = False,
                timeout_sec: float | None = None) -> "DomainWorkspace":
        if not manifest.writable:
            raise WorkspaceError(
                f"{manifest.domain}: permission profile "
                f"{manifest.permission_profile!r} does not allow a writable workspace")
        branch = branch_name(manifest.domain, task_id, branch_prefix)
        if branch == manifest.default_branch:
            raise WorkspaceError(
                f"{manifest.domain}: refusing to work on the protected default branch")

        root = Path(root).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        checkout = root / f"{manifest.domain}-{task_id}-{int(time.time() * 1000)}"
        if checkout.exists():  # pragma: no cover - the timestamp makes it unique
            raise WorkspaceError(f"workspace {checkout} already exists")

        origin = cls._resolve_origin(manifest, source, allow_remote)
        sandbox = sandbox or CommandSandbox(
            root, allowlist=manifest.test_command_executables() or ("python", "python3"),
            timeout_sec=timeout_sec or 60.0)
        workspace = cls(manifest, checkout, branch=branch, base_commit="",
                        sandbox=sandbox, git=git, allow_remote=allow_remote)

        workspace._git("clone", "--quiet", "--no-hardlinks", origin, str(checkout),
                       cwd=root)
        base = workspace._git("rev-parse", "HEAD").strip()
        workspace._git("checkout", "--quiet", "-b", branch)
        current = workspace._git("rev-parse", "--abbrev-ref", "HEAD").strip()
        if current != branch:
            raise WorkspaceError(
                f"{manifest.domain}: expected branch {branch!r}, got {current!r}")
        if current == manifest.default_branch:
            raise WorkspaceError(
                f"{manifest.domain}: workspace landed on the protected default branch")
        return cls(manifest, checkout, branch=branch, base_commit=base,
                   sandbox=sandbox, git=git, allow_remote=allow_remote)

    @staticmethod
    def _resolve_origin(manifest: ProjectManifest, source: Path | str | None,
                        allow_remote: bool) -> str:
        if source is not None:
            path = Path(source).expanduser()
            if not path.is_dir():
                raise WorkspaceError(f"source checkout {path} is not a directory")
            return str(path.resolve())
        if not allow_remote:
            raise WorkspaceError(
                f"{manifest.domain}: a local checkout is required; set "
                "OSIRIS_WORKSPACE_ALLOW_REMOTE=1 to clone "
                f"{manifest.repository}")
        if not manifest.repository.startswith(ALLOWED_REMOTE_SCHEMES):
            raise WorkspaceError(
                f"{manifest.domain}: refusing to clone {manifest.repository!r}; "
                f"only {ALLOWED_REMOTE_SCHEMES} remotes are allowed")
        return manifest.repository

    # ----------------------------------------------------------------- git
    def _env(self) -> dict[str, str]:
        env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_ASKPASS": "/bin/true",
            "HOME": str(self.checkout.parent),
            "LC_ALL": "C",
        }
        return env

    def _git(self, *args: str, cwd: Path | None = None,
             env: dict[str, str] | None = None) -> str:
        argv = [self.git, "-c", "core.hooksPath=/dev/null", *args]
        try:
            done = subprocess.run(
                argv, cwd=str(cwd or self.checkout), env=env or self._env(),
                stdin=subprocess.DEVNULL, capture_output=True,
                timeout=_GIT_TIMEOUT_SEC, check=False)
        except FileNotFoundError as exc:  # pragma: no cover - git is present in CI
            raise WorkspaceError(f"git is not available: {self.git}") from exc
        except subprocess.TimeoutExpired as exc:
            raise WorkspaceError(f"git {args[0]} timed out") from exc
        if done.returncode != 0:
            detail = done.stderr.decode("utf-8", errors="replace").strip()
            raise WorkspaceError(f"git {args[0]} failed: {detail[:400]}")
        return done.stdout.decode("utf-8", errors="replace")

    def working_paths(self) -> list[str]:
        """Paths that differ from HEAD but are not committed yet."""
        tracked = self._git("diff", "--name-only", "HEAD").splitlines()
        untracked = self._git("ls-files", "--others", "--exclude-standard").splitlines()
        return sorted({p.strip() for p in tracked + untracked if p.strip()})

    def changed_paths(self) -> list[str]:
        """Everything this workspace changed: committed on the branch or not."""
        paths = set(self.working_paths())
        if self.base_commit:
            committed = self._git("diff", "--name-only", self.base_commit, "HEAD")
            paths.update(line.strip() for line in committed.splitlines() if line.strip())
        return sorted(paths)

    def head_commit(self) -> str:
        return self._git("rev-parse", "HEAD").strip()

    # --------------------------------------------------------------- edits
    def apply_patch(self, patch: str) -> dict[str, Any]:
        """Apply a unified diff, then prove it stayed inside the domain policy."""
        if not isinstance(patch, str) or not patch.strip():
            raise WorkspaceError("patch must be a non-empty string")
        raw = patch.encode("utf-8")
        if len(raw) > _MAX_PATCH_BYTES:
            raise WorkspaceError(f"patch is larger than {_MAX_PATCH_BYTES} bytes")
        handle, name = tempfile.mkstemp(prefix="patch-", suffix=".diff",
                                       dir=str(self.checkout.parent))
        patch_file = Path(name)
        with os.fdopen(handle, "wb") as stream:
            stream.write(raw)
        try:
            self._git("apply", "--check", "--whitespace=nowarn", str(patch_file))
            self._git("apply", "--whitespace=nowarn", str(patch_file))
        finally:
            patch_file.unlink(missing_ok=True)

        changed = self.working_paths()
        refused = [path for path in changed if not self.manifest.path_allowed(path)]
        if refused:
            self.revert()
            raise WorkspaceError(
                f"{self.manifest.domain}: patch touches paths outside "
                f"{list(self.manifest.policy.allowed_paths)}: {refused[:10]}")
        if len(changed) > _MAX_CHANGED_FILES:
            self.revert()
            raise WorkspaceError(
                f"patch changes {len(changed)} files, more than {_MAX_CHANGED_FILES}")
        return {"changed_paths": changed, "head_commit": self.head_commit()}

    def commit(self, message: str) -> str:
        if not isinstance(message, str) or not message.strip():
            raise WorkspaceError("commit message must be a non-empty string")
        if self.working_paths():
            self._git("add", "--all")
            self._git("-c", f"user.name={self.manifest.owner}",
                      "-c", "user.email=osiris@localhost",
                      "commit", "--quiet", "--no-verify", "-m", message.strip())
        return self.head_commit()

    def revert(self) -> None:
        self._git("reset", "--quiet", "--hard", "HEAD")
        self._git("clean", "-fdq")

    # --------------------------------------------------------------- tests
    def run_tests(self, timeout_sec: float | None = None) -> list[TestRun]:
        results: list[TestRun] = []
        for command in self.manifest.test_commands:
            try:
                argv = shlex.split(command)
            except ValueError as exc:
                raise WorkspaceError(
                    f"{self.manifest.domain}: cannot parse test command {command!r}: {exc}")
            if not argv:
                continue
            # No shell: shlex splitting means '&&', '|' or '>' are ordinary words
            # and the sandbox allowlist decides whether argv[0] may run at all.
            ran = self.sandbox.run_in(argv, self.checkout, timeout_sec=timeout_sec)
            results.append(TestRun(
                argv=tuple(ran.argv), exit_code=ran.exit_code, ok=ran.ok,
                timed_out=ran.timed_out, truncated=ran.truncated,
                duration_sec=ran.duration_sec,
                stdout_sha256=_sha(ran.stdout), stderr_sha256=_sha(ran.stderr)))
        return results

    # ------------------------------------------------------------ evidence
    def evidence(self, *, tests: Sequence[TestRun] | None = None,
                 task_id: str | None = None) -> dict[str, Any]:
        """What happened, in a shape a reviewer can check without trusting us.

        `ok` is deliberately conservative: skipping the declared tests does not
        make a change good, so an unverified change is reported as not ok.
        """
        runs = list(tests if tests is not None else [])
        changed = self.changed_paths()
        refused = [path for path in changed if not self.manifest.path_allowed(path)]
        tests_ok = all(run.ok for run in runs) if runs else None
        verified = bool(runs) or not self.manifest.test_commands
        return {
            "contract_version": self.manifest.contract_version,
            "domain": self.manifest.domain,
            "repository": self.manifest.repository,
            "task_id": task_id,
            "branch": self.branch,
            "default_branch": self.manifest.default_branch,
            "base_commit": self.base_commit,
            "head_commit": self.head_commit(),
            "changed_paths": changed,
            "paths_outside_policy": refused,
            "tests": [run.to_dict() for run in runs],
            "tests_declared": len(self.manifest.test_commands),
            "tests_ok": tests_ok,
            "verified": verified,
            "ok": not refused and verified and tests_ok is not False,
            "generated_at": self.created_at,
        }

    # ------------------------------------------------------------- delivery
    def push(self, *, remote: str | None = None, token: str | None = None) -> dict[str, Any]:
        """Push exactly this branch to exactly one remote, or refuse.

        Delivery is the one irreversible step, so it is narrow on purpose: the
        refspec names this branch and nothing else, there is no force flag, no
        tags and no other refs, and the result is verified by asking the remote
        which commit it now has. The token never reaches argv or a log line: it
        travels in the environment to a throwaway askpass helper, and every
        string returned from here is scrubbed.
        """
        if self.head_commit() == self.base_commit:
            raise WorkspaceError(
                f"{self.manifest.domain}: nothing to push, the branch has no commit")
        if not self.changed_paths():
            raise WorkspaceError(
                f"{self.manifest.domain}: nothing to push, the branch changed no paths")
        current = self._git("rev-parse", "--abbrev-ref", "HEAD").strip()
        if current != self.branch:
            raise WorkspaceError(
                f"{self.manifest.domain}: refusing to push {current!r}; "
                f"the workspace owns {self.branch!r} only")
        if current == self.manifest.default_branch or not current.startswith(
                BRANCH_PREFIX):
            raise WorkspaceError(
                f"{self.manifest.domain}: refusing to push {current!r}; "
                f"a feature branch starts with {BRANCH_PREFIX!r}")

        url, needs_token = self._push_url(remote)
        if "@" in url.split("://", 1)[-1].split("/", 1)[0]:
            raise WorkspaceError(
                "a push URL must not embed credentials; use " + PUSH_TOKEN_ENV)
        secret = token if token is not None else os.environ.get(PUSH_TOKEN_ENV, "")
        secret = secret.strip()
        if needs_token and not secret:
            raise WorkspaceError(
                f"{self.manifest.domain}: {PUSH_TOKEN_ENV} is not set; "
                "an https push needs a token")

        askpass = None
        env = self._env()
        if secret:
            askpass = self.checkout.parent / f"askpass-{uuid.uuid4().hex[:12]}.sh"
            askpass.write_text(
                "#!/bin/sh\n"
                'case "$1" in\n'
                '  Username*) printf %s x-access-token ;;\n'
                '  *) printf %s "$OSIRIS_PUSH_SECRET" ;;\n'
                "esac\n", encoding="utf-8")
            askpass.chmod(0o700)
            env["GIT_ASKPASS"] = str(askpass)
            env["OSIRIS_PUSH_SECRET"] = secret
        refspec = f"refs/heads/{self.branch}:refs/heads/{self.branch}"
        try:
            output = self._git("push", "--porcelain", "--no-verify", url, refspec,
                               env=env)
        except WorkspaceError as exc:
            raise WorkspaceError(self._scrub(str(exc), secret)) from None
        finally:
            if askpass is not None:
                askpass.unlink(missing_ok=True)

        remote_head = self._scalar("ls-remote", "--heads", url,
                                   f"refs/heads/{self.branch}")
        head = self.head_commit()
        if remote_head != head:
            raise WorkspaceError(
                f"{self.manifest.domain}: the remote branch {self.branch!r} is "
                f"{remote_head or 'missing'}, expected {head}")
        return {
            "remote": _scrub_url(url),
            "branch": self.branch,
            "head_commit": head,
            "base_commit": self.base_commit,
            "verified": True,
            "output": self._scrub(output.strip()[:500], secret),
        }

    def _push_url(self, remote: str | None) -> tuple[str, bool]:
        """Where a push may go, and whether that needs a token."""
        if remote is None:
            url = self.manifest.repository
            if not url.startswith(ALLOWED_REMOTE_SCHEMES):
                raise WorkspaceError(
                    f"{self.manifest.domain}: refusing to push to {url!r}; "
                    f"only {ALLOWED_REMOTE_SCHEMES} remotes are allowed")
            return url, True
        candidate = str(remote)
        if candidate.startswith(ALLOWED_REMOTE_SCHEMES):
            return candidate, True
        if candidate.startswith("file://"):
            candidate = candidate[len("file://"):]
        path = Path(candidate).expanduser()
        if not path.is_absolute() or not path.exists():
            raise WorkspaceError(
                "an explicit push target must be an https URL or an existing "
                "absolute path")
        return str(path.resolve()), False

    def _scalar(self, *args: str, env: dict[str, str] | None = None) -> str:
        """The first field of the first output line, e.g. a sha from ls-remote."""
        line = self._git(*args, env=env).strip().split("\n")[0].strip()
        return line.split()[0] if line.split() else ""

    @staticmethod
    def _scrub(text: str, secret: str) -> str:
        return text.replace(secret, "***") if secret else text

    def cleanup(self) -> dict[str, Any]:
        removed = self.checkout.exists()
        shutil.rmtree(self.checkout, ignore_errors=True)
        return {"removed": removed, "path": str(self.checkout)}
