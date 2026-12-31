"""Continuous Brain runtime: run project queues on a loop, safely.

The runtime is deliberately boring. One cycle asks every requested project for
pending work, dispatches it, records the outcome and sleeps. It never retries on
its own: retries, backoff and lease recovery live in the store and dispatcher,
so a restart resumes exactly where the durable state says it should.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

from .orchestrator import BrainCore
from .resources import ResourceBlocked


@dataclass
class CycleReport:
    index: int
    started_at: float
    projects: list[dict[str, Any]] = field(default_factory=list)
    resources: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "started_at": self.started_at,
            "resources": self.resources,
            "projects": self.projects,
        }


class BrainRuntime:
    def __init__(self, brain: BrainCore, interval_sec: float = 2.0,
                 max_parallel: int | None = None,
                 max_tasks: int | None = None,
                 sleep: Callable[[float], None] = time.sleep,
                 preflight: Callable[[], Any] | None = None) -> None:
        if not 0.0 <= float(interval_sec) <= 3600:
            raise ValueError("interval_sec must be between 0 and 3600")
        self.brain = brain
        self.interval_sec = float(interval_sec)
        self.max_parallel = max_parallel
        self.max_tasks = max_tasks
        self._sleep = sleep
        self._preflight = preflight if preflight is not None else brain.preflight
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def wait(self, seconds: float) -> None:
        """Sleep, but wake immediately when the runtime is asked to stop."""
        self._stop.wait(seconds)

    def pending_projects(self, projects: Sequence[str]) -> list[str]:
        pending: list[str] = []
        for project_id in projects:
            counts = self.brain.store.task_counts(project_id)
            if counts["queued"] or counts["in_progress"]:
                pending.append(project_id)
        return pending

    def run_once(self, projects: Iterable[str], index: int = 0) -> CycleReport:
        report = CycleReport(index=index, started_at=time.time())
        try:
            report.resources = self._preflight().to_dict()
        except ResourceBlocked as exc:
            # Fail closed: report the blocker and start no work this cycle.
            report.resources = {"status": "critical", "blocked": str(exc)}
            report.projects = [{"project_id": project_id, "skipped": "resources",
                                "detail": str(exc)} for project_id in projects]
            return report
        except Exception as exc:  # a broken probe must not stop the loop
            report.resources = {"status": "unknown",
                                "error": f"{type(exc).__name__}: {exc}"}
        for project_id in projects:
            entry: dict[str, Any] = {"project_id": project_id}
            try:
                counts = self.brain.store.task_counts(project_id)
                if self.brain.store.is_paused():
                    entry.update({"skipped": "paused", "tasks": counts})
                elif not counts["queued"] and not counts["in_progress"]:
                    entry.update({"skipped": "idle", "tasks": counts})
                else:
                    entry["run"] = self.brain.run(
                        project_id,
                        max_parallel=self.max_parallel,
                        max_tasks=self.max_tasks,
                    )
            except Exception as exc:  # one broken project must not stop the loop
                entry["error"] = f"{type(exc).__name__}: {exc}"
            report.projects.append(entry)
        return report

    def run_forever(self, projects: Iterable[str], max_cycles: int | None = None,
                    on_cycle: Callable[[CycleReport], None] | None = None
                    ) -> list[CycleReport]:
        project_ids = list(projects)
        if not project_ids:
            raise ValueError("at least one project id is required")
        for project_id in project_ids:
            self.brain.ensure_project(project_id)
        reports: list[CycleReport] = []
        index = 0
        while not self._stop.is_set():
            if max_cycles is not None and index >= max_cycles:
                break
            report = self.run_once(project_ids, index=index)
            reports.append(report)
            if on_cycle is not None:
                on_cycle(report)
            index += 1
            if max_cycles is not None and index >= max_cycles:
                break
            self.wait(self.interval_sec)
        return reports
