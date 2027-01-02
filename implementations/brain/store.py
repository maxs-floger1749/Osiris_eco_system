"""Durable project/task state, atomic work queue, and hash-linked audit log.

Every task belongs to exactly one project and every read or write requires the
project id, so a caller cannot observe or mutate another project's work. Task
claims, lease renewals, completions, and approval consumption happen inside a
single ``BEGIN IMMEDIATE`` transaction: either the whole transition is durable
or nothing changes.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

MAX_GRAPH_NODES = 50
MAX_CONTEXT_BYTES = 16_384

TASK_STATUSES = ("queued", "in_progress", "completed", "failed", "blocked", "cancelled")
TERMINAL_STATUSES = frozenset({"completed", "failed", "blocked", "cancelled"})
APPROVAL_STATUSES = ("pending", "approved", "rejected", "expired", "consumed")

_MAX_ID_LEN = 128


def _kind_filter(kinds: Iterable[str] | None) -> frozenset[str] | None:
    """Normalise an approved-kind list; ``None`` or empty means every kind."""
    if kinds is None:
        return None
    cleaned = {str(kind).strip() for kind in kinds if str(kind).strip()}
    return frozenset(cleaned) or None


def _require_id(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    if len(value) > _MAX_ID_LEN:
        raise ValueError(f"{name} exceeds {_MAX_ID_LEN} characters")
    if any(ch in value for ch in "\x00\n\r"):
        raise ValueError(f"{name} contains control characters")
    return value


def _normalize_key(value: Any) -> str | None:
    if value is None:
        return None
    key = str(value).strip()
    if not key:
        raise ValueError("idempotency_key must not be blank")
    if len(key) > 128:
        raise ValueError("idempotency_key must be at most 128 characters")
    if any(char in key for char in "\n\r\x00"):
        raise ValueError("idempotency_key must not contain control characters")
    return key


def _canonical_json(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def scope_hash(action: str, details: Any) -> str:
    """Stable digest of an approval scope (action plus exact details)."""
    return hashlib.sha256(
        f"{action}\x00{_canonical_json(details)}".encode("utf-8")
    ).hexdigest()


def approval_scope(approval_action: str, kind: str, title: str,
                   payload: Any | None = None) -> dict[str, Any]:
    """Canonical scope object bound to one gated task execution."""
    return {
        "action": approval_action,
        "task_kind": kind,
        "title": title,
        "payload": payload or {},
    }


class StoreError(RuntimeError):
    """Base class for durable-state failures."""


class ProjectMismatch(PermissionError):
    """A caller tried to reach a task or approval owned by another project."""


class DuplicateTask(ValueError):
    """An idempotency key was reused; carries the original task id."""

    def __init__(self, task_id: str) -> None:
        super().__init__(f"task already exists for this idempotency key: {task_id}")
        self.task_id = task_id


class ProjectNotFound(KeyError):
    """No project with that id exists."""


class TaskNotFound(KeyError):
    """No task with that id exists inside the requested project."""


class LeaseError(PermissionError):
    """The caller does not hold a live lease with the current fencing token."""


class ApprovalRequired(PermissionError):
    """The task is gated and no approved, in-scope approval is available."""


_LOCK_MARKERS = ("database is locked", "database table is locked",
                 "database schema is locked")


def is_lock_error(exc: BaseException) -> bool:
    """True when another writer held the database past our busy timeout."""
    return (isinstance(exc, sqlite3.OperationalError)
            and any(marker in str(exc).lower() for marker in _LOCK_MARKERS))


def wait_out_lock(function, *args, attempts: int = 5, **kwargs):
    """Call a store operation, waiting out bounded write-lock contention."""
    if not 0 <= int(attempts) <= 100:
        raise ValueError("attempts must be between 0 and 100")
    tried = 0
    while True:
        try:
            return function(*args, **kwargs)
        except Exception as exc:
            if not is_lock_error(exc) or tried >= int(attempts):
                raise
            tried += 1
            time.sleep(min(0.5, 0.05 * tried))


#: Tables retention may read or delete. Anything else is a programming error.
RETENTION_TABLES = frozenset({
    "brain_simulation_runs", "brain_scenario_runs", "brain_usage",
    "brain_events", "brain_tasks", "brain_notebooks", "brain_approvals",
    "brain_approval_votes", "brain_task_leases", "brain_context",
})


def _retention_target(table: str, column: str) -> tuple[str, str]:
    if table not in RETENTION_TABLES:
        raise ValueError(f"{table!r} is not a retention table")
    if not column.isidentifier():
        raise ValueError(f"{column!r} is not a column name")
    return table, column


class BrainStore:
    """SQLite-backed queue with leases, retries, dependencies, and audit chain."""

    def __init__(self, db_path: str | Path, *, busy_timeout_ms: int = 30000) -> None:
        if not 0 <= int(busy_timeout_ms) <= 600000:
            raise ValueError("busy_timeout_ms must be between 0 and 600000")
        self.busy_timeout_ms = int(busy_timeout_ms)
        self.db_path = str(db_path)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _adopt_audit_head(self) -> None:
        """Anchor a log that was written before the head table existed.

        The links alone cannot say where the tail was, so adoption trusts the
        event the log ends with. It runs once, on the first open of such a file.
        """
        with self._tx() as db:
            if db.execute("SELECT 1 FROM brain_audit_head WHERE id=1").fetchone():
                return
            last = db.execute(
                "SELECT sequence, event_hash FROM brain_events "
                "ORDER BY sequence DESC LIMIT 1").fetchone()
            if last is None:
                return
            db.execute(
                "INSERT INTO brain_audit_head(id, sequence, event_hash) VALUES(1,?,?)",
                (int(last["sequence"]), last["event_hash"]),
            )

    # ------------------------------------------------------------------ setup
    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.db_path, timeout=self.busy_timeout_ms / 1000,
                             isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute(f"PRAGMA busy_timeout={self.busy_timeout_ms}")
        return db

    def _initialize(self) -> None:
        with self._ro() as db:
            self._migrate_legacy_approvals(db)
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS brain_projects (
                    project_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    created TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS brain_tasks (
                    task_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL CHECK(status IN
                        ('queued','in_progress','completed','failed','blocked','cancelled')),
                    priority INTEGER NOT NULL DEFAULT 0,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 3,
                    available_at REAL NOT NULL DEFAULT 0,
                    approval_id TEXT,
                    approval_action TEXT,
                    idempotency_key TEXT,
                    result_json TEXT,
                    error TEXT,
                    created TEXT NOT NULL,
                    updated TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_brain_tasks_queue
                    ON brain_tasks(project_id, status, available_at);
                CREATE UNIQUE INDEX IF NOT EXISTS idx_brain_tasks_idempotency
                    ON brain_tasks(project_id, idempotency_key)
                    WHERE idempotency_key IS NOT NULL;
                CREATE TABLE IF NOT EXISTS brain_task_deps (
                    task_id TEXT NOT NULL,
                    depends_on TEXT NOT NULL,
                    PRIMARY KEY (task_id, depends_on)
                );
                CREATE TABLE IF NOT EXISTS brain_context (
                    project_id TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    updated TEXT NOT NULL,
                    PRIMARY KEY (project_id, key)
                );
                CREATE TABLE IF NOT EXISTS brain_simulation_runs (
                    run_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    adapter TEXT NOT NULL,
                    adapter_version TEXT NOT NULL,
                    schema_version INTEGER NOT NULL,
                    parameters TEXT NOT NULL,
                    outputs TEXT NOT NULL,
                    assumptions TEXT NOT NULL DEFAULT '[]',
                    limitations TEXT NOT NULL DEFAULT '[]',
                    created TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS brain_scenario_runs (
                    run_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    ok INTEGER NOT NULL,
                    definition TEXT NOT NULL,
                    result TEXT NOT NULL,
                    created TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS brain_notebooks (
                    notebook_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    created TEXT NOT NULL,
                    updated TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS brain_approval_votes (
                    approval_id TEXT NOT NULL,
                    voter TEXT NOT NULL,
                    approved INTEGER NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    created REAL NOT NULL,
                    PRIMARY KEY(approval_id, voter)
                );
                CREATE TABLE IF NOT EXISTS brain_task_leases (
                    task_id TEXT PRIMARY KEY,
                    lease_owner TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    fencing_token INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS brain_approvals (
                    approval_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    scope_hash TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN
                        ('pending','approved','rejected','expired','consumed')),
                    requested_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    decided_at REAL,
                    decided_by TEXT,
                    decision_note TEXT NOT NULL DEFAULT '',
                    requested_by TEXT NOT NULL DEFAULT '',
                    required_approvals INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS brain_runtime (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS brain_audit_head (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    sequence INTEGER NOT NULL,
                    event_hash TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS brain_events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp REAL NOT NULL,
                    project_id TEXT,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE
                );
                CREATE TABLE IF NOT EXISTS brain_usage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL,
                    task_id TEXT,
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL DEFAULT '',
                    tokens INTEGER NOT NULL DEFAULT 0,
                    cost REAL NOT NULL DEFAULT 0,
                    created TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_usage_project ON brain_usage(project_id);
                INSERT OR IGNORE INTO brain_runtime(key, value) VALUES ('paused', '0');
                INSERT OR IGNORE INTO brain_runtime(key, value) VALUES ('next_fencing_token', '0');
                """
            )
            self._ensure_columns(db, "brain_tasks", {
                "approval_id": "TEXT",
                "approval_action": "TEXT",
                "idempotency_key": "TEXT",
            })
            self._ensure_columns(db, "brain_approvals", {
                "requested_by": "TEXT NOT NULL DEFAULT ''",
            })
            db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_brain_tasks_idempotency "
                "ON brain_tasks(project_id, idempotency_key) "
                "WHERE idempotency_key IS NOT NULL"
            )
        self._adopt_audit_head()

    @staticmethod
    def _ensure_columns(db: sqlite3.Connection, table: str,
                        columns: dict[str, str]) -> None:
        existing = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
        for name, definition in columns.items():
            if name not in existing:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")

    @staticmethod
    def _migrate_legacy_approvals(db: sqlite3.Connection) -> None:
        """Rename the pre-gate memory approvals table so both can coexist."""
        row = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='brain_approvals'"
        ).fetchone()
        if row is None:
            return
        columns = {info["name"] for info in db.execute("PRAGMA table_info(brain_approvals)")}
        if "approval_id" in columns:
            return
        db.execute("ALTER TABLE brain_approvals RENAME TO brain_approvals_legacy")

    # -------------------------------------------------------------- retention
    def count_older(self, table: str, column: str, project_id: str,
                    cutoff: str) -> dict[str, Any]:
        """Count rows older than a cutoff; identifiers are checked, never built."""
        table_name, column_name = _retention_target(table, column)
        with self._ro() as db:
            row = db.execute(
                f"SELECT COUNT(*) AS rows, MIN({column_name}) AS oldest,"
                f" MAX({column_name}) AS newest FROM {table_name}"
                f" WHERE project_id=? AND {column_name} < ?",
                (project_id, cutoff)).fetchone()
        return {"rows": int(row["rows"] or 0), "oldest": row["oldest"],
                "newest": row["newest"]}

    def select_older(self, table: str, column: str, project_id: str,
                     cutoff: str, limit: int = 20000) -> list[dict[str, Any]]:
        """Read the rows retention is about to remove, so they can be archived."""
        table_name, column_name = _retention_target(table, column)
        if not 1 <= int(limit) <= 100000:
            raise ValueError("limit must be between 1 and 100000")
        with self._ro() as db:
            rows = db.execute(
                f"SELECT * FROM {table_name} WHERE project_id=?"
                f" AND {column_name} < ? ORDER BY {column_name}"
                f" LIMIT ?", (project_id, cutoff, int(limit))).fetchall()
        return [dict(row) for row in rows]

    def delete_older(self, table: str, column: str, project_id: str,
                     cutoff: str) -> int:
        table_name, column_name = _retention_target(table, column)
        with self._tx() as db:
            cursor = db.execute(
                f"DELETE FROM {table_name} WHERE project_id=?"
                f" AND {column_name} < ?", (project_id, cutoff))
            return cursor.rowcount or 0

    def count_expired_leases(self, project_id: str, now: float) -> int:
        with self._ro() as db:
            row = db.execute(
                "SELECT COUNT(*) AS rows FROM brain_task_leases l"
                " JOIN brain_tasks t ON t.task_id=l.task_id"
                " WHERE t.project_id=? AND l.expires_at < ?",
                (project_id, now)).fetchone()
        return int(row["rows"] or 0)

    def delete_expired_leases(self, project_id: str, now: float) -> int:
        with self._tx() as db:
            cursor = db.execute(
                "DELETE FROM brain_task_leases WHERE expires_at < ? AND"
                " task_id IN (SELECT task_id FROM brain_tasks WHERE project_id=?)",
                (now, project_id))
            return cursor.rowcount or 0

    def count_rows(self, table: str, project_id: str) -> int | None:
        try:
            table_name, _ = _retention_target(table, "created")
        except ValueError:
            return None
        with self._ro() as db:
            try:
                row = db.execute(f"SELECT COUNT(*) AS rows FROM {table_name}"
                                 " WHERE project_id=?", (project_id,)).fetchone()
            except sqlite3.OperationalError:
                return None
        return int(row["rows"] or 0)

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        """Run a write transaction atomically; roll back on any exception."""
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @contextmanager
    def _ro(self) -> Iterator[sqlite3.Connection]:
        db = self._connect()
        try:
            yield db
        finally:
            db.close()

    # --------------------------------------------------------------- projects
    def create_project(self, project_id: str, name: str = "") -> dict[str, Any]:
        project_id = _require_id(project_id, "project_id")
        display = (name or project_id).strip()
        if not display:
            raise ValueError("name must be a non-empty string")
        now = time.time()
        with self._tx() as db:
            db.execute(
                "INSERT OR IGNORE INTO brain_projects(project_id, name, created) VALUES(?,?,?)",
                (project_id, display, _iso(now)),
            )
            self._append_event(db, project_id, "project_created", {"project_id": project_id})
            row = db.execute(
                "SELECT * FROM brain_projects WHERE project_id=?", (project_id,)
            ).fetchone()
        return dict(row)

    def get_project(self, project_id: str) -> dict[str, Any]:
        project_id = _require_id(project_id, "project_id")
        with self._ro() as db:
            row = db.execute(
                "SELECT * FROM brain_projects WHERE project_id=?", (project_id,)
            ).fetchone()
        if row is None:
            raise ProjectNotFound("unknown project")
        return dict(row)

    def list_projects(self) -> list[dict[str, Any]]:
        """Every registered project, oldest first."""
        with self._ro() as db:
            rows = db.execute(
                "SELECT * FROM brain_projects ORDER BY created, project_id").fetchall()
        return [dict(row) for row in rows]

    def _assert_project(self, db: sqlite3.Connection, project_id: str) -> None:
        row = db.execute(
            "SELECT 1 FROM brain_projects WHERE project_id=?", (project_id,)
        ).fetchone()
        if row is None:
            raise ProjectNotFound("unknown project")

    # ------------------------------------------------------------------ tasks
    def add_task(
        self,
        project_id: str,
        task_id: str,
        kind: str,
        title: str,
        payload: dict[str, Any] | None = None,
        depends_on: Sequence[str] = (),
        priority: int = 0,
        max_attempts: int = 3,
        approval_id: str | None = None,
        approval_action: str | None = None,
        status: str = "queued",
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        project_id = _require_id(project_id, "project_id")
        task_id = _require_id(task_id, "task_id")
        kind = _require_id(kind, "kind")
        if not isinstance(title, str) or not title.strip():
            raise ValueError("title must be a non-empty string")
        if status not in TASK_STATUSES:
            raise ValueError("unsupported task status")
        if not 1 <= int(max_attempts) <= 20:
            raise ValueError("max_attempts must be between 1 and 20")
        if payload is None:
            payload = {}
        if not isinstance(payload, dict):
            raise ValueError("payload must be an object")
        if any(str(dep).split(":")[-1] == task_id for dep in depends_on):
            raise ValueError("a task cannot depend on itself")
        if len(set(depends_on)) != len(depends_on):
            raise ValueError("duplicate dependencies are not allowed")
        if (approval_id is None) != (approval_action is None):
            raise ValueError("approval_id and approval_action must be set together")

        key = _normalize_key(idempotency_key)
        now = time.time()
        with self._tx() as db:
            self._assert_project(db, project_id)
            if key is not None:
                existing = db.execute(
                    "SELECT task_id FROM brain_tasks WHERE project_id=? AND idempotency_key=?",
                    (project_id, key),
                ).fetchone()
                if existing is not None:
                    raise DuplicateTask(existing["task_id"])
            resolved = [
                self._resolve_dependency(db, project_id, dep, task_id=task_id)
                for dep in depends_on
            ]
            db.execute(
                "INSERT INTO brain_tasks(task_id, project_id, kind, title, payload_json, "
                "status, priority, attempts, max_attempts, available_at, approval_id, "
                "approval_action, idempotency_key, created, updated) "
                "VALUES(?,?,?,?,?,?,?,0,?,?,?,?,?,?,?)",
                (task_id, project_id, kind, title.strip(), _canonical_json(payload),
                 status, int(priority), int(max_attempts), now, approval_id,
                 approval_action, key, _iso(now), _iso(now)),
            )
            for dep in resolved:
                db.execute(
                    "INSERT INTO brain_task_deps(task_id, depends_on) VALUES(?,?)",
                    (task_id, dep),
                )
            self._assert_acyclic(db, project_id)
            self._append_event(db, project_id, "task_queued", {
                "task_id": task_id, "kind": kind, "depends_on": resolved,
            })
            row = db.execute(
                "SELECT * FROM brain_tasks WHERE task_id=?", (task_id,)
            ).fetchone()
            deps = self._deps_for(db, row["task_id"])
        return _task_row(row, deps)

    def add_task_once(self, project_id: str, task_id: str, kind: str, title: str,
                      **kwargs: Any) -> tuple[dict[str, Any], bool]:
        """Create a task unless its idempotency key already exists.

        Returns ``(task, created)``; the task is the original one when the key
        was seen before, so repeated API calls never duplicate work.
        """
        try:
            return self.add_task(project_id, task_id, kind, title, **kwargs), True
        except DuplicateTask as exc:
            return self.get_task(project_id, exc.task_id), False

    def add_task_graph(self, nodes: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """Queue a multi-project task graph in one transaction, or not at all.

        A node names its project, and a dependency may name another project as
        ``project:task``. Either every node and edge lands, or nothing does, so a
        half-built graph can never strand work behind a dependency that does not
        exist.
        """
        batch = [dict(node) for node in nodes]
        if not batch:
            raise ValueError("a graph needs at least one node")
        if len(batch) > MAX_GRAPH_NODES:
            raise ValueError(f"a graph is limited to {MAX_GRAPH_NODES} nodes")
        with self._tx() as db:
            projects: set[str] = set()
            seen: set[str] = set()
            for node in batch:
                project_id = _require_id(node.get("project"), "project")
                task_id = _require_id(node.get("task_id"), "task_id")
                _require_id(node.get("kind"), "kind")
                if not isinstance(node.get("title"), str) or not node["title"].strip():
                    raise ValueError("title must be a non-empty string")
                if (node.get("approval_id") is None) != (
                        node.get("approval_action") is None):
                    raise ValueError(
                        "approval_id and approval_action must be set together")
                if task_id in seen:
                    raise ValueError(f"duplicate task id {task_id}")
                seen.add(task_id)
                if not self._project_exists(db, project_id):
                    raise ValueError(f"unknown project {project_id}")
                if db.execute("SELECT 1 FROM brain_tasks WHERE task_id=?",
                              (task_id,)).fetchone() is not None:
                    raise ValueError(f"task {task_id} already exists")
                projects.add(project_id)
            edges: list[tuple[str, str]] = []
            for node in batch:
                project_id = str(node["project"])
                task_id = str(node["task_id"])
                resolved: list[str] = []
                for dep in node.get("depends_on") or ():
                    dep_project, sep, dep_task = str(dep).partition(":")
                    if sep:
                        dep_project = _require_id(dep_project, "dependency project")
                        dep_task = _require_id(dep_task, "dependency id")
                        owner = self._task_project(db, dep_task)
                        if owner is not None and owner != dep_project:
                            raise ValueError(
                                f"dependency {dep} names {dep_project}, "
                                f"but the task belongs to {owner}")
                        if owner is None and dep_task not in {
                                str(item["task_id"]) for item in batch}:
                            raise ValueError(f"dependency {dep} does not exist")
                    else:
                        dep_task = _require_id(dep, "dependency id")
                        owner = self._task_project(db, dep_task)
                        if owner is None:
                            if dep_task not in {
                                    str(item["task_id"]) for item in batch
                                    if str(item["project"]) == project_id}:
                                raise ValueError(f"dependency {dep} does not exist")
                        elif owner != project_id:
                            raise ValueError(
                                f"dependency {dep} belongs to {owner}; "
                                f"write {owner}:{dep} to depend on it explicitly")
                    if dep_task == task_id:
                        raise ValueError("a task cannot depend on itself")
                    if dep_task not in resolved:
                        resolved.append(dep_task)
                        edges.append((task_id, dep_task))
                node["_resolved"] = resolved
            self._assert_acyclic_nodes(db, edges)
            now = time.time()
            for node in batch:
                db.execute(
                    "INSERT INTO brain_tasks(task_id, project_id, kind, title, "
                    "payload_json, status, priority, attempts, max_attempts, "
                    "available_at, approval_id, approval_action, idempotency_key, "
                    "created, updated) VALUES(?,?,?,?,?,?,?,0,?,?,?,?,?,?,?)",
                    (node["task_id"], node["project"], node["kind"],
                     node["title"].strip(),
                     _canonical_json(node.get("payload") or {}),
                     node.get("status", "queued"), int(node.get("priority", 0)),
                     int(node.get("max_attempts", 3)), now,
                     node.get("approval_id"), node.get("approval_action"),
                     _normalize_key(node.get("idempotency_key")),
                     _iso(now), _iso(now)))
                for dep in node["_resolved"]:
                    db.execute(
                        "INSERT INTO brain_task_deps(task_id, depends_on) VALUES(?,?)",
                        (node["task_id"], dep))
            for node in batch:
                self._append_event(db, str(node["project"]), "task_queued", {
                    "task_id": node["task_id"], "kind": node["kind"],
                    "depends_on": node["_resolved"],
                    "graph": len(batch),
                })
            stored = []
            for node in batch:
                row = db.execute("SELECT * FROM brain_tasks WHERE task_id=?",
                                 (node["task_id"],)).fetchone()
                stored.append(_task_row(row, self._deps_for(db, node["task_id"])))
        graph_id = hashlib.sha256(
            "|".join(sorted(f"{node['project']}:{node['task_id']}" for node in batch))
            .encode("utf-8")).hexdigest()[:12]
        return {"graph_id": graph_id, "projects": sorted(projects),
                "nodes": len(batch), "tasks": stored}

    def _task_project(self, db: sqlite3.Connection, task_id: str) -> str | None:
        row = db.execute("SELECT project_id FROM brain_tasks WHERE task_id=?",
                         (task_id,)).fetchone()
        return row["project_id"] if row is not None else None

    def _assert_acyclic_nodes(self, db: sqlite3.Connection,
                              edges: Sequence[tuple[str, str]]) -> None:
        """Reject a cycle that the new edges would create, across projects."""
        new_edges: dict[str, list[str]] = {}
        for task_id, dep in edges:
            new_edges.setdefault(task_id, []).append(dep)
        state: dict[str, int] = {}

        def visit(node: str) -> None:
            mark = state.get(node, 0)
            if mark == 1:
                raise ValueError("task dependencies contain a cycle")
            if mark == 2:
                return
            state[node] = 1
            for dep in new_edges.get(node) or self._deps_for(db, node):
                visit(dep)
            state[node] = 2

        for node in new_edges:
            visit(node)

    def graph_snapshot(self, project_ids: Sequence[str] | None = None) -> dict[str, Any]:
        """Every task and edge across the chosen projects, with readiness."""
        with self._ro() as db:
            if project_ids:
                for project_id in project_ids:
                    _require_id(project_id, "project_id")
                    self._assert_project(db, project_id)
            rows = db.execute(
                "SELECT t.*, p.project_id AS owner FROM brain_tasks t "
                "JOIN brain_projects p ON p.project_id=t.project_id "
                "ORDER BY t.rowid").fetchall()
            deps: dict[str, list[tuple[str, str]]] = {}
            for row in db.execute(
                    "SELECT d.task_id AS task_id, d.depends_on AS depends_on, "
                    "t.project_id AS project_id FROM brain_task_deps d "
                    "LEFT JOIN brain_tasks t ON t.task_id=d.depends_on"):
                deps.setdefault(row["task_id"], []).append(
                    (row["depends_on"], row["project_id"] or "?"))
            status_of = {row["task_id"]: row["status"] for row in rows}
        wanted = set(project_ids) if project_ids else None
        tasks = []
        edges = []
        for row in rows:
            project_id = row["project_id"]
            if wanted is not None and project_id not in wanted:
                continue
            depends = deps.get(row["task_id"], [])
            blocked = [f"{dep_project}:{dep}" for dep, dep_project in depends
                       if status_of.get(dep) != "completed"]
            tasks.append({
                "project_id": project_id, "task_id": row["task_id"],
                "kind": row["kind"], "title": row["title"],
                "status": row["status"], "attempts": row["attempts"],
                "depends_on": [f"{dep_project}:{dep}" if dep_project != project_id
                               else dep for dep, dep_project in depends],
                "ready": row["status"] == "queued" and not blocked,
                "blocked_by": blocked,
            })
            edges.extend({"from": f"{project_id}:{row['task_id']}",
                          "to": f"{dep_project}:{dep}" if dep_project != project_id
                          else f"{project_id}:{dep}"}
                         for dep, dep_project in depends)
        counts: dict[str, int] = {}
        for task in tasks:
            counts[task["status"]] = counts.get(task["status"], 0) + 1
        return {
            "projects": sorted({task["project_id"] for task in tasks}),
            "tasks": tasks, "edges": edges, "counts": counts,
            "ready": [f"{t['project_id']}:{t['task_id']}" for t in tasks if t["ready"]],
            "blocked": [f"{t['project_id']}:{t['task_id']}" for t in tasks
                        if t["status"] == "queued" and not t["ready"]],
        }

    def set_context(self, project_id: str, key: str, value: str) -> dict[str, Any]:
        """Store one durable project fact that later tasks can read."""
        project_id = _require_id(project_id, "project_id")
        key = _require_id(key, "key")
        if not isinstance(value, str):
            raise ValueError("value must be a string")
        if len(value.encode("utf-8")) > MAX_CONTEXT_BYTES:
            raise ValueError(f"a context value is limited to {MAX_CONTEXT_BYTES} bytes")
        now = _iso(time.time())
        with self._tx() as db:
            self._assert_project(db, project_id)
            db.execute(
                "INSERT INTO brain_context(project_id, key, value, updated) "
                "VALUES(?,?,?,?) ON CONFLICT(project_id, key) DO UPDATE SET "
                "value=excluded.value, updated=excluded.updated",
                (project_id, key, value, now))
            self._append_event(db, project_id, "context_set", {"key": key})
        return {"project_id": project_id, "key": key, "value": value, "updated": now}

    def get_context(self, project_id: str) -> dict[str, Any]:
        project_id = _require_id(project_id, "project_id")
        with self._ro() as db:
            self._assert_project(db, project_id)
            items = {
                row["key"]: {"value": row["value"], "updated": row["updated"]}
                for row in db.execute(
                    "SELECT key, value, updated FROM brain_context "
                    "WHERE project_id=? ORDER BY key", (project_id,))
            }
        return {"project_id": project_id, "items": items, "count": len(items)}

    def delete_context(self, project_id: str, key: str) -> bool:
        project_id = _require_id(project_id, "project_id")
        key = _require_id(key, "key")
        with self._tx() as db:
            self._assert_project(db, project_id)
            cur = db.execute(
                "DELETE FROM brain_context WHERE project_id=? AND key=?",
                (project_id, key))
            if cur.rowcount:
                self._append_event(db, project_id, "context_deleted", {"key": key})
            return cur.rowcount == 1

    def record_simulation_run(self, project_id: str, *, adapter: str, version: str,
                              schema_version: int, parameters: dict[str, Any],
                              outputs: dict[str, Any],
                              assumptions: Sequence[str] = (),
                              limitations: Sequence[str] = ()) -> dict[str, Any]:
        """Persist one model run so it can be replayed and compared later."""
        project_id = _require_id(project_id, "project_id")
        adapter = _require_id(adapter, "adapter")
        version = _require_id(version, "version")
        payloads = {}
        for label, value in (("parameters", parameters), ("outputs", outputs),
                             ("assumptions", list(assumptions)),
                             ("limitations", list(limitations))):
            try:
                payloads[label] = json.dumps(value, ensure_ascii=False, sort_keys=True)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"simulation {label} must be JSON-serialisable") from exc
        if len(payloads["outputs"].encode("utf-8")) > 256 * 1024:
            raise ValueError("simulation outputs are limited to 256 KiB")
        run_id = "run-" + uuid.uuid4().hex[:12]
        created = _iso(time.time())
        with self._tx() as db:
            self._assert_project(db, project_id)
            db.execute(
                "INSERT INTO brain_simulation_runs(run_id, project_id, adapter,"
                " adapter_version, schema_version, parameters, outputs, assumptions,"
                " limitations, created) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (run_id, project_id, adapter, version, int(schema_version),
                 payloads["parameters"], payloads["outputs"],
                 payloads["assumptions"], payloads["limitations"], created))
            self._append_event(db, project_id, "simulation_run_recorded", {
                "run_id": run_id, "adapter": adapter, "version": version})
        return {"run_id": run_id, "project_id": project_id, "adapter": adapter,
                "version": version, "schema_version": int(schema_version),
                "created": created}

    def _simulation_row(self, row: Any) -> dict[str, Any]:
        item = dict(row)
        for key in ("parameters", "outputs", "assumptions", "limitations"):
            item[key] = json.loads(item[key])
        return item

    def get_simulation_run(self, project_id: str, run_id: str) -> dict[str, Any]:
        project_id = _require_id(project_id, "project_id")
        run_id = _require_id(run_id, "run_id")
        with self._ro() as db:
            self._assert_project(db, project_id)
            row = db.execute(
                "SELECT * FROM brain_simulation_runs WHERE project_id=? AND run_id=?",
                (project_id, run_id)).fetchone()
        if row is None:
            raise KeyError(run_id)
        return self._simulation_row(row)

    def list_simulation_runs(self, project_id: str,
                             limit: int = 50) -> list[dict[str, Any]]:
        project_id = _require_id(project_id, "project_id")
        limit = max(1, min(int(limit), 1000))
        with self._ro() as db:
            self._assert_project(db, project_id)
            rows = db.execute(
                "SELECT * FROM brain_simulation_runs WHERE project_id=?"
                " ORDER BY created DESC, run_id LIMIT ?", (project_id, limit)).fetchall()
        return [self._simulation_row(row) for row in rows]

    def record_scenario_run(self, project_id: str, *, name: str, ok: bool,
                            definition: dict[str, Any],
                            result: dict[str, Any]) -> dict[str, Any]:
        """Persist a scenario run with the definition, so it can be replayed."""
        project_id = _require_id(project_id, "project_id")
        name = _require_id(name, "name")
        try:
            definition_json = json.dumps(definition, ensure_ascii=False, sort_keys=True)
            result_json = json.dumps(result, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError) as exc:
            raise ValueError("a scenario run must be JSON-serialisable") from exc
        if len(result_json.encode("utf-8")) > 512 * 1024:
            raise ValueError("scenario results are limited to 512 KiB")
        run_id = "scn-" + uuid.uuid4().hex[:12]
        created = _iso(time.time())
        with self._tx() as db:
            self._assert_project(db, project_id)
            db.execute(
                "INSERT INTO brain_scenario_runs(run_id, project_id, name, ok,"
                " definition, result, created) VALUES(?,?,?,?,?,?,?)",
                (run_id, project_id, name, 1 if ok else 0, definition_json,
                 result_json, created))
            self._append_event(db, project_id, "scenario_run_recorded", {
                "run_id": run_id, "name": name, "ok": bool(ok)})
        return {"run_id": run_id, "project_id": project_id, "name": name,
                "ok": bool(ok), "created": created}

    def _scenario_row(self, row: Any) -> dict[str, Any]:
        item = dict(row)
        item["ok"] = bool(item["ok"])
        item["definition"] = json.loads(item["definition"])
        item["result"] = json.loads(item["result"])
        return item

    def get_scenario_run(self, project_id: str, run_id: str) -> dict[str, Any]:
        project_id = _require_id(project_id, "project_id")
        run_id = _require_id(run_id, "run_id")
        with self._ro() as db:
            self._assert_project(db, project_id)
            row = db.execute(
                "SELECT * FROM brain_scenario_runs WHERE project_id=? AND run_id=?",
                (project_id, run_id)).fetchone()
        if row is None:
            raise KeyError(run_id)
        return self._scenario_row(row)

    def list_scenario_runs(self, project_id: str,
                           limit: int = 50) -> list[dict[str, Any]]:
        project_id = _require_id(project_id, "project_id")
        limit = max(1, min(int(limit), 1000))
        with self._ro() as db:
            self._assert_project(db, project_id)
            rows = db.execute(
                "SELECT run_id, project_id, name, ok, created FROM brain_scenario_runs"
                " WHERE project_id=? ORDER BY created DESC, run_id LIMIT ?",
                (project_id, limit)).fetchall()
        return [dict(row) | {"ok": bool(row["ok"])} for row in rows]

    def save_notebook(self, project_id: str, notebook_id: str, title: str,
                      body: str, sha256: str) -> dict[str, Any]:
        """Upsert a notebook; the hash of its body is what a re-run is checked against."""
        project_id = _require_id(project_id, "project_id")
        notebook_id = _require_id(notebook_id, "notebook_id")
        now = _iso(time.time())
        with self._tx() as db:
            self._assert_project(db, project_id)
            existing = db.execute(
                "SELECT created FROM brain_notebooks WHERE notebook_id=?",
                (notebook_id,)).fetchone()
            if existing is not None:
                db.execute(
                    "UPDATE brain_notebooks SET title=?, body=?, sha256=?, updated=?"
                    " WHERE notebook_id=? AND project_id=?",
                    (title, body, sha256, now, notebook_id, project_id))
            else:
                db.execute(
                    "INSERT INTO brain_notebooks(notebook_id, project_id, title, body,"
                    " sha256, created, updated) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (notebook_id, project_id, title, body, sha256, now, now))
        return self.get_notebook(project_id, notebook_id)

    def get_notebook(self, project_id: str, notebook_id: str) -> dict[str, Any]:
        project_id = _require_id(project_id, "project_id")
        notebook_id = _require_id(notebook_id, "notebook_id")
        with self._ro() as db:
            self._assert_project(db, project_id)
            row = db.execute(
                "SELECT * FROM brain_notebooks WHERE project_id=? AND notebook_id=?",
                (project_id, notebook_id)).fetchone()
        if row is None:
            raise KeyError(notebook_id)
        return dict(row)

    def list_notebooks(self, project_id: str) -> list[dict[str, Any]]:
        project_id = _require_id(project_id, "project_id")
        with self._ro() as db:
            self._assert_project(db, project_id)
            rows = db.execute(
                "SELECT notebook_id, project_id, title, sha256, created, updated"
                " FROM brain_notebooks WHERE project_id=? ORDER BY created, notebook_id",
                (project_id,)).fetchall()
        return [dict(row) for row in rows]

    def record_usage(self, project_id: str, provider: str, tokens: int, cost: float,
                     task_id: str | None = None, model: str = "") -> None:
        """Persist one model call's estimated spend."""
        project_id = _require_id(project_id, "project_id")
        if not isinstance(provider, str) or not provider.strip():
            raise ValueError("provider must be a non-empty string")
        tokens = int(tokens)
        cost = float(cost)
        if tokens < 0 or cost < 0:
            raise ValueError("usage values must not be negative")
        with self._tx() as db:
            self._assert_project(db, project_id)
            db.execute(
                "INSERT INTO brain_usage(project_id, task_id, provider, model, tokens,"
                " cost, created) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (project_id, task_id, provider.strip()[:128],
                 str(model or "").strip()[:128], tokens, cost, _iso(time.time())),
            )

    def usage_summary(self, project_id: str) -> dict[str, Any]:
        project_id = _require_id(project_id, "project_id")
        with self._ro() as db:
            self._assert_project(db, project_id)
            row = db.execute(
                "SELECT COUNT(*) AS requests, COALESCE(SUM(tokens), 0) AS tokens,"
                " COALESCE(SUM(cost), 0) AS cost FROM brain_usage WHERE project_id=?",
                (project_id,),
            ).fetchone()
            per_provider = [
                {"provider": item["provider"], "requests": item["requests"],
                 "tokens": item["tokens"], "cost": round(item["cost"], 6)}
                for item in db.execute(
                    "SELECT provider, COUNT(*) AS requests, SUM(tokens) AS tokens,"
                    " SUM(cost) AS cost FROM brain_usage WHERE project_id=?"
                    " GROUP BY provider ORDER BY cost DESC",
                    (project_id,),
                )
            ]
            per_model = [
                {"provider": item["provider"], "model": item["model"],
                 "requests": item["requests"], "tokens": item["tokens"],
                 "cost": round(item["cost"], 6)}
                for item in db.execute(
                    "SELECT provider, model, COUNT(*) AS requests,"
                    " SUM(tokens) AS tokens, SUM(cost) AS cost FROM brain_usage"
                    " WHERE project_id=? GROUP BY provider, model"
                    " ORDER BY cost DESC",
                    (project_id,),
                )
            ]
        return {
            "project_id": project_id,
            "requests": int(row["requests"]),
            "tokens": int(row["tokens"]),
            "cost": round(float(row["cost"]), 6),
            "by_provider": per_provider,
            "by_model": per_model,
        }

    def all_task_ids(self) -> set[str]:
        """Every stored task id; ids are unique across projects."""
        with self._ro() as db:
            return {row["task_id"] for row in db.execute("SELECT task_id FROM brain_tasks")}

    def tasks_by_idempotency(self, project_id: str, prefix: str) -> list[dict[str, Any]]:
        """Tasks whose idempotency key equals ``prefix`` or starts with ``prefix:``."""
        project_id = _require_id(project_id, "project_id")
        key = _normalize_key(prefix)
        if key is None:
            return []
        with self._ro() as db:
            self._assert_project(db, project_id)
            rows = db.execute(
                "SELECT * FROM brain_tasks WHERE project_id=? "
                "AND (idempotency_key=? OR idempotency_key LIKE ?) ORDER BY rowid",
                (project_id, key, f"{key}:%"),
            ).fetchall()
            dep_map = self._deps_map(db, project_id)
        return [_task_row(row, dep_map.get(row["task_id"], ())) for row in rows]

    def add_tasks(self, project_id: str, tasks: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        """Insert a validated batch; either every task is stored or none is."""
        project_id = _require_id(project_id, "project_id")
        batch = list(tasks)
        if not batch:
            raise ValueError("at least one task is required")
        with self._tx() as db:
            self._assert_project(db, project_id)
            known = {
                row["task_id"]
                for row in db.execute(
                    "SELECT task_id FROM brain_tasks WHERE project_id=?", (project_id,)
                )
            }
            requested = [_require_id(spec.get("task_id"), "task_id") for spec in batch]
            taken_elsewhere = {
                row["task_id"]
                for row in db.execute(
                    "SELECT task_id FROM brain_tasks WHERE task_id IN (%s)"
                    % ",".join("?" * len(requested)),
                    tuple(requested),
                )
            }
            batch_ids: set[str] = set()
            for task_id in requested:
                if task_id in taken_elsewhere or task_id in batch_ids:
                    raise ValueError(f"duplicate task id {task_id}")
                batch_ids.add(task_id)
            available = known | batch_ids
            for spec in batch:
                task_id = spec["task_id"]
                if not isinstance(spec.get("title"), str) or not spec["title"].strip():
                    raise ValueError("title must be a non-empty string")
                _require_id(spec.get("kind"), "kind")
                if (spec.get("approval_id") is None) != (spec.get("approval_action") is None):
                    raise ValueError(
                        "approval_id and approval_action must be set together"
                    )
                for dep in spec.get("depends_on") or ():
                    _require_id(dep, "dependency id")
                    if dep == task_id:
                        raise ValueError("a task cannot depend on itself")
                    if dep not in available:
                        raise ValueError(f"unknown dependency {dep}")
            for spec in batch:
                db.execute(
                    "INSERT INTO brain_tasks(task_id, project_id, kind, title, payload_json, "
                    "status, priority, attempts, max_attempts, available_at, approval_id, "
                    "approval_action, idempotency_key, created, updated) "
                    "VALUES(?,?,?,?,?,?,?,0,?,?,?,?,?,?,?)",
                    (
                        spec["task_id"], project_id, spec["kind"], spec["title"].strip(),
                        _canonical_json(spec.get("payload") or {}),
                        spec.get("status", "queued"), int(spec.get("priority", 0)),
                        int(spec.get("max_attempts", 3)), time.time(),
                        spec.get("approval_id"), spec.get("approval_action"),
                        _normalize_key(spec.get("idempotency_key")),
                        _iso(time.time()), _iso(time.time()),
                    ),
                )
                for dep in spec.get("depends_on") or ():
                    db.execute(
                        "INSERT INTO brain_task_deps(task_id, depends_on) VALUES(?,?)",
                        (spec["task_id"], dep),
                    )
            self._assert_acyclic(db, project_id)
            for spec in batch:
                self._append_event(db, project_id, "task_queued", {
                    "task_id": spec["task_id"],
                    "kind": spec["kind"],
                    "depends_on": list(spec.get("depends_on") or ()),
                })
            rows = db.execute(
                "SELECT * FROM brain_tasks WHERE project_id=? ORDER BY rowid", (project_id,)
            ).fetchall()
            dep_map = self._deps_map(db, project_id)
            stored = {row["task_id"]: _task_row(row, dep_map.get(row["task_id"], ()))
                      for row in rows}
        return [stored[spec["task_id"]] for spec in batch]

    def _assert_acyclic(self, db: sqlite3.Connection, project_id: str) -> None:
        edges: dict[str, list[str]] = {}
        for row in db.execute(
            "SELECT d.task_id AS task_id, d.depends_on AS depends_on "
            "FROM brain_task_deps d JOIN brain_tasks t ON t.task_id=d.task_id "
            "WHERE t.project_id=?",
            (project_id,),
        ):
            edges.setdefault(row["task_id"], []).append(row["depends_on"])
        state: dict[str, int] = {}

        def visit(node: str) -> None:
            mark = state.get(node, 0)
            if mark == 1:
                raise ValueError("task dependencies contain a cycle")
            if mark == 2:
                return
            state[node] = 1
            for dep in edges.get(node, ()):  # dependency edges point backwards
                visit(dep)
            state[node] = 2

        for node in list(edges):
            visit(node)

    def get_task(self, project_id: str, task_id: str) -> dict[str, Any]:
        project_id = _require_id(project_id, "project_id")
        task_id = _require_id(task_id, "task_id")
        with self._ro() as db:
            row = db.execute(
                "SELECT * FROM brain_tasks WHERE task_id=?", (task_id,)
            ).fetchone()
            if row is None:
                raise TaskNotFound(task_id)
            if row["project_id"] != project_id:
                raise ProjectMismatch("task belongs to another project")
            deps = self._deps_for(db, row["task_id"])
        return _task_row(row, deps)

    def get_task_anywhere(self, task_id: str) -> dict[str, Any]:
        """One task by id, whichever project owns it.

        Cross-project dependencies need this: the queue stores edges by task id,
        so a downstream task in one project has to be able to read the upstream
        result from another. It is read-only and returns the owning project, so a
        caller cannot confuse two projects' work.
        """
        task_id = _require_id(task_id, "task_id")
        with self._ro() as db:
            row = db.execute("SELECT * FROM brain_tasks WHERE task_id=?",
                             (task_id,)).fetchone()
            if row is None:
                raise TaskNotFound(task_id)
            deps = self._deps_for(db, task_id)
        return _task_row(row, deps)

    def list_tasks(self, project_id: str, status: str | None = None) -> list[dict[str, Any]]:
        project_id = _require_id(project_id, "project_id")
        if status is not None and status not in TASK_STATUSES:
            raise ValueError("unsupported task status")
        with self._ro() as db:
            self._assert_project(db, project_id)
            if status is None:
                rows = db.execute(
                    "SELECT * FROM brain_tasks WHERE project_id=? ORDER BY rowid",
                    (project_id,),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM brain_tasks WHERE project_id=? AND status=? ORDER BY rowid",
                    (project_id, status),
                ).fetchall()
            dep_map = self._deps_map(db, project_id)
            return [_task_row(row, dep_map.get(row["task_id"], ())) for row in rows]

    def ready_tasks(self, project_id: str, limit: int = 100,
                    kinds: Iterable[str] | None = None) -> list[dict[str, Any]]:
        """Queued tasks whose dependencies are all completed and that are due.

        ``kinds`` restricts the result to task kinds an operator approved for
        this run; ``None`` means every kind.
        """
        project_id = _require_id(project_id, "project_id")
        if not 1 <= int(limit) <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        allowed = _kind_filter(kinds)
        with self._ro() as db:
            self._assert_project(db, project_id)
            rows = db.execute(
                _READY_SQL + " LIMIT ?",
                (project_id, time.time(), int(limit)),
            ).fetchall()
            dep_map = self._deps_map(db, project_id)
            tasks = [_task_row(row, dep_map.get(row["task_id"], ())) for row in rows]
        if allowed is None:
            return tasks
        return [task for task in tasks if task["kind"] in allowed]

    def claim_task(
        self,
        project_id: str,
        task_id: str,
        owner: str,
        lease_seconds: int = 300,
    ) -> dict[str, Any]:
        """Atomically claim one ready task, consuming its approval if gated."""
        project_id = _require_id(project_id, "project_id")
        task_id = _require_id(task_id, "task_id")
        owner = _require_id(owner, "owner")
        if not 10 <= int(lease_seconds) <= 86400:
            raise ValueError("lease_seconds must be between 10 and 86400")
        now = time.time()
        with self._tx() as db:
            self._assert_pausable(db)
            self._assert_project(db, project_id)
            row = db.execute(
                "SELECT * FROM brain_tasks WHERE task_id=?", (task_id,)
            ).fetchone()
            if row is None:
                raise TaskNotFound(task_id)
            if row["project_id"] != project_id:
                raise ProjectMismatch("task belongs to another project")
            if row["status"] != "queued":
                raise LeaseError(f"task is {row['status']}, not claimable")
            if row["available_at"] > now:
                raise LeaseError("task backoff has not elapsed")
            if not self._dependencies_completed(db, task_id):
                raise LeaseError("task dependencies are not completed")
            if row["approval_id"]:
                scope = approval_scope(
                    row["approval_action"] or "",
                    row["kind"],
                    row["title"],
                    json.loads(row["payload_json"] or "{}"),
                )
                self._consume_approval_locked(
                    db, project_id, row["approval_id"], scope
                )
            token = self._next_fencing_token(db)
            cur = db.execute(
                "UPDATE brain_tasks SET status='in_progress', attempts=attempts+1, "
                "updated=? WHERE task_id=? AND status='queued'",
                (_iso(now), task_id),
            )
            if cur.rowcount != 1:
                raise LeaseError("task was claimed concurrently")
            db.execute(
                "INSERT INTO brain_task_leases(task_id, lease_owner, expires_at, fencing_token) "
                "VALUES(?,?,?,?) ON CONFLICT(task_id) DO UPDATE SET "
                "lease_owner=excluded.lease_owner, expires_at=excluded.expires_at, "
                "fencing_token=excluded.fencing_token",
                (task_id, owner, now + int(lease_seconds), token),
            )
            attempts = row["attempts"] + 1
            self._append_event(db, project_id, "task_leased", {
                "task_id": task_id, "owner": owner, "attempt": attempts,
                "fencing_token": token, "lease_expires_at": now + int(lease_seconds),
            })
            row = db.execute(
                "SELECT * FROM brain_tasks WHERE task_id=?", (task_id,)
            ).fetchone()
            deps = self._deps_for(db, task_id)
        claimed = _task_row(row, deps)
        claimed.update({
            "lease_owner": owner,
            "lease_expires_at": now + int(lease_seconds),
            "fencing_token": token,
        })
        return claimed

    def claim_next(
        self,
        project_id: str,
        owner: str,
        lease_seconds: int = 300,
        kinds: Iterable[str] | None = None,
    ) -> dict[str, Any] | None:
        """Claim one ready task, or return ``None``.

        Losing a race against another worker must not end a claim attempt: the
        next candidate is tried before giving up, so concurrent workers do not
        starve each other on the highest-priority task.
        """
        ready = self.ready_tasks(project_id, limit=8, kinds=kinds)
        for candidate in ready:
            try:
                return self.claim_task(
                    project_id, candidate["task_id"], owner, lease_seconds
                )
            except (LeaseError, StoreError):
                continue
        return None

    def _dependencies_completed(self, db: sqlite3.Connection, task_id: str) -> bool:
        row = db.execute(
            "SELECT COUNT(*) AS pending FROM brain_task_deps d "
            "JOIN brain_tasks t ON t.task_id=d.depends_on "
            "WHERE d.task_id=? AND t.status<>'completed'",
            (task_id,),
        ).fetchone()
        return int(row["pending"]) == 0

    def _next_fencing_token(self, db: sqlite3.Connection) -> int:
        row = db.execute(
            "SELECT value FROM brain_runtime WHERE key='next_fencing_token'"
        ).fetchone()
        token = int(row["value"]) + 1
        db.execute(
            "UPDATE brain_runtime SET value=? WHERE key='next_fencing_token'", (str(token),)
        )
        return token

    def _assert_pausable(self, db: sqlite3.Connection) -> None:
        row = db.execute("SELECT value FROM brain_runtime WHERE key='paused'").fetchone()
        if row is None or row["value"] != "0":
            raise StoreError("brain queue is paused; claims are blocked")

    def assert_active_lease(
        self, project_id: str, task_id: str, owner: str, fencing_token: int
    ) -> None:
        project_id = _require_id(project_id, "project_id")
        task_id = _require_id(task_id, "task_id")
        owner = _require_id(owner, "owner")
        if type(fencing_token) is not int or fencing_token < 1:
            raise ValueError("a positive fencing_token is required")
        with self._ro() as db:
            row = db.execute(
                "SELECT t.project_id AS project_id FROM brain_task_leases l "
                "JOIN brain_tasks t ON t.task_id=l.task_id "
                "WHERE l.task_id=? AND l.lease_owner=? AND l.fencing_token=? "
                "AND l.expires_at>? AND t.status='in_progress'",
                (task_id, owner, fencing_token, time.time()),
            ).fetchone()
            if row is None or row["project_id"] != project_id:
                raise LeaseError("worker does not hold an active lease")

    def renew_lease(
        self, project_id: str, task_id: str, owner: str, fencing_token: int,
        lease_seconds: int = 300,
    ) -> None:
        if not 10 <= int(lease_seconds) <= 86400:
            raise ValueError("lease_seconds must be between 10 and 86400")
        project_id = _require_id(project_id, "project_id")
        task_id = _require_id(task_id, "task_id")
        owner = _require_id(owner, "owner")
        if type(fencing_token) is not int or fencing_token < 1:
            raise ValueError("a positive fencing_token is required")
        now = time.time()
        with self._tx() as db:
            self._assert_project(db, project_id)
            cur = db.execute(
                "UPDATE brain_task_leases SET expires_at=? WHERE task_id=? "
                "AND lease_owner=? AND fencing_token=? AND expires_at>?",
                (now + int(lease_seconds), task_id, owner, fencing_token, now),
            )
            if cur.rowcount != 1:
                raise LeaseError("active task lease not found for owner")
            self._append_event(db, project_id, "task_lease_renewed", {
                "task_id": task_id, "owner": owner, "fencing_token": fencing_token,
            })

    def finish_task(
        self,
        project_id: str,
        task_id: str,
        owner: str,
        fencing_token: int,
        status: str,
        result: dict[str, Any] | None = None,
        error: str = "",
        backoff_seconds: float = 0.0,
    ) -> dict[str, Any]:
        """Finish a leased task atomically, requeueing retries or blocking it."""
        if status not in {"completed", "failed", "blocked", "cancelled"}:
            raise ValueError("unsupported final task status")
        project_id = _require_id(project_id, "project_id")
        task_id = _require_id(task_id, "task_id")
        owner = _require_id(owner, "owner")
        if type(fencing_token) is not int or fencing_token < 1:
            raise ValueError("a positive fencing_token is required")
        if not 0.0 <= float(backoff_seconds) <= 86400.0:
            raise ValueError("backoff_seconds is out of range")
        now = time.time()
        with self._tx() as db:
            self._assert_project(db, project_id)
            lease = db.execute(
                "SELECT 1 FROM brain_task_leases WHERE task_id=? AND lease_owner=? "
                "AND fencing_token=? AND expires_at>?",
                (task_id, owner, fencing_token, now),
            ).fetchone()
            task = db.execute(
                "SELECT * FROM brain_tasks WHERE task_id=? AND project_id=?",
                (task_id, project_id),
            ).fetchone()
            if task is None:
                raise TaskNotFound(task_id)
            if task["status"] != "in_progress":
                raise LeaseError("task is not in progress")
            if lease is None:
                raise LeaseError("active task lease not found for owner")

            final_status = status
            if status == "failed":
                if int(task["attempts"]) < int(task["max_attempts"]):
                    final_status = "queued"
                else:
                    final_status = "blocked"
            available_at = now
            if final_status == "queued" and backoff_seconds:
                available_at = now + float(backoff_seconds)
            db.execute(
                "UPDATE brain_tasks SET status=?, result_json=?, error=?, updated=?, "
                "available_at=? WHERE task_id=? AND status='in_progress'",
                (final_status,
                 _canonical_json(result) if result is not None else None,
                 (error or "")[:4000] or None, _iso(now), available_at, task_id),
            )
            db.execute(
                "DELETE FROM brain_task_leases WHERE task_id=? AND lease_owner=? "
                "AND fencing_token=?",
                (task_id, owner, fencing_token),
            )
            self._append_event(db, project_id, "task_finished", {
                "task_id": task_id, "owner": owner, "fencing_token": fencing_token,
                "status": final_status, "requested_status": status,
                "attempts": int(task["attempts"]),
            })
            if final_status == "blocked":
                self._block_dependents(db, project_id, task_id)
            row = db.execute(
                "SELECT * FROM brain_tasks WHERE task_id=?", (task_id,)
            ).fetchone()
            deps = self._deps_for(db, row["task_id"])
        return _task_row(row, deps)

    def _block_dependents(self, db: sqlite3.Connection, project_id: str,
                          task_id: str) -> list[str]:
        blocked: list[str] = []
        frontier = [task_id]
        while frontier:
            current = frontier.pop()
            rows = db.execute(
                "SELECT t.task_id AS task_id FROM brain_task_deps d "
                "JOIN brain_tasks t ON t.task_id=d.task_id "
                "WHERE d.depends_on=? AND t.project_id=? AND t.status='queued'",
                (current, project_id),
            ).fetchall()
            for row in rows:
                cur = db.execute(
                    "UPDATE brain_tasks SET status='blocked', error=?, updated=? "
                    "WHERE task_id=? AND status='queued'",
                    ("dependency failed or blocked", _iso(time.time()), row["task_id"]),
                )
                if cur.rowcount == 1:
                    blocked.append(row["task_id"])
                    frontier.append(row["task_id"])
                    self._append_event(db, project_id, "task_blocked_by_dependency", {
                        "task_id": row["task_id"], "blocked_by": current,
                    })
        return blocked

    def recover_expired_leases(self, project_id: str) -> dict[str, list[str]]:
        """Requeue or block tasks whose lease expired, so restarts make progress."""
        project_id = _require_id(project_id, "project_id")
        now = time.time()
        requeued: list[str] = []
        blocked: list[str] = []
        with self._tx() as db:
            self._assert_project(db, project_id)
            expired = db.execute(
                "SELECT l.task_id AS task_id, l.fencing_token AS fencing_token, "
                "t.attempts AS attempts, t.max_attempts AS max_attempts "
                "FROM brain_task_leases l JOIN brain_tasks t ON t.task_id=l.task_id "
                "WHERE t.project_id=? AND l.expires_at<=?",
                (project_id, now),
            ).fetchall()
            for row in expired:
                db.execute("DELETE FROM brain_task_leases WHERE task_id=?", (row["task_id"],))
                if int(row["attempts"]) >= int(row["max_attempts"]):
                    db.execute(
                        "UPDATE brain_tasks SET status='blocked', error=?, updated=? "
                        "WHERE task_id=? AND status='in_progress'",
                        ("lease expired after maximum attempts", _iso(now), row["task_id"]),
                    )
                    blocked.append(row["task_id"])
                    self._append_event(db, project_id, "task_lease_exhausted", {
                        "task_id": row["task_id"], "attempts": int(row["attempts"]),
                    })
                    self._block_dependents(db, project_id, row["task_id"])
                else:
                    db.execute(
                        "UPDATE brain_tasks SET status='queued', available_at=?, updated=? "
                        "WHERE task_id=? AND status='in_progress'",
                        (now, _iso(now), row["task_id"]),
                    )
                    requeued.append(row["task_id"])
                    self._append_event(db, project_id, "task_lease_expired", {
                        "task_id": row["task_id"], "fencing_token": row["fencing_token"],
                    })
        return {"requeued": requeued, "blocked": blocked}

    def release_claim(self, project_id: str, task_id: str, owner: str,
                      fencing_token: int, reason: str = "") -> dict[str, Any]:
        """Return a claimed task to the queue and undo the claim's attempt.

        Claiming counts an attempt; releasing before any work means the worker
        never used it. Without the refund a project that keeps hitting its
        budget cap would exhaust ``max_attempts`` and block healthy tasks.
        """
        project_id = _require_id(project_id, "project_id")
        task_id = _require_id(task_id, "task_id")
        owner = _require_id(owner, "owner")
        if type(fencing_token) is not int or fencing_token < 1:
            raise ValueError("a positive fencing_token is required")
        now = time.time()
        with self._tx() as db:
            self._assert_project(db, project_id)
            lease = db.execute(
                "SELECT 1 FROM brain_task_leases WHERE task_id=? AND lease_owner=? "
                "AND fencing_token=? AND expires_at>?",
                (task_id, owner, fencing_token, now),
            ).fetchone()
            row = db.execute(
                "SELECT status, attempts FROM brain_tasks WHERE task_id=? "
                "AND project_id=?", (task_id, project_id),
            ).fetchone()
            if row is None:
                raise TaskNotFound(task_id)
            if row["status"] != "in_progress":
                raise LeaseError("task is not in progress")
            if lease is None:
                raise LeaseError("active task lease not found for owner")
            attempts = max(0, int(row["attempts"]) - 1)
            db.execute(
                "UPDATE brain_tasks SET status='queued', attempts=?, available_at=?, "
                "updated=? WHERE task_id=? AND status='in_progress'",
                (attempts, now, _iso(now), task_id),
            )
            db.execute(
                "DELETE FROM brain_task_leases WHERE task_id=? AND lease_owner=? "
                "AND fencing_token=?", (task_id, owner, fencing_token),
            )
            self._append_event(db, project_id, "task_released", {
                "task_id": task_id, "owner": owner, "fencing_token": fencing_token,
                "attempts": attempts, "reason": (reason or "")[:500],
            })
        return self.get_task(project_id, task_id)

    def requeue_task(self, project_id: str, task_id: str, actor: str = "operator",
                     reset_attempts: bool = True,
                     note: str = "") -> dict[str, Any]:
        """Return a blocked, failed or cancelled task to the queue for a retry."""
        project_id = _require_id(project_id, "project_id")
        task_id = _require_id(task_id, "task_id")
        actor = _require_id(actor, "actor")
        now = time.time()
        with self._tx() as db:
            self._assert_project(db, project_id)
            row = db.execute(
                "SELECT status, result_json, attempts FROM brain_tasks "
                "WHERE task_id=? AND project_id=?",
                (task_id, project_id),
            ).fetchone()
            if row is None:
                raise TaskNotFound(task_id)
            if row["status"] not in {"blocked", "failed", "cancelled"}:
                raise ValueError(
                    f"task {task_id} is {row['status']} and cannot be requeued")
            attempts = 0 if reset_attempts else int(row["attempts"])
            db.execute(
                "UPDATE brain_tasks SET status='queued', error=NULL, result_json=NULL,"
                " attempts=?, available_at=?, updated=? WHERE task_id=?",
                (attempts, now, _iso(now), task_id),
            )
            self._append_event(db, project_id, "task_requeued", {
                "task_id": task_id, "actor": actor, "reset_attempts": bool(reset_attempts),
                "previous_status": row["status"], "note": note[:500],
            })
        return self.get_task(project_id, task_id)

    def requeue_blocked(self, project_id: str, actor: str = "operator",
                        note: str = "") -> dict[str, Any]:
        """Requeue every blocked task in a project; dependents get another chance."""
        project_id = _require_id(project_id, "project_id")
        actor = _require_id(actor, "actor")
        now = time.time()
        requeued: list[str] = []
        with self._tx() as db:
            self._assert_project(db, project_id)
            rows = db.execute(
                "SELECT task_id FROM brain_tasks WHERE project_id=? AND status='blocked'"
                " ORDER BY task_id",
                (project_id,),
            ).fetchall()
            for row in rows:
                db.execute(
                    "UPDATE brain_tasks SET status='queued', error=NULL, result_json=NULL,"
                    " attempts=0, available_at=?, updated=? WHERE task_id=?",
                    (now, _iso(now), row["task_id"]),
                )
                requeued.append(row["task_id"])
            if requeued:
                self._append_event(db, project_id, "tasks_requeued", {
                    "task_ids": requeued, "actor": actor, "note": note[:500],
                })
        return {"requeued": requeued, "actor": actor}

    def cancel_task(self, project_id: str, task_id: str, note: str = "") -> dict[str, Any]:
        project_id = _require_id(project_id, "project_id")
        task_id = _require_id(task_id, "task_id")
        with self._tx() as db:
            row = db.execute(
                "SELECT project_id, status FROM brain_tasks WHERE task_id=?", (task_id,)
            ).fetchone()
            if row is None:
                raise TaskNotFound(task_id)
            if row["project_id"] != project_id:
                raise ProjectMismatch("task belongs to another project")
            if row["status"] in TERMINAL_STATUSES:
                raise ValueError(f"task is already {row['status']}")
            db.execute(
                "UPDATE brain_tasks SET status='cancelled', error=?, updated=? "
                "WHERE task_id=?",
                (note or "cancelled by operator", _iso(time.time()), task_id),
            )
            db.execute("DELETE FROM brain_task_leases WHERE task_id=?", (task_id,))
            self._append_event(db, project_id, "task_cancelled",
                               {"task_id": task_id, "note": note})
            row = db.execute(
                "SELECT * FROM brain_tasks WHERE task_id=?", (task_id,)
            ).fetchone()
            deps = self._deps_for(db, row["task_id"])
        return _task_row(row, deps)

    def block_task(self, project_id: str, task_id: str, reason: str) -> dict[str, Any]:
        """Stop a queued or running task and block everything that depends on it."""
        project_id = _require_id(project_id, "project_id")
        task_id = _require_id(task_id, "task_id")
        with self._tx() as db:
            row = db.execute(
                "SELECT project_id, status FROM brain_tasks WHERE task_id=?", (task_id,)
            ).fetchone()
            if row is None:
                raise TaskNotFound(task_id)
            if row["project_id"] != project_id:
                raise ProjectMismatch("task belongs to another project")
            if row["status"] in TERMINAL_STATUSES:
                raise ValueError(f"task is already {row['status']}")
            db.execute(
                "UPDATE brain_tasks SET status='blocked', error=?, updated=? WHERE task_id=?",
                (reason[:4000], _iso(time.time()), task_id),
            )
            db.execute("DELETE FROM brain_task_leases WHERE task_id=?", (task_id,))
            self._append_event(db, project_id, "task_blocked",
                               {"task_id": task_id, "reason": reason})
            self._block_dependents(db, project_id, task_id)
            row = db.execute(
                "SELECT * FROM brain_tasks WHERE task_id=?", (task_id,)
            ).fetchone()
            deps = self._deps_for(db, row["task_id"])
        return _task_row(row, deps)

    def _resolve_dependency(self, db: sqlite3.Connection, project_id: str,
                            dep: str, *, task_id: str = "") -> str:
        """Turn one declared dependency into the id stored in the edge table.

        A bare id must live in the same project. A ``project:task`` id is the
        explicit way to depend on another project's work, and the caller has to
        name that project, so crossing projects is never accidental.
        """
        dep = _require_id(dep, "dependency id")
        dep_project, sep, dep_task = dep.partition(":")
        if sep:
            dep_project = _require_id(dep_project, "dependency project")
            dep_task = _require_id(dep_task, "dependency id")
            if not self._project_exists(db, dep_project):
                raise ValueError(f"dependency project {dep_project} does not exist")
            row = db.execute(
                "SELECT project_id FROM brain_tasks WHERE task_id=?", (dep_task,)
            ).fetchone()
            if row is None:
                raise ValueError(f"dependency {dep} does not exist")
            if row["project_id"] != dep_project:
                raise ValueError(
                    f"dependency {dep} names {dep_project}, "
                    f"but the task belongs to {row['project_id']}")
            return dep_task
        row = db.execute(
            "SELECT project_id FROM brain_tasks WHERE task_id=?", (dep,)
        ).fetchone()
        if row is None:
            raise ValueError(f"dependency {dep} does not exist")
        if row["project_id"] != project_id:
            raise ProjectMismatch(
                f"dependency {dep} belongs to {row['project_id']}; "
                f"write {row['project_id']}:{dep} to depend on it explicitly")
        return dep

    def _project_exists(self, db: sqlite3.Connection, project_id: str) -> bool:
        return db.execute(
            "SELECT 1 FROM brain_projects WHERE project_id=?", (project_id,)
        ).fetchone() is not None

    def _deps_for(self, db: sqlite3.Connection, task_id: str) -> list[str]:
        return [
            row["depends_on"]
            for row in db.execute(
                "SELECT depends_on FROM brain_task_deps WHERE task_id=? "
                "ORDER BY depends_on",
                (task_id,),
            )
        ]

    def _deps_map(self, db: sqlite3.Connection,
                  project_id: str) -> dict[str, list[str]]:
        mapping: dict[str, list[str]] = {}
        for row in db.execute(
            "SELECT d.task_id AS task_id, d.depends_on AS depends_on "
            "FROM brain_task_deps d JOIN brain_tasks t ON t.task_id=d.task_id "
            "WHERE t.project_id=? ORDER BY d.depends_on",
            (project_id,),
        ):
            mapping.setdefault(row["task_id"], []).append(row["depends_on"])
        return mapping

    def task_counts(self, project_id: str) -> dict[str, int]:
        project_id = _require_id(project_id, "project_id")
        counts = {status: 0 for status in TASK_STATUSES}
        with self._ro() as db:
            self._assert_project(db, project_id)
            for row in db.execute(
                "SELECT status, COUNT(*) AS total FROM brain_tasks WHERE project_id=? "
                "GROUP BY status",
                (project_id,),
            ):
                counts[row["status"]] = int(row["total"])
        return counts

    # -------------------------------------------------------------- approvals
    def request_approval(
        self,
        project_id: str,
        approval_id: str,
        action: str,
        details: dict[str, Any] | None = None,
        ttl_seconds: int = 86400,
        required_approvals: int = 1,
        requested_by: str = "",
    ) -> dict[str, Any]:
        project_id = _require_id(project_id, "project_id")
        approval_id = _require_id(approval_id, "approval_id")
        action = _require_id(action, "action")
        if requested_by and not requested_by.strip():
            raise ValueError("requested_by must be a non-empty string")
        requested_by = requested_by.strip()
        if not 60 <= int(ttl_seconds) <= 30 * 86400:
            raise ValueError("ttl_seconds must be between 60 and 2592000")
        if not 1 <= int(required_approvals) <= 10:
            raise ValueError("required_approvals must be between 1 and 10")
        if details is not None and not isinstance(details, dict):
            raise ValueError("details must be an object")
        details = details or {}
        now = time.time()
        with self._tx() as db:
            self._assert_project(db, project_id)
            db.execute(
                "INSERT INTO brain_approvals(approval_id, project_id, action, scope_hash, "
                "details_json, status, requested_at, expires_at, requested_by, "
                "required_approvals) VALUES(?,?,?,?,?,'pending',?,?,?,?)",
                (approval_id, project_id, action, scope_hash(action, details),
                 _canonical_json(details), now, now + int(ttl_seconds),
                 requested_by, int(required_approvals)),
            )
            self._append_event(db, project_id, "approval_requested",
                               {"approval_id": approval_id, "action": action})
            row = db.execute(
                "SELECT * FROM brain_approvals WHERE approval_id=?", (approval_id,)
            ).fetchone()
            record = dict(row)
            record["votes_cast"] = self._vote_count(db, approval_id)
        return record

    def decide_approval(
        self, project_id: str, approval_id: str, approved: bool,
        decided_by: str, note: str = "",
    ) -> dict[str, Any]:
        project_id = _require_id(project_id, "project_id")
        approval_id = _require_id(approval_id, "approval_id")
        decided_by = _require_id(decided_by, "decided_by")
        now = time.time()
        expired = False
        with self._tx() as db:
            row = db.execute(
                "SELECT * FROM brain_approvals WHERE approval_id=?", (approval_id,)
            ).fetchone()
            if row is None:
                raise KeyError(approval_id)
            if row["project_id"] != project_id:
                raise ProjectMismatch("approval belongs to another project")
            if row["status"] != "pending":
                raise ValueError("approval is no longer pending")
            requester = str(row["requested_by"] or "")
            if requester and requester == decided_by:
                raise ValueError(
                    "separation of duties: the requester cannot decide its own approval")
            if float(row["expires_at"]) <= now:
                self._mark_expired(db, project_id, approval_id, now)
                expired = True
            required = int(row["required_approvals"] or 1)
            if not expired and required <= 1:
                self._decide_single(db, project_id, approval_id, approved,
                                    decided_by, note, now)
            elif not expired:
                self._decide_quorum(db, project_id, approval_id, approved,
                                    decided_by, note, now, required)
            row = db.execute(
                "SELECT * FROM brain_approvals WHERE approval_id=?", (approval_id,)
            ).fetchone()
            record = dict(row)
            record["votes_cast"] = self._vote_count(db, approval_id)
        if expired:
            raise ValueError("approval request has expired")
        return record

    def _decide_single(self, db: sqlite3.Connection, project_id: str,
                       approval_id: str, approved: bool, decided_by: str,
                       note: str, now: float) -> None:
        status = "approved" if approved else "rejected"
        cur = db.execute(
            "UPDATE brain_approvals SET status=?, decided_at=?, decided_by=?, "
            "decision_note=? WHERE approval_id=? AND status='pending'",
            (status, now, decided_by, note[:2000], approval_id),
        )
        if cur.rowcount != 1:
            raise ValueError("approval is no longer pending")
        self._append_event(db, project_id, "approval_decided", {
            "approval_id": approval_id, "status": status,
            "decided_by": decided_by,
        })

    def _decide_quorum(self, db: sqlite3.Connection, project_id: str,
                       approval_id: str, approved: bool, decided_by: str,
                       note: str, now: float, required: int) -> None:
        """Record one vote; approve at the threshold, veto on any rejection."""
        existing = db.execute(
            "SELECT approved FROM brain_approval_votes WHERE approval_id=? "
            "AND voter=?", (approval_id, decided_by)).fetchone()
        if existing is not None:
            raise ValueError(f"{decided_by} has already voted on this approval")
        db.execute(
            "INSERT INTO brain_approval_votes(approval_id, voter, approved, note, "
            "created) VALUES(?,?,?,?,?)",
            (approval_id, decided_by, int(bool(approved)), note[:2000], now),
        )
        self._append_event(db, project_id, "approval_vote", {
            "approval_id": approval_id, "voter": decided_by,
            "approved": bool(approved),
        })
        votes = db.execute(
            "SELECT COUNT(*) AS yes, "
            "SUM(CASE WHEN approved=0 THEN 1 ELSE 0 END) AS no "
            "FROM brain_approval_votes WHERE approval_id=?", (approval_id,)
        ).fetchone()
        yes = int(votes["yes"] or 0)
        no = int(votes["no"] or 0)
        status = ""
        if no:
            status = "rejected"
        elif yes >= required:
            status = "approved"
        if not status:
            return
        cur = db.execute(
            "UPDATE brain_approvals SET status=?, decided_at=?, decided_by=?, "
            "decision_note=? WHERE approval_id=? AND status='pending'",
            (status, now, decided_by, note[:2000], approval_id),
        )
        if cur.rowcount != 1:
            raise ValueError("approval is no longer pending")
        self._append_event(db, project_id, "approval_decided", {
            "approval_id": approval_id, "status": status,
            "decided_by": decided_by, "votes": yes, "rejections": no,
            "required_approvals": required,
        })

    def approval_votes(self, project_id: str, approval_id: str) -> list[dict[str, Any]]:
        """Votes recorded for a quorum approval, oldest first."""
        project_id = _require_id(project_id, "project_id")
        approval_id = _require_id(approval_id, "approval_id")
        self.get_approval(project_id, approval_id)
        with self._ro() as db:
            rows = db.execute(
                "SELECT voter, approved, note, created FROM brain_approval_votes "
                "WHERE approval_id=? ORDER BY created", (approval_id,)).fetchall()
        return [{**dict(row), "approved": bool(row["approved"])} for row in rows]

    def _mark_expired(self, db: sqlite3.Connection, project_id: str,
                      approval_id: str, now: float) -> None:
        db.execute(
            "UPDATE brain_approvals SET status='expired', decided_at=? "
            "WHERE approval_id=? AND status='pending'",
            (now, approval_id),
        )
        self._append_event(db, project_id, "approval_expired",
                           {"approval_id": approval_id})

    def get_approval(self, project_id: str, approval_id: str) -> dict[str, Any]:
        project_id = _require_id(project_id, "project_id")
        approval_id = _require_id(approval_id, "approval_id")
        with self._ro() as db:
            row = db.execute(
                "SELECT * FROM brain_approvals WHERE approval_id=?", (approval_id,)
            ).fetchone()
        if row is None:
            raise KeyError(f"unknown approval {approval_id!r}")
        if row["project_id"] != project_id:
            raise ProjectMismatch("approval belongs to another project")
        record = dict(row)
        with self._ro() as db:
            record["votes_cast"] = self._vote_count(db, approval_id)
        return record

    def _vote_count(self, db: sqlite3.Connection, approval_id: str) -> int:
        row = db.execute(
            "SELECT COUNT(*) AS n FROM brain_approval_votes WHERE approval_id=?",
            (approval_id,),
        ).fetchone()
        return int(row["n"]) if row else 0

    def list_approvals(self, project_id: str, status: str | None = None,
                       limit: int = 50) -> list[dict[str, Any]]:
        project_id = _require_id(project_id, "project_id")
        if status is not None and status not in APPROVAL_STATUSES:
            raise ValueError("unsupported approval status")
        if not 1 <= int(limit) <= 500:
            raise ValueError("limit must be between 1 and 500")
        with self._ro() as db:
            self._assert_project(db, project_id)
            if status is None:
                rows = db.execute(
                    "SELECT * FROM brain_approvals WHERE project_id=? "
                    "ORDER BY requested_at DESC LIMIT ?",
                    (project_id, int(limit)),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM brain_approvals WHERE project_id=? AND status=? "
                    "ORDER BY requested_at DESC LIMIT ?",
                    (project_id, status, int(limit)),
                ).fetchall()
        return [dict(row) for row in rows]

    def consume_approval(
        self, project_id: str, approval_id: str, scope: dict[str, Any],
    ) -> None:
        """Consume an approved, in-scope approval for a non-task action."""
        project_id = _require_id(project_id, "project_id")
        approval_id = _require_id(approval_id, "approval_id")
        if not isinstance(scope, dict):
            raise ValueError("scope must be an object")
        with self._tx() as db:
            self._consume_approval_locked(db, project_id, approval_id, scope)

    def _consume_approval_locked(
        self, db: sqlite3.Connection, project_id: str, approval_id: str,
        scope: dict[str, Any],
    ) -> None:
        """Consume an approved, in-scope approval inside the caller's transaction."""
        row = db.execute(
            "SELECT * FROM brain_approvals WHERE approval_id=?", (approval_id,)
        ).fetchone()
        if row is None:
            raise ApprovalRequired("approval record is missing")
        if row["project_id"] != project_id:
            raise ProjectMismatch("approval belongs to another project")
        if row["status"] != "approved":
            raise ApprovalRequired(f"approval is {row['status']}, not approved")
        if float(row["expires_at"]) <= time.time():
            raise ApprovalRequired("approval has expired")
        action = str(scope.get("action") or "")
        if row["action"] != action:
            raise ApprovalRequired("approval action does not match the task")
        if row["scope_hash"] != scope_hash(action, scope):
            raise ApprovalRequired("approval scope does not match the requested action")
        cur = db.execute(
            "UPDATE brain_approvals SET status='consumed', decided_at=? "
            "WHERE approval_id=? AND project_id=? AND status='approved'",
            (time.time(), approval_id, project_id),
        )
        if cur.rowcount != 1:
            raise ApprovalRequired("approval was consumed concurrently")
        self._append_event(db, project_id, "approval_consumed",
                           {"approval_id": approval_id, "action": action})

    def expire_approvals(self, project_id: str) -> list[str]:
        project_id = _require_id(project_id, "project_id")
        now = time.time()
        with self._tx() as db:
            self._assert_project(db, project_id)
            rows = db.execute(
                "SELECT approval_id FROM brain_approvals WHERE project_id=? "
                "AND status='pending' AND expires_at<=?",
                (project_id, now),
            ).fetchall()
            for row in rows:
                db.execute(
                    "UPDATE brain_approvals SET status='expired', decided_at=? "
                    "WHERE approval_id=? AND status='pending'",
                    (now, row["approval_id"]),
                )
                self._append_event(db, project_id, "approval_expired",
                                   {"approval_id": row["approval_id"]})
        return [row["approval_id"] for row in rows]

    # --------------------------------------------------------------- runtime
    def is_paused(self) -> bool:
        with self._ro() as db:
            row = db.execute(
                "SELECT value FROM brain_runtime WHERE key='paused'"
            ).fetchone()
        return bool(row and row["value"] != "0")

    def set_paused(self, paused: bool, actor: str = "operator") -> None:
        actor = _require_id(actor, "actor")
        with self._tx() as db:
            db.execute(
                "INSERT INTO brain_runtime(key, value) VALUES('paused', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                ("1" if paused else "0",),
            )
            self._append_event(db, None, "runtime_paused",
                               {"paused": bool(paused), "actor": actor})

    # ----------------------------------------------------------------- audit
    def audit_events(self, project_id: str | None = None) -> list[dict[str, Any]]:
        with self._ro() as db:
            if project_id is None:
                rows = db.execute(
                    "SELECT * FROM brain_events ORDER BY sequence"
                ).fetchall()
            else:
                project_id = _require_id(project_id, "project_id")
                rows = db.execute(
                    "SELECT * FROM brain_events WHERE project_id=? OR project_id IS NULL "
                    "ORDER BY sequence",
                    (project_id,),
                ).fetchall()
        return [dict(row) for row in rows]

    def audit_events_since(self, project_id: str | None = None, *,
                           after: int = 0, limit: int = 100) -> list[dict[str, Any]]:
        """Return audit events with sequence greater than ``after``, oldest first."""
        limit = max(1, min(int(limit), 500))
        with self._ro() as db:
            if project_id is None:
                rows = db.execute(
                    "SELECT * FROM brain_events WHERE sequence > ? "
                    "ORDER BY sequence LIMIT ?", (int(after), limit)).fetchall()
            else:
                project_id = _require_id(project_id, "project_id")
                rows = db.execute(
                    "SELECT * FROM brain_events WHERE sequence > ? "
                    "AND (project_id=? OR project_id IS NULL) "
                    "ORDER BY sequence LIMIT ?",
                    (int(after), project_id, limit)).fetchall()
        return [dict(row) for row in rows]

    def verify_audit_chain(self) -> bool:
        """Check every hash link and that the log still ends where it was anchored.

        The links alone cannot see a truncated tail: drop the last events and the
        remainder is still internally consistent. ``brain_audit_head`` records the
        sequence and hash written by the last append, so a missing or older tail
        fails the check.
        """
        previous_hash = "GENESIS"
        last: dict[str, Any] | None = None
        for event in self.audit_events():
            if event["previous_hash"] != previous_hash:
                return False
            material = (
                f'{event["timestamp"]}|{event["event_type"]}|'
                f'{event["payload_json"]}|{previous_hash}'
            )
            if event["event_hash"] != hashlib.sha256(material.encode("utf-8")).hexdigest():
                return False
            previous_hash = event["event_hash"]
            last = event
        with self._ro() as db:
            anchor = db.execute(
                "SELECT sequence, event_hash FROM brain_audit_head WHERE id=1"
            ).fetchone()
        if anchor is None:
            return last is None
        if last is None:
            return False
        return (int(anchor["sequence"]) == int(last["sequence"])
                and anchor["event_hash"] == last["event_hash"])

    def log_event(self, project_id: str | None, event_type: str,
                  payload: dict[str, Any] | None = None) -> None:
        """Append one audit event from outside a store transaction."""
        with self._tx() as db:
            self._append_event(db, project_id, event_type, payload or {})

    @staticmethod
    def _append_event(db: sqlite3.Connection, project_id: str | None,
                      event_type: str, payload: dict[str, Any]) -> None:
        previous = db.execute(
            "SELECT event_hash FROM brain_events ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
        previous_hash = previous["event_hash"] if previous else "GENESIS"
        timestamp = time.time()
        payload_json = _canonical_json(payload)
        material = f"{timestamp}|{event_type}|{payload_json}|{previous_hash}"
        event_hash = hashlib.sha256(material.encode("utf-8")).hexdigest()
        cursor = db.execute(
            "INSERT INTO brain_events(timestamp, project_id, event_type, payload_json, "
            "previous_hash, event_hash) VALUES(?,?,?,?,?,?)",
            (timestamp, project_id, event_type, payload_json, previous_hash, event_hash),
        )
        db.execute(
            "INSERT INTO brain_audit_head(id, sequence, event_hash) VALUES(1,?,?) "
            "ON CONFLICT(id) DO UPDATE SET sequence=excluded.sequence, "
            "event_hash=excluded.event_hash",
            (cursor.lastrowid, event_hash),
        )


_READY_SQL = (
    "SELECT * FROM brain_tasks t WHERE t.project_id=? AND t.status='queued' "
    "AND t.available_at<=? AND NOT EXISTS ("
    "SELECT 1 FROM brain_task_deps d JOIN brain_tasks p ON p.task_id=d.depends_on "
    "WHERE d.task_id=t.task_id AND p.status<>'completed') "
    "ORDER BY t.priority DESC, t.created, t.task_id"
)


def _iso(timestamp: float) -> str:
    from datetime import datetime, timezone

    return datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat()


def _task_row(row: sqlite3.Row, depends_on: Iterable[str] = ()) -> dict[str, Any]:
    task = dict(row)
    task["depends_on"] = list(depends_on)
    try:
        task["payload"] = json.loads(task.pop("payload_json") or "{}")
    except json.JSONDecodeError:
        task["payload"] = {}
    result_json = task.pop("result_json", None)
    try:
        task["result"] = json.loads(result_json) if result_json else None
    except json.JSONDecodeError:
        task["result"] = None
    return task
