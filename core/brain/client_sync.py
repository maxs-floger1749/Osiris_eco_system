from __future__ import annotations

import json
import os
import platform
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, Optional


def detect_runtime_os() -> str:
    if os.getenv("TERMUX_VERSION") or "com.termux" in os.getenv("PREFIX", ""):
        return "android-termux"
    sys_name = platform.system().lower()
    if sys_name.startswith("linux"):
        return "linux"
    if sys_name == "darwin":
        return "macos"
    if sys_name.startswith("win"):
        return "windows"
    return sys_name or "unknown"


@dataclass(frozen=True)
class BrainClientConfig:
    base_url: str
    token: str = ""
    timeout_sec: float = 20.0
    client_os: str = ""

    @classmethod
    def from_env(cls) -> "BrainClientConfig":
        return cls(
            base_url=os.getenv("OSIRIS_BRAIN_URL", "http://127.0.0.1:8090").rstrip("/"),
            token=os.getenv("OSIRIS_BRAIN_TOKEN", "").strip(),
            timeout_sec=float(os.getenv("OSIRIS_BRAIN_TIMEOUT", "20")),
            client_os=detect_runtime_os(),
        )


class BrainBankClient:
    """Adaptive thin client for Android APK, desktop CLI, or on-demand OS launches."""

    def __init__(self, config: BrainClientConfig) -> None:
        self.config = config

    def _request(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        url = f"{self.config.base_url}{path}"
        headers = {
            "Content-Type": "application/json",
            "X-Osiris-Client-OS": self.config.client_os or detect_runtime_os(),
        }
        if self.config.token:
            headers["Authorization"] = f"Bearer {self.config.token}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout_sec) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"BrainBank HTTP {exc.code} on {path}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"BrainBank unreachable on {path}: {exc.reason}") from exc

    def health(self) -> Dict[str, Any]:
        return self._request("GET", "/health")

    def ask_project(self, project_id: str, question: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self._request(
            "POST",
            "/think",
            {
                "question": question,
                "domain": f"project:{project_id}",
                "context": context or {"client_os": self.config.client_os or detect_runtime_os()},
            },
        )

    def list_proposals(self) -> Dict[str, Any]:
        return self._request("GET", "/proposals")

    def approve_and_run(self, proposal_id: str) -> Dict[str, Any]:
        self._request("POST", f"/proposals/{proposal_id}/approve", {})
        return self._request("POST", f"/proposals/{proposal_id}/run", {})
