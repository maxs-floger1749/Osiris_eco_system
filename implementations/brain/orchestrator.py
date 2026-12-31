"""The unified OSIRIS Brain: one entry point for memory, planning, routing,
dispatch, verification, and approval.

``BrainCore`` owns the only store, memory, router, planner, agent registry,
verifier, and dispatcher in the ecosystem. Callers submit a goal, the Brain
plans it, queues dependency-aware tasks, executes them in parallel through
specialised agents, verifies every result, and blocks consequential actions
until a human approval record exists.
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from typing import Any

from .agents import AgentRegistry, default_registry
from .config import BrainConfig
from .dispatch import Dispatcher, RunReport
from .guard import build_system_prompt, redact_mapping, requires_approval
from .memory import BrainMemory
from .plan import Plan, Planner
from .router import ModelRouter
from .store import BrainStore, approval_scope
from .verification import ResultVerifier


@dataclass
class BrainResult:
    mode: str
    provider: str
    domain: str
    answer: str
    decision_id: int
    approval_id: str | None = None
    error: str | None = None
    project_id: str = "general"

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "provider": self.provider,
            "domain": self.domain,
            "answer": self.answer,
            "decision_id": self.decision_id,
            "approval_id": self.approval_id,
            "error": self.error,
            "project_id": self.project_id,
        }


class BrainCore:
    """Единый мозг экосистемы OSIRIS."""

    def __init__(self, config: BrainConfig | None = None,
                 router: ModelRouter | None = None,
                 registry: AgentRegistry | None = None) -> None:
        self.config = config or BrainConfig.from_env()
        self.store = BrainStore(self.config.sqlite_path)
        self.memory = BrainMemory(self.config.sqlite_path)
        self.memory.init()
        self.router = router if router is not None else ModelRouter(self.config.providers)
        self.registry = registry or default_registry(
            self.router, build_system_prompt(self.config.default_persona)
        )
        self.planner = Planner(self.registry, self.router,
                               max_tasks=self.config.max_plan_tasks,
                               max_goal_chars=self.config.max_goal_chars)
        self.verifier = ResultVerifier()
        self.dispatcher = Dispatcher(
            store=self.store,
            registry=self.registry,
            verifier=self.verifier,
            memory=self.memory,
            max_parallel=self.config.max_parallel,
            lease_seconds=self.config.lease_seconds,
            backoff_seconds=self.config.backoff_seconds,
        )

    # ------------------------------------------------------------- projects
    def ensure_project(self, project_id: str, name: str = "") -> dict[str, Any]:
        try:
            return self.store.get_project(project_id)
        except (KeyError, PermissionError):
            return self.store.create_project(project_id, name or project_id)

    def project_status(self, project_id: str) -> dict[str, Any]:
        project = self.store.get_project(project_id)
        counts = self.store.task_counts(project_id)
        return {
            "project": project,
            "tasks": counts,
            "memory": self.memory.stats(project_id),
            "pending_approvals": [
                approval["approval_id"]
                for approval in self.store.list_approvals(project_id, status="pending")
            ],
            "paused": self.store.is_paused(),
            "audit_chain_valid": self.store.verify_audit_chain(),
        }

    # ------------------------------------------------------------ thinking
    @staticmethod
    def _local_fallback(question: str, context: dict[str, Any],
                        recent_memory: list[dict[str, Any]]) -> str:
        items = context.get("candidates") or context.get("opportunities") or []
        lines = [
            "Локальный режим ядра OSIRIS (внешние LLM недоступны или не настроены).",
            f"Запрос: {question}",
            f"Записей в памяти: {len(recent_memory)}, кандидатов в контексте: {len(items)}.",
        ]
        for idx, item in enumerate(items[:5], 1):
            if isinstance(item, dict):
                title = item.get("title") or item.get("name") or f"item-{idx}"
                score = item.get("adjusted_score", item.get("score", "n/a"))
                lines.append(f"{idx}. {title} (score={score})")
        return "\n".join(lines)

    def think(
        self,
        question: str,
        domain: str = "general",
        context: dict[str, Any] | None = None,
        persona_hint: str = "",
        use_model: bool = True,
        expected_value: float = 0.0,
        project_id: str = "general",
    ) -> BrainResult:
        ctx = context or {}
        recent = self.memory.recall(limit=10, project_id=project_id)
        sys_prompt = build_system_prompt(domain=domain, persona_hint=persona_hint)
        user_prompt = f"Вопрос: {question}\nКонтекст: {ctx}\nНедавняя память: {recent}"

        approval_id: str | None = None
        if requires_approval(question, str(ctx)):
            approval_id = self.memory.request_approval(
                action="high_risk_request",
                details=f"{question}\n{ctx}"[:2000],
                domain=domain,
                project_id=project_id,
            )

        decision_id = self.memory.record_decision(
            decision=question[:300],
            domain=domain,
            reason="BrainCore.think",
            expected_value=expected_value,
            project_id=project_id,
        )

        if use_model:
            route = self.router.complete(sys_prompt, user_prompt)
            if route.ok:
                self.memory.remember(f"Q: {question}\nA: {route.text[:1500]}",
                                     kind="thought", domain=domain,
                                     project_id=project_id)
                return BrainResult(
                    mode="model", provider=route.provider, domain=domain,
                    answer=route.text, decision_id=decision_id,
                    approval_id=approval_id, project_id=project_id,
                )
            fallback = self._local_fallback(question, ctx, recent)
            self.memory.remember(f"Fallback Q: {question}", kind="fallback",
                                 domain=domain, project_id=project_id)
            return BrainResult(
                mode="local-fallback", provider=route.provider, domain=domain,
                answer=fallback, decision_id=decision_id, approval_id=approval_id,
                error=route.error, project_id=project_id,
            )

        fallback = self._local_fallback(question, ctx, recent)
        return BrainResult(
            mode="local", provider="local-heuristic", domain=domain, answer=fallback,
            decision_id=decision_id, approval_id=approval_id, project_id=project_id,
        )

    # ---------------------------------------------------------- goal intake
    def submit_goal(self, project_id: str, goal: str, *, use_model: bool = True,
                    context: str = "", plan: Plan | None = None) -> dict[str, Any]:
        """Plan a goal and enqueue its tasks, creating approvals where required."""
        self.ensure_project(project_id)
        if not isinstance(goal, str) or not goal.strip():
            raise ValueError("goal must be non-empty text")
        goal = goal.strip()
        if len(goal) > self.config.max_goal_chars:
            raise ValueError("goal exceeds the configured size limit")
        chosen = plan or self.planner.plan(goal, use_model=use_model, context=context)

        specs: list[dict[str, Any]] = []
        approval_ids: list[str] = []
        for planned in chosen.tasks:
            approval_id = None
            if planned.approval_action:
                approval_id = f"ap-{hashlib.sha256((project_id + planned.task_id + goal).encode()).hexdigest()[:12]}"
                details = approval_scope(planned.approval_action, planned.kind,
                                         planned.title, planned.payload)
                self.store.request_approval(
                    project_id, approval_id, planned.approval_action, details,
                    ttl_seconds=self.config.approval_ttl_seconds,
                )
                approval_ids.append(approval_id)
            specs.append({
                "task_id": planned.task_id,
                "kind": planned.kind,
                "title": planned.title,
                "depends_on": list(planned.depends_on),
                "priority": planned.priority,
                "payload": dict(planned.payload),
                "approval_id": approval_id,
                "approval_action": planned.approval_action,
                "max_attempts": self.config.max_attempts,
            })
        self.store.add_tasks(project_id, specs)
        self.memory.remember(f"Цель: {goal}\nПлан: {chosen.summary}", kind="goal",
                             project_id=project_id)
        return {
            "project_id": project_id,
            "goal": goal,
            "plan": chosen.to_dict(),
            "task_ids": [spec["task_id"] for spec in specs],
            "approval_ids": approval_ids,
        }

    def run(self, project_id: str, *, max_parallel: int | None = None,
            max_tasks: int | None = None, goal: str = "") -> dict[str, Any]:
        report: RunReport = self.dispatcher.run(
            project_id,
            max_parallel=max_parallel,
            max_tasks=self.config.max_tasks_per_run if max_tasks is None else max_tasks,
            goal=goal,
        )
        return report.to_dict()

    def submit_and_run(self, project_id: str, goal: str, *,
                       use_model: bool = True, max_parallel: int | None = None,
                       max_tasks: int | None = None) -> dict[str, Any]:
        submission = self.submit_goal(project_id, goal, use_model=use_model)
        run = self.run(project_id, max_parallel=max_parallel, max_tasks=max_tasks,
                       goal=goal)
        return {"submission": submission, "run": run,
                "status": self.project_status(project_id)}

    # ------------------------------------------------------------- approvals
    def approve(self, project_id: str, approval_id: str, approved: bool,
                decided_by: str, note: str = "") -> dict[str, Any]:
        return self.store.decide_approval(project_id, approval_id, approved,
                                          decided_by, note)

    def pending_approvals(self, project_id: str) -> list[dict[str, Any]]:
        return self.store.list_approvals(project_id, status="pending")

    # ----------------------------------------------------------- operations
    def pause(self, paused: bool = True, actor: str = "operator") -> dict[str, Any]:
        self.store.set_paused(paused, actor)
        return {"paused": self.store.is_paused()}

    def cancel_task(self, project_id: str, task_id: str, note: str = "") -> dict[str, Any]:
        return self.store.cancel_task(project_id, task_id, note)

    def export_project(self, project_id: str) -> dict[str, Any]:
        return {
            "memory": self.memory.export_project(project_id),
            "tasks": [redact_mapping(task) for task in self.store.list_tasks(project_id)],
            "approvals": [redact_mapping(item)
                          for item in self.store.list_approvals(project_id, limit=500)],
            "exported_at": time.time(),
        }

    def delete_project_data(self, project_id: str, actor: str) -> dict[str, Any]:
        """User-directed deletion of project memory; tasks and audit stay immutable."""
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("actor is required for destructive operations")
        deleted = self.memory.delete_project(project_id)
        self.memory.remember(f"Память проекта удалена по запросу {actor}",
                             kind="retention", project_id=project_id)
        return {"project_id": project_id, "deleted": deleted, "actor": actor}
