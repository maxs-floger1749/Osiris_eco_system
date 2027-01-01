"""User-authored simulation scenarios: a JSON file, validated, run, replayable.

A scenario is a small data file the owner can write without touching Python: a
named list of steps, each one an adapter call, plus the assertions that decide
whether the scenario passed. The definition is validated strictly before
anything runs, every step is persisted as its own simulation run, and the whole
scenario can be replayed from the stored definition to see whether the models
still produce the numbers the file claims.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .simulation_adapters import (REALITY_NOTICE, SimulationError, SimulationLab)

SCENARIO_SCHEMA_VERSION = 1
MAX_STEPS = 32
MAX_SCENARIO_BYTES = 128 * 1024
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_TOP_KEYS = {"schema_version", "name", "description", "steps", "expect"}
_STEP_KEYS = {"id", "adapter", "parameters", "depends_on"}
_EXPECT_KEYS = {"step", "output", "equals", "close_to", "tolerance"}


class ScenarioError(ValueError):
    """A scenario file that cannot be run as written."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ScenarioError(message)


def _unknown(where: str, given: set[str], allowed: set[str]) -> None:
    extra = sorted(given - allowed)
    _require(not extra, f"{where} does not accept {', '.join(extra)}")


def load_scenario(source: str | Path | dict[str, Any]) -> dict[str, Any]:
    """Read a scenario from a path, a JSON string or a dict, then validate it."""
    if isinstance(source, dict):
        definition = dict(source)
    elif isinstance(source, (str, Path)):
        text = str(source)
        if text.lstrip().startswith("{"):
            try:
                definition = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ScenarioError(f"not valid scenario JSON: {exc}") from exc
            return validate_scenario(definition)
        path = Path(source)
        try:
            exists = path.exists()
        except OSError as exc:
            raise ScenarioError(f"not a scenario file or JSON: {text[:60]}") from exc
        raw = path.read_bytes() if exists else None
        if raw is None:
            raise ScenarioError(f"no such scenario file: {path}")
        else:
            _require(len(raw) <= MAX_SCENARIO_BYTES,
                     f"a scenario is limited to {MAX_SCENARIO_BYTES} bytes")
            try:
                definition = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ScenarioError(f"{path} is not valid JSON: {exc}") from exc
    else:
        raise ScenarioError("a scenario must be a path, JSON text or a dict")
    return validate_scenario(definition)


def validate_scenario(definition: Any) -> dict[str, Any]:
    _require(isinstance(definition, dict), "a scenario must be a JSON object")
    _unknown("a scenario", set(definition), _TOP_KEYS)
    version = definition.get("schema_version", SCENARIO_SCHEMA_VERSION)
    _require(version == SCENARIO_SCHEMA_VERSION,
             f"schema_version must be {SCENARIO_SCHEMA_VERSION}")
    name = str(definition.get("name", "")).strip()
    _require(bool(_NAME.match(name)),
             "a scenario needs a name of a-z, 0-9, - or _ (at most 64 chars)")
    description = str(definition.get("description", "")).strip()
    _require(len(description) <= 1000, "a description is limited to 1000 chars")

    raw_steps = definition.get("steps")
    _require(isinstance(raw_steps, list) and raw_steps,
             "a scenario needs a non-empty list of steps")
    _require(len(raw_steps) <= MAX_STEPS,
             f"a scenario is limited to {MAX_STEPS} steps")
    steps: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_steps):
        _require(isinstance(raw, dict), f"step {index} must be an object")
        _unknown(f"step {index}", set(raw), _STEP_KEYS)
        step_id = str(raw.get("id", "")).strip()
        _require(bool(_NAME.match(step_id)),
                 f"step {index} needs an id of a-z, 0-9, - or _")
        _require(step_id not in seen, f"duplicate step id: {step_id}")
        seen.add(step_id)
        adapter = str(raw.get("adapter", "")).strip()
        _require(bool(adapter), f"step {step_id} needs an adapter")
        parameters = raw.get("parameters", {})
        _require(isinstance(parameters, dict),
                 f"step {step_id} parameters must be an object")
        depends = raw.get("depends_on", []) or []
        _require(isinstance(depends, list), f"step {step_id} depends_on must be a list")
        steps.append({"id": step_id, "adapter": adapter,
                      "parameters": dict(parameters),
                      "depends_on": [str(dep) for dep in depends]})

    ids = {step["id"] for step in steps}
    for step in steps:
        for dep in step["depends_on"]:
            _require(dep in ids, f"{step['id']} depends on unknown step {dep}")
            _require(dep != step["id"], f"{step['id']} depends on itself")
        for target in _refs(step["parameters"], f"step {step['id']}"):
            source_step = target.partition(".")[0]
            _require(source_step in ids,
                     f"step {step['id']} reads unknown step {source_step!r}")
            _require(source_step in step["depends_on"],
                     f"step {step['id']} reads {target!r} but does not declare"
                     f" depends_on: [{source_step!r}]")
    _topological(steps)

    raw_expect = definition.get("expect", []) or []
    _require(isinstance(raw_expect, list), "expect must be a list")
    expects: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_expect):
        _require(isinstance(raw, dict), f"expect {index} must be an object")
        _unknown(f"expect {index}", set(raw), _EXPECT_KEYS)
        step_id = str(raw.get("step", "")).strip()
        _require(step_id in ids, f"expect {index} refers to unknown step {step_id!r}")
        output = str(raw.get("output", "")).strip()
        _require(bool(output), f"expect {index} needs an output name")
        exact = "equals" in raw
        close = "close_to" in raw
        _require(exact or close,
                 f"expect {index} needs equals or close_to")
        _require(not (exact and close),
                 f"expect {index} cannot have both equals and close_to")
        item: dict[str, Any] = {"step": step_id, "output": output}
        if exact:
            item["equals"] = raw["equals"]
            _require("tolerance" not in raw,
                     f"expect {index} tolerance needs close_to")
        else:
            try:
                item["close_to"] = float(raw["close_to"])
            except (TypeError, ValueError) as exc:
                raise ScenarioError(f"expect {index} close_to must be a number") from exc
            tolerance = raw.get("tolerance", 1e-9)
            try:
                item["tolerance"] = float(tolerance)
            except (TypeError, ValueError) as exc:
                raise ScenarioError(f"expect {index} tolerance must be a number") from exc
            _require(item["tolerance"] >= 0,
                     f"expect {index} tolerance cannot be negative")
        expects.append(item)

    return {"schema_version": SCENARIO_SCHEMA_VERSION, "name": name,
            "description": description, "steps": steps, "expect": expects}


def _topological(steps: list[dict[str, Any]]) -> list[str]:
    remaining = {step["id"]: set(step["depends_on"]) for step in steps}
    order: list[str] = []
    while remaining:
        ready = sorted(key for key, deps in remaining.items() if not deps)
        if not ready:
            raise ScenarioError("the scenario contains a dependency cycle")
        for step_id in ready:
            order.append(step_id)
            remaining.pop(step_id)
        for deps in remaining.values():
            deps.difference_update(ready)
    return order


def _refs(node: Any, where: str) -> list[str]:
    """Collect `{"$ref": "step.output"}` references, refusing any other `$` key."""
    found: list[str] = []
    if isinstance(node, dict):
        if "$ref" in node:
            _require(set(node) == {"$ref"},
                     f"{where} $ref cannot be combined with other keys")
            _require(isinstance(node["$ref"], str),
                     f"{where} $ref must be a string")
            target = node["$ref"]
            _require("." in target.strip(".") and not target.endswith("."),
                     f"{where} $ref must be step.output, not {target!r}")
            found.append(target)
        else:
            for key, value in node.items():
                found.extend(_refs(value, f"{where}.{key}"))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            found.extend(_refs(value, f"{where}[{index}]"))
    return found


def _resolve_refs(node: Any, results: dict[str, dict[str, Any]],
                  allowed: set[str], where: str) -> Any:
    """Replace a reference with the value a prior step actually produced."""
    if isinstance(node, dict):
        if "$ref" in node:
            target = node["$ref"]
            step_id, _, path = target.partition(".")
            _require(step_id in allowed,
                     f"{where} reads {target!r} but does not declare"
                     f" depends_on: [{step_id!r}]")
            _require(bool(path), f"{where} $ref needs step.output, not {target!r}")
            _require(step_id in results, f"{where} reads {step_id!r} before it ran")
            try:
                return _lookup(results[step_id]["outputs"], path)
            except ScenarioError as exc:
                raise ScenarioError(f"{where} reads {target!r}: {exc}") from exc
        return {key: _resolve_refs(value, results, allowed, f"{where}.{key}")
                for key, value in node.items()}
    if isinstance(node, list):
        return [_resolve_refs(value, results, allowed, f"{where}[{index}]")
                for index, value in enumerate(node)]
    return node


def _lookup(outputs: dict[str, Any], path: str) -> Any:
    """Resolve `finish.build` or a flat key, refusing to guess."""
    node: Any = outputs
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            raise ScenarioError(f"no output named {path!r}")
        node = node[part]
    return node


def _compare(check: dict[str, Any], actual: Any) -> bool:
    if "equals" in check:
        return actual == check["equals"]
    try:
        return abs(float(actual) - check["close_to"]) <= check["tolerance"]
    except (TypeError, ValueError):
        return False


class ScenarioRunner:
    """Validate, run and replay owner-authored scenarios."""

    def __init__(self, store: Any, lab: SimulationLab) -> None:
        self.store = store
        self.lab = lab

    def run(self, project_id: str, source: str | Path | dict[str, Any]) -> dict[str, Any]:
        definition = load_scenario(source)
        self.store.get_project(project_id)
        known = {item["name"] for item in self.lab.adapters()}
        for step in definition["steps"]:
            if step["adapter"] not in known:
                raise ScenarioError(
                    f"step {step['id']} asks for unknown adapter"
                    f" {step['adapter']!r}; known: {', '.join(sorted(known))}")

        order = _topological(definition["steps"])
        by_id = {step["id"]: step for step in definition["steps"]}
        results: dict[str, dict[str, Any]] = {}
        run_ids: list[str] = []
        steps: list[dict[str, Any]] = []
        for step_id in order:
            step = by_id[step_id]
            parameters = _resolve_refs(dict(step["parameters"]), results,
                                       set(step["depends_on"]), f"step {step_id}")
            try:
                run = self.lab.run(project_id, step["adapter"], parameters)
            except SimulationError as exc:
                raise ScenarioError(f"step {step_id}: {exc}") from exc
            results[step_id] = run
            run_ids.append(run["run_id"])
            steps.append({"id": step_id, "adapter": step["adapter"],
                          "run_id": run["run_id"], "outputs": run["outputs"]})

        checks: list[dict[str, Any]] = []
        for check in definition["expect"]:
            try:
                actual = _lookup(results[check["step"]]["outputs"], check["output"])
                error = ""
            except ScenarioError as exc:
                actual, error = None, str(exc)
            passed = not error and _compare(check, actual)
            checks.append({
                "step": check["step"], "output": check["output"],
                "expected": check.get("equals", check.get("close_to")),
                "actual": actual, "ok": passed, "error": error,
            })
        failed = [item for item in checks if not item["ok"]]
        result = {
            "name": definition["name"],
            "description": definition["description"],
            "ok": not failed,
            "steps": steps,
            "checks": checks,
            "failed": len(failed),
            "run_ids": run_ids,
            "notice": REALITY_NOTICE,
        }
        record = self.store.record_scenario_run(
            project_id, name=definition["name"], ok=result["ok"],
            definition=definition, result=result)
        result["scenario_run_id"] = record["run_id"]
        result["project_id"] = project_id
        result["created"] = record["created"]
        return result

    def replay(self, project_id: str, run_id: str) -> dict[str, Any]:
        """Re-run a stored scenario and say whether it still passes as recorded."""
        self.store.get_project(project_id)
        stored = self.store.get_scenario_run(project_id, run_id)
        fresh = self.run(project_id, stored["definition"])
        recorded_steps = {step["id"]: step["outputs"] for step in stored["result"]["steps"]}
        fresh_steps = {step["id"]: step["outputs"] for step in fresh["steps"]}
        drift = sorted(step_id for step_id in set(recorded_steps) | set(fresh_steps)
                       if recorded_steps.get(step_id) != fresh_steps.get(step_id))
        return {
            "scenario_run_id": run_id,
            "project_id": project_id,
            "name": stored["name"],
            "recorded_ok": bool(stored["ok"]),
            "ok": fresh["ok"],
            "matches": fresh["ok"] and not drift,
            "drift": drift,
            "checks": fresh["checks"],
            "new_scenario_run_id": fresh["scenario_run_id"],
            "notice": REALITY_NOTICE,
        }

    def runs(self, project_id: str, limit: int = 50) -> list[dict[str, Any]]:
        self.store.get_project(project_id)
        return self.store.list_scenario_runs(project_id, limit=limit)


EXAMPLE_SCENARIO = {
    "schema_version": SCENARIO_SCHEMA_VERSION,
    "name": "arm_budget",
    "description": "Reach of a two-segment arm and the cost of the work.",
    "steps": [
        {"id": "reach", "adapter": "units",
         "parameters": {"expression": "40 cm + 5 cm", "value": "45 cm"}},
        {"id": "plan", "adapter": "schedule", "depends_on": ["reach"],
         "parameters": {"tasks": [{"id": "design", "hours": 4},
                                  {"id": "build", "hours": 6,
                                   "depends_on": ["design"]}],
                        "parallel": 2}},
        {"id": "cost", "adapter": "budget", "depends_on": ["plan"],
         "parameters": {"tasks": 2, "tokens_per_task": 5000,
                        "price_per_1k_tokens": 0.4,
                        # one person spends the plan's wall clock on each task
                        "hours_per_task": {"$ref": "plan.wall_clock_hours"},
                        "hourly_rate": 40}},
    ],
    "expect": [
        {"step": "reach", "output": "value", "close_to": 0.45},
        {"step": "plan", "output": "critical_path_hours", "equals": 10.0},
        {"step": "plan", "output": "finish.build", "equals": 10.0},
        {"step": "cost", "output": "total_cost", "close_to": 804.0},
    ],
}
