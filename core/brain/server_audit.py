from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, List, Mapping


@dataclass
class ServerConfigAudit:
    ok: bool
    findings: List[str] = field(default_factory=list)
    effective: Dict[str, str] = field(default_factory=dict)


def audit_brain_server_env(env: Mapping[str, str] | None = None) -> ServerConfigAudit:
    src = os.environ if env is None else env
    findings: List[str] = []

    token = (src.get("OSIRIS_BRAIN_TOKEN") or "").strip()
    host = (src.get("BRAIN_HOST") or "127.0.0.1").strip()
    port = (src.get("BRAIN_PORT") or "8090").strip()
    allow_loopback = (src.get("OSIRIS_ALLOW_DEV_LOOPBACK") or "0").strip()

    if not token:
        findings.append("missing_OSIRIS_BRAIN_TOKEN")
    if host not in ("127.0.0.1", "localhost") and allow_loopback != "1":
        findings.append("non_loopback_bind_without_explicit_flag")

    return ServerConfigAudit(
        ok=len(findings) == 0,
        findings=findings,
        effective={
            "BRAIN_HOST": host,
            "BRAIN_PORT": port,
            "OSIRIS_ALLOW_DEV_LOOPBACK": allow_loopback,
            "token_configured": "yes" if token else "no",
        },
    )
