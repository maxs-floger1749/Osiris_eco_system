"""Reconstruct project state from the append-only audit log.

The log is the record of what the brain decided; the tables are the state it
acts on. Nothing else compares the two, so a task whose row was changed without
an event, or an event that never reached its row, would go unnoticed.

:func:`reconcile` replays the ``task_*`` events in sequence order and reports
every difference against ``brain_tasks``. It never writes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Iterable

TASK_QUEUED = "task_queued"
TASK_LEASED = "task_leased"
TASK_LEASE_RENEWED = "task_lease_renewed"
TASK_LEASE_EXPIRED = "task_lease_expired"
TASK_LEASE_EXHAUSTED = "task_lease_exhausted"
TASK_FINISHED = "task_finished"
TASK_RELEASED = "task_released"
TASK_REQUEUED = "task_requeued"
TASK_CANCELLED = "task_cancelled"
TASK_BLOCKED = "task_blocked"
TASK_BLOCKED_BY_DEPENDENCY = "task_blocked_by_dependency"
TASK_REPAIR = "task_repair"
TASK_POLICY_SKIPPED = "task_policy_skipped"
TASK_JUDGED = "task_judged"

KNOWN_TASK_EVENTS = frozenset({
    TASK_QUEUED, TASK_LEASED, TASK_LEASE_RENEWED, TASK_LEASE_EXPIRED,
    TASK_LEASE_EXHAUSTED, TASK_FINISHED, TASK_RELEASED, TASK_REQUEUED,
    TASK_CANCELLED, TASK_BLOCKED, TASK_BLOCKED_BY_DEPENDENCY,
})

# Recorded for the audit trail but they do not move a task: a repair attempt
# reports why output was rejected, and a policy skip reports that a run declined
# to touch a task. Any status change still arrives as a state event.
INFORMATIONAL_TASK_EVENTS = frozenset({
    TASK_REPAIR, TASK_POLICY_SKIPPED, TASK_JUDGED,
})


@dataclass(frozen=True)
class ReplayedTask:
    status: str
    attempts: int
    events: int
    last_sequence: int


def _payload(event: dict[str, Any]) -> dict[str, Any]:
    raw = event.get("payload_json")
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        decoded = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return decoded if isinstance(decoded, dict) else {}


def replay_tasks(events: Iterable[dict[str, Any]]
                 ) -> tuple[dict[str, ReplayedTask], list[dict[str, Any]]]:
    """Fold ``task_*`` events into the task state they describe.

    Returns the replayed state and the task events that could not be applied,
    so an unknown event type is reported instead of silently skipped.
    """
    order = sorted(events, key=lambda event: event.get("sequence", 0))
    states: dict[str, ReplayedTask] = {}
    unknown: list[dict[str, Any]] = []
    for event in order:
        event_type = event.get("event_type") or ""
        if not event_type.startswith("task_"):
            continue
        payload = _payload(event)
        task_id = payload.get("task_id")
        sequence = int(event.get("sequence") or 0)
        if event_type in INFORMATIONAL_TASK_EVENTS:
            continue
        if event_type not in KNOWN_TASK_EVENTS:
            unknown.append({"sequence": sequence, "event_type": event_type,
                            "task_id": task_id, "reason": "unrecognised task event"})
            continue
        if not isinstance(task_id, str) or not task_id:
            unknown.append({"sequence": sequence, "event_type": event_type,
                            "task_id": None, "reason": "event carries no task_id"})
            continue
        previous = states.get(task_id)
        attempts = previous.attempts if previous else 0
        count = previous.events if previous else 0
        if event_type == TASK_QUEUED:
            status = "queued"
            attempts = 0
        elif event_type == TASK_LEASED:
            status = "in_progress"
            attempts = int(payload.get("attempt", attempts + 1))
        elif event_type == TASK_LEASE_RENEWED:
            status = previous.status if previous else "in_progress"
        elif event_type in {TASK_LEASE_EXPIRED, TASK_RELEASED}:
            status = "queued"
            if event_type == TASK_RELEASED:
                attempts = int(payload.get("attempts", attempts))
        elif event_type == TASK_FINISHED:
            status = str(payload.get("status") or "completed")
            attempts = int(payload.get("attempts", attempts))
        elif event_type == TASK_REQUEUED:
            status = "queued"
            attempts = 0 if payload.get("reset_attempts") else attempts
        elif event_type == TASK_CANCELLED:
            status = "cancelled"
        else:  # TASK_BLOCKED, TASK_BLOCKED_BY_DEPENDENCY, TASK_LEASE_EXHAUSTED
            status = "blocked"
        states[task_id] = ReplayedTask(status=status, attempts=attempts,
                                       events=count + 1, last_sequence=sequence)
    return states, unknown


def reconcile(store: Any, project_id: str) -> dict[str, Any]:
    """Compare replayed task state with the stored rows for one project."""
    events = store.audit_events(project_id)
    states, unknown = replay_tasks(events)
    rows = {task["task_id"]: task for task in store.list_tasks(project_id)}

    mismatches: list[dict[str, Any]] = [
        {"kind": item["reason"], "event": item["event_type"],
         "sequence": item["sequence"], "task_id": item["task_id"]}
        for item in unknown
    ]
    for task_id, state in sorted(states.items()):
        row = rows.get(task_id)
        if row is None:
            mismatches.append({"kind": "task_missing_in_store", "task_id": task_id,
                               "replayed_status": state.status,
                               "replayed_attempts": state.attempts,
                               "last_sequence": state.last_sequence})
            continue
        if row["status"] != state.status:
            mismatches.append({"kind": "status_mismatch", "task_id": task_id,
                               "replayed_status": state.status,
                               "stored_status": row["status"],
                               "last_sequence": state.last_sequence})
        if int(row.get("attempts", 0)) != state.attempts:
            mismatches.append({"kind": "attempts_mismatch", "task_id": task_id,
                               "replayed_attempts": state.attempts,
                               "stored_attempts": int(row.get("attempts", 0)),
                               "last_sequence": state.last_sequence})
    for task_id in sorted(set(rows) - set(states)):
        mismatches.append({"kind": "task_missing_in_log", "task_id": task_id,
                           "stored_status": rows[task_id]["status"]})

    chain_ok = bool(store.verify_audit_chain())
    return {
        "project_id": project_id,
        "ok": chain_ok and not mismatches,
        "audit_chain_ok": chain_ok,
        "events_replayed": len(events),
        "tasks_replayed": len(states),
        "tasks_stored": len(rows),
        "unknown_events": len(unknown),
        "mismatches": mismatches,
    }


def reconcile_all(store: Any) -> dict[str, Any]:
    """Reconcile every project and summarise the result."""
    projects = [project["project_id"] for project in store.list_projects()]
    reports = [reconcile(store, project_id) for project_id in projects]
    return {
        "ok": all(report["ok"] for report in reports),
        "projects": len(reports),
        "mismatches": sum(len(report["mismatches"]) for report in reports),
        "reports": reports,
    }
