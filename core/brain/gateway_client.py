from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional


@dataclass
class GatewayResponse:
    ok: bool
    status: int
    data: Dict[str, Any]
    error: str = ""


class BrainGatewayClient:
    """Thin authenticated client for thin clients (Android APK, CLI, desktop)."""

    def __init__(
        self,
        base_url: str,
        token: str = "",
        timeout_sec: float = 20.0,
        voice_fallback: str = "text-fallback",
        opener: Optional[Callable[[urllib.request.Request, float], GatewayResponse]] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token.strip()
        self.timeout_sec = float(timeout_sec)
        self.voice_fallback = voice_fallback
        self._opener = opener

    def _headers(self) -> Dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def request(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None) -> GatewayResponse:
        url = f"{self.base_url}{path if path.startswith('/') else '/' + path}"
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url=url, data=body, headers=self._headers(), method=method.upper())
        if self._opener is not None:
            return self._opener(req, self.timeout_sec)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                raw = resp.read().decode("utf-8") or "{}"
                parsed = json.loads(raw)
                return GatewayResponse(ok=True, status=resp.status, data=parsed if isinstance(parsed, dict) else {"raw": parsed})
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            return GatewayResponse(ok=False, status=exc.code, data={}, error=raw or str(exc))
        except Exception as exc:
            return GatewayResponse(ok=False, status=0, data={}, error=str(exc))

    def health(self) -> GatewayResponse:
        return self.request("GET", "/health")

    def submit_task(self, envelope: Dict[str, Any]) -> GatewayResponse:
        return self.request("POST", "/tasks", envelope)

    def submit_task_idempotent(
        self,
        envelope: Dict[str, Any],
        guard: Any,
        idempotency_key: str,
        now: Optional[float] = None,
    ) -> GatewayResponse:
        task_id = str(envelope.get("task_id") or idempotency_key)
        is_new, rec = guard.register_or_get(idempotency_key, task_id, now=now)
        if not is_new:
            return GatewayResponse(
                ok=True,
                status=200,
                data={"deduplicated": True, "task_id": rec.task_id, "idempotency_key": idempotency_key},
            )
        headers = self._headers()
        headers["X-Idempotency-Key"] = idempotency_key
        url = f"{self.base_url}/tasks"
        body = json.dumps(envelope).encode("utf-8")
        req = urllib.request.Request(url=url, data=body, headers=headers, method="POST")
        if self._opener is not None:
            return self._opener(req, self.timeout_sec)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                raw = resp.read().decode("utf-8") or "{}"
                parsed = json.loads(raw)
                return GatewayResponse(ok=True, status=resp.status, data=parsed if isinstance(parsed, dict) else {"raw": parsed})
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            return GatewayResponse(ok=False, status=exc.code, data={}, error=raw or str(exc))
        except Exception as exc:
            return GatewayResponse(ok=False, status=0, data={}, error=str(exc))

    def decide_approval(self, approval_id: str, approved: bool, actor: str = "android-client") -> GatewayResponse:
        return self.request("POST", f"/approvals/{approval_id}/decide", {"approved": approved, "actor": actor})

    def get_task(self, task_id: str) -> GatewayResponse:
        return self.request("GET", f"/tasks/{task_id}")

    def list_approvals(self, status: str = "pending") -> GatewayResponse:
        return self.request("GET", f"/approvals?status={status}")

    def request_with_retry(
        self,
        method: str,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
        max_attempts: int = 3,
        backoff_sec: float = 0.05,
    ) -> GatewayResponse:
        import time

        attempts = max(1, int(max_attempts))
        last_resp = GatewayResponse(ok=False, status=0, data={}, error="no_attempts")
        for idx in range(attempts):
            resp = self.request(method, path, payload)
            last_resp = resp
            if resp.ok:
                return resp
            retryable = resp.status in (429, 500, 502, 503, 504) or resp.status == 0
            if not retryable or idx == attempts - 1:
                return resp
            time.sleep(backoff_sec * (idx + 1))
        return last_resp

    def send_voice_or_text(self, transcript: str, voice_available: bool = False) -> Dict[str, Any]:
        if voice_available:
            return {"mode": "voice", "text": transcript}
        return {"mode": self.voice_fallback, "text": transcript, "degraded": True}
