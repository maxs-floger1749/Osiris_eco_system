"""The unified OSIRIS Brain: one entry point for memory, planning, routing,
dispatch, verification, and approval.

``BrainCore`` owns the only store, memory, router, planner, agent registry,
verifier, and dispatcher in the ecosystem. Callers submit a goal, the Brain
plans it, queues dependency-aware tasks, executes them in parallel through
specialised agents, verifies every result, and blocks consequential actions
until a human approval record exists.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .agents import AgentRegistry, default_registry
from .catalog import Capability, Catalog
from .config import BrainConfig
from .dispatch import Dispatcher, RunReport
from .economics import project_budget
from .dialogue import Dialogue
from .companion import (CompanionDesk, CompanionProfile, HealthObservation,
                        companion_system_prompt, medical_boundary,
                        render_summary)
from .discovery import ProviderDiscovery
from .knowledge import Knowledge
from .notebook import Notebook
from .fitness import Session as TrainingSession, TrainingJournal
from .github import (GitHubClient, GitHubDenied, GitHubError, GitHubScope,
                      GitHubTransportError)
from .graph import TaskGraph
from .guard import build_system_prompt, redact_mapping, requires_approval
from .memory import BrainMemory
from .plan import Plan, Planner
from .report import (clarification_questions, deliverable, progress_report,
                     task_bundle)
from .proposals import ProposalDesk
from .research import ResearchDesk, render_analyst_brief
from .money import MoneyLedger, render_statement
from .ontology import Ontology
from .retention import Retention
from .sim_scenarios import ScenarioRunner
from .spec import SpecWorkshop
from .simulation_adapters import SimulationLab
from .router import ModelRouter
from .sandbox import CommandSandbox
from .science import Claim, ClaimLedger
from .resources import ResourceSnapshot, preflight, snapshot
from .vault import OPEN_ACTION, SEAL_ACTION, VaultClient, VaultError
from .workspace import (BRANCH_PREFIX, MAX_APPROVED_PATCH_BYTES, PUSH_TOKEN_ENV,
                        DomainWorkspace, WorkspaceError, branch_name)
from .store import ApprovalRequired, BrainStore, approval_scope
from .tools import ToolError, ToolRegistry, ToolSpec, verify_argv
from .ecosystem import (DomainDenied, EcosystemRegistry,
                        ProjectManifest, load_manifest)
from .entity_sync import EntitySync
from .sync import OutboxQueue, SyncStore
from .judge import SemanticJudge
from .verification import ResultVerifier


def _epoch(value: Any) -> float | None:
    """Parse a stored ISO timestamp into epoch seconds."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value).timestamp()
    except ValueError:
        return None


# Every approval the Brain opens on the agent's behalf carries this requester, so
# the gate can refuse to let the same identity approve it (separation of duties).
AGENT_REQUESTER = "agent"


def _repo_from_url(url: str) -> str:
    """owner/name from a https repository URL, without guessing."""
    rest = url.split("://", 1)[-1]
    host, _, path = rest.partition("/")
    path = path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    if not host or path.count("/") != 1:
        raise GitHubError(
            f"cannot derive owner/name from {url!r}; a delivery needs a manifest "
            "repository of the form https://host/owner/name")
    return path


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


def _stored_object(value: Any) -> dict[str, Any] | None:
    """Memory keeps artifacts as text; some rows are Python reprs, not JSON."""
    if isinstance(value, dict):
        return value
    if not isinstance(value, str):
        return None
    for parse in (json.loads, ast.literal_eval):
        try:
            parsed = parse(value)
        except (TypeError, ValueError, SyntaxError):
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


class BrainCore:
    """Единый мозг экосистемы OSIRIS."""

    def __init__(self, config: BrainConfig | None = None,
                 router: ModelRouter | None = None,
                 registry: AgentRegistry | None = None) -> None:
        self.config = config or BrainConfig.from_env()
        self.store = BrainStore(self.config.sqlite_path,
                                busy_timeout_ms=self.config.db_busy_timeout_ms)
        self.memory = BrainMemory(self.config.sqlite_path)
        self.memory.init()
        self.claims = ClaimLedger(self.config.sqlite_path)
        self.claims.init()
        self.research = ResearchDesk(self.claims, self.store)
        self.research.init()
        self.simlab = SimulationLab(self.store)
        self.scenarios = ScenarioRunner(self.store, self.simlab)
        self.proposals = ProposalDesk(self.store,
                                      allow_replication=self.config.allow_replication)
        self.proposals.init()
        self.spec = SpecWorkshop(self.store, self.memory, self.claims)
        self.dialogue = Dialogue(self.store, self.memory)
        self.notebook = Notebook(self.store)
        self.knowledge = Knowledge(self.store, self.notebook)
        self.spec.init()
        self.sync = SyncStore(self.config.sqlite_path,
                              crypto_key=self.config.sync_key)
        self.sync.init()
        self.entity_sync = EntitySync(self.store, self.memory, self.sync)
        self.ecosystem = EcosystemRegistry(self.config.sqlite_path)
        self.ecosystem.init()
        self.outbox = OutboxQueue(self.config.sqlite_path)
        self.outbox.init()
        self.journal = TrainingJournal(self.config.sqlite_path)
        self.journal.init()
        self.companion = CompanionDesk(self.config.sqlite_path, store=self.store)
        self.companion.init()
        self.retention = Retention(self.store, companion=self.companion)
        self.money = MoneyLedger(self.config.sqlite_path)
        self.money.init()
        self.ontology = Ontology(self.store)
        self.catalog = Catalog(self.config.sqlite_path)
        self.catalog.init()
        self.tools = ToolRegistry(self.config.sqlite_path)
        self.tools.init()
        self.github = GitHubClient(db_path=self.config.sqlite_path)
        self.router = router if router is not None else ModelRouter(self.config.providers)
        self.discovery = ProviderDiscovery(self.catalog, self.router)
        self.sandbox: CommandSandbox | None = None
        if self.config.sandbox_enabled:
            self.sandbox = CommandSandbox(
                self.config.sandbox_dir,
                allowlist=self.config.sandbox_allowlist,
                timeout_sec=self.config.sandbox_timeout_sec,
                max_output_bytes=self.config.sandbox_max_output_bytes,
            )
        self.registry = registry or default_registry(
            self.router, build_system_prompt(self.config.default_persona),
            sandbox=self.sandbox, domain_executor=self.run_domain_task,
        )
        self.graph = TaskGraph(self.store, self.memory)
        self.planner = Planner(self.registry, self.router,
                               max_tasks=self.config.max_plan_tasks,
                               max_goal_chars=self.config.max_goal_chars)
        judge = None
        if self.config.judge_enabled and self.router.adapter_names():
            judge = SemanticJudge(self.router,
                                  min_score=self.config.judge_min_score)
        self.verifier = ResultVerifier(judge=judge)
        self.dispatcher = Dispatcher(
            store=self.store,
            registry=self.registry,
            verifier=self.verifier,
            memory=self.memory,
            max_parallel=self.config.max_parallel,
            lease_seconds=self.config.lease_seconds,
            backoff_seconds=self.config.backoff_seconds,
            max_cost_per_project=self.config.max_cost_per_project,
            max_repairs=self.config.max_repairs,
            task_guard=self._domain_task_guard,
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
            "usage": self.store.usage_summary(project_id),
            "spec": {
                "requirements": self.memory.list_spec(project_id, kind="requirement"),
                "constraints": self.memory.list_spec(project_id, kind="constraint"),
                "rejected_options": self.memory.list_spec(
                    project_id, kind="rejected_option"),
            },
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
                    context: str = "", plan: Plan | None = None,
                    idempotency_key: str | None = None,
                    domain: str | None = None) -> dict[str, Any]:
        """Plan a goal and enqueue its tasks, creating approvals where required.

        Repeating the call with the same ``idempotency_key`` returns the original
        submission instead of creating a second set of tasks.
        """
        self.ensure_project(project_id)
        if not isinstance(goal, str) or not goal.strip():
            raise ValueError("goal must be non-empty text")
        goal = goal.strip()
        if len(goal) > self.config.max_goal_chars:
            raise ValueError("goal exceeds the configured size limit")
        if idempotency_key is not None:
            existing = self.store.tasks_by_idempotency(project_id, idempotency_key)
            if existing:
                return {
                    "project_id": project_id,
                    "goal": existing[0]["title"],
                    "plan": {"goal": goal, "summary": "idempotent replay",
                             "source": "idempotent", "notes": [], "tasks": []},
                    "task_ids": [task["task_id"] for task in existing],
                    "approval_ids": [task["approval_id"] for task in existing
                                     if task["approval_id"]],
                    "duplicate": True,
                }
        chosen = plan or self.planner.plan(goal, use_model=use_model, context=context)
        if domain is not None:
            domain = str(domain).strip().lower()
            self.ecosystem.get(domain)
            denials: list[str] = []
            for planned in chosen.tasks:
                decision = self.ecosystem.check_task(domain, planned.kind,
                                                     dict(planned.payload))
                denials.extend(decision.reasons)
            if denials:
                raise DomainDenied(f"{domain}: " + "; ".join(denials))

        # A plan reuses short ids (t1, t2, ...), and stored ids are globally
        # unique, so every submission gets its own ids.
        taken = self.store.all_task_ids()
        id_map: dict[str, str] = {}
        for planned in chosen.tasks:
            candidate = planned.task_id
            suffix = 2
            while candidate in taken:
                candidate = f"{planned.task_id}-{suffix}"
                suffix += 1
            taken.add(candidate)
            id_map[planned.task_id] = candidate

        specs: list[dict[str, Any]] = []
        approval_ids: list[str] = []
        for planned in chosen.tasks:
            approval_id = None
            if planned.approval_action:
                approval_id = f"ap-{hashlib.sha256((project_id + id_map[planned.task_id] + goal).encode()).hexdigest()[:12]}"
                details = approval_scope(planned.approval_action, planned.kind,
                                         planned.title, planned.payload)
                self.store.request_approval(
                    project_id, approval_id, planned.approval_action, details,
                    ttl_seconds=self.config.approval_ttl_seconds,
                    requested_by=AGENT_REQUESTER,
                )
                approval_ids.append(approval_id)
            specs.append({
                "task_id": id_map[planned.task_id],
                "kind": planned.kind,
                "title": planned.title,
                "depends_on": [id_map[dep] for dep in planned.depends_on],
                "priority": planned.priority,
                "payload": ({**dict(planned.payload), "domain": domain}
                            if domain else dict(planned.payload)),
                "approval_id": approval_id,
                "approval_action": planned.approval_action,
                "max_attempts": self.config.max_attempts,
                "idempotency_key": (f"{idempotency_key}:{id_map[planned.task_id]}"
                                    if idempotency_key else None),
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
            "duplicate": False,
        }

    def run(self, project_id: str, *, max_parallel: int | None = None,
            max_tasks: int | None = None, goal: str = "",
            kinds: Iterable[str] | None = None,
            max_seconds: float | None = None) -> dict[str, Any]:
        report: RunReport = self.dispatcher.run(
            project_id,
            max_parallel=max_parallel,
            max_tasks=self.config.max_tasks_per_run if max_tasks is None else max_tasks,
            goal=goal,
            kinds=kinds,
            max_seconds=max_seconds,
        )
        return report.to_dict()

    def submit_and_run(self, project_id: str, goal: str, *,
                       use_model: bool = True, max_parallel: int | None = None,
                       max_tasks: int | None = None,
                       domain: str | None = None) -> dict[str, Any]:
        submission = self.submit_goal(project_id, goal, use_model=use_model,
                                      domain=domain)
        run = self.run(project_id, max_parallel=max_parallel, max_tasks=max_tasks,
                       goal=goal)
        return {"submission": submission, "run": run,
                "status": self.project_status(project_id)}

    # ------------------------------------------------------------- approvals
    def approve(self, project_id: str, approval_id: str, approved: bool,
                decided_by: str, note: str = "") -> dict[str, Any]:
        return self.store.decide_approval(project_id, approval_id, approved,
                                          decided_by, note)

    def request_gated_action(self, project_id: str, action: str,
                             details: dict[str, Any] | None = None,
                             *, required_approvals: int = 1,
                             approval_id: str = "",
                             ttl_seconds: int = 86400,
                             requested_by: str = "") -> dict[str, Any]:
        """Open an approval for a consequential action, optionally k-of-n."""
        self.store.get_project(project_id)
        approval_id = approval_id or f"gate-{action}-{uuid.uuid4().hex[:8]}"
        scope = approval_scope(action, "gated_action", action, details or {})
        return self.store.request_approval(project_id, approval_id, action,
                                           details=scope,
                                           ttl_seconds=ttl_seconds,
                                           required_approvals=required_approvals,
                                           requested_by=requested_by)

    def approval_votes(self, project_id: str, approval_id: str) -> list[dict[str, Any]]:
        return self.store.approval_votes(project_id, approval_id)

    def pending_approvals(self, project_id: str) -> list[dict[str, Any]]:
        return self.store.list_approvals(project_id, status="pending")

    # ----------------------------------------------------------- operations
    def pause(self, paused: bool = True, actor: str = "operator") -> dict[str, Any]:
        self.store.set_paused(paused, actor)
        return {"paused": self.store.is_paused()}

    def cancel_task(self, project_id: str, task_id: str, note: str = "") -> dict[str, Any]:
        return self.store.cancel_task(project_id, task_id, note)

    # --------------------------------------------------------------- metrics
    def reset_providers(self, name: str | None = None) -> dict[str, Any]:
        """Clear provider cool-downs after an operator fixes the cause."""
        return self.router.reset_health(name)

    def metrics(self, project_id: str) -> dict[str, Any]:
        """Operational snapshot used by dashboards and health checks."""
        self.store.get_project(project_id)
        tasks = self.store.list_tasks(project_id)
        counts = self.store.task_counts(project_id)
        now = time.time()
        oldest_queued = None
        attempts_total = 0
        retried = 0
        for task in tasks or []:
            attempts_total += int(task.get("attempts") or 0)
            if int(task.get("attempts") or 0) > 1:
                retried += 1
            if task.get("status") == "queued":
                created = _epoch(task.get("created"))
                if created is not None:
                    age = now - created
                    oldest_queued = max(oldest_queued or 0.0, age)
        events = self.store.audit_events()
        return {
            "project_id": project_id,
            "tasks": counts,
            "total_tasks": len(tasks or []),
            "retried_tasks": retried,
            "attempts_total": attempts_total,
            "oldest_queued_sec": round(oldest_queued, 3) if oldest_queued else 0.0,
            "pending_approvals": len(self.store.list_approvals(project_id,
                                                              status="pending")),
            "memory": self.memory.stats(project_id),
            "usage": self.store.usage_summary(project_id),
            "paused": self.store.is_paused(),
            "audit_events": len(events),
            "audit_chain_valid": self.store.verify_audit_chain(),
            "provider_health": self.router.health_snapshot(),
            "providers": [spec.name for spec in self.config.providers],
            "sandbox_allowlist": (sorted(self.sandbox.allowlist)
                                  if self.sandbox is not None else []),
            "resources": self.resources().to_dict(),
            "generated_at": time.time(),
        }

    def resources(self, **probes: Any) -> ResourceSnapshot:
        """Resource snapshot for the database volume; probes are injectable."""
        return snapshot(self.config.sqlite_path, **probes)

    def preflight(self, **probes: Any) -> ResourceSnapshot:
        """Fail-closed resource check before a run starts new work."""
        current = self.resources(**probes)
        preflight(current)
        return current

    # ------------------------------------------------------------ project spec
    def add_spec(self, project_id: str, kind: str, title: str, detail: str = "") -> int:
        self.ensure_project(project_id)
        return self.memory.add_spec(project_id, kind, title, detail)

    def add_requirement(self, project_id: str, title: str, detail: str = "") -> int:
        self.ensure_project(project_id)
        return self.memory.add_requirement(project_id, title, detail)

    def add_constraint(self, project_id: str, title: str, detail: str = "") -> int:
        self.ensure_project(project_id)
        return self.memory.add_constraint(project_id, title, detail)

    def reject_option(self, project_id: str, option: str, reason: str = "") -> int:
        self.ensure_project(project_id)
        return self.memory.reject_option(project_id, option, reason)

    def add_milestone(self, project_id: str, title: str, detail: str = "") -> int:
        self.ensure_project(project_id)
        return self.memory.add_milestone(project_id, title, detail)

    def add_acceptance_criterion(self, project_id: str, title: str,
                                 detail: str = "") -> int:
        self.ensure_project(project_id)
        return self.memory.add_acceptance_criterion(project_id, title, detail)

    def ask_question(self, project_id: str, question: str, detail: str = "") -> int:
        self.ensure_project(project_id)
        return self.memory.ask_question(project_id, question, detail)

    def ask_human(self, project_id: str, question: str, *, because: str = "",
                  options: Sequence[Any] | None = None,
                  detail: str = "") -> dict[str, Any]:
        """Ask the human, optionally with candidate designs and their trade-offs."""
        self.ensure_project(project_id)
        return self.dialogue.ask(project_id, question, because=because,
                                 options=options, detail=detail)

    def answer_human(self, project_id: str, question_id: int, answer: str, *,
                     chosen: str | None = None,
                     reason: str = "") -> dict[str, Any]:
        """Record the answer; a chosen option becomes a decision plus rejections."""
        self.ensure_project(project_id)
        return self.dialogue.answer(project_id, question_id, answer,
                                    chosen=chosen, reason=reason)

    def knowledge_packs(self) -> list[dict[str, Any]]:
        return self.knowledge.packs()

    def knowledge_pack(self, name: str) -> dict[str, Any]:
        return self.knowledge.pack(name)

    def calculate_from_pack(self, project_id: str, pack: str,
                            values: Mapping[str, Any], *, title: str = "",
                            notebook_id: str | None = None) -> dict[str, Any]:
        """Fill a formula pack with the caller's values and save the notebook."""
        self.ensure_project(project_id)
        return self.knowledge.create_notebook(project_id, pack, values,
                                              title=title,
                                              notebook_id=notebook_id)

    def create_notebook(self, project_id: str, title: str,
                        steps: Sequence[Mapping[str, Any]],
                        notebook_id: str | None = None) -> dict[str, Any]:
        """Save a chain of unit-checked calculations as one re-runnable document."""
        self.ensure_project(project_id)
        return self.notebook.create(project_id, title, steps, notebook_id)

    def run_notebook(self, project_id: str, notebook_id: str) -> dict[str, Any]:
        self.ensure_project(project_id)
        return self.notebook.run(project_id, notebook_id)

    def notebook_markdown(self, project_id: str, notebook_id: str) -> str:
        self.ensure_project(project_id)
        return self.notebook.markdown(project_id, notebook_id)

    def list_notebooks(self, project_id: str) -> list[dict[str, Any]]:
        self.ensure_project(project_id)
        return self.notebook.list(project_id)

    def compare_models(self, project_id: str, candidates: Sequence[Mapping[str, Any]],
                       criteria: Sequence[Mapping[str, Any]], *,
                       record: bool = False) -> dict[str, Any]:
        """Rank candidates on measured metrics; record the choice only on request."""
        self.ensure_project(project_id)
        run = self.simlab.run(project_id, "compare", {
            "candidates": [dict(item) for item in candidates],
            "criteria": [dict(item) for item in criteria]})
        outputs = run["outputs"]
        winner = outputs["winner"]
        losers = [item["name"] for item in outputs["ranking"]
                  if item["name"] != winner]
        decision_id = None
        if record:
            decision_id = self.memory.record_decision(
                f"Выбор модели: {winner}", project_id=project_id,
                reason=f"веса: {outputs['rule']['criteria']}",
                alternatives=", ".join(losers),
                rationale=f"score {outputs['ranking'][0]['score']} против "
                          f"следующего с отрывом {outputs['margin']}")
            self.store.log_event(project_id, "model_choice_recorded", {
                "winner": winner, "decision_id": decision_id,
                "run_id": run["run_id"]})
        return {"run": run, "winner": winner, "ranking": outputs["ranking"],
                "margin": outputs["margin"], "tied": outputs["tied"],
                "decision_id": decision_id,
                "note": "сравнение ранжирует записанные метрики; оно не доказывает,"
                        " что победитель хорош"}

    def dialogue_threads(self, project_id: str) -> dict[str, Any]:
        return self.dialogue.threads(project_id)

    def answer_question(self, project_id: str, record_id: int,
                        answer: str = "") -> dict[str, Any]:
        if answer:
            self.memory.remember(answer, kind="answer", project_id=project_id)
        return self.memory.set_spec_status(project_id, record_id, "answered")

    def record_decision(self, project_id: str, decision: str, reason: str = "",
                        alternatives: str = "", rationale: str = "",
                        supersedes: int | None = None) -> int:
        self.ensure_project(project_id)
        return self.memory.record_decision(
            decision, project_id=project_id, reason=reason,
            alternatives=alternatives, rationale=rationale,
            supersedes=supersedes)

    def submit_task_graph(self, nodes: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """Queue one graph across projects; cross-project deps use `project:task`."""
        submitted = self.graph.submit(nodes)
        for project_id in submitted["projects"]:
            self.store.log_event(project_id, "task_graph_submitted", {
                "graph_id": submitted["graph_id"],
                "projects": submitted["projects"],
                "nodes": submitted["nodes"],
            })
        return submitted

    def task_graph(self, projects: Sequence[str] | None = None) -> dict[str, Any]:
        """Every task and dependency edge across the chosen projects."""
        return self.graph.snapshot(projects)

    def run_graph(self, projects: Sequence[str], *,
                  max_rounds: int = 8) -> dict[str, Any]:
        """Drive several projects until their queued work is terminal.

        Cross-project dependencies mean one pass is not enough: a project whose
        task waits on another project must be revisited after that project runs.
        The loop stops as soon as no project makes progress, so a stuck graph
        cannot spin forever.
        """
        project_ids = list(projects)
        if not project_ids:
            raise ValueError("at least one project is required")
        if not 1 <= int(max_rounds) <= 32:
            raise ValueError("max_rounds must be between 1 and 32")
        for project_id in project_ids:
            self.store.get_project(project_id)
        rounds = 0
        reports: list[dict[str, Any]] = []
        while rounds < int(max_rounds):
            rounds += 1
            progress = False
            for project_id in project_ids:
                report = self.run(project_id)
                reports.append({"round": rounds, "project_id": project_id,
                                "completed": report.get("completed", 0),
                                "failed": report.get("failed", 0),
                                "blocked": report.get("blocked", 0)})
                if report.get("completed") or report.get("failed") or report.get("blocked"):
                    progress = True
            snapshot = self.graph.snapshot(project_ids)
            if snapshot["counts"].get("queued", 0) == 0:
                break
            if not progress:
                break
        snapshot = self.graph.snapshot(project_ids)
        return {"rounds": rounds, "projects": project_ids, "runs": reports,
                "graph": snapshot,
                "complete": snapshot["counts"].get("queued", 0) == 0,
                "counts": snapshot["counts"]}

    def shared_decisions(self, projects: Sequence[str],
                         limit: int = 50) -> dict[str, Any]:
        """One decision log spanning several projects."""
        return self.graph.shared_decisions(projects, limit=limit)

    def set_context(self, project_id: str, key: str, value: str) -> dict[str, Any]:
        """Remember one durable project fact for later tasks."""
        self.store.get_project(project_id)
        return self.store.set_context(project_id, key, value)

    def get_context(self, project_id: str) -> dict[str, Any]:
        return self.store.get_context(project_id)

    def delete_context(self, project_id: str, key: str) -> dict[str, Any]:
        self.store.get_project(project_id)
        return {"project_id": project_id, "key": key,
                "deleted": self.store.delete_context(project_id, key)}

    def decisions(self, project_id: str, limit: int = 50,
                  include_superseded: bool = True) -> dict[str, Any]:
        """The decision log, newest first, with the standing subset called out."""
        self.store.get_project(project_id)
        items = self.memory.list_decisions(project_id, limit=limit,
                                           include_superseded=include_superseded)
        return {
            "project_id": project_id,
            "items": items,
            "count": len(items),
            "standing": sum(1 for item in items if item.get("status") == "active"),
        }

    def deliverable(self, project_id: str, *, save: bool = False) -> dict[str, Any]:
        """The whole project state as one document a human can review and cite."""
        document = deliverable(self.progress_report(project_id))
        if not save:
            return {**document, "saved": False, "artifact_id": None}
        artifact_id = self.memory.remember(
            document["markdown"], kind="artifact", project_id=project_id)
        self.store.log_event(project_id, "deliverable_saved", {
            "sha256": document["sha256"], "artifact_id": artifact_id,
            "status": document["status"]})
        return {**document, "saved": True, "artifact_id": artifact_id}

    def progress_report(self, project_id: str) -> dict[str, Any]:
        self.store.get_project(project_id)
        return progress_report(self.store, self.memory, project_id,
                               research=self.research, simlab=self.simlab,
                               proposals=self.proposals,
                               scenarios=self.scenario_runs)

    def clarify(self, project_id: str) -> dict[str, Any]:
        self.store.get_project(project_id)
        return {"project_id": project_id,
                "questions": clarification_questions(self.store, self.memory,
                                                     project_id)}

    def log_training(self, project_id: str, athlete: str, day: str, kind: str,
                     duration_min: float, *, distance_km: float | None = None,
                     load: float | None = None, notes: str = "") -> int:
        from datetime import date as _date

        self._require_fitness(project_id)
        return self.journal.log(TrainingSession(
            athlete=athlete, day=_date.fromisoformat(day), kind=kind,
            duration_min=duration_min, distance_km=distance_km, load=load,
            notes=notes))

    def training_chart(self, project_id: str, athlete: str, *,
                       metric: str = "load", weeks: int = 8) -> str:
        self._require_fitness(project_id)
        return self.journal.chart(athlete, metric=metric, weeks=weeks)

    def delete_training(self, project_id: str, athlete: str, *,
                        confirm: bool = False) -> dict[str, Any]:
        """Erasure stays possible without consent: consent governs reading."""
        self.store.get_project(project_id)
        removed = self.journal.delete_athlete(athlete, confirm=confirm)
        if confirm:
            self.store.log_event(project_id, "training_deleted",
                                 {"athlete": athlete,
                                  "deleted": removed.get("deleted")})
        return removed

    def training_summary(self, project_id: str, athlete: str, *,
                         weeks: int = 8) -> dict[str, Any]:
        self._require_fitness(project_id)
        return {
            "project_id": project_id,
            "athlete": athlete,
            "opt_in": "fitness_reading",
            "weekly": self.journal.weekly(athlete, weeks=weeks),
            "personal_bests": self.journal.personal_bests(athlete),
            "load": self.journal.load_summary(athlete),
            "trend": self.journal.trend(athlete, "load", weeks=weeks),
        }

    def _require_fitness(self, project_id: str) -> None:
        self.store.get_project(project_id)
        self.companion.require(project_id, "fitness_reading")

    # ----------------------------------------------------------- capabilities
    def register_capability(self, capability: Capability) -> dict[str, Any]:
        return self.catalog.register(capability)

    def capabilities(self, kind: str | None = None,
                     status: str | None = None) -> list[dict[str, Any]]:
        return self.catalog.list(kind=kind, status=status)

    def discover_capabilities(self, index_path: Path | str) -> dict[str, Any]:
        return self.catalog.discover(index_path)

    def provider_models(self, provider: str) -> dict[str, Any]:
        """Ask a configured provider which models it serves, without registering."""
        return self.discovery.list_models(provider)

    def discover_provider_models(self, provider: str, *, license_name: str,
                                 price_model: str = "unknown",
                                 monthly_cost_usd: float = 0.0,
                                 quota_note: str = "") -> dict[str, Any]:
        return self.discovery.discover(provider, license_name=license_name,
                                       price_model=price_model,
                                       monthly_cost_usd=monthly_cost_usd,
                                       quota_note=quota_note)

    def refresh_catalogue(self, *, license_name: str = "unknown",
                          providers: list[str] | None = None,
                          price_model: str = "unknown",
                          monthly_cost_usd: float = 0.0,
                          quota_note: str = "") -> dict[str, Any]:
        """One recurring discovery pass; activation still needs a human."""
        return self.discovery.refresh(
            license_name=license_name, providers=providers,
            price_model=price_model, monthly_cost_usd=monthly_cost_usd,
            quota_note=quota_note)

    # --- EVA, the companion persona -------------------------------------
    def eva_profile(self, project_id: str) -> dict[str, Any]:
        self.store.get_project(project_id)
        return self.companion.profile(project_id)

    def configure_eva(self, project_id: str, **changes: Any) -> dict[str, Any]:
        """Set the companion profile; the AI disclosure cannot be turned off."""
        self.store.get_project(project_id)
        current = self.companion.profile(project_id)
        # An omitted flag means "keep what is there", not "reset to default".
        changes = {key: value for key, value in changes.items()
                   if value is not None}
        profile = CompanionProfile(
            name=changes.get("name") or current["name"],
            language=changes.get("language") or current["language"],
            voice=changes.get("voice", current["voice"]) or "",
            warmth=float(changes.get("warmth", current["warmth"])),
            initiative=float(changes.get("initiative", current["initiative"])),
            memory_preference=(changes.get("memory_preference")
                               or current["memory_preference"]),
            ai_disclosure=bool(changes.get("ai_disclosure",
                                           current["ai_disclosure"])),
        )
        saved = self.companion.set_profile(project_id, profile)
        self.store.log_event(project_id, "eva_profile_configured",
                             {"name": saved["name"],
                              "memory_preference": saved["memory_preference"]})
        return saved

    def eva_consent(self, project_id: str, purpose: str | None = None,
                    *, grant: bool = False, revoke: bool = False,
                    scope: str = "") -> dict[str, Any]:
        """Grant or revoke one purpose; listing needs no reason."""
        self.store.get_project(project_id)
        if not purpose:
            return {"project_id": project_id, "grants": self.companion.grants(project_id)}
        if grant and revoke:
            raise ValueError("one call cannot both grant and revoke")
        if grant:
            return self.companion.grant(project_id, purpose, scope=scope)
        if revoke:
            return self.companion.revoke(project_id, purpose)
        return self.companion.consent(project_id, purpose)

    def record_health_observation(self, project_id: str,
                                  observation: Any) -> dict[str, Any]:
        """Store one observation with its unit, time, quality and provenance."""
        self.store.get_project(project_id)
        if not isinstance(observation, HealthObservation):
            if not isinstance(observation, dict):
                raise ValueError("observation must be an object or a mapping")
            observation = HealthObservation(
                kind=str(observation.get("kind") or ""),
                value=observation.get("value"),
                unit=str(observation.get("unit") or ""),
                measured_at=observation.get("measured_at"),
                source=str(observation.get("source") or "device"),
                quality=str(observation.get("quality") or ""),
                note=str(observation.get("note") or ""))
        return self.companion.record_observation(project_id, observation)

    # ------------------------------------------------------------- ontology
    def _require_ontology_write(self, project_id: str) -> None:
        self.store.get_project(project_id)
        self.companion.require(project_id, "ontology_write")

    def ontology_define_object_type(self, project_id: str, type_name: str,
                                    properties: dict[str, Any], *,
                                    description: str = "") -> dict[str, Any]:
        self._require_ontology_write(project_id)
        return self.ontology.define_object_type(project_id, type_name,
                                                properties,
                                                description=description)

    def ontology_define_link_type(self, project_id: str, link_name: str,
                                  from_type: str, to_type: str, *,
                                  description: str = "") -> dict[str, Any]:
        self._require_ontology_write(project_id)
        return self.ontology.define_link_type(project_id, link_name, from_type,
                                              to_type, description=description)

    def ontology_define_action(self, project_id: str, action_name: str,
                               target_type: str, *, description: str = "",
                               requires_approval: bool = True,
                               required_purpose: str = "ontology_write"
                               ) -> dict[str, Any]:
        self._require_ontology_write(project_id)
        self.companion.require(project_id, required_purpose)
        return self.ontology.define_action(
            project_id, action_name, target_type, description=description,
            requires_approval=requires_approval,
            required_purpose=required_purpose)

    def ontology_object_types(self, project_id: str) -> list[dict[str, Any]]:
        return self.ontology.object_types(project_id)

    def ontology_link_types(self, project_id: str) -> list[dict[str, Any]]:
        return self.ontology.link_types(project_id)

    def ontology_actions(self, project_id: str) -> list[dict[str, Any]]:
        return self.ontology.actions(project_id)

    def ontology_put_object(self, project_id: str, type_name: str,
                            business_key: str, properties: dict[str, Any], *,
                            markings: Sequence[str] = (), source_id: str = "",
                            merge: bool = False) -> dict[str, Any]:
        self._require_ontology_write(project_id)
        return self.ontology.upsert_object(project_id, type_name, business_key,
                                           properties, markings=markings,
                                           source_id=source_id, merge=merge)

    def ontology_objects(self, project_id: str, type_name: str | None = None,
                         *, limit: int = 200) -> dict[str, Any]:
        return self.ontology.objects(project_id, type_name, limit=limit)

    def ontology_object(self, project_id: str, object_id: str) -> dict[str, Any]:
        return self.ontology.object(project_id, object_id)

    def ontology_search(self, project_id: str, text: str, *,
                        type_name: str | None = None,
                        limit: int = 50) -> dict[str, Any]:
        return self.ontology.search(project_id, text, type_name=type_name,
                                    limit=limit)

    def ontology_delete_object(self, project_id: str, object_id: str, *,
                               confirm: bool = False) -> dict[str, Any]:
        self._require_ontology_write(project_id)
        return self.ontology.delete_object(project_id, object_id,
                                           confirm=confirm)

    def ontology_link_objects(self, project_id: str, link_name: str,
                              from_object: str, to_object: str) -> dict[str, Any]:
        self._require_ontology_write(project_id)
        return self.ontology.link_objects(project_id, link_name, from_object,
                                          to_object)

    def ontology_links(self, project_id: str,
                       object_id: str | None = None) -> list[dict[str, Any]]:
        return self.ontology.links(project_id, object_id)

    def ontology_traverse(self, project_id: str, object_id: str, *,
                          link_name: str | None = None,
                          depth: int = 1) -> dict[str, Any]:
        return self.ontology.traverse(project_id, object_id,
                                      link_name=link_name, depth=depth)

    def ontology_apply_action(self, project_id: str, action_name: str,
                              object_id: str, patch: dict[str, Any], *,
                              approval_id: str | None = None,
                              requested_by: str = "") -> dict[str, Any]:
        definition = {item["action_name"]: item for item in
                      self.ontology.actions(project_id)}.get(action_name)
        if definition is None:
            raise ValueError(f"action {action_name!r} is not defined")
        self.store.get_project(project_id)
        self.companion.require(project_id, definition["required_purpose"])
        return self.ontology.apply_action(project_id, action_name, object_id,
                                          patch, approval_id=approval_id,
                                          requested_by=requested_by)

    def ontology_register_source(self, project_id: str, source_id: str,
                                 kind: str, *, description: str = ""
                                 ) -> dict[str, Any]:
        self._require_ontology_write(project_id)
        return self.ontology.register_source(project_id, source_id, kind,
                                             description=description)

    def ontology_lineage(self, project_id: str) -> dict[str, Any]:
        return self.ontology.lineage(project_id)

    def ontology_grant_marking(self, project_id: str,
                               marking: str) -> dict[str, Any]:
        self._require_ontology_write(project_id)
        return self.ontology.grant_marking(project_id, marking)

    def ontology_revoke_marking(self, project_id: str,
                                marking: str) -> dict[str, Any]:
        self._require_ontology_write(project_id)
        return self.ontology.revoke_marking(project_id, marking)

    def ontology_markings(self, project_id: str) -> list[str]:
        return self.ontology.markings(project_id)

    def ontology_define_function(self, project_id: str, function_name: str,
                                 target_type: str,
                                 expression: dict[str, Any], *,
                                 description: str = "") -> dict[str, Any]:
        """Declare a computed property; the expression is data, not code."""
        self._require_ontology_write(project_id)
        return self.ontology.define_function(project_id, function_name,
                                             target_type, expression,
                                             description=description)

    def ontology_functions(self, project_id: str) -> list[dict[str, Any]]:
        return self.ontology.functions(project_id)

    def ontology_delete_function(self, project_id: str,
                                 function_name: str) -> dict[str, Any]:
        self._require_ontology_write(project_id)
        return self.ontology.delete_function(project_id, function_name)

    def ontology_compute(self, project_id: str, function_name: str,
                         object_id: str) -> dict[str, Any]:
        return self.ontology.compute(project_id, function_name, object_id)

    def ontology_summary(self, project_id: str) -> dict[str, Any]:
        return self.ontology.summary(project_id)

    def budget(self, project_id: str, budget: float | None = None, *,
               currency: str = "RUB") -> dict[str, Any]:
        """Budget against what was booked, with metered spend kept apart."""
        self.store.get_project(project_id)
        return project_budget(self.store, project_id, budget=budget,
                              ledger=self.money, currency=currency)

    def record_money(self, project_id: str, kind: str, amount: Any, *,
                     currency: str = "RUB", note: str = "",
                     occurred: str = "") -> dict[str, Any]:
        """Book revenue, an expense or an infrastructure cost; no money moves."""
        self.store.get_project(project_id)
        entry = self.money.record(project_id, kind, amount, currency=currency,
                                  note=note, occurred=occurred)
        self.store.log_event(project_id, "money_recorded",
                             {"kind": entry["kind"], "currency": entry["currency"],
                              "amount": entry["amount"]})
        return entry

    def money_statement(self, project_id: str, *, since: str = "") -> dict[str, Any]:
        self.store.get_project(project_id)
        statement = self.money.statement(project_id, since=since)
        usage = self.store.usage_summary(project_id)
        statement["measured_model_spend"] = {
            "requests": usage["requests"], "tokens": usage["tokens"],
            "cost": round(usage["cost"], 6),
            "basis": "metered by the router, not entered by hand"}
        statement["text"] = render_statement(statement)
        return statement

    def delete_money_entries(self, project_id: str, *,
                             confirm: bool = False) -> dict[str, Any]:
        self.store.get_project(project_id)
        return self.money.delete_project_entries(project_id, confirm=confirm)

    def retention_plan(self, project_id: str, days: int = 365) -> dict[str, Any]:
        """Show what may age out and what may never age out."""
        return self.retention.plan(project_id, days)

    def retention_apply(self, project_id: str, days: int = 365, *,
                        confirm: bool = False,
                        archive_dir: str | None = None) -> dict[str, Any]:
        self.store.get_project(project_id)
        return self.retention.apply(project_id, days, confirm=confirm,
                                    archive_dir=archive_dir)

    def retention_policies(self) -> dict[str, Any]:
        return self.retention.policies()

    def import_health_samples(self, project_id: str, samples: Any, *,
                              dry_run: bool = False) -> dict[str, Any]:
        """Import a read-only wearable export; all-or-nothing, deduplicated."""
        self.store.get_project(project_id)
        return self.companion.import_samples(project_id, samples,
                                             dry_run=dry_run)

    def health_timeline(self, project_id: str, kind: str | None = None,
                        limit: int = 100) -> dict[str, Any]:
        self.store.get_project(project_id)
        return {"project_id": project_id, "kinds": self.companion.kinds(project_id),
                "observations": self.companion.timeline(project_id, kind=kind,
                                                       limit=limit)}

    def health_summary(self, project_id: str, kind: str) -> dict[str, Any]:
        self.store.get_project(project_id)
        summary = self.companion.summary(project_id, kind)
        summary["text"] = render_summary(summary)
        return summary

    def ask_eva(self, project_id: str, question: str) -> dict[str, Any]:
        """Answer as EVA, refusing clinical advice before a model is called."""
        self.store.get_project(project_id)
        medical_boundary(question)
        profile = self.companion.profile(project_id)
        return {"project_id": project_id, "question": question,
                "persona": companion_system_prompt(CompanionProfile(
                    name=profile["name"], language=profile["language"],
                    voice=profile["voice"], warmth=profile["warmth"],
                    initiative=profile["initiative"],
                    memory_preference=profile["memory_preference"])),
                "answer": "", "model_called": False,
                "note": "ответ формулируется диалогом Brain; клинические вопросы "
                        "отклоняются до обращения к модели"}

    def eva_export(self, project_id: str) -> dict[str, Any]:
        self.store.get_project(project_id)
        return self.companion.export(project_id)

    def eva_delete(self, project_id: str, *, confirm: bool = False) -> dict[str, Any]:
        self.store.get_project(project_id)
        return self.companion.delete(project_id, confirm=confirm)

    def eva_audit(self, project_id: str, limit: int = 100) -> list[dict[str, Any]]:
        self.store.get_project(project_id)
        return self.companion.audit(project_id, limit=limit)

    def sync_model_reliability(self, provider: str | None = None) -> dict[str, Any]:
        """Score discovered model entries from the router's own record."""
        return self.discovery.sync_reliability(provider)

    def assess_capability(self, name: str) -> dict[str, Any]:
        return self.catalog.assess(name)

    def request_capability_trial(self, project_id: str, name: str, *,
                                 approval_id: str = "") -> dict[str, Any]:
        """Ask the Approval Gate for permission to run a sandboxed trial."""
        capability = self.catalog.get(name)
        if not capability["entrypoint"]:
            raise ValueError(f"capability {name!r} has no entrypoint to trial")
        approval_id = approval_id or f"trial-{name}-{uuid.uuid4().hex[:8]}"
        scope = approval_scope("capability_trial", capability["kind"],
                               f"trial {name}",
                               {"capability": name,
                                "argv": list(capability["entrypoint"])})
        return self.store.request_approval(project_id, approval_id,
                                           scope["action"], details=scope,
                                           requested_by=AGENT_REQUESTER)

    def run_capability_trial(self, project_id: str,
                             approval_id: str) -> dict[str, Any]:
        """Execute an approved trial inside the sandbox and record evidence."""
        approval = self.store.get_approval(project_id, approval_id)
        if approval["status"] != "approved":
            raise ApprovalRequired(f"approval is {approval['status']}, not approved")
        scope = json.loads(approval["details_json"] or "{}")
        payload = scope.get("payload") or {}
        name = str(payload.get("capability") or "")
        argv = list(payload.get("argv") or [])
        capability = self.catalog.get(name)
        if argv != list(capability["entrypoint"]):
            raise ApprovalRequired("approval does not cover this argv")
        if self.sandbox is None:
            raise ValueError("sandbox is disabled; a trial cannot run")
        self.store.consume_approval(project_id, approval_id, scope)
        result = self.sandbox.run(argv)
        evidence = self.catalog.record_trial(name, result.to_dict())
        return {"capability": name, "approval_id": approval_id,
                "sandbox": result.to_dict(), "catalog": evidence}

    def approve_capability(self, name: str, *, note: str = "") -> dict[str, Any]:
        return self.catalog.set_status(name, "approved", note=note)

    # ----------------------------------------------------------- tool registry
    def register_tool(self, spec: ToolSpec) -> dict[str, Any]:
        """Declare an executable tool with an explicit permission scope."""
        record = self.tools.register(spec)
        self.store.log_event(None, "tool_registered",
                             {"tool": record["name"],
                              "actions": list(record["actions"]),
                              "projects": list(record["projects"])})
        return record

    def tools_list(self) -> list[dict[str, Any]]:
        return self.tools.list()

    def delete_tool(self, name: str) -> None:
        self.tools.delete(name)
        self.store.log_event(None, "tool_removed", {"tool": name})

    def request_tool_run(self, project_id: str, name: str, *,
                         action: str = "run",
                         values: dict[str, str] | None = None,
                         approval_id: str = "") -> dict[str, Any]:
        """Authorise a tool call and either request or consume an approval.

        The approval scope is bound to the exact argv that will execute, so an
        approval for one call can never authorise a different one.
        """
        self.store.get_project(project_id)
        tool = self.tools.authorize(name, project_id, action)
        argv = self.tools.build_argv(tool, action, values or {})
        approval_id = approval_id or f"tool-{name}-{uuid.uuid4().hex[:8]}"
        scope = approval_scope("tool_run", "tool", f"{name} {action}",
                               {"tool": name, "action": action, "argv": argv})
        if tool.requires_approval:
            record = self.store.request_approval(project_id, approval_id,
                                                 scope["action"], details=scope,
                                                 requested_by=AGENT_REQUESTER)
            return {**record, "details": scope}
        return {"approval_id": "", "status": "not_required", "action": scope["action"],
                "details": scope, "argv": argv, "tool": name}

    def run_tool(self, project_id: str, approval_id: str) -> dict[str, Any]:
        """Execute an approved tool call inside the sandbox."""
        approval = self.store.get_approval(project_id, approval_id)
        if approval["status"] != "approved":
            raise ApprovalRequired(f"approval is {approval['status']}, not approved")
        scope = json.loads(approval["details_json"] or "{}")
        payload = scope.get("payload") or {}
        name = str(payload.get("tool") or "")
        argv = [str(part) for part in payload.get("argv") or []]
        tool = self.tools.authorize(name, project_id,
                                    str(payload.get("action") or "run"))
        try:
            verify_argv(tool, argv)
        except ToolError as exc:
            raise ApprovalRequired(f"approval does not cover this argv: {exc}") from exc
        if self.sandbox is None:
            raise ValueError("sandbox is disabled; a tool cannot run")
        self.store.consume_approval(project_id, approval_id, scope)
        result = self.sandbox.run(argv)
        self.store.log_event(project_id, "tool_run", {
            "tool": name, "argv": argv, "ok": result.ok,
            "exit_code": result.exit_code, "timed_out": result.timed_out})
        return {"tool": name, "approval_id": approval_id,
                "argv": argv, "sandbox": result.to_dict()}

    # ------------------------------------------------------------ github access
    def grant_github(self, project_id: str, repos: Sequence[str],
                     *, write: bool = False) -> dict[str, Any]:
        """Give one project a repository scope; write access stays opt-in."""
        self.store.get_project(project_id)
        granted = self.github.grant(project_id, GitHubScope(tuple(repos),
                                                           write=bool(write)))
        self.store.log_event(project_id, "github_scope_granted", granted)
        return granted

    def revoke_github(self, project_id: str) -> dict[str, Any]:
        self.store.get_project(project_id)
        revoked = self.github.revoke(project_id)
        self.store.log_event(project_id, "github_scope_revoked",
                             {"project_id": project_id, "revoked": revoked})
        return {"project_id": project_id, "revoked": revoked}

    def request_github(self, project_id: str, operation: str, repo: str,
                       params: dict[str, Any] | None = None,
                       approval_id: str = "") -> dict[str, Any]:
        """Authorise a GitHub call; a write always needs an approval first."""
        self.store.get_project(project_id)
        spec = self.github.authorize(project_id, operation, repo)
        cleaned = dict(params or {})
        _spec, path, payload = self.github.build_request(operation, {**cleaned,
                                                                     "repo": repo})
        scope = approval_scope("github_call", "github", f"{operation} {repo}",
                               {"operation": operation, "repo": repo,
                                "params": cleaned, "path": path,
                                "payload": payload, "write": spec.write})
        if not spec.write:
            return {"approval_id": "", "status": "not_required",
                    "action": scope["action"], "details": scope,
                    "operation": operation, "repo": repo}
        approval_id = approval_id or f"gh-{operation}-{uuid.uuid4().hex[:8]}"
        record = self.store.request_approval(project_id, approval_id,
                                             scope["action"], details=scope,
                                             requested_by=AGENT_REQUESTER)
        return {**record, "details": scope}

    def run_github(self, project_id: str, approval_id: str,
                   *, operation: str = "", repo: str = "",
                   params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Perform an approved write, or an in-scope read that needs no approval."""
        self.store.get_project(project_id)
        if not approval_id:
            if not operation:
                raise GitHubError("operation is required for a read")
            result = self.github.call(project_id, operation, repo, params or {})
            self._audit_github(project_id, result)
            return result
        approval = self.store.get_approval(project_id, approval_id)
        if approval["status"] != "approved":
            raise ApprovalRequired(f"approval is {approval['status']}, not approved")
        scope = json.loads(approval["details_json"] or "{}")
        payload = scope.get("payload") or {}
        operation = str(payload.get("operation") or "")
        repo = str(payload.get("repo") or "")
        params = dict(payload.get("params") or {})
        if not (scope.get("payload") or {}).get("write"):
            raise ApprovalRequired("approval does not cover a GitHub write")
        self.github.authorize(project_id, operation, repo)
        self.store.consume_approval(project_id, approval_id, scope)
        result = self.github.call(project_id, operation, repo, params)
        result["approval_id"] = approval_id
        self._audit_github(project_id, result)
        return result

    def _audit_github(self, project_id: str, result: dict[str, Any]) -> None:
        self.store.log_event(project_id, "github_call", {
            "operation": result.get("operation"),
            "repo": result.get("repo"),
            "method": result.get("method"),
            "path": result.get("path"),
            "status": result.get("status"),
            "ok": result.get("ok"),
        })

    def add_claim(self, project_id: str, text: str, kind: str = "fact", *,
                  source_url: str = "", source_date: str = "", method: str = "",
                  inputs: Sequence[str] = (), confidence: float = 0.0) -> int:
        self.ensure_project(project_id)
        return self.claims.add(project_id, Claim(
            text=text, kind=kind, source_url=source_url, source_date=source_date,
            method=method, inputs=tuple(inputs), confidence=confidence))

    def research_source(self, project_id: str, url: str, **kwargs: Any) -> dict[str, Any]:
        """Keep a source's text so a later quote can be checked against it."""
        self.store.get_project(project_id)
        return self.research.add_source(project_id, url, **kwargs)

    def research_sources(self, project_id: str) -> list[dict[str, Any]]:
        self.store.get_project(project_id)
        return self.research.sources(project_id)

    def create_research_brief(self, project_id: str, question: str) -> dict[str, Any]:
        self.store.get_project(project_id)
        return self.research.create_brief(project_id, question)

    def research_briefs(self, project_id: str) -> list[dict[str, Any]]:
        self.store.get_project(project_id)
        return self.research.briefs(project_id)

    def add_research_finding(self, project_id: str, brief_id: str, statement: str,
                             **kwargs: Any) -> dict[str, Any]:
        self.store.get_project(project_id)
        return self.research.add_finding(project_id, brief_id, statement, **kwargs)

    def research_brief(self, project_id: str, brief_id: str) -> dict[str, Any]:
        self.store.get_project(project_id)
        return self.research.brief(project_id, brief_id)

    def research_report(self, project_id: str, brief_id: str) -> str:
        self.store.get_project(project_id)
        return self.research.report(project_id, brief_id)

    def analyst_brief(self, project_id: str, brief_id: str, *,
                      stale_days: int = 90) -> dict[str, Any]:
        """The brief as an analyst reads it: bottom line, doubt, next collection."""
        self.store.get_project(project_id)
        brief = self.research.analyst_brief(project_id, brief_id,
                                            stale_days=stale_days)
        brief["text"] = render_analyst_brief(brief)
        return brief

    def draft_spec(self, project_id: str, goal: str) -> dict[str, Any]:
        """Read a goal into an editable specification draft."""
        return self.spec.draft(project_id, goal)

    def edit_spec_draft(self, project_id: str, draft_id: str, **changes: Any) -> dict[str, Any]:
        return self.spec.edit(project_id, draft_id, **changes)

    def apply_spec(self, project_id: str, draft_id: str) -> dict[str, Any]:
        return self.spec.apply(project_id, draft_id)

    def get_spec_draft(self, project_id: str, draft_id: str) -> dict[str, Any]:
        return self.spec.get(project_id, draft_id)

    def spec_drafts(self, project_id: str,
                    status: str | None = None) -> list[dict[str, Any]]:
        return self.spec.list(project_id, status=status)

    def satisfy_criterion(self, project_id: str, criterion_id: int, *,
                          evidence: dict[str, Any], met: bool = True,
                          note: str = "") -> dict[str, Any]:
        return self.spec.satisfy(project_id, criterion_id, evidence=evidence,
                                 met=met, note=note)

    def spec_coverage(self, project_id: str) -> dict[str, Any]:
        return self.spec.coverage(project_id)

    def spec_report(self, project_id: str) -> str:
        return self.spec.report(project_id)

    def propose_change(self, project_id: str, kind: str, title: str,
                       rationale: str, files: Sequence[str], *,
                       change_summary: str = "", requested_by: str) -> dict[str, Any]:
        """Open a self-modification or replication proposal in review."""
        return self.proposals.propose(project_id, kind, title, rationale, files,
                                      change_summary=change_summary,
                                      requested_by=requested_by)

    def simulate_proposal(self, project_id: str, proposal_id: str,
                          scenario_run_id: str) -> dict[str, Any]:
        return self.proposals.attach_simulation(project_id, proposal_id,
                                               scenario_run_id)

    def accept_proposal(self, project_id: str, proposal_id: str, *,
                        accepted_by: str) -> dict[str, Any]:
        return self.proposals.accept(project_id, proposal_id, accepted_by=accepted_by)

    def reject_proposal(self, project_id: str, proposal_id: str, *,
                        rejected_by: str, reason: str = "") -> dict[str, Any]:
        return self.proposals.reject(project_id, proposal_id,
                                     rejected_by=rejected_by, reason=reason)

    def get_proposal(self, project_id: str, proposal_id: str) -> dict[str, Any]:
        return self.proposals.get(project_id, proposal_id)

    def list_proposals(self, project_id: str,
                       status: str | None = None) -> list[dict[str, Any]]:
        return self.proposals.list(project_id, status=status)

    def proposal_summary(self, project_id: str) -> dict[str, Any]:
        return self.proposals.summary(project_id)

    def simulation_adapters(self) -> list[dict[str, Any]]:
        return self.simlab.adapters()

    def run_simulation(self, project_id: str, adapter: str,
                       parameters: dict[str, Any]) -> dict[str, Any]:
        """Run a model adapter and keep the run so it can be replayed."""
        return self.simlab.run(project_id, adapter, parameters)

    def replay_simulation(self, project_id: str, run_id: str) -> dict[str, Any]:
        return self.simlab.replay(project_id, run_id)

    def simulation_runs(self, project_id: str, limit: int = 50) -> list[dict[str, Any]]:
        return self.simlab.runs(project_id, limit=limit)

    def run_scenario(self, project_id: str,
                     source: Any) -> dict[str, Any]:
        """Run an owner-authored scenario file: steps, then its assertions."""
        return self.scenarios.run(project_id, source)

    def replay_scenario(self, project_id: str, run_id: str) -> dict[str, Any]:
        return self.scenarios.replay(project_id, run_id)

    def scenario_runs(self, project_id: str, limit: int = 50) -> list[dict[str, Any]]:
        return self.scenarios.runs(project_id, limit=limit)

    def simulation_summary(self, project_id: str) -> dict[str, Any]:
        return self.simlab.summary(project_id)

    def list_claims(self, project_id: str, kind: str | None = None) -> list[dict[str, Any]]:
        self.store.get_project(project_id)
        return self.claims.list(project_id, kind=kind)

    def verify_claim(self, project_id: str, claim_id: int, *, by: str,
                     evidence: str) -> dict[str, Any]:
        self.store.get_project(project_id)
        return self.claims.verify(project_id, claim_id, by=by, evidence=evidence)

    def claim_summary(self, project_id: str) -> dict[str, Any]:
        self.store.get_project(project_id)
        return self.claims.summary(project_id)

    def project_spec(self, project_id: str, kind: str | None = None) -> list[dict[str, Any]]:
        self.store.get_project(project_id)
        return self.memory.list_spec(project_id, kind=kind)

    def set_spec_status(self, project_id: str, record_id: int,
                        status: str) -> dict[str, Any]:
        return self.memory.set_spec_status(project_id, record_id, status)

    def export_project(self, project_id: str) -> dict[str, Any]:
        return {
            "memory": self.memory.export_project(project_id),
            "tasks": [redact_mapping(task) for task in self.store.list_tasks(project_id)],
            "approvals": [redact_mapping(item)
                          for item in self.store.list_approvals(project_id, limit=500)],
            "exported_at": time.time(),
        }

    def export_task(self, project_id: str, task_id: str) -> dict[str, Any]:
        """One task with the evidence that names it, content-addressed."""
        self.store.get_project(project_id)
        return task_bundle(self.store, project_id, task_id,
                           approvals=self.store.list_approvals(project_id,
                                                               limit=500))

    # ------------------------------------------------------------ RSLN vault
    def request_vault_action(self, project_id: str, action: str, purpose: str,
                             *, notes: str = "",
                             ttl_seconds: int | None = None) -> dict[str, Any]:
        """Open an approval for one vault operation; the scope binds the purpose."""
        if action not in (SEAL_ACTION, OPEN_ACTION):
            raise ValueError(f"unsupported vault action {action!r}")
        if not isinstance(purpose, str) or not purpose.strip():
            raise ValueError("a purpose is required")
        self.store.get_project(project_id)
        approval_id = f"vault-{action.split('.', 1)[1]}-{uuid.uuid4().hex[:8]}"
        details = approval_scope(action, "vault", purpose.strip(),
                                 {"purpose": purpose.strip(), "notes": notes})
        return self.store.request_approval(
            project_id, approval_id, action, details,
            ttl_seconds=(self.config.approval_ttl_seconds
                         if ttl_seconds is None else ttl_seconds),
            requested_by=AGENT_REQUESTER)

    def vault_client(self) -> VaultClient:
        if not self.config.vault_url:
            raise VaultError("the vault is not configured; set OSIRIS_VAULT_URL")
        return VaultClient(self.config.vault_url, self.config.vault_token)

    def _vault_scope(self, project_id: str, approval_id: str, action: str,
                     purpose: str) -> dict[str, Any]:
        approval = self.store.get_approval(project_id, approval_id)
        if approval["status"] != "approved":
            raise ApprovalRequired(f"approval is {approval['status']}, not approved")
        scope = json.loads(approval["details_json"] or "{}")
        if scope.get("action") != action:
            raise ApprovalRequired("approval does not cover this vault action")
        bound = (scope.get("payload") or {}).get("purpose")
        if bound != purpose:
            raise ApprovalRequired("approval does not cover this purpose")
        return scope

    def vault_seal(self, project_id: str, approval_id: str, purpose: str,
                   plaintext: bytes, *,
                   aad: dict[str, Any] | None = None) -> dict[str, Any]:
        """Seal bytes through RSLN. The approval is consumed before the call."""
        scope = self._vault_scope(project_id, approval_id, SEAL_ACTION, purpose)
        client = self.vault_client()
        self.store.consume_approval(project_id, approval_id, scope)
        envelope = client.seal(purpose, plaintext, aad=aad)
        self.memory.record_decision(
            f"vault seal: {purpose}", reason=f"key {envelope['key_id']}",
            project_id=project_id)
        return {"approval_id": approval_id, "envelope": envelope}

    def vault_open(self, project_id: str, approval_id: str, purpose: str,
                   envelope: dict[str, Any], *,
                   aad: dict[str, Any] | None = None) -> dict[str, Any]:
        scope = self._vault_scope(project_id, approval_id, OPEN_ACTION, purpose)
        client = self.vault_client()
        self.store.consume_approval(project_id, approval_id, scope)
        plaintext = client.open(purpose, envelope, aad=aad)
        return {"approval_id": approval_id, "plaintext": plaintext}

    # ------------------------------------------------------ ecosystem domains
    def _domain_task_guard(self, task: dict[str, Any]) -> str | None:
        """Execution-time policy: a task inserted outside the API is still checked."""
        payload = task.get("payload") or {}
        domain = payload.get("domain")
        if not domain:
            return None
        decision = self.ecosystem.check_task(str(domain), str(task.get("kind") or ""),
                                             dict(payload))
        return None if decision.allowed else "; ".join(decision.reasons)

    def register_domain(self, manifest: ProjectManifest | str | Path, *,
                        replace: bool = False) -> dict[str, Any]:
        if isinstance(manifest, ProjectManifest):
            return self.ecosystem.register(manifest, replace=replace)
        return self.ecosystem.register(load_manifest(manifest), replace=replace)

    def register_project_domains(self, root: str | Path = "projects", *,
                                 replace: bool = False) -> dict[str, Any]:
        return self.ecosystem.register_directory(root, replace=replace)

    def domains(self) -> list[dict[str, Any]]:
        return self.ecosystem.list_domains()

    def domain(self, name: str) -> dict[str, Any]:
        return self.ecosystem.get(name).to_dict()

    def remove_domain(self, name: str) -> dict[str, Any]:
        return self.ecosystem.remove(name)

    def domain_report(self) -> dict[str, Any]:
        return self.ecosystem.report()

    def domain_workspace(self, domain: str, task_id: str, *,
                         source: str | Path | None = None,
                         allow_remote: bool | None = None,
                         branch_prefix: str = BRANCH_PREFIX) -> DomainWorkspace:
        """A bounded checkout of one domain on a feature branch, or a refusal."""
        manifest = self.ecosystem.get(domain)
        allow = (self.config.workspace_allow_remote
                 if allow_remote is None else bool(allow_remote))
        allowlist = manifest.test_command_executables() or self.config.sandbox_allowlist
        sandbox = CommandSandbox(
            self.config.workspace_dir, allowlist=allowlist,
            timeout_sec=max(self.config.sandbox_timeout_sec, 60.0),
            max_output_bytes=self.config.sandbox_max_output_bytes)
        return DomainWorkspace.prepare(
            manifest, self.config.workspace_dir, task_id, source=source,
            branch_prefix=branch_prefix, sandbox=sandbox, allow_remote=allow,
            timeout_sec=max(self.config.sandbox_timeout_sec, 60.0))

    def request_domain_workspace(self, project_id: str, domain: str, task_id: str,
                                 *, purpose: str, source: str | Path | None = None,
                                 patch: str | None = None, message: str | None = None,
                                 run_tests: bool = True, keep: bool = False,
                                 approval_id: str = "",
                                 ttl_seconds: int = 86400) -> dict[str, Any]:
        """Ask a human to approve one workspace run before it touches a tree.

        The approved scope carries the exact parameters, so an approval cannot be
        redirected to a different patch, domain or task after it is granted.
        """
        self.store.get_project(project_id)
        manifest = self.ecosystem.get(domain)
        if not purpose.strip():
            raise ValueError("purpose must be a non-empty string")
        if not 1 <= len(domain) or not domain.strip():
            raise ValueError("domain must be a non-empty string")
        raw = patch or ""
        if len(raw.encode("utf-8")) > MAX_APPROVED_PATCH_BYTES:
            raise ValueError(
                f"an approved patch is limited to {MAX_APPROVED_PATCH_BYTES} bytes; "
                "run larger changes through the CLI instead")
        self.ecosystem.check_task(domain, "coding", {
            "domain": domain, "task_id": task_id, "purpose": purpose,
            "patch_bytes": len(raw.encode("utf-8")),
        })
        scope = approval_scope("domain_workspace", "coding",
                              f"{domain}/{task_id}", {
                                  "domain": domain, "task_id": task_id,
                                  "source": str(source) if source else "",
                                  "patch": raw,
                                  "message": message or "",
                                  "run_tests": bool(run_tests),
                                  "keep": bool(keep),
                                  "default_branch": manifest.default_branch,
                              })
        approval_id = approval_id or f"ws-{domain}-{uuid.uuid4().hex[:8]}"
        record = self.store.request_approval(project_id, approval_id, scope["action"],
                                            details=scope, ttl_seconds=ttl_seconds,
                                            requested_by=AGENT_REQUESTER)
        return {**record, "details": scope}

    def run_domain_workspace(self, project_id: str, approval_id: str, *,
                             require_tests: bool = True) -> dict[str, Any]:
        """Execute exactly the approved workspace run, once."""
        self.store.get_project(project_id)
        approval = self.store.get_approval(project_id, approval_id)
        if approval["status"] != "approved":
            raise ApprovalRequired(f"approval is {approval['status']}, not approved")
        scope = json.loads(approval["details_json"] or "{}")
        payload = dict(scope.get("payload") or {})
        domain = str(payload.get("domain") or "")
        task_id = str(payload.get("task_id") or "")
        if not domain or not task_id:
            raise ApprovalRequired("approval does not cover a domain workspace run")
        if require_tests and not payload.get("run_tests", True):
            raise ApprovalRequired("approval skips the declared tests; refusing")
        manifest = self.ecosystem.get(domain)
        self.ecosystem.check_task(domain, "coding", {"domain": domain,
                                                     "task_id": task_id})
        self.store.consume_approval(project_id, approval_id, scope)
        evidence = self.run_domain_task(
            project_id, domain, task_id,
            source=payload.get("source") or None,
            patch=payload.get("patch") or None,
            message=payload.get("message") or None,
            run_tests=bool(payload.get("run_tests", True)),
            keep=bool(payload.get("keep", False)))
        if evidence["branch"] == manifest.default_branch:  # pragma: no cover - guard
            raise WorkspaceError("workspace landed on the protected default branch")
        return {"approval_id": approval_id, "domain": domain, "task_id": task_id,
                "evidence": evidence}

    def request_delivery(self, project_id: str, domain: str, task_id: str, *,
                         purpose: str, title: str, source: str | Path | None = None,
                         patch: str | None = None, message: str | None = None,
                         body: str = "", base: str | None = None,
                         push_remote: str | None = None,
                         approval_id: str = "",
                         ttl_seconds: int = 86400) -> dict[str, Any]:
        """Ask a human to approve pushing one branch and opening one pull request.

        The scope fixes the patch, the branch, the base branch, the title and the
        body, so the approval cannot be pointed at a different change once it is
        granted. The change may not skip its tests: a delivery is evidence or it
        is nothing.
        """
        self.store.get_project(project_id)
        manifest = self.ecosystem.get(domain)
        repo = _repo_from_url(manifest.repository)
        raw = patch or ""
        if not purpose.strip():
            raise ValueError("purpose must be a non-empty string")
        if not raw.strip():
            raise ValueError("a delivery needs a patch; there is nothing to deliver")
        if len(raw.encode("utf-8")) > MAX_APPROVED_PATCH_BYTES:
            raise ValueError(
                f"an approved patch is limited to {MAX_APPROVED_PATCH_BYTES} bytes")
        base_branch = (base or manifest.default_branch).strip()
        if base_branch != manifest.default_branch:
            raise ValueError(
                f"a pull request opens against the default branch "
                f"{manifest.default_branch!r}, not {base_branch!r}")
        if not title.strip():
            raise ValueError("a delivery needs a title for the pull request")
        remote = (push_remote or "").strip()
        if remote:
            if "@" in remote.split("://", 1)[-1].split("/", 1)[0]:
                raise ValueError("a push remote must not embed credentials")
            local = remote[len("file://"):] if remote.startswith("file://") else remote
            if not remote.startswith("https://") and not (
                    Path(local).is_absolute() and Path(local).exists()):
                raise ValueError(
                    "a push remote must be an https URL or an existing absolute path")
        # Fail before a human is asked to approve something that cannot work.
        self.github.authorize(project_id, "create_pull_request", repo, write=True)
        self.ecosystem.check_task(domain, "domain_change", {
            "domain": domain, "task_id": task_id, "patch": raw,
            "message": message or "", "source": str(source) if source else "",
        })
        head = branch_name(domain, task_id)
        scope = approval_scope("domain_delivery", "domain_change",
                               f"{domain}/{task_id}", {
                                   "domain": domain, "task_id": task_id,
                                   "source": str(source) if source else "",
                                   "patch": raw,
                                   "message": message or "",
                                   "run_tests": True,
                                   "keep": False,
                                   "repository": manifest.repository,
                                   "push_remote": remote,
                                   "repo": repo,
                                   "head": head,
                                   "base": base_branch,
                                   "title": title.strip(),
                                   "body": body or "",
                               })
        approval_id = approval_id or f"dl-{domain}-{uuid.uuid4().hex[:8]}"
        record = self.store.request_approval(project_id, approval_id, scope["action"],
                                            details=scope, ttl_seconds=ttl_seconds,
                                            requested_by=AGENT_REQUESTER)
        return {**record, "details": scope}

    def run_delivery(self, project_id: str, approval_id: str) -> dict[str, Any]:
        """Push the approved branch and open its pull request, exactly once."""
        self.store.get_project(project_id)
        approval = self.store.get_approval(project_id, approval_id)
        if approval["status"] != "approved":
            raise ApprovalRequired(f"approval is {approval['status']}, not approved")
        scope = json.loads(approval["details_json"] or "{}")
        payload = dict(scope.get("payload") or {})
        domain = str(payload.get("domain") or "")
        task_id = str(payload.get("task_id") or "")
        patch = str(payload.get("patch") or "")
        if not domain or not task_id or not patch:
            raise ApprovalRequired("approval does not cover a delivery")
        if not payload.get("run_tests", False):
            raise ApprovalRequired("approval skips the declared tests; refusing")
        repo = str(payload.get("repo") or "")
        self.github.authorize(project_id, "create_pull_request", repo, write=True)
        self.store.consume_approval(project_id, approval_id, scope)

        def deliver(workspace: DomainWorkspace,
                    evidence: dict[str, Any]) -> dict[str, Any]:
            if not evidence["ok"] or not evidence["tests"]:
                raise WorkspaceError(
                    f"{domain}: the change is not verified "
                    f"(tests_ok={evidence['tests_ok']}); nothing was pushed")
            token = self._push_token()
            push = workspace.push(remote=payload.get("push_remote") or None,
                                  token=token or None)
            try:
                pr = self.github.call(project_id, "create_pull_request", repo, {
                    "title": payload["title"], "head": push["branch"],
                    "base": payload["base"], "body": payload["body"],
                })
            except (GitHubError, GitHubTransportError) as exc:
                raise WorkspaceError(
                    f"{domain}: the branch {push['branch']} was pushed to "
                    f"{push['remote']}, but the pull request was not created: "
                    f"{exc}") from None
            if not pr["ok"]:
                raise WorkspaceError(
                    f"{domain}: the branch {push['branch']} was pushed to "
                    f"{push['remote']}, but GitHub answered {pr['status']}")
            return {"push": push, "pull_request": pr}
        evidence, delivered = self._with_workspace(
            project_id, domain, task_id,
            source=payload.get("source") or None, patch=patch,
            message=payload.get("message") or None, run_tests=True,
            keep=False, action=deliver)
        result = {
            "approval_id": approval_id, "domain": domain, "task_id": task_id,
            "evidence": evidence,
            "push": delivered["push"],
            "pull_request": {
                "status": delivered["pull_request"]["status"],
                "url": str((delivered["pull_request"].get("data") or {})
                           .get("html_url") or ""),
                "head": delivered["push"]["branch"],
                "base": payload["base"],
            },
        }
        result["ci"] = self.collect_ci_evidence(
            project_id, repo, result["push"]["head_commit"])
        result["merge"] = "human"
        self.memory.record_artifact(project_id, task_id, result,
                                    kind="delivery_evidence")
        self.store.log_event(project_id, "domain_delivered", {
            "domain": domain, "task_id": task_id,
            "branch": result["push"]["branch"],
            "head_commit": result["push"]["head_commit"],
            "remote": result["push"]["remote"],
            "pull_request": result["pull_request"]["url"],
            "ci_ok": result["ci"]["ok"], "ci_collected": result["ci"]["collected"],
        })
        return result

    def collect_ci_evidence(self, project_id: str, repo: str,
                            ref: str) -> dict[str, Any]:
        """Read the CI result of one commit, without guessing it.

        `ok` stays ``None`` while any check is still running or when the commit has
        no checks at all: "we do not know yet" is a different answer from "it
        passed", and a reviewer has to be able to tell them apart.
        """
        self.store.get_project(project_id)
        evidence: dict[str, Any] = {
            "repo": repo, "ref": ref, "collected": False, "checks": [],
            "combined_state": "", "ok": None, "reason": "",
        }
        try:
            runs = self.github.call(project_id, "list_check_runs", repo,
                                    {"ref": ref})
            status = self.github.call(project_id, "get_commit_status", repo,
                                      {"ref": ref})
        except GitHubDenied:
            raise
        except (GitHubError, GitHubTransportError) as exc:
            evidence["reason"] = str(exc)
            return evidence
        evidence["collected"] = True
        if runs["ok"]:
            for run in ((runs.get("data") or {}).get("check_runs") or [])[:50]:
                evidence["checks"].append({
                    "name": str(run.get("name") or ""),
                    "status": str(run.get("status") or ""),
                    "conclusion": str(run.get("conclusion") or ""),
                })
        else:
            evidence["reason"] = f"check runs answered {runs['status']}"
        if status["ok"]:
            evidence["combined_state"] = str((status.get("data") or {})
                                             .get("state") or "")
        passed = {"success", "neutral", "skipped"}
        failed = [check for check in evidence["checks"]
                  if check["status"] == "completed"
                  and check["conclusion"] not in passed]
        pending = [check for check in evidence["checks"]
                   if check["status"] != "completed"]
        if failed:
            evidence["ok"] = False
        elif evidence["checks"] and not pending:
            evidence["ok"] = True
        return evidence

    def delivery_overlaps(self, projects: Sequence[str] | None = None,
                          limit: int = 50) -> dict[str, Any]:
        """Files touched by more than one delivery, so a reviewer sees conflicts.

        The Brain never merges, so the useful warning is not "I merged a
        conflict" but "these two branches edit the same file".
        """
        chosen = list(projects) if projects else [
            row["project_id"] for row in self.store.list_projects()]
        deliveries: list[dict[str, Any]] = []
        for project_id in chosen:
            for row in self.memory.recall(kind="delivery_evidence",
                                          project_id=project_id, limit=limit):
                content = _stored_object(row["content"])
                if content is None:
                    continue
                if not isinstance(content, dict):
                    continue
                evidence = content.get("evidence") or {}
                deliveries.append({
                    "project_id": project_id,
                    "domain": content.get("domain") or evidence.get("domain") or "",
                    "repository": evidence.get("repository") or "",
                    "branch": (content.get("push") or {}).get("branch") or "",
                    "paths": list(evidence.get("changed_paths") or []),
                })
        by_path: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for delivery in deliveries:
            for path in delivery["paths"]:
                by_path.setdefault((delivery["repository"], path), []).append(delivery)
        overlaps = []
        for (repository, path), owners in sorted(by_path.items()):
            if len(owners) < 2:
                continue
            overlaps.append({
                "repository": repository, "path": path,
                "branches": sorted({owner["branch"] for owner in owners}),
                "projects": sorted({owner["project_id"] for owner in owners}),
                "same_project": len({owner["project_id"] for owner in owners}) == 1,
            })
        return {"deliveries": len(deliveries), "overlaps": overlaps,
                "count": len(overlaps)}

    def _push_token(self) -> str:
        """The credential a push may use, or an empty string."""
        token = os.environ.get(PUSH_TOKEN_ENV, "").strip()
        if token:
            return token
        try:
            return self.github.token()
        except Exception:
            return ""

    def domain_evidence(self, project_id: str, domain: str, task_id: str, *,
                        source: str | Path | None = None, patch: str | None = None,
                        message: str | None = None, run_tests: bool = True,
                        keep: bool = False,
                        allow_remote: bool | None = None) -> dict[str, Any]:
        """Do one bounded piece of domain work and return its evidence.

        Prepare a checkout, apply a patch the domain policy accepts, commit it on
        the feature branch, run the declared test commands in the sandbox, then
        report what happened. Nothing is pushed: a workspace cannot reach a
        remote, so delivery stays a human decision. This method records nothing,
        so an agent can call it and let the dispatcher own the result.
        """
        evidence, _ = self._with_workspace(
            project_id, domain, task_id, source=source, patch=patch,
            message=message, run_tests=run_tests, keep=keep,
            allow_remote=allow_remote)
        return evidence

    def _with_workspace(self, project_id: str, domain: str, task_id: str, *,
                        source: str | Path | None = None, patch: str | None = None,
                        message: str | None = None, run_tests: bool = True,
                        keep: bool = False, allow_remote: bool | None = None,
                        action: Any = None) -> tuple[dict[str, Any], Any]:
        """Run the workspace pipeline and let `action` act while it still exists."""
        self.store.get_project(project_id)
        workspace = self.domain_workspace(domain, task_id, source=source,
                                          allow_remote=allow_remote)
        try:
            applied = workspace.apply_patch(patch) if patch else None
            if applied and message:
                applied["head_commit"] = workspace.commit(message)
            tests = workspace.run_tests() if run_tests else []
            evidence = workspace.evidence(tests=tests, task_id=task_id)
            evidence["project_id"] = project_id
            evidence["patch_applied"] = bool(applied)
            evidence["kept"] = bool(keep)
            extra = action(workspace, evidence) if action is not None else None
            return evidence, extra
        finally:
            if not keep:
                workspace.cleanup()

    def run_domain_task(self, project_id: str, domain: str, task_id: str, *,
                        source: str | Path | None = None, patch: str | None = None,
                        message: str | None = None, run_tests: bool = True,
                        keep: bool = False,
                        allow_remote: bool | None = None) -> dict[str, Any]:
        """Do the work and record the evidence in memory and the audit chain."""
        evidence = self.domain_evidence(
            project_id, domain, task_id, source=source, patch=patch,
            message=message, run_tests=run_tests, keep=keep,
            allow_remote=allow_remote)
        self.memory.record_artifact(project_id, task_id, evidence,
                                    kind="domain_evidence")
        self.store.log_event(project_id, "domain_evidence", {
            "domain": domain, "task_id": task_id,
            "branch": evidence["branch"], "ok": evidence["ok"],
            "changed_paths": evidence["changed_paths"],
            "tests": len(evidence["tests"]),
            "head_commit": evidence["head_commit"],
        })
        return evidence

    def check_domain_task(self, domain: str, kind: str,
                          payload: dict[str, Any] | None = None,
                          *, paths: Iterable[str] = ()) -> dict[str, Any]:
        return self.ecosystem.check_task(domain, kind, payload, paths=paths).to_dict()

    def sync_publish(self, project_id: str, device_id: str, *,
                     doc_ids: Sequence[str] | None = None,
                     device_token: str | None = None) -> dict[str, Any]:
        """Publish the project's live entities as sync documents."""
        self.store.get_project(project_id)
        return self.entity_sync.publish(project_id, device_id, doc_ids=doc_ids,
                                        token=device_token)

    def sync_entities(self, project_id: str, *,
                      doc_ids: Sequence[str] | None = None) -> dict[str, Any]:
        """Documents the server holds for a project, payloads included."""
        self.store.get_project(project_id)
        return self.entity_sync.pull(project_id, doc_ids=doc_ids)

    def sync_import(self, project_id: str, doc_id: str, device_id: str, *,
                    base_revision: int, op_id: str,
                    payload: Any = None,
                    device_token: str | None = None) -> dict[str, Any]:
        """Materialise a client task document; other entities are refused."""
        self.store.get_project(project_id)
        return self.entity_sync.import_document(
            project_id, doc_id, device_id, base_revision=base_revision,
            op_id=op_id, payload=payload, token=device_token)

    def issue_device_token(self, project_id: str, device_id: str, *,
                           ttl_seconds: int = 30 * 24 * 3600) -> dict[str, Any]:
        """Mint a device token and record the security event in the audit chain."""
        self.store.get_project(project_id)
        issued = self.sync.issue_token(device_id, ttl_seconds=ttl_seconds)
        self.store.log_event(project_id, "device_token_issued",
                             {"device_id": device_id,
                              "expires_at": issued["expires_at"]})
        return issued

    def revoke_device_token(self, project_id: str, device_id: str) -> dict[str, Any]:
        self.store.get_project(project_id)
        result = self.sync.revoke_token(device_id)
        self.store.log_event(project_id, "device_token_revoked",
                             {"device_id": device_id})
        return result

    def sync_rotate_key(self, *, old_secret: str | bytes | None = None,
                        dry_run: bool = False) -> dict[str, Any]:
        """Re-key the sync store; the old secret comes from the environment.

        Passing a key on the command line would put it in shell history and in
        the process list, so the CLI reads ``OSIRIS_SYNC_KEY_OLD`` instead and
        this method defaults to the same variable.
        """
        secret = (old_secret if old_secret is not None
                  else os.getenv("OSIRIS_SYNC_KEY_OLD", ""))
        if not secret:
            raise ValueError("set OSIRIS_SYNC_KEY_OLD to the previous key")
        result = self.sync.rotate_key(secret, dry_run=dry_run)
        if not dry_run:
            self.store.log_event(None, "sync_key_rotated",
                                 {"documents": result["documents"],
                                  "operations": result["operations"],
                                  "plaintext_left": result["plaintext_left"]})
        return result

    def device_status(self, device_id: str) -> dict[str, Any]:
        return self.sync.device_status(device_id)

    def sync_entity_status(self, project_id: str) -> dict[str, Any]:
        """Compare live entities with the published documents."""
        self.store.get_project(project_id)
        return self.entity_sync.status(project_id)

    def delete_project_data(self, project_id: str, actor: str) -> dict[str, Any]:
        """User-directed deletion of project memory; tasks and audit stay immutable."""
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("actor is required for destructive operations")
        deleted = self.memory.delete_project(project_id)
        self.memory.remember(f"Память проекта удалена по запросу {actor}",
                             kind="retention", project_id=project_id)
        return {"project_id": project_id, "deleted": deleted, "actor": actor}
