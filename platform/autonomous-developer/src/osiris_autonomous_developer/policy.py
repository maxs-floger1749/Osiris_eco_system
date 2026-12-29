"""Small, deterministic approval and protected-path policy core."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import PurePosixPath


class Decision(str, Enum):
    ALLOW = "allow"
    APPROVAL_REQUIRED = "approval_required"
    DENY = "deny"


@dataclass(frozen=True)
class PolicyResult:
    decision: Decision
    reason: str


DENIED_ACTIONS = {
    "read_or_export_osiris_data",
    "access_personal_device_data",
    "covert_camera_or_microphone_access",
    "execute_unreviewed_model_generated_command",
    "disable_security_policy",
    "self_modify_permissions",
    "self_modify_approval_rules",
    "self_modify_master_roadmap_without_review",
}
APPROVAL_ACTIONS = {
    "material_code_change",
    "architecture_change",
    "roadmap_change",
    "policy_or_permission_change",
    "dependency_or_build_pipeline_change",
    "database_schema_or_migration",
    "merge_pull_request",
    "production_deployment",
    "secret_or_credential_change",
    "physical_device_operation",
}
ALLOWED_ACTIONS = {
    "read_approved_source",
    "analyze_source",
    "propose_patch",
    "edit_task_branch",
    "run_allowlisted_tests",
    "create_non_material_pull_request",
    "write_audit_report",
}


def normalize_repo_path(path: str) -> str:
    """Normalize a repository-relative POSIX path without touching the filesystem."""
    if not isinstance(path, str) or not path.strip():
        raise ValueError("path must be a non-empty repository-relative file path")
    value = path.replace("\\", "/")
    parts = PurePosixPath(value).parts
    if ("\x00" in value or value.startswith("/") or value.endswith("/")
            or (len(value) >= 2 and value[1] == ":")
            or any(part in {"..", ""} for part in parts)):
        raise ValueError("path must be a safe repository-relative file path")
    normalized = "/".join(part for part in parts if part != ".")
    if not normalized:
        raise ValueError("repository root is not a file path")
    return normalized


def is_protected_path(path: str) -> bool:
    normalized = normalize_repo_path(path)
    parts = {part.lower() for part in PurePosixPath(normalized).parts}
    lowered = normalized.lower()
    if ".osiris_data" in parts:
        return True
    if ".git" in parts or ".env" in parts:
        return True
    if any(part in {"secrets", "credentials"} for part in parts):
        return True
    return any(token in lowered for token in ("secret", "credential"))


def evaluate_action(action: str) -> PolicyResult:
    if action in DENIED_ACTIONS:
        return PolicyResult(Decision.DENY, "Action is explicitly prohibited by policy.")
    if action in APPROVAL_ACTIONS:
        return PolicyResult(Decision.APPROVAL_REQUIRED, "Human approval is required.")
    if action in ALLOWED_ACTIONS:
        return PolicyResult(Decision.ALLOW, "Action is in the reviewed automatic allowlist.")
    return PolicyResult(Decision.APPROVAL_REQUIRED, "Unknown actions fail closed and require review.")
