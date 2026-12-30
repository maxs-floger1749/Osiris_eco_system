from __future__ import annotations

from dataclasses import replace
from typing import Dict, List

from .schema import TaskEnvelope, TaskState


class IdempotentTaskQueue:
    """Durable-style in-memory task ledger keyed by idempotency_key."""

    def __init__(self) -> None:
        self._by_key: Dict[str, str] = {}
        self._tasks: Dict[str, TaskEnvelope] = {}

    def enqueue(self, task: TaskEnvelope) -> tuple[TaskEnvelope, bool]:
        existing_id = self._by_key.get(task.idempotency_key)
        if existing_id is not None:
            return self._tasks[existing_id], False
        self._by_key[task.idempotency_key] = task.task_id
        self._tasks[task.task_id] = task
        return task, True

    def get(self, task_id: str) -> TaskEnvelope | None:
        return self._tasks.get(task_id)

    def transition(self, task_id: str, next_state: TaskState, increment_attempt: bool = False) -> TaskEnvelope:
        task = self._tasks[task_id]
        attempt = task.attempt + 1 if increment_attempt else task.attempt
        updated = replace(task, state=next_state, attempt=attempt)
        self._tasks[task_id] = updated
        return updated

    def list_by_state(self, state: TaskState) -> List[TaskEnvelope]:
        return [t for t in self._tasks.values() if t.state is state]
