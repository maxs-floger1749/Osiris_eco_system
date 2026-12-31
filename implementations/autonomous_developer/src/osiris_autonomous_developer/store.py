"""Durable task state and append-only audit log (SQLite, stdlib only)."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any


class StateStore:
    def __init__(self, database: str | Path):
        self.database = str(database)
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        return db

    def _initialize(self) -> None:
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN
                      ('queued','in_progress','blocked','completed','cancelled')),
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    details_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS audit_events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp REAL NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE
                );
                CREATE TABLE IF NOT EXISTS runtime_control (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS task_attempts (
                    task_id TEXT PRIMARY KEY REFERENCES tasks(task_id) ON DELETE CASCADE,
                    attempt_count INTEGER NOT NULL CHECK(attempt_count > 0)
                );
                CREATE TABLE IF NOT EXISTS task_leases (
                    task_id TEXT PRIMARY KEY REFERENCES tasks(task_id) ON DELETE CASCADE,
                    lease_owner TEXT NOT NULL,
                    lease_expires_at REAL NOT NULL,
                    attempt_count INTEGER NOT NULL DEFAULT 1 CHECK(attempt_count > 0),
                    fencing_token INTEGER NOT NULL DEFAULT 0 CHECK(fencing_token >= 0)
                );
                CREATE TABLE IF NOT EXISTS approvals (
                    approval_id TEXT PRIMARY KEY,
                    action TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN
                      ('pending','approved','rejected','expired','consumed')),
                    requested_at REAL NOT NULL,
                    decided_at REAL,
                    decided_by TEXT,
                    decision_note TEXT NOT NULL DEFAULT ''
                );
                INSERT OR IGNORE INTO runtime_control(key, value)
                    VALUES ('kill_switch', 'disabled');
                INSERT OR IGNORE INTO runtime_control(key, value)
                    VALUES ('next_fencing_token', '0');
            """)
            columns = {row['name'] for row in db.execute('PRAGMA table_info(task_leases)')}
            if 'fencing_token' not in columns:
                db.execute('ALTER TABLE task_leases ADD COLUMN fencing_token INTEGER NOT NULL DEFAULT 0')

    def add_task(self, task_id: str, title: str, details: dict[str, Any] | None = None) -> None:
        if not task_id.strip() or not title.strip():
            raise ValueError("task_id and title are required")
        now = time.time()
        payload = {"task_id": task_id, "title": title}
        with self._connect() as db:
            db.execute(
                "INSERT INTO tasks(task_id,title,status,created_at,updated_at,details_json) "
                "VALUES(?,?,?,?,?,?)",
                (task_id, title, "queued", now, now,
                 json.dumps(details or {}, sort_keys=True)),
            )
            self._append_event(db, "task_queued", payload)

    def next_queued_task(self) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM tasks WHERE status='queued' ORDER BY created_at, task_id LIMIT 1"
            ).fetchone()
            return dict(row) if row else None

    def claim_next_task(self, owner: str, lease_seconds: int = 300,
                        max_attempts: int = 3) -> dict[str, Any] | None:
        """Atomically claim one queued task with an expiring lease."""
        if not owner.strip():
            raise ValueError("owner is required")
        if not 10 <= lease_seconds <= 86400:
            raise ValueError("lease_seconds must be between 10 and 86400")
        if not 1 <= max_attempts <= 20:
            raise ValueError("max_attempts must be between 1 and 20")
        now = time.time()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            control = db.execute(
                "SELECT value FROM runtime_control WHERE key='kill_switch'"
            ).fetchone()
            if control is None or control["value"] != "enabled":
                raise PermissionError("kill switch is disabled; task claims are blocked")
            expired = db.execute(
                "SELECT task_id, attempt_count FROM task_leases WHERE lease_expires_at <= ?",
                (now,),
            ).fetchall()
            for lease in expired:
                task_id = lease["task_id"]
                if lease["attempt_count"] >= max_attempts:
                    db.execute(
                        "UPDATE tasks SET status='blocked', updated_at=? WHERE task_id=? "
                        "AND status='in_progress'", (now, task_id)
                    )
                    self._append_event(db, "task_lease_exhausted", {
                        "task_id": task_id, "attempt_count": lease["attempt_count"]
                    })
                else:
                    db.execute(
                        "UPDATE tasks SET status='queued', updated_at=? WHERE task_id=? "
                        "AND status='in_progress'", (now, task_id)
                    )
                    self._append_event(db, "task_lease_expired", {"task_id": task_id})
                db.execute("DELETE FROM task_leases WHERE task_id=?", (task_id,))
            row = db.execute(
                "SELECT * FROM tasks WHERE status='queued' ORDER BY created_at, task_id LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            previous = db.execute(
                "SELECT attempt_count FROM task_attempts WHERE task_id=?", (row["task_id"],)
            ).fetchone()
            attempt = (previous["attempt_count"] + 1) if previous else 1
            db.execute(
                "INSERT INTO task_attempts(task_id,attempt_count) VALUES(?,?) "
                "ON CONFLICT(task_id) DO UPDATE SET attempt_count=excluded.attempt_count",
                (row["task_id"], attempt),
            )
            db.execute(
                "UPDATE tasks SET status='in_progress', updated_at=? WHERE task_id=?",
                (now, row["task_id"]),
            )
            token_row = db.execute(
                "SELECT value FROM runtime_control WHERE key='next_fencing_token'"
            ).fetchone()
            fencing_token = int(token_row["value"]) + 1
            db.execute(
                "UPDATE runtime_control SET value=? WHERE key='next_fencing_token'",
                (str(fencing_token),),
            )
            db.execute(
                "INSERT INTO task_leases(task_id,lease_owner,lease_expires_at,attempt_count,fencing_token) "
                "VALUES(?,?,?,?,?)",
                (row["task_id"], owner, now + lease_seconds, attempt, fencing_token),
            )
            self._append_event(db, "task_leased", {
                "task_id": row["task_id"], "owner": owner,
                "lease_expires_at": now + lease_seconds, "attempt": attempt,
                "fencing_token": fencing_token
            })
            result = dict(row)
            result.update({"status": "in_progress", "lease_owner": owner,
                           "lease_expires_at": now + lease_seconds,
                           "attempt_count": attempt, "fencing_token": fencing_token})
            return result

    def assert_active_lease(self, task_id: str, owner: str, fencing_token: int) -> None:
        """Fail closed unless the worker still owns a live lease and the kill switch is on.

        The token identifies one lease generation. A newer claim invalidates
        every older token. External resources must still enforce the token at
        their own write boundary; this method protects state-store operations.
        """
        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("task_id is required")
        if not isinstance(owner, str) or not owner.strip():
            raise ValueError("owner is required")
        if type(fencing_token) is not int or fencing_token < 1:
            raise ValueError("a positive fencing_token is required")
        now = time.time()
        with self._connect() as db:
            control = db.execute(
                "SELECT value FROM runtime_control WHERE key='kill_switch'"
            ).fetchone()
            if control is None or control["value"] != "enabled":
                raise PermissionError("kill switch is disabled; worker side effects are blocked")
            lease = db.execute(
                "SELECT 1 FROM task_leases WHERE task_id=? AND lease_owner=? "
                "AND fencing_token=? AND lease_expires_at>?",
                (task_id, owner, fencing_token, now),
            ).fetchone()
            if lease is None:
                raise PermissionError("worker does not hold an active lease")

    def renew_task_lease(self, task_id: str, owner: str, fencing_token: int,
                         lease_seconds: int = 300) -> None:
        if not owner.strip() or not 10 <= lease_seconds <= 86400:
            raise ValueError("valid owner and lease duration are required")
        if type(fencing_token) is not int or fencing_token < 1:
            raise ValueError("a positive fencing_token is required")
        now = time.time()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            control = db.execute("SELECT value FROM runtime_control WHERE key='kill_switch'").fetchone()
            if control is None or control["value"] != "enabled":
                raise PermissionError("kill switch is disabled; lease renewal is blocked")
            cur = db.execute(
                "UPDATE task_leases SET lease_expires_at=? WHERE task_id=? "
                "AND lease_owner=? AND fencing_token=? AND lease_expires_at>?",
                (now + lease_seconds, task_id, owner, fencing_token, now),
            )
            if cur.rowcount != 1:
                raise ValueError("active task lease not found for owner")
            self._append_event(db, "task_lease_renewed", {
                "task_id": task_id, "owner": owner, "fencing_token": fencing_token,
                "lease_expires_at": now + lease_seconds
            })

    def finish_leased_task(self, task_id: str, owner: str, fencing_token: int,
                           status: str, note: str = "") -> None:
        """Finish a task atomically while the kill switch and lease remain valid."""
        if status not in {"queued", "blocked", "completed", "cancelled"}:
            raise ValueError("unsupported final task status")
        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("task_id is required")
        if not isinstance(owner, str) or not owner.strip():
            raise ValueError("owner is required")
        if type(fencing_token) is not int or fencing_token < 1:
            raise ValueError("a positive fencing_token is required")
        now = time.time()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            control = db.execute(
                "SELECT value FROM runtime_control WHERE key='kill_switch'"
            ).fetchone()
            if control is None or control["value"] != "enabled":
                raise PermissionError("kill switch is disabled; task completion is blocked")
            lease = db.execute(
                "SELECT 1 FROM task_leases WHERE task_id=? AND lease_owner=? "
                "AND fencing_token=? AND lease_expires_at>?",
                (task_id, owner, fencing_token, now)
            ).fetchone()
            if lease is None:
                raise PermissionError("active task lease not found for owner")
            cur = db.execute(
                "UPDATE tasks SET status=?, updated_at=? "
                "WHERE task_id=? AND status='in_progress'",
                (status, now, task_id),
            )
            if cur.rowcount != 1:
                raise ValueError("task is not in progress")
            db.execute(
                "DELETE FROM task_leases WHERE task_id=? AND lease_owner=? AND fencing_token=?",
                (task_id, owner, fencing_token),
            )
            self._append_event(db, "task_lease_finished", {
                "task_id": task_id, "owner": owner, "fencing_token": fencing_token,
                "status": status, "note": note
            })

    def set_task_status(self, task_id: str, status: str, note: str = "") -> None:
        allowed = {"queued", "in_progress", "blocked", "completed", "cancelled"}
        if status not in allowed:
            raise ValueError("unsupported task status")
        now = time.time()
        with self._connect() as db:
            cur = db.execute(
                "UPDATE tasks SET status=?, updated_at=? WHERE task_id=?",
                (status, now, task_id),
            )
            if cur.rowcount != 1:
                raise KeyError(task_id)
            self._append_event(db, "task_status_changed",
                               {"task_id": task_id, "status": status, "note": note})

    def request_approval(self, approval_id: str, action: str,
                         details: dict[str, Any]) -> None:
        if not approval_id.strip() or not action.strip():
            raise ValueError("approval_id and action are required")
        now = time.time()
        payload = {"approval_id": approval_id, "action": action}
        with self._connect() as db:
            db.execute(
                "INSERT INTO approvals(approval_id,action,details_json,status,requested_at) "
                "VALUES(?,?,?,'pending',?)",
                (approval_id, action, json.dumps(details, sort_keys=True), now),
            )
            self._append_event(db, "approval_requested", payload)

    def decide_approval(self, approval_id: str, approved: bool,
                        decided_by: str, note: str = "") -> None:
        if not decided_by.strip():
            raise ValueError("decided_by is required")
        status = "approved" if approved else "rejected"
        with self._connect() as db:
            cur = db.execute(
                "UPDATE approvals SET status=?, decided_at=?, decided_by=?, "
                "decision_note=? WHERE approval_id=? AND status='pending'",
                (status, time.time(), decided_by, note, approval_id),
            )
            if cur.rowcount != 1:
                raise ValueError("approval does not exist or is no longer pending")
            self._append_event(db, "approval_decided", {
                "approval_id": approval_id, "status": status,
                "decided_by": decided_by, "note": note,
            })

    def consume_approval(self, approval_id: str, action: str,
                         consumed_by: str) -> None:
        if not consumed_by.strip():
            raise ValueError("consumed_by is required")
        with self._connect() as db:
            cur = db.execute(
                "UPDATE approvals SET status='consumed', decided_at=?, "
                "decision_note=decision_note || ? "
                "WHERE approval_id=? AND action=? AND status='approved'",
                (time.time(), f" | consumed by {consumed_by}", approval_id, action),
            )
            if cur.rowcount != 1:
                raise ValueError("matching approved request not found or already consumed")
            self._append_event(db, "approval_consumed", {
                "approval_id": approval_id, "action": action,
                "consumed_by": consumed_by,
            })

    def list_approvals(self, status: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as db:
            if status is None:
                rows = db.execute("SELECT * FROM approvals ORDER BY requested_at")
            else:
                if status not in {"pending", "approved", "rejected", "expired", "consumed"}:
                    raise ValueError("unsupported approval status")
                rows = db.execute(
                    "SELECT * FROM approvals WHERE status=? ORDER BY requested_at",
                    (status,),
                )
            return [dict(row) for row in rows]

    def is_enabled(self) -> bool:
        with self._connect() as db:
            row = db.execute(
                "SELECT value FROM runtime_control WHERE key='kill_switch'"
            ).fetchone()
            return bool(row and row["value"] == "enabled")

    def set_enabled(self, enabled: bool) -> None:
        value = "enabled" if enabled else "disabled"
        with self._connect() as db:
            db.execute(
                "INSERT INTO runtime_control(key,value) VALUES('kill_switch',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (value,),
            )
            self._append_event(db, "runtime_control_changed", {"kill_switch": value})

    def audit_events(self) -> list[dict[str, Any]]:
        with self._connect() as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM audit_events ORDER BY sequence"
            )]

    def verify_audit_chain(self) -> bool:
        """Recompute every event hash and verify the previous-hash links."""
        previous_hash = "GENESIS"
        for event in self.audit_events():
            if event["previous_hash"] != previous_hash:
                return False
            material = (
                f'{event["timestamp"]}|{event["event_type"]}|'
                f'{event["payload_json"]}|{previous_hash}'
            )
            expected = hashlib.sha256(material.encode("utf-8")).hexdigest()
            if event["event_hash"] != expected:
                return False
            previous_hash = event["event_hash"]
        return True

    @staticmethod
    def _append_event(db: sqlite3.Connection, event_type: str,
                      payload: dict[str, Any]) -> None:
        previous = db.execute(
            "SELECT event_hash FROM audit_events ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
        previous_hash = previous["event_hash"] if previous else "GENESIS"
        timestamp = time.time()
        payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        material = f"{timestamp}|{event_type}|{payload_json}|{previous_hash}"
        event_hash = hashlib.sha256(material.encode("utf-8")).hexdigest()
        db.execute(
            "INSERT INTO audit_events(timestamp,event_type,payload_json,previous_hash,event_hash) "
            "VALUES(?,?,?,?,?)",
            (timestamp, event_type, payload_json, previous_hash, event_hash),
        )
