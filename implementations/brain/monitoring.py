"""Aggregate health and a Prometheus exposition of the existing metrics.

Nothing is recomputed here: the per-project numbers come from
``Orchestrator.metrics``, which is already the operational snapshot. This module
only adds what a monitoring system needs — one fleet-wide answer to "is anything
wrong?" and a text exposition format — so there is no second source of truth.
"""
from __future__ import annotations

import hashlib
import json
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
    "snapshot_stale_seconds": 172800.0,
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

    series = captures_status(brain, now=moment)
    if not series["chain_ok"]:
        found.append(_alert("snapshot_chain_broken", "warning", 1.0, 0.0,
                            "the stored fleet snapshots do not reconcile"))
    age = series["latest_age_seconds"]
    if age is not None and age > limits["snapshot_stale_seconds"]:
        found.append(_alert("snapshot_stale", "warning", age,
                            limits["snapshot_stale_seconds"],
                            "the fleet series has not been captured recently;"
                            " a trend needs fresh captures"))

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
        "snapshots": captures_status(brain, now=moment),
        "notes": ["персональные данные в обзор флота не попадают:"
                  " для них есть отдельный согласованный доступ",
                  "деньги суммируются только внутри одной валюты",
                  "тренд считается по снимкам: `snapshot`, затем `trend`"],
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


# ---------------------------------------------------------------- captures
# The dashboard answers "now". Without a stored series there is no answer to
# "a week ago against now", so a capture writes the fleet's condensed state
# into its own append-only, hash-chained table. The dashboard itself still
# stores nothing; capturing is an explicit operation an operator or a cron
# runs, and every capture can be verified afterwards.

_CAPTURE_SCHEMA = """
CREATE TABLE IF NOT EXISTS brain_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    captured REAL NOT NULL,
    prev_digest TEXT NOT NULL DEFAULT '',
    digest TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_brain_snapshots_captured
    ON brain_snapshots(captured);
CREATE TABLE IF NOT EXISTS brain_snapshot_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

ANCHOR_KEY = "pruned_before_digest"


def _ensure_captures(store: Any) -> None:
    with store._ro() as db:
        row = db.execute("SELECT name FROM sqlite_master WHERE type='table'"
                         " AND name='brain_snapshots'").fetchone()
    if row is None:
        with store._tx() as db:
            db.executescript(_CAPTURE_SCHEMA)


def _capture_digest(prev_digest: str, captured: float, payload: Any) -> str:
    material = "|".join([prev_digest, f"{captured:.6f}",
                         json.dumps(payload, sort_keys=True,
                                    separators=(",", ":"), ensure_ascii=False)])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]


def _capture_payload(view: dict[str, Any]) -> dict[str, Any]:
    """Only counts, names and money per currency; no personal data, no text."""
    projects = []
    for row in view["projects"]:
        spend = {item["currency"]: item["spend_total"]
                 for item in row["money"]}
        projects.append({
            "project_id": row["project_id"],
            "tasks": {key: int(row["queue"].get(key, 0) or 0)
                      for key in ("queued", "running", "failed", "blocked",
                                  "done")},
            "tasks_total": int(row["tasks_total"]),
            "pending_approvals": int(row["pending_approvals"]),
            "spend": spend,
            "ontology_objects": int(row["ontology_objects"]),
            "chain_valid": bool(row["audit_chain_valid"]),
            "paused": bool(row["paused"]),
        })
    return {"projects": projects,
            "fleet": {"project_count": int(view["fleet"]["project_count"]),
                      "tasks_total": int(view["fleet"]["tasks"]["total"]),
                      "pending_approvals": int(
                          view["fleet"]["tasks"]["pending_approvals"]),
                      "spend": {code: bucket["spend"] for code, bucket in
                                view["fleet"]["money"].items()},
                      "ontology_objects": int(
                          view["fleet"]["tasks"]["ontology_objects"]),
                      "paused": list(view["fleet"]["paused"]),
                      "over_budget": list(view["fleet"]["over_budget"]),
                      "broken_chains": list(view["fleet"]["broken_chains"])}}


def capture(brain: Any, projects: Iterable[str] | None = None, *,
            budget: float | None = None, currency: str = "RUB",
            days: int = 365, now: float | None = None) -> dict[str, Any]:
    """Store the fleet's condensed state; the digest chains to the last one."""
    _ensure_captures(brain.store)
    moment = time.time() if now is None else float(now)
    view = dashboard(brain, projects, budget=budget, currency=currency,
                     days=days, now=moment)
    payload = _capture_payload(view)
    with brain.store._tx() as db:
        last = db.execute(
            "SELECT digest FROM brain_snapshots ORDER BY captured DESC,"
            " rowid DESC LIMIT 1").fetchone()
        prev_digest = last["digest"] if last is not None else ""
        digest = _capture_digest(prev_digest, moment, payload)
        snapshot_id = "snap-" + digest[:16]
        db.execute(
            "INSERT INTO brain_snapshots(snapshot_id, captured, prev_digest,"
            " digest, payload_json) VALUES(?,?,?,?,?)",
            (snapshot_id, moment, prev_digest, digest,
             json.dumps(payload, sort_keys=True, separators=(",", ":"),
                        ensure_ascii=False)))
        brain.store._append_event(db, None, "fleet_snapshot_captured",
                                  {"snapshot_id": snapshot_id,
                                   "projects": payload["fleet"]["project_count"],
                                   "digest": digest})
    return {"snapshot_id": snapshot_id, "captured": moment,
            "digest": digest, "prev_digest": prev_digest, "payload": payload}


def captures(brain: Any, *, days: int | None = None, limit: int = 500,
             now: float | None = None) -> list[dict[str, Any]]:
    _ensure_captures(brain.store)
    moment = time.time() if now is None else float(now)
    query = "SELECT * FROM brain_snapshots"
    params: list[Any] = []
    if days is not None:
        query += " WHERE captured >= ?"
        params.append(moment - float(days) * 86400)
    query += " ORDER BY captured, rowid LIMIT ?"
    params.append(int(limit))
    with brain.store._ro() as db:
        rows = db.execute(query, params).fetchall()
    return [{"snapshot_id": row["snapshot_id"], "captured": row["captured"],
             "digest": row["digest"], "prev_digest": row["prev_digest"],
             "payload": json.loads(row["payload_json"])} for row in rows]


def _anchor(brain: Any) -> str:
    with brain.store._ro() as db:
        row = db.execute("SELECT value FROM brain_snapshot_meta WHERE key=?",
                         (ANCHOR_KEY,)).fetchone()
    return str(row["value"]) if row is not None else ""


def verify_captures(brain: Any) -> dict[str, Any]:
    """Recompute every digest and its link to the previous capture.

    After a prune the first remaining capture points at a row that is gone; its
    ``prev_digest`` must then match the digest recorded at prune time. This is
    tamper-evidence against corruption and accidental edits, not against an
    attacker who can already write the database - that is the audit chain's job.
    """
    _ensure_captures(brain.store)
    stored = captures(brain, limit=100000)
    anchor = _anchor(brain)
    broken: list[str] = []
    previous = anchor
    for index, item in enumerate(stored):
        expected = _capture_digest(previous, float(item["captured"]),
                                   item["payload"])
        if expected != item["digest"] or item["prev_digest"] != previous:
            broken.append(item["snapshot_id"])
        previous = item["digest"]
        if index == 0 and item["prev_digest"] != anchor:
            broken.append(item["snapshot_id"])
    return {"ok": not broken, "captures": len(stored), "broken": broken,
            "anchored": bool(anchor), "pruned_before": anchor}


def prune_captures(brain: Any, *, keep_days: float,
                   now: float | None = None) -> dict[str, Any]:
    """Drop captures older than the window; the chain verdict says so after."""
    _ensure_captures(brain.store)
    moment = time.time() if now is None else float(now)
    cutoff = moment - float(keep_days) * 86400
    with brain.store._tx() as db:
        doomed = db.execute("SELECT COUNT(*) AS rows FROM brain_snapshots"
                            " WHERE captured < ?", (cutoff,)).fetchone()
        edge = db.execute("SELECT digest FROM brain_snapshots WHERE captured < ?"
                          " ORDER BY captured DESC, rowid DESC LIMIT 1",
                          (cutoff,)).fetchone()
        db.execute("DELETE FROM brain_snapshots WHERE captured < ?", (cutoff,))
        if edge is not None:
            db.execute(
                "INSERT INTO brain_snapshot_meta(key, value) VALUES(?,?)"
                " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (ANCHOR_KEY, edge["digest"]))
        brain.store._append_event(db, None, "fleet_snapshots_pruned",
                                  {"removed": int(doomed["rows"]),
                                   "keep_days": float(keep_days),
                                   "anchor": edge["digest"] if edge else ""})
    return {"removed": int(doomed["rows"]), "keep_days": float(keep_days),
            "remaining": len(captures(brain, limit=100000))}


def trend(brain: Any, *, days: int = 30, project_id: str | None = None,
          now: float | None = None) -> dict[str, Any]:
    """Stored captures over a window, and what changed between its ends."""
    moment = time.time() if now is None else float(now)
    stored = captures(brain, days=days, now=moment)
    series: list[dict[str, Any]] = []
    for item in stored:
        payload = item["payload"]
        if project_id is None:
            fleet = payload["fleet"]
            series.append({"captured": item["captured"],
                           "digest": item["digest"],
                           "projects": fleet["project_count"],
                           "tasks_total": fleet["tasks_total"],
                           "pending_approvals": fleet["pending_approvals"],
                           "spend": dict(fleet["spend"]),
                           "ontology_objects": fleet["ontology_objects"],
                           "chain_valid": not fleet["broken_chains"]})
            continue
        match = [row for row in payload["projects"]
                 if row["project_id"] == project_id]
        if not match:
            continue
        row = match[0]
        series.append({"captured": item["captured"], "digest": item["digest"],
                       "projects": 1, "tasks_total": row["tasks_total"],
                       "pending_approvals": row["pending_approvals"],
                       "spend": dict(row["spend"]),
                       "ontology_objects": row["ontology_objects"],
                       "chain_valid": bool(row["chain_valid"])})
    delta: dict[str, Any] | None = None
    if len(series) >= 2:
        first, last = series[0], series[-1]
        currencies = sorted(set(first["spend"]) | set(last["spend"]))
        delta = {
            "from": first["captured"], "to": last["captured"],
            "span_seconds": round(last["captured"] - first["captured"], 3),
            "tasks_total": last["tasks_total"] - first["tasks_total"],
            "pending_approvals": (last["pending_approvals"]
                                  - first["pending_approvals"]),
            "ontology_objects": (last["ontology_objects"]
                                 - first["ontology_objects"]),
            "spend": {code: round(float(last["spend"].get(code, 0.0))
                                  - float(first["spend"].get(code, 0.0)), 2)
                      for code in currencies},
        }
    return {"days": days, "project_id": project_id,
            "captures": len(series), "series": series, "delta": delta,
            "note": ("валюты сравниваются по отдельности; курса нет"
                     if delta else
                     "нужно минимум два снимка, чтобы говорить об изменении"),
            "verified": verify_captures(brain)}


def captures_status(brain: Any, *, now: float | None = None) -> dict[str, Any]:
    """Cheap enough for the dashboard: how fresh the series is, and is it intact."""
    _ensure_captures(brain.store)
    moment = time.time() if now is None else float(now)
    with brain.store._ro() as db:
        row = db.execute("SELECT COUNT(*) AS rows, MAX(captured) AS latest"
                         " FROM brain_snapshots").fetchone()
    latest = row["latest"]
    verdict = verify_captures(brain)
    return {"count": int(row["rows"] or 0),
            "latest_age_seconds": (round(moment - float(latest), 3)
                                   if latest is not None else None),
            "chain_ok": bool(verdict["ok"])}
