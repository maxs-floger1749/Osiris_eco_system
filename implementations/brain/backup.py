"""Verified backups and restores of the Brain SQLite database.

A backup is only useful if it can be proven intact, so every copy is written
with a manifest (sha256, size, row counts, source path) and a restore refuses to
run unless the manifest verifies. A restore keeps the previous database as a
safety copy instead of deleting it.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

MANIFEST_NAME = "backup-manifest.json"
MANIFEST_VERSION = 1
_KEY_TABLES = ("brain_projects", "brain_tasks", "brain_approvals",
               "brain_events", "brain_memory")


class BackupError(RuntimeError):
    """A backup is missing, incomplete or does not verify."""


def _digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _snapshot(source: Path, target: Path) -> None:
    """Copy a live database including anything still in its write-ahead log."""
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    try:
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
            # Leave one self-contained file: a -wal beside the backup would hold
            # pages the manifest digest does not cover.
            dst.execute("PRAGMA journal_mode=DELETE")
            dst.commit()
        finally:
            dst.close()
    finally:
        src.close()
    for suffix in ("-wal", "-shm"):
        sidecar = target.with_name(target.name + suffix)
        if sidecar.exists():
            sidecar.unlink()


def _table_counts(db_path: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        existing = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        for table in _KEY_TABLES:
            if table in existing:
                counts[table] = int(connection.execute(
                    f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    finally:
        connection.close()
    return counts


def create_backup(db_path: Path | str, dest_dir: Path | str, *,
                  label: str = "") -> dict[str, Any]:
    """Copy the database with SQLite's backup API and write a manifest."""
    source = Path(db_path)
    if not source.exists():
        raise BackupError(f"database {source} does not exist")
    destination = Path(dest_dir)
    destination.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    safe_label = "".join(ch for ch in label if ch.isalnum() or ch in "-_")[:32]
    name = f"{source.stem}-{stamp}{'-' + safe_label if safe_label else ''}.sqlite"
    target = destination / name

    _snapshot(source, target)
    if not target.exists() or target.stat().st_size == 0:
        raise BackupError("backup file was not written")

    manifest = {
        "manifest_version": MANIFEST_VERSION,
        "created_at": stamp,
        "label": safe_label,
        "source": str(source),
        "file": name,
        "size_bytes": target.stat().st_size,
        "sha256": _digest(target),
        "row_counts": _table_counts(target),
    }
    (destination / MANIFEST_NAME).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8")
    return {"backup": str(target), "manifest": str(destination / MANIFEST_NAME),
            **manifest}


def verify_backup(backup_path: Path | str) -> dict[str, Any]:
    """Check the digest, the SQLite integrity and the recorded row counts."""
    path = Path(backup_path)
    manifest_path = path.parent / MANIFEST_NAME
    if not path.exists():
        raise BackupError(f"backup {path} does not exist")
    if not manifest_path.exists():
        raise BackupError("backup manifest is missing")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("manifest_version") != MANIFEST_VERSION:
        raise BackupError("unsupported manifest version")
    if manifest.get("file") != path.name:
        raise BackupError("manifest describes a different file")
    for suffix in ("-wal", "-shm"):
        sidecar = path.with_name(path.name + suffix)
        if sidecar.exists() and sidecar.stat().st_size > 0:
            raise BackupError(f"backup is not self-contained: {suffix} has data")
    actual = _digest(path)
    if actual != manifest.get("sha256"):
        raise BackupError("backup digest does not match the manifest")
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        connection.close()
    if integrity != "ok":
        raise BackupError(f"integrity check failed: {integrity}")
    counts = _table_counts(path)
    if counts != manifest.get("row_counts"):
        raise BackupError("row counts differ from the manifest")
    return {"ok": True, "file": str(path), "sha256": actual,
            "integrity": integrity, "row_counts": counts,
            "created_at": manifest.get("created_at")}


def restore_backup(backup_path: Path | str, db_path: Path | str, *,
                   confirm: bool = False) -> dict[str, Any]:
    """Replace ``db_path`` with a verified backup, keeping a safety copy."""
    if not confirm:
        raise BackupError("restore requires confirm=True")
    path = Path(backup_path)
    verified = verify_backup(path)
    target = Path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    safety = None
    if target.exists():
        safety = target.with_name(
            f"{target.name}.pre-restore-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}")
        _snapshot(target, safety)
    staging = target.with_name(f"{target.name}.restore-tmp")
    _snapshot(path, staging)
    os.replace(staging, target)
    # A stale write-ahead log would be replayed into the restored file and
    # resurrect data that the backup does not contain.
    for suffix in ("-wal", "-shm"):
        leftover = target.with_name(target.name + suffix)
        if leftover.exists():
            leftover.unlink()
    return {"restored": str(target), "from": str(path),
            "safety_copy": str(safety) if safety else None,
            "sha256": verified["sha256"], "row_counts": verified["row_counts"]}
