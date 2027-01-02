"""Source-grounded research: a finding must quote text we actually stored.

The rule this module exists to enforce is that a claim cannot be stronger than
its evidence. A sourced finding carries an exact quote, the quote is checked
against the stored source text at the moment the finding is recorded, and the
source content is kept with its hash so a reader can re-check it later. A
calculation is recomputed from its expression instead of being trusted. A
hypothesis or a model suggestion is stored, but it is capped in confidence and
reported in its own section, never among the facts.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit

from .guard import persona_hint, redact_secrets
from .science import CLAIM_KINDS, Claim, ClaimLedger, UnitError, evaluate, parse_quantity

MAX_SOURCE_BYTES = 64 * 1024
MAX_QUOTE_CHARS = 2000
KIND_CEILING = {
    "fact": 1.0,
    "sourced": 0.8,
    "calculation": 0.9,
    "hypothesis": 0.4,
    "suggestion": 0.3,
}
DEFAULT_CONFIDENCE = {
    "fact": 1.0,
    "sourced": 0.7,
    "calculation": 0.9,
    "hypothesis": 0.3,
    "suggestion": 0.2,
}
# How much each kind counts when the brief reports one number. Evidence that we
# checked outweighs evidence that we merely found, and a guess weighs least.
STALE_SOURCE_DAYS = 90
EVIDENCE_KINDS = ("fact", "sourced", "calculation")
KIND_WEIGHT = {"fact": 3.0, "sourced": 2.0, "calculation": 2.0,
               "hypothesis": 1.0, "suggestion": 1.0}
_SOURCE_ID = re.compile(r"^src-[0-9a-f]{12}$")
_BRIEF_ID = re.compile(r"^rb-[0-9a-f]{12}$")
_URL_SCHEMES = ("http", "https", "file", "note", "local")


class ResearchError(ValueError):
    """A finding or a source that the evidence does not support."""


def _source_key(url: str) -> str:
    """The host a citation points at, used to require independent sources."""
    parts = urlsplit(url or "")
    return (parts.hostname or parts.scheme or url).lower()


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ResearchDesk:
    """Sources, briefs and findings on top of the one claim ledger."""

    def __init__(self, ledger: ClaimLedger, store: Any = None) -> None:
        self.ledger = ledger
        self.store = store
        self._initialized = False

    # ------------------------------------------------------------------ setup
    def init(self) -> None:
        if self._initialized:
            return
        with self.ledger.connection() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS research_sources (
                    source_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    url TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL DEFAULT 'web',
                    content_hash TEXT NOT NULL,
                    content TEXT NOT NULL,
                    fetched_at TEXT NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS research_source_identity
                    ON research_sources(project_id, url, content_hash);
                CREATE TABLE IF NOT EXISTS research_briefs (
                    brief_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    question TEXT NOT NULL,
                    created TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS research_findings (
                    claim_id INTEGER PRIMARY KEY,
                    brief_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    quote TEXT NOT NULL DEFAULT '',
                    source_ids TEXT NOT NULL DEFAULT '[]',
                    created TEXT NOT NULL
                );
                """
            )
        self._initialized = True

    def _audit(self, project_id: str, event: str, payload: dict[str, Any]) -> None:
        if self.store is not None:
            self.store.log_event(project_id, event, payload)

    # ---------------------------------------------------------------- sources
    def add_source(self, project_id: str, url: str, *, title: str = "",
                   kind: str = "web", content: str | None = None,
                   path: str | Path | None = None) -> dict[str, Any]:
        """Store a source's text, redacted, with the hash a quote is checked against."""
        self.init()
        url = (url or "").strip()
        if not url:
            raise ResearchError("a source needs a URL")
        scheme = urlsplit(url).scheme.lower()
        if scheme not in _URL_SCHEMES:
            raise ResearchError(f"source URL must start with one of {_URL_SCHEMES}")
        if path is not None and content is not None:
            raise ResearchError("give either content or path, not both")
        if path is not None:
            raw = Path(path).read_bytes()
            if len(raw) > MAX_SOURCE_BYTES:
                raise ResearchError(
                    f"a source is limited to {MAX_SOURCE_BYTES} bytes")
            content = raw.decode("utf-8", errors="replace")
        if content is None:
            raise ResearchError("a source needs its text")
        if len(content.encode("utf-8")) > MAX_SOURCE_BYTES:
            raise ResearchError(f"a source is limited to {MAX_SOURCE_BYTES} bytes")
        stored = redact_secrets(content)
        if not stored.strip():
            raise ResearchError("a source cannot be empty")
        digest = _digest(stored)
        source_id = "src-" + _digest(url + "\n" + stored)[:12]
        fetched_at = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
        with self.ledger.connection() as db:
            row = db.execute(
                "SELECT * FROM research_sources WHERE project_id=? AND url=?"
                " AND content_hash=?", (project_id, url, digest)).fetchone()
            if row is None:
                db.execute(
                    "INSERT INTO research_sources(source_id, project_id, url, title,"
                    " kind, content_hash, content, fetched_at) VALUES(?,?,?,?,?,?,?,?)",
                    (source_id, project_id, url, title.strip()[:300], kind.strip()[:40]
                     or "web", digest, stored, fetched_at))
                row = db.execute(
                    "SELECT * FROM research_sources WHERE source_id=?",
                    (source_id,)).fetchone()
        record = dict(row)
        self._audit(project_id, "research_source_added", {
            "source_id": record["source_id"], "url": record["url"],
            "content_hash": record["content_hash"],
        })
        return record

    def source(self, project_id: str, source_id: str) -> dict[str, Any]:
        self.init()
        with self.ledger.connection() as db:
            row = db.execute(
                "SELECT * FROM research_sources WHERE project_id=? AND source_id=?",
                (project_id, (source_id or "").strip())).fetchone()
        if row is None:
            raise KeyError(source_id)
        return dict(row)

    def sources(self, project_id: str) -> list[dict[str, Any]]:
        self.init()
        with self.ledger.connection() as db:
            rows = db.execute(
                "SELECT source_id, url, title, kind, content_hash, fetched_at,"
                " length(content) AS chars FROM research_sources"
                " WHERE project_id=? ORDER BY fetched_at, source_id",
                (project_id,)).fetchall()
        return [dict(row) for row in rows]

    # ----------------------------------------------------------------- briefs
    def create_brief(self, project_id: str, question: str) -> dict[str, Any]:
        self.init()
        question = (question or "").strip()
        if not question:
            raise ResearchError("a brief needs a question")
        if len(question) > 2000:
            raise ResearchError("a brief question is limited to 2000 characters")
        brief_id = "rb-" + uuid.uuid4().hex[:12]
        created = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
        with self.ledger.connection() as db:
            db.execute(
                "INSERT INTO research_briefs(brief_id, project_id, question, created)"
                " VALUES(?,?,?,?)", (brief_id, project_id, question, created))
        self._audit(project_id, "research_brief_created",
                    {"brief_id": brief_id, "question": question})
        return {"brief_id": brief_id, "project_id": project_id,
                "question": question, "created": created}

    def briefs(self, project_id: str) -> list[dict[str, Any]]:
        self.init()
        with self.ledger.connection() as db:
            rows = db.execute(
                "SELECT b.brief_id, b.question, b.created,"
                " (SELECT COUNT(*) FROM research_findings f"
                "   WHERE f.brief_id=b.brief_id) AS findings"
                " FROM research_briefs b WHERE b.project_id=?"
                " ORDER BY b.created DESC", (project_id,)).fetchall()
        return [dict(row) for row in rows]

    def _brief_row(self, db: Any, project_id: str, brief_id: str) -> Any:
        row = db.execute(
            "SELECT * FROM research_briefs WHERE project_id=? AND brief_id=?",
            (project_id, (brief_id or "").strip())).fetchone()
        if row is None:
            raise KeyError(brief_id)
        return row

    # --------------------------------------------------------------- findings
    def add_finding(self, project_id: str, brief_id: str, statement: str, *,
                    kind: str = "sourced", quote: str = "",
                    cite: Iterable[str] = (), confidence: float | None = None,
                    basis: str = "", expression: str = "",
                    value: str = "") -> dict[str, Any]:
        """Record one finding, refusing anything its evidence cannot carry."""
        self.init()
        statement = (statement or "").strip()
        if not statement:
            raise ResearchError("a finding needs a statement")
        if kind not in CLAIM_KINDS:
            raise ResearchError(f"kind must be one of {CLAIM_KINDS}")
        quote = (quote or "").strip()
        if len(quote) > MAX_QUOTE_CHARS:
            raise ResearchError(f"a quote is limited to {MAX_QUOTE_CHARS} characters")
        source_ids = [str(item).strip() for item in cite if str(item).strip()]
        for source_id in source_ids:
            if not _SOURCE_ID.match(source_id):
                raise ResearchError(f"not a source id: {source_id!r}")
        if len(set(source_ids)) != len(source_ids):
            raise ResearchError("a source is cited twice")

        cited: list[dict[str, Any]] = []
        method, inputs = "", []
        if kind in {"fact", "sourced"}:
            if not source_ids:
                raise ResearchError("a sourced finding must cite at least one source")
            if not quote:
                raise ResearchError("a sourced finding must quote its source")
        if kind == "fact":
            if len(source_ids) < 2:
                raise ResearchError("a verified fact needs two independent sources")
            cited_sources = [self.source(project_id, item) for item in source_ids]
            hosts = {_source_key(source["url"]) for source in cited_sources}
            if len(hosts) < 2:
                raise ResearchError("a verified fact needs sources from different sites")
            if len({source["content_hash"] for source in cited_sources}) < 2:
                raise ResearchError(
                    "the cited sources carry the same text, which is one source"
                    " republished, not two")
        if kind in {"hypothesis", "suggestion"} and not (basis or "").strip():
            raise ResearchError("a hypothesis or suggestion needs its basis")
        if kind == "calculation":
            if not expression.strip() or not value.strip():
                raise ResearchError("a calculation needs an expression and a value")
            try:
                computed = evaluate(expression)
                declared = parse_quantity(value).canonical()
            except UnitError as exc:
                raise ResearchError(str(exc)) from exc
            if computed.unit != declared.unit:
                raise ResearchError(
                    f"declared value {declared.unit.symbol} does not match the"
                    f" expression's {computed.unit.symbol}")
            scale = max(abs(computed.value), 1e-12)
            if abs(computed.value - declared.value) / scale > 1e-9:
                raise ResearchError(
                    f"declared value {declared.value:g} does not match the"
                    f" recomputed {computed.value:g}")
            method = f"{expression.strip()} = {computed.value:g} {computed.unit.symbol}".strip()
            inputs = [expression.strip(), value.strip()]

        for source_id in source_ids:
            source = self.source(project_id, source_id)
            if quote and quote not in source["content"]:
                raise ResearchError(
                    f"the quote does not appear in {source_id}; record what the"
                    " source says, not what we expected it to say")
            cited.append(source)

        ceiling = KIND_CEILING[kind]
        if confidence is None:
            effective = DEFAULT_CONFIDENCE[kind]
        else:
            try:
                effective = float(confidence)
            except (TypeError, ValueError) as exc:
                raise ResearchError("confidence must be a number") from exc
            if not 0.0 <= effective <= 1.0:
                raise ResearchError("confidence must be within 0..1")
            effective = min(effective, ceiling)

        claim = Claim(
            text=statement,
            kind=kind,
            source_url=cited[0]["url"] if cited else "",
            source_date=cited[0]["fetched_at"][:10] if cited else "",
            method=method,
            inputs=tuple(inputs),
            confidence=effective,
        )
        issues = claim.problems()
        if issues:
            raise ResearchError("; ".join(issues))

        created = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
        with self.ledger.connection() as db:
            self._brief_row(db, project_id, brief_id)
            claim_id = self.ledger.add_in(db, project_id, claim)
            db.execute(
                "INSERT INTO research_findings(claim_id, brief_id, project_id,"
                " quote, source_ids, created) VALUES(?,?,?,?,?,?)",
                (claim_id, brief_id, project_id, quote,
                 json.dumps(source_ids), created))
        finding = {
            "claim_id": claim_id,
            "brief_id": brief_id,
            "project_id": project_id,
            "statement": statement,
            "kind": kind,
            "quote": quote,
            "source_ids": source_ids,
            "confidence": effective,
            "basis": (basis or "").strip(),
            "method": method,
            "created": created,
        }
        self._audit(project_id, "research_finding_added", {
            "brief_id": brief_id, "claim_id": claim_id, "kind": kind,
            "source_ids": source_ids, "confidence": effective,
        })
        return finding

    def _peek(self, project_id: str, source_id: str) -> dict[str, Any]:
        return self.source(project_id, source_id)

    # ------------------------------------------------------------------ read
    def brief(self, project_id: str, brief_id: str) -> dict[str, Any]:
        self.init()
        with self.ledger.connection() as db:
            brief = dict(self._brief_row(db, project_id, brief_id))
            rows = db.execute(
                "SELECT f.claim_id, f.quote, f.source_ids, f.created, c.text,"
                " c.kind, c.confidence, c.method, c.source_url, c.verified"
                " FROM research_findings f JOIN science_claims c"
                " ON c.id=f.claim_id WHERE f.project_id=? AND f.brief_id=?"
                " ORDER BY f.claim_id", (project_id, brief_id)).fetchall()
        findings: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["source_ids"] = json.loads(item["source_ids"])
            item["confidence"] = float(item["confidence"])
            item["verified"] = bool(item["verified"])
            item["statement"] = item.pop("text")
            findings.append(item)
        by_kind = {kind: [item for item in findings if item["kind"] == kind]
                   for kind in CLAIM_KINDS}
        weights = sum(KIND_WEIGHT[item["kind"]] for item in findings)
        confidence = None
        if weights:
            confidence = round(sum(item["confidence"] * KIND_WEIGHT[item["kind"]]
                                   for item in findings) / weights, 4)
        cited = sorted({source_id for item in findings
                        for source_id in item["source_ids"]})
        return {
            "brief_id": brief["brief_id"],
            "project_id": project_id,
            "question": brief["question"],
            "created": brief["created"],
            "findings": findings,
            "by_kind": by_kind,
            "counts": {kind: len(items) for kind, items in by_kind.items()},
            "confidence": confidence,
            "evidence_backed": sum(1 for item in findings
                                   if item["kind"] in {"fact", "sourced", "calculation"}),
            "unverified": sum(1 for item in findings if not item["verified"]),
            "gaps": [kind for kind in ("fact", "sourced", "calculation")
                     if not by_kind[kind]],
            "citations": cited,
        }

    def analyst_brief(self, project_id: str, brief_id: str, *,
                      stale_days: int = STALE_SOURCE_DAYS) -> dict[str, Any]:
        """The brief read the way an analyst must read it: bottom line, then doubt.

        The order is deliberate. What the evidence supports comes first, capped at
        three statements and ranked by kind weight and confidence; what is missing,
        stale or unverified comes second; what to collect next comes last. Nothing
        is promoted: a hypothesis stays out of the bottom line even when it is the
        most interesting sentence in the brief.
        """
        brief = self.brief(project_id, brief_id)
        sources = {item["source_id"]: item for item in self.sources(project_id)}
        now = time.time()

        evidence = sorted(
            (item for item in brief["findings"] if item["kind"] in EVIDENCE_KINDS),
            key=lambda item: (-KIND_WEIGHT[item["kind"]], -item["confidence"],
                              item["claim_id"]))
        unsupported = [item for item in brief["findings"]
                       if item["kind"] not in EVIDENCE_KINDS]

        stale: list[dict[str, Any]] = []
        missing: list[str] = []
        for source_id in brief["citations"]:
            source = sources.get(source_id)
            if source is None:
                missing.append(source_id)
                continue
            try:
                moment = datetime.fromisoformat(
                    str(source["fetched_at"]).replace("Z", "+00:00"))
            except ValueError:
                stored = None
            else:
                # stored timestamps are written naive in UTC
                stored = moment.replace(tzinfo=timezone.utc).timestamp()
            age_days = None if stored is None else max(0, int((now - stored) / 86400))
            if age_days is not None and age_days > stale_days:
                stale.append({"source_id": source_id, "url": source["url"],
                              "stored_days_ago": age_days})

        unknowns: list[str] = []
        for kind in brief["gaps"]:
            unknowns.append(f"нет ни одного {kind}-находки")
        if missing:
            unknowns.append("источники, которых больше нет в проекте: "
                            + ", ".join(missing))
        for item in stale:
            unknowns.append(f"источник [{item['source_id']}] сохранён "
                            f"{item['stored_days_ago']} дн. назад")
        if unsupported:
            unknowns.append(f"{len(unsupported)} гипотез/предположений не являются"
                            " доказательствами и в выводах не участвуют")

        next_steps: list[str] = []
        for kind in brief["gaps"]:
            next_steps.append(f"собрать {kind}-находку с цитатой из источника")
        for item in stale:
            next_steps.append(f"перепроверить источник [{item['source_id']}] "
                              f"({item['url']}) — ему больше {stale_days} дн.")
        if missing:
            next_steps.append("повторно сохранить пропавшие источники или убрать "
                              "ссылки на них")
        unverified = [item for item in evidence if not item["verified"]]
        if unverified:
            next_steps.append(f"перепроверить {len(unverified)} утверждений без"
                              " подтверждения")

        if not evidence:
            actionability = "insufficient"
            bottom_line: list[dict[str, Any]] = []
        elif stale or missing or brief["gaps"]:
            actionability = "collect more"
            bottom_line = evidence[:3]
        else:
            actionability = "act"
            bottom_line = evidence[:3]

        return {
            "brief_id": brief["brief_id"],
            "project_id": project_id,
            "question": brief["question"],
            "persona": persona_hint("analyst"),
            "confidence": brief["confidence"],
            "actionability": actionability,
            "bottom_line": [{"statement": item["statement"],
                             "kind": item["kind"],
                             "confidence": item["confidence"],
                             "sources": item["source_ids"]}
                            for item in bottom_line],
            "evidence": evidence,
            "not_evidence": [{"statement": item["statement"],
                              "kind": item["kind"],
                              "confidence": item["confidence"]}
                             for item in unsupported],
            "unknowns": unknowns,
            "next_steps": next_steps,
            "stale_sources": stale,
            "missing_sources": missing,
            "counts": brief["counts"],
            "note": "ни одно утверждение не сильнее своей цитаты; гипотезы не"
                    " попадают в выводы",
        }

    def report(self, project_id: str, brief_id: str) -> str:
        """Markdown a human can check line by line against the sources."""
        brief = self.brief(project_id, brief_id)
        sources = {item["source_id"]: item for item in self.sources(project_id)}
        titles = {
            "fact": "Verified facts (two independent sources)",
            "sourced": "Sourced claims",
            "calculation": "Calculations (recomputed)",
            "hypothesis": "Hypotheses (not evidence)",
            "suggestion": "Model suggestions (not evidence)",
        }
        lines = [f"# {brief['question']}", "",
                 f"Brief `{brief['brief_id']}` in project `{project_id}`, "
                 f"created {brief['created']}.",
                 f"Computed confidence: {brief['confidence'] if brief['confidence'] is not None else 'no findings'}.",
                 ""]
        for kind in CLAIM_KINDS:
            items = brief["by_kind"][kind]
            if not items:
                continue
            lines.append(f"## {titles[kind]}")
            lines.append("")
            for item in items:
                marker = ", ".join(f"[{sid}]" for sid in item["source_ids"])
                lines.append(f"- {item['statement']} "
                             f"(confidence {item['confidence']:.2f}) {marker}".rstrip())
                if item["quote"]:
                    lines.append(f"  > {item['quote']}")
                if item["method"]:
                    lines.append(f"  method: `{item['method']}`")
            lines.append("")
        if brief["citations"]:
            lines.append("## Sources")
            lines.append("")
            for source_id in brief["citations"]:
                source = sources.get(source_id)
                if source is None:
                    lines.append(f"- [{source_id}] missing from this project")
                    continue
                label = source["title"] or source["url"]
                lines.append(f"- [{source_id}] {label} — {source['url']} "
                             f"(fetched {source['fetched_at']}, "
                             f"sha256 {source['content_hash'][:16]})")
            lines.append("")
        if brief["gaps"]:
            lines.append("## Gaps")
            lines.append("")
            lines.append("Nothing recorded yet for: " + ", ".join(brief["gaps"]) + ".")
            lines.append("")
        lines.append("Confidence is computed from the findings above. Hypotheses and")
        lines.append("model suggestions are listed separately because they are not")
        lines.append("evidence, and a source-backed claim is only as good as the quote.")
        return "\n".join(lines)


def render_analyst_brief(brief: dict[str, Any]) -> str:
    """Bottom line first, then the doubt, then what to do about it."""
    lines = [f"# {brief['question']}", "",
             f"Готовность: {brief['actionability']}. Уверенность: "
             f"{brief['confidence'] if brief['confidence'] is not None else 'нет находок'}.",
             ""]
    if brief["bottom_line"]:
        lines.append("## Выводы")
        lines.append("")
        for item in brief["bottom_line"]:
            markers = ", ".join(f"[{sid}]" for sid in item["sources"])
            lines.append(f"- {item['statement']} ({item['kind']}, "
                         f"уверенность {item['confidence']:.2f}) {markers}".rstrip())
        lines.append("")
    else:
        lines.append("## Выводы")
        lines.append("")
        lines.append("Нет ни одной находки, опирающейся на доказательства:"
                     " действовать по этому брифу нельзя.")
        lines.append("")
    if brief["not_evidence"]:
        lines.append("## Не доказательства")
        lines.append("")
        for item in brief["not_evidence"]:
            lines.append(f"- {item['statement']} ({item['kind']}, "
                         f"уверенность {item['confidence']:.2f})")
        lines.append("")
    if brief["unknowns"]:
        lines.append("## Что неизвестно")
        lines.append("")
        lines.extend(f"- {item}" for item in brief["unknowns"])
        lines.append("")
    if brief["next_steps"]:
        lines.append("## Что собрать дальше")
        lines.append("")
        lines.extend(f"- {item}" for item in brief["next_steps"])
        lines.append("")
    lines.append(brief["note"])
    return "\n".join(lines)
