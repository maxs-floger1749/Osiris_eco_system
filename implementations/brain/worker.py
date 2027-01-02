"""Worker pool that drains the Brain queue with several concurrent workers.

The queue in ``store.py`` already provides atomic claims, leases with fencing
tokens, retries and dependency ordering. This module adds the missing piece: a
pool of workers that can share that queue, survive a restart, and stop cleanly.

Two deployment shapes use the same code:

* one process, several threads (``WorkerPool.run_until_idle``);
* several processes on different hosts against one SQLite file or shared
  database (each runs ``WorkerPool`` with its own ``owner_prefix``) — the lease
  and fencing rules make concurrent claims safe.

Work that was leased by a worker that died is recovered at start-up, never
silently dropped.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Iterable

from .dispatch import Dispatcher, RunReport, TaskReport
from .store import is_lock_error, wait_out_lock


@dataclass
class PoolReport:
    project_id: str
    reports: list[TaskReport] = field(default_factory=list)
    recovered: dict[str, list[str]] = field(default_factory=dict)
    rounds: int = 0
    stop_reason: str = ""

    @property
    def completed(self) -> int:
        return sum(1 for report in self.reports if report.status == "completed")

    @property
    def failed(self) -> int:
        return sum(1 for report in self.reports if report.status == "failed")

    @property
    def blocked(self) -> int:
        return sum(1 for report in self.reports if report.status == "blocked")

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "rounds": self.rounds,
            "completed": self.completed,
            "failed": self.failed,
            "blocked": self.blocked,
            "stop_reason": self.stop_reason,
            "recovered": self.recovered,
            "reports": [report.to_dict() for report in self.reports],
        }


class WorkerPool:
    """Run ``workers`` concurrent drains of one project queue."""

    def __init__(self, dispatcher: Dispatcher, project_id: str, *,
                 workers: int = 2, idle_sleep: float = 0.05,
                 poll_interval: float = 0.0, goal: str = "",
                 lock_retries: int = 5,
                 allowed_kinds: Iterable[str] | None = None) -> None:
        if not 1 <= int(workers) <= 32:
            raise ValueError("workers must be between 1 and 32")
        if float(idle_sleep) < 0 or float(poll_interval) < 0:
            raise ValueError("sleep intervals must not be negative")
        if not 0 <= int(lock_retries) <= 100:
            raise ValueError("lock_retries must be between 0 and 100")
        self.lock_retries = int(lock_retries)
        self.dispatcher = dispatcher
        self.store = dispatcher.store
        self.project_id = project_id
        self.workers = int(workers)
        self.idle_sleep = float(idle_sleep)
        self.poll_interval = float(poll_interval)
        self.goal = goal
        self.allowed_kinds = tuple(sorted({str(kind).strip() for kind in
                                           (allowed_kinds or ()) if str(kind).strip()}))
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._active = 0
        self._claims = 0

    # ------------------------------------------------------------- inspection
    def status(self) -> dict[str, Any]:
        with self._lock:
            active = self._active
        return {
            "project_id": self.project_id,
            "workers": self.workers,
            "active_workers": active,
            "claims": self._claims,
            "allowed_kinds": list(self.allowed_kinds),
            "stopping": self._stop.is_set(),
        }

    def stop(self) -> None:
        self._stop.set()

    def _wait_out_lock(self, function, *args, **kwargs):
        """Call a store method, waiting out bounded write-lock contention."""
        return wait_out_lock(function, *args, attempts=self.lock_retries,
                             **kwargs)

    # ------------------------------------------------------------- one round
    def _claim_one(self, worker: int) -> TaskReport | None:
        """Claim the next ready task and execute it; ``None`` when idle."""
        owner = f"pool-{worker}"
        task = self.store.claim_next(self.project_id, owner,
                                     self.dispatcher.lease_seconds,
                                     kinds=self.allowed_kinds or None)
        if task is None:
            return None
        with self._lock:
            self._claims += 1
        return self.dispatcher.execute_claimed(self.project_id, task, self.goal)

    def _worker_loop(self, worker: int, reports: list[TaskReport],
                     stop_reason: list[str]) -> None:
        contention = 0
        lock_retries = 0
        while not self._stop.is_set():
            with self._lock:
                self._active += 1
            try:
                report = self._claim_one(worker)
            except Exception as exc:  # a worker must never kill the pool
                # A backup, restore or another process can hold the write lock
                # briefly; waiting beats abandoning the run.
                if is_lock_error(exc) and lock_retries < self.lock_retries:
                    lock_retries += 1
                    time.sleep(min(0.5, 0.05 * lock_retries))
                    continue
                with self._lock:
                    stop_reason.append(f"worker_error: {type(exc).__name__}: {exc}")
                return
            finally:
                with self._lock:
                    self._active -= 1
            if report is None:
                if not self._wait_out_lock(self.store.ready_tasks,
                                           self.project_id, limit=1,
                                           kinds=self.allowed_kinds or None):
                    return
                contention += 1
                if contention > 3:
                    return
                time.sleep(0.01 * contention)
                continue
            contention = 0
            reports.append(report)
            if report.status == "deferred":
                # The task is queued again and ready; another claim would only be
                # deferred as well, so leave it for a later run.
                stop_reason.append("provider_unavailable")
                return
            if report.status in {"failed", "lease_lost"} and self.poll_interval == 0:
                continue
            if self.idle_sleep:
                time.sleep(self.idle_sleep)

    # ---------------------------------------------------------------- public
    def run_until_idle(self, max_rounds: int = 1000) -> PoolReport:
        """Drain the queue once: recovery, then one pass with all workers."""
        if not 1 <= int(max_rounds) <= 100_000:
            raise ValueError("max_rounds must be between 1 and 100000")
        report = PoolReport(self.project_id)
        try:
            self._wait_out_lock(self.store.get_project, self.project_id)
            report.recovered = self._wait_out_lock(
                self.store.recover_expired_leases, self.project_id)
        except sqlite3.OperationalError as exc:
            if not is_lock_error(exc):
                raise
            report.stop_reason = f"worker_error: {type(exc).__name__}: {exc}"
            return report
        reports: list[TaskReport] = []
        stop_reason: list[str] = []
        for round_number in range(1, int(max_rounds) + 1):
            with ThreadPoolExecutor(max_workers=self.workers,
                                    thread_name_prefix="brain-pool") as pool:
                futures = [pool.submit(self._worker_loop, index, reports,
                                       stop_reason)
                           for index in range(self.workers)]
                for future in futures:
                    future.result()
            report.rounds = round_number
            if stop_reason:
                report.stop_reason = stop_reason[0]
                break
            if self._stop.is_set():
                report.stop_reason = "stopped"
                break
            try:
                remaining = self._wait_out_lock(self.store.ready_tasks,
                                                self.project_id, limit=1,
                                                kinds=self.allowed_kinds or None)
                if not remaining and self.allowed_kinds:
                    pending = self._wait_out_lock(self.store.ready_tasks,
                                                  self.project_id, limit=1)
                    if pending:
                        report.stop_reason = "kind_not_approved"
                        break
            except sqlite3.OperationalError as exc:
                if not is_lock_error(exc):
                    raise
                report.stop_reason = f"worker_error: {type(exc).__name__}: {exc}"
                break
            if not remaining:
                report.stop_reason = "no_ready_tasks"
                break
            if self.poll_interval == 0:
                report.stop_reason = "no_progress"
                break
            time.sleep(self.poll_interval)
        if not report.stop_reason:
            report.stop_reason = "max_rounds"
        report.reports = reports
        return report

    def run_forever(self, max_cycles: int | None = None,
                    idle_cycles_before_stop: int = 3) -> PoolReport:
        """Poll the queue until stopped, ``max_cycles``, or sustained idleness."""
        report = PoolReport(self.project_id)
        cycles = idle = 0
        while not self._stop.is_set():
            if max_cycles is not None and cycles >= int(max_cycles):
                report.stop_reason = "max_cycles"
                break
            batch = self.run_until_idle()
            report.reports.extend(batch.reports)
            report.rounds += batch.rounds
            if batch.recovered:
                report.recovered = batch.recovered
            cycles += 1
            idle = idle + 1 if not batch.reports else 0
            if idle >= int(idle_cycles_before_stop):
                report.stop_reason = "idle"
                break
            time.sleep(self.poll_interval or self.idle_sleep)
        if not report.stop_reason:
            report.stop_reason = "stopped"
        return report

    def run(self, max_tasks: int = 50) -> RunReport:
        """Compatibility shim: one ``Dispatcher.run`` call for this project."""
        return self.dispatcher.run(self.project_id, max_parallel=self.workers,
                                   max_tasks=max_tasks, goal=self.goal)
