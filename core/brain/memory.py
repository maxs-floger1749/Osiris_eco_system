from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class BrainMemory:
    """Единая память ядра (SQLite по умолчанию для Termux/локального запуска)."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._initialized = False

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=20)
        conn.row_factory = sqlite3.Row
        return conn

    def init(self) -> None:
        if self._initialized:
            return
        with self._connect() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS brain_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    domain TEXT NOT NULL DEFAULT 'general',
                    kind TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created TEXT NOT NULL
                )
                """
            )
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS brain_decisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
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
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS brain_approvals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    domain TEXT NOT NULL DEFAULT 'general',
                    action TEXT NOT NULL,
                    details TEXT NOT NULL,
                    status TEXT DEFAULT 'pending',
                    created TEXT NOT NULL
                )
                """
            )
        self._initialized = True

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def remember(self, content: Any, kind: str = "observation", domain: str = "general") -> None:
        self.init()
        with self._connect() as db:
            db.execute(
                "INSERT INTO brain_memory(domain, kind, content, created) VALUES(?,?,?,?)",
                (domain, kind, str(content)[:10000], self._now()),
            )

    def recall(self, limit: int = 20, domain: str | None = None) -> list[dict[str, Any]]:
        self.init()
        with self._connect() as db:
            if domain:
                rows = db.execute(
                    "SELECT id, domain, kind, content, created FROM brain_memory WHERE domain=? ORDER BY id DESC LIMIT ?",
                    (domain, int(limit)),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT id, domain, kind, content, created FROM brain_memory ORDER BY id DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
        return [dict(r) for r in rows]

    def record_decision(
        self,
        decision: str,
        task_id: str | None = None,
        domain: str = "general",
        reason: str = "",
        expected_value: float = 0.0,
    ) -> int:
        self.init()
        with self._connect() as db:
            cur = db.execute(
                """
                INSERT INTO brain_decisions(task_id, domain, decision, reason, expected_value, created)
                VALUES(?,?,?,?,?,?)
                """,
                (task_id, domain, decision, reason, float(expected_value), self._now()),
            )
            return int(cur.lastrowid)

    def record_outcome(self, decision_id: int, outcome: str, actual_value: float | None = None) -> None:
        self.init()
        with self._connect() as db:
            db.execute(
                "UPDATE brain_decisions SET outcome=?, actual_value=?, updated=? WHERE id=?",
                (outcome, actual_value, self._now(), int(decision_id)),
            )

    def request_approval(self, action: str, details: str, domain: str = "general") -> int:
        self.init()
        with self._connect() as db:
            cur = db.execute(
                "INSERT INTO brain_approvals(domain, action, details, created) VALUES(?,?,?,?)",
                (domain, action, details, self._now()),
            )
            return int(cur.lastrowid)

    def list_approvals(self, status: str = "pending", limit: int = 50) -> list[dict[str, Any]]:
        self.init()
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM brain_approvals WHERE status=? ORDER BY id DESC LIMIT ?",
                (status, int(limit)),
            ).fetchall()
        return [dict(r) for r in rows]
