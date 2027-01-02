"""Provider-neutral model router with capability routing and health fallback.

Adapters translate one request shape into a concrete provider API. The router
never accepts a caller-supplied URL: only endpoints from configuration are
contacted, responses are size-limited, and repeated failures put a provider
into a cool-down window so the rest of the ecosystem keeps working.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Protocol

from .config import ProviderSpec

CAPABILITIES = (
    "reasoning", "planning", "coding", "research", "verification", "summarization",
)

class RouterError(RuntimeError):
    """A provider call failed in a way the router must treat as a failure."""


@dataclass
class RouteResult:
    ok: bool
    provider: str
    text: str
    error: str | None = None
    capability: str | None = None
    model: str = ""
    latency_ms: float = 0.0
    attempts: int = 0
    estimated_cost: float = 0.0
    estimated_tokens: int = 0
    transient: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "provider": self.provider,
            "text": self.text,
            "error": self.error,
            "capability": self.capability,
            "model": self.model,
            "latency_ms": self.latency_ms,
            "attempts": self.attempts,
            "estimated_cost": self.estimated_cost,
            "transient": self.transient,
            "estimated_tokens": self.estimated_tokens,
        }


class ProviderAdapter(Protocol):
    name: str
    capabilities: frozenset[str]

    def complete(self, system_prompt: str, prompt: str) -> str: ...


def validated_endpoint(base_url: str) -> str:
    """Reject endpoints that could redirect a request to an unintended target."""
    if not isinstance(base_url, str) or not base_url.strip():
        raise ValueError("provider base_url is required")
    parsed = urllib.parse.urlparse(base_url.strip())
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("provider base_url must use http or https")
    if not parsed.hostname:
        raise ValueError("provider base_url must include a host")
    if parsed.username or parsed.password:
        raise ValueError("provider base_url must not embed credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("provider base_url must not contain query or fragment")
    return base_url.strip().rstrip("/")


def _http_json(url: str, payload: dict[str, Any], headers: Mapping[str, str],
               timeout: float, max_bytes: int) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
        raise RouterError(f"HTTP {exc.code} from provider") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RouterError(f"provider transport failure: {type(exc).__name__}") from None
    if len(raw) > max_bytes:
        raise RouterError("provider response exceeded the configured size limit")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise RouterError("provider returned invalid JSON") from None
    if not isinstance(data, dict):
        raise RouterError("provider returned an unexpected payload")
    return data


class GeminiAdapter:
    def __init__(self, spec: ProviderSpec, transport: Callable[..., dict[str, Any]]) -> None:
        if not spec.api_key:
            raise ValueError("gemini providers require an api_key")
        self.spec = spec
        self.name = spec.name
        self.capabilities = frozenset(spec.capabilities)
        self._base = validated_endpoint(spec.base_url)
        self._transport = transport

    def complete(self, system_prompt: str, prompt: str) -> str:
        url = f"{self._base}/models/{urllib.parse.quote(self.spec.model, safe='')}:generateContent"
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2},
        }
        data = self._transport(
            url, payload,
            {"Content-Type": "application/json", "x-goog-api-key": self.spec.api_key},
            self.spec.timeout_sec, self.spec.max_response_bytes,
        )
        candidates = data.get("candidates") or []
        parts = ((candidates[0] if candidates else {}).get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
        if not text:
            raise RouterError("empty Gemini response")
        return text


class OpenAICompatibleAdapter:
    def __init__(self, spec: ProviderSpec, transport: Callable[..., dict[str, Any]]) -> None:
        self.spec = spec
        self.name = spec.name
        self.capabilities = frozenset(spec.capabilities)
        self._base = validated_endpoint(spec.base_url)
        self._transport = transport

    def complete(self, system_prompt: str, prompt: str) -> str:
        url = f"{self._base}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.spec.api_key:
            headers["Authorization"] = f"Bearer {self.spec.api_key}"
        payload = {
            "model": self.spec.model,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
        }
        data = self._transport(url, payload, headers, self.spec.timeout_sec,
                               self.spec.max_response_bytes)
        choices = data.get("choices") or []
        message = (choices[0] if choices else {}).get("message") or {}
        text = (message.get("content") or "").strip()
        if not text:
            raise RouterError("empty OpenAI-compatible response")
        return text


_ADAPTERS = {"gemini": GeminiAdapter, "openai_compatible": OpenAICompatibleAdapter}


@dataclass
class _Health:
    failures: int = 0
    successes: int = 0
    last_error: str = ""
    cool_down_until: float = 0.0
    requests: int = 0
    estimated_tokens: int = 0
    estimated_cost: float = 0.0

    def snapshot(self) -> dict[str, Any]:
        return {
            "failures": self.failures,
            "successes": self.successes,
            "last_error": self.last_error,
            "cool_down_until": self.cool_down_until,
            "requests": self.requests,
            "estimated_tokens": self.estimated_tokens,
            "estimated_cost": round(self.estimated_cost, 6),
        }


class ModelRouter:
    """Capability router: cheapest healthy provider first, then configured order."""

    PREFERENCES = ("free_first", "configured")

    def __init__(
        self,
        providers: tuple[ProviderSpec, ...],
        timeout_sec: float = 25.0,
        transport: Callable[..., dict[str, Any]] | None = None,
        failure_threshold: int = 3,
        cool_down_sec: float = 60.0,
        preference: str = "free_first",
    ) -> None:
        if preference not in self.PREFERENCES:
            raise ValueError(f"preference must be one of {self.PREFERENCES}")
        self.preference = preference
        self.providers = providers
        self.timeout_sec = timeout_sec
        self._transport = transport or _http_json
        self._failure_threshold = max(1, int(failure_threshold))
        self._cool_down_sec = max(0.0, float(cool_down_sec))
        self._health: dict[str, _Health] = {spec.name: _Health() for spec in providers}
        self._adapters: dict[str, ProviderAdapter] = {}
        for spec in providers:
            adapter_type = _ADAPTERS.get(spec.kind)
            if adapter_type is None:
                self._health[spec.name].last_error = f"unsupported provider kind {spec.kind!r}"
                continue
            try:
                self._adapters[spec.name] = adapter_type(spec, self._transport)
            except ValueError as exc:
                self._health[spec.name].last_error = f"invalid provider configuration: {exc}"

    # ------------------------------------------------------------- selection
    def adapter_names(self) -> list[str]:
        return list(self._adapters)

    def providers_for(self, capability: str | None = None) -> list[str]:
        return [spec.name for spec in self._ordered(capability)]

    def _ordered(self, capability: str | None = None) -> list[ProviderSpec]:
        def usable(spec: ProviderSpec) -> bool:
            adapter = self._adapters.get(spec.name)
            if adapter is None:
                return False
            return not capability or capability in adapter.capabilities

        candidates = [spec for spec in self.providers if usable(spec)]
        if self.preference == "configured":
            return candidates
        indexed = list(enumerate(candidates))
        indexed.sort(key=lambda item: (item[1].cost_per_1k_tokens, item[0]))
        return [spec for _index, spec in indexed]

    def estimated_cost(self, provider: str, prompt: str, response: str) -> tuple[int, float]:
        spec = next((item for item in self.providers if item.name == provider), None)
        tokens = max(1, (len(prompt or "") + len(response or "")) // 4)
        if spec is None:
            return tokens, 0.0
        return tokens, tokens / 1000.0 * float(spec.cost_per_1k_tokens)

    def _available(self, name: str) -> bool:
        health = self._health[name]
        return health.cool_down_until <= time.time()

    def health_snapshot(self) -> dict[str, dict[str, Any]]:
        return {
            name: {**health.snapshot(),
                   "available": self._available(name),
                   "capabilities": sorted(self._adapters[name].capabilities)}
            for name, health in self._health.items()
            if name in self._adapters
        }

    def reset_health(self, name: str | None = None) -> dict[str, dict[str, Any]]:
        """Clear failure counters and cool-downs, e.g. after an operator fix."""
        targets = [name] if name else list(self._health)
        for target in targets:
            health = self._health.get(target)
            if health is None:
                raise KeyError(f"unknown provider {target!r}")
            health.failures = 0
            health.cool_down_until = 0.0
            health.last_error = ""
        return self.health_snapshot()

    def _record_failure(self, name: str, error: str) -> None:
        health = self._health[name]
        health.failures += 1
        health.last_error = error[:300]
        if health.failures >= self._failure_threshold:
            health.cool_down_until = time.time() + self._cool_down_sec

    def _record_success(self, name: str) -> None:
        health = self._health[name]
        health.successes += 1
        health.failures = 0
        health.cool_down_until = 0.0
        health.last_error = ""

    # ----------------------------------------------------------- completion
    def complete_with(self, provider: str, system_prompt: str, prompt: str,
                      capability: str | None = None) -> RouteResult:
        """Call one named provider directly, with the same health accounting.

        Used by benchmarks and operator diagnostics; normal work must go through
        :meth:`complete` so routing rules still apply.
        """
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("prompt must be non-empty text")
        adapter = self._adapters.get(provider)
        if adapter is None:
            raise RouterError(f"provider {provider!r} is not configured")
        if capability is not None and capability not in adapter.capabilities:
            raise RouterError(f"provider {provider!r} does not declare {capability!r}")
        spec = next(item for item in self.providers if item.name == provider)
        started = time.perf_counter()
        try:
            text = adapter.complete(system_prompt, prompt)
        except Exception as exc:
            message = f"{provider}: {type(exc).__name__}: {exc}"
            self._record_failure(provider, message)
            return RouteResult(ok=False, provider=provider, text="", error=message,
                               capability=capability,
                               latency_ms=(time.perf_counter() - started) * 1000.0,
                               attempts=1)
        self._record_success(provider)
        tokens, cost = self.estimated_cost(spec.name, prompt, text)
        health = self._health[provider]
        health.requests += 1
        health.estimated_tokens += tokens
        health.estimated_cost += cost
        return RouteResult(ok=True, provider=provider, text=text,
                           capability=capability, model=spec.model,
                           latency_ms=(time.perf_counter() - started) * 1000.0,
                           attempts=1, estimated_cost=round(cost, 6),
                           estimated_tokens=tokens)

    def _no_provider_reason(self, capability: str | None) -> str:
        """Explain an empty candidate list instead of a blanket error."""
        if not self.providers:
            return "no providers are configured"
        if not self._adapters:
            return "every configured provider was rejected at construction"
        if capability:
            available = sorted({item for adapter in self._adapters.values()
                                for item in adapter.capabilities})
            return (f"no provider declares the {capability!r} capability "
                    f"(available: {', '.join(available) or 'none'})")
        return "no provider is usable right now"

    def probe(self, prompt: str = "Reply with the single word: ready",
              ) -> dict[str, Any]:
        """Call every configured provider once and report what actually happened.

        A probe spends tokens, so it is an operator command, not part of normal
        routing. Failures go through the same health accounting as real work, so
        a provider that fails a probe is cooled down for real tasks too.
        """
        names = self.adapter_names()
        items: list[dict[str, Any]] = []
        for name in names:
            result = self.complete_with(
                name, "You are a health probe for an API client. Answer briefly.",
                prompt)
            items.append({
                "provider": name,
                "ok": result.ok,
                "latency_ms": round(result.latency_ms, 2),
                "error": result.error or "",
                "reply": result.text[:80],
                "estimated_tokens": result.estimated_tokens,
                "estimated_cost": round(result.estimated_cost, 6),
            })
        return {
            "ok": bool(items) and all(item["ok"] for item in items),
            "providers": len(items),
            "items": items,
            "note": "" if items else "no provider is configured",
        }

    def complete(self, system_prompt: str, prompt: str,
                 capability: str | None = None) -> RouteResult:
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("prompt must be non-empty text")
        errors: list[str] = []
        attempts = 0
        skipped = 0
        for spec in self._ordered(capability):
            adapter = self._adapters.get(spec.name)
            if adapter is None:
                continue
            if not self._available(spec.name):
                errors.append(f"{spec.name}: cooling down after repeated failures")
                skipped += 1
                continue
            for attempt in range(2):
                attempts += 1
                started = time.perf_counter()
                try:
                    text = adapter.complete(system_prompt, prompt)
                except Exception as exc:  # any adapter failure moves to the next provider
                    message = f"{spec.name}#{attempt + 1}: {type(exc).__name__}: {exc}"
                    errors.append(message)
                    self._record_failure(spec.name, message)
                    if attempt == 0:
                        time.sleep(1.0)
                    continue
                self._record_success(spec.name)
                tokens, cost = self.estimated_cost(spec.name, prompt, text)
                health = self._health[spec.name]
                health.requests += 1
                health.estimated_tokens += tokens
                health.estimated_cost += cost
                return RouteResult(
                    ok=True,
                    provider=spec.name,
                    text=text,
                    capability=capability,
                    model=spec.model,
                    latency_ms=(time.perf_counter() - started) * 1000.0,
                    attempts=attempts,
                    estimated_cost=round(cost, 6),
                    estimated_tokens=tokens,
                )
        if not errors:
            errors.append(self._no_provider_reason(capability))
        # No provider was called: the outcome says nothing about this task, so
        # the caller may give the attempt back and try again later.
        return RouteResult(
            transient=bool(skipped and not attempts),
            ok=False,
            provider="local-heuristic",
            text="",
            error=" | ".join(errors),
            capability=capability,
            attempts=attempts,
        )
