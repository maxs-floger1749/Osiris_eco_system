"""Progress reports and clarification questions for a project.

Both functions read only durable state (store + memory), so a report can be
rebuilt after a restart and is safe to hand to a human for review.
"""
from __future__ import annotations

from typing import Any

from .memory import BrainMemory
from .store import BrainStore

_OPEN_STATUSES = {"queued", "in_progress"}
_TERMINAL_FAILURES = {"blocked", "failed"}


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
                    project_id: str) -> dict[str, Any]:
    """Assemble a reviewable report: progress, blockers, questions, next steps."""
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
            {"id": item["id"], "question": item["title"], "detail": item["detail"],
             "source": "project"}
            for item in questions
        ],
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
    report["next_steps"] = _next_steps(report)
    return report


def _next_steps(report: dict[str, Any]) -> list[str]:
    steps: list[str] = []
    for approval in report["pending_approvals"]:
        steps.append(f"Принять решение по approval {approval['approval_id']} "
                     f"({approval['action']})")
    for blocker in report["blockers"]:
        steps.append(f"Разобрать {blocker['status']} задачу {blocker['task_id']}: "
                     f"{blocker['error'] or 'причина не записана'}")
    if report["open_questions"]:
        steps.append(f"Ответить на {len(report['open_questions'])} открытых вопросов")
    for milestone in report["milestones"]:
        if milestone["status"] in {"planned", "active"} and not milestone["tasks"]["total"]:
            steps.append(f"Спланировать задачи для вехи «{milestone['title']}»")
    pending = [item for item in report["acceptance_criteria"]
               if item["status"] == "pending"]
    if pending:
        steps.append(f"Проверить {len(pending)} критериев приёмки")
    if not report["audit_chain_valid"]:
        steps.append("Остановиться: журнал аудита проекта повреждён")
    return steps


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
    if report["milestones"]:
        lines += ["", "## Вехи"]
        for item in report["milestones"]:
            progress = item["tasks"]
            lines.append(f"- [{item['status']}] {item['title']} — "
                         f"{progress['completed']}/{progress['total']} задач")
    if report["acceptance_criteria"]:
        lines += ["", "## Критерии приёмки"]
        for item in report["acceptance_criteria"]:
            lines.append(f"- [{item['status']}] {item['title']}")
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
            lines.append(f"- {item['question']}")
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
