"""Progress reports and clarification questions for a project.

Both functions read only durable state (store + memory), so a report can be
rebuilt after a restart and is safe to hand to a human for review.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from .memory import BrainMemory
from .guard import redact_mapping
from .store import BrainStore

_OPEN_STATUSES = {"queued", "in_progress"}
_TERMINAL_FAILURES = {"blocked", "failed"}


def _plural(count: int, forms: tuple[str, str, str]) -> str:
    if count % 10 == 1 and count % 100 != 11:
        return forms[0]
    if 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14:
        return forms[1]
    return forms[2]


def _milestone_keys(milestone: dict[str, Any]) -> set[str]:
    return {str(milestone["id"]), milestone["title"].strip().lower()}


def _task_progress(tasks: list[dict[str, Any]], keys: set[str]) -> dict[str, int]:
    linked = [task for task in tasks
              if str((task.get("payload") or {}).get("milestone", "")).strip().lower()
              in keys]
    return {
        "total": len(linked),
        "completed": sum(1 for task in linked if task["status"] == "completed"),
        "failed": sum(1 for task in linked if task["status"] in _TERMINAL_FAILURES),
        "open": sum(1 for task in linked if task["status"] in _OPEN_STATUSES),
    }


def _project_status(counts: dict[str, int], milestones: list[dict[str, Any]],
                    criteria: list[dict[str, Any]]) -> str:
    if counts["blocked"] or counts["failed"]:
        return "blocked"
    if any(item["status"] == "failed" for item in criteria):
        return "blocked"
    if counts["in_progress"] or counts["queued"]:
        return "active"
    if any(item["status"] == "pending" for item in criteria):
        return "review"
    if milestones and all(item["status"] in {"done", "dropped"} for item in milestones):
        return "done"
    if counts["completed"]:
        return "done"
    return "empty"


def progress_report(store: BrainStore, memory: BrainMemory,
                    project_id: str,
                    research: Any = None, simlab: Any = None,
                    proposals: Any = None,
                    scenarios: Any = None) -> dict[str, Any]:
    """Assemble a reviewable report: progress, blockers, questions, next steps.

    The evidence subsystems are optional so the report stays usable on a Brain
    that does not have them, but when they are passed their state is part of the
    document: a reviewer has to see which claims were sourced, which runs passed
    and which changes are waiting, not just the task counters.
    """
    project = store.get_project(project_id)
    tasks = store.list_tasks(project_id)
    counts = store.task_counts(project_id)
    milestones = memory.list_spec(project_id, kind="milestone")
    criteria = memory.list_spec(project_id, kind="acceptance_criterion")
    questions = memory.list_open_questions(project_id)
    approvals = store.list_approvals(project_id, status="pending")
    usage = store.usage_summary(project_id)

    milestone_rows = [
        {**item, "tasks": _task_progress(tasks, _milestone_keys(item))}
        for item in milestones
    ]
    blockers = [
        {"task_id": task["task_id"], "title": task["title"], "status": task["status"],
         "error": (task["error"] or "")[:300], "attempts": task["attempts"]}
        for task in tasks if task["status"] in _TERMINAL_FAILURES
    ]
    report: dict[str, Any] = {
        "project_id": project_id,
        "name": project.get("name", ""),
        "status": _project_status(counts, milestones, criteria),
        "tasks": counts,
        "total_tasks": len(tasks),
        "milestones": milestone_rows,
        "acceptance_criteria": criteria,
        "blockers": blockers,
        "open_questions": [
            {"id": item["id"], "question": item["title"],
             "because": _question_because(item["detail"]),
             "options": [option.get("title", option.get("key", ""))
                         for option in _question_options(item["detail"])],
             "source": "project"}
            for item in questions
        ],
        "rejected_options": memory.list_spec(project_id,
                                            kind="rejected_option"),
        "pending_approvals": [
            {"approval_id": item["approval_id"], "action": item["action"],
             "details": str(item.get("details_json") or "")[:200]}
            for item in approvals
        ],
        "recent_decisions": [
            {"id": item["id"], "decision": item["decision"], "reason": item["reason"],
             "alternatives": item.get("alternatives", ""),
             "rationale": item.get("rationale", ""), "outcome": item["outcome"]}
            for item in memory.list_decisions(project_id, limit=3)
        ],
        "spend": {"requests": usage["requests"], "tokens": usage["tokens"],
                  "cost": round(usage["cost"], 6)},
        "audit_chain_valid": store.verify_audit_chain(),
        "simulation_is_not_proof_of_safety": True,
    }
    report["requirements"] = memory.list_spec(project_id, kind="requirement")
    report["constraints"] = memory.list_spec(project_id, kind="constraint")
    report["research"] = _research_section(research, project_id)
    report["simulations"] = _simulation_section(simlab, scenarios, project_id)
    report["proposals"] = _proposal_section(proposals, project_id)
    report["acceptance_criteria"] = [
        {**item, "evidence": item.get("evidence", "")} for item in criteria
    ]
    report["next_steps"] = _next_steps(report)
    return report


def _question_payload(detail: str) -> dict[str, Any]:
    try:
        parsed = json.loads(detail or "{}")
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _question_because(detail: str) -> str:
    payload = _question_payload(detail)
    return str(payload.get("because") or payload.get("detail") or "")


def _question_options(detail: str) -> list[dict[str, Any]]:
    return [item for item in _question_payload(detail).get("options", [])
            if isinstance(item, dict)]


def _research_section(research: Any, project_id: str) -> dict[str, Any]:
    if research is None:
        return {"available": False}
    briefs = research.briefs(project_id)
    details = []
    for brief in briefs:
        try:
            full = research.brief(project_id, brief["brief_id"])
        except Exception:  # a brief whose ledger row is unreadable is reported as such
            details.append({"brief_id": brief["brief_id"],
                            "question": brief["question"], "readable": False})
            continue
        details.append({
            "brief_id": brief["brief_id"],
            "question": brief["question"],
            "findings": len(full.get("findings", [])),
            "evidence_backed": int(full.get("evidence_backed", 0)),
            "unverified": int(full.get("unverified", 0)),
            "gaps": list(full.get("gaps", [])),
            "readable": True,
        })
    return {
        "available": True,
        "sources": len(research.sources(project_id)),
        "briefs": details,
        "evidence_backed": sum(item.get("evidence_backed", 0) for item in details),
    }


def _simulation_section(simlab: Any, scenarios: Any,
                        project_id: str) -> dict[str, Any]:
    if simlab is None and scenarios is None:
        return {"available": False}
    section: dict[str, Any] = {"available": True}
    if simlab is not None:
        runs = simlab.runs(project_id, limit=20)
        section["runs"] = len(runs)
        section["adapters"] = [item["name"] for item in simlab.adapters()]
        section["recent"] = [
            {"run_id": run["run_id"], "adapter": run["adapter"],
             "version": run.get("model_version", "")}
            for run in runs[:5]
        ]
        section["notice"] = getattr(simlab, "notice", "")
    if scenarios is not None:
        runs = scenarios(project_id, limit=20)
        section["scenario_runs"] = len(runs)
        section["scenarios"] = [
            {"run_id": run["run_id"], "name": run.get("name", ""),
             "ok": bool(run.get("ok")), "checks": run.get("checks", 0)}
            for run in runs[:10]
        ]
        section["failed_scenarios"] = [item["name"] for item in section["scenarios"]
                                       if not item["ok"]]
    return section


def _proposal_section(proposals: Any, project_id: str) -> list[dict[str, Any]]:
    if proposals is None:
        return []
    return [
        {"proposal_id": item["proposal_id"], "kind": item["kind"],
         "title": item["title"], "risk": item["risk"], "status": item["status"]}
        for item in proposals.list(project_id)
    ]


def deliverable(report: dict[str, Any]) -> dict[str, Any]:
    """The same report as one document, with the hash a review can cite."""
    text = render_markdown(report)
    return {"project_id": report["project_id"], "markdown": text,
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "status": report["status"]}


def _next_steps(report: dict[str, Any]) -> list[str]:
    steps: list[str] = []
    for approval in report["pending_approvals"]:
        steps.append(f"Принять решение по approval {approval['approval_id']} "
                     f"({approval['action']})")
    for blocker in report["blockers"]:
        steps.append(f"Разобрать {blocker['status']} задачу {blocker['task_id']}: "
                     f"{blocker['error'] or 'причина не записана'}")
    if report["open_questions"]:
        count = len(report["open_questions"])
        steps.append(f"Ответить на {count} "
                     + _plural(count, ("открытый вопрос", "открытых вопроса",
                                       "открытых вопросов")))
    for milestone in report["milestones"]:
        if milestone["status"] in {"planned", "active"} and not milestone["tasks"]["total"]:
            steps.append(f"Спланировать задачи для вехи «{milestone['title']}»")
    pending = [item for item in report["acceptance_criteria"]
               if item["status"] == "pending"]
    if pending:
        count = len(pending)
        steps.append(f"Проверить {count} "
                     + _plural(count, ("критерий", "критерия", "критериев"))
                     + " приёмки")
    if not report["audit_chain_valid"]:
        steps.append("Остановиться: журнал аудита проекта повреждён")
    return steps


def task_bundle(store: BrainStore, project_id: str, task_id: str, *,
                approvals: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Everything that proves what happened to one task, in one document.

    The bundle is content-addressed: the sha256 covers the task row, the events
    that name it and the approvals bound to it, so a reviewer can say which
    revision they read. Values are redacted before hashing, so the hash can be
    quoted without quoting a credential.
    """
    task = redact_mapping(store.get_task(project_id, task_id))
    events = [redact_mapping(event) for event in store.audit_events(project_id)
              if task_id in str(event.get("payload_json", ""))]
    related: list[dict[str, Any]] = []
    for approval in approvals or []:
        details = str(approval.get("details_json", ""))
        if (approval.get("approval_id") == task.get("approval_id")
                or task_id in details):
            related.append(redact_mapping(approval))
    content = {"project_id": project_id, "task": task, "events": events,
               "approvals": related}
    canonical = json.dumps(content, sort_keys=True, ensure_ascii=False,
                           separators=(",", ":"))
    return {
        **content,
        "sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        "event_count": len(events),
        "approval_count": len(related),
        "basis": "события, в тексте которых есть идентификатор задачи;"
                 " разрешения, привязанные к задаче или её approval_id",
    }


def clarification_questions(store: BrainStore,
                            memory: BrainMemory, project_id: str) -> list[dict[str, Any]]:
    """Deterministic questions the human must answer before work can be trusted."""
    store.get_project(project_id)
    tasks = store.list_tasks(project_id)
    counts = store.task_counts(project_id)
    requirements = memory.list_spec(project_id, kind="requirement")
    criteria = memory.list_spec(project_id, kind="acceptance_criterion")
    constraints = memory.list_spec(project_id, kind="constraint")
    milestones = memory.list_spec(project_id, kind="milestone")
    questions: list[dict[str, Any]] = []

    def add(topic: str, question: str, reason: str, priority: int,
            source: str = "gap") -> None:
        questions.append({"id": f"{topic}-{len(questions) + 1}", "topic": topic,
                          "question": question, "reason": reason,
                          "priority": priority, "source": source})

    for item in memory.list_open_questions(project_id):
        add("recorded_question", item["title"],
            item["detail"] or "вопрос записан в спецификации проекта", 1,
            source="project")

    if not requirements:
        add("requirements", "Какие требования обязательны для этого проекта?",
            "в спецификации нет ни одного требования", 1)
    if not criteria:
        add("acceptance", "Как проверить, что работа принята?",
            "нет ни одного критерия приёмки", 1)
    if not constraints:
        add("constraints", "Какие ограничения действуют (сроки, бюджет, платформа)?",
            "ограничения не зафиксированы", 2)

    if counts["blocked"]:
        add("blocked_work", "Что делать с заблокированными задачами: повторить, "
            "изменить или отменить?", f"заблокировано задач: {counts['blocked']}", 1)
    approvals = store.list_approvals(project_id, status="pending")
    if approvals:
        add("approvals", f"Одобрить или отклонить действие "
            f"{approvals[0]['action']}?",
            f"ожидает решений: {len(approvals)}", 1)
    for milestone in milestones:
        if milestone["status"] in {"planned", "active"}:
            progress = _task_progress(tasks, _milestone_keys(milestone))
            if not progress["total"]:
                add("milestone_plan", f"Какие задачи входят в веху "
                    f"«{milestone['title']}»?", "у вехи нет связанных задач", 2)
    if not tasks and not counts["completed"]:
        add("planning", "Разложить цель на задачи?", "в проекте нет ни одной задачи", 2)
    questions.sort(key=lambda item: (item["priority"],
                                     0 if item["source"] == "project" else 1,
                                     item["id"]))
    return questions


def render_markdown(report: dict[str, Any]) -> str:
    """Human-readable rendering of :func:`progress_report`."""
    lines = [f"# Отчёт: {report['project_id']}",
             f"Статус: **{report['status']}**", ""]
    tasks = report["tasks"]
    lines.append("Задачи: всего {}, выполнено {}, в очереди {}, в работе {}, "
                 "заблокировано {}, отменено {}.".format(
                     report["total_tasks"], tasks["completed"], tasks["queued"],
                     tasks["in_progress"], tasks["blocked"], tasks["cancelled"]))
    if report.get("requirements") or report.get("constraints"):
        lines += ["", "## Требования и ограничения"]
        for item in report.get("requirements") or ():
            lines.append(f"- [{item['status']}] требование: {item['title']}")
        for item in report.get("constraints") or ():
            lines.append(f"- [{item['status']}] ограничение: {item['title']}")
    if report["milestones"]:
        lines += ["", "## Вехи"]
        for item in report["milestones"]:
            progress = item["tasks"]
            lines.append(f"- [{item['status']}] {item['title']} — "
                         f"{progress['completed']}/{progress['total']} задач")
    if report["acceptance_criteria"]:
        lines += ["", "## Критерии приёмки"]
        for item in report["acceptance_criteria"]:
            evidence = f" — {item['evidence']}" if item.get("evidence") else ""
            lines.append(f"- [{item['status']}] {item['title']}{evidence}")
    research = report.get("research") or {}
    if research.get("briefs"):
        lines += ["", "## Исследование"]
        lines.append(f"Источников: {research['sources']}; находок с "
                     f"доказательствами: {research['evidence_backed']}.")
        for item in research["briefs"]:
            if not item.get("readable", True):
                lines.append(f"- {item['question']} — бриф не читается")
                continue
            lines.append(f"- {item['question']}: findings {item['findings']}, "
                         f"без доказательств {item['unverified']}"
                         + (f", пробелы: {len(item['gaps'])}" if item["gaps"] else ""))
    simulations = report.get("simulations") or {}
    if simulations.get("available"):
        lines += ["", "## Симуляции"]
        if "runs" in simulations:
            lines.append(f"Запусков моделей: {simulations['runs']}; адаптеры: "
                         + ", ".join(simulations.get("adapters", [])))
        if "scenario_runs" in simulations:
            lines.append(f"Запусков сценариев: {simulations['scenario_runs']}; "
                         f"провалено: {len(simulations.get('failed_scenarios', []))}")
        if simulations.get("notice"):
            lines.append(f"_{simulations['notice']}_")
    if report.get("proposals"):
        lines += ["", "## Предложения изменений"]
        for item in report["proposals"]:
            lines.append(f"- {item['proposal_id']} [{item['status']}] "
                         f"{item['kind']}/{item['risk']}: {item['title']}")
    if report["blockers"]:
        lines += ["", "## Блокеры"]
        for item in report["blockers"]:
            lines.append(f"- {item['task_id']} ({item['status']}): {item['error']}")
    if report["recent_decisions"]:
        lines += ["", "## Решения"]
        for item in report["recent_decisions"]:
            extra = f" (альтернативы: {item['alternatives']})" if item["alternatives"] else ""
            lines.append(f"- {item['decision']}{extra}")
    if report["open_questions"]:
        lines += ["", "## Открытые вопросы"]
        for item in report["open_questions"]:
            because = f" ({item['because']})" if item.get("because") else ""
            options = (f"; варианты: {', '.join(item['options'])}"
                       if item.get("options") else "")
            lines.append(f"- {item['question']}{because}{options}")
    if report.get("rejected_options"):
        lines += ["", "## Отклонённые варианты"]
        for item in report["rejected_options"]:
            lines.append(f"- {item['title']} — {item['detail']}")
    if report["pending_approvals"]:
        lines += ["", "## Ожидают одобрения"]
        for item in report["pending_approvals"]:
            lines.append(f"- {item['approval_id']}: {item['action']}")
    if report["next_steps"]:
        lines += ["", "## Следующие шаги"]
        lines += [f"- {step}" for step in report["next_steps"]]
    lines += ["", f"Аудит целостен: {report['audit_chain_valid']}. "
              "Симуляция и отчёты не доказывают безопасность реальных действий."]
    return "\n".join(lines) + "\n"
