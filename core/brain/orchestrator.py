from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .config import BrainConfig
from .guard import build_system_prompt, requires_approval
from .memory import BrainMemory, TRUST_UNTRUSTED
from .router import ModelRouter


@dataclass
class BrainResult:
    mode: str
    provider: str
    domain: str
    answer: str
    decision_id: int
    approval_id: int | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "provider": self.provider,
            "domain": self.domain,
            "answer": self.answer,
            "decision_id": self.decision_id,
            "approval_id": self.approval_id,
            "error": self.error,
        }


class BrainCore:
    """Единый мозг экосистемы OSIRIS."""

    def __init__(self, config: BrainConfig | None = None) -> None:
        self.config = config or BrainConfig.from_env()
        self.memory = BrainMemory(self.config.sqlite_path)
        self.router = ModelRouter(self.config.providers)

    @staticmethod
    def _local_fallback(question: str, context: dict[str, Any], recent_memory: list[dict[str, Any]]) -> str:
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
    ) -> BrainResult:
        ctx = context or {}
        recent = self.memory.recall(limit=10, domain=domain)
        sys_prompt = build_system_prompt(domain=domain, persona_hint=persona_hint)
        user_prompt = f"Вопрос: {question}\nКонтекст: {ctx}\nНедавняя память: {recent}"

        approval_id: int | None = None
        if requires_approval(question, str(ctx)):
            approval_id = self.memory.request_approval(
                action=question[:200],
                details=str(ctx)[:2000],
                domain=domain,
            )

        decision_id = self.memory.record_decision(
            decision=question[:300],
            domain=domain,
            reason="BrainCore.think",
            expected_value=expected_value,
        )

        if use_model:
            route = self.router.complete(sys_prompt, user_prompt)
            if route.ok:
                # Model output is stored for audit, never trusted as a user fact.
                self.memory.remember(
                    f"Q: {question}\nA: {route.text[:1500]}",
                    kind="thought",
                    domain=domain,
                    source="model",
                    trust=TRUST_UNTRUSTED,
                )
                return BrainResult(
                    mode="model",
                    provider=route.provider,
                    domain=domain,
                    answer=route.text,
                    decision_id=decision_id,
                    approval_id=approval_id,
                )
            fallback = self._local_fallback(question, ctx, recent)
            self.memory.remember(
                f"Fallback Q: {question}",
                kind="fallback",
                domain=domain,
                source="local-fallback",
                trust=TRUST_UNTRUSTED,
            )
            return BrainResult(
                mode="local-fallback",
                provider=route.provider,
                domain=domain,
                answer=fallback,
                decision_id=decision_id,
                approval_id=approval_id,
                error=route.error,
            )

        fallback = self._local_fallback(question, ctx, recent)
        return BrainResult(
            mode="local",
            provider="local-heuristic",
            domain=domain,
            answer=fallback,
            decision_id=decision_id,
            approval_id=approval_id,
        )
