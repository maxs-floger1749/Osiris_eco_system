"""Pluggable simulation adapters behind one run/result contract.

A simulation result here is a model output, not evidence about the world. Every
result carries the parameters it was given, the assumptions it makes and the
limitations it accepts, and every persisted run can be replayed: the same
adapter and the same parameters must produce the same outputs, and a replay
against a newer adapter version reports that it is no longer comparable instead
of pretending the model did not change.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, Sequence

from .science import UnitError, evaluate, parse_quantity

SCHEMA_VERSION = 1
REALITY_NOTICE = (
    "A simulation result describes a model, not the world. It does not"
    " establish real-world safety, cost or performance, and no physical action"
    " may be justified by a simulation alone."
)


class SimulationError(ValueError):
    """A request the adapter cannot honour as asked."""


@dataclass(frozen=True)
class SimulationResult:
    adapter: str
    version: str
    parameters: dict[str, Any]
    outputs: dict[str, Any]
    assumptions: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    evidence: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "adapter": self.adapter,
            "version": self.version,
            "parameters": dict(self.parameters),
            "outputs": dict(self.outputs),
            "assumptions": list(self.assumptions),
            "limitations": list(self.limitations),
            "evidence": [dict(item) for item in self.evidence],
            "notice": REALITY_NOTICE,
        }


class SimulationAdapter(Protocol):
    name: str
    version: str
    required: Sequence[str]
    optional: Sequence[str]

    def run(self, parameters: dict[str, Any]) -> SimulationResult: ...


def _check_parameters(name: str, parameters: dict[str, Any],
                      required: Sequence[str],
                      optional: Sequence[str]) -> dict[str, Any]:
    """Refuse a parameter the model would silently ignore."""
    if not isinstance(parameters, dict):
        raise SimulationError(f"{name} needs a parameter object")
    missing = [key for key in required if key not in parameters]
    if missing:
        raise SimulationError(f"{name} needs {', '.join(missing)}")
    unknown = sorted(set(parameters) - set(required) - set(optional))
    if unknown:
        raise SimulationError(
            f"{name} does not accept {', '.join(unknown)}; it would be ignored,"
            " and an ignored parameter is a wrong answer")
    return dict(parameters)


class UnitsAdapter:
    """Recompute an expression with dimensional checking."""

    name = "units"
    version = "1"
    required = ("expression", "value")
    optional = ()

    def run(self, parameters: dict[str, Any]) -> SimulationResult:
        params = _check_parameters(self.name, parameters, self.required, self.optional)
        try:
            computed = evaluate(str(params["expression"]))
            declared = parse_quantity(str(params["value"])).canonical()
        except UnitError as exc:
            raise SimulationError(str(exc)) from exc
        if declared.unit != computed.unit:
            raise SimulationError(
                f"the declared value is in {declared.unit.symbol} but the"
                f" expression gives {computed.unit.symbol}")
        if abs(declared.value - computed.value) > 1e-9 * max(abs(computed.value), 1e-12):
            raise SimulationError(
                f"the declared value {declared.value:g} does not match the"
                f" recomputed {computed.value:g}")
        return SimulationResult(
            adapter=self.name, version=self.version, parameters=params,
            outputs={"value": computed.value, "unit": computed.unit.symbol,
                     "expression": str(params["expression"]).strip()},
            assumptions=("arithmetic follows SI base units",),
            limitations=("no physical effects, tolerances or measurement error",),
            evidence=({"kind": "recomputation",
                       "expression": str(params["expression"]).strip(),
                       "result": f"{computed.value:g} {computed.unit.symbol}"},),
        )


class BudgetAdapter:
    """A linear cost model over tokens, tasks and hours."""

    name = "budget"
    version = "2"
    required = ("tasks", "tokens_per_task", "price_per_1k_tokens")
    optional = ("hours_per_task", "hourly_rate", "revenue_per_task")

    def run(self, parameters: dict[str, Any]) -> SimulationResult:
        params = _check_parameters(self.name, parameters, self.required, self.optional)
        try:
            tasks = int(params["tasks"])
            tokens = float(params["tokens_per_task"])
            price = float(params["price_per_1k_tokens"])
            hours = float(params.get("hours_per_task", 0.0) or 0.0)
            rate = float(params.get("hourly_rate", 0.0) or 0.0)
            revenue = float(params.get("revenue_per_task", 0.0) or 0.0)
        except (TypeError, ValueError) as exc:
            raise SimulationError("budget parameters must be numbers") from exc
        if tasks < 0 or tokens < 0 or price < 0 or hours < 0 or rate < 0:
            raise SimulationError("budget parameters cannot be negative")
        if revenue < 0:
            raise SimulationError("revenue_per_task cannot be negative")
        total_tokens = tasks * tokens
        model_cost = total_tokens / 1000.0 * price
        labour_cost = tasks * hours * rate
        total_cost = model_cost + labour_cost
        income = tasks * revenue
        margin = income - total_cost
        return SimulationResult(
            adapter=self.name, version=self.version, parameters=params,
            outputs={"total_tokens": total_tokens,
                     "model_cost": round(model_cost, 6),
                     "labour_cost": round(labour_cost, 6),
                     "total_cost": round(total_cost, 6),
                     "cost_per_task": round(total_cost / tasks, 6)
                     if tasks else 0.0,
                     "revenue": round(income, 6),
                     "margin": round(margin, 6),
                     "margin_percent": round(margin / income * 100.0, 4)
                     if income else 0.0,
                     "profitable": margin > 0 if income else False},
            assumptions=("cost scales linearly with tasks and tokens",
                         "revenue is booked per delivered task",
                         "no retries, queueing or idle time are modelled"),
            limitations=("provider prices change", "a real invoice includes taxes"
                         " and minimum charges that this model does not",
                         "no discount, churn, refund or payment delay is modelled"),
            evidence=({"kind": "arithmetic",
                       "inputs": {"tasks": tasks, "tokens_per_task": tokens,
                                  "price_per_1k_tokens": price,
                                  "revenue_per_task": revenue}},),
        )


class ScheduleAdapter:
    """Critical-path duration of a task graph, with a parallel lane count."""

    name = "schedule"
    version = "1"
    required = ("tasks",)
    optional = ("parallel",)

    def run(self, parameters: dict[str, Any]) -> SimulationResult:
        params = _check_parameters(self.name, parameters, self.required, self.optional)
        raw_tasks = params["tasks"]
        if not isinstance(raw_tasks, list) or not raw_tasks:
            raise SimulationError("schedule needs a non-empty list of tasks")
        raw_lanes = params.get("parallel", 1)
        try:
            lanes = int(1 if raw_lanes is None else raw_lanes)
        except (TypeError, ValueError) as exc:
            raise SimulationError("parallel must be a number") from exc
        if not 1 <= lanes <= 64:
            raise SimulationError("parallel must be between 1 and 64")

        tasks: dict[str, dict[str, Any]] = {}
        for item in raw_tasks:
            if not isinstance(item, dict) or "id" not in item:
                raise SimulationError("every task needs an id")
            task_id = str(item["id"])
            if task_id in tasks:
                raise SimulationError(f"duplicate task id: {task_id}")
            try:
                hours = float(item.get("hours", 1.0))
            except (TypeError, ValueError) as exc:
                raise SimulationError(f"hours must be a number: {task_id}") from exc
            if hours < 0:
                raise SimulationError(f"hours cannot be negative: {task_id}")
            depends = item.get("depends_on", []) or []
            if not isinstance(depends, list):
                raise SimulationError(f"depends_on must be a list: {task_id}")
            tasks[task_id] = {"hours": hours,
                              "depends_on": [str(dep) for dep in depends]}
        for task_id, task in tasks.items():
            for dep in task["depends_on"]:
                if dep not in tasks:
                    raise SimulationError(f"{task_id} depends on unknown {dep}")
                if dep == task_id:
                    raise SimulationError(f"{task_id} depends on itself")

        order = self._topological(tasks)
        finish: dict[str, float] = {}
        start: dict[str, float] = {}
        for task_id in order:
            ready = max((finish[dep] for dep in tasks[task_id]["depends_on"]),
                        default=0.0)
            start[task_id] = ready
            finish[task_id] = ready + tasks[task_id]["hours"]
        work = sum(task["hours"] for task in tasks.values())
        critical = max(finish.values(), default=0.0)
        # With N lanes the wall clock cannot be shorter than the longest chain
        # and cannot be shorter than the total work spread over the lanes.
        wall = max(critical, work / lanes)
        return SimulationResult(
            adapter=self.name, version=self.version, parameters=params,
            outputs={"critical_path_hours": round(critical, 6),
                     "total_work_hours": round(work, 6),
                     "wall_clock_hours": round(wall, 6),
                     "lanes": lanes,
                     "start": {key: round(value, 6) for key, value in start.items()},
                     "finish": {key: round(value, 6) for key, value in finish.items()},
                     "order": order},
            assumptions=("hours are estimates with no variance",
                         "a task starts as soon as its dependencies finish",
                         "lanes are interchangeable and never idle"),
            limitations=("no calendar, people, review or rework is modelled",
                         "the wall clock is a lower bound, not a promise"),
            evidence=({"kind": "graph",
                       "tasks": len(tasks),
                       "edges": sum(len(task["depends_on"])
                                    for task in tasks.values())},),
        )

    @staticmethod
    def _topological(tasks: dict[str, dict[str, Any]]) -> list[str]:
        remaining = {task_id: set(task["depends_on"])
                     for task_id, task in tasks.items()}
        order: list[str] = []
        while remaining:
            ready = sorted(key for key, deps in remaining.items() if not deps)
            if not ready:
                raise SimulationError("the schedule contains a dependency cycle")
            for task_id in ready:
                order.append(task_id)
                remaining.pop(task_id)
            for deps in remaining.values():
                deps.difference_update(ready)
        return order


class CompareAdapter:
    """Rank candidates on recorded metrics with a published weighting rule.

    The point is to make "which model or design should we use" a reproducible
    calculation over evidence instead of an opinion: every candidate must carry
    every metric the criteria name, weights are explicit, and the rule (min-max
    normalisation, then a weighted sum) is stated in the result so anyone can
    redo it. It ranks; it does not prove that the winner is good.
    """

    name = "compare"
    version = "1"
    required = ("candidates", "criteria")
    optional = ()

    def run(self, parameters: dict[str, Any]) -> SimulationResult:
        params = _check_parameters(self.name, parameters, self.required, self.optional)
        candidates = params["candidates"]
        criteria = params["criteria"]
        if not isinstance(candidates, list) or len(candidates) < 2:
            raise SimulationError("compare needs at least two candidates")
        if not isinstance(criteria, list) or not criteria:
            raise SimulationError("compare needs at least one criterion")

        rules: list[dict[str, Any]] = []
        for raw in criteria:
            if not isinstance(raw, dict) or "metric" not in raw:
                raise SimulationError("every criterion needs a metric")
            metric = str(raw["metric"]).strip()
            if not metric:
                raise SimulationError("a criterion metric cannot be empty")
            direction = str(raw.get("direction", "max")).lower()
            if direction not in {"max", "min"}:
                raise SimulationError(f"direction for {metric} must be max or min")
            try:
                weight = float(raw.get("weight", 1.0))
            except (TypeError, ValueError) as exc:
                raise SimulationError(f"weight for {metric} must be a number") from exc
            if not weight > 0:
                raise SimulationError(f"weight for {metric} must be positive")
            if any(item["metric"] == metric for item in rules):
                raise SimulationError(f"metric {metric} is listed twice")
            rules.append({"metric": metric, "direction": direction, "weight": weight})

        scored: list[dict[str, Any]] = []
        for raw in candidates:
            if not isinstance(raw, dict) or not raw.get("name"):
                raise SimulationError("every candidate needs a name")
            name = str(raw["name"]).strip()
            if any(item["name"] == name for item in scored):
                raise SimulationError(f"candidate {name} is listed twice")
            metrics = raw.get("metrics")
            if not isinstance(metrics, dict):
                raise SimulationError(f"candidate {name} needs a metrics object")
            values: dict[str, float] = {}
            for rule in rules:
                metric = rule["metric"]
                if metric not in metrics:
                    raise SimulationError(
                        f"candidate {name} has no {metric}; a comparison with a"
                        " missing metric is not a comparison")
                try:
                    value = float(metrics[metric])
                except (TypeError, ValueError) as exc:
                    raise SimulationError(
                        f"{metric} for {name} must be a number") from exc
                if value != value or value in {float("inf"), float("-inf")}:
                    raise SimulationError(f"{metric} for {name} must be finite")
                values[metric] = value
            scored.append({"name": name, "metrics": values,
                           "note": str(raw.get("note") or "")[:500]})

        total_weight = sum(rule["weight"] for rule in rules)
        for rule in rules:
            metric = rule["metric"]
            column = [item["metrics"][metric] for item in scored]
            low, high = min(column), max(column)
            span = high - low
            rule["span"] = round(span, 12)
            for item in scored:
                if span == 0:
                    normalised = 1.0
                elif rule["direction"] == "max":
                    normalised = (item["metrics"][metric] - low) / span
                else:
                    normalised = (high - item["metrics"][metric]) / span
                item.setdefault("scores", {})[metric] = round(normalised, 6)

        for item in scored:
            item["score"] = round(sum(item["scores"][rule["metric"]] * rule["weight"]
                                      for rule in rules) / total_weight, 6)
        ranking = sorted(scored, key=lambda item: (-item["score"], item["name"]))
        winner = ranking[0]
        margin = round(winner["score"] - ranking[1]["score"], 6)
        ties = [item["name"] for item in ranking
                if item["score"] == winner["score"]]
        flat = [rule["metric"] for rule in rules if rule["span"] == 0]
        limitations = [
            "the weights are a human judgement, not a measurement",
            "a weighted sum hides trade-offs between criteria",
            "the metrics are taken as given; this model does not re-measure them",
        ]
        if flat:
            limitations.append(
                "no candidate differs on " + ", ".join(flat)
                + ", so those criteria did not discriminate")
        return SimulationResult(
            adapter=self.name, version=self.version, parameters=params,
            outputs={"ranking": [{"name": item["name"], "score": item["score"],
                                  "metrics": item["metrics"],
                                  "scores": item["scores"],
                                  "note": item["note"]} for item in ranking],
                     "winner": winner["name"],
                     "margin": margin,
                     "tied": ties if len(ties) > 1 else [],
                     "rule": {"normalisation": "min-max per metric",
                              "aggregation": "weighted sum over total weight",
                              "criteria": rules}},
            assumptions=("metrics are comparable and measured the same way for"
                         " every candidate",
                         "a higher weight means the criterion matters more"),
            limitations=tuple(limitations),
            evidence=({"kind": "comparison",
                       "candidates": [item["name"] for item in scored],
                       "criteria": [rule["metric"] for rule in rules]},),
        )


class PackAdapter:
    """A knowledge pack as a solver: declared inputs in, checked outputs out.

    The pack owns the formulas, their assumptions and their validity notes; this
    adapter only makes a pack runnable inside a simulation. It calls the same
    validation and the same step evaluation as a saved notebook, so a solver run
    and a notebook cannot disagree about what a pack means.
    """

    name = "pack"
    version = "1"
    required = ("pack", "values")
    optional = ()

    def run(self, parameters: dict[str, Any]) -> SimulationResult:
        from .knowledge import KnowledgeError, steps_for
        from .notebook import NotebookError, evaluate_steps

        params = _check_parameters(self.name, parameters, self.required,
                                   self.optional)
        pack_name = str(params["pack"] or "").strip()
        values = params["values"]
        if not isinstance(values, dict):
            raise SimulationError("pack values must be an object of quantities")
        try:
            prepared = steps_for(pack_name, values)
            results = evaluate_steps(prepared["steps"])
        except (KnowledgeError, NotebookError) as exc:
            raise SimulationError(str(exc)) from exc
        pack = prepared["pack_spec"]
        outputs: dict[str, Any] = {}
        for item in results:
            outputs[item["name"]] = {"value": round(item["value"], 12),
                                     "unit": item["unit"],
                                     "as_text": item["as_text"],
                                     "expression": item["expression"]}
        validity = [{"formula": formula["key"], "validity": formula["validity"],
                     "assumptions": list(formula["assumptions"])}
                    for formula in pack["formulas"]]
        return SimulationResult(
            adapter=self.name, version=self.version,
            parameters={"pack": pack_name, "values": prepared["values"]},
            outputs=outputs,
            assumptions=(f"формулы пака {pack_name} применимы в своих границах",),
            limitations=(pack["limits"],),
            evidence=({"kind": "pack", "pack": pack_name,
                       "title": pack["title"], "validity": validity},))


BUILTIN_ADAPTERS = (UnitsAdapter(), BudgetAdapter(), ScheduleAdapter(),
                    CompareAdapter(), PackAdapter())


class SimulationLab:
    """Run an adapter, persist the run, and replay it later."""

    def __init__(self, store: Any,
                 adapters: Sequence[SimulationAdapter] = BUILTIN_ADAPTERS) -> None:
        self.store = store
        self._adapters: dict[str, SimulationAdapter] = {
            adapter.name: adapter for adapter in adapters}

    def adapters(self) -> list[dict[str, Any]]:
        return [{"name": adapter.name, "version": adapter.version,
                 "required": list(adapter.required),
                 "optional": list(adapter.optional)}
                for adapter in sorted(self._adapters.values(),
                                      key=lambda item: item.name)]

    def adapter(self, name: str) -> SimulationAdapter:
        adapter = self._adapters.get((name or "").strip())
        if adapter is None:
            raise SimulationError(f"unknown adapter {name!r};"
                                  f" known: {', '.join(sorted(self._adapters))}")
        return adapter

    def run(self, project_id: str, name: str, parameters: dict[str, Any]) -> dict[str, Any]:
        self.store.get_project(project_id)
        adapter = self.adapter(name)
        result = adapter.run(parameters)
        record = self.store.record_simulation_run(
            project_id, adapter=result.adapter, version=result.version,
            schema_version=SCHEMA_VERSION, parameters=result.parameters,
            outputs=result.outputs, assumptions=result.assumptions,
            limitations=result.limitations)
        payload = result.to_dict()
        payload["run_id"] = record["run_id"]
        payload["project_id"] = project_id
        payload["created"] = record["created"]
        payload["schema_version"] = SCHEMA_VERSION
        return payload

    def replay(self, project_id: str, run_id: str) -> dict[str, Any]:
        """Re-run a recorded run and say honestly whether it still matches."""
        self.store.get_project(project_id)
        stored = self.store.get_simulation_run(project_id, run_id)
        adapter = self.adapter(stored["adapter"])
        replay = adapter.run(stored["parameters"])
        comparable = replay.version == stored["adapter_version"]
        drift = sorted(key for key in set(replay.outputs) | set(stored["outputs"])
                       if replay.outputs.get(key) != stored["outputs"].get(key))
        return {
            "run_id": run_id,
            "project_id": project_id,
            "adapter": stored["adapter"],
            "recorded_version": stored["adapter_version"],
            "current_version": replay.version,
            "comparable": comparable,
            "matches": comparable and not drift,
            "drift": drift,
            "outputs": replay.outputs,
            "notice": REALITY_NOTICE,
        }

    def runs(self, project_id: str, limit: int = 50) -> list[dict[str, Any]]:
        self.store.get_project(project_id)
        return self.store.list_simulation_runs(project_id, limit=limit)

    def summary(self, project_id: str) -> dict[str, Any]:
        runs = self.runs(project_id, limit=1000)
        by_adapter: dict[str, int] = {}
        for run in runs:
            by_adapter[run["adapter"]] = by_adapter.get(run["adapter"], 0) + 1
        return {"project_id": project_id, "runs": len(runs),
                "by_adapter": by_adapter, "adapters": self.adapters(),
                "notice": REALITY_NOTICE}
