from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Mapping

from .server_audit import audit_brain_server_env


@dataclass
class GatewayReadinessReport:
    ready: bool
    env_ok: bool
    findings: List[str]
    endpoint: str
    voice_fallback: str
    effective: Dict[str, str]


def build_gateway_readiness_report(
    base_url: str,
    voice_fallback: str = "text-fallback",
    env: Mapping[str, str] | None = None,
) -> GatewayReadinessReport:
    audit = audit_brain_server_env(env=env)
    return GatewayReadinessReport(
        ready=audit.ok and bool(base_url.strip()),
        env_ok=audit.ok,
        findings=list(audit.findings),
        endpoint=base_url.rstrip("/"),
        voice_fallback=voice_fallback,
        effective=dict(audit.effective),
    )
