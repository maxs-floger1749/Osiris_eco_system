"""What may age out, what may never age out, and evidence for both.

Retention is a privacy tool only if it is honest about its scope. Two kinds of
data live in this system: operational rows (simulation runs, usage metering,
expired leases) and evidence rows (the append-only hash-chained event log, the
approval decisions, the research sources a citation points at, the audit trail).
Deleting operational rows makes the database smaller. Deleting an event would
break the chain that proves nothing was rewritten, and deleting a source would
leave a citation pointing at nothing - so those are refused here by name, with
the reason, rather than hidden behind a flag.

Health observations are the exception on purpose: they are personal data, and
erasure must always be possible without asking for consent, because consent
governs reading, not deleting. The purge is audited with counts only.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping

DEFAULT_DAYS = 365
MAX_DAYS = 36500


class RetentionError(ValueError):
    """A retention request that would damage evidence or cannot be honoured."""


@dataclass(frozen=True)
class Policy:
    domain: str
    table: str
    timestamp: str
    reason: str


#: Rows that may be removed once they are older than the cutoff.
PURGEABLE: tuple[Policy, ...] = (
    Policy("simulation_runs", "brain_simulation_runs", "created",
           "пересчитываемый результат модели"),
    Policy("scenario_runs", "brain_scenario_runs", "created",
           "пересчитываемый прогон сценария"),
    Policy("usage", "brain_usage", "created", "учёт расходов, нужен только за период"),
)

#: Rows retention must never remove, with the reason it must not.
PROTECTED: tuple[Policy, ...] = (
    Policy("events", "brain_events", "timestamp",
           "append-only цепочка хешей: удаление строки делает проверку целостности"
           " ложной"),
    Policy("approvals", "brain_approvals", "requested_at",
           "решения человека о разрешениях и отказах"),
    Policy("approval_votes", "brain_approval_votes", "requested_at",
           "голоса, на которых основано решение"),
    Policy("tasks", "brain_tasks", "created",
           "история работы и доказательства выполнения"),
    Policy("notebooks", "brain_notebooks", "updated",
           "сохранённый пользователем расчёт"),
    Policy("research_sources", "research_sources", "fetched_at",
           "источник, на который ссылаются находки: удаление ломает цитаты"),
    Policy("research_findings", "research_findings", "created",
           "находка вместе с цитатой и методом"),
    Policy("eva_audit", "eva_audit", "created",
           "след доступа к данным о здоровье"),
)


def _cutoff(days: Any) -> tuple[datetime, str]:
    try:
        value = int(days)
    except (TypeError, ValueError):
        raise RetentionError("days must be a whole number") from None
    if not 1 <= value <= MAX_DAYS:
        raise RetentionError(f"days must be between 1 and {MAX_DAYS}")
    moment = datetime.now(timezone.utc) - timedelta(days=value)
    return moment, moment.isoformat(timespec="seconds")


def _safe_name(value: str) -> str:
    """A file-name fragment that cannot climb out of the archive directory."""
    cleaned = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in value)
    return cleaned.strip("_") or "project"


def archive_rows(store: Any, project_id: str, plan: Mapping[str, Any],
                 cutoff: str, directory: Path | str) -> dict[str, Any]:
    """Write the rows the plan would delete, and prove what was written.

    Archiving happens before anything is deleted: if the files cannot be
    written and hashed, the caller must not delete, so this raises and the
    caller stops. The manifest carries the sha256 of the data file, so a later
    reviewer can check that the archive is the one this run produced.
    """
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    root = target.resolve()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = f"archive-{_safe_name(project_id)}-{stamp}"
    data_path = root / f"{base}.jsonl"
    counter = 1
    while data_path.exists():
        data_path = root / f"{base}-{counter}.jsonl"
        counter += 1
    if data_path.parent.resolve() != root:
        raise RetentionError("архив должен лежать внутри указанного каталога")
    digest = hashlib.sha256()
    counts: dict[str, int] = {}
    with data_path.open("w", encoding="utf-8") as handle:
        for item in plan["purgeable"]:
            if item["domain"] == "expired_leases":
                continue
            policy = next((policy for policy in PURGEABLE
                           if policy.domain == item["domain"]), None)
            if policy is None:
                continue
            rows = store.select_older(policy.table, policy.timestamp,
                                      project_id, cutoff)
            counts[policy.domain] = len(rows)
            for row in rows:
                line = json.dumps({"domain": policy.domain, "row": row},
                                  sort_keys=True, ensure_ascii=False) + "\n"
                handle.write(line)
                digest.update(line.encode("utf-8"))
        handle.flush()
    manifest = {
        "project_id": project_id,
        "cutoff": cutoff,
        "created": datetime.now(timezone.utc).isoformat(),
        "file": data_path.name,
        "sha256": digest.hexdigest(),
        "rows": counts,
        "total": sum(counts.values()),
        "note": "снимок операционных строк перед удалением; доказательства"
                " (события, разрешения, задачи) в архив не попадают",
    }
    manifest_path = data_path.with_suffix(".manifest.json")
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False),
                             encoding="utf-8")
    return {"directory": str(root), "file": str(data_path),
            "manifest": str(manifest_path), "sha256": manifest["sha256"],
            "rows": counts, "total": manifest["total"]}


class Retention:
    """Plan a purge, then apply it, with a refusal list that cannot be argued with."""

    def __init__(self, store: Any, companion: Any = None) -> None:
        self.store = store
        self.companion = companion

    # ------------------------------------------------------------------ plan
    def plan(self, project_id: str, days: int = DEFAULT_DAYS) -> dict[str, Any]:
        self.store.get_project(project_id)
        moment, cutoff = _cutoff(days)
        purgeable: list[dict[str, Any]] = []
        for policy in PURGEABLE:
            counted = self.store.count_older(policy.table, policy.timestamp,
                                             project_id, cutoff)
            purgeable.append({"domain": policy.domain, "table": policy.table,
                              "rows": counted["rows"],
                              "oldest": counted["oldest"],
                              "newest": counted["newest"],
                              "reason": policy.reason})
        leases = self.store.count_expired_leases(project_id, moment.timestamp())
        purgeable.append({"domain": "expired_leases",
                          "table": "brain_task_leases", "rows": leases,
                          "oldest": None, "newest": None,
                          "reason": "просроченная аренда задачи"})
        protected: list[dict[str, Any]] = []
        for policy in PROTECTED:
            rows = self.store.count_rows(policy.table, project_id)
            protected.append({"domain": policy.domain, "table": policy.table,
                              "rows": rows, "reason": policy.reason,
                              "count_unknown": rows is None})
        health = None
        if self.companion is not None:
            health = {"domain": "eva_observations",
                      "rows": self.companion.count_observations_before(
                          project_id, cutoff),
                      "reason": "персональные данные о здоровье: удаляются по"
                                " политике хранения, аудит сохраняет только факт"}
        return {"project_id": project_id, "days": int(days), "cutoff": cutoff,
                "purgeable": purgeable, "protected": protected,
                "health": health,
                "total_purgeable": sum(item["rows"] for item in purgeable),
                "note": "ничего не удалено: это план. Удаление требует"
                        " --apply --confirm",
                "archive_hint": "с --archive КАТАЛОГ строки сначала пишутся в"
                                " файл с манифестом и sha256, и только потом"
                                " удаляются"}

    # ----------------------------------------------------------------- apply
    def apply(self, project_id: str, days: int = DEFAULT_DAYS, *,
              confirm: bool = False,
              archive_dir: str | Path | None = None) -> dict[str, Any]:
        if not confirm:
            raise RetentionError(
                "удаление требует явного подтверждения: показать план можно без"
                " него, применить - нет")
        plan = self.plan(project_id, days)
        _moment, cutoff = _cutoff(days)
        archive: dict[str, Any] | None = None
        if archive_dir is not None:
            # The archive is written and hashed before the first delete; a
            # failure here must leave every row in place.
            archive = archive_rows(self.store, project_id, plan, cutoff,
                                   archive_dir)
            self.store.log_event(project_id, "retention_archived", {
                "file": Path(archive["file"]).name,
                "sha256": archive["sha256"],
                "rows": archive["rows"],
                "total": archive["total"]})
        removed: dict[str, int] = {}
        for item in plan["purgeable"]:
            if item["domain"] == "expired_leases":
                removed[item["domain"]] = self.store.delete_expired_leases(
                    project_id, datetime.now(timezone.utc).timestamp())
            else:
                policy = next(policy for policy in PURGEABLE
                              if policy.domain == item["domain"])
                removed[item["domain"]] = self.store.delete_older(
                    policy.table, policy.timestamp, project_id, cutoff)
        if self.companion is not None:
            removed["eva_observations"] = self.companion.purge_observations_before(
                project_id, cutoff)
        total = sum(removed.values())
        self.store.log_event(project_id, "retention_applied", {
            "days": int(days), "cutoff": cutoff, "removed": removed,
            "total": total})
        result = {"project_id": project_id, "days": int(days),
                  "cutoff": cutoff, "removed": removed,
                  "total_removed": total,
                  "protected": [item["domain"] for item in plan["protected"]],
                  "note": "аудит сохраняет только счётчики, не содержимое"}
        if archive is not None:
            result["archive"] = archive
        else:
            result["archive"] = None
            result["archive_hint"] = (
                "строки удалены без архива: чтобы сохранить снимок перед"
                " удалением, передайте --archive КАТАЛОГ")
        return result

    # -------------------------------------------------------------- policies
    def policies(self) -> dict[str, Any]:
        return {
            "purgeable": [{"domain": p.domain, "table": p.table,
                           "timestamp": p.timestamp, "reason": p.reason}
                          for p in PURGEABLE],
            "protected": [{"domain": p.domain, "table": p.table,
                           "timestamp": p.timestamp, "reason": p.reason}
                          for p in PROTECTED],
            "default_days": DEFAULT_DAYS,
            "max_days": MAX_DAYS,
        }


def describe(policy_map: Mapping[str, Any]) -> str:
    """A short human summary of the policy, for a CLI listing."""
    lines = ["Что удаляется по политике хранения:"]
    for item in policy_map["purgeable"]:
        lines.append(f"- {item['domain']}: {item['reason']}")
    lines.append("Что не удаляется никогда:")
    for item in policy_map["protected"]:
        lines.append(f"- {item['domain']}: {item['reason']}")
    lines.append("Данные о здоровье удаляются по политике всегда, аудит хранит"
                 " только счётчики.")
    return "\n".join(lines)
