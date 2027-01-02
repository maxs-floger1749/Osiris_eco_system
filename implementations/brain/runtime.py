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
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from . import monitoring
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
                 sleep: Callable[[float], None] | None = None,
                 preflight: Callable[[], Any] | None = None,
                 stop_file: str | Path | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 cycle_audit: bool = True,
                 allowed_kinds: Iterable[str] | None = None,
                 snapshot_every_sec: float | None = None) -> None:
        if not 0.0 <= float(interval_sec) <= 3600:
            raise ValueError("interval_sec must be between 0 and 3600")
        if snapshot_every_sec is not None and float(snapshot_every_sec) < 0:
            raise ValueError("snapshot_every_sec must not be negative")
        self.brain = brain
        self.interval_sec = float(interval_sec)
        self.max_parallel = max_parallel
        self.max_tasks = max_tasks
        self.stop_file = Path(stop_file) if stop_file is not None else None
        self.allowed_kinds = tuple(sorted({str(kind).strip() for kind in
                                           (allowed_kinds or ()) if str(kind).strip()}))
        self.cycle_audit = bool(cycle_audit)
        self._sleep = sleep
        self._clock = clock
        self._preflight = preflight if preflight is not None else brain.preflight
        self._stop = threading.Event()
        self.stop_reason = ""
        self.cycles = 0
        self.started_at = 0.0
        self.projects: list[str] = []
        self.snapshot_every_sec = (None if snapshot_every_sec is None
                                   else float(snapshot_every_sec))
        self.snapshots_captured = 0
        self.snapshot_error = ""
        self._last_snapshot_at = 0.0

    def stop(self) -> None:
        self._stop.set()

    def stop_signal(self) -> str:
        """Why a run should not start another cycle, or an empty string."""
        if self._stop.is_set():
            return "stopped"
        if self.stop_file is not None and self.stop_file.exists():
            return "stop_file"
        return ""

    def wait(self, seconds: float) -> None:
        """Sleep, but wake immediately when the runtime is asked to stop.

        A caller that injects its own sleeper owns that behaviour, which is how
        the time-budget tests drive the clock without waiting in real time.
        """
        if self._sleep is not None:
            self._sleep(seconds)
            return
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
                        kinds=self.allowed_kinds or None,
                    )
            except Exception as exc:  # one broken project must not stop the loop
                entry["error"] = f"{type(exc).__name__}: {exc}"
            report.projects.append(entry)
        return report

    def _maybe_capture(self, projects: Sequence[str]) -> None:
        """Fill the fleet series on a schedule; a failure must not stop work."""
        if self.snapshot_every_sec is None:
            return
        moment = time.time()
        if (self._last_snapshot_at
                and moment - self._last_snapshot_at < self.snapshot_every_sec):
            return
        try:
            monitoring.capture(self.brain, projects, now=moment)
        except Exception as exc:  # monitoring must never kill the loop
            self.snapshot_error = f"{type(exc).__name__}: {exc}"[:200]
            return
        self.snapshots_captured += 1
        self._last_snapshot_at = moment
        self.snapshot_error = ""

    def _audit(self, event_type: str, payload: dict[str, Any]) -> None:
        try:
            self.brain.store.log_event(None, event_type, payload)
        except Exception:  # the audit trail must not kill the loop
            pass

    def _cycle_summary(self, report: CycleReport) -> dict[str, Any]:
        """Compact per-project outcome: counts, never whole run reports."""
        entries: list[dict[str, Any]] = []
        for entry in report.projects:
            item: dict[str, Any] = {"project_id": entry.get("project_id")}
            if "skipped" in entry:
                item["skipped"] = entry["skipped"]
            run = entry.get("run")
            if run:
                item.update({"completed": run.get("completed", 0),
                             "failed": run.get("failed", 0),
                             "deferred": run.get("deferred", 0),
                             "stop_reason": run.get("stop_reason", "")})
            if "error" in entry:
                item["error"] = entry["error"][:200]
            entries.append(item)
        return {"index": report.index, "projects": entries}

    def status(self) -> dict[str, Any]:
        """What an operator needs to see about the loop itself."""
        elapsed = round(self._clock() - self.started_at, 3) if self.started_at else 0.0
        return {
            "projects": list(self.projects),
            "interval_sec": self.interval_sec,
            "cycles": self.cycles,
            "stop_reason": self.stop_reason,
            "elapsed_sec": elapsed,
            "stop_file": str(self.stop_file) if self.stop_file else "",
            "allowed_kinds": list(self.allowed_kinds),
            "snapshot_every_sec": self.snapshot_every_sec,
            "snapshots_captured": self.snapshots_captured,
            "snapshot_error": self.snapshot_error,
            "stop_requested": bool(self.stop_signal()),
        }

    def run_forever(self, projects: Iterable[str], max_cycles: int | None = None,
                    on_cycle: Callable[[CycleReport], None] | None = None,
                    max_seconds: float | None = None) -> list[CycleReport]:
        """Run bounded cycles until a limit, a stop request or a stop file.

        ``max_seconds`` bounds wall-clock time so an unattended loop cannot run
        past the window an operator approved. Every cycle can be audited, and
        the reason the loop ended is recorded, so a restart is explainable.
        """
        if max_seconds is not None and float(max_seconds) < 0:
            raise ValueError("max_seconds must not be negative")
        project_ids = list(projects)
        if not project_ids:
            raise ValueError("at least one project id is required")
        for project_id in project_ids:
            self.brain.ensure_project(project_id)
        reports: list[CycleReport] = []
        self.projects = project_ids
        self.stop_reason = ""
        self.cycles = 0
        self.started_at = self._clock()
        self._audit("runtime_started", {
            "projects": project_ids, "interval_sec": self.interval_sec,
            "max_cycles": max_cycles, "max_seconds": max_seconds,
            "stop_file": str(self.stop_file) if self.stop_file else "",
            "allowed_kinds": list(self.allowed_kinds),
            "snapshot_every_sec": self.snapshot_every_sec,
        })
        index = 0
        while True:
            reason = self.stop_signal()
            if reason:
                self.stop_reason = reason
                break
            if max_cycles is not None and index >= int(max_cycles):
                self.stop_reason = "max_cycles"
                break
            if max_seconds is not None and self._clock() - self.started_at >= float(max_seconds):
                self.stop_reason = "max_seconds"
                break
            report = self.run_once(project_ids, index=index)
            reports.append(report)
            self.cycles = index + 1
            self._maybe_capture(project_ids)
            if self.cycle_audit:
                payload = self._cycle_summary(report)
                payload["resources"] = report.resources.get("status", "")
                self._audit("runtime_cycle", payload)
            if on_cycle is not None:
                on_cycle(report)
            index += 1
            if max_seconds is not None and self._clock() - self.started_at >= float(max_seconds):
                self.stop_reason = "max_seconds"
                break
            self.wait(self.interval_sec)
        elapsed = round(self._clock() - self.started_at, 3)
        self._audit("runtime_stopped", {"cycles": len(reports),
                                        "reason": self.stop_reason,
                                        "elapsed_sec": elapsed})
        return reports
