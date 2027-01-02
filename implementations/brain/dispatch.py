"""Parallel task dispatcher: leases, dependencies, verification, retries.

One dispatch round claims up to ``max_parallel`` ready tasks and runs them in a
thread pool. Each task is claimed under a fencing token, executed by the agent
registered for its kind, verified, and only then completed. Failures release the
lease and requeue the task with backoff until ``max_attempts`` is reached, after
which the task and its dependents are blocked so the queue cannot spin forever.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from .agents import AgentError, AgentRegistry
from .guard import redact_mapping
from .memory import BrainMemory
from .store import (
    ApprovalRequired, BrainStore, LeaseError, ProjectMismatch, StoreError,
    TaskNotFound, is_lock_error, wait_out_lock,
)
from .verification import ResultVerifier, VerificationResult


@dataclass(frozen=True)
class TaskReport:
    task_id: str
    status: str
    attempts: int
    error: str = ""
    verification: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "status": self.status,
            "attempts": self.attempts,
            "error": self.error,
            "verification": self.verification,
        }


@dataclass
class RunReport:
    project_id: str
    rounds: int = 0
    reports: list[TaskReport] = field(default_factory=list)
    awaiting_approval: list[str] = field(default_factory=list)
    recovered: dict[str, list[str]] = field(default_factory=dict)
    unapproved: list[str] = field(default_factory=list)
    stop_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "rounds": self.rounds,
            "stop_reason": self.stop_reason,
            "awaiting_approval": list(self.awaiting_approval),
            "recovered": dict(self.recovered),
            "reports": [report.to_dict() for report in self.reports],
            "completed": sum(1 for r in self.reports if r.status == "completed"),
            "failed": sum(1 for r in self.reports if r.status == "failed"),
            "deferred": sum(1 for r in self.reports if r.status == "deferred"),
            "unapproved": list(self.unapproved),
        }


def _approved_kinds(kinds: Iterable[str] | None) -> frozenset[str] | None:
    """Approved task kinds, or ``None`` when the caller approved everything."""
    if kinds is None:
        return None
    cleaned = {str(kind).strip() for kind in kinds if str(kind).strip()}
    return frozenset(cleaned) or None


class Dispatcher:
    def __init__(
        self,
        store: BrainStore,
        registry: AgentRegistry,
        verifier: ResultVerifier,
        memory: BrainMemory,
        max_parallel: int = 4,
        lease_seconds: int = 300,
        backoff_seconds: float = 0.5,
        owner_prefix: str = "brain",
        max_cost_per_project: float = 0.0,
        heartbeat: bool = True,
        max_repairs: int = 1,
        lock_retries: int = 5,
        task_guard: Callable[[dict[str, Any]], str | None] | None = None,
    ) -> None:
        if not 1 <= int(max_parallel) <= 32:
            raise ValueError("max_parallel must be between 1 and 32")
        if not 0 <= int(max_repairs) <= 3:
            raise ValueError("max_repairs must be between 0 and 3")
        if float(max_cost_per_project) < 0:
            raise ValueError("max_cost_per_project must not be negative")
        if not 0 <= int(lock_retries) <= 100:
            raise ValueError("lock_retries must be between 0 and 100")
        self.lock_retries = int(lock_retries)
        self.max_cost_per_project = float(max_cost_per_project)
        self.store = store
        self.registry = registry
        self.verifier = verifier
        self.memory = memory
        self.task_guard = task_guard
        self.max_parallel = int(max_parallel)
        self.lease_seconds = int(lease_seconds)
        self.backoff_seconds = float(backoff_seconds)
        self.owner_prefix = owner_prefix
        self.heartbeat = bool(heartbeat)
        self.max_repairs = int(max_repairs)
        self._counter = 0
        self._counter_lock = threading.Lock()

    def _owner(self) -> str:
        with self._counter_lock:
            self._counter += 1
            return f"{self.owner_prefix}-{threading.get_ident()}-{self._counter}"

    # -------------------------------------------------------------- run loop
    def run(self, project_id: str, max_parallel: int | None = None,
            max_tasks: int = 50, max_rounds: int = 50,
            goal: str = "", kinds: Iterable[str] | None = None,
            max_seconds: float | None = None) -> RunReport:
        """Drain ready work; ``kinds`` limits the run to approved task kinds."""
        parallel = self.max_parallel if max_parallel is None else int(max_parallel)
        if not 1 <= parallel <= 32:
            raise ValueError("max_parallel must be between 1 and 32")
        if not 1 <= int(max_tasks) <= 1000:
            raise ValueError("max_tasks must be between 1 and 1000")
        deadline: float | None = None
        if max_seconds is not None:
            if not 0 < float(max_seconds) <= 86400:
                raise ValueError("max_seconds must be between 0 and 86400")
            deadline = time.monotonic() + float(max_seconds)
        report = RunReport(project_id=project_id)
        try:
            wait_out_lock(self.store.get_project, project_id,
                          attempts=self.lock_retries)
            report.recovered = wait_out_lock(
                self.store.recover_expired_leases, project_id,
                attempts=self.lock_retries)
            return self._run_rounds(project_id, parallel, max_tasks, max_rounds,
                                    goal, report, _approved_kinds(kinds),
                                    deadline=deadline)
        except sqlite3.OperationalError as exc:
            if not is_lock_error(exc):
                raise
            # Another writer outlasted our retries: report it, keep the queue.
            report.stop_reason = "database_locked"
            return report

    def _run_rounds(self, project_id: str, parallel: int, max_tasks: int,
                    max_rounds: int, goal: str, report: RunReport,
                    kinds: frozenset[str] | None = None,
                    deadline: float | None = None) -> RunReport:
        executed = 0
        while executed < int(max_tasks) and report.rounds < int(max_rounds):
            if deadline is not None and time.monotonic() >= deadline:
                # Stop before leasing anything new: a leased task is work we owe.
                report.stop_reason = "time_limit"
                break
            if self.store.is_paused():
                report.stop_reason = "paused"
                break
            if self._quota_exhausted(project_id):
                report.stop_reason = "quota_exceeded"
                break
            ready = wait_out_lock(self.store.ready_tasks, project_id,
                                  limit=parallel * 2,
                                  attempts=self.lock_retries)
            if not ready:
                report.stop_reason = "no_ready_tasks"
                break
            if kinds is not None:
                approved = [task for task in ready if task["kind"] in kinds]
                if not approved:
                    # The queue has work, but none of it is inside the scope an
                    # operator approved for this run.
                    report.unapproved = sorted(task["task_id"] for task in ready)
                    self.store.log_event(project_id, "task_policy_skipped", {
                        "tasks": report.unapproved,
                        "approved_kinds": sorted(kinds),
                    })
                    report.stop_reason = "kind_not_approved"
                    break
                ready = approved
            runnable, awaiting = self._partition_by_approval(project_id, ready)
            if awaiting:
                report.awaiting_approval.extend(awaiting)
            if not runnable:
                report.stop_reason = "awaiting_approval"
                break
            batch = runnable[: max(1, min(parallel, int(max_tasks) - executed))]
            report.rounds += 1
            round_reports = self._run_batch(project_id, batch, goal)
            for task_report in round_reports:
                report.reports.append(task_report)
                executed += 1
            if all(item.status == "deferred" for item in round_reports):
                report.stop_reason = "provider_unavailable"
                break
        if not report.stop_reason:
            if any(item.status == "skipped_budget" for item in report.reports):
                report.stop_reason = "quota_exceeded"
            elif executed >= int(max_tasks):
                # The run did its quota of tasks; that is a task limit, not money.
                report.stop_reason = "task_limit"
            else:
                report.stop_reason = "no_ready_tasks"
        return report

    def _partition_by_approval(
        self, project_id: str, ready: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], list[str]]:
        runnable: list[dict[str, Any]] = []
        awaiting: list[str] = []
        for task in ready:
            approval_id = task.get("approval_id")
            if not approval_id:
                runnable.append(task)
                continue
            try:
                approval = self.store.get_approval(project_id, approval_id)
            except KeyError:
                self.store.block_task(project_id, task["task_id"],
                                      "approval record is missing")
                continue
            status = approval["status"]
            if status == "approved":
                runnable.append(task)
            elif status == "pending":
                awaiting.append(task["task_id"])
            else:
                self.store.block_task(
                    project_id, task["task_id"],
                    f"approval {approval_id} is {status}",
                )
        return runnable, awaiting

    def _run_batch(self, project_id: str, batch: list[dict[str, Any]],
                   goal: str) -> list[TaskReport]:
        if len(batch) == 1:
            return [self._execute(project_id, batch[0]["task_id"], goal)]
        with ThreadPoolExecutor(max_workers=len(batch),
                                thread_name_prefix="osiris-brain") as pool:
            futures = [
                pool.submit(self._execute, project_id, task["task_id"], goal)
                for task in batch
            ]
            return [future.result() for future in futures]

    # ----------------------------------------------------------- one task run
    def execute_task(self, project_id: str, task_id: str,
                     goal: str = "") -> TaskReport:
        """Claim and run one task; the public entry point for a worker pool."""
        return self._execute(project_id, task_id, goal)

    def _execute(self, project_id: str, task_id: str, goal: str) -> TaskReport:
        owner = self._owner()
        try:
            task = self.store.claim_task(project_id, task_id, owner,
                                         self.lease_seconds)
        except ApprovalRequired as exc:
            return TaskReport(task_id, "awaiting_approval", 0, str(exc))
        except (LeaseError, StoreError) as exc:
            return TaskReport(task_id, "skipped", 0, str(exc))
        except (TaskNotFound, ProjectMismatch) as exc:
            return TaskReport(task_id, "failed", 0, str(exc))
        except sqlite3.OperationalError as exc:
            if not is_lock_error(exc):
                raise
            return TaskReport(task_id, "skipped", 0, f"database is locked: {exc}")

        return self.execute_claimed(project_id, task, goal)

    def execute_claimed(self, project_id: str, task: dict[str, Any],
                        goal: str = "") -> TaskReport:
        """Run an already-leased task; the lease owner and token come from it."""
        task_id = task["task_id"]
        owner = str(task["lease_owner"])
        fencing_token = int(task["fencing_token"])
        stop_heartbeat = self._start_heartbeat(project_id, task_id, owner,
                                               fencing_token)
        try:
            if self._quota_exhausted(project_id):
                return self._release_for_budget(project_id, task, owner,
                                                fencing_token)
            if self.task_guard is not None:
                denial = self.task_guard(task)
                if denial:
                    # Retrying cannot change a policy, so the task is blocked
                    # rather than requeued, and its dependents go with it.
                    return self._block(project_id, task, owner, fencing_token,
                                       f"domain policy: {denial}")
            agent = self.registry.get(task["kind"])
            context = self._context(project_id, task, goal)
            result, verification = self._run_with_repair(
                project_id, task, agent, context)
            if not verification.ok:
                return self._fail(project_id, task, owner, fencing_token,
                                  "verification failed: " + "; ".join(verification.reasons),
                                  verification)
            redacted = redact_mapping(result)
            self._record_usage(project_id, task_id, redacted)
            finished = self.store.finish_task(
                project_id, task_id, owner, fencing_token, "completed",
                result=redacted,
            )
            self.memory.record_artifact(
                project_id, task_id,
                f"{task['title']}\n{redacted.get('output', '')}",
            )
            return TaskReport(task_id, finished["status"], finished["attempts"],
                              verification=verification.to_dict())
        except AgentError as exc:
            if exc.transient:
                return self._defer(project_id, task, owner, fencing_token, str(exc))
            return self._fail(project_id, task, owner, fencing_token, str(exc))
        except Exception as exc:  # agent failure must not kill the queue
            return self._fail(project_id, task, owner, fencing_token,
                              f"{type(exc).__name__}: {exc}")
        finally:
            stop_heartbeat()

    def _run_with_repair(self, project_id: str, task: dict[str, Any],
                         agent: Any, context: dict[str, Any],
                         ) -> tuple[dict[str, Any], VerificationResult]:
        """Run the agent, then let it fix its own rejected output.

        A rejected result is not thrown away immediately: the verification
        reasons and the previous output go back to the agent as ``repair``
        context, up to ``max_repairs`` times, so a retry is informed instead of
        blind. Every repair is audited.
        """
        result = agent.run(task, context)
        verification = self._verify(project_id, task, result)
        repairs = 0
        while not verification.ok and repairs < self.max_repairs:
            repairs += 1
            self.store.log_event(project_id, "task_repair", {
                "task_id": task["task_id"], "attempt": repairs,
                "reasons": list(verification.reasons),
            })
            context = dict(context)
            context["repair"] = {
                "attempt": repairs,
                "reasons": list(verification.reasons),
                "previous_output": redact_mapping(result),
            }
            result = agent.run(task, context)
            verification = self._verify(project_id, task, result)
        return result, verification

    def _verify(self, project_id: str, task: dict[str, Any],
                result: dict[str, Any]) -> VerificationResult:
        verification = self.verifier.verify(task, result)
        if verification.judge is not None:
            self.store.log_event(project_id, "task_judged",
                                 {"task_id": task["task_id"],
                                  **verification.judge})
        return verification

    def _start_heartbeat(self, project_id: str, task_id: str, owner: str,
                         fencing_token: int) -> Callable[[], None]:
        """Renew the lease while the agent works so a slow task keeps its claim."""
        if not self.heartbeat:
            return lambda: None
        interval = max(1.0, self.lease_seconds / 3.0)
        stop = threading.Event()

        def loop() -> None:
            while not stop.wait(interval):
                try:
                    self.store.renew_lease(project_id, task_id, owner,
                                           fencing_token, self.lease_seconds)
                except (LeaseError, StoreError, ValueError):
                    return

        thread = threading.Thread(target=loop, daemon=True,
                                  name=f"lease-{task_id}")
        thread.start()

        def stop_heartbeat() -> None:
            stop.set()
            thread.join(timeout=5)

        return stop_heartbeat

    def _quota_exhausted(self, project_id: str) -> bool:
        if self.max_cost_per_project <= 0:
            return False
        spent = self.store.usage_summary(project_id)["cost"]
        return spent >= self.max_cost_per_project

    def _record_usage(self, project_id: str, task_id: str,
                      result: dict[str, Any]) -> None:
        evidence = result.get("evidence")
        if not isinstance(evidence, list):
            return
        for item in evidence:
            if not isinstance(item, dict) or item.get("kind") != "model_call":
                continue
            provider = str(item.get("provider") or "")
            if not provider:
                continue
            try:
                tokens = int(item.get("estimated_tokens") or 0)
                cost = float(item.get("estimated_cost") or 0.0)
            except (TypeError, ValueError):
                continue
            self.store.record_usage(project_id, provider, tokens, cost, task_id,
                                    model=str(item.get("model") or ""))

    def _release_for_budget(self, project_id: str, task: dict[str, Any],
                            owner: str, fencing_token: int) -> TaskReport:
        """Give a claimed task back untouched once the project budget is gone."""
        try:
            self.store.release_claim(project_id, task["task_id"], owner,
                                     fencing_token, reason="project budget exhausted")
        except (LeaseError, StoreError, TaskNotFound, ProjectMismatch):
            return TaskReport(task["task_id"], "lease_lost", task["attempts"],
                              "project budget exhausted")
        return TaskReport(task["task_id"], "skipped_budget", task["attempts"],
                          "project budget exhausted")

    def _defer(self, project_id: str, task: dict[str, Any], owner: str,
               fencing_token: int, reason: str) -> TaskReport:
        """Hand a claimed task back untouched when no provider could be called.

        The attempt is returned, so an outage that lasts minutes cannot use up a
        task's retries and block work that would have succeeded.
        """
        try:
            self.store.release_claim(project_id, task["task_id"], owner,
                                     fencing_token, reason=reason)
        except (LeaseError, StoreError, TaskNotFound, ProjectMismatch):
            return TaskReport(task["task_id"], "lease_lost", task["attempts"], reason)
        return TaskReport(task["task_id"], "deferred", task["attempts"], reason)

    def _fail(self, project_id: str, task: dict[str, Any], owner: str,
              fencing_token: int, error: str,
              verification: VerificationResult | None = None) -> TaskReport:
        try:
            finished = self.store.finish_task(
                project_id, task["task_id"], owner, fencing_token, "failed",
                error=error, backoff_seconds=self.backoff_seconds,
            )
        except (LeaseError, StoreError, TaskNotFound, ProjectMismatch):
            return TaskReport(task["task_id"], "lease_lost", task["attempts"],
                              error, verification.to_dict() if verification else None)
        return TaskReport(task["task_id"], finished["status"], finished["attempts"],
                          error, verification.to_dict() if verification else None)

    def _block(self, project_id: str, task: dict[str, Any], owner: str,
               fencing_token: int, error: str) -> TaskReport:
        """Stop a task permanently; used when no retry can change the outcome."""
        try:
            finished = self.store.finish_task(
                project_id, task["task_id"], owner, fencing_token, "blocked",
                error=error,
            )
        except (LeaseError, StoreError, TaskNotFound, ProjectMismatch):
            return TaskReport(task["task_id"], "lease_lost", task["attempts"], error)
        return TaskReport(task["task_id"], finished["status"], finished["attempts"],
                          error)

    def _context(self, project_id: str, task: dict[str, Any],
                 goal: str) -> dict[str, Any]:
        upstream: dict[str, Any] = {}
        upstream_projects: dict[str, str] = {}
        for dep in task.get("depends_on") or ():
            dep_task = self._dependency(project_id, dep)
            if dep_task is None:
                continue
            upstream_projects[dep] = dep_task["project_id"]
            if dep_task.get("result"):
                upstream[dep] = dep_task["result"]
        return {
            "project_id": project_id,
            "goal": goal,
            "task_counts": self.store.task_counts(project_id),
            "memory": self.memory.recall_relevant(project_id, task.get("title", "")),
            "brief": self.memory.project_brief(project_id, task.get("title", "")),
            "upstream_results": upstream,
            "upstream_projects": upstream_projects,
            "now": time.time(),
        }

    def _dependency(self, project_id: str, dep: str) -> dict[str, Any] | None:
        """The dependency task, from this project or from the one that owns it."""
        try:
            return self.store.get_task(project_id, dep)
        except (TaskNotFound, ProjectMismatch):
            pass
        try:
            return self.store.get_task_anywhere(dep)
        except TaskNotFound:
            return None
