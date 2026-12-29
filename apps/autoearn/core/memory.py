import os
import sqlite3
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "money.db"

def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=20)
    db.row_factory = sqlite3.Row
    return db

def init():
    with connect() as db:
        db.execute("""
        CREATE TABLE IF NOT EXISTS ai_memory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            content TEXT NOT NULL,
            created TEXT NOT NULL
        )""")
        db.execute("""
        CREATE TABLE IF NOT EXISTS ai_decisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER,
            decision TEXT NOT NULL,
            reason TEXT,
            expected_value REAL DEFAULT 0,
            actual_value REAL,
            outcome TEXT DEFAULT 'pending',
            created TEXT NOT NULL,
            updated TEXT
        )""")
        db.execute("""
        CREATE TABLE IF NOT EXISTS ai_approvals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            action TEXT NOT NULL,
            details TEXT NOT NULL,
            status TEXT DEFAULT 'pending',
            created TEXT NOT NULL
        )""")

def remember(content, kind="observation"):
    init()
    with connect() as db:
        db.execute(
            "INSERT INTO ai_memory(kind,content,created) VALUES(?,?,?)",
            (kind, str(content)[:10000], datetime.now(timezone.utc).isoformat())
        )

def recall(limit=20):
    init()
    with connect() as db:
        rows = db.execute(
            "SELECT kind,content,created FROM ai_memory ORDER BY id DESC LIMIT ?",
            (int(limit),)
        ).fetchall()
    return [dict(r) for r in rows]

def record_decision(task_id, decision, reason="", expected_value=0):
    init()
    with connect() as db:
        cur = db.execute("""
            INSERT INTO ai_decisions
            (task_id,decision,reason,expected_value,created)
            VALUES(?,?,?,?,?)
        """, (task_id, decision, reason, expected_value,
              datetime.now(timezone.utc).isoformat()))
        return cur.lastrowid

def record_outcome(decision_id, outcome, actual_value=None):
    init()
    with connect() as db:
        db.execute("""
            UPDATE ai_decisions
            SET outcome=?, actual_value=?, updated=?
            WHERE id=?
        """, (outcome, actual_value,
              datetime.now(timezone.utc).isoformat(), decision_id))

def request_approval(action, details):
    init()
    with connect() as db:
        cur = db.execute("""
            INSERT INTO ai_approvals(action,details,created)
            VALUES(?,?,?)
        """, (action, details,
              datetime.now(timezone.utc).isoformat()))
        return cur.lastrowid

def recent_decisions(limit=30):
    init()
    with connect() as db:
        rows = db.execute("""
            SELECT * FROM ai_decisions ORDER BY id DESC LIMIT ?
        """, (int(limit),)).fetchall()
    return [dict(r) for r in rows]
