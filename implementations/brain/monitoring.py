"""Aggregate health and a Prometheus exposition of the existing metrics.

Nothing is recomputed here: the per-project numbers come from
``Orchestrator.metrics``, which is already the operational snapshot. This module
only adds what a monitoring system needs — one fleet-wide answer to "is anything
wrong?" and a text exposition format — so there is no second source of truth.
"""
from __future__ import annotations

import time
from typing import Any, Iterable

TEXT_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


def _projects(brain: Any, projects: Iterable[str] | None) -> list[str]:
    if projects:
        return [str(project) for project in projects]
    return [str(row["project_id"]) for row in brain.store.list_projects()]


def snapshot(brain: Any, projects: Iterable[str] | None = None) -> dict[str, Any]:
    """One dict covering every project plus a fleet-wide verdict."""
    ids = _projects(brain, projects)
    per_project = {project: brain.metrics(project) for project in ids}
    chain_ok = all(metrics["audit_chain_valid"] for metrics in per_project.values())
    providers = brain.router.health_snapshot()
    unavailable = sorted(name for name, health in providers.items()
                         if not health.get("available", True))
    paused = bool(brain.store.is_paused())
    degraded: list[str] = []
    if not chain_ok:
        degraded.append("audit chain does not reconcile")
    if paused:
        degraded.append("the brain is paused")
    if unavailable:
        degraded.append("providers unavailable: " + ", ".join(unavailable))
    return {
        "ok": chain_ok and not paused,
        "degraded": degraded,
        "projects": per_project,
        "project_count": len(ids),
        "paused": paused,
        "providers": providers,
        "unavailable_providers": unavailable,
        "generated_at": time.time(),
    }


def _label(value: str) -> str:
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    return escaped


def _line(name: str, value: float | int, labels: dict[str, str] | None = None) -> str:
    if labels:
        rendered = ",".join(f'{key}="{_label(val)}"' for key, val in labels.items())
        return f"{name}{{{rendered}}} {value}"
    return f"{name} {value}"


def prometheus(brain: Any, projects: Iterable[str] | None = None) -> str:
    """Render the snapshot in Prometheus text exposition format."""
    data = snapshot(brain, projects)
    lines: list[str] = [
        "# HELP osiris_brain_up 1 when the brain answers this scrape",
        "# TYPE osiris_brain_up gauge",
        _line("osiris_brain_up", 1),
        "# HELP osiris_brain_healthy 1 when the audit chain reconciles and the brain is not paused",
        "# TYPE osiris_brain_healthy gauge",
        _line("osiris_brain_healthy", 1 if data["ok"] else 0),
        "# HELP osiris_brain_projects Number of tracked projects",
        "# TYPE osiris_brain_projects gauge",
        _line("osiris_brain_projects", data["project_count"]),
        "# HELP osiris_brain_paused 1 when the emergency pause is engaged",
        "# TYPE osiris_brain_paused gauge",
        _line("osiris_brain_paused", 1 if data["paused"] else 0),
    ]
    task_lines: list[str] = []
    for project, metrics in sorted(data["projects"].items()):
        labels = {"project": project}
        for status, count in sorted(metrics["tasks"].items()):
            task_lines.append(_line("osiris_brain_tasks",
                                    int(count), {**labels, "status": status}))
        lines.extend([
            _line("osiris_brain_oldest_queued_seconds",
                  float(metrics["oldest_queued_sec"]), labels),
            _line("osiris_brain_pending_approvals",
                  int(metrics["pending_approvals"]), labels),
            _line("osiris_brain_audit_events", int(metrics["audit_events"]), labels),
            _line("osiris_brain_audit_chain_ok",
                  1 if metrics["audit_chain_valid"] else 0, labels),
            _line("osiris_brain_retried_tasks", int(metrics["retried_tasks"]), labels),
            _line("osiris_brain_attempts_total", int(metrics["attempts_total"]), labels),
        ])
    if task_lines:
        lines.extend([
            "# HELP osiris_brain_tasks Tasks by status",
            "# TYPE osiris_brain_tasks gauge",
            *task_lines,
        ])
    provider_lines = [
        _line("osiris_brain_provider_available",
              1 if health.get("available", True) else 0, {"provider": name})
        for name, health in sorted(data["providers"].items())
    ]
    if provider_lines:
        lines.extend([
            "# HELP osiris_brain_provider_available 1 when the router would use this provider",
            "# TYPE osiris_brain_provider_available gauge",
            *provider_lines,
        ])
    return "\n".join(lines) + "\n"
