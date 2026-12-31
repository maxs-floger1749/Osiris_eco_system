"""Minimal event bus used by the legacy assistant package.

``assistant/assistant_core.py`` imports ``EventObserver`` from this module, but
the file did not exist: its body had been pasted into the end of
``command_strategies.py`` behind a stray ``62. observer.py`` heading, which also
made that module unimportable. The class is restored here, cleaned up and with a
deliberate rule: one failing subscriber must not stop the others.
"""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

Subscriber = Callable[[Any], Awaitable[None]]


class EventObserver:
    def __init__(self) -> None:
        self._subscribers: dict[str, list[Subscriber]] = {}

    def subscribe(self, event_type: str, callback: Subscriber) -> None:
        self._subscribers.setdefault(str(event_type), []).append(callback)

    def unsubscribe(self, event_type: str, callback: Subscriber) -> bool:
        handlers = self._subscribers.get(str(event_type), [])
        try:
            handlers.remove(callback)
        except ValueError:
            logging.warning("subscriber not found for event %s", event_type)
            return False
        if not handlers:
            self._subscribers.pop(str(event_type), None)
        return True

    def subscribers(self, event_type: str) -> int:
        return len(self._subscribers.get(str(event_type), []))

    async def notify(self, event_type: str, event_data: Any) -> int:
        """Deliver to every subscriber; return how many succeeded."""
        delivered = 0
        for callback in list(self._subscribers.get(str(event_type), [])):
            try:
                await callback(event_data)
                delivered += 1
            except Exception as exc:  # one bad subscriber must not silence the rest
                logging.error("subscriber failed for event %s: %s", event_type, exc)
        return delivered
