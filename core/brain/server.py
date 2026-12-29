from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel, Field

from .orchestrator import BrainCore

app = FastAPI(title="OSIRIS Unified Brain", version="0.1.0")
brain = BrainCore()


class ThinkRequest(BaseModel):
    question: str = Field(..., min_length=1)
    domain: str = "general"
    context: dict[str, Any] = Field(default_factory=dict)
    persona_hint: str = ""
    use_model: bool = True
    expected_value: float = 0.0


class OutcomeRequest(BaseModel):
    decision_id: int
    outcome: str
    actual_value: float | None = None


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "providers": [p.name for p in brain.config.providers],
        "db": str(brain.config.sqlite_path),
    }


@app.post("/think")
def think(req: ThinkRequest) -> dict[str, Any]:
    res = brain.think(
        question=req.question,
        domain=req.domain,
        context=req.context,
        persona_hint=req.persona_hint,
        use_model=req.use_model,
        expected_value=req.expected_value,
    )
    return res.to_dict()


@app.get("/memory")
def memory(limit: int = 20, domain: str | None = None) -> dict[str, Any]:
    return {"items": brain.memory.recall(limit=limit, domain=domain)}


@app.get("/approvals")
def approvals(status: str = "pending", limit: int = 50) -> dict[str, Any]:
    return {"items": brain.memory.list_approvals(status=status, limit=limit)}


@app.post("/decisions/outcome")
def outcome(req: OutcomeRequest) -> dict[str, str]:
    brain.memory.record_outcome(req.decision_id, req.outcome, req.actual_value)
    return {"status": "recorded"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "core.brain.server:app",
        host=os.getenv("BRAIN_HOST", "127.0.0.1"),
        port=int(os.getenv("BRAIN_PORT", "8090")),
    )
