"""Lease-bound patch staging worker; no commands, network, or repository writes."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from .sandbox import EphemeralWorkspace
from .store import StateStore


@dataclass
class StagedTask:
    task_id: str
    owner: str
    fencing_token: int
    workspace: EphemeralWorkspace
    changed_paths: tuple[str, ...]

    def close(self) -> None:
        self.workspace.close()

    def __enter__(self) -> "StagedTask":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


class LeaseBoundWorker:
    """Claim one task and stage validated text changes in a disposable workspace.

    This worker never writes to the checkout, executes code, calls GitHub, or
    marks a task complete. Test execution and PR publication require separate
    reviewed sandbox and approval integrations.
    """

    def __init__(self, store: StateStore, owner: str, lease_seconds: int = 300):
        if not owner.strip():
            raise ValueError("worker owner is required")
        self.store = store
        self.owner = owner
        self.lease_seconds = lease_seconds

    def stage_next(self, *, allowed_paths: set[str] | frozenset[str],
                   source_files: Mapping[str, str],
                   updates: Mapping[str, str]) -> StagedTask | None:
        workspace = EphemeralWorkspace(allowed_paths)
        task = None
        try:
            task = self.store.claim_next_task(self.owner, self.lease_seconds)
            if task is None:
                workspace.close()
                return None
            self.store.assert_active_lease(task["task_id"], self.owner,
                                           task["fencing_token"])
            workspace.materialize(source_files)
            changed = workspace.apply_updates(
                updates,
                lease_guard=lambda: self.store.assert_active_lease(
                    task["task_id"], self.owner, task["fencing_token"]),
            )
            return StagedTask(task["task_id"], self.owner,
                              task["fencing_token"], workspace, changed)
        except Exception as exc:
            workspace.close()
            if task is not None:
                try:
                    self.store.finish_leased_task(
                        task["task_id"], self.owner, task["fencing_token"], "queued",
                        note=f"staging failed: {type(exc).__name__}",
                    )
                except (PermissionError, ValueError):
                    # Expired leases and a tripped kill switch use normal recovery.
                    pass
            raise
