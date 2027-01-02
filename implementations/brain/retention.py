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

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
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
                        " --apply --confirm"}

    # ----------------------------------------------------------------- apply
    def apply(self, project_id: str, days: int = DEFAULT_DAYS, *,
              confirm: bool = False) -> dict[str, Any]:
        if not confirm:
            raise RetentionError(
                "удаление требует явного подтверждения: показать план можно без"
                " него, применить - нет")
        plan = self.plan(project_id, days)
        _moment, cutoff = _cutoff(days)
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
        return {"project_id": project_id, "days": int(days), "cutoff": cutoff,
                "removed": removed, "total_removed": total,
                "protected": [item["domain"] for item in plan["protected"]],
                "note": "аудит сохраняет только счётчики, не содержимое"}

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
