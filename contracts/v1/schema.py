from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

SCHEMA_VERSION = "1.0.0"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


class TaskState(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    BLOCKED_APPROVAL = "blocked_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class IdentitySession:
    session_id: str
    principal_id: str
    device_id: str
    scopes: tuple[str, ...]
    created_at: str = field(default_factory=utc_now_iso)
    expires_at: str | None = None
    schema_version: str = SCHEMA_VERSION


@dataclass(frozen=True)
class ProjectSpec:
    project_id: str
    title: str
    goal: str
    constraints: tuple[str, ...] = ()
    acceptance_criteria: tuple[str, ...] = ()
    owner_principal_id: str = ""
    schema_version: str = SCHEMA_VERSION


@dataclass(frozen=True)
class TaskEnvelope:
    task_id: str
    project_id: str
    idempotency_key: str
    capability: str
    payload: dict[str, Any] = field(default_factory=dict)
    state: TaskState = TaskState.QUEUED
    max_retries: int = 2
    attempt: int = 0
    schema_version: str = SCHEMA_VERSION


@dataclass(frozen=True)
class DomainEvent:
    event_id: str
    event_type: str
    source_module: str
    correlation_id: str
    payload: dict[str, Any] = field(default_factory=dict)
    occurred_at: str = field(default_factory=utc_now_iso)
    schema_version: str = SCHEMA_VERSION


@dataclass(frozen=True)
class MemoryRecord:
    record_id: str
    scope: str  # "session" | "project" | "decision" | "artifact"
    domain: str
    content: str
    provenance: dict[str, Any] = field(default_factory=dict)
    retention_tag: str = "standard"
    created_at: str = field(default_factory=utc_now_iso)
    schema_version: str = SCHEMA_VERSION


@dataclass(frozen=True)
class ModelCallSpec:
    call_id: str
    task_kind: str  # "coding" | "reasoning" | "research" | "verification"
    provider_id: str
    model_id: str
    privacy_tier: str = "standard"
    timeout_sec: float = 30.0
    max_cost_usd: float = 0.0
    schema_version: str = SCHEMA_VERSION


@dataclass(frozen=True)
class ToolDescriptor:
    tool_id: str
    name: str
    version: str
    required_scopes: tuple[str, ...]
    sandboxed: bool = True
    side_effect_level: str = "read_only"  # "read_only" | "workspace_write" | "external_consequential"
    schema_version: str = SCHEMA_VERSION


@dataclass(frozen=True)
class ApprovalRecord:
    approval_id: str
    task_id: str
    action_scope: str
    requester_principal_id: str
    expires_at: str
    status: ApprovalStatus = ApprovalStatus.PENDING
    reason: str = ""
    decided_by: str | None = None
    decided_at: str | None = None
    schema_version: str = SCHEMA_VERSION
