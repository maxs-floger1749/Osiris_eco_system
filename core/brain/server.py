from __future__ import annotations

import os
from dataclasses import asdict
from typing import Any, Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from .orchestrator import BrainCore
from .server_auth import AuthError, TokenAuthPolicy
from .staged_runner import StagedExecutionManager
from .voice import VoiceConfig, VoiceEngine

app = FastAPI(title="OSIRIS Unified Brain", version="0.2.0")
brain = BrainCore()
auth_policy = TokenAuthPolicy(allow_dev_loopback=os.getenv("OSIRIS_ALLOW_DEV_LOOPBACK", "0") == "1")
staged_runner = StagedExecutionManager(repo_root=brain.config.root_dir)
voice_engine = VoiceEngine(VoiceConfig(provider="text-fallback"))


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


class StageFileRequest(BaseModel):
    rel_path: str = Field(..., min_length=1)
    content: str
    summary: str = "staged by brain"


class SpeakRequest(BaseModel):
    text: str = Field(..., min_length=1)


def _check_auth(authorization: Optional[str]) -> None:
    try:
        auth_policy.require_bearer(authorization)
    except AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "providers": [p.name for p in brain.config.providers],
        "db": str(brain.config.sqlite_path),
        "auth_configured": bool(auth_policy.resolve_token()),
    }


@app.post("/think")
def think(req: ThinkRequest, authorization: Optional[str] = Header(default=None)) -> dict[str, Any]:
    _check_auth(authorization)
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
def memory(limit: int = 20, domain: str | None = None, authorization: Optional[str] = Header(default=None)) -> dict[str, Any]:
    _check_auth(authorization)
    return {"items": brain.memory.recall(limit=limit, domain=domain)}


@app.get("/approvals")
def approvals(status: str = "pending", limit: int = 50, authorization: Optional[str] = Header(default=None)) -> dict[str, Any]:
    _check_auth(authorization)
    return {"items": brain.memory.list_approvals(status=status, limit=limit)}


@app.post("/decisions/outcome")
def outcome(req: OutcomeRequest, authorization: Optional[str] = Header(default=None)) -> dict[str, str]:
    _check_auth(authorization)
    brain.memory.record_outcome(req.decision_id, req.outcome, req.actual_value)
    return {"status": "recorded"}


@app.get("/proposals")
def list_proposals(authorization: Optional[str] = Header(default=None)) -> dict[str, Any]:
    _check_auth(authorization)
    return {"items": [asdict(p) for p in staged_runner.list_proposals()]}


@app.post("/proposals")
def stage_proposal(req: StageFileRequest, authorization: Optional[str] = Header(default=None)) -> dict[str, Any]:
    _check_auth(authorization)
    try:
        prop = staged_runner.stage_file(req.rel_path, req.content, req.summary)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return asdict(prop)


@app.post("/proposals/{proposal_id}/approve")
def approve_proposal(proposal_id: str, authorization: Optional[str] = Header(default=None)) -> dict[str, Any]:
    _check_auth(authorization)
    try:
        prop = staged_runner.approve(proposal_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Unknown proposal: {proposal_id}") from exc
    return asdict(prop)


@app.post("/proposals/{proposal_id}/run")
def run_proposal(proposal_id: str, authorization: Optional[str] = Header(default=None)) -> dict[str, Any]:
    _check_auth(authorization)
    try:
        prop = staged_runner.run_approved(proposal_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Unknown proposal: {proposal_id}") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return asdict(prop)


@app.post("/voice/speak")
def voice_speak(req: SpeakRequest, authorization: Optional[str] = Header(default=None)) -> dict[str, Any]:
    _check_auth(authorization)
    reply = voice_engine.speak(req.text)
    return asdict(reply)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "core.brain.server:app",
        host=os.getenv("BRAIN_HOST", "127.0.0.1"),
        port=int(os.getenv("BRAIN_PORT", "8090")),
    )
