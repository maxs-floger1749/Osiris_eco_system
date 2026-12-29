from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from .config import ProviderSpec


@dataclass
class RouteResult:
    ok: bool
    provider: str
    text: str
    error: str | None = None


class ModelRouter:
    """Каскадный роутер LLM: облачные провайдеры -> локальный OpenAI-совместимый эндпоинт."""

    def __init__(self, providers: tuple[ProviderSpec, ...], timeout_sec: float = 25.0) -> None:
        self.providers = providers
        self.timeout_sec = timeout_sec

    def _post_json(self, url: str, payload: dict, headers: dict[str, str]) -> dict:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _call_gemini(self, spec: ProviderSpec, system_prompt: str, prompt: str) -> str:
        url = f"{spec.base_url.rstrip('/')}/models/{spec.model}:generateContent"
        headers = {"Content-Type": "application/json"}
        if spec.api_key:
            headers["x-goog-api-key"] = spec.api_key
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2},
        }
        data = self._post_json(url, payload, headers)
        candidates = data.get("candidates") or []
        parts = ((candidates[0] if candidates else {}).get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
        if not text:
            raise RuntimeError("Empty Gemini response")
        return text

    def _call_openai_compat(self, spec: ProviderSpec, system_prompt: str, prompt: str) -> str:
        url = f"{spec.base_url.rstrip('/')}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if spec.api_key:
            headers["Authorization"] = f"Bearer {spec.api_key}"
        payload = {
            "model": spec.model,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
        }
        data = self._post_json(url, payload, headers)
        choices = data.get("choices") or []
        msg = (choices[0] if choices else {}).get("message") or {}
        text = (msg.get("content") or "").strip()
        if not text:
            raise RuntimeError("Empty OpenAI-compatible response")
        return text

    def complete(self, system_prompt: str, prompt: str) -> RouteResult:
        errors: list[str] = []
        for spec in self.providers:
            if spec.kind == "gemini" and not spec.api_key:
                continue
            for attempt in range(2):
                try:
                    if spec.kind == "gemini":
                        text = self._call_gemini(spec, system_prompt, prompt)
                    else:
                        text = self._call_openai_compat(spec, system_prompt, prompt)
                    return RouteResult(ok=True, provider=spec.name, text=text)
                except (urllib.error.URLError, TimeoutError, RuntimeError, ValueError, json.JSONDecodeError) as exc:
                    errors.append(f"{spec.name}#{attempt + 1}: {type(exc).__name__}: {exc}")
                    if attempt == 0:
                        time.sleep(1.0)
        return RouteResult(ok=False, provider="local-heuristic", text="", error=" | ".join(errors) or "No providers")
