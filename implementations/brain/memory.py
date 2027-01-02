"""Canonical OSIRIS Brain memory: notes, decisions, artifacts and project specs.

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
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .embedding import embed, hybrid_score
from .guard import redact_mapping, redact_secrets

_MEMORY_MAX_CHARS = 10_000
_SPEC_KINDS = ("requirement", "constraint", "rejected_option", "milestone",
               "acceptance_criterion", "question")
_SPEC_STATUSES = {
    "requirement": {"active", "met", "dropped"},
    "constraint": {"active", "violated", "waived"},
    "rejected_option": {"standing", "revoked"},
    "milestone": {"planned", "active", "done", "dropped"},
    "acceptance_criterion": {"pending", "met", "failed", "dropped"},
    "question": {"open", "answered", "dropped"},
}
_SPEC_DEFAULT_STATUS = {
    "requirement": "active",
    "constraint": "active",
    "rejected_option": "standing",
    "milestone": "planned",
    "acceptance_criterion": "pending",
    "question": "open",
}
_WORD = re.compile(r"[0-9a-zA-Zа-яА-ЯёЁ_]{3,}")


class BrainMemory:
    """Единая память ядра (SQLite по умолчанию для Termux/локального запуска)."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._initialized = False

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """One connection per operation, closed when the block ends.

        `with sqlite3.connect(...)` commits but never closes, so the previous
        version leaked a handle per memory call — survivable in a CLI, not in the
        server, which keeps calling this for the life of the process. Autocommit
        is on, so callers that need atomicity open their own transaction.
        """
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=20, isolation_level=None)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=20000")
            yield conn
        finally:
            conn.close()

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
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS brain_project_specs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    created TEXT NOT NULL,
                    updated TEXT NOT NULL
                )
                """
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_brain_specs_project "
                "ON brain_project_specs(project_id, kind, id)"
            )
            self._ensure_columns(db, "brain_project_specs", {
                "ref": "TEXT NOT NULL DEFAULT ''",
                "evidence": "TEXT NOT NULL DEFAULT ''",
                "resolution": "TEXT NOT NULL DEFAULT ''",
            })
            self._ensure_columns(db, "brain_memory", {
                "project_id": "TEXT NOT NULL DEFAULT 'general'",
                "task_id": "TEXT",
            })
            self._ensure_columns(db, "brain_decisions", {
                "project_id": "TEXT NOT NULL DEFAULT 'general'",
                "alternatives": "TEXT NOT NULL DEFAULT ''",
                "rationale": "TEXT NOT NULL DEFAULT ''",
                "status": "TEXT NOT NULL DEFAULT 'active'",
                "superseded_by": "INTEGER",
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
                        scan_limit: int = 500,
                        min_score: float = 0.05) -> list[dict[str, Any]]:
        """Rank recent project memory by a hybrid lexical/character score.

        Exact word overlap dominates, character n-grams break ties and catch
        inflected forms, so ``проверки`` still finds ``проверка``. The result is
        deterministic: equal scores fall back to the newest row.
        """
        self.init()
        if not 0.0 <= float(min_score) <= 1.0:
            raise ValueError("min_score must be between 0 and 1")
        tokens = {token.lower() for token in _WORD.findall(query or "")}
        rows = self.recall(limit=scan_limit, project_id=project_id)
        if not tokens:
            return rows[:limit]
        query_vector = embed(query)
        scored: list[tuple[float, int, dict[str, Any]]] = []
        for row in rows:
            score = hybrid_score(query, row["content"], tokens, query_vector)
            if score >= float(min_score):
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
        alternatives: str = "",
        rationale: str = "",
        supersedes: int | None = None,
    ) -> int:
        """Append a decision, optionally replacing one in the same project.

        Decisions are append-only: a reversal is a new row plus a pointer, never
        an edit. Both halves happen in one transaction, so a failure cannot leave
        a decision marked superseded by a row that was never written.
        """
        self.init()
        text = redact_secrets(decision).strip()
        if not text:
            raise ValueError("decision must be a non-empty string")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                if supersedes is not None:
                    target = db.execute(
                        "SELECT project_id, status FROM brain_decisions WHERE id=?",
                        (int(supersedes),),
                    ).fetchone()
                    if target is None:
                        raise KeyError(supersedes)
                    if target["project_id"] != project_id:
                        raise ValueError("a decision can only be superseded in its own project")
                    if target["status"] != "active":
                        raise ValueError(f"decision {supersedes} is already {target['status']}")
                cur = db.execute(
                    """
                    INSERT INTO brain_decisions(project_id, task_id, domain, decision, reason,
                                                expected_value, alternatives, rationale, created)
                    VALUES(?,?,?,?,?,?,?,?,?)
                    """,
                    (project_id, task_id, domain, text[:2000],
                     redact_secrets(reason)[:4000], float(expected_value),
                     redact_secrets(alternatives)[:4000],
                     redact_secrets(rationale)[:4000], self._now()),
                )
                decision_id = int(cur.lastrowid)
                if supersedes is not None:
                    db.execute(
                        "UPDATE brain_decisions SET status='superseded', superseded_by=?, updated=? "
                        "WHERE id=?",
                        (decision_id, self._now(), int(supersedes)),
                    )
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise
            return decision_id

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

    def list_decisions(self, project_id: str, limit: int = 100,
                       include_superseded: bool = True) -> list[dict[str, Any]]:
        """Newest first; `include_superseded=False` gives the standing decisions."""
        self.init()
        sql = "SELECT * FROM brain_decisions WHERE project_id=?"
        if not include_superseded:
            sql += " AND status='active'"
        sql += " ORDER BY id DESC LIMIT ?"
        with self._connect() as db:
            rows = db.execute(sql, (project_id, int(limit))).fetchall()
        return [dict(row) for row in rows]

    def get_decision(self, project_id: str, decision_id: int) -> dict[str, Any]:
        self.init()
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM brain_decisions WHERE project_id=? AND id=?",
                (project_id, int(decision_id)),
            ).fetchone()
        if row is None:
            raise KeyError(decision_id)
        return dict(row)

    def request_approval(self, action: str, details: str, domain: str = "general",
                         project_id: str = "general", ttl_seconds: int = 86400) -> str:
        """Create an approval request through the canonical atomic gate."""
        from .store import BrainStore

        store = BrainStore(self.db_path)
        store.get_project(project_id)
        approval_id = f"mem-{uuid.uuid4().hex[:16]}"
        payload = {"domain": domain, "details": str(details)[:2000]}
        store.request_approval(project_id, approval_id, action, payload,
                               ttl_seconds=ttl_seconds, requested_by="agent")
        return approval_id

    def list_approvals(self, status: str = "pending", limit: int = 50,
                       project_id: str = "general") -> list[dict[str, Any]]:
        from .store import BrainStore

        return BrainStore(self.db_path).list_approvals(project_id, status=status,
                                                       limit=limit)

    def add_spec(self, project_id: str, kind: str, title: Any, detail: Any = "",
                 ref: Any = "", evidence: Any = "") -> int:
        """Record a requirement, a constraint, or a rejected option."""
        self.init()
        if kind not in _SPEC_KINDS:
            raise ValueError(f"kind must be one of {_SPEC_KINDS}")
        clean_title = redact_secrets(str(title)).strip()[:500]
        if not clean_title:
            raise ValueError("title is required")
        clean_detail = redact_secrets(str(detail or "")).strip()[:4000]
        now = self._now()
        with self._connect() as db:
            cur = db.execute(
                "INSERT INTO brain_project_specs(project_id, kind, title, detail,"
                " status, ref, evidence, created, updated)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (project_id, kind, clean_title, clean_detail,
                 _SPEC_DEFAULT_STATUS[kind], str(ref or "").strip()[:100],
                 str(evidence or "").strip()[:2000], now, now),
            )
            return int(cur.lastrowid)

    def get_spec(self, project_id: str, record_id: int) -> dict[str, Any]:
        self.init()
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM brain_project_specs WHERE id=? AND project_id=?",
                (int(record_id), project_id),
            ).fetchone()
        if row is None:
            raise KeyError(record_id)
        return dict(row)

    def add_requirement(self, project_id: str, title: Any, detail: Any = "") -> int:
        return self.add_spec(project_id, "requirement", title, detail)

    def add_constraint(self, project_id: str, title: Any, detail: Any = "") -> int:
        return self.add_spec(project_id, "constraint", title, detail)

    def reject_option(self, project_id: str, option: Any, reason: Any = "") -> int:
        return self.add_spec(project_id, "rejected_option", option, reason)

    def add_milestone(self, project_id: str, title: Any, detail: Any = "") -> int:
        return self.add_spec(project_id, "milestone", title, detail)

    def add_acceptance_criterion(self, project_id: str, title: Any,
                                 detail: Any = "") -> int:
        return self.add_spec(project_id, "acceptance_criterion", title, detail)

    def ask_question(self, project_id: str, question: Any, detail: Any = "") -> int:
        return self.add_spec(project_id, "question", question, detail)

    def list_open_questions(self, project_id: str) -> list[dict[str, Any]]:
        return self.list_spec(project_id, kind="question", status="open")

    def list_spec(self, project_id: str, kind: str | None = None,
                  status: str | None = None) -> list[dict[str, Any]]:
        self.init()
        if kind is not None and kind not in _SPEC_KINDS:
            raise ValueError(f"kind must be one of {_SPEC_KINDS}")
        clauses = ["project_id=?"]
        params: list[Any] = [project_id]
        if kind is not None:
            clauses.append("kind=?")
            params.append(kind)
        if status is not None:
            clauses.append("status=?")
            params.append(status)
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM brain_project_specs WHERE "
                + " AND ".join(clauses) + " ORDER BY id",
                tuple(params),
            ).fetchall()
        return [dict(row) for row in rows]

    def set_spec_status(self, project_id: str, record_id: int, status: str,
                        evidence: Any = "") -> dict[str, Any]:
        self.init()
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM brain_project_specs WHERE id=? AND project_id=?",
                (int(record_id), project_id),
            ).fetchone()
            if row is None:
                raise KeyError(record_id)
            allowed = _SPEC_STATUSES[row["kind"]]
            if status not in allowed:
                raise ValueError(f"status for {row['kind']} must be one of "
                                 f"{sorted(allowed)}")
            clean_evidence = str(evidence or "").strip()[:2000]
            db.execute(
                "UPDATE brain_project_specs SET status=?, evidence=?, updated=?"
                " WHERE id=?",
                (status, clean_evidence or str(row["evidence"] or ""),
                 self._now(), int(record_id)),
            )
        updated = dict(row)
        updated["status"] = status
        if clean_evidence:
            updated["evidence"] = clean_evidence
        return updated

    def resolve_question(self, project_id: str, record_id: int,
                         answer: Any) -> dict[str, Any]:
        """Answer a question in one write, so answer and status cannot diverge."""
        self.init()
        text = str(answer or "").strip()[:4000]
        if not text:
            raise ValueError("answer must be a non-empty string")
        with self._connect() as db:
            row = db.execute(
                "SELECT kind, status FROM brain_project_specs"
                " WHERE id=? AND project_id=?",
                (int(record_id), project_id),
            ).fetchone()
            if row is None:
                raise KeyError(record_id)
            if row["kind"] != "question":
                raise ValueError(f"record {record_id} is a {row['kind']}, "
                                 "not a question")
            if row["status"] != "open":
                raise ValueError(f"question {record_id} is {row['status']}, "
                                 "not open")
            db.execute(
                "UPDATE brain_project_specs"
                " SET status='answered', resolution=?, updated=? WHERE id=?",
                (text, self._now(), int(record_id)),
            )
        return {"id": int(record_id), "status": "answered", "resolution": text}

    def project_brief(self, project_id: str, query: str = "",
                      memory_limit: int = 5) -> dict[str, Any]:
        """Compact project context for planning and agent prompts."""
        return {
            "requirements": self.list_spec(project_id, kind="requirement"),
            "constraints": self.list_spec(project_id, kind="constraint"),
            "rejected_options": self.list_spec(project_id, kind="rejected_option"),
            "milestones": self.list_spec(project_id, kind="milestone"),
            "acceptance_criteria": self.list_spec(project_id,
                                                  kind="acceptance_criterion"),
            "open_questions": self.list_open_questions(project_id),
            "decisions": self.list_decisions(project_id, limit=5),
            "memory": self.recall_relevant(project_id, query, limit=memory_limit),
        }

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
            specs = [dict(row) for row in db.execute(
                "SELECT * FROM brain_project_specs WHERE project_id=? ORDER BY id",
                (project_id,),
            )]
        return {
            "project_id": project_id,
            "exported_at": self._now(),
            "memory": redact_mapping(memory),
            "decisions": redact_mapping(decisions),
            "specs": redact_mapping(specs),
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
            specs = db.execute(
                "DELETE FROM brain_project_specs WHERE project_id=?", (project_id,)
            ).rowcount
        return {"memory": int(memory), "decisions": int(decisions), "specs": int(specs)}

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
            specs = db.execute(
                "SELECT COUNT(*) AS total FROM brain_project_specs WHERE project_id=?",
                (project_id,),
            ).fetchone()["total"]
        return {"memory": int(memory), "decisions": int(decisions), "specs": int(specs)}

    def to_json(self, project_id: str) -> str:
        return json.dumps(self.export_project(project_id), ensure_ascii=False,
                          sort_keys=True, default=str)
