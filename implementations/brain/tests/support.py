"""Shared test helpers for the Brain suite (no network, no real providers)."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from implementations.brain.agents import AgentRegistry, StatusReportAgent  # noqa: E402
from implementations.brain.config import BrainConfig, ProviderSpec  # noqa: E402
from implementations.brain.orchestrator import BrainCore  # noqa: E402
from implementations.brain.router import ModelRouter  # noqa: E402

ALL_CAPABILITIES = ("reasoning", "planning", "coding", "research",
                    "verification", "summarization")


def openai_reply(text: str) -> dict[str, Any]:
    return {"choices": [{"message": {"content": text}}]}


def static_transport(text: str) -> Callable[..., dict[str, Any]]:
    def transport(url: str, payload: dict[str, Any], headers: dict[str, str],
                  timeout: float, max_bytes: int) -> dict[str, Any]:
        return openai_reply(text)
    return transport


class ScriptedTransport:
    """Return queued replies; raise on demand, and record every call."""

    def __init__(self, replies: list[Any]) -> None:
        self.replies = list(replies)
        self.calls: list[str] = []
        self.payloads: list[dict[str, Any]] = []

    def __call__(self, url: str, payload: dict[str, Any], headers: dict[str, str],
                 timeout: float, max_bytes: int) -> dict[str, Any]:
        self.calls.append(url)
        self.payloads.append(payload)
        reply = self.replies.pop(0) if self.replies else "исчерпано"
        if isinstance(reply, Exception):
            raise reply
        return openai_reply(str(reply))


def make_router(transport: Callable[..., dict[str, Any]] | None = None,
                capabilities: tuple[str, ...] = ALL_CAPABILITIES,
                name: str = "fake") -> ModelRouter:
    providers = (
        ProviderSpec(name=name, kind="openai_compatible", model="fake-1",
                     base_url="http://fake.local/v1", capabilities=capabilities),
    )
    return ModelRouter(providers, transport=transport or static_transport("ответ"))


def make_brain(db_path: Path, router: ModelRouter | None = None,
               registry: AgentRegistry | None = None,
               max_parallel: int = 2, max_attempts: int = 2,
               auth_token: str = "test-token",
               db_busy_timeout_ms: int = 30000,
               judge: bool = False,
               allow_replication: bool = False) -> BrainCore:
    providers = router.providers if router is not None else ()
    config = BrainConfig(
        sqlite_path=Path(db_path),
        providers=providers,
        max_parallel=max_parallel,
        max_attempts=max_attempts,
        backoff_seconds=0.0,
        max_tasks_per_run=20,
        max_plan_tasks=6,
        auth_token=auth_token,
        require_auth=True,
        db_busy_timeout_ms=db_busy_timeout_ms,
        judge_enabled=judge,
        allow_replication=allow_replication,
    )
    return BrainCore(config=config, router=router, registry=registry)


def registry_with(*agents: Any) -> AgentRegistry:
    registry = AgentRegistry()
    registry.register(StatusReportAgent())
    for agent in agents:
        registry.register(agent)
    return registry
