"""Aggregate health and a Prometheus exposition of the existing metrics.

Nothing is recomputed here: the per-project numbers come from
``Orchestrator.metrics``, which is already the operational snapshot. This module
only adds what a monitoring system needs — one fleet-wide answer to "is anything
wrong?" and a text exposition format — so there is no second source of truth.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Iterable

TEXT_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"

# Defaults are deliberately loose: an alert that fires on a healthy installation
# is worse than no alert, because operators stop reading them.
DEFAULT_ALERT_THRESHOLDS: dict[str, float] = {
    "oldest_queued_seconds": 3600.0,
    "pending_approval_seconds": 86400.0,
    "blocked_tasks": 1.0,
    "retried_tasks": 5.0,
}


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
        "resources": brain.resources().to_dict(),
        "ok": chain_ok and not paused,
        "degraded": degraded,
        "projects": per_project,
        "project_count": len(ids),
        "paused": paused,
        "providers": providers,
        "unavailable_providers": unavailable,
        "generated_at": time.time(),
    }


def _age_seconds(created: Any, moment: float) -> float | None:
    """Age of a stored ISO timestamp, measured against the caller's clock."""
    if not isinstance(created, str) or not created:
        return None
    try:
        return moment - datetime.fromisoformat(created).timestamp()
    except ValueError:
        return None


def _oldest_queued(brain: Any, project: str, moment: float) -> float:
    ages = [age for age in (
        _age_seconds(task.get("created"), moment)
        for task in brain.store.list_tasks(project, status="queued"))
        if age is not None]
    return max(ages) if ages else 0.0


def _thresholds(overrides: dict[str, float] | None) -> dict[str, float]:
    merged = dict(DEFAULT_ALERT_THRESHOLDS)
    for key, value in (overrides or {}).items():
        if key not in merged:
            raise ValueError(f"unknown alert threshold: {key}")
        if float(value) < 0:
            raise ValueError(f"alert threshold {key} must not be negative")
        merged[key] = float(value)
    return merged


def _alert(name: str, severity: str, value: float, threshold: float,
           detail: str, project: str = "") -> dict[str, Any]:
    return {"name": name, "severity": severity, "project": project,
            "value": round(float(value), 3), "threshold": threshold,
            "detail": detail}


def alerts(brain: Any, projects: Iterable[str] | None = None,
           thresholds: dict[str, float] | None = None,
           now: float | None = None) -> dict[str, Any]:
    """Evaluate the operational thresholds and return what needs attention.

    Severities are ``warning`` and ``critical``; ``critical`` is reserved for a
    state where work cannot be trusted or cannot progress at all: a broken audit
    chain, every provider unavailable, or a queue that has been stuck for three
    times the warning window.
    """
    limits = _thresholds(thresholds)
    data = snapshot(brain, projects)
    moment = time.time() if now is None else float(now)
    found: list[dict[str, Any]] = []

    if data["paused"]:
        found.append(_alert("brain_paused", "warning", 1.0, 0.0,
                            "the emergency pause is engaged"))
    for project, metrics in sorted(data["projects"].items()):
        if not metrics["audit_chain_valid"]:
            found.append(_alert("audit_chain_broken", "critical", 1.0, 0.0,
                                "the audit chain does not reconcile", project))
        queued_age = _oldest_queued(brain, project, moment)
        if queued_age > limits["oldest_queued_seconds"]:
            severity = ("critical"
                        if queued_age > 3 * limits["oldest_queued_seconds"]
                        else "warning")
            found.append(_alert("queue_stalled", severity, queued_age,
                                limits["oldest_queued_seconds"],
                                "a queued task is waiting too long", project))
        pending = brain.store.list_approvals(project, status="pending", limit=500)
        ages = [moment - float(row["requested_at"]) for row in pending
                if row.get("requested_at")]
        if ages and max(ages) > limits["pending_approval_seconds"]:
            found.append(_alert("approval_waiting", "warning", max(ages),
                                limits["pending_approval_seconds"],
                                "an approval has been waiting too long", project))
        blocked = float(metrics["tasks"].get("blocked", 0))
        if blocked >= limits["blocked_tasks"] and blocked > 0:
            found.append(_alert("tasks_blocked", "warning", blocked,
                                limits["blocked_tasks"],
                                "tasks are blocked and need an operator", project))
        retried = float(metrics["retried_tasks"])
        if retried >= limits["retried_tasks"] and retried > 0:
            found.append(_alert("tasks_retried", "warning", retried,
                                limits["retried_tasks"],
                                "tasks needed more than one attempt", project))

    providers = data["providers"]
    for name, health in sorted(providers.items()):
        if not health.get("available", True):
            severity = "critical" if len(providers) == 1 else "warning"
            found.append(_alert("provider_unavailable", severity, 1.0, 0.0,
                                f"provider {name} is cooling down",
                                health.get("last_error", "")))
    resources = data["resources"]
    if resources.get("status") == "critical":
        found.append(_alert("resources_critical", "critical",
                            float(resources.get("disk_used_percent", 0.0)),
                            float(resources.get("thresholds", {})
                                  .get("disk_critical_percent", 95.0)),
                            "; ".join(resources.get("warnings") or [])
                            or "host resources are critical"))
    elif resources.get("status") == "warning":
        found.append(_alert("resources_warning", "warning",
                            float(resources.get("disk_used_percent", 0.0)),
                            float(resources.get("thresholds", {})
                                  .get("disk_warn_percent", 85.0)),
                            "; ".join(resources.get("warnings") or [])
                            or "host resources are under pressure"))

    found.sort(key=lambda item: (item["severity"] != "critical", item["name"],
                                 item["project"]))
    return {
        "ok": not any(item["severity"] == "critical" for item in found),
        "alerts": found,
        "counts": {
            "critical": sum(1 for item in found if item["severity"] == "critical"),
            "warning": sum(1 for item in found if item["severity"] == "warning"),
        },
        "thresholds": limits,
        "checked_at": moment,
    }


def overview(brain: Any, project_id: str, *, budget: float | None = None,
             currency: str = "RUB", days: int = 365,
             now: float | None = None) -> dict[str, Any]:
    """One project's whole state, assembled from what already exists.

    This is a view, not a second source of truth: every number comes from the
    module that owns it (metrics, the money ledger, the ontology, retention,
    consent), and personal data stays withheld unless its purpose was granted.
    """
    moment = time.time() if now is None else float(now)
    metrics = brain.metrics(project_id)
    found = alerts(brain, [project_id], now=moment)
    approvals = brain.store.list_approvals(project_id, status="pending",
                                          limit=500)
    ages = [moment - float(row["requested_at"]) for row in approvals
            if row.get("requested_at")]
    statement = brain.money_statement(project_id)
    plan = brain.retention_plan(project_id, days)
    grants = brain.companion.grants(project_id)
    granted = [item["purpose"] for item in grants if item["granted"]]
    withheld = [item["purpose"] for item in grants if not item["granted"]]

    def _consented(purpose: str) -> bool:
        return purpose in granted

    eva: dict[str, Any]
    if _consented("health_reading"):
        timeline = brain.companion.timeline(project_id, limit=500)
        eva = {"observations": len(timeline),
               "kinds": sorted({item["kind"] for item in timeline})}
    else:
        eva = {"withheld": True,
               "reason": "нет согласия health_reading: показания не читаются"}
    fitness: dict[str, Any]
    if _consented("fitness_reading"):
        fitness = {"available": True, "opt_in": "fitness_reading",
                   "note": "детали тренировок отдаёт training_summary по"
                           " конкретному спортсмену"}
    else:
        fitness = {"withheld": True,
                   "reason": "нет согласия fitness_reading: тренировки не читаются"}
    budget_view = brain.budget(project_id, budget, currency=currency)["ledger"]
    attention = list(found["alerts"])
    if budget_view.get("over_budget"):
        attention.append(_alert(
            "budget_exceeded", "warning", abs(budget_view["remaining"]), 0.0,
            f"бюджет {budget_view['budget']} {budget_view['currency']}"
            f" превышен на {abs(budget_view['remaining'])}", project_id))
    return {
        "project_id": project_id,
        "generated_at": moment,
        "paused": metrics["paused"],
        "queue": {"counts": metrics["tasks"],
                  "total": metrics["total_tasks"],
                  "oldest_queued_sec": metrics["oldest_queued_sec"],
                  "retried_tasks": metrics["retried_tasks"]},
        "approvals": {"pending": len(approvals),
                      "oldest_pending_sec": round(max(ages), 3) if ages else 0.0},
        "audit": {"events": metrics["audit_events"],
                  "chain_valid": metrics["audit_chain_valid"]},
        "money": {"entries": statement["entries"],
                  "currencies": statement["currencies"],
                  "notice": statement["notice"]},
        "budget": budget_view,
        "ontology": brain.ontology_summary(project_id),
        "retention": {"days": int(days),
                      "purgeable_rows": plan["total_purgeable"],
                      "protected_domains": [item["domain"]
                                            for item in plan["protected"]]},
        "consent": {"granted": granted, "withheld": withheld},
        "eva": eva,
        "fitness": fitness,
        "providers": metrics["provider_health"],
        "attention": attention,
    }


def _per_currency(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Money is summed inside a currency; different currencies never mix."""
    totals: dict[str, dict[str, float]] = {}
    for row in rows:
        for item in row.get("money") or []:
            code = str(item.get("currency") or "")
            bucket = totals.setdefault(code, {"revenue": 0.0, "spend": 0.0})
            bucket["revenue"] = round(
                bucket["revenue"] + float(item.get("revenue") or 0.0), 2)
            bucket["spend"] = round(
                bucket["spend"] + float(item.get("spend_total") or 0.0), 2)
    return {code: {**bucket, "net": round(bucket["revenue"] - bucket["spend"], 2)}
            for code, bucket in sorted(totals.items())}


def _activity(store: Any, *, days: int, moment: float) -> dict[str, Any]:
    """How much happened each day, from the append-only log itself."""
    day = 86400
    start = moment - days * day
    buckets: dict[str, dict[str, int]] = {}
    for event in store.audit_events():
        stamp = float(event.get("timestamp") or 0.0)
        if stamp < start:
            continue
        key = datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%d")
        bucket = buckets.setdefault(key, {})
        kind = str(event.get("event_type", ""))
        bucket[kind] = bucket.get(kind, 0) + 1
    series = [{"day": key, "count": sum(kinds.values()), "types": kinds}
              for key, kinds in sorted(buckets.items())]
    since = datetime.fromtimestamp(start, timezone.utc).strftime("%Y-%m-%d")
    return {"days": days, "since": since, "series": series,
            "total": sum(item["count"] for item in series)}


def dashboard(brain: Any, projects: Iterable[str] | None = None, *,
              budget: float | None = None, currency: str = "RUB",
              days: int = 365, history_days: int = 7,
              now: float | None = None) -> dict[str, Any]:
    """The fleet view: every project's condensed state plus the shared history.

    It reads what the modules already own and stores nothing; money is summed
    inside a currency only, and personal data stays out of the fleet view
    entirely - a dashboard is the wrong place to read someone's health.
    """
    moment = time.time() if now is None else float(now)
    rows: list[dict[str, Any]] = []
    attention: list[dict[str, Any]] = []
    for project_id in _projects(brain, projects):
        view = overview(brain, project_id, budget=budget, currency=currency,
                        days=days, now=moment)
        rows.append({
            "project_id": project_id,
            "paused": view["paused"],
            "queue": view["queue"]["counts"],
            "tasks_total": view["queue"]["total"],
            "pending_approvals": view["approvals"]["pending"],
            "oldest_approval_seconds": view["approvals"]["oldest_pending_sec"],
            "audit_chain_valid": view["audit"]["chain_valid"],
            "money": view["money"]["currencies"],
            "budget_remaining": view["budget"].get("remaining"),
            "over_budget": bool(view["budget"].get("over_budget")),
            "ontology_objects": view["ontology"]["objects"],
            "purgeable_rows": view["retention"]["purgeable_rows"],
            "attention_count": len(view["attention"]),
        })
        attention.extend(view["attention"])
    totals = {"queued": 0, "running": 0, "failed": 0, "blocked": 0,
              "done": 0, "total": 0, "pending_approvals": 0,
              "ontology_objects": 0, "purgeable_rows": 0}
    for row in rows:
        for key in ("queued", "running", "failed", "blocked", "done"):
            totals[key] += int(row["queue"].get(key, 0) or 0)
        totals["total"] += int(row["tasks_total"])
        totals["pending_approvals"] += int(row["pending_approvals"])
        totals["ontology_objects"] += int(row["ontology_objects"])
        totals["purgeable_rows"] += int(row["purgeable_rows"])
    return {
        "generated_at": moment,
        "projects": rows,
        "fleet": {
            "project_count": len(rows),
            "tasks": totals,
            "money": _per_currency(rows),
            "over_budget": [row["project_id"] for row in rows
                            if row["over_budget"]],
            "broken_chains": [row["project_id"] for row in rows
                              if not row["audit_chain_valid"]],
            "paused": [row["project_id"] for row in rows if row["paused"]],
        },
        "history": _activity(brain.store, days=history_days, moment=moment),
        "attention": attention,
        "notes": ["персональные данные в обзор флота не попадают:"
                  " для них есть отдельный согласованный доступ",
                  "деньги суммируются только внутри одной валюты"],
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
    resources = data["resources"]
    lines.extend([
        "# HELP osiris_brain_disk_used_percent Disk used on the database volume",
        "# TYPE osiris_brain_disk_used_percent gauge",
        _line("osiris_brain_disk_used_percent",
              float(resources.get("disk_used_percent", 0.0))),
        "# HELP osiris_brain_memory_used_percent Memory used on this host",
        "# TYPE osiris_brain_memory_used_percent gauge",
        _line("osiris_brain_memory_used_percent",
              float(resources.get("memory_used_percent", 0.0))),
        "# HELP osiris_brain_load_per_cpu One-minute load average per CPU",
        "# TYPE osiris_brain_load_per_cpu gauge",
        _line("osiris_brain_load_per_cpu", float(resources.get("load_per_cpu", 0.0))),
        "# HELP osiris_brain_db_bytes Size of the database file",
        "# TYPE osiris_brain_db_bytes gauge",
        _line("osiris_brain_db_bytes", int(resources.get("db_bytes", 0))),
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
