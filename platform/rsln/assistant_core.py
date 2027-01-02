"""The RSLN assistant, rebuilt as a thin client of the single OSIRIS Brain.

This module used to be empty, so ``facade.AssistantFacade`` could not even be
imported and the whole legacy assistant was dead code. Rather than write a second
assistant, everything durable lives in the Brain: knowledge, notes, reminders,
alarms and calendar entries go through ``BrainCore.memory``, and free-form
commands go through ``BrainCore.think``. A restart therefore loses nothing, and
the assistant inherits the Brain's approval gate, secret redaction and
per-project isolation.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

PROJECT_ID = "assistant"
PROJECT_NAME = "RSLN assistant"
KIND_KNOWLEDGE = "knowledge"
KIND_NOTE = "note"
KIND_REMINDER = "reminder"
KIND_ALARM = "alarm"
KIND_CALENDAR = "calendar"


class AssistantUnavailable(RuntimeError):
    """A capability this build cannot provide, said out loud instead of faked."""


def _load_brain():
    import sys

    root = Path(__file__).resolve().parents[2]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from implementations.brain.orchestrator import BrainCore

    return BrainCore()


class Assistant:
    """Brain-backed assistant with the API ``AssistantFacade`` expects."""

    def __init__(self, profile: str = "default",
                 knowledge_file: str = "config/knowledge.json",
                 theme: str | None = None, language: str = "ru",
                 brain: Any | None = None) -> None:
        self.brain = brain if brain is not None else _load_brain()
        self.brain.ensure_project(PROJECT_ID, PROJECT_NAME)
        self.profile = profile
        self.theme = theme
        self.language = language
        self.knowledge_file = knowledge_file
        self._import_knowledge_file(Path(knowledge_file))

    # ------------------------------------------------------------ knowledge
    def _import_knowledge_file(self, path: Path) -> None:
        """Load the legacy JSON knowledge file once, skipping what is stored."""
        if not path.is_file():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        known = {self._pattern(item) for item in self._items(KIND_KNOWLEDGE)}
        for pattern, response in data.items():
            if str(pattern) in known:
                continue
            self.brain.memory.remember(
                json.dumps({"pattern": str(pattern), "response": str(response)},
                           ensure_ascii=False),
                kind=KIND_KNOWLEDGE, domain="assistant", project_id=PROJECT_ID)

    async def add_knowledge(self, pattern: str, response: str) -> dict[str, Any]:
        memory_id = self.brain.memory.remember(
            json.dumps({"pattern": str(pattern), "response": str(response)},
                       ensure_ascii=False),
            kind=KIND_KNOWLEDGE, domain="assistant", project_id=PROJECT_ID)
        return {"ok": True, "id": memory_id, "pattern": str(pattern)}

    def _items(self, kind: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for row in self.brain.memory.recall(limit=1000, project_id=PROJECT_ID,
                                            kind=kind):
            try:
                payload = json.loads(row["content"])
            except (TypeError, ValueError):
                continue
            if isinstance(payload, dict):
                payload.setdefault("id", row["id"])
                payload.setdefault("created", row["created"])
                items.append(payload)
        return items

    @staticmethod
    def _pattern(item: dict[str, Any]) -> str:
        return str(item.get("pattern", "")).strip().lower()

    def _answer_from_knowledge(self, command: str) -> str | None:
        text = command.strip().lower()
        for item in self._items(KIND_KNOWLEDGE):
            pattern = self._pattern(item)
            if pattern and pattern in text:
                return str(item.get("response", ""))
        return None

    # ------------------------------------------------------------- commands
    async def handle_command(self, command: str) -> dict[str, Any]:
        """Answer from stored knowledge first, then ask the Brain."""
        if not str(command).strip():
            raise ValueError("command must not be empty")
        known = self._answer_from_knowledge(str(command))
        if known is not None:
            return {"ok": True, "source": "knowledge", "answer": known,
                    "profile": self.profile, "language": self.language}
        result = await asyncio.to_thread(
            self.brain.think, question=str(command), domain="general",
            project_id=PROJECT_ID, persona_hint=self.profile)
        payload = result.to_dict()
        return {"ok": payload.get("error") in (None, ""),
                "source": payload.get("mode", ""),
                "answer": payload.get("answer", ""),
                "error": payload.get("error", "") or "",
                "decision_id": payload.get("decision_id"),
                "approval_id": payload.get("approval_id"),
                "profile": self.profile, "language": self.language}

    # ------------------------------------------------- reminders and alarms
    def _record(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        memory_id = self.brain.memory.remember(
            json.dumps(payload, ensure_ascii=False), kind=kind,
            domain="assistant", project_id=PROJECT_ID)
        return {"ok": True, "id": memory_id, **payload}

    async def set_reminder(self, reminder_text: str, reminder_time: Any) -> dict:
        if not str(reminder_text).strip():
            raise ValueError("reminder text must not be empty")
        return self._record(KIND_REMINDER, {"text": str(reminder_text),
                                           "time": str(reminder_time)})

    async def get_reminders(self) -> list[dict[str, Any]]:
        return self._items(KIND_REMINDER)

    async def set_alarm(self, alarm_time: Any) -> dict[str, Any]:
        return self._record(KIND_ALARM, {"time": str(alarm_time)})

    # --------------------------------------------------------- notes/events
    async def create_note(self, title: str, text: str) -> dict[str, Any]:
        if not str(title).strip():
            raise ValueError("note title must not be empty")
        return self._record(KIND_NOTE, {"title": str(title), "text": str(text)})

    async def get_notes(self) -> list[dict[str, Any]]:
        return self._items(KIND_NOTE)

    async def delete_note(self, title: str) -> dict[str, Any]:
        """Record a deletion marker; the original note stays in the log."""
        wanted = str(title).strip().lower()
        matched = [item for item in self._items(KIND_NOTE)
                   if str(item.get("title", "")).strip().lower() == wanted]
        for item in matched:
            self.brain.memory.remember(
                json.dumps({"title": item.get("title", ""),
                            "deleted_id": item.get("id")}, ensure_ascii=False),
                kind="note_deleted", domain="assistant", project_id=PROJECT_ID)
        return {"ok": True, "deleted": len(matched)}

    async def create_calendar_event(self, name: str, time: Any) -> dict[str, Any]:
        if not str(name).strip():
            raise ValueError("event name must not be empty")
        return self._record(KIND_CALENDAR, {"name": str(name), "time": str(time)})

    async def get_calendar_events(self) -> list[dict[str, Any]]:
        return self._items(KIND_CALENDAR)

    # -------------------------------------------------------------- settings
    def switch_profile(self, profile: str) -> dict[str, Any]:
        self.profile = str(profile)
        return {"ok": True, "profile": self.profile}

    def switch_language(self, language: str) -> dict[str, Any]:
        self.language = str(language)
        return {"ok": True, "language": self.language}

    def voice_status(self) -> dict[str, Any]:
        """Report voice capability up front, so a UI can disable the microphone."""
        return {"available": False,
                "reason": "this build has no audio capture or speech recognition; "
                          "text commands work without it"}

    async def record_audio_text(self) -> str:
        raise AssistantUnavailable(self.voice_status()["reason"])
