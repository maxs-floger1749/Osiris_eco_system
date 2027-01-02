"""Specialised task agents and the registry the dispatcher selects from.

Agents receive a read-only task view plus project context and return a result
object. They never write to the store and never touch another project. The only
agent allowed to run external processes is :class:`CommandAgent`, and it runs
them exclusively through the bounded :mod:`implementations.brain.sandbox`. Model-backed agents record provider provenance as evidence so
a reviewer can see where an answer came from.
"""
from __future__ import annotations

import hashlib
import threading
from typing import Any, Callable, Mapping, Protocol

from .guard import redact_mapping, redact_secrets
from .router import ModelRouter
from .sandbox import CommandResult, CommandSandbox, SandboxError


class AgentError(RuntimeError):
    """An agent could not produce a result.

    ``transient`` marks a failure that never reached the work itself, such as a
    provider that is cooling down; the dispatcher then gives the attempt back.
    """

    def __init__(self, message: str = "", *, transient: bool = False) -> None:
        super().__init__(message)
        self.transient = bool(transient)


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
    repair = context.get("repair") or {}
    if repair:
        lines.append(
            f"Предыдущая попытка отклонена проверкой (попытка {repair.get('attempt')})."
        )
        lines.append("Причины отказа:")
        for reason in list(repair.get("reasons") or [])[:10]:
            lines.append(f"- {redact_secrets(str(reason))[:300]}")
        previous = repair.get("previous_output") or {}
        if isinstance(previous, dict):
            previous = previous.get("output", "")
        if previous:
            lines.append("Отклонённый ответ:")
            lines.append(redact_secrets(str(previous))[:2000])
        lines.append("Исправь именно эти недостатки и верни полный ответ заново.")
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
            raise AgentError(route.error or "no model provider available",
                             transient=route.transient)
        evidence = {
            "kind": "model_call",
            "provider": route.provider,
            "model": route.model,
            "capability": self.capability,
            "latency_ms": round(route.latency_ms, 1),
            "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "estimated_tokens": route.estimated_tokens,
            "estimated_cost": route.estimated_cost,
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


class CommandAgent:
    """Run an allowlisted, approval-gated command inside the bounded sandbox."""

    kinds = frozenset({"command"})

    def __init__(self, sandbox: CommandSandbox) -> None:
        self.sandbox = sandbox

    def run(self, task: Mapping[str, Any], context: Mapping[str, Any]) -> dict[str, Any]:
        payload = task.get("payload") or {}
        argv = payload.get("argv")
        if not isinstance(argv, (list, tuple)) or not argv:
            raise AgentError("command task requires payload.argv")
        timeout = payload.get("timeout_sec")
        try:
            result = self.sandbox.run(argv, timeout_sec=timeout)
        except SandboxError as exc:
            raise AgentError(f"sandbox rejected the command: {exc}") from exc
        return self._result(result)

    @staticmethod
    def _result(result: CommandResult) -> dict[str, Any]:
        command = " ".join(result.argv)
        body = (result.stdout or "").strip()
        lines = [f"Команда: {command}", f"Код возврата: {result.exit_code}"]
        if body:
            lines.append("Вывод:")
            lines.append(body)
        if result.stderr.strip():
            lines.append("stderr:")
            lines.append(result.stderr.strip()[:2000])
        if result.truncated:
            lines.append("[вывод обрезан по лимиту песочницы]")
        if not result.ok:
            reason = "timeout" if result.timed_out else f"exit={result.exit_code}"
            raise AgentError(f"command failed ({reason}): {command}")
        return {
            "output": "\n".join(lines),
            "evidence": [{
                "kind": "sandbox_command",
                "argv": list(result.argv),
                "exit_code": result.exit_code,
                "duration_sec": round(result.duration_sec, 3),
                "truncated": result.truncated,
            }],
        }


class DomainWorkspaceAgent:
    """Do one bounded change inside a project domain, then report its evidence.

    The executor is injected by the Brain: it owns the checkout, the policy
    check, the test run and the evidence record. This agent only decides whether
    the task is well formed and turns the evidence into a result, so a queued
    task reaches another repository through the same gate as everything else.
    """

    kinds = frozenset({"domain_change"})

    def __init__(self, execute: Callable[..., dict[str, Any]]) -> None:
        self.execute = execute

    def run(self, task: Mapping[str, Any], context: Mapping[str, Any]) -> dict[str, Any]:
        payload = dict(task.get("payload") or {})
        domain = str(payload.get("domain") or "").strip()
        patch = payload.get("patch")
        message = str(payload.get("message") or "").strip()
        if not domain:
            raise AgentError("a domain_change task requires payload.domain")
        if not isinstance(patch, str) or not patch.strip():
            raise AgentError("a domain_change task requires a non-empty payload.patch")
        if not message:
            raise AgentError("a domain_change task requires payload.message")
        project_id = str(context.get("project_id") or "")
        try:
            evidence = self.execute(
                project_id, domain, str(task.get("task_id") or ""),
                source=payload.get("source") or None,
                patch=patch, message=message,
                run_tests=bool(payload.get("run_tests", True)),
                keep=bool(payload.get("keep", False)))
        except AgentError:
            raise
        except Exception as exc:  # noqa: BLE001 - the domain refuses; report, do not hide
            raise AgentError(f"{domain}: {exc}") from exc
        lines = [
            f"Домен: {evidence['domain']}",
            f"Ветка: {evidence['branch']}",
            f"Коммит: {evidence['base_commit'][:12]} -> {evidence['head_commit'][:12]}",
            f"Изменённые файлы: {', '.join(evidence['changed_paths']) or '—'}",
            f"Проверено тестами: {'да' if evidence['verified'] else 'нет'}",
        ]
        if not evidence["ok"]:
            raise AgentError(
                f"{domain}: the change did not pass verification "
                f"({len(evidence['tests'])} command(s), tests_ok="
                f"{evidence['tests_ok']}, outside policy={evidence['paths_outside_policy']})")
        return {
            "output": "\n".join(lines),
            "evidence": [{
                "kind": "domain_evidence",
                "domain": evidence["domain"],
                "branch": evidence["branch"],
                "base_commit": evidence["base_commit"],
                "head_commit": evidence["head_commit"],
                "changed_paths": list(evidence["changed_paths"]),
                "tests_ok": evidence["tests_ok"],
                "verified": evidence["verified"],
            }],
        }


def default_registry(router: ModelRouter | None,
                     system_prompt: str = "",
                     sandbox: CommandSandbox | None = None,
                     domain_executor: Callable[..., dict[str, Any]] | None = None,
                     ) -> AgentRegistry:
    """Registry used by the Brain: model agents plus deterministic helpers."""
    registry = AgentRegistry()
    registry.register(StatusReportAgent())
    if sandbox is not None:
        registry.register(CommandAgent(sandbox))
    if domain_executor is not None:
        registry.register(DomainWorkspaceAgent(domain_executor))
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
