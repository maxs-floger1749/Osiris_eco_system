"""Revision-based document sync between OSIRIS devices.

Every write carries the revision it was based on. A stale base is a conflict,
never a silent overwrite, and the operator resolves it explicitly. Operations
are idempotent by ``op_id`` so a retried request cannot double-apply, and a
revoked device loses write access immediately.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
from contextlib import contextmanager
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from .sync_crypto import (KEY_BYTES, InvalidTag, decrypt, document_aad,
                          encrypt, is_encrypted, master_key_from_secret,
                          project_key)

MAX_PAYLOAD_BYTES = 256_000
RESOLUTIONS = ("server", "client")
OUTBOX_STATES = ("pending", "applied", "conflict", "rejected", "superseded")
MAX_OUTBOX_ATTEMPTS = 5
DEFAULT_TOKEN_TTL_SECONDS = 30 * 24 * 3600


class SyncConflict(RuntimeError):
    """The client wrote from a stale revision."""

    def __init__(self, message: str, *, server_revision: int,
                 server_payload: Any) -> None:
        super().__init__(message)
        self.server_revision = server_revision
        self.server_payload = server_payload


@dataclass(frozen=True)
class ApplyResult:
    status: str
    revision: int
    duplicate: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "revision": self.revision,
                "duplicate": self.duplicate}


def _encode(payload: Any) -> str:
    try:
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"payload is not JSON serialisable: {exc}") from exc
    if len(encoded.encode("utf-8")) > MAX_PAYLOAD_BYTES:
        raise ValueError(f"payload exceeds {MAX_PAYLOAD_BYTES} bytes")
    return encoded


class SyncStore:
    """Documents, revisions, devices and the operation log."""

    def __init__(self, db_path: Path | str, *,
                 crypto_key: bytes | None = None) -> None:
        self.db_path = Path(db_path)
        self.crypto_key = crypto_key
        self._initialized = False

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    # -------------------------------------------------------------- storage
    def _store_payload(self, project_id: str, doc_id: str, encoded: str) -> str:
        """Encrypt a JSON document when a sync key is configured."""
        if self.crypto_key is None:
            return encoded
        return encrypt(project_key(self.crypto_key, project_id),
                       encoded.encode("utf-8"),
                       aad=document_aad(project_id, doc_id))

    def _load_payload(self, project_id: str, doc_id: str, stored: str) -> Any:
        if not is_encrypted(stored):
            return json.loads(stored)
        if self.crypto_key is None:
            raise InvalidTag(
                "document is encrypted but no sync key is configured; "
                "set OSIRIS_SYNC_KEY")
        plain = decrypt(project_key(self.crypto_key, project_id), stored,
                        aad=document_aad(project_id, doc_id))
        return json.loads(plain.decode("utf-8"))

    def encrypt_at_rest(self) -> dict[str, int]:
        """Encrypt documents and operation records written before encryption was on."""
        if self.crypto_key is None:
            raise ValueError("no sync key configured; set OSIRIS_SYNC_KEY")
        encrypted = 0
        already = 0
        self.init()
        with self._connect() as db:
            rows = db.execute(
                "SELECT project_id, doc_id, payload_json FROM sync_documents"
            ).fetchall()
            for row in rows:
                if is_encrypted(row["payload_json"]):
                    already += 1
                    continue
                db.execute(
                    "UPDATE sync_documents SET payload_json=? WHERE project_id=? AND doc_id=?",
                    (self._store_payload(row["project_id"], row["doc_id"],
                                         row["payload_json"]),
                     row["project_id"], row["doc_id"]))
                encrypted += 1
            ops = db.execute(
                "SELECT op_id, project_id, doc_id, payload_json FROM sync_ops"
            ).fetchall()
            for row in ops:
                if is_encrypted(row["payload_json"]):
                    continue
                db.execute("UPDATE sync_ops SET payload_json=? WHERE op_id=?",
                           (self._store_payload(row["project_id"], row["doc_id"],
                                                row["payload_json"]),
                            row["op_id"]))
                encrypted += 1
        return {"encrypted": encrypted, "already_encrypted": already}

    def rotate_key(self, old_key: bytes | str | None, *,
                   dry_run: bool = False) -> dict[str, Any]:
        """Re-encrypt every stored payload from ``old_key`` to the current key.

        The new key is the one this store was opened with. Nothing is written
        unless every row decrypts with the old key and re-decrypts with the new
        one, and the whole rewrite happens in one transaction, so a half-rotated
        database is not a reachable state. Plaintext rows are counted, never
        touched: starting encryption is `encrypt_at_rest`, not rotation.
        """
        if self.crypto_key is None:
            raise ValueError("no new sync key configured; set OSIRIS_SYNC_KEY"
                             " to the new key before rotating")
        if old_key is None or (isinstance(old_key, str) and not old_key.strip()):
            raise ValueError("the old sync key is required to rotate")
        old_master = (master_key_from_secret(old_key) if isinstance(old_key, str)
                      else bytes(old_key))
        if len(old_master) != KEY_BYTES:
            raise ValueError(f"old key must be {KEY_BYTES} bytes")
        if old_master == self.crypto_key:
            raise ValueError("the new key is the same as the old one")
        self.init()

        documents: list[tuple[str, str, str]] = []
        operations: list[tuple[str, str]] = []
        plaintext_left = 0
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for row in db.execute("SELECT project_id, doc_id, payload_json"
                                  " FROM sync_documents").fetchall():
                if not is_encrypted(row["payload_json"]):
                    plaintext_left += 1
                    continue
                documents.append((
                    row["project_id"], row["doc_id"],
                    self._rekey(row["project_id"], row["doc_id"],
                                row["payload_json"], old_master)))
            for row in db.execute("SELECT op_id, project_id, doc_id, payload_json"
                                  " FROM sync_ops").fetchall():
                if not is_encrypted(row["payload_json"]):
                    plaintext_left += 1
                    continue
                operations.append((
                    row["op_id"],
                    self._rekey(row["project_id"], row["doc_id"],
                                row["payload_json"], old_master)))
            if not dry_run:
                for project_id, doc_id, blob in documents:
                    db.execute("UPDATE sync_documents SET payload_json=?"
                               " WHERE project_id=? AND doc_id=?",
                               (blob, project_id, doc_id))
                for op_id, blob in operations:
                    db.execute("UPDATE sync_ops SET payload_json=? WHERE op_id=?",
                               (blob, op_id))
            db.execute("COMMIT")
        return {"documents": len(documents), "operations": len(operations),
                "plaintext_left": plaintext_left, "dry_run": bool(dry_run),
                "rotated": not dry_run}

    def _rekey(self, project_id: str, doc_id: str, blob: str,
               old_master: bytes) -> str:
        """Decrypt with the old key, prove the new one reads it back, return it."""
        aad = document_aad(project_id, doc_id)
        plain = decrypt(project_key(old_master, project_id), blob, aad=aad)
        fresh = encrypt(project_key(self.crypto_key, project_id), plain, aad=aad)
        if decrypt(project_key(self.crypto_key, project_id), fresh, aad=aad) != plain:
            raise InvalidTag(f"re-encryption of {project_id}/{doc_id} did not"
                             " round-trip; nothing was written")
        return fresh

    def init(self) -> None:
        if self._initialized:
            return
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS sync_documents (
                    project_id TEXT NOT NULL,
                    doc_id TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    updated_by TEXT NOT NULL,
                    PRIMARY KEY (project_id, doc_id)
                );
                CREATE TABLE IF NOT EXISTS sync_devices (
                    device_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    registered TEXT NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0,
                    token_hash TEXT,
                    token_created TEXT,
                    token_expires REAL NOT NULL DEFAULT 0,
                    token_revoked INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS sync_ops (
                    op_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    doc_id TEXT NOT NULL,
                    device_id TEXT NOT NULL,
                    base_revision INTEGER NOT NULL,
                    result_revision INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created TEXT NOT NULL
                );
                """
            )
            existing = {row["name"] for row in db.execute("PRAGMA table_info(sync_devices)")}
            for column, definition in (
                ("token_hash", "TEXT"),
                ("token_created", "TEXT"),
                ("token_expires", "REAL NOT NULL DEFAULT 0"),
                ("token_revoked", "INTEGER NOT NULL DEFAULT 0"),
            ):
                if column not in existing:
                    db.execute(f"ALTER TABLE sync_devices ADD COLUMN {column} {definition}")
        self._initialized = True

    # ------------------------------------------------------------- devices
    def register_device(self, device_id: str, project_id: str) -> dict[str, Any]:
        if not device_id.strip() or not project_id.strip():
            raise ValueError("device_id and project_id are required")
        self.init()
        with self._connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO sync_devices(device_id, project_id,"
                " registered, revoked) VALUES(?,?,datetime('now'),0)",
                (device_id, project_id))
        return {"device_id": device_id, "project_id": project_id,
                "revoked": False}

    def revoke_device(self, device_id: str) -> dict[str, Any]:
        self.init()
        with self._connect() as db:
            cur = db.execute("UPDATE sync_devices SET revoked=1 WHERE device_id=?",
                             (device_id,))
            if cur.rowcount == 0:
                raise KeyError(device_id)
        return {"device_id": device_id, "revoked": True}

    def _check_device(self, db: sqlite3.Connection, device_id: str,
                      project_id: str, token: str | None = None) -> None:
        row = db.execute(
            "SELECT project_id, revoked, token_hash, token_expires, token_revoked"
            " FROM sync_devices WHERE device_id=?", (device_id,)).fetchone()
        if row is None:
            raise PermissionError(f"device {device_id!r} is not registered")
        if row["project_id"] != project_id:
            raise PermissionError(f"device {device_id!r} is bound to another project")
        if row["revoked"]:
            raise PermissionError(f"device {device_id!r} is revoked")
        if row["token_revoked"]:
            raise PermissionError(f"device {device_id!r} token is revoked")
        if row["token_hash"]:
            self._check_token(device_id, row, token)

    def _check_token(self, device_id: str, row: sqlite3.Row,
                     token: str | None) -> None:
        """A device that has a token must present it on every write."""
        if row["token_revoked"]:
            raise PermissionError(f"device {device_id!r} token is revoked")
        if float(row["token_expires"] or 0) <= time.time():
            raise PermissionError(f"device {device_id!r} token has expired")
        if not isinstance(token, str) or not token.strip():
            raise PermissionError(f"device {device_id!r} must present its token")
        if not hmac.compare_digest(self._token_digest(token), row["token_hash"]):
            raise PermissionError(f"device {device_id!r} presented a wrong token")

    # -------------------------------------------------------------- tokens
    @staticmethod
    def _token_digest(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def issue_token(self, device_id: str, *,
                    ttl_seconds: int = DEFAULT_TOKEN_TTL_SECONDS) -> dict[str, Any]:
        """Mint a device token; only its digest is stored, the token is shown once."""
        if not 60 <= int(ttl_seconds) <= 365 * 24 * 3600:
            raise ValueError("ttl_seconds must be between 60 and one year")
        token = secrets.token_urlsafe(32)
        self.init()
        with self._connect() as db:
            row = db.execute("SELECT revoked FROM sync_devices WHERE device_id=?",
                             (device_id,)).fetchone()
            if row is None:
                raise KeyError(device_id)
            if row["revoked"]:
                raise PermissionError(f"device {device_id!r} is revoked")
            expires = time.time() + int(ttl_seconds)
            db.execute(
                "UPDATE sync_devices SET token_hash=?, token_created=datetime('now'),"
                " token_expires=?, token_revoked=0 WHERE device_id=?",
                (self._token_digest(token), expires, device_id))
        return {"device_id": device_id, "token": token, "expires_at": expires,
                "ttl_seconds": int(ttl_seconds)}

    def revoke_token(self, device_id: str) -> dict[str, Any]:
        self.init()
        with self._connect() as db:
            cur = db.execute(
                "UPDATE sync_devices SET token_hash=NULL, token_revoked=1"
                " WHERE device_id=?", (device_id,))
            if cur.rowcount == 0:
                raise KeyError(device_id)
        return {"device_id": device_id, "token_revoked": True}

    def verify_token(self, device_id: str, token: str, *,
                     now: float | None = None) -> bool:
        if not isinstance(token, str) or not token:
            return False
        self.init()
        with self._connect() as db:
            row = db.execute(
                "SELECT revoked, token_hash, token_expires, token_revoked"
                " FROM sync_devices WHERE device_id=?", (device_id,)).fetchone()
        if row is None or row["revoked"] or not row["token_hash"]:
            return False
        if row["token_revoked"]:
            return False
        moment = time.time() if now is None else float(now)
        if float(row["token_expires"] or 0) <= moment:
            return False
        return hmac.compare_digest(self._token_digest(token), row["token_hash"])

    def device_status(self, device_id: str) -> dict[str, Any]:
        self.init()
        with self._connect() as db:
            row = db.execute("SELECT * FROM sync_devices WHERE device_id=?",
                             (device_id,)).fetchone()
        if row is None:
            raise KeyError(device_id)
        return {"device_id": row["device_id"], "project_id": row["project_id"],
                "registered": row["registered"], "revoked": bool(row["revoked"]),
                "token_active": bool(row["token_hash"]) and not row["token_revoked"],
                "token_expires": row["token_expires"] or None,
                "token_revoked": bool(row["token_revoked"])}

    # ----------------------------------------------------------- documents
    def get(self, project_id: str, doc_id: str) -> dict[str, Any]:
        self.init()
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM sync_documents WHERE project_id=? AND doc_id=?",
                (project_id, doc_id)).fetchone()
        if row is None:
            return {"project_id": project_id, "doc_id": doc_id, "revision": 0,
                    "payload": None, "updated_at": None, "updated_by": ""}
        return {"project_id": row["project_id"], "doc_id": row["doc_id"],
                "revision": row["revision"],
                "payload": self._load_payload(project_id, doc_id, row["payload_json"]),
                "updated_at": row["updated_at"], "updated_by": row["updated_by"]}

    def list_documents(self, project_id: str) -> list[dict[str, Any]]:
        self.init()
        with self._connect() as db:
            rows = db.execute(
                "SELECT doc_id, revision, updated_at, updated_by FROM sync_documents"
                " WHERE project_id=? ORDER BY doc_id", (project_id,)).fetchall()
        return [dict(row) for row in rows]

    def apply(self, project_id: str, doc_id: str, device_id: str, *,
              base_revision: int, payload: Any, op_id: str,
              token: str | None = None) -> ApplyResult:
        """Apply a write; the same ``op_id`` twice is a no-op."""
        if not doc_id.strip() or not op_id.strip():
            raise ValueError("doc_id and op_id are required")
        if base_revision < 0:
            raise ValueError("base_revision must be >= 0")
        encoded = self._store_payload(project_id, doc_id, _encode(payload))
        self.init()
        conflict: SyncConflict | None = None
        with self._connect() as db:
            self._check_device(db, device_id, project_id, token)
            previous = db.execute("SELECT result_revision, status FROM sync_ops"
                                  " WHERE op_id=?", (op_id,)).fetchone()
            if previous is not None:
                return ApplyResult(previous["status"], previous["result_revision"],
                                   duplicate=True)
            current = db.execute(
                "SELECT revision, payload_json FROM sync_documents"
                " WHERE project_id=? AND doc_id=?", (project_id, doc_id)).fetchone()
            revision = current["revision"] if current else 0
            if base_revision != revision:
                server_payload = (self._load_payload(project_id, doc_id,
                                                     current["payload_json"])
                                  if current else None)
                db.execute(
                    "INSERT INTO sync_ops(op_id, project_id, doc_id, device_id,"
                    " base_revision, result_revision, status, payload_json, created)"
                    " VALUES(?,?,?,?,?,?,?,?,datetime('now'))",
                    (op_id, project_id, doc_id, device_id, base_revision, revision,
                     "conflict", encoded))
                conflict = SyncConflict(
                    f"document {doc_id!r} is at revision {revision}, "
                    f"client based on {base_revision}",
                    server_revision=revision, server_payload=server_payload)
            else:
                new_revision = revision + 1
                db.execute(
                    "INSERT INTO sync_documents(project_id, doc_id, revision,"
                    " payload_json, updated_at, updated_by)"
                    " VALUES(?,?,?,?,datetime('now'),?)"
                    " ON CONFLICT(project_id, doc_id) DO UPDATE SET"
                    " revision=excluded.revision, payload_json=excluded.payload_json,"
                    " updated_at=excluded.updated_at, updated_by=excluded.updated_by",
                    (project_id, doc_id, new_revision, encoded, device_id))
                db.execute(
                    "INSERT INTO sync_ops(op_id, project_id, doc_id, device_id,"
                    " base_revision, result_revision, status, payload_json, created)"
                    " VALUES(?,?,?,?,?,?,?,?,datetime('now'))",
                    (op_id, project_id, doc_id, device_id, base_revision,
                     new_revision, "applied", encoded))
                return ApplyResult("applied", new_revision)
        if conflict is not None:
            raise conflict
        raise RuntimeError("unreachable sync state")

    def resolve(self, project_id: str, doc_id: str, device_id: str, *,
                op_id: str, resolution: str,
                token: str | None = None) -> ApplyResult:
        """Resolve a recorded conflict by keeping the server or client version."""
        if resolution not in RESOLUTIONS:
            raise ValueError(f"resolution must be one of {RESOLUTIONS}")
        self.init()
        resolve_id = f"{op_id}#resolve"
        with self._connect() as db:
            self._check_device(db, device_id, project_id, token)
            conflict = db.execute(
                "SELECT * FROM sync_ops WHERE op_id=? AND project_id=? AND doc_id=?",
                (op_id, project_id, doc_id)).fetchone()
            if conflict is None:
                raise KeyError(op_id)
            if conflict["status"] not in {"conflict", "resolved"}:
                raise ValueError(f"operation {op_id!r} is not a conflict")
            previous = db.execute("SELECT status, result_revision FROM sync_ops"
                                  " WHERE op_id=?", (resolve_id,)).fetchone()
            if previous is not None:
                return ApplyResult(previous["status"],
                                   previous["result_revision"], duplicate=True)
            current = db.execute(
                "SELECT revision FROM sync_documents WHERE project_id=? AND doc_id=?",
                (project_id, doc_id)).fetchone()
            revision = current["revision"] if current else 0
            if resolution == "client":
                db.execute(
                    "UPDATE sync_documents SET revision=?, payload_json=?,"
                    " updated_at=datetime('now'), updated_by=?"
                    " WHERE project_id=? AND doc_id=?",
                    (revision + 1, conflict["payload_json"], device_id,
                     project_id, doc_id))
                revision += 1
            db.execute("UPDATE sync_ops SET status='resolved' WHERE op_id=?", (op_id,))
            db.execute(
                "INSERT INTO sync_ops(op_id, project_id, doc_id, device_id,"
                " base_revision, result_revision, status, payload_json, created)"
                " VALUES(?,?,?,?,?,?,?,?,datetime('now'))",
                (resolve_id, project_id, doc_id, device_id, conflict["base_revision"],
                 revision, f"resolved_{resolution}", conflict["payload_json"]))
        return ApplyResult(f"resolved_{resolution}", revision)

    def history(self, project_id: str, doc_id: str) -> list[dict[str, Any]]:
        self.init()
        with self._connect() as db:
            rows = db.execute(
                "SELECT op_id, device_id, base_revision, result_revision, status,"
                " created FROM sync_ops WHERE project_id=? AND doc_id=?"
                " ORDER BY created, rowid", (project_id, doc_id)).fetchall()
        return [dict(row) for row in rows]


class OutboxQueue:
    """Durable client-side queue of writes waiting for a reachable server.

    A write is stored locally first, so a disconnected device loses nothing.
    ``flush`` drains the queue in insertion order: an applied write records the
    new revision, a stale base becomes a recorded ``conflict`` instead of being
    dropped, and any other failure increments the attempt counter until
    ``MAX_OUTBOX_ATTEMPTS`` is reached, after which the write is ``rejected`` and
    must be discarded or re-queued explicitly.
    """

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self._initialized = False

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def init(self) -> None:
        if self._initialized:
            return
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS sync_outbox (
                    op_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    doc_id TEXT NOT NULL,
                    device_id TEXT NOT NULL,
                    base_revision INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    result_revision INTEGER,
                    last_error TEXT NOT NULL DEFAULT '',
                    server_json TEXT NOT NULL DEFAULT '',
                    created TEXT NOT NULL,
                    updated TEXT NOT NULL
                )
                """
            )
        self._initialized = True

    def enqueue(self, project_id: str, doc_id: str, device_id: str, *,
                base_revision: int, payload: Any,
                op_id: str | None = None) -> dict[str, Any]:
        if not doc_id.strip() or not device_id.strip() or not project_id.strip():
            raise ValueError("project_id, doc_id and device_id are required")
        if base_revision < 0:
            raise ValueError("base_revision must be >= 0")
        encoded = _encode(payload)
        self.init()
        operation = op_id or f"op-{uuid.uuid4().hex[:16]}"
        with self._connect() as db:
            db.execute(
                "INSERT INTO sync_outbox(op_id, project_id, doc_id, device_id,"
                " base_revision, payload_json, state, created, updated)"
                " VALUES(?,?,?,?,?,?,'pending',datetime('now'),datetime('now'))",
                (operation, project_id, doc_id, device_id, base_revision, encoded))
        return self.get(operation)

    def get(self, op_id: str) -> dict[str, Any]:
        self.init()
        with self._connect() as db:
            row = db.execute("SELECT * FROM sync_outbox WHERE op_id=?",
                             (op_id,)).fetchone()
        if row is None:
            raise KeyError(op_id)
        return _outbox_row(row)

    def pending(self, device_id: str | None = None) -> list[dict[str, Any]]:
        self.init()
        query = "SELECT * FROM sync_outbox WHERE state='pending'"
        params: list[Any] = []
        if device_id:
            query += " AND device_id=?"
            params.append(device_id)
        query += " ORDER BY created, rowid"
        with self._connect() as db:
            rows = db.execute(query, params).fetchall()
        return [_outbox_row(row) for row in rows]

    def flush(self, store: SyncStore, *, device_id: str | None = None,
              token: str | None = None) -> dict[str, Any]:
        """Try to apply every pending write; never raises for a failed write."""
        applied: list[str] = []
        conflicts: list[str] = []
        rejected: list[str] = []
        failed: list[str] = []
        for item in self.pending(device_id):
            try:
                result = store.apply(
                    item["project_id"], item["doc_id"], item["device_id"],
                    base_revision=item["base_revision"],
                    payload=item["payload"], op_id=item["op_id"], token=token)
            except SyncConflict as exc:
                conflicts.append(item["op_id"])
                self._update(item["op_id"], "conflict", item["attempts"] + 1,
                             revision=exc.server_revision,
                             error=str(exc),
                             server={"revision": exc.server_revision,
                                     "payload": exc.server_payload})
            except (PermissionError, ValueError, KeyError) as exc:
                attempts = item["attempts"] + 1
                state = "rejected" if attempts >= MAX_OUTBOX_ATTEMPTS else "pending"
                (rejected if state == "rejected" else failed).append(item["op_id"])
                self._update(item["op_id"], state, attempts, error=str(exc))
            else:
                if result.duplicate and result.status != "applied":
                    conflicts.append(item["op_id"])
                    self._update(item["op_id"], "conflict", item["attempts"] + 1,
                                 revision=result.revision,
                                 error=f"operation already recorded as {result.status}")
                    continue
                applied.append(item["op_id"])
                self._update(item["op_id"], "applied", item["attempts"],
                             revision=result.revision)
        return {"applied": applied, "conflicts": conflicts, "failed": failed,
                "rejected": rejected, "pending": len(self.pending(device_id))}

    def retry(self, op_id: str, *, base_revision: int | None = None) -> dict[str, Any]:
        """Re-queue a conflicted or rejected write as a fresh operation.

        Operation ids are idempotency keys, so a retry cannot reuse one: the
        original is marked ``superseded`` and a new id is issued. The base
        revision defaults to the server revision seen at conflict time, which
        re-applies the client's intent on top of the current document instead of
        colliding with it again.
        """
        item = self.get(op_id)
        if item["state"] == "applied":
            raise ValueError("an applied write cannot be retried")
        if item["state"] == "pending":
            raise ValueError("the write is already queued")
        if item["state"] == "superseded":
            raise ValueError("the write was already superseded by a retry")
        rebased = base_revision
        if rebased is None:
            rebased = (item["server"] or {}).get("revision", item["base_revision"])
        if rebased < 0:
            raise ValueError("base_revision must be >= 0")
        new_id = f"op-{uuid.uuid4().hex[:16]}"
        with self._connect() as db:
            db.execute(
                "INSERT INTO sync_outbox(op_id, project_id, doc_id, device_id,"
                " base_revision, payload_json, state, created, updated)"
                " VALUES(?,?,?,?,?,?,'pending',datetime('now'),datetime('now'))",
                (new_id, item["project_id"], item["doc_id"], item["device_id"],
                 rebased, _encode(item["payload"])))
            db.execute("UPDATE sync_outbox SET state='superseded',"
                       " updated=datetime('now') WHERE op_id=?", (op_id,))
        return self.get(new_id)

    def discard(self, op_id: str) -> dict[str, Any]:
        self.init()
        with self._connect() as db:
            cur = db.execute("DELETE FROM sync_outbox WHERE op_id=?", (op_id,))
            if cur.rowcount == 0:
                raise KeyError(op_id)
        return {"op_id": op_id, "discarded": True}

    def _update(self, op_id: str, state: str, attempts: int, *,
                revision: int | None = None, error: str = "",
                server: dict[str, Any] | None = None) -> None:
        if state not in OUTBOX_STATES:
            raise ValueError(f"state must be one of {OUTBOX_STATES}")
        with self._connect() as db:
            db.execute(
                "UPDATE sync_outbox SET state=?, attempts=?, result_revision=?,"
                " last_error=?, server_json=?, updated=datetime('now')"
                " WHERE op_id=?",
                (state, attempts, revision, error[:500],
                 json.dumps(server) if server else "", op_id))


def _outbox_row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["payload"] = json.loads(item.pop("payload_json"))
    server = item.pop("server_json", "")
    item["server"] = json.loads(server) if server else None
    return item
