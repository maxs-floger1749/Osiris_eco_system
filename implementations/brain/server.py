"""HTTP boundary for the unified Brain: token auth, project scoping, approvals."""
from __future__ import annotations

import os
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from .guard import constant_time_token_match
from .orchestrator import BrainCore
from .store import (
    ApprovalRequired,
    LeaseError,
    ProjectMismatch,
    ProjectNotFound,
    StoreError,
    TaskNotFound,
)
from .sync import SyncConflict

app = FastAPI(title="OSIRIS Unified Brain", version="0.2.0")
_brain: BrainCore | None = None


def get_brain() -> BrainCore:
    """Lazily build the single Brain instance used by the API."""
    global _brain
    if _brain is None:
        _brain = BrainCore()
        _brain.ensure_project("general", "General")
    return _brain


def set_brain(brain: BrainCore | None) -> None:
    """Replace the process-wide Brain (used by tests and embedded callers)."""
    global _brain
    _brain = brain


def require_token(
    x_osiris_token: str | None = Header(default=None, alias="X-Osiris-Token"),
    authorization: str | None = Header(default=None),
    brain: BrainCore = Depends(get_brain),
) -> BrainCore:
    config = brain.config
    if not config.require_auth:
        return brain
    if not config.auth_token:
        raise HTTPException(status_code=503,
                            detail="OSIRIS_BRAIN_TOKEN is not configured; API is closed")
    provided = x_osiris_token
    if not provided and authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:]
    if not constant_time_token_match(provided, config.auth_token):
        raise HTTPException(status_code=401, detail="invalid or missing API token")
    return brain


def _translate(exc: Exception) -> HTTPException:
    """Map domain failures onto stable HTTP status codes."""
    if isinstance(exc, (ProjectMismatch, ApprovalRequired, LeaseError)):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, (ProjectNotFound, TaskNotFound, KeyError)):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, StoreError):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=500, detail="internal brain error")


class ThinkRequest(BaseModel):
    question: str = Field(..., min_length=1)
    domain: str = "general"
    context: dict[str, Any] = Field(default_factory=dict)
    persona_hint: str = ""
    use_model: bool = True
    expected_value: float = 0.0
    project_id: str = "general"


class OutcomeRequest(BaseModel):
    decision_id: int
    outcome: str
    actual_value: float | None = None


class ProjectRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    name: str = ""


class GoalRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    goal: str = Field(..., min_length=1)
    use_model: bool = True
    idempotency_key: str | None = Field(default=None, max_length=128)


class SpecRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    kind: str = Field(..., pattern="^(requirement|constraint|rejected_option)$")
    title: str = Field(..., min_length=1, max_length=500)
    detail: str = Field(default="", max_length=4000)


class SpecStatusRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    record_id: int = Field(..., ge=1)
    status: str = Field(..., min_length=1, max_length=32)


class RunRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    max_parallel: int | None = Field(default=None, ge=1, le=32)
    max_tasks: int | None = Field(default=None, ge=1, le=1000)


class ApprovalDecisionRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    approval_id: str = Field(..., min_length=1)
    approved: bool
    decided_by: str = Field(..., min_length=1)
    note: str = ""


class PauseRequest(BaseModel):
    paused: bool
    actor: str = "operator"


class DeleteMemoryRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    actor: str = Field(..., min_length=1)
    confirm: bool = False


class SyncDeviceRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    device_id: str = Field(..., min_length=1, max_length=128)
    revoke: bool = False


class SyncApplyRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    doc_id: str = Field(..., min_length=1, max_length=128)
    device_id: str = Field(..., min_length=1, max_length=128)
    base_revision: int = Field(..., ge=0)
    payload: Any = None
    op_id: str = Field(..., min_length=1, max_length=128)


class SyncResolveRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    doc_id: str = Field(..., min_length=1, max_length=128)
    device_id: str = Field(..., min_length=1, max_length=128)
    op_id: str = Field(..., min_length=1, max_length=128)
    resolution: str = Field(..., pattern="^(server|client)$")


class SyncOutboxFlushRequest(BaseModel):
    device_id: str = Field(default="", max_length=128)


class SyncOutboxOpRequest(BaseModel):
    op_id: str = Field(..., min_length=1, max_length=128)
    base_revision: int | None = Field(default=None, ge=0)


@app.get("/health")
def health(brain: BrainCore = Depends(get_brain)) -> dict[str, Any]:
    return {
        "status": "ok",
        "providers": [p.name for p in brain.config.providers],
        "provider_health": brain.router.health_snapshot(),
        "db": str(brain.config.sqlite_path),
        "max_parallel": brain.config.max_parallel,
        "paused": brain.store.is_paused(),
        "auth_required": brain.config.require_auth,
        "sandbox": (sorted(brain.sandbox.allowlist)
                    if brain.sandbox is not None else []),
    }


@app.post("/think")
def think(req: ThinkRequest,
          brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    brain.ensure_project(req.project_id)
    res = brain.think(
        question=req.question,
        domain=req.domain,
        context=req.context,
        persona_hint=req.persona_hint,
        use_model=req.use_model,
        expected_value=req.expected_value,
        project_id=req.project_id,
    )
    return res.to_dict()


@app.post("/projects")
def create_project(req: ProjectRequest,
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.ensure_project(req.project_id, req.name)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/projects/{project_id}/status")
def project_status(project_id: str,
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.project_status(project_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/goals")
def submit_goal(req: GoalRequest,
                brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.submit_goal(req.project_id, req.goal, use_model=req.use_model,
                                 idempotency_key=req.idempotency_key)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/spec")
def add_spec(req: SpecRequest,
             brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        record_id = brain.add_spec(req.project_id, req.kind, req.title, req.detail)
    except Exception as exc:
        raise _translate(exc) from exc
    return {"project_id": req.project_id, "kind": req.kind, "record_id": record_id}


@app.get("/spec")
def list_spec(project_id: str = Query(..., min_length=1),
              kind: str | None = Query(default=None),
              brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"items": brain.project_spec(project_id, kind=kind)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/spec/status")
def set_spec_status(req: SpecStatusRequest,
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.set_spec_status(req.project_id, req.record_id, req.status)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/metrics")
def metrics(project_id: str = Query(..., min_length=1),
            brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.metrics(project_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/run")
def run_tasks(req: RunRequest,
              brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.run(req.project_id, max_parallel=req.max_parallel,
                         max_tasks=req.max_tasks)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/tasks")
def tasks(project_id: str = Query(..., min_length=1),
          brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"items": brain.store.list_tasks(project_id)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/memory")
def memory(limit: int = 20, project_id: str = "general",
           kind: str | None = None,
           brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        brain.store.get_project(project_id)
        return {"items": brain.memory.recall(limit=limit, project_id=project_id,
                                             kind=kind)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/approvals")
def approvals(status: str = "pending", limit: int = 50,
              project_id: str = "general",
              brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"items": brain.store.list_approvals(project_id, status=status,
                                                    limit=limit)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/approvals/decide")
def decide_approval(req: ApprovalDecisionRequest,
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.approve(req.project_id, req.approval_id, req.approved,
                             req.decided_by, req.note)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/runtime/pause")
def set_pause(req: PauseRequest,
              brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.pause(req.paused, req.actor)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/export")
def export_project(project_id: str = Query(..., min_length=1),
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.export_project(project_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/memory/delete")
def delete_memory(req: DeleteMemoryRequest,
                  brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    if not req.confirm:
        raise HTTPException(status_code=400,
                            detail="confirmation is required to delete project memory")
    try:
        return brain.delete_project_data(req.project_id, req.actor)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/decisions/outcome")
def outcome(req: OutcomeRequest,
            brain: BrainCore = Depends(require_token)) -> dict[str, str]:
    try:
        brain.memory.record_outcome(req.decision_id, req.outcome, req.actual_value)
    except Exception as exc:
        raise _translate(exc) from exc
    return {"status": "recorded"}


@app.post("/sync/devices")
def sync_device(req: SyncDeviceRequest,
                brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        if req.revoke:
            return brain.sync.revoke_device(req.device_id)
        return brain.sync.register_device(req.device_id, req.project_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/sync/documents")
def sync_documents(project_id: str = Query(..., min_length=1),
                   doc_id: str | None = Query(default=None),
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        if doc_id:
            return brain.sync.get(project_id, doc_id)
        return {"documents": brain.sync.list_documents(project_id)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/sync/apply")
def sync_apply(req: SyncApplyRequest,
               brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.sync.apply(req.project_id, req.doc_id, req.device_id,
                                base_revision=req.base_revision,
                                payload=req.payload, op_id=req.op_id).to_dict()
    except SyncConflict as exc:
        raise HTTPException(
            status_code=409,
            detail={"message": str(exc),
                    "server_revision": exc.server_revision,
                    "server_payload": exc.server_payload}) from exc
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/sync/resolve")
def sync_resolve(req: SyncResolveRequest,
                 brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.sync.resolve(req.project_id, req.doc_id, req.device_id,
                                  op_id=req.op_id,
                                  resolution=req.resolution).to_dict()
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/sync/outbox")
def sync_outbox(device_id: str | None = Query(default=None),
                brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"pending": brain.outbox.pending(device_id)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/sync/outbox/flush")
def sync_outbox_flush(req: SyncOutboxFlushRequest,
                      brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.outbox.flush(brain.sync, device_id=req.device_id or None)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/sync/outbox/retry")
def sync_outbox_retry(req: SyncOutboxOpRequest,
                      brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.outbox.retry(req.op_id, base_revision=req.base_revision)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/sync/outbox/discard")
def sync_outbox_discard(req: SyncOutboxOpRequest,
                        brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.outbox.discard(req.op_id)
    except Exception as exc:
        raise _translate(exc) from exc


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "implementations.brain.server:app",
        host=os.getenv("BRAIN_HOST", "127.0.0.1"),
        port=int(os.getenv("BRAIN_PORT", "8090")),
    )
