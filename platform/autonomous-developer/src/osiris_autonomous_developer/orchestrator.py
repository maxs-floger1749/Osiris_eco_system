"""Safe orchestration skeleton: scheduling only, no code execution."""
from __future__ import annotations

from dataclasses import dataclass
from .store import StateStore


@dataclass(frozen=True)
class CycleResult:
    status: str
    task_id: str | None = None
    message: str = ""


class Orchestrator:
    def __init__(self, store: StateStore):
        self.store = store

    def run_one_cycle(self) -> CycleResult:
        if not self.store.is_enabled():
            return CycleResult("stopped", message="Kill switch is disabled.")
        task = self.store.next_queued_task()
        if task is None:
            return CycleResult("idle", message="No queued tasks.")
        # Deliberately do not claim or execute a task yet. The future worker
        # must first have scoped GitHub access, AI planning, and sandbox checks.
        return CycleResult(
            "ready",
            task_id=task["task_id"],
            message="Task selected; execution adapter is not implemented.",
        )
