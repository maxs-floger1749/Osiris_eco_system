"""Goal into an editable specification, and criteria that must be proven.

A goal is a sentence. A specification is what a person can argue with: named
requirements, the constraints they must respect, ordered milestones and the
acceptance criteria that decide whether the work is done. This module drafts
that from a goal with a documented, deterministic reading of the text, marks the
draft `needs_review`, lets a human edit it, and only then writes it into the
project's spec ledger.

The part that matters is the last one: an acceptance criterion is not met
because someone said so. `satisfy` requires evidence that already exists in this
project - a completed task, a stored artifact, a passing scenario run or a
verified claim - and progress is computed from criteria, so a project with no
evaluated criterion reports that instead of claiming success.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from typing import Any, Iterable

SPEC_ITEM_KINDS = ("requirement", "constraint", "milestone", "acceptance_criterion")
MAX_DRAFT_ITEMS = 60
MAX_TITLE_CHARS = 500
MAX_DETAIL_CHARS = 4000
MAX_GOAL_CHARS = 4000

_CLAUSE = re.compile(r"[.;\n!?]+")
_SEQUENCE = re.compile(r"\b(затем|потом|после этого|сначала|then|next|after that)\b", re.I)
_CONSTRAINT = re.compile(
    r"(не\s|без\s|нельзя|запрещ|не более|не менее|не должно|только|"
    r"must not|never|no more than|at most|at least|without|only|≤|≥|<=|>=)",
    re.I)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


class SpecError(ValueError):
    """A draft or an evaluation the rules do not allow."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise SpecError(message)


def _clean(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def draft_items(goal: str) -> list[dict[str, Any]]:
    """Read a goal into candidate items. Heuristic, deterministic, reviewable."""
    text = _clean(goal, MAX_GOAL_CHARS)
    _require(bool(text), "a goal is required")
    clauses = [part.strip(" ,-") for part in _CLAUSE.split(text) if part.strip(" ,-")]
    _require(bool(clauses), "a goal needs at least one clause")

    requirements: list[dict[str, Any]] = []
    constraints: list[dict[str, Any]] = []
    milestones: list[dict[str, Any]] = []
    for clause in clauses:
        cleaned = _clean(clause, MAX_TITLE_CHARS)
        if not cleaned:
            continue
        if _CONSTRAINT.search(cleaned):
            constraints.append({"kind": "constraint", "title": cleaned,
                                "detail": "read from the goal as a limit",
                                "numbers": _NUMBER.findall(cleaned)})
        elif _SEQUENCE.search(cleaned) or requirements:
            milestones.append({"kind": "milestone", "title": cleaned,
                               "detail": "ordered step read from the goal"})
        else:
            requirements.append({"kind": "requirement", "title": cleaned,
                                 "detail": "read from the goal"})

    if not requirements and milestones:
        first = milestones.pop(0)
        requirements.append({"kind": "requirement", "title": first["title"],
                             "detail": first["detail"]})
    if not requirements:
        requirements.append({"kind": "requirement", "title": text,
                             "detail": "the whole goal, because it had no clause"})

    items: list[dict[str, Any]] = []
    for index, item in enumerate(requirements, start=1):
        key = f"r{index}"
        items.append({"key": key, "kind": "requirement", "title": item["title"],
                      "detail": item["detail"], "ref": ""})
        items.append({
            "key": f"a{index}", "kind": "acceptance_criterion",
            "title": f"'{item['title']}' is demonstrated with evidence",
            "detail": "needs a completed task, artifact, scenario run or claim",
            "ref": key,
        })
    for index, item in enumerate(constraints, start=1):
        items.append({"key": f"c{index}", "kind": "constraint",
                      "title": item["title"], "detail": item["detail"], "ref": ""})
    for index, item in enumerate(milestones, start=1):
        items.append({"key": f"m{index}", "kind": "milestone",
                      "title": item["title"], "detail": item["detail"], "ref": ""})
    _require(len(items) <= MAX_DRAFT_ITEMS,
             f"a goal this long drafts more than {MAX_DRAFT_ITEMS} items; split it")
    return items


class SpecWorkshop:
    """Draft, edit, apply and evaluate a project specification."""

    def __init__(self, store: Any, memory: Any, claims: Any = None) -> None:
        self.store = store
        self.memory = memory
        self.claims = claims
        self._initialized = False

    def init(self) -> None:
        if self._initialized:
            return
        with self.store._tx() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS brain_spec_drafts (
                    draft_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    goal TEXT NOT NULL,
                    goal_sha256 TEXT NOT NULL,
                    items TEXT NOT NULL,
                    status TEXT NOT NULL,
                    spec_ids TEXT NOT NULL DEFAULT '',
                    created TEXT NOT NULL,
                    updated TEXT NOT NULL
                )
                """
            )
        self._initialized = True

    # ------------------------------------------------------------------ draft
    def draft(self, project_id: str, goal: str) -> dict[str, Any]:
        self.init()
        self.store.get_project(project_id)
        goal = _clean(goal, MAX_GOAL_CHARS)
        items = draft_items(goal)
        draft_id = "draft-" + uuid.uuid4().hex[:12]
        now = _now()
        with self.store._tx() as db:
            db.execute(
                "INSERT INTO brain_spec_drafts(draft_id, project_id, goal,"
                " goal_sha256, items, status, spec_ids, created, updated)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (draft_id, project_id, goal, _sha(goal), json.dumps(items),
                 "draft", "", now, now))
            self.store._append_event(db, project_id, "spec_draft_created", {
                "draft_id": draft_id, "goal_sha256": _sha(goal),
                "items": len(items)})
        return self.get(project_id, draft_id)

    def edit(self, project_id: str, draft_id: str, *, add: Iterable[dict[str, Any]] = (),
             update: dict[str, dict[str, Any]] | None = None,
             drop: Iterable[str] = ()) -> dict[str, Any]:
        """Change a draft before it becomes the specification of record."""
        draft = self._draft_row(project_id, draft_id)
        _require(draft["status"] == "draft",
                 f"the draft is {draft['status']}; an applied draft is fixed")
        items = {item["key"]: dict(item) for item in draft["items"]}

        for key in drop:
            _require(str(key) in items, f"no item {key!r} to drop")
            items.pop(str(key))

        for key, changes in (update or {}).items():
            _require(key in items, f"no item {key!r} to update")
            for field, value in changes.items():
                _require(field in {"title", "detail", "ref"},
                         f"an item has no field {field!r}")
                if field == "title":
                    _require(bool(_clean(value, MAX_TITLE_CHARS)),
                             f"item {key} needs a title")
                    items[key]["title"] = _clean(value, MAX_TITLE_CHARS)
                elif field == "detail":
                    items[key]["detail"] = _clean(value, MAX_DETAIL_CHARS)
                else:
                    items[key]["ref"] = str(value or "").strip()[:100]

        for item in add:
            _require(isinstance(item, dict), "an added item must be an object")
            kind = str(item.get("kind", "")).strip()
            _require(kind in SPEC_ITEM_KINDS, f"kind must be one of {SPEC_ITEM_KINDS}")
            title = _clean(item.get("title"), MAX_TITLE_CHARS)
            _require(bool(title), "an added item needs a title")
            key = str(item.get("key", "")).strip() or f"x{len(items) + 1}"
            _require(key not in items, f"item key {key!r} already exists")
            items[key] = {"key": key, "kind": kind, "title": title,
                          "detail": _clean(item.get("detail"), MAX_DETAIL_CHARS),
                          "ref": str(item.get("ref", "")).strip()[:100]}

        ordered = list(items.values())
        _require(len(ordered) <= MAX_DRAFT_ITEMS,
                 f"a draft is limited to {MAX_DRAFT_ITEMS} items")
        self._check_refs(ordered)
        with self.store._tx() as db:
            db.execute(
                "UPDATE brain_spec_drafts SET items=?, updated=?"
                " WHERE project_id=? AND draft_id=? AND status='draft'",
                (json.dumps(ordered), _now(), project_id, draft_id))
            self.store._append_event(db, project_id, "spec_draft_edited", {
                "draft_id": draft_id, "items": len(ordered)})
        return self.get(project_id, draft_id)

    def apply(self, project_id: str, draft_id: str) -> dict[str, Any]:
        """Write the draft into the project's spec ledger. Once."""
        draft = self._draft_row(project_id, draft_id)
        _require(draft["status"] == "draft",
                 f"the draft is already {draft['status']}")
        items = draft["items"]
        requirements = [item for item in items if item["kind"] == "requirement"]
        _require(bool(requirements), "a specification needs at least one requirement")
        self._check_refs(items)

        spec_ids: dict[str, int] = {}
        for kind in ("requirement", "constraint", "milestone", "acceptance_criterion"):
            for item in [entry for entry in items if entry["kind"] == kind]:
                spec_ids[item["key"]] = self.memory.add_spec(
                    project_id, kind, item["title"], item.get("detail", ""),
                    ref=item.get("ref", ""))
        with self.store._tx() as db:
            db.execute(
                "UPDATE brain_spec_drafts SET status='applied', spec_ids=?, updated=?"
                " WHERE project_id=? AND draft_id=? AND status='draft'",
                (json.dumps(spec_ids), _now(), project_id, draft_id))
            self.store._append_event(db, project_id, "spec_applied", {
                "draft_id": draft_id, "specs": len(spec_ids),
                "requirements": len(requirements)})
        result = self.get(project_id, draft_id)
        result["spec_ids"] = spec_ids
        return result

    # -------------------------------------------------------------- evaluate
    def satisfy(self, project_id: str, criterion_id: int, *, evidence: dict[str, Any],
                met: bool = True, note: str = "") -> dict[str, Any]:
        """Mark a criterion from evidence that already exists in this project."""
        self.init()
        record = self.memory.get_spec(project_id, int(criterion_id))
        _require(record["kind"] == "acceptance_criterion",
                 f"{criterion_id} is a {record['kind']}, not an acceptance criterion")
        _require(record["status"] in {"pending", "failed", "met"},
                 f"the criterion is {record['status']} and cannot be evaluated")
        reference = self.verify_evidence(project_id, evidence)
        status = "met" if met else "failed"
        text = reference + (f" | {_clean(note, 500)}" if note else "")
        updated = self.memory.set_spec_status(project_id, int(criterion_id),
                                              status, evidence=text)
        self.store.log_event(project_id, "acceptance_criterion_evaluated", {
            "criterion_id": int(criterion_id), "status": status,
            "evidence": reference})
        return updated

    def verify_evidence(self, project_id: str, evidence: dict[str, Any]) -> str:
        """Refuse evidence that is not real, finished and in this project."""
        _require(isinstance(evidence, dict), "evidence must be an object")
        kind = str(evidence.get("kind", "")).strip()
        raw_id = evidence.get("id")
        _require(raw_id not in (None, ""), "evidence needs an id")
        if kind == "task":
            try:
                task = self.store.get_task(project_id, str(raw_id))
            except KeyError as exc:
                raise SpecError(f"no task {raw_id} in this project") from exc
            _require(task["status"] == "completed",
                     f"task {raw_id} is {task['status']}, not completed")
            return f"task:{raw_id}"
        if kind == "artifact":
            for row in self.memory.recall(project_id=project_id, kind="artifact",
                                          limit=1000):
                if str(row["id"]) == str(raw_id):
                    return f"artifact:{raw_id}"
            raise SpecError(f"no artifact {raw_id} in this project")
        if kind == "scenario":
            try:
                run = self.store.get_scenario_run(project_id, str(raw_id))
            except KeyError as exc:
                raise SpecError(f"no scenario run {raw_id} in this project") from exc
            _require(run["ok"], f"scenario run {raw_id} did not pass")
            return f"scenario:{raw_id}"
        if kind == "claim":
            _require(self.claims is not None,
                     "this Brain has no claim ledger to check evidence against")
            try:
                wanted = int(raw_id)
            except (TypeError, ValueError) as exc:
                raise SpecError(f"claim evidence needs a numeric id, not {raw_id!r}") from exc
            for claim in self.claims.list(project_id):
                if int(claim["id"]) == wanted:
                    _require(claim["verified"],
                             f"claim {wanted} is not verified")
                    return f"claim:{wanted}"
            raise SpecError(f"no claim {wanted} in this project")
        raise SpecError(
            "evidence kind must be task, artifact, scenario or claim")

    def coverage(self, project_id: str) -> dict[str, Any]:
        """Progress that comes from criteria, not from optimism."""
        self.init()
        self.store.get_project(project_id)
        criteria = self.memory.list_spec(project_id, kind="acceptance_criterion")
        counted = [item for item in criteria if item["status"] != "dropped"]
        met = [item for item in counted if item["status"] == "met"]
        failed = [item for item in counted if item["status"] == "failed"]
        pending = [item for item in counted if item["status"] == "pending"]
        questions = self.memory.list_spec(project_id, kind="question", status="open")
        requirements = self.memory.list_spec(project_id, kind="requirement")
        milestones = self.memory.list_spec(project_id, kind="milestone")
        return {
            "project_id": project_id,
            "requirements": len(requirements),
            "milestones": len(milestones),
            "milestones_done": sum(1 for item in milestones
                                   if item["status"] == "done"),
            "criteria": len(counted),
            "met": len(met),
            "failed": len(failed),
            "pending": len(pending),
            "progress": (len(met) / len(counted)) if counted else None,
            "criteria_detail": [
                {"id": item["id"], "title": item["title"], "status": item["status"],
                 "evidence": item["evidence"], "ref": item["ref"]}
                for item in counted
            ],
            "blockers": [{"id": item["id"], "question": item["title"]}
                         for item in questions],
            "honest": bool(counted) and not pending,
        }

    def report(self, project_id: str) -> str:
        coverage = self.coverage(project_id)
        lines = [f"# Specification — {project_id}", ""]
        requirements = self.memory.list_spec(project_id, kind="requirement")
        constraints = self.memory.list_spec(project_id, kind="constraint")
        milestones = self.memory.list_spec(project_id, kind="milestone")
        lines.append("## Requirements")
        lines.extend(f"- [{item['status']}] {item['title']}" for item in requirements) \
            if requirements else lines.append("- none recorded")
        lines.append("")
        lines.append("## Constraints")
        lines.extend(f"- [{item['status']}] {item['title']}" for item in constraints) \
            if constraints else lines.append("- none recorded")
        lines.append("")
        lines.append("## Milestones")
        lines.extend(f"- [{item['status']}] {item['title']}" for item in milestones) \
            if milestones else lines.append("- none recorded")
        lines.append("")
        lines.append("## Acceptance criteria")
        marks = {"met": "x", "failed": "!", "pending": " ", "dropped": "-"}
        for item in coverage["criteria_detail"]:
            evidence = f" — {item['evidence']}" if item["evidence"] else ""
            lines.append(f"- [{marks.get(item['status'], '?')}] {item['title']}"
                         f" ({item['status']}){evidence}")
        if not coverage["criteria_detail"]:
            lines.append("- none recorded")
        lines.append("")
        if coverage["progress"] is None:
            lines.append("Progress: unknown — no acceptance criterion is recorded.")
        else:
            lines.append(
                f"Progress: {coverage['met']}/{coverage['criteria']} criteria met"
                f" ({coverage['progress']:.0%}); {coverage['pending']} pending,"
                f" {coverage['failed']} failed.")
        if coverage["blockers"]:
            lines.append("")
            lines.append("## Open questions")
            lines.extend(f"- {item['question']}" for item in coverage["blockers"])
        return "\n".join(lines)

    # ------------------------------------------------------------------- read
    def get(self, project_id: str, draft_id: str) -> dict[str, Any]:
        return self._draft_row(project_id, draft_id)

    def list(self, project_id: str, status: str | None = None) -> list[dict[str, Any]]:
        self.init()
        self.store.get_project(project_id)
        with self.store._ro() as db:
            if status:
                rows = db.execute(
                    "SELECT * FROM brain_spec_drafts WHERE project_id=? AND status=?"
                    " ORDER BY created DESC, draft_id", (project_id, status)).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM brain_spec_drafts WHERE project_id=?"
                    " ORDER BY created DESC, draft_id", (project_id,)).fetchall()
        return [self._row_to_dict(row) for row in rows]

    def _draft_row(self, project_id: str, draft_id: str) -> dict[str, Any]:
        self.init()
        self.store.get_project(project_id)
        with self.store._ro() as db:
            row = db.execute(
                "SELECT * FROM brain_spec_drafts WHERE project_id=? AND draft_id=?",
                (project_id, (draft_id or "").strip())).fetchone()
        if row is None:
            raise KeyError(draft_id)
        return self._row_to_dict(row)

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any]:
        item = dict(row)
        item["items"] = json.loads(item["items"])
        item["spec_ids"] = json.loads(item["spec_ids"]) if item["spec_ids"] else {}
        return item

    @staticmethod
    def _check_refs(items: list[dict[str, Any]]) -> None:
        keys = {item["key"] for item in items}
        for item in items:
            ref = str(item.get("ref", "")).strip()
            if not ref:
                continue
            _require(ref in keys, f"item {item['key']} refers to unknown item {ref}")
            _require(ref != item["key"], f"item {item['key']} refers to itself")
            if item["kind"] == "acceptance_criterion":
                target = [entry for entry in items if entry["key"] == ref][0]
                _require(target["kind"] == "requirement",
                         f"criterion {item['key']} must point at a requirement")


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
