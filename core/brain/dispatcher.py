from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List


@dataclass(frozen=True)
class SubTask:
    subtask_id: str
    role: str  # "planner" | "coder" | "critic" | "researcher" | "verifier"
    prompt: str
    depends_on: tuple[str, ...] = ()
    requires_web: bool = False


@dataclass
class DispatchReport:
    goal: str
    subtasks: List[SubTask]
    outputs: Dict[str, str] = field(default_factory=dict)
    errors: Dict[str, str] = field(default_factory=dict)


class MultiModelDispatcher:
    """Decomposes a goal into subtasks and delegates to specialized LLM/worker callables."""

    def __init__(
        self,
        workers: Dict[str, Callable[[SubTask, Dict[str, str]], str]],
        web_fetcher: Callable[[str], str] | None = None,
    ) -> None:
        self.workers = workers
        self.web_fetcher = web_fetcher

    @staticmethod
    def decompose(goal: str, allow_web: bool = False) -> List[SubTask]:
        tasks = [
            SubTask("t1_plan", "planner", f"Break down goal and risks: {goal}"),
            SubTask("t2_research", "researcher", f"Gather docs/constraints for: {goal}", depends_on=("t1_plan",), requires_web=allow_web),
            SubTask("t3_impl", "coder", f"Draft bounded implementation for: {goal}", depends_on=("t1_plan", "t2_research")),
            SubTask("t4_verify", "verifier", f"List tests, edge cases, and rollback checks for: {goal}", depends_on=("t3_impl",)),
        ]
        return tasks

    def run(self, goal: str, allow_web: bool = False) -> DispatchReport:
        plan = self.decompose(goal, allow_web=allow_web)
        report = DispatchReport(goal=goal, subtasks=plan)
        research_ctx: Dict[str, str] = {}

        for st in plan:
            ctx = dict(report.outputs)
            if st.requires_web:
                if self.web_fetcher is None:
                    report.errors[st.subtask_id] = "web_fetcher_not_configured"
                    ctx["web_evidence"] = ""
                else:
                    try:
                        ctx["web_evidence"] = self.web_fetcher(st.prompt)
                    except Exception as exc:
                        report.errors[st.subtask_id] = f"web_error:{type(exc).__name__}:{exc}"
                        ctx["web_evidence"] = ""
            worker = self.workers.get(st.role) or self.workers.get("default")
            if worker is None:
                report.errors[st.subtask_id] = f"no_worker_for_role:{st.role}"
                continue
            try:
                report.outputs[st.subtask_id] = worker(st, ctx)
            except Exception as exc:
                report.errors[st.subtask_id] = f"worker_error:{type(exc).__name__}:{exc}"
        research_ctx.update(report.outputs)
        report.outputs = research_ctx
        return report
