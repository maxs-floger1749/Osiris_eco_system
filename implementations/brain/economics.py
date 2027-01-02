"""Cost and budget modelling for plans, providers and projects.

All numbers are estimates derived from declared prices and text length
(``len/4`` tokens), the same heuristic the router uses. Nothing here talks to a
billing API, so every result carries that limitation explicitly.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from .benchmark import BenchmarkTask
from .config import ProviderSpec
from .plan import Plan

TOKENS_PER_CHAR = 0.25
DEFAULT_OUTPUT_TOKENS = 400
DEFAULT_RETRY_FACTOR = 1.0


@dataclass(frozen=True)
class CostAssumptions:
    output_tokens_per_task: int = DEFAULT_OUTPUT_TOKENS
    retry_factor: float = DEFAULT_RETRY_FACTOR
    human_review_minutes: float = 0.0

    def __post_init__(self) -> None:
        if self.output_tokens_per_task < 0:
            raise ValueError("output_tokens_per_task must be >= 0")
        if self.retry_factor < 1.0:
            raise ValueError("retry_factor must be >= 1.0")
        if self.human_review_minutes < 0:
            raise ValueError("human_review_minutes must be >= 0")


def estimate_tokens(text: str) -> int:
    return max(1, int(len(text or "") * TOKENS_PER_CHAR))


def estimate_task_tokens(task_title: str, task_payload: Mapping[str, Any] | None = None,
                         assumptions: CostAssumptions = CostAssumptions()) -> int:
    prompt_chars = len(task_title or "")
    for value in (task_payload or {}).values():
        prompt_chars += len(str(value))
    return int((prompt_chars * TOKENS_PER_CHAR + assumptions.output_tokens_per_task)
               * assumptions.retry_factor)


def estimate_plan(plan: Plan, provider: ProviderSpec,
                  assumptions: CostAssumptions = CostAssumptions()) -> dict[str, Any]:
    """Per-task and total cost of running a plan on one provider."""
    tasks: list[dict[str, Any]] = []
    total_tokens = 0
    total_cost = 0.0
    for task in plan.tasks:
        tokens = estimate_task_tokens(task.title, task.payload, assumptions)
        cost = tokens / 1000.0 * provider.cost_per_1k_tokens
        total_tokens += tokens
        total_cost += cost
        tasks.append({"task_id": task.task_id, "kind": task.kind,
                      "tokens": tokens, "cost": round(cost, 6)})
    return {
        "provider": provider.name,
        "model": provider.model,
        "price_per_1k_tokens": provider.cost_per_1k_tokens,
        "tasks": tasks,
        "total_tasks": len(tasks),
        "total_tokens": total_tokens,
        "total_cost": round(total_cost, 6),
        "human_review_minutes": assumptions.human_review_minutes,
        "estimate_basis": "len/4 tokens, no billing cross-check",
    }


def affordable_tasks(estimate: dict[str, Any], budget: float) -> dict[str, Any]:
    """How much of an estimate fits into a hard budget."""
    if budget < 0:
        raise ValueError("budget must be >= 0")
    if estimate["total_cost"] <= budget:
        return {"budget": budget, "fits": True, "affordable_tasks": estimate["total_tasks"],
                "unaffordable_tasks": 0, "shortfall": 0.0}
    spent = 0.0
    affordable = 0
    for task in estimate["tasks"]:
        if spent + task["cost"] > budget:
            break
        spent += task["cost"]
        affordable += 1
    return {"budget": budget, "fits": False, "affordable_tasks": affordable,
            "unaffordable_tasks": estimate["total_tasks"] - affordable,
            "shortfall": round(estimate["total_cost"] - budget, 6)}


def compare_providers(tasks: Iterable[BenchmarkTask], providers: Iterable[ProviderSpec],
                      assumptions: CostAssumptions = CostAssumptions(),
                      observed: Mapping[str, Mapping[str, Any]] | None = None
                      ) -> list[dict[str, Any]]:
    """Expected cost of one *successful* task per provider.

    ``observed`` may carry measured benchmark data (``pass_rate`` and ``tokens``)
    so the estimate uses real output sizes instead of the default guess.
    """
    suite = tuple(tasks)
    if not suite:
        raise ValueError("at least one benchmark task is required")
    rows: list[dict[str, Any]] = []
    for provider in providers:
        measured = (observed or {}).get(provider.name, {})
        pass_rate = float(measured.get("pass_rate", 1.0))
        if not 0.0 <= pass_rate <= 1.0:
            raise ValueError("pass_rate must be within 0..1")
        avg_tokens = measured.get("tokens")
        if avg_tokens:
            tokens_per_task = int(avg_tokens) / max(1, len(suite))
        else:
            tokens_per_task = int(
                (sum(estimate_tokens(task.prompt) for task in suite) / len(suite)
                 + assumptions.output_tokens_per_task) * assumptions.retry_factor)
        cost_per_task = tokens_per_task / 1000.0 * provider.cost_per_1k_tokens
        success_cost = (cost_per_task / pass_rate) if pass_rate > 0 else None
        rows.append({
            "provider": provider.name,
            "model": provider.model,
            "pass_rate": pass_rate,
            "tokens_per_task": int(round(tokens_per_task)),
            "cost_per_task": round(cost_per_task, 6),
            "cost_per_successful_task": (None if success_cost is None
                                         else round(success_cost, 6)),
            "source": "measured" if measured else "assumed",
        })
    rows.sort(key=lambda item: (item["cost_per_successful_task"] is None,
                                item["cost_per_successful_task"] or 0.0))
    return rows


def budget_vs_ledger(statement: Mapping[str, Any], *, budget: float | None,
                     currency: str, metered_cost: float,
                     metered_basis: str) -> dict[str, Any]:
    """Compare a budget with booked costs, never with a guessed exchange rate.

    The budget belongs to one currency. Costs booked in another currency are
    named but not compared, and the router's metered model spend stays in its
    own field instead of being added to numbers a human typed.
    """
    code = str(currency or "").strip().upper()
    if not code:
        raise ValueError("currency must be a non-empty string")
    match = next((item for item in statement.get("currencies", [])
                  if item["currency"] == code), None)
    booked_spend = float(match["spend_total"]) if match else 0.0
    booked_revenue = float(match["revenue"]) if match else 0.0
    others = [item["currency"] for item in statement.get("currencies", [])
              if item["currency"] != code]
    remaining = None if budget is None else round(float(budget) - booked_spend, 2)
    return {
        "currency": code,
        "budget": None if budget is None else round(float(budget), 2),
        "booked_spend": booked_spend,
        "booked_revenue": booked_revenue,
        "remaining": remaining,
        "over_budget": bool(remaining is not None and remaining < 0),
        "spent_percent": (round(booked_spend / float(budget) * 100, 2)
                          if budget else None),
        "metered_model_spend": {"cost": round(float(metered_cost), 6),
                                "basis": metered_basis,
                                "included_in_booked": False},
        "other_currencies_not_compared": others,
        "notice": "бюджет сверяется только с проведёнными расходами в той же"
                  " валюте; курсы не подставляются, расход на модели показан"
                  " отдельно и в бюджет не зачтён",
    }


def render_budget(result: Mapping[str, Any]) -> str:
    """One line an operator can read without opening the JSON."""
    parts: list[str] = []
    ledger = result.get("ledger")
    if ledger is None:
        parts.append("бюджет не задан, проведённых расходов нет в отчёте")
    else:
        if ledger["budget"] is None:
            parts.append(f"бюджет не задан; проведено {ledger['booked_spend']}"
                         f" {ledger['currency']}")
        else:
            parts.append(f"бюджет {ledger['budget']} {ledger['currency']},"
                         f" проведено {ledger['booked_spend']},"
                         f" остаток {ledger['remaining']}"
                         f" ({ledger['spent_percent']}% израсходовано)")
            if ledger["over_budget"]:
                parts.append("БЮДЖЕТ ПРЕВЫШЕН")
        metered = ledger["metered_model_spend"]
        parts.append(f"расход на модели {metered['cost']} — измерено,"
                     " отдельно, в бюджет не зачтено")
        if ledger["other_currencies_not_compared"]:
            parts.append("не сравнивались другие валюты: "
                         + ", ".join(ledger["other_currencies_not_compared"]))
    return f"Проект {result['project_id']}: " + "; ".join(parts) + "."


def project_budget(store: Any, project_id: str, *, budget: float | None = None,
                   provider: ProviderSpec | None = None,
                   tasks: Iterable[BenchmarkTask] = (),
                   ledger: Any = None,
                   currency: str = "RUB") -> dict[str, Any]:
    """Combine recorded spend with an optional forward-looking budget check."""
    usage = store.usage_summary(project_id)
    result: dict[str, Any] = {
        "project_id": project_id,
        "spent": {"requests": usage["requests"], "tokens": usage["tokens"],
                  "cost": round(usage["cost"], 6)},
        "per_provider": usage.get("per_provider", []),
        "budget": budget,
        "estimate_basis": "len/4 tokens; provider billing is not queried",
    }
    if budget is not None:
        remaining = round(budget - usage["cost"], 6)
        result["remaining"] = remaining
        result["over_budget"] = remaining < 0
    if provider is not None and tasks:
        rows = compare_providers(tasks, (provider,))
        result["forward_estimate"] = rows[0]
    if ledger is not None:
        statement = ledger.statement(project_id)
        result["ledger"] = budget_vs_ledger(
            statement, budget=budget, currency=currency,
            metered_cost=usage["cost"],
            metered_basis=result["estimate_basis"])
        result["text"] = render_budget(result)
    return result
