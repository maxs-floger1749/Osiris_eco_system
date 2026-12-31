"""Specialised task agents and the registry the dispatcher selects from.

Agents receive a read-only task view plus project context and return a result
object. They never write to the store, never touch another project, and never
execute commands. Model-backed agents record provider provenance as evidence so
a reviewer can see where an answer came from.
"""
from __future__ import annotations

import hashlib
import threading
from typing import Any, Mapping, Protocol

from .guard import redact_mapping, redact_secrets
from .router import ModelRouter


class AgentError(RuntimeError):
    """An agent could not produce a result."""


class TaskAgent(Protocol):
    kinds: frozenset[str]

    def run(self, task: Mapping[str, Any], context: Mapping[str, Any]) -> dict[str, Any]: ...


def _prompt_for(task: Mapping[str, Any], context: Mapping[str, Any]) -> str:
    payload = task.get("payload") or {}
    upstream = context.get("upstream_results") or {}
    memory = context.get("memory") or []
    lines = [
        f"Задача: {task.get('title', '')}",
        f"Тип задачи: {task.get('kind', '')}",
        f"Цель проекта: {context.get('goal', '')}",
        f"Параметры: {payload}",
    ]
    if memory:
        lines.append("Релевантная память проекта:")
        for item in memory[:8]:
            lines.append(f"- {redact_secrets(str(item.get('content', '')))[:600]}")
    if upstream:
        lines.append("Результаты предыдущих задач:")
        for task_id, value in list(upstream.items())[:8]:
            output = ""
            if isinstance(value, dict):
                output = str(value.get("output", ""))
            lines.append(f"- {task_id}: {redact_secrets(output)[:800]}")
    lines.append(
        "Верни результат на русском языке. Разделяй подтверждённые данные, "
        "расчёты и гипотезы. Не выполняй внешних действий."
    )
    return "\n".join(lines)


class ModelAgent:
    """Route one task to the best available model for a capability."""

    def __init__(self, router: ModelRouter, kinds: frozenset[str], capability: str,
                 system_prompt: str, max_prompt_chars: int = 60_000) -> None:
        if not kinds:
            raise ValueError("an agent must handle at least one task kind")
        self.router = router
        self.kinds = frozenset(kinds)
        self.capability = capability
        self.system_prompt = system_prompt
        self.max_prompt_chars = int(max_prompt_chars)

    def run(self, task: Mapping[str, Any], context: Mapping[str, Any]) -> dict[str, Any]:
        prompt = _prompt_for(task, context)[: self.max_prompt_chars]
        route = self.router.complete(self.system_prompt, prompt,
                                     capability=self.capability)
        if not route.ok:
            raise AgentError(route.error or "no model provider available")
        evidence = {
            "kind": "model_call",
            "provider": route.provider,
            "capability": self.capability,
            "latency_ms": round(route.latency_ms, 1),
            "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        }
        return redact_mapping({"output": route.text, "evidence": [evidence]})


class StatusReportAgent:
    """Deterministic project status summary; needs no model or network."""

    kinds = frozenset({"status_report"})

    def run(self, task: Mapping[str, Any], context: Mapping[str, Any]) -> dict[str, Any]:
        counts = context.get("task_counts") or {}
        upstream = context.get("upstream_results") or {}
        total = sum(int(value) for value in counts.values())
        lines = [
            f"Отчёт по проекту {context.get('project_id', '')}:",
            f"Всего задач: {total}.",
        ]
        for status in sorted(counts):
            lines.append(f"- {status}: {counts[status]}")
        if upstream:
            lines.append("Завершённые предшествующие задачи:")
            for task_id, value in sorted(upstream.items()):
                output = value.get("output", "") if isinstance(value, dict) else value
                lines.append(f"- {task_id}: {str(output)[:200]}")
        return {
            "output": "\n".join(lines),
            "evidence": [{"kind": "store_snapshot", "project_id":
                          context.get("project_id", ""), "task_counts": counts}],
        }


class AgentRegistry:
    """Thread-safe map from task kind to the agent that handles it."""

    def __init__(self) -> None:
        self._agents: dict[str, TaskAgent] = {}
        self._lock = threading.Lock()

    def register(self, agent: TaskAgent) -> None:
        kinds = frozenset(getattr(agent, "kinds", ()))
        if not kinds:
            raise ValueError("agent must declare at least one task kind")
        with self._lock:
            for kind in kinds:
                if kind in self._agents:
                    raise ValueError(f"task kind {kind} is already registered")
                self._agents[kind] = agent

    def get(self, kind: str) -> TaskAgent:
        with self._lock:
            agent = self._agents.get(kind)
        if agent is None:
            raise AgentError(f"no agent registered for task kind {kind!r}")
        return agent

    def kinds(self) -> frozenset[str]:
        with self._lock:
            return frozenset(self._agents)


def default_registry(router: ModelRouter | None,
                     system_prompt: str = "") -> AgentRegistry:
    """Registry used by the Brain: model agents plus deterministic helpers."""
    registry = AgentRegistry()
    registry.register(StatusReportAgent())
    if router is not None and router.adapter_names():
        for capability, kinds in (
            ("reasoning", ("analysis",)),
            ("research", ("research",)),
            ("coding", ("coding",)),
            ("planning", ("planning",)),
            ("summarization", ("summarization",)),
            ("verification", ("verification",)),
        ):
            registry.register(
                ModelAgent(router, frozenset(kinds), capability, system_prompt)
            )
    return registry
