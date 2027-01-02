from __future__ import annotations

from typing import Callable, Dict, Optional

from .dispatcher import MultiModelDispatcher, SubTask
from .guard import build_system_prompt
from .orchestrator import BrainCore

ROLE_DOMAINS: Dict[str, str] = {
    "planner": "architecture",
    "researcher": "research",
    "coder": "coding",
    "verifier": "verification",
}


def build_role_workers(
    brain: BrainCore,
    domain: str = "general",
    persona_hint: str = "",
    use_model: bool = True,
) -> Dict[str, Callable[[SubTask, Dict[str, str]], str]]:
    """Builds role-specialized workers backed by BrainCore / ModelRouter."""

    def _make_worker(role: str) -> Callable[[SubTask, Dict[str, str]], str]:
        def _worker(subtask: SubTask, ctx: Dict[str, str]) -> str:
            role_domain = ROLE_DOMAINS.get(role, domain)
            sys_prompt = build_system_prompt(domain=role_domain, persona_hint=persona_hint)
            ctx_lines = [f"[{k}]\n{v}" for k, v in ctx.items() if v]
            prompt = (
                f"Role: {role}\n"
                f"SystemHint: {sys_prompt}\n"
                f"Subtask: {subtask.prompt}\n"
            )
            if ctx_lines:
                prompt += "Context:\n" + "\n---\n".join(ctx_lines) + "\n"
            result = brain.think(
                question=prompt,
                domain=role_domain,
                context={"subtask_id": subtask.subtask_id, "role": role, "parent_domain": domain},
                persona_hint=persona_hint,
                use_model=use_model,
            )
            return result.answer
        return _worker

    return {role: _make_worker(role) for role in (*ROLE_DOMAINS.keys(), "default")}


def create_brain_dispatcher(
    brain: Optional[BrainCore] = None,
    web_fetcher: Optional[Callable[[str], str]] = None,
    domain: str = "general",
    persona_hint: str = "",
    use_model: bool = False,
) -> MultiModelDispatcher:
    core = brain or BrainCore()
    workers = build_role_workers(core, domain=domain, persona_hint=persona_hint, use_model=use_model)
    return MultiModelDispatcher(workers=workers, web_fetcher=web_fetcher)
