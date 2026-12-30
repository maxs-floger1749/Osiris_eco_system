from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


TRUST_AUTO = "auto"
TRUST_TRUSTED = "trusted"
TRUST_UNTRUSTED = "untrusted"
RECALLABLE_TRUST_TIERS = frozenset({TRUST_AUTO, TRUST_TRUSTED})
_VALID_TRUST_TIERS = RECALLABLE_TRUST_TIERS | {TRUST_UNTRUSTED}


class BrainMemory:
    """SQLite memory with explicit provenance and fail-closed model recall.

    Legacy rows are retained for review but are not injected into model context
    until explicitly reviewed and promoted.
    """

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
                    created TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT '',
                    trust TEXT NOT NULL DEFAULT 'legacy'
                )
                """
            )
            # Upgrade databases created by earlier OSIRIS versions in place.
            columns = {
                row["name"] for row in db.execute("PRAGMA table_info(brain_memory)")
            }
            if "source" not in columns:
                db.execute(
                    "ALTER TABLE brain_memory ADD COLUMN source TEXT NOT NULL DEFAULT ''"
                )
            if "trust" not in columns:
                db.execute(
                    "ALTER TABLE brain_memory ADD COLUMN trust TEXT NOT NULL DEFAULT 'legacy'"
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

    @staticmethod
    def _validate_trust(trust: str) -> str:
        normalized = (trust or "").strip().lower()
        if normalized not in _VALID_TRUST_TIERS:
            raise ValueError(f"Unknown memory trust tier: {trust!r}")
        return normalized

    def remember(
        self,
        content: Any,
        kind: str = "observation",
        domain: str = "general",
        *,
        source: str = "user",
        trust: str = TRUST_TRUSTED,
    ) -> int:
        """Store a memory item with provenance; return its row ID.

        Callers storing model- or tool-produced text must explicitly mark it
        untrusted unless it has passed an independent validation process.
        """
        self.init()
        normalized_trust = self._validate_trust(trust)
        with self._connect() as db:
            cur = db.execute(
                """
                INSERT INTO brain_memory(domain, kind, content, created, source, trust)
                VALUES(?,?,?,?,?,?)
                """,
                (
                    domain,
                    kind,
                    str(content)[:10000],
                    self._now(),
                    str(source)[:200],
                    normalized_trust,
                ),
            )
            return int(cur.lastrowid)

    def recall(
        self,
        limit: int = 20,
        domain: str | None = None,
        *,
        include_untrusted: bool = False,
    ) -> list[dict[str, Any]]:
        """Return recallable memories; untrusted/legacy rows are excluded by default."""
        self.init()
        safe_limit = max(0, min(int(limit), 1000))
        trust_filter = "" if include_untrusted else (
            " AND trust IN ('auto', 'trusted')"
        )
        with self._connect() as db:
            if domain:
                rows = db.execute(
                    "SELECT id, domain, kind, content, created, source, trust "
                    "FROM brain_memory WHERE domain=?" + trust_filter +
                    " ORDER BY id DESC LIMIT ?",
                    (domain, safe_limit),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT id, domain, kind, content, created, source, trust "
                    "FROM brain_memory WHERE 1=1" + trust_filter +
                    " ORDER BY id DESC LIMIT ?",
                    (safe_limit,),
                ).fetchall()
        return [dict(row) for row in rows]

    def promote_reviewed(self, memory_id: int, expected_content: str) -> bool:
        """Promote one reviewed item only if its ID and exact text still match."""
        self.init()
        with self._connect() as db:
            cur = db.execute(
                """
                UPDATE brain_memory SET trust=?
                WHERE id=? AND content=? AND trust NOT IN ('auto', 'trusted')
                """,
                (TRUST_TRUSTED, int(memory_id), str(expected_content)[:10000]),
            )
            return cur.rowcount == 1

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
        safe_limit = max(0, min(int(limit), 1000))
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM brain_approvals WHERE status=? ORDER BY id DESC LIMIT ?",
                (status, safe_limit),
            ).fetchall()
        return [dict(row) for row in rows]
