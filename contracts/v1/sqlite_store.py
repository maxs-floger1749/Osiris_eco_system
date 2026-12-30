from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from .approvals import ApprovalGateError
from .schema import (
    SCHEMA_VERSION,
    ApprovalRecord,
    ApprovalStatus,
    TaskEnvelope,
    TaskState,
    utc_now_iso,
)


class SqliteApprovalStore:
    """SQLite-backed approval ledger preserving scope, principal, expiry, and revocation checks."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=20)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS approvals_v1 (
                    approval_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    action_scope TEXT NOT NULL,
                    requester_principal_id TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    decided_by TEXT,
                    decided_at TEXT,
                    schema_version TEXT NOT NULL
                )
                """
            )

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> ApprovalRecord:
        return ApprovalRecord(
            approval_id=row["approval_id"],
            task_id=row["task_id"],
            action_scope=row["action_scope"],
            requester_principal_id=row["requester_principal_id"],
            expires_at=row["expires_at"],
            status=ApprovalStatus(row["status"]),
            reason=row["reason"],
            decided_by=row["decided_by"],
            decided_at=row["decided_at"],
            schema_version=row["schema_version"],
        )

    def submit(self, record: ApprovalRecord) -> ApprovalRecord:
        existing = self.get(record.approval_id)
        if existing is not None:
            return existing
        with self._connect() as db:
            db.execute(
                """
                INSERT INTO approvals_v1(
                    approval_id, task_id, action_scope, requester_principal_id,
                    expires_at, status, reason, decided_by, decided_at, schema_version
                ) VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    record.approval_id,
                    record.task_id,
                    record.action_scope,
                    record.requester_principal_id,
                    record.expires_at,
                    record.status.value,
                    record.reason,
                    record.decided_by,
                    record.decided_at,
                    record.schema_version or SCHEMA_VERSION,
                ),
            )
        return record

    def get(self, approval_id: str) -> ApprovalRecord | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM approvals_v1 WHERE approval_id = ?",
                (approval_id,),
            ).fetchone()
        return self._row_to_record(row) if row else None

    def _save(self, record: ApprovalRecord) -> ApprovalRecord:
        with self._connect() as db:
            db.execute(
                """
                UPDATE approvals_v1
                SET status = ?, reason = ?, decided_by = ?, decided_at = ?
                WHERE approval_id = ?
                """,
                (record.status.value, record.reason, record.decided_by, record.decided_at, record.approval_id),
            )
        return record

    def decide(
        self,
        approval_id: str,
        approve: bool,
        decided_by: str,
        reason: str = "",
        now_iso: str | None = None,
    ) -> ApprovalRecord:
        rec = self.get(approval_id)
        if rec is None:
            raise ApprovalGateError(f"Unknown approval_id: {approval_id}")
        now = datetime.fromisoformat((now_iso or utc_now_iso()).replace("Z", "+00:00"))
        exp = datetime.fromisoformat(rec.expires_at.replace("Z", "+00:00"))
        if now >= exp:
            expired = replace(rec, status=ApprovalStatus.EXPIRED, decided_by=decided_by, decided_at=utc_now_iso(), reason=reason or "expired")
            return self._save(expired)
        status = ApprovalStatus.APPROVED if approve else ApprovalStatus.REJECTED
        updated = replace(rec, status=status, decided_by=decided_by, decided_at=utc_now_iso(), reason=reason)
        return self._save(updated)

    def revoke(self, approval_id: str, revoked_by: str, reason: str = "revoked") -> ApprovalRecord:
        rec = self.get(approval_id)
        if rec is None:
            raise ApprovalGateError(f"Unknown approval_id: {approval_id}")
        revoked = replace(rec, status=ApprovalStatus.REJECTED, decided_by=revoked_by, decided_at=utc_now_iso(), reason=reason)
        return self._save(revoked)

    def revalidate_for_execution(
        self,
        approval_id: str,
        task_id: str,
        expected_scope: str,
        principal_id: str,
        now_iso: str | None = None,
    ) -> ApprovalRecord:
        rec = self.get(approval_id)
        if rec is None:
            raise ApprovalGateError("Approval record not found")
        if rec.task_id != task_id:
            raise ApprovalGateError("Approval task_id mismatch")
        if rec.action_scope != expected_scope:
            raise ApprovalGateError("Approval action_scope mismatch")
        if rec.requester_principal_id != principal_id:
            raise ApprovalGateError("Approval requester mismatch")
        now = datetime.fromisoformat((now_iso or utc_now_iso()).replace("Z", "+00:00"))
        exp = datetime.fromisoformat(rec.expires_at.replace("Z", "+00:00"))
        if now >= exp:
            expired = replace(rec, status=ApprovalStatus.EXPIRED, decided_at=utc_now_iso(), reason="expired_on_revalidate")
            self._save(expired)
            raise ApprovalGateError("Approval expired")
        if rec.status is not ApprovalStatus.APPROVED:
            raise ApprovalGateError(f"Approval status is {rec.status.value}")
        return rec


class SqliteTaskQueue:
    """SQLite-backed idempotent task ledger keyed by idempotency_key."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=20)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks_v1 (
                    task_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    capability TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    state TEXT NOT NULL,
                    max_retries INTEGER NOT NULL,
                    attempt INTEGER NOT NULL,
                    schema_version TEXT NOT NULL
                )
                """
            )

    @staticmethod
    def _row_to_task(row: sqlite3.Row) -> TaskEnvelope:
        payload: Dict[str, Any] = json.loads(row["payload_json"])
        return TaskEnvelope(
            task_id=row["task_id"],
            project_id=row["project_id"],
            idempotency_key=row["idempotency_key"],
            capability=row["capability"],
            payload=payload,
            state=TaskState(row["state"]),
            max_retries=int(row["max_retries"]),
            attempt=int(row["attempt"]),
            schema_version=row["schema_version"],
        )

    def enqueue(self, task: TaskEnvelope) -> tuple[TaskEnvelope, bool]:
        with self._connect() as db:
            existing = db.execute(
                "SELECT * FROM tasks_v1 WHERE idempotency_key = ?",
                (task.idempotency_key,),
            ).fetchone()
            if existing is not None:
                return self._row_to_task(existing), False
            db.execute(
                """
                INSERT INTO tasks_v1(
                    task_id, project_id, idempotency_key, capability,
                    payload_json, state, max_retries, attempt, schema_version
                ) VALUES (?,?,?,?,?,?,?,?,?)
                """,
                (
                    task.task_id,
                    task.project_id,
                    task.idempotency_key,
                    task.capability,
                    json.dumps(task.payload, ensure_ascii=False, sort_keys=True),
                    task.state.value,
                    int(task.max_retries),
                    int(task.attempt),
                    task.schema_version or SCHEMA_VERSION,
                ),
            )
        return task, True

    def get(self, task_id: str) -> TaskEnvelope | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM tasks_v1 WHERE task_id = ?", (task_id,)).fetchone()
        return self._row_to_task(row) if row else None

    def transition(self, task_id: str, next_state: TaskState, increment_attempt: bool = False) -> TaskEnvelope:
        task = self.get(task_id)
        if task is None:
            raise KeyError(f"Unknown task_id: {task_id}")
        attempt = task.attempt + 1 if increment_attempt else task.attempt
        updated = replace(task, state=next_state, attempt=attempt)
        with self._connect() as db:
            db.execute(
                "UPDATE tasks_v1 SET state = ?, attempt = ? WHERE task_id = ?",
                (updated.state.value, updated.attempt, task_id),
            )
        return updated

    def list_by_state(self, state: TaskState) -> List[TaskEnvelope]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM tasks_v1 WHERE state = ?", (state.value,)).fetchall()
        return [self._row_to_task(r) for r in rows]
