"""Approval-gated GitHub access for the Brain.

The connector never talks to the network on its own: every call goes through an
injectable ``Transport`` (default: ``urllib``). That keeps the whole suite offline
and lets the operator substitute a fake in tests.

Rules enforced here, not by the caller:

* a project may only touch repositories listed in its scope (``*`` is explicit);
* only declared operations are allowed, and each one is marked read or write;
* writes are never executed by this module without an approval that was bound to
  the exact operation, repository and payload;
* the token is read from the environment per call, never stored, and every value
  returned to the caller is redacted.
"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence, Iterator

from .guard import redact_mapping

DEFAULT_BASE_URL = "https://api.github.com"
MAX_BODY_BYTES = 200_000
_REPO_PART = ("-", "_", ".")


class GitHubError(ValueError):
    """The request violates the connector contract."""


class GitHubDenied(GitHubError, PermissionError):
    """The project is not allowed to perform this operation."""


class GitHubTransportError(RuntimeError):
    """The remote call failed; the message never contains the token."""


@dataclass(frozen=True)
class GitHubOperation:
    name: str
    method: str
    path: str
    write: bool
    description: str


OPERATIONS: dict[str, GitHubOperation] = {
    operation.name: operation for operation in (
        GitHubOperation("list_issues", "GET", "/repos/{repo}/issues", False,
                        "Read the issue list of a repository"),
        GitHubOperation("get_issue", "GET", "/repos/{repo}/issues/{number}", False,
                        "Read one issue"),
        GitHubOperation("list_pull_requests", "GET", "/repos/{repo}/pulls", False,
                        "Read the pull request list of a repository"),
        GitHubOperation("get_pull_request", "GET", "/repos/{repo}/pulls/{number}",
                        False, "Read one pull request"),
        GitHubOperation("list_commits", "GET", "/repos/{repo}/commits", False,
                        "Read recent commits"),
        GitHubOperation("list_check_runs", "GET",
                        "/repos/{repo}/commits/{ref}/check-runs", False,
                        "Read the CI check runs of one commit"),
        GitHubOperation("get_commit_status", "GET",
                        "/repos/{repo}/commits/{ref}/status", False,
                        "Read the combined CI status of one commit"),
        GitHubOperation("comment_issue", "POST",
                        "/repos/{repo}/issues/{number}/comments", True,
                        "Comment on an issue or pull request"),
        GitHubOperation("create_pull_request", "POST", "/repos/{repo}/pulls", True,
                        "Open a pull request"),
        GitHubOperation("update_issue", "PATCH", "/repos/{repo}/issues/{number}",
                        True, "Change issue state, title or labels"),
    )
}

_READ_PARAMETERS = frozenset({"repo", "number", "state", "per_page", "since",
                              "ref", "filter"})
_WRITE_PARAMETERS: dict[str, frozenset[str]] = {
    "comment_issue": frozenset({"repo", "number", "body"}),
    "create_pull_request": frozenset({"repo", "title", "head", "base", "body",
                                      "draft"}),
    "update_issue": frozenset({"repo", "number", "state", "title", "labels",
                               "body"}),
}
_REQUIRED: dict[str, frozenset[str]] = {
    "comment_issue": frozenset({"repo", "number", "body"}),
    "create_pull_request": frozenset({"repo", "title", "head", "base"}),
    "update_issue": frozenset({"repo", "number"}),
    "get_issue": frozenset({"repo", "number"}),
    "get_pull_request": frozenset({"repo", "number"}),
    "list_issues": frozenset({"repo"}),
    "list_pull_requests": frozenset({"repo"}),
    "list_commits": frozenset({"repo"}),
    "list_check_runs": frozenset({"repo", "ref"}),
    "get_commit_status": frozenset({"repo", "ref"}),
}
MAX_PARAMETER_CHARS = 20_000


def _check_repo(repo: str) -> str:
    if not isinstance(repo, str) or repo.count("/") != 1:
        raise GitHubError("repo must look like 'owner/name'")
    owner, name = repo.split("/")
    for part in (owner, name):
        if not part or not part[0].isalnum():
            raise GitHubError("repo parts must start with an alphanumeric character")
        if not all(ch.isalnum() or ch in _REPO_PART for ch in part):
            raise GitHubError(f"invalid repository name: {repo!r}")
    return repo


def _check_parameters(operation: GitHubOperation,
                      params: Mapping[str, Any]) -> dict[str, Any]:
    allowed = (_WRITE_PARAMETERS.get(operation.name, frozenset())
               if operation.write else _READ_PARAMETERS)
    unknown = set(params) - set(allowed)
    if unknown:
        raise GitHubError(
            f"operation {operation.name} does not accept {sorted(unknown)}")
    cleaned: dict[str, Any] = {}
    for key, value in params.items():
        if key == "number":
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise GitHubError("number must be a positive integer")
            cleaned[key] = value
        elif key == "per_page":
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 100:
                raise GitHubError("per_page must be between 1 and 100")
            cleaned[key] = value
        elif key == "draft":
            if not isinstance(value, bool):
                raise GitHubError("draft must be a boolean")
            cleaned[key] = value
        elif key == "labels":
            if (not isinstance(value, Sequence) or isinstance(value, (str, bytes))
                    or not all(isinstance(item, str) and item for item in value)):
                raise GitHubError("labels must be a list of non-empty strings")
            cleaned[key] = list(value)
        else:
            if not isinstance(value, str) or not value.strip():
                raise GitHubError(f"{key} must be a non-empty string")
            if len(value) > MAX_PARAMETER_CHARS:
                raise GitHubError(f"{key} is too long")
            cleaned[key] = value
    missing = sorted(_REQUIRED.get(operation.name, frozenset()) - set(cleaned))
    if missing:
        raise GitHubError(f"{operation.name} requires {missing}")
    return cleaned


def urllib_transport(method: str, url: str, body: bytes | None,
                     headers: Mapping[str, str], timeout: float
                     ) -> tuple[int, bytes]:
    """Default transport: one HTTPS request, no retries, no redirects to http."""
    request = urllib.request.Request(url, data=body, method=method,
                                     headers=dict(headers))
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return int(response.status), response.read(MAX_BODY_BYTES)
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read(MAX_BODY_BYTES)


Transport = Callable[[str, str, "bytes | None", Mapping[str, str], float],
                     "tuple[int, bytes]"]


@dataclass
class GitHubScope:
    """Which repositories a project may reach and whether it may write."""

    repos: tuple[str, ...] = ()
    write: bool = False

    def __post_init__(self) -> None:
        for repo in self.repos:
            if repo != "*":
                _check_repo(repo)
        if not self.repos:
            raise GitHubError("a GitHub scope needs at least one repository")

    def allows(self, repo: str) -> bool:
        return "*" in self.repos or repo in self.repos

    def to_dict(self) -> dict[str, Any]:
        return {"repos": list(self.repos), "write": self.write}


class ScopeStore:
    """Durable project -> repository scope mapping in the Brain database."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self._initialized = False

    def init(self) -> None:
        if self._initialized:
            return
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS brain_github_scopes (
                    project_id TEXT PRIMARY KEY,
                    repos_json TEXT NOT NULL,
                    write_access INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL
                )
                """
            )
        self._initialized = True

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(str(self.db_path), timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def set(self, project_id: str, scope: GitHubScope) -> None:
        self.init()
        with self._connect() as db:
            db.execute(
                "INSERT INTO brain_github_scopes(project_id, repos_json, "
                "write_access, updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(project_id) DO UPDATE SET repos_json=excluded.repos_json, "
                "write_access=excluded.write_access, updated_at=excluded.updated_at",
                (project_id, json.dumps(list(scope.repos)), int(scope.write),
                 time.time()),
            )

    def get(self, project_id: str) -> GitHubScope | None:
        self.init()
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM brain_github_scopes WHERE project_id=?",
                (project_id,)).fetchone()
        if row is None:
            return None
        return GitHubScope(tuple(json.loads(row["repos_json"])),
                           write=bool(row["write_access"]))

    def delete(self, project_id: str) -> bool:
        self.init()
        with self._connect() as db:
            cur = db.execute(
                "DELETE FROM brain_github_scopes WHERE project_id=?", (project_id,))
        return cur.rowcount == 1

    def all(self) -> dict[str, GitHubScope]:
        self.init()
        with self._connect() as db:
            rows = db.execute("SELECT * FROM brain_github_scopes").fetchall()
        return {row["project_id"]: GitHubScope(tuple(json.loads(row["repos_json"])),
                                               write=bool(row["write_access"]))
                for row in rows}


@dataclass
class GitHubClient:
    transport: Transport = urllib_transport
    base_url: str = DEFAULT_BASE_URL
    timeout_sec: float = 10.0
    scopes: dict[str, GitHubScope] = field(default_factory=dict)
    db_path: Path | str | None = None
    token_provider: Callable[[], str] | None = None
    _token_env: str = "GITHUB_TOKEN"

    def __post_init__(self) -> None:
        self._store: ScopeStore | None = (
            ScopeStore(self.db_path) if self.db_path is not None else None)
        if self._store is not None:
            self.scopes = self._store.all()

    def grant(self, project_id: str, scope: GitHubScope) -> dict[str, Any]:
        if not project_id or not project_id.strip():
            raise GitHubError("project_id is required")
        self.scopes[project_id] = scope
        if self._store is not None:
            self._store.set(project_id, scope)
        return {"project_id": project_id, **scope.to_dict()}

    def revoke(self, project_id: str) -> bool:
        removed = self.scopes.pop(project_id, None) is not None
        if self._store is not None:
            removed = self._store.delete(project_id) or removed
        return removed

    def authorize(self, project_id: str, operation: str, repo: str,
                  write: bool | None = None) -> GitHubOperation:
        """Check scope and operation before anything is requested or approved."""
        spec = OPERATIONS.get(operation)
        if spec is None:
            raise GitHubError(f"unsupported operation {operation!r}; "
                              f"allowed: {sorted(OPERATIONS)}")
        scope = self.scopes.get(project_id)
        if scope is None:
            raise GitHubDenied(f"project {project_id!r} has no GitHub scope")
        repo = _check_repo(repo)
        if not scope.allows(repo):
            raise GitHubDenied(f"project {project_id!r} may not touch {repo!r}")
        if spec.write and not scope.write:
            raise GitHubDenied(f"project {project_id!r} has read-only GitHub scope")
        if write is not None and bool(write) != spec.write:
            raise GitHubError(f"operation {operation} is "
                              f"{'write' if spec.write else 'read'}")
        return spec

    def build_request(self, operation: str, params: Mapping[str, Any]
                      ) -> tuple[GitHubOperation, str, dict[str, Any]]:
        spec = OPERATIONS.get(operation)
        if spec is None:
            raise GitHubError(f"unsupported operation {operation!r}")
        cleaned = _check_parameters(spec, dict(params))
        placeholders = {key: cleaned[key] for key in ("repo", "number", "ref")
                        if key in cleaned}
        path = spec.path.format(**placeholders)
        payload = {k: v for k, v in cleaned.items()
                   if k not in ("repo", "number", "ref")}
        if not spec.write:
            query = "&".join(f"{k}={v}" for k, v in sorted(payload.items())
                             if isinstance(v, (str, int)))
            if query:
                path = f"{path}?{query}"
            payload = {}
        return spec, path, payload

    def token(self) -> str:
        if self.token_provider is not None:
            token = str(self.token_provider() or "").strip()
        else:
            token = os.environ.get(self._token_env, "").strip()
        if not token:
            raise GitHubTransportError(
                f"{self._token_env} is not set; refusing to call GitHub")
        return token

    def call(self, project_id: str, operation: str, repo: str,
             params: Mapping[str, Any]) -> dict[str, Any]:
        """Authorise and perform one call. Writes must already be approved."""
        spec = self.authorize(project_id, operation, repo)
        _spec, path, payload = self.build_request(operation, {**params, "repo": repo})
        token = self.token()
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "osiris-brain",
        }
        body = json.dumps(payload).encode("utf-8") if spec.write else None
        if body is not None:
            headers["Content-Type"] = "application/json"
        url = f"{self.base_url.rstrip('/')}{path}"
        try:
            status, raw = self.transport(spec.method, url, body, headers,
                                         self.timeout_sec)
        except GitHubTransportError:
            raise
        except Exception as exc:  # transport failures must not leak the token
            raise GitHubTransportError(
                f"{spec.method} {path} failed: {type(exc).__name__}") from None
        text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
        try:
            data: Any = json.loads(text) if text.strip() else {}
        except json.JSONDecodeError:
            data = {"raw": text[:MAX_BODY_BYTES]}
        return redact_mapping({
            "operation": operation,
            "repo": repo,
            "method": spec.method,
            "path": path,
            "status": status,
            "ok": 200 <= status < 300,
            "data": data if isinstance(data, (dict, list)) else {"value": data},
        })
