"""Canonical OSIRIS Brain memory: project-scoped notes, decisions, artifacts.

There is exactly one memory implementation in the ecosystem. Every record is
bound to a project id, credentials are redacted before storage, and the export
and delete helpers implement the user-directed data controls required by the
roadmap. Approval records live in :mod:`core.brain.store` so a single atomic
gate serves both memory and queue callers.
"""
from __future__ import annotations

import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .guard import redact_mapping, redact_secrets

_MEMORY_MAX_CHARS = 10_000
_WORD = re.compile(r"[0-9a-zA-Zа-яА-ЯёЁ_]{3,}")


class BrainMemory:
    """Единая память ядра (SQLite по умолчанию для Termux/локального запуска)."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._initialized = False

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=20, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=20000")
        return conn

    def init(self) -> None:
        if self._initialized:
            return
        with self._connect() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS brain_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL DEFAULT 'general',
                    domain TEXT NOT NULL DEFAULT 'general',
                    kind TEXT NOT NULL,
                    task_id TEXT,
                    content TEXT NOT NULL,
                    created TEXT NOT NULL
                )
                """
            )
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS brain_decisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL DEFAULT 'general',
                    task_id TEXT,
                    domain TEXT NOT NULL DEFAULT 'general',
                    decision TEXT NOT NULL,
                    reason TEXT,
                    expected_value REAL DEFAULT 0,
                    actual_value REAL,
                    outcome TEXT DEFAULT 'pending',
                    created TEXT NOT NULL,
                    updated TEXT
                )
                """
            )
            self._ensure_columns(db, "brain_memory", {
                "project_id": "TEXT NOT NULL DEFAULT 'general'",
                "task_id": "TEXT",
            })
            self._ensure_columns(db, "brain_decisions", {
                "project_id": "TEXT NOT NULL DEFAULT 'general'",
            })
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_brain_memory_project "
                "ON brain_memory(project_id, id)"
            )
        self._initialized = True

    @staticmethod
    def _ensure_columns(db: sqlite3.Connection, table: str,
                        columns: dict[str, str]) -> None:
        existing = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
        for name, definition in columns.items():
            if name not in existing:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def remember(
        self,
        content: Any,
        kind: str = "observation",
        domain: str = "general",
        project_id: str = "general",
        task_id: str | None = None,
    ) -> int:
        self.init()
        text = redact_secrets(str(content))[:_MEMORY_MAX_CHARS]
        with self._connect() as db:
            cur = db.execute(
                "INSERT INTO brain_memory(project_id, domain, kind, task_id, content, created) "
                "VALUES(?,?,?,?,?,?)",
                (project_id, domain, kind, task_id, text, self._now()),
            )
            return int(cur.lastrowid)

    def recall(
        self,
        limit: int = 20,
        domain: str | None = None,
        project_id: str | None = None,
        kind: str | None = None,
        task_id: str | None = None,
    ) -> list[dict[str, Any]]:
        self.init()
        if not 1 <= int(limit) <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        clauses: list[str] = []
        params: list[Any] = []
        for column, value in (("domain", domain), ("project_id", project_id),
                              ("kind", kind), ("task_id", task_id)):
            if value is not None:
                clauses.append(f"{column}=?")
                params.append(value)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as db:
            rows = db.execute(
                "SELECT id, project_id, domain, kind, task_id, content, created "
                f"FROM brain_memory{where} ORDER BY id DESC LIMIT ?",
                (*params, int(limit)),
            ).fetchall()
        return [dict(row) for row in rows]

    def recall_relevant(self, project_id: str, query: str, limit: int = 8,
                        scan_limit: int = 500) -> list[dict[str, Any]]:
        """Rank recent project memory by lexical overlap with the query."""
        self.init()
        tokens = {token.lower() for token in _WORD.findall(query or "")}
        rows = self.recall(limit=scan_limit, project_id=project_id)
        if not tokens:
            return rows[:limit]
        scored: list[tuple[int, int, dict[str, Any]]] = []
        for row in rows:
            content = row["content"].lower()
            score = sum(1 for token in tokens if token in content)
            if score:
                scored.append((score, row["id"], row))
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [row for _score, _id, row in scored[:limit]]

    def record_artifact(self, project_id: str, task_id: str, content: Any,
                        kind: str = "artifact") -> int:
        return self.remember(content, kind=kind, project_id=project_id, task_id=task_id)

    def record_decision(
        self,
        decision: str,
        task_id: str | None = None,
        domain: str = "general",
        reason: str = "",
        expected_value: float = 0.0,
        project_id: str = "general",
    ) -> int:
        self.init()
        with self._connect() as db:
            cur = db.execute(
                """
                INSERT INTO brain_decisions(project_id, task_id, domain, decision, reason,
                                            expected_value, created)
                VALUES(?,?,?,?,?,?,?)
                """,
                (project_id, task_id, domain, redact_secrets(decision)[:2000],
                 redact_secrets(reason)[:4000], float(expected_value), self._now()),
            )
            return int(cur.lastrowid)

    def record_outcome(self, decision_id: int, outcome: str,
                       actual_value: float | None = None) -> None:
        self.init()
        with self._connect() as db:
            cur = db.execute(
                "UPDATE brain_decisions SET outcome=?, actual_value=?, updated=? WHERE id=?",
                (outcome, actual_value, self._now(), int(decision_id)),
            )
            if cur.rowcount != 1:
                raise KeyError(decision_id)

    def list_decisions(self, project_id: str, limit: int = 100) -> list[dict[str, Any]]:
        self.init()
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM brain_decisions WHERE project_id=? ORDER BY id DESC LIMIT ?",
                (project_id, int(limit)),
            ).fetchall()
        return [dict(row) for row in rows]

    def request_approval(self, action: str, details: str, domain: str = "general",
                         project_id: str = "general", ttl_seconds: int = 86400) -> str:
        """Create an approval request through the canonical atomic gate."""
        from .store import BrainStore

        store = BrainStore(self.db_path)
        store.get_project(project_id)
        approval_id = f"mem-{uuid.uuid4().hex[:16]}"
        payload = {"domain": domain, "details": str(details)[:2000]}
        store.request_approval(project_id, approval_id, action, payload,
                               ttl_seconds=ttl_seconds)
        return approval_id

    def list_approvals(self, status: str = "pending", limit: int = 50,
                       project_id: str = "general") -> list[dict[str, Any]]:
        from .store import BrainStore

        return BrainStore(self.db_path).list_approvals(project_id, status=status,
                                                       limit=limit)

    def export_project(self, project_id: str) -> dict[str, Any]:
        """Portable, redacted export of one project's memory records."""
        self.init()
        with self._connect() as db:
            memory = [dict(row) for row in db.execute(
                "SELECT * FROM brain_memory WHERE project_id=? ORDER BY id", (project_id,)
            )]
            decisions = [dict(row) for row in db.execute(
                "SELECT * FROM brain_decisions WHERE project_id=? ORDER BY id", (project_id,)
            )]
        return {
            "project_id": project_id,
            "exported_at": self._now(),
            "memory": redact_mapping(memory),
            "decisions": redact_mapping(decisions),
        }

    def delete_project(self, project_id: str) -> dict[str, int]:
        """User-directed deletion of all memory rows for one project."""
        self.init()
        with self._connect() as db:
            memory = db.execute(
                "DELETE FROM brain_memory WHERE project_id=?", (project_id,)
            ).rowcount
            decisions = db.execute(
                "DELETE FROM brain_decisions WHERE project_id=?", (project_id,)
            ).rowcount
        return {"memory": int(memory), "decisions": int(decisions)}

    def stats(self, project_id: str) -> dict[str, Any]:
        self.init()
        with self._connect() as db:
            memory = db.execute(
                "SELECT COUNT(*) AS total FROM brain_memory WHERE project_id=?",
                (project_id,),
            ).fetchone()["total"]
            decisions = db.execute(
                "SELECT COUNT(*) AS total FROM brain_decisions WHERE project_id=?",
                (project_id,),
            ).fetchone()["total"]
        return {"memory": int(memory), "decisions": int(decisions)}

    def to_json(self, project_id: str) -> str:
        return json.dumps(self.export_project(project_id), ensure_ascii=False,
                          sort_keys=True, default=str)
