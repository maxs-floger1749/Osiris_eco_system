"""Provider-neutral text generation boundary; model output is untrusted data."""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import quote


class AIProviderError(RuntimeError):
    """Sanitized AI provider failure."""


@dataclass(frozen=True)
class AIConfig:
    provider: str
    model: str
    timeout_seconds: int = 45
    max_output_chars: int = 20_000

    @classmethod
    def from_env(cls) -> "AIConfig":
        provider = os.environ.get("OSIRIS_AI_PROVIDER", "gemini").lower().strip()
        model = os.environ.get("OSIRIS_AI_MODEL", "gemini-2.5-flash").strip()
        if provider != "gemini":
            raise ValueError("Only the Gemini provider is currently supported")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", model):
            raise ValueError("OSIRIS_AI_MODEL is invalid")
        try:
            timeout = int(os.environ.get("OSIRIS_AI_TIMEOUT", "45"))
            limit = int(os.environ.get("OSIRIS_AI_MAX_OUTPUT_CHARS", "20000"))
        except ValueError as exc:
            raise ValueError("AI timeout and output limit must be integers") from exc
        if not 5 <= timeout <= 120 or not 256 <= limit <= 100_000:
            raise ValueError("AI timeout or output limit is outside safe bounds")
        return cls(provider, model, timeout, limit)


class GeminiTextProvider:
    """Small synchronous Gemini adapter. Never executes returned content."""

    def __init__(self, config: AIConfig, api_key: str | None = None,
                 opener=None):
        self.config = config
        self._api_key = api_key or os.environ.get("GEMINI_API_KEY", "")
        if not self._api_key:
            raise ValueError("GEMINI_API_KEY must be supplied by a secret manager")
        self._opener = opener or urllib.request.urlopen

    def generate(self, prompt: str) -> str:
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("prompt must be non-empty text")
        if len(prompt) > 100_000:
            raise ValueError("prompt exceeds configured hard limit")
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            + quote(self.config.model, safe="")
            + ":generateContent"
        )
        body = json.dumps({
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"maxOutputTokens": min(
                8192, max(128, self.config.max_output_chars // 2)
            )},
        }).encode("utf-8")
        request = urllib.request.Request(url, data=body, method="POST", headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "x-goog-api-key": self._api_key,
        })
        try:
            with self._opener(request, timeout=self.config.timeout_seconds) as response:
                raw = response.read(1_000_001)
            if len(raw) > 1_000_000:
                raise AIProviderError("AI provider response exceeded 1 MB")
            payload = json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            # Do not expose provider response bodies or the API-key-bearing URL.
            if exc.code == 429:
                raise AIProviderError("Gemini quota/rate limit reached; retry later") from None
            if exc.code in (401, 403):
                raise AIProviderError("Gemini authentication or permission failed") from None
            raise AIProviderError(f"Gemini request failed with HTTP {exc.code}") from None
        except (urllib.error.URLError, TimeoutError) as exc:
            raise AIProviderError("Gemini network request failed or timed out") from None
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AIProviderError("Gemini returned invalid JSON") from None

        try:
            parts = payload["candidates"][0]["content"]["parts"]
            text = "".join(part.get("text", "") for part in parts)
        except (KeyError, IndexError, TypeError):
            feedback = payload.get("promptFeedback", {})
            if feedback.get("blockReason"):
                raise AIProviderError("Gemini blocked the prompt under its safety policy")
            raise AIProviderError("Gemini response contained no text candidate")
        if not text.strip():
            raise AIProviderError("Gemini returned empty text")
        return text[:self.config.max_output_chars]
