"""Clarification and design discussion with the human.

The Brain already stored open questions, decisions and rejected options, but the
three were not connected: an answer was a free note, nothing recorded which
question it closed, and choosing between alternative designs left no trace of
the alternatives that were turned down. This module makes the conversation a
durable object:

- a question can carry candidate options, each with its trade-off;
- answering either picks one option or rejects all of them with a reason;
- a picked option becomes a decision whose "alternatives" field names the
  options it beat, and every option that lost becomes a ``rejected_option``
  record with the trade-off and the reason it was dropped;
- the answer text is stored on the question itself, so a question and its
  answer cannot drift apart.

An answer is a human statement, not evidence: it never meets an acceptance
criterion, and nothing here claims the chosen design is correct - only that the
human chose it and why.
"""
from __future__ import annotations

import json
from typing import Any, Mapping, Sequence

from .memory import BrainMemory
from .store import BrainStore


class DialogueError(ValueError):
    """A conversation request that cannot be honoured as stated."""


def _text(value: Any, field: str, *, limit: int = 2000) -> str:
    text = str(value or "").strip()
    if not text:
        raise DialogueError(f"{field} must be a non-empty string")
    return text[:limit]


def _normalise_options(options: Sequence[Any] | None) -> list[dict[str, str]]:
    """Accept ``{"key", "title", "tradeoff"}`` mappings or ``key=title`` strings."""
    if not options:
        return []
    normalised: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in options:
        if isinstance(raw, Mapping):
            key = _text(raw.get("key"), "option key", limit=60)
            title = _text(raw.get("title"), "option title")
            tradeoff = str(raw.get("tradeoff") or "").strip()[:1000]
        else:
            text = str(raw).strip()
            key, _, title = text.partition("=")
            key = _text(key, "option key", limit=60)
            title = _text(title or key, "option title")
            tradeoff = ""
        if key in seen:
            raise DialogueError(f"option {key} is listed twice")
        seen.add(key)
        normalised.append({"key": key, "title": title, "tradeoff": tradeoff})
    if len(normalised) < 2:
        raise DialogueError("a design discussion needs at least two options")
    return normalised


def _parse_detail(detail: str) -> dict[str, Any]:
    try:
        parsed = json.loads(detail or "{}")
    except (TypeError, ValueError):
        return {"because": str(detail or "")}
    return parsed if isinstance(parsed, dict) else {"because": str(detail or "")}


class Dialogue:
    """Questions, answers and design choices, kept in the project's memory."""

    def __init__(self, store: BrainStore, memory: BrainMemory) -> None:
        self.store = store
        self.memory = memory

    def ask(self, project_id: str, question: Any, *, because: str = "",
            options: Sequence[Any] | None = None,
            detail: str = "") -> dict[str, Any]:
        self.store.get_project(project_id)
        text = _text(question, "question")
        choice = _normalise_options(options)
        record = {
            "because": str(because or "").strip()[:1000],
            "detail": str(detail or "").strip()[:2000],
            "options": choice,
        }
        record_id = self.memory.ask_question(
            project_id, text, json.dumps(record, ensure_ascii=False))
        self.store.log_event(project_id, "question_asked", {
            "question_id": record_id, "options": [item["key"] for item in choice]})
        return self.question(project_id, record_id)

    def answer(self, project_id: str, question_id: int, answer: Any, *,
               chosen: str | None = None, reason: str = "") -> dict[str, Any]:
        """Close a question, and when options exist record the design decision."""
        row = self.question(project_id, question_id)
        if row["status"] != "open":
            raise DialogueError(f"question {question_id} is {row['status']}, "
                                "not open")
        text = _text(answer, "answer")
        options = row["options"]
        if options and chosen is not None:
            keys = [item["key"] for item in options]
            if chosen not in keys:
                raise DialogueError(f"chosen must be one of {keys}")
        if chosen is not None and not options:
            raise DialogueError("there is no option to choose from")
        if options and chosen is None and not reason.strip():
            raise DialogueError("rejecting every option needs a reason")

        resolved = self.memory.resolve_question(project_id, question_id, text)
        decision_id = None
        rejected: list[int] = []
        if options:
            picked = [item for item in options if item["key"] == chosen]
            losers = [item for item in options if item["key"] != chosen]
            if picked:
                option = picked[0]
                decision_id = self.memory.record_decision(
                    f"{row['question']} → {option['title']}",
                    project_id=project_id, reason=str(reason or "").strip(),
                    alternatives="; ".join(item["title"] for item in losers),
                    rationale=option["tradeoff"])
            for item in losers:
                detail = f"trade-off: {item['tradeoff'] or 'не записан'}; "
                detail += (f"rejected in favour of {picked[0]['title']}"
                           if picked else f"rejected: {reason.strip()}")
                rejected.append(self.memory.add_spec(
                    project_id, "rejected_option", item["title"], detail))
        self.store.log_event(project_id, "question_answered", {
            "question_id": question_id, "chosen": chosen,
            "decision_id": decision_id, "rejected_options": rejected})
        return {**self.question(project_id, question_id),
                "decision_id": decision_id, "rejected_options": rejected,
                "resolution": resolved.get("resolution", text)}

    def question(self, project_id: str, question_id: int) -> dict[str, Any]:
        for item in self.memory.list_spec(project_id):
            if item["id"] != int(question_id):
                continue
            if item["kind"] != "question":
                raise DialogueError(f"record {question_id} is a {item['kind']}, "
                                    "not a question")
            parsed = _parse_detail(item["detail"])
            return {**item,
                    "question": item["title"],
                    "because": parsed.get("because", ""),
                    "context": parsed.get("detail", ""),
                    "options": parsed.get("options", []),
                    "resolution": item.get("resolution", "")}
        raise KeyError(question_id)

    def threads(self, project_id: str) -> dict[str, Any]:
        """Every question with its options, answer and the decision it produced."""
        self.store.get_project(project_id)
        questions = [self.question(project_id, item["id"])
                     for item in self.memory.list_spec(project_id, kind="question")]
        open_items = [item for item in questions if item["status"] == "open"]
        decisions = [(item["decision"], item["id"])
                     for item in self.memory.list_decisions(project_id, limit=200)]
        for item in questions:
            item["decision_id"] = None
            if item["status"] != "answered":
                continue
            prefix = f"{item['question']} → "
            item["decision_id"] = next(
                (did for text, did in decisions if text.startswith(prefix)), None)
        return {
            "project_id": project_id,
            "questions": questions,
            "open": open_items,
            "answered": [item for item in questions
                         if item["status"] == "answered"],
            "blocked": bool(open_items),
            "rejected_options": self.memory.list_spec(
                project_id, kind="rejected_option"),
        }
