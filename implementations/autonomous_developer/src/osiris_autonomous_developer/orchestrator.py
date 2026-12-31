"""Scheduling cycle that claims real work and stages validated changes.

The orchestrator is the only component allowed to decide what happens to a
queued task. It never executes model output: it either stages already-validated
text updates through the lease-bound worker or blocks the task because no
reviewed execution adapter is configured. Publication always stays behind human
approval, so a successful cycle ends with a reviewable, blocked task.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Mapping

from .store import StateStore
from .worker import LeaseBoundWorker


@dataclass(frozen=True)
class StagingRequest:
    allowed_paths: frozenset[str]
    source_files: Mapping[str, str]
    updates: Mapping[str, str]


@dataclass(frozen=True)
class CycleResult:
    status: str
    task_id: str | None = None
    message: str = ""


class Orchestrator:
    def __init__(self, store: StateStore, owner: str = "orchestrator",
                 lease_seconds: int = 300,
                 staging_provider: Callable[[dict], StagingRequest] | None = None):
        if not owner.strip():
            raise ValueError("orchestrator owner is required")
        self.store = store
        self.owner = owner
        self.lease_seconds = lease_seconds
        self.staging_provider = staging_provider

    def run_one_cycle(self) -> CycleResult:
        if not self.store.is_enabled():
            return CycleResult("stopped", message="Kill switch is disabled.")
        task = self.store.next_queued_task()
        if task is None:
            return CycleResult("idle", message="No queued tasks.")
        if self.staging_provider is None:
            return self._block_without_adapter(task)
        return self._stage(task)

    def _block_without_adapter(self, task: dict) -> CycleResult:
        claimed = self.store.claim_next_task(self.owner, self.lease_seconds)
        if claimed is None:
            return CycleResult("idle", message="Task was claimed by another worker.")
        self.store.finish_leased_task(
            claimed["task_id"], self.owner, claimed["fencing_token"], "blocked",
            note="no reviewed execution adapter configured",
        )
        return CycleResult(
            "blocked", task_id=claimed["task_id"],
            message="Task requires a reviewed sandbox/PR adapter before execution.",
        )

    def _stage(self, task: dict) -> CycleResult:
        request = self.staging_provider(task)
        if not isinstance(request, StagingRequest):
            raise TypeError("staging_provider must return a StagingRequest")
        worker = LeaseBoundWorker(self.store, self.owner, self.lease_seconds)
        staged = worker.stage_next(
            allowed_paths=request.allowed_paths,
            source_files=request.source_files,
            updates=request.updates,
        )
        if staged is None:
            return CycleResult("idle", message="No queued tasks.")
        try:
            note = "staged validated files: " + ", ".join(staged.changed_paths)
            self.store.finish_leased_task(
                staged.task_id, self.owner, staged.fencing_token, "blocked",
                note=note,
            )
        finally:
            staged.close()
        return CycleResult("staged", task_id=staged.task_id, message=note)
