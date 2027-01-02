"""HTTP boundary for the unified Brain: token auth, project scoping, approvals."""
from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import json
import os
from typing import Any, AsyncIterator

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import (JSONResponse, PlainTextResponse,
                               StreamingResponse)
from pydantic import BaseModel, Field

from .catalog import Capability, CatalogStateError
from .companion import ConsentError, MedicalBoundaryError
from .ecosystem import ProjectManifest
from .vault import VaultDenied, VaultError, VaultUnavailable
from .tools import ToolError, ToolSpec
from .guard import constant_time_token_match
from .github import GitHubDenied, GitHubError, GitHubTransportError
from .graph import GraphError
from . import monitoring
from .ratelimit import RateLimiter
from .replay import reconcile
from .science import evaluate
from .resources import ResourceBlocked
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


_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def require_token(
    request: Request,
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
    if constant_time_token_match(provided, config.auth_token):
        return brain
    for token in config.readonly_tokens:
        if constant_time_token_match(provided, token):
            if request.method not in _SAFE_METHODS:
                raise HTTPException(
                    status_code=403,
                    detail="read-only token: this endpoint needs the admin token")
            return brain
    raise HTTPException(status_code=401, detail="invalid or missing API token")


def _decode_body(value: str) -> bytes:
    """Decode a base64 request body, refusing anything that is not base64."""
    try:
        return base64.b64decode(str(value).encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
        raise ValueError("plaintext_b64 is not valid base64") from exc


def _translate(exc: Exception) -> HTTPException:
    """Map domain failures onto stable HTTP status codes."""
    if isinstance(exc, (ProjectMismatch, ApprovalRequired, LeaseError, PermissionError)):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, CatalogStateError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, ConsentError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, MedicalBoundaryError):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, GitHubDenied):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, GitHubTransportError):
        return HTTPException(status_code=502, detail=str(exc))
    if isinstance(exc, (GitHubError, GraphError)):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, ResourceBlocked):
        return HTTPException(status_code=503, detail=str(exc))
    if isinstance(exc, VaultDenied):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, VaultUnavailable):
        return HTTPException(status_code=503, detail=str(exc))
    if isinstance(exc, VaultError):
        return HTTPException(status_code=502, detail=str(exc))
    if isinstance(exc, ToolError):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, (ProjectNotFound, TaskNotFound, KeyError)):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, StoreError):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=500, detail="internal brain error")


class VaultApprovalRequest(BaseModel):
    project_id: str
    action: str
    purpose: str
    notes: str = ""
    ttl_seconds: int | None = None


class VaultSealRequest(BaseModel):
    project_id: str
    approval_id: str
    purpose: str
    plaintext_b64: str = Field(max_length=4_000_000)
    aad: dict[str, Any] | None = None


class VaultOpenRequest(BaseModel):
    project_id: str
    approval_id: str
    purpose: str
    envelope: dict[str, Any]
    aad: dict[str, Any] | None = None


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


class CalculateRequest(BaseModel):
    expression: str = Field(..., min_length=1, max_length=400)
    to: str = Field(default="", max_length=64)


class DecisionRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    decision: str = Field(..., min_length=1, max_length=2000)
    reason: str = Field(default="", max_length=4000)
    alternatives: str = Field(default="", max_length=4000)
    rationale: str = Field(default="", max_length=4000)
    supersedes: int | None = Field(default=None, ge=1)


class SpecStatusRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    record_id: int = Field(..., ge=1)
    status: str = Field(..., min_length=1, max_length=32)


class RunRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    max_parallel: int | None = Field(default=None, ge=1, le=32)
    max_tasks: int | None = Field(default=None, ge=1, le=1000)
    max_seconds: float | None = Field(default=None, gt=0, le=86400)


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
    issue_token: bool = False
    revoke_token: bool = False
    ttl_seconds: int = Field(default=30 * 24 * 3600, ge=60, le=365 * 24 * 3600)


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


class EcosystemCheckRequest(BaseModel):
    domain: str = Field(..., min_length=1, max_length=32)
    kind: str = Field(..., min_length=1, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)


class EcosystemManifestRequest(BaseModel):
    manifest: dict[str, Any]
    replace: bool = False


class SyncPublishRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    device_id: str = Field(..., min_length=1, max_length=128)
    doc_ids: list[str] | None = None


class SyncImportRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    doc_id: str = Field(..., min_length=1, max_length=128)
    device_id: str = Field(..., min_length=1, max_length=128)
    base_revision: int = Field(..., ge=0)
    op_id: str = Field(..., min_length=1, max_length=128)
    payload: Any = None


class SyncOutboxFlushRequest(BaseModel):
    device_id: str = Field(default="", max_length=128)


class SyncOutboxOpRequest(BaseModel):
    op_id: str = Field(..., min_length=1, max_length=128)
    base_revision: int | None = Field(default=None, ge=0)


class CancelTaskRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    task_id: str = Field(..., min_length=1, max_length=128)
    note: str = Field(default="", max_length=2000)


class CapabilityRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=64)
    kind: str = Field(..., pattern="^(tool|skill|agent|provider)$")
    version: str = Field(..., min_length=1, max_length=64)
    license: str = Field(..., min_length=1, max_length=64)
    source_url: str = Field(..., min_length=1, max_length=512)
    entrypoint: list[str] = Field(default_factory=list, max_length=64)
    description: str = Field(default="", max_length=4000)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    evaluated_at: str = Field(default="", max_length=10)
    price_model: str = Field(default="unknown", pattern="^(free|paid|unknown)$")
    monthly_cost_usd: float = Field(default=0.0, ge=0.0)
    quota_note: str = Field(default="", max_length=500)
    reliability: float = Field(default=0.5, ge=0.0, le=1.0)


class ToolRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=64)
    description: str = Field(..., min_length=1, max_length=2000)
    argv: list[str] = Field(..., min_length=1, max_length=64)
    actions: list[str] = Field(default_factory=lambda: ["run"], max_length=32)
    projects: list[str] = Field(default_factory=lambda: ["*"], max_length=64)
    parameters: list[str] = Field(default_factory=list, max_length=32)
    requires_approval: bool = True
    timeout_seconds: int = Field(default=30, ge=1, le=3600)


class ToolRunRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    name: str = Field(..., min_length=2, max_length=64)
    action: str = Field(default="run", min_length=1, max_length=64)
    values: dict[str, str] = Field(default_factory=dict)
    approval_id: str = Field(default="", max_length=128)


class GatedActionRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    action: str = Field(..., min_length=2, max_length=64)
    details: dict[str, Any] = Field(default_factory=dict)
    required_approvals: int = Field(default=1, ge=1, le=10)
    approval_id: str = Field(default="", max_length=128)
    ttl_seconds: int = Field(default=86400, ge=60, le=2_592_000)
    requested_by: str = Field(default="", max_length=128)


class GitHubScopeRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    repos: list[str] = Field(..., min_length=1, max_length=32)
    write: bool = False


class GitHubCallRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    operation: str = Field(..., min_length=3, max_length=64)
    repo: str = Field(..., min_length=3, max_length=200)
    params: dict[str, Any] = Field(default_factory=dict)
    approval_id: str = Field(default="", max_length=128)


class WorkspaceRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    domain: str = Field(..., min_length=1, max_length=64)
    task_id: str = Field(..., min_length=1, max_length=64)
    purpose: str = Field(..., min_length=4, max_length=500)
    source: str = Field(default="", max_length=1024)
    patch: str = Field(default="", max_length=262_144)
    message: str = Field(default="", max_length=500)
    run_tests: bool = True
    keep: bool = False
    approval_id: str = Field(default="", max_length=128)
    ttl_seconds: int = Field(default=86400, ge=60, le=2_592_000)


class WorkspaceRunRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    approval_id: str = Field(..., min_length=1, max_length=128)


class GraphRequest(BaseModel):
    nodes: list[dict[str, Any]] = Field(..., min_length=1, max_length=50)
    run: bool = False
    projects: list[str] = Field(default_factory=list, max_length=32)
    max_rounds: int = Field(default=8, ge=1, le=32)


class GraphRunRequest(BaseModel):
    projects: list[str] = Field(..., min_length=1, max_length=32)
    max_rounds: int = Field(default=8, ge=1, le=32)


class ContextRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    key: str = Field(..., min_length=1, max_length=64)
    value: str = Field(..., max_length=16_384)


class DeliveryRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    domain: str = Field(..., min_length=1, max_length=64)
    task_id: str = Field(..., min_length=1, max_length=64)
    purpose: str = Field(..., min_length=4, max_length=500)
    title: str = Field(..., min_length=3, max_length=200)
    body: str = Field(default="", max_length=60_000)
    base: str = Field(default="", max_length=128)
    source: str = Field(default="", max_length=1024)
    patch: str = Field(..., min_length=1, max_length=262_144)
    message: str = Field(default="", max_length=500)
    push_remote: str = Field(default="", max_length=1024)
    approval_id: str = Field(default="", max_length=128)
    ttl_seconds: int = Field(default=86400, ge=60, le=2_592_000)


class DeliveryRunRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    approval_id: str = Field(..., min_length=1, max_length=128)


class CapabilityTrialRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    name: str = Field(..., min_length=2, max_length=64)
    approval_id: str = Field(default="", max_length=128)


class CapabilityApproveRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=64)
    note: str = Field(default="", max_length=2000)


class ClaimRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    text: str = Field(..., min_length=1, max_length=4000)
    kind: str = Field(default="fact", max_length=32)
    source_url: str = Field(default="", max_length=512)
    source_date: str = Field(default="", max_length=32)
    method: str = Field(default="", max_length=2000)
    inputs: list[str] = Field(default_factory=list, max_length=64)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class SourceRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    url: str = Field(..., min_length=1, max_length=1024)
    title: str = Field(default="", max_length=300)
    kind: str = Field(default="web", max_length=40)
    text: str = Field(..., min_length=1, max_length=64 * 1024)


class BriefRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    question: str = Field(..., min_length=1, max_length=2000)


class FindingRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    brief_id: str = Field(..., min_length=1, max_length=64)
    statement: str = Field(..., min_length=1, max_length=4000)
    kind: str = Field(default="sourced", max_length=32)
    quote: str = Field(default="", max_length=2000)
    cite: list[str] = Field(default_factory=list, max_length=8)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    basis: str = Field(default="", max_length=2000)
    expression: str = Field(default="", max_length=200)
    value: str = Field(default="", max_length=100)


class SimulationRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    adapter: str = Field(..., min_length=1, max_length=64)
    parameters: dict[str, Any] = Field(default_factory=dict)


class ScenarioRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    scenario: dict[str, Any] = Field(..., description="the scenario definition")


class ProposalRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    kind: str = Field(default="self_modification", max_length=32)
    title: str = Field(..., min_length=1, max_length=200)
    rationale: str = Field(..., min_length=1, max_length=4000)
    files: list[str] = Field(..., min_length=1, max_length=40)
    change_summary: str = Field(default="", max_length=4000)
    requested_by: str = Field(..., min_length=1, max_length=128)


class ProposalDecisionRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    by: str = Field(..., min_length=1, max_length=128)
    scenario_run_id: str = Field(default="", max_length=64)
    reason: str = Field(default="", max_length=2000)


class SpecDraftRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    goal: str = Field(..., min_length=1, max_length=4000)


class PackCalculationRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    values: dict[str, str] = Field(default_factory=dict)
    title: str = Field(default="", max_length=200)
    notebook_id: str | None = Field(default=None, max_length=128)


class NotebookRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    title: str = Field(..., min_length=1, max_length=200)
    notebook_id: str | None = Field(default=None, max_length=128)
    steps: list[dict[str, Any]] = Field(..., min_length=1)


class DialogueQuestionRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    question: str = Field(..., min_length=1, max_length=2000)
    because: str = Field(default="", max_length=1000)
    options: list[dict[str, str]] = Field(default_factory=list)


class DialogueAnswerRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    answer: str = Field(..., min_length=1, max_length=4000)
    chosen: str | None = Field(default=None, max_length=60)
    reason: str = Field(default="", max_length=2000)


class SpecEditRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    add: list[dict[str, Any]] = Field(default_factory=list)
    update: dict[str, dict[str, Any]] = Field(default_factory=dict)
    drop: list[str] = Field(default_factory=list)


class CriterionRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    evidence: dict[str, Any] = Field(default_factory=dict)
    met: bool = True
    note: str = Field(default="", max_length=500)


class ClaimVerifyRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=128)
    claim_id: int = Field(..., ge=1)
    by: str = Field(..., min_length=1, max_length=128)
    evidence: str = Field(..., min_length=1, max_length=4000)


# Cheap read-only endpoints that monitors hit continuously: throttling them would
# turn a scrape storm into a false outage.
_RATE_LIMIT_EXEMPT = {"/health", "/healthz", "/metrics.prom"}


def _limiter_for(brain: BrainCore) -> RateLimiter:
    """One limiter per configured rate, rebuilt when the configuration changes."""
    wanted = (brain.config.rate_limit_per_minute, brain.config.rate_limit_burst)
    cached = getattr(app.state, "limiter", None)
    if cached is None or getattr(app.state, "limiter_config", None) != wanted:
        cached = RateLimiter(wanted[0], burst=wanted[1] or None)
        app.state.limiter = cached
        app.state.limiter_config = wanted
    return cached


def _client_key(request: Any) -> str:
    token = (request.headers.get("x-osiris-token") or "").strip()
    if not token:
        authorization = (request.headers.get("authorization") or "").strip()
        if authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
    if token:
        return "token:" + hashlib.blake2b(token.encode("utf-8"),
                                         digest_size=16).hexdigest()
    client = getattr(request, "client", None)
    return "ip:" + (getattr(client, "host", "") or "unknown")


@app.middleware("http")
async def rate_limit(request: Any, call_next: Any) -> Any:
    brain = get_brain()
    limiter = _limiter_for(brain)
    if limiter.enabled and request.url.path not in _RATE_LIMIT_EXEMPT:
        allowed, retry_after = limiter.allow(_client_key(request))
        if not allowed:
            return JSONResponse(
                {"detail": "rate limit exceeded",
                 "limit_per_minute": limiter.per_minute},
                status_code=429,
                headers={"Retry-After": str(max(1, int(retry_after + 0.5)))})
    return await call_next(request)


@app.get("/healthz")
def healthz(brain: BrainCore = Depends(get_brain)) -> dict[str, Any]:
    """Fleet-wide health: every project plus a verdict for the monitor."""
    return monitoring.snapshot(brain)


@app.get("/alerts")
def alerts(brain: BrainCore = Depends(get_brain)) -> dict[str, Any]:
    """Thresholds that fired, with a verdict for the on-call operator."""
    return monitoring.alerts(brain)


@app.get("/metrics.prom", response_class=PlainTextResponse)
def metrics_prom(brain: BrainCore = Depends(get_brain)) -> PlainTextResponse:
    """Prometheus text exposition of the per-project metrics."""
    return PlainTextResponse(monitoring.prometheus(brain),
                             media_type=monitoring.TEXT_CONTENT_TYPE)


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
        "resources": brain.resources().to_dict(),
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


@app.get("/projects/{project_id}/audit")
def project_audit(project_id: str,
                  brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    """Replay the project's events and report where they disagree with the rows."""
    try:
        brain.store.get_project(project_id)
        return reconcile(brain.store, project_id)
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


@app.post("/calculate")
def calculate(req: CalculateRequest) -> dict[str, Any]:
    """Evaluate an expression with units. Unauthenticated like `/health`: it
    touches no state, no model and no filesystem."""
    try:
        quantity = evaluate(req.expression)
        if req.to:
            quantity = quantity.to(req.to)
        return {"value": quantity.value, "unit": quantity.unit.symbol,
                "expression": req.expression}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/decisions")
def record_decision(req: DecisionRequest,
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"decision_id": brain.record_decision(
            req.project_id, req.decision, reason=req.reason,
            alternatives=req.alternatives, rationale=req.rationale,
            supersedes=req.supersedes)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/projects/{project_id}/decisions")
def list_decisions(project_id: str, limit: int = Query(50, ge=1, le=500),
                   standing_only: bool = Query(False),
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.decisions(project_id, limit=limit,
                               include_superseded=not standing_only)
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
                         max_tasks=req.max_tasks, max_seconds=req.max_seconds)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/tasks")
def tasks(project_id: str = Query(..., min_length=1),
          brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"items": brain.store.list_tasks(project_id)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/tasks/cancel")
def cancel_task(req: CancelTaskRequest,
                brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.cancel_task(req.project_id, req.task_id, note=req.note)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/progress")
def progress(project_id: str = Query(..., min_length=1),
             brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.progress_report(project_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/capabilities")
def capabilities(kind: str | None = Query(default=None),
                 status: str | None = Query(default=None),
                 brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"items": brain.capabilities(kind=kind, status=status)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/capabilities")
def register_capability(req: CapabilityRequest,
                        brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        capability = Capability(
            name=req.name, kind=req.kind, version=req.version,
            license=req.license, source_url=req.source_url,
            entrypoint=tuple(req.entrypoint), description=req.description,
            confidence=req.confidence, evaluated_at=req.evaluated_at,
            price_model=req.price_model, monthly_cost_usd=req.monthly_cost_usd,
            quota_note=req.quota_note, reliability=req.reliability)
        return brain.register_capability(capability)
    except Exception as exc:
        raise _translate(exc) from exc


class ProviderDiscoveryRequest(BaseModel):
    license_name: str = Field(..., min_length=1, max_length=200)
    price_model: str = Field(default="unknown", max_length=16)
    monthly_cost_usd: float = Field(default=0.0, ge=0.0)
    quota_note: str = Field(default="", max_length=500)


@app.get("/providers/{name}/models")
def provider_models(name: str,
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.provider_models(name)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/providers/{name}/discover")
def discover_provider_models(name: str, req: ProviderDiscoveryRequest,
                             brain: BrainCore = Depends(require_token)
                             ) -> dict[str, Any]:
    try:
        return brain.discover_provider_models(
            name, license_name=req.license_name,
            price_model=req.price_model,
            monthly_cost_usd=req.monthly_cost_usd,
            quota_note=req.quota_note)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/catalog/reliability")
def sync_reliability(provider: str = Query(default=""),
                     brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.sync_model_reliability(provider or None)
    except Exception as exc:
        raise _translate(exc) from exc


class EvaProfileRequest(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    language: str | None = Field(default=None, max_length=16)
    voice: str | None = Field(default=None, max_length=120)
    warmth: float | None = Field(default=None, ge=0.0, le=1.0)
    initiative: float | None = Field(default=None, ge=0.0, le=1.0)
    memory_preference: str | None = Field(default=None, max_length=16)


class RetentionApplyRequest(BaseModel):
    project_id: str
    days: int = Field(default=365, ge=1, le=36500)
    confirm: bool = False
    archive_dir: str = ""


class EvaImportRequest(BaseModel):
    project_id: str
    observations: list[dict[str, Any]]
    dry_run: bool = False


class EvaConsentRequest(BaseModel):
    purpose: str = Field(..., min_length=1, max_length=64)
    granted: bool = True
    scope: str = Field(default="", max_length=200)


class EvaObservationRequest(BaseModel):
    kind: str = Field(..., min_length=1, max_length=64)
    value: float
    unit: str = Field(..., min_length=1, max_length=32)
    measured_at: str = Field(..., min_length=4, max_length=40)
    source: str = Field(default="device", max_length=16)
    quality: str = Field(default="", max_length=120)
    note: str = Field(default="", max_length=500)


class EvaAskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)


class EvaDeleteRequest(BaseModel):
    confirm: bool = False


@app.get("/research/briefs/{brief_id}/analyst")
def analyst_brief(brief_id: str, project_id: str = Query(...),
                  stale_days: int = Query(default=90, ge=1, le=3650),
                  brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.analyst_brief(project_id, brief_id, stale_days=stale_days)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/eva/profile")
def eva_profile(project_id: str = Query(...),
                brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.eva_profile(project_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/eva/profile")
def eva_configure(req: EvaProfileRequest, project_id: str = Query(...),
                  brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.configure_eva(project_id, **req.model_dump(exclude_none=True))
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/eva/consent")
def eva_consent_list(project_id: str = Query(...),
                     brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.eva_consent(project_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/eva/consent")
def eva_consent_change(req: EvaConsentRequest, project_id: str = Query(...),
                       brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.eva_consent(project_id, req.purpose, grant=req.granted,
                                 revoke=not req.granted, scope=req.scope)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/eva/observations")
def eva_observation(req: EvaObservationRequest,
                    project_id: str = Query(...),
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.record_health_observation(project_id, req.model_dump())
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/eva/import")
def eva_import(request: EvaImportRequest,
               brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.import_health_samples(request.project_id,
                                           request.observations,
                                           dry_run=request.dry_run)
    except Exception as exc:
        raise _translate(exc) from exc


class MoneyEntryRequest(BaseModel):
    project_id: str
    kind: str
    amount: float
    currency: str = "RUB"
    note: str = ""
    occurred: str = ""


@app.post("/money/entries")
def money_entry(request: MoneyEntryRequest,
                brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.record_money(request.project_id, request.kind,
                                  request.amount, currency=request.currency,
                                  note=request.note, occurred=request.occurred)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/snapshots")
def capture_snapshot(projects: str = Query(default=""),
                     budget: float | None = Query(default=None, ge=0),
                     currency: str = Query(default="RUB", min_length=1,
                                          max_length=8),
                     brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    chosen = [item.strip() for item in projects.split(",") if item.strip()]
    try:
        return monitoring.capture(brain, chosen or None, budget=budget,
                                  currency=currency)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/snapshots")
def list_snapshots(days: int | None = Query(default=None, ge=1, le=3650),
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"snapshots": monitoring.captures(brain, days=days),
                "status": monitoring.captures_status(brain)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/snapshots/trend")
def snapshot_trend(days: int = Query(default=30, ge=1, le=3650),
                   project_id: str | None = Query(default=None),
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return monitoring.trend(brain, days=days, project_id=project_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/snapshots/verify")
def verify_snapshots(brain: BrainCore = Depends(require_token)
                     ) -> dict[str, Any]:
    try:
        return monitoring.verify_captures(brain)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/snapshots/prune")
def prune_snapshots(keep_days: float = Query(..., ge=0),
                    brain: BrainCore = Depends(require_token)
                    ) -> dict[str, Any]:
    try:
        return monitoring.prune_captures(brain, keep_days=keep_days)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/dashboard")
def dashboard(projects: str = Query(default=""),
              budget: float | None = Query(default=None, ge=0),
              currency: str = Query(default="RUB", min_length=1, max_length=8),
              history_days: int = Query(default=7, ge=1, le=365),
              brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    chosen = [item.strip() for item in projects.split(",") if item.strip()]
    try:
        return monitoring.dashboard(brain, chosen or None, budget=budget,
                                    currency=currency,
                                    history_days=history_days)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/overview")
def overview(project_id: str = Query(...),
             budget: float | None = Query(default=None, ge=0),
             currency: str = Query(default="RUB", min_length=1, max_length=8),
             days: int = Query(default=365, ge=1, le=36500),
             brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return monitoring.overview(brain, project_id, budget=budget,
                                   currency=currency, days=days)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/budget")
def budget(project_id: str = Query(...),
           budget: float | None = Query(default=None, ge=0),
           currency: str = Query(default="RUB", min_length=1, max_length=8),
           brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.budget(project_id, budget, currency=currency)
    except Exception as exc:
        raise _translate(exc) from exc


class OntologyTypeRequest(BaseModel):
    project_id: str
    type_name: str
    properties: dict[str, dict[str, Any]]
    description: str = ""


class OntologyObjectRequest(BaseModel):
    project_id: str
    type_name: str
    business_key: str
    properties: dict[str, Any] = {}
    markings: list[str] = []
    source_id: str = ""
    merge: bool = False


class OntologyLinkRequest(BaseModel):
    project_id: str
    link_name: str
    from_object: str
    to_object: str


class OntologyActionRequest(BaseModel):
    project_id: str
    action_name: str
    target_type: str
    description: str = ""
    requires_approval: bool = True


class OntologyApplyRequest(BaseModel):
    project_id: str
    action_name: str
    object_id: str
    patch: dict[str, Any]
    approval_id: str | None = None
    requested_by: str = ""


class OntologyMarkingRequest(BaseModel):
    project_id: str
    marking: str
    grant: bool = True


@app.post("/ontology/types")
def ontology_type(request: OntologyTypeRequest,
                  brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.ontology_define_object_type(
            request.project_id, request.type_name, request.properties,
            description=request.description)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/ontology/types")
def ontology_types(project_id: str = Query(...),
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"object_types": brain.ontology_object_types(project_id)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/ontology/objects")
def ontology_object_put(request: OntologyObjectRequest,
                        brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.ontology_put_object(
            request.project_id, request.type_name, request.business_key,
            request.properties, markings=request.markings,
            source_id=request.source_id, merge=request.merge)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/ontology/objects")
def ontology_objects(project_id: str = Query(...),
                     type_name: str | None = Query(default=None),
                     brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.ontology_objects(project_id, type_name)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/ontology/object")
def ontology_object(project_id: str = Query(...), object_id: str = Query(...),
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.ontology_object(project_id, object_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/ontology/links")
def ontology_link(request: OntologyLinkRequest,
                  brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.ontology_link_objects(request.project_id,
                                           request.link_name,
                                           request.from_object,
                                           request.to_object)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/ontology/traverse")
def ontology_traverse(project_id: str = Query(...), object_id: str = Query(...),
                      depth: int = Query(default=1),
                      brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.ontology_traverse(project_id, object_id, depth=depth)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/ontology/actions")
def ontology_action(request: OntologyActionRequest,
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.ontology_define_action(
            request.project_id, request.action_name, request.target_type,
            description=request.description,
            requires_approval=request.requires_approval)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/ontology/actions/apply")
def ontology_apply(request: OntologyApplyRequest,
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.ontology_apply_action(
            request.project_id, request.action_name, request.object_id,
            request.patch, approval_id=request.approval_id,
            requested_by=request.requested_by)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/ontology/markings")
def ontology_marking(request: OntologyMarkingRequest,
                     brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        if request.grant:
            return brain.ontology_grant_marking(request.project_id,
                                                request.marking)
        return brain.ontology_revoke_marking(request.project_id,
                                             request.marking)
    except Exception as exc:
        raise _translate(exc) from exc


class OntologyFunctionRequest(BaseModel):
    project_id: str
    function_name: str
    target_type: str
    expression: dict[str, Any]
    description: str = ""


@app.post("/ontology/functions")
def ontology_function(request: OntologyFunctionRequest,
                      brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.ontology_define_function(
            request.project_id, request.function_name, request.target_type,
            request.expression, description=request.description)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/ontology/functions")
def ontology_functions(project_id: str = Query(...),
                       brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"functions": brain.ontology_functions(project_id)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.delete("/ontology/functions/{function_name}")
def ontology_delete_function(function_name: str, project_id: str = Query(...),
                             brain: BrainCore = Depends(require_token)
                             ) -> dict[str, Any]:
    try:
        return brain.ontology_delete_function(project_id, function_name)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/ontology/compute")
def ontology_compute(project_id: str = Query(...), function_name: str = Query(...),
                     object_id: str = Query(...),
                     brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.ontology_compute(project_id, function_name, object_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/ontology/summary")
def ontology_summary(project_id: str = Query(...),
                     brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.ontology_summary(project_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/ontology/lineage")
def ontology_lineage(project_id: str = Query(...),
                     brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.ontology_lineage(project_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/money/statement")
def money_statement(project_id: str = Query(...), since: str = Query(default=""),
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.money_statement(project_id, since=since)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/retention/policies")
def retention_policies(brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    return brain.retention_policies()


@app.get("/retention/plan")
def retention_plan(project_id: str = Query(...),
                   days: int = Query(default=365, ge=1, le=36500),
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.retention_plan(project_id, days)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/retention/apply")
def retention_apply(request: RetentionApplyRequest,
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.retention_apply(request.project_id, request.days,
                                     confirm=request.confirm,
                                     archive_dir=request.archive_dir or None)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/eva/timeline")
def eva_timeline(project_id: str = Query(...), kind: str = Query(default=""),
                 limit: int = Query(default=100, ge=1, le=1000),
                 brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.health_timeline(project_id, kind=kind or None, limit=limit)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/eva/summary")
def eva_summary(project_id: str = Query(...), kind: str = Query(...),
                brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.health_summary(project_id, kind)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/eva/ask")
def eva_ask(req: EvaAskRequest, project_id: str = Query(...),
            brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.ask_eva(project_id, req.question)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/eva/export")
def eva_export(project_id: str = Query(...),
               brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.eva_export(project_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/eva/delete")
def eva_delete(req: EvaDeleteRequest, project_id: str = Query(...),
               brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.eva_delete(project_id, confirm=req.confirm)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/eva/audit")
def eva_audit(project_id: str = Query(...),
              limit: int = Query(default=100, ge=1, le=1000),
              brain: BrainCore = Depends(require_token)) -> list[dict[str, Any]]:
    try:
        return brain.eva_audit(project_id, limit=limit)
    except Exception as exc:
        raise _translate(exc) from exc


class CatalogueRefreshRequest(BaseModel):
    license_name: str = Field(default="unknown", max_length=200)
    providers: list[str] = Field(default_factory=list)
    price_model: str = Field(default="unknown", max_length=16)
    monthly_cost_usd: float = Field(default=0.0, ge=0.0)
    quota_note: str = Field(default="", max_length=500)


@app.post("/catalog/refresh")
def refresh_catalogue(req: CatalogueRefreshRequest,
                      brain: BrainCore = Depends(require_token)
                      ) -> dict[str, Any]:
    try:
        return brain.refresh_catalogue(
            license_name=req.license_name, providers=req.providers or None,
            price_model=req.price_model,
            monthly_cost_usd=req.monthly_cost_usd, quota_note=req.quota_note)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/capabilities/{name}")
def capability(name: str,
               brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"capability": brain.catalog.get(name),
                "assessment": brain.assess_capability(name)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/capabilities/trial")
def capability_trial(req: CapabilityTrialRequest,
                     brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        if req.approval_id:
            return brain.run_capability_trial(req.project_id, req.approval_id)
        return brain.request_capability_trial(req.project_id, req.name)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/tools")
def tools_list(brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    return {"items": brain.tools_list()}


@app.post("/tools")
def tools_register(req: ToolRequest,
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.register_tool(ToolSpec(
            name=req.name, description=req.description, argv=tuple(req.argv),
            actions=tuple(req.actions), projects=tuple(req.projects),
            parameters=tuple(req.parameters),
            requires_approval=req.requires_approval,
            timeout_seconds=req.timeout_seconds))
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/tools/{name}")
def tools_get(name: str, brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.tools.get(name)
    except Exception as exc:
        raise _translate(exc) from exc


@app.delete("/tools/{name}")
def tools_delete(name: str, brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        brain.delete_tool(name)
    except Exception as exc:
        raise _translate(exc) from exc
    return {"deleted": name}


@app.post("/tools/request")
def tools_request(req: ToolRunRequest,
                  brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.request_tool_run(req.project_id, req.name,
                                      action=req.action, values=req.values,
                                      approval_id=req.approval_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/tools/run")
def tools_run(req: ToolRunRequest,
              brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    if not req.approval_id:
        raise HTTPException(status_code=422, detail="approval_id is required")
    try:
        return brain.run_tool(req.project_id, req.approval_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/capabilities/approve")
def capability_approve(req: CapabilityApproveRequest,
                       brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.approve_capability(req.name, note=req.note)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/claims")
def claims(project_id: str = Query(..., min_length=1),
           kind: str | None = Query(default=None),
           brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"items": brain.list_claims(project_id, kind=kind),
                "summary": brain.claim_summary(project_id)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/claims")
def add_claim(req: ClaimRequest,
              brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        claim_id = brain.add_claim(req.project_id, req.text, req.kind,
                                   source_url=req.source_url,
                                   source_date=req.source_date,
                                   method=req.method, inputs=req.inputs,
                                   confidence=req.confidence)
    except Exception as exc:
        raise _translate(exc) from exc
    return {"project_id": req.project_id, "claim_id": claim_id}


@app.post("/claims/verify")
def verify_claim(req: ClaimVerifyRequest,
                 brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.verify_claim(req.project_id, req.claim_id, by=req.by,
                                  evidence=req.evidence)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/knowledge/packs")
def knowledge_packs(brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    return {"packs": brain.knowledge_packs()}


@app.get("/knowledge/packs/{name}")
def knowledge_pack(name: str,
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.knowledge_pack(name)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/knowledge/packs/{name}/notebook")
def calculate_from_pack(name: str, req: PackCalculationRequest,
                        brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.calculate_from_pack(req.project_id, name, req.values,
                                         title=req.title,
                                         notebook_id=req.notebook_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/notebooks")
def create_notebook(req: NotebookRequest,
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.create_notebook(req.project_id, req.title, req.steps,
                                     req.notebook_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/notebooks")
def list_notebooks(project_id: str = Query(..., min_length=1),
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"project_id": project_id,
                "notebooks": brain.list_notebooks(project_id)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/notebooks/{notebook_id}")
def show_notebook(notebook_id: str, project_id: str = Query(..., min_length=1),
                  markdown: bool = False,
                  brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        if markdown:
            return {"project_id": project_id, "notebook_id": notebook_id,
                    "markdown": brain.notebook_markdown(project_id, notebook_id)}
        return brain.notebook.get(project_id, notebook_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/notebooks/{notebook_id}/run")
def run_notebook(notebook_id: str, project_id: str = Query(..., min_length=1),
                 brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.run_notebook(project_id, notebook_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/dialogue")
def dialogue_threads(project_id: str = Query(..., min_length=1),
                     brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.dialogue_threads(project_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/dialogue/questions")
def dialogue_ask(req: DialogueQuestionRequest,
                 brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.ask_human(req.project_id, req.question, because=req.because,
                               options=req.options)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/dialogue/questions/{question_id}/answer")
def dialogue_answer(question_id: int, req: DialogueAnswerRequest,
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.answer_human(req.project_id, question_id, req.answer,
                                  chosen=req.chosen, reason=req.reason)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/deliverable")
def deliverable(project_id: str = Query(..., min_length=1), save: bool = False,
                brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.deliverable(project_id, save=save)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/spec/drafts")
def spec_drafts(project_id: str = Query(..., min_length=1),
                brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"items": brain.spec_drafts(project_id)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/spec/drafts")
def draft_spec(req: SpecDraftRequest,
               brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.draft_spec(req.project_id, req.goal)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/spec/drafts/{draft_id}")
def get_spec_draft(draft_id: str, project_id: str = Query(..., min_length=1),
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.get_spec_draft(project_id, draft_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.patch("/spec/drafts/{draft_id}")
def edit_spec_draft(draft_id: str, req: SpecEditRequest,
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.edit_spec_draft(req.project_id, draft_id, add=req.add,
                                     update=req.update, drop=req.drop)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/spec/drafts/{draft_id}/apply")
def apply_spec(draft_id: str, req: SpecEditRequest,
               brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.apply_spec(req.project_id, draft_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/spec/coverage")
def spec_coverage(project_id: str = Query(..., min_length=1),
                  brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.spec_coverage(project_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/spec/criteria/{criterion_id}/evaluate")
def evaluate_criterion(criterion_id: int, req: CriterionRequest,
                       brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.satisfy_criterion(req.project_id, criterion_id,
                                       evidence=req.evidence, met=req.met,
                                       note=req.note)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/proposals")
def list_proposals(project_id: str = Query(..., min_length=1),
                   status: str | None = Query(default=None),
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"items": brain.list_proposals(project_id, status=status),
                "summary": brain.proposal_summary(project_id)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/proposals")
def create_proposal(req: ProposalRequest,
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.propose_change(req.project_id, req.kind, req.title,
                                    req.rationale, req.files,
                                    change_summary=req.change_summary,
                                    requested_by=req.requested_by)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/proposals/{proposal_id}")
def get_proposal(proposal_id: str, project_id: str = Query(..., min_length=1),
                 brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.get_proposal(project_id, proposal_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/proposals/{proposal_id}/simulate")
def simulate_proposal(proposal_id: str, req: ProposalDecisionRequest,
                      brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.simulate_proposal(req.project_id, proposal_id,
                                       req.scenario_run_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/proposals/{proposal_id}/accept")
def accept_proposal(proposal_id: str, req: ProposalDecisionRequest,
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.accept_proposal(req.project_id, proposal_id, accepted_by=req.by)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/proposals/{proposal_id}/reject")
def reject_proposal(proposal_id: str, req: ProposalDecisionRequest,
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.reject_proposal(req.project_id, proposal_id,
                                     rejected_by=req.by, reason=req.reason)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/scenarios")
def scenario_runs(project_id: str = Query(..., min_length=1),
                  brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"items": brain.scenario_runs(project_id)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/scenarios")
def run_scenario(req: ScenarioRequest,
                 brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.run_scenario(req.project_id, req.scenario)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/scenarios/{run_id}/replay")
def replay_scenario(run_id: str, req: ScenarioRequest,
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.replay_scenario(req.project_id, run_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/simulations/adapters")
def simulation_adapters(brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    return {"items": brain.simulation_adapters()}


@app.get("/simulations")
def simulation_runs(project_id: str = Query(..., min_length=1),
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"items": brain.simulation_runs(project_id),
                "summary": brain.simulation_summary(project_id)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/simulations")
def run_simulation(req: SimulationRequest,
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.run_simulation(req.project_id, req.adapter, req.parameters)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/simulations/{run_id}/replay")
def replay_simulation(run_id: str, req: SimulationRequest,
                      brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.replay_simulation(req.project_id, run_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/research/sources")
def research_sources(project_id: str = Query(..., min_length=1),
                     brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"items": brain.research_sources(project_id)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/research/sources")
def add_research_source(req: SourceRequest,
                        brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.research_source(req.project_id, req.url, title=req.title,
                                     kind=req.kind, content=req.text)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/research/briefs")
def research_briefs(project_id: str = Query(..., min_length=1),
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"items": brain.research_briefs(project_id)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/research/briefs")
def create_research_brief(req: BriefRequest,
                          brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.create_research_brief(req.project_id, req.question)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/research/findings")
def add_research_finding(req: FindingRequest,
                         brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.add_research_finding(
            req.project_id, req.brief_id, req.statement, kind=req.kind,
            quote=req.quote, cite=req.cite, confidence=req.confidence,
            basis=req.basis, expression=req.expression, value=req.value)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/research/briefs/{brief_id}")
def research_brief(brief_id: str, project_id: str = Query(..., min_length=1),
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.research_brief(project_id, brief_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/research/briefs/{brief_id}/report")
def research_report(brief_id: str, project_id: str = Query(..., min_length=1),
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"project_id": project_id, "brief_id": brief_id,
                "markdown": brain.research_report(project_id, brief_id)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/github/scope")
def github_scope(req: GitHubScopeRequest,
                 brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.grant_github(req.project_id, req.repos, write=req.write)
    except Exception as exc:
        raise _translate(exc) from exc


@app.delete("/github/scope/{project_id}")
def github_revoke(project_id: str,
                  brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.revoke_github(project_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/github/request")
def github_request(req: GitHubCallRequest,
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.request_github(req.project_id, req.operation, req.repo,
                                    params=req.params,
                                    approval_id=req.approval_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/github/run")
def github_run(req: GitHubCallRequest,
               brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.run_github(req.project_id, req.approval_id,
                                operation=req.operation, repo=req.repo,
                                params=req.params)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/workspace/request")
def workspace_request(req: WorkspaceRequest,
                      brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.request_domain_workspace(
            req.project_id, req.domain, req.task_id, purpose=req.purpose,
            source=req.source or None, patch=req.patch or None,
            message=req.message or None, run_tests=req.run_tests,
            keep=req.keep, approval_id=req.approval_id, ttl_seconds=req.ttl_seconds)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/workspace/run")
def workspace_run(req: WorkspaceRunRequest,
                  brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.run_domain_workspace(req.project_id, req.approval_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/delivery/ci")
def delivery_ci(project: str, repo: str, ref: str,
                brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.collect_ci_evidence(project, repo, ref)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/delivery/overlaps")
def delivery_overlaps(projects: str = "",
                      brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        chosen = [item for item in projects.split(",") if item.strip()]
        return brain.delivery_overlaps(chosen or None)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/graph")
def graph_submit(req: GraphRequest,
                 brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        submitted = brain.submit_task_graph(req.nodes)
        if not req.run:
            return submitted
        projects = req.projects or submitted["projects"]
        return {**submitted, "run": brain.run_graph(projects,
                                                    max_rounds=req.max_rounds)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/graph")
def graph_view(projects: str = "",
               brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        chosen = [item for item in projects.split(",") if item.strip()]
        return brain.task_graph(chosen or None)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/graph/run")
def graph_run(req: GraphRunRequest,
              brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.run_graph(req.projects, max_rounds=req.max_rounds)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/context/{project_id}")
def context_show(project_id: str,
                 brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.get_context(project_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/context")
def context_set(req: ContextRequest,
                brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.set_context(req.project_id, req.key, req.value)
    except Exception as exc:
        raise _translate(exc) from exc


@app.delete("/context/{project_id}/{key}")
def context_delete(project_id: str, key: str,
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.delete_context(project_id, key)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/delivery/request")
def delivery_request(req: DeliveryRequest,
                     brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.request_delivery(
            req.project_id, req.domain, req.task_id, purpose=req.purpose,
            title=req.title, body=req.body, base=req.base or None,
            source=req.source or None, patch=req.patch,
            message=req.message or None,
            push_remote=req.push_remote or None, approval_id=req.approval_id,
            ttl_seconds=req.ttl_seconds)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/delivery/run")
def delivery_run(req: DeliveryRunRequest,
                 brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.run_delivery(req.project_id, req.approval_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/resources")
def resources(brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.resources().to_dict()
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/events")
async def events(
    project_id: str | None = Query(default=None),
    after: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    follow: bool = Query(default=False),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    brain: BrainCore = Depends(require_token),
) -> StreamingResponse:
    """Server-sent event feed over the hash-linked audit log.

    Reconnection is deterministic: send ``Last-Event-ID`` (or ``after``) and the
    stream resumes at the next audit sequence number.
    """
    if last_event_id:
        try:
            after = max(after, int(last_event_id))
        except ValueError as exc:
            raise HTTPException(status_code=422,
                                detail="Last-Event-ID must be an integer") from exc
    if project_id is not None:
        try:
            brain.store.get_project(project_id)
        except Exception as exc:
            raise _translate(exc) from exc

    def _frame(event: dict[str, Any]) -> str:
        payload = json.dumps(event, ensure_ascii=False, sort_keys=True)
        return f"id: {event['sequence']}\ndata: {payload}\n\n"

    async def stream() -> AsyncIterator[str]:
        cursor = after
        emitted = 0
        while True:
            batch = brain.store.audit_events_since(project_id, after=cursor,
                                                   limit=limit)
            for event in batch:
                cursor = int(event["sequence"])
                emitted += 1
                yield _frame(event)
            if not follow or emitted >= limit:
                return
            if not batch:
                await asyncio.sleep(0.25)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store"})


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


@app.get("/approvals/{approval_id}/votes")
def approval_votes(approval_id: str, project_id: str = "general",
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"approval_id": approval_id,
                "votes": brain.approval_votes(project_id, approval_id)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/approvals/request")
def request_approval(req: GatedActionRequest,
                     brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.request_gated_action(
            req.project_id, req.action, req.details,
            required_approvals=req.required_approvals,
            approval_id=req.approval_id, ttl_seconds=req.ttl_seconds,
            requested_by=req.requested_by)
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


@app.post("/vault/approvals")
def vault_approval(req: VaultApprovalRequest,
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.request_vault_action(
            req.project_id, req.action, req.purpose,
            notes=req.notes, ttl_seconds=req.ttl_seconds)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/vault/seal")
def vault_seal(req: VaultSealRequest,
               brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        plaintext = _decode_body(req.plaintext_b64)
        return brain.vault_seal(req.project_id, req.approval_id, req.purpose,
                                plaintext, aad=req.aad)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/vault/open")
def vault_open(req: VaultOpenRequest,
               brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        opened = brain.vault_open(req.project_id, req.approval_id, req.purpose,
                                  req.envelope, aad=req.aad)
        return {"approval_id": opened["approval_id"],
                "purpose": req.purpose,
                "plaintext_b64": base64.b64encode(opened["plaintext"]).decode("ascii")}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/runtime/pause")
def set_pause(req: PauseRequest,
              brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.pause(req.paused, req.actor)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/tasks/{task_id}/export")
def export_task(task_id: str, project_id: str = Query(...),
                brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.export_task(project_id, task_id)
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


@app.get("/ecosystem/domains")
def ecosystem_domains(brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return {"domains": brain.domains(), "report": brain.domain_report()}
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/ecosystem/domains/{domain}")
def ecosystem_domain(domain: str,
                     brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.domain(domain)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/ecosystem/domains")
def ecosystem_register(req: EcosystemManifestRequest,
                       brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        manifest = ProjectManifest.from_dict(req.manifest)
        return brain.register_domain(manifest, replace=req.replace)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/ecosystem/check")
def ecosystem_check(req: EcosystemCheckRequest,
                    brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.check_domain_task(req.domain, req.kind, req.payload)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/sync/devices")
def sync_device(req: SyncDeviceRequest,
                brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        if req.revoke:
            return brain.sync.revoke_device(req.device_id)
        if req.revoke_token:
            return brain.revoke_device_token(req.project_id, req.device_id)
        if req.issue_token:
            return brain.issue_device_token(req.project_id, req.device_id,
                                            ttl_seconds=req.ttl_seconds)
        return brain.sync.register_device(req.device_id, req.project_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/sync/devices/{device_id}")
def sync_device_status(device_id: str,
                       brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.sync.device_status(device_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/sync/documents")
def sync_documents(project_id: str = Query(..., min_length=1),
                   doc_id: str | None = Query(default=None),
                   brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        brain.store.get_project(project_id)
        if doc_id:
            return brain.sync.get(project_id, doc_id)
        return {"documents": brain.sync.list_documents(project_id)}
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/sync/apply")
def sync_apply(req: SyncApplyRequest,
               x_osiris_device_token: str | None = Header(default=None),
               brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.sync.apply(req.project_id, req.doc_id, req.device_id,
                                base_revision=req.base_revision,
                                payload=req.payload, op_id=req.op_id,
                                token=x_osiris_device_token).to_dict()
    except SyncConflict as exc:
        raise HTTPException(
            status_code=409,
            detail={"message": str(exc),
                    "server_revision": exc.server_revision,
                    "server_payload": exc.server_payload}) from exc
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/sync/publish")
def sync_publish(req: SyncPublishRequest,
                 x_osiris_device_token: str | None = Header(default=None),
                 brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.sync_publish(req.project_id, req.device_id, doc_ids=req.doc_ids,
                                  device_token=x_osiris_device_token)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/sync/entities")
def sync_entities(project_id: str = Query(..., min_length=1),
                  doc_id: str | None = Query(default=None),
                  brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        doc_ids = [doc_id] if doc_id else None
        return brain.sync_entities(project_id, doc_ids=doc_ids)
    except Exception as exc:
        raise _translate(exc) from exc


@app.get("/sync/entities/status")
def sync_entity_status(project_id: str = Query(..., min_length=1),
                       brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.sync_entity_status(project_id)
    except Exception as exc:
        raise _translate(exc) from exc


@app.post("/sync/import")
def sync_import(req: SyncImportRequest,
                x_osiris_device_token: str | None = Header(default=None),
                brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.sync_import(req.project_id, req.doc_id, req.device_id,
                                 base_revision=req.base_revision,
                                 op_id=req.op_id, payload=req.payload,
                                 device_token=x_osiris_device_token)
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
                 x_osiris_device_token: str | None = Header(default=None),
                 brain: BrainCore = Depends(require_token)) -> dict[str, Any]:
    try:
        return brain.sync.resolve(req.project_id, req.doc_id, req.device_id,
                                  op_id=req.op_id,
                                  resolution=req.resolution,
                                  token=x_osiris_device_token).to_dict()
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
