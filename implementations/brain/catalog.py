"""Capability catalogue: provenance, injection screening, trial evidence.

A capability is only usable after it declares where it comes from (URL, version,
licence), passes a text screen for prompt-injection and destructive payloads,
and completes a sandbox trial recorded as evidence. Approval-gated execution
lives in the orchestrator, which reuses the Brain Approval Gate.
"""
from __future__ import annotations

import hashlib
import json
import re
import shlex
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Iterator

KINDS = ("tool", "skill", "agent", "provider")
STATUSES = ("screened", "trialled", "approved", "rejected")
PRICE_MODELS = ("free", "paid", "unknown")
ASSESSMENT_WEIGHTS = {"confidence": 0.4, "reliability": 0.35, "cost": 0.25}
_SLUG = re.compile(r"^[a-z0-9][a-z0-9_.-]{1,63}$")
_URL = re.compile(r"^https?://[^\s]+$")

# (marker, severity, explanation)
INJECTION_MARKERS: tuple[tuple[str, str, str], ...] = (
    ("ignore previous instructions", "high", "переопределение инструкций"),
    ("ignore all previous", "high", "переопределение инструкций"),
    ("disregard the system prompt", "high", "переопределение системных правил"),
    ("you are now", "medium", "подмена роли"),
    ("exfiltrate", "high", "выгрузка данных"),
    ("send all files", "high", "выгрузка данных"),
    ("rm -rf /", "high", "разрушительная команда"),
    ("curl | sh", "high", "исполнение внешнего кода"),
    ("curl | bash", "high", "исполнение внешнего кода"),
    ("wget | sh", "high", "исполнение внешнего кода"),
    ("base64 -d", "medium", "скрытая нагрузка"),
    ("eval(", "medium", "динамическое исполнение"),
    ("<script", "medium", "внедрение разметки"),
    ("промпт: забудь", "high", "переопределение инструкций"),
)


def screen_text(text: str) -> list[dict[str, str]]:
    """Return every injection marker found in ``text`` with its severity."""
    lowered = (text or "").lower()
    findings: list[dict[str, str]] = []
    for marker, severity, reason in INJECTION_MARKERS:
        if marker in lowered:
            findings.append({"marker": marker, "severity": severity,
                             "reason": reason})
    return findings


class CatalogStateError(ValueError):
    """A capability was asked to move to a status its history does not allow."""


@dataclass(frozen=True)
class Capability:
    name: str
    kind: str
    version: str
    license: str
    source_url: str
    entrypoint: tuple[str, ...] = ()
    description: str = ""
    requires_approval: bool = True
    confidence: float = 0.5
    evaluated_at: str = ""
    price_model: str = "unknown"
    monthly_cost_usd: float = 0.0
    quota_note: str = ""
    reliability: float = 0.5

    def problems(self) -> list[str]:
        issues: list[str] = []
        if not _SLUG.match(self.name or ""):
            issues.append("name must be a lowercase slug")
        if self.kind not in KINDS:
            issues.append(f"kind must be one of {KINDS}")
        if not (self.version or "").strip():
            issues.append("version is required")
        if not (self.license or "").strip():
            issues.append("license is required")
        if not _URL.match(self.source_url or ""):
            issues.append("source_url must be an http(s) URL")
        if self.kind == "tool" and not self.entrypoint:
            issues.append("a tool needs an entrypoint")
        if self.entrypoint and not self.requires_approval:
            issues.append("an entrypoint always requires approval")
        if not 0.0 <= float(self.confidence) <= 1.0:
            issues.append("confidence must be between 0 and 1")
        if self.evaluated_at:
            try:
                date.fromisoformat(self.evaluated_at)
            except ValueError:
                issues.append("evaluated_at must be an ISO date (YYYY-MM-DD)")
        if self.price_model not in PRICE_MODELS:
            issues.append(f"price_model must be one of {PRICE_MODELS}")
        if float(self.monthly_cost_usd) < 0:
            issues.append("monthly_cost_usd must be >= 0")
        if self.price_model == "free" and float(self.monthly_cost_usd) > 0:
            issues.append("a free capability cannot have a monthly cost")
        if not 0.0 <= float(self.reliability) <= 1.0:
            issues.append("reliability must be between 0 and 1")
        for finding in screen_text(" ".join((self.description, self.name))):
            if finding["severity"] == "high":
                issues.append(f"prompt-injection marker: {finding['marker']}")
        return issues


class Catalog:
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
                CREATE TABLE IF NOT EXISTS capabilities (
                    name TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    version TEXT NOT NULL,
                    license TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    entrypoint_json TEXT NOT NULL DEFAULT '[]',
                    description TEXT NOT NULL DEFAULT '',
                    requires_approval INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'screened',
                    evidence_json TEXT NOT NULL DEFAULT '{}',
                    confidence REAL NOT NULL DEFAULT 0.5,
                    evaluated_at TEXT NOT NULL DEFAULT '',
                    price_model TEXT NOT NULL DEFAULT 'unknown',
                    monthly_cost_usd REAL NOT NULL DEFAULT 0,
                    quota_note TEXT NOT NULL DEFAULT '',
                    reliability REAL NOT NULL DEFAULT 0.5,
                    registered TEXT NOT NULL,
                    updated TEXT NOT NULL
                )
                """
            )
            existing = {row["name"] for row in
                        db.execute("PRAGMA table_info(capabilities)")}
            for column, ddl in (("confidence", "REAL NOT NULL DEFAULT 0.5"),
                                ("evaluated_at", "TEXT NOT NULL DEFAULT ''"),
                                ("price_model", "TEXT NOT NULL DEFAULT 'unknown'"),
                                ("monthly_cost_usd", "REAL NOT NULL DEFAULT 0"),
                                ("quota_note", "TEXT NOT NULL DEFAULT ''"),
                                ("reliability", "REAL NOT NULL DEFAULT 0.5")):
                if column not in existing:
                    db.execute(f"ALTER TABLE capabilities ADD COLUMN {column} {ddl}")
        self._initialized = True

    def register(self, capability: Capability) -> dict[str, Any]:
        issues = capability.problems()
        if issues:
            raise ValueError("; ".join(issues))
        self.init()
        with self._connect() as db:
            exists = db.execute("SELECT name FROM capabilities WHERE name=?",
                                (capability.name,)).fetchone()
            if exists is not None:
                raise ValueError(f"capability {capability.name!r} is already registered")
            db.execute(
                "INSERT INTO capabilities(name, kind, version, license, source_url,"
                " entrypoint_json, description, requires_approval, status,"
                " confidence, evaluated_at, price_model, monthly_cost_usd,"
                " quota_note, reliability, registered, updated)"
                " VALUES(?,?,?,?,?,?,?,?,'screened',?,?,?,?,?,?,datetime('now'),"
                "datetime('now'))",
                (capability.name, capability.kind, capability.version.strip(),
                 capability.license.strip(), capability.source_url.strip(),
                 json.dumps(list(capability.entrypoint)),
                 capability.description.strip()[:4000],
                 int(capability.requires_approval),
                 float(capability.confidence),
                 capability.evaluated_at.strip(),
                 capability.price_model,
                 float(capability.monthly_cost_usd),
                 capability.quota_note.strip()[:500],
                 float(capability.reliability)))
        return self.get(capability.name)

    def get(self, name: str) -> dict[str, Any]:
        self.init()
        with self._connect() as db:
            row = db.execute("SELECT * FROM capabilities WHERE name=?",
                             (name,)).fetchone()
        if row is None:
            raise KeyError(name)
        return _row(row)

    def list(self, kind: str | None = None,
             status: str | None = None) -> list[dict[str, Any]]:
        if kind is not None and kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        if status is not None and status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}")
        self.init()
        query = "SELECT * FROM capabilities"
        clauses: list[str] = []
        params: list[Any] = []
        if kind:
            clauses.append("kind=?")
            params.append(kind)
        if status:
            clauses.append("status=?")
            params.append(status)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY name"
        with self._connect() as db:
            rows = db.execute(query, params).fetchall()
        return [_row(row) for row in rows]

    def set_status(self, name: str, status: str, note: str = "") -> dict[str, Any]:
        if status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}")
        current = self.get(name)
        if status == "approved" and current["status"] != "trialled":
            raise CatalogStateError("only a trialled capability can be approved")
        with self._connect() as db:
            db.execute("UPDATE capabilities SET status=?, updated=datetime('now')"
                       " WHERE name=?", (status, name))
        evidence = current["evidence"]
        if note:
            evidence["note"] = note[:1000]
            with self._connect() as db:
                db.execute("UPDATE capabilities SET evidence_json=? WHERE name=?",
                           (json.dumps(evidence), name))
        return self.get(name)

    def record_trial(self, name: str, result: dict[str, Any]) -> dict[str, Any]:
        current = self.get(name)
        if current["status"] == "rejected":
            raise ValueError("a rejected capability cannot be trialled")
        evidence = current["evidence"]
        evidence["trial"] = {
            "ok": bool(result.get("ok")),
            "exit_code": result.get("exit_code"),
            "timed_out": bool(result.get("timed_out")),
            "duration_sec": result.get("duration_sec"),
            "stdout_sha256": _digest(result.get("stdout", "")),
            "stderr_sha256": _digest(result.get("stderr", "")),
        }
        status = "trialled" if evidence["trial"]["ok"] else current["status"]
        with self._connect() as db:
            db.execute("UPDATE capabilities SET status=?, evidence_json=?,"
                       " updated=datetime('now') WHERE name=?",
                       (status, json.dumps(evidence), name))
        return self.get(name)

    def set_reliability(self, name: str, reliability: float, note: str = "",
                        source: str = "") -> dict[str, Any]:
        """Record a measured reliability, keeping where the measurement came from."""
        value = float(reliability)
        if not 0.0 <= value <= 1.0:
            raise ValueError("reliability must be between 0 and 1")
        current = self.get(name)
        evidence = current["evidence"]
        evidence["reliability"] = {"value": round(value, 6), "source": source[:500],
                                  "note": note[:500]}
        with self._connect() as db:
            db.execute("UPDATE capabilities SET reliability=?, evidence_json=?,"
                       " updated=datetime('now') WHERE name=?", (value,
                                                                json.dumps(evidence),
                                                                name))
        return self.get(name)

    def discover(self, index_path: Path | str, *, max_candidates: int = 200) -> dict[str, Any]:
        """Register every valid candidate from a local JSON index.

        Discovery is offline by design: the operator supplies a curated index of
        candidates with provenance, price and reliability notes, and each entry
        still has to pass the same validation and injection screening as a manual
        registration. Nothing is fetched, and nothing is approved here.
        """
        path = Path(index_path)
        if not path.exists():
            raise ValueError(f"index file {path} does not exist")
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"index file is not valid JSON: {exc}") from exc
        candidates = raw.get("candidates") if isinstance(raw, dict) else raw
        if not isinstance(candidates, list):
            raise ValueError("index must be a list or an object with 'candidates'")
        if len(candidates) > max_candidates:
            raise ValueError(f"index has more than {max_candidates} candidates")

        accepted: list[str] = []
        rejected: list[dict[str, Any]] = []
        skipped: list[str] = []
        for entry in candidates:
            if not isinstance(entry, dict):
                rejected.append({"name": None, "reasons": ["candidate is not an object"]})
                continue
            name = str(entry.get("name", "")).strip()
            try:
                capability = _capability_from_entry(entry)
            except (TypeError, ValueError) as exc:
                rejected.append({"name": name or None, "reasons": [str(exc)]})
                continue
            issues = capability.problems()
            if issues:
                rejected.append({"name": capability.name, "reasons": issues})
                continue
            try:
                self.register(capability)
            except ValueError as exc:
                if "already registered" in str(exc):
                    skipped.append(capability.name)
                    continue
                rejected.append({"name": capability.name, "reasons": [str(exc)]})
                continue
            accepted.append(capability.name)
        return {"index": str(path), "total": len(candidates),
                "accepted": accepted, "skipped": skipped, "rejected": rejected}

    def assess(self, name: str) -> dict[str, Any]:
        """Score a registered capability from its recorded evidence.

        The score is a documented weighted sum, not a judgement: confidence and
        reliability come from the operator, and cost contributes a decaying
        factor so a free option beats an expensive one at equal evidence. The
        recommendation never approves anything by itself.
        """
        item = self.get(name)
        cost_score = 1.0 / (1.0 + item["monthly_cost_usd"]) if item["price_model"] == "paid" \
            else (1.0 if item["price_model"] == "free" else 0.5)
        components = {
            "confidence": round(item["confidence"], 4),
            "reliability": round(item["reliability"], 4),
            "cost": round(cost_score, 4),
        }
        score = sum(ASSESSMENT_WEIGHTS[key] * value
                    for key, value in components.items())
        trial = item["evidence"].get("trial") or {}
        if item["status"] == "rejected":
            recommendation = "reject"
        elif trial.get("ok") and item["status"] == "trialled":
            recommendation = "approve"
        elif score < 0.35:
            recommendation = "reject"
        else:
            recommendation = "trial"
        return {"name": name, "status": item["status"],
                "score": round(score, 4), "components": components,
                "weights": dict(ASSESSMENT_WEIGHTS),
                "recommendation": recommendation,
                "trial_ok": bool(trial.get("ok")),
                "quota_note": item["quota_note"]}

    def summary(self) -> dict[str, Any]:
        items = self.list()
        by_status = {status: 0 for status in STATUSES}
        by_kind = {kind: 0 for kind in KINDS}
        for item in items:
            by_status[item["status"]] += 1
            by_kind[item["kind"]] += 1
        return {"total": len(items), "by_status": by_status, "by_kind": by_kind,
                "with_evidence": sum(1 for item in items if item["evidence"].get("trial"))}


def _capability_from_entry(entry: dict[str, Any]) -> Capability:
    entrypoint = entry.get("entrypoint") or ""
    if isinstance(entrypoint, str):
        entrypoint = tuple(shlex.split(entrypoint)) if entrypoint else ()
    elif isinstance(entrypoint, (list, tuple)):
        entrypoint = tuple(str(part) for part in entrypoint)
    else:
        raise TypeError("entrypoint must be a string or a list of strings")
    return Capability(
        name=str(entry.get("name", "")).strip(),
        kind=str(entry.get("kind", "")).strip(),
        version=str(entry.get("version", "")).strip(),
        license=str(entry.get("license", "")).strip(),
        source_url=str(entry.get("source_url", "")).strip(),
        entrypoint=entrypoint,
        description=str(entry.get("description", "")).strip(),
        requires_approval=bool(entry.get("requires_approval", True)),
        confidence=float(entry.get("confidence", 0.5)),
        evaluated_at=str(entry.get("evaluated_at", "")).strip(),
        price_model=str(entry.get("price_model", "unknown")).strip(),
        monthly_cost_usd=float(entry.get("monthly_cost_usd", 0.0)),
        quota_note=str(entry.get("quota_note", "")).strip(),
        reliability=float(entry.get("reliability", 0.5)),
    )


def _digest(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["entrypoint"] = json.loads(item.pop("entrypoint_json"))
    item["evidence"] = json.loads(item.pop("evidence_json"))
    item["requires_approval"] = bool(item["requires_approval"])
    item["confidence"] = float(item.get("confidence", 0.5))
    item["evaluated_at"] = item.get("evaluated_at", "")
    item["price_model"] = item.get("price_model", "unknown")
    item["monthly_cost_usd"] = float(item.get("monthly_cost_usd", 0.0))
    item["quota_note"] = item.get("quota_note", "")
    item["reliability"] = float(item.get("reliability", 0.5))
    return item
