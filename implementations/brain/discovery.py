"""Discover the models a configured provider actually serves, and score them.

The catalogue could already take a curated JSON index and score entries from
operator-supplied evidence. This module closes the loop with a live source that
needs no account beyond the one already configured: the provider's own model
list. Discovery registers what the endpoint reports, and nothing else - it never
approves an entry, and every candidate still passes the same slug, provenance and
injection screening as a manual registration.

Reliability is not guessed either. It is computed from the router's own record of
requests, successes and failures for that provider, so a model entry reflects
what actually happened when the Brain called it. A provider that has served no
requests yet gets no reliability score: an untested provider is unknown, which is
not the same as 0.5.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from .catalog import Capability, Catalog
from .router import ModelRouter, RouterError, validated_endpoint
from .config import ProviderSpec

GET = Callable[[str, dict[str, str], float, int], dict[str, Any]]

_SLUG_ALLOWED = re.compile(r"[^a-z0-9_.-]+")


class DiscoveryError(ValueError):
    """A provider model list that cannot be used as evidence."""


def _http_get_json(url: str, headers: dict[str, str], timeout: float,
                   max_bytes: int) -> dict[str, Any]:
    request = urllib.request.Request(url, headers=dict(headers), method="GET")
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


def slugify(text: str, limit: int = 63) -> str:
    """A catalogue name from a model id; the id itself is kept as the version."""
    slug = _SLUG_ALLOWED.sub("-", (text or "").strip().lower()).strip("-.")
    slug = re.sub(r"-{2,}", "-", slug)
    if not slug:
        raise DiscoveryError(f"model id {text!r} cannot become a catalogue name")
    return slug[:limit].rstrip("-.")


class ProviderDiscovery:
    """Read a provider's model list and turn the router's record into scores."""

    MAX_MODELS = 200

    def __init__(self, catalog: Catalog, router: ModelRouter,
                 http_get: GET | None = None) -> None:
        self.catalog = catalog
        self.router = router
        self._get = http_get or _http_get_json

    def _spec(self, provider: str) -> ProviderSpec:
        for spec in self.router.providers:
            if spec.name == provider:
                return spec
        known = ", ".join(spec.name for spec in self.router.providers)
        raise DiscoveryError(f"unknown provider {provider!r}; configured: "
                             f"{known or 'none'}")

    def model_list_url(self, provider: str) -> str:
        """The provider's own model endpoint, built from the configured base URL."""
        spec = self._spec(provider)
        base = validated_endpoint(spec.base_url)
        if spec.kind == "openai_compatible":
            return f"{base}/models"
        if spec.kind == "gemini":
            return f"{base}/models"
        raise DiscoveryError(f"provider kind {spec.kind!r} has no model list")

    def list_models(self, provider: str) -> dict[str, Any]:
        """Ask the provider which models it serves. Raises on an unusable answer."""
        spec = self._spec(provider)
        url = self.model_list_url(provider)
        headers = {"Accept": "application/json"}
        if spec.api_key:
            headers["Authorization"] = f"Bearer {spec.api_key}"
        data = self._get(url, headers, spec.timeout_sec, spec.max_response_bytes)
        models = self._parse(spec, data)
        if not models:
            raise DiscoveryError(f"{provider} reported no models")
        return {"provider": provider, "url": url, "models": models,
                "count": len(models)}

    def _parse(self, spec: ProviderSpec, data: dict[str, Any]) -> list[str]:
        if spec.kind == "openai_compatible":
            entries = data.get("data")
            if not isinstance(entries, list):
                raise DiscoveryError("an OpenAI-compatible model list needs a"
                                     " 'data' array")
            ids = [entry.get("id") for entry in entries if isinstance(entry, dict)]
        elif spec.kind == "gemini":
            entries = data.get("models")
            if not isinstance(entries, list):
                raise DiscoveryError("a Gemini model list needs a 'models' array")
            ids = [str(entry.get("name") or "").removeprefix("models/")
                   for entry in entries if isinstance(entry, dict)]
        else:
            raise DiscoveryError(f"provider kind {spec.kind!r} has no model list")
        found = sorted({str(item).strip() for item in ids if str(item or "").strip()})
        if len(found) > self.MAX_MODELS:
            raise DiscoveryError(f"{spec.name} reported more than {self.MAX_MODELS}"
                                 " models; refusing to register an unbounded list")
        return found

    def discover(self, provider: str, *, license_name: str,
                 price_model: str = "unknown", monthly_cost_usd: float = 0.0,
                 quota_note: str = "") -> dict[str, Any]:
        """Register every model the provider reports, unapproved and idempotent."""
        listing = self.list_models(provider)
        spec = self._spec(provider)
        registered: list[str] = []
        existing: list[str] = []
        rejected: list[dict[str, Any]] = []
        for model in listing["models"]:
            try:
                name = slugify(f"{provider}-{model}")
            except DiscoveryError as exc:
                rejected.append({"model": model, "reasons": [str(exc)]})
                continue
            candidate = Capability(
                name=name, kind="provider", version=model,
                license=license_name, source_url=listing["url"],
                description=(f"Модель {model}, обнаружена в каталоге провайдера "
                             f"{provider} ({spec.kind})."),
                requires_approval=True, confidence=0.5,
                price_model=price_model,
                monthly_cost_usd=float(monthly_cost_usd),
                quota_note=quota_note or f"квота задаётся провайдером {provider}",
            )
            try:
                self.catalog.register(candidate)
            except ValueError as exc:
                message = str(exc)
                if "already registered" in message:
                    existing.append(name)
                else:
                    rejected.append({"model": model, "reasons": [message]})
                continue
            registered.append(name)
        return {"provider": provider, "url": listing["url"],
                "found": listing["count"], "registered": registered,
                "already_known": existing, "rejected": rejected,
                "approved": False,
                "note": "обнаружение не является одобрением: запись остаётся "
                        "в статусе screened"}

    def refresh(self, *, license_name: str = "unknown",
                providers: list[str] | None = None,
                price_model: str = "unknown",
                monthly_cost_usd: float = 0.0,
                quota_note: str = "") -> dict[str, Any]:
        """One recurring pass: discover, measure, score, and queue for a human.

        Every step is additive or measurement only. Nothing here activates a
        capability: a ready entry is reported as waiting for a human approval,
        and the approval path in the catalogue is unchanged.
        """
        targets = providers if providers else [item["name"]
                                               for item in self._provider_view()]
        discovered: list[dict[str, Any]] = []
        unreachable: list[dict[str, Any]] = []
        for name in targets:
            try:
                discovered.append(self.discover(
                    name, license_name=license_name, price_model=price_model,
                    monthly_cost_usd=monthly_cost_usd, quota_note=quota_note))
            except Exception as exc:
                # One unreachable provider must not abort the pass for the rest;
                # the transport is injectable, so the failure type is not fixed.
                unreachable.append({"provider": name,
                                    "reason": f"{type(exc).__name__}: {exc}"[:300]})
        measured = self.sync_reliability()
        queue: list[dict[str, Any]] = []
        for item in self.catalog.list():
            assessment = self.catalog.assess(item["name"])
            if assessment["recommendation"] == "approve":
                queue.append({"name": item["name"], "status": item["status"],
                              "score": assessment["score"],
                              "action": "human approval required"})
            elif assessment["recommendation"] == "reject":
                queue.append({"name": item["name"], "status": item["status"],
                              "score": assessment["score"],
                              "action": "reject"})
        return {
            "providers": targets,
            "discovered": [{"provider": run["provider"],
                            "new": run["registered"],
                            "already_known": run["already_known"],
                            "rejected": run["rejected"]} for run in discovered],
            "unreachable": unreachable,
            "measured": measured["updated"],
            "unmeasured": measured["unmeasured"],
            "decisions_waiting": queue,
            "activated": [],
            "note": "повторный проход ничего не активирует: включение требует "
                    "решения человека через одобрение в каталоге",
        }

    def _provider_view(self) -> list[dict[str, Any]]:
        return [{"name": spec.name} for spec in self.router.providers]

    def sync_reliability(self, provider: str | None = None) -> dict[str, Any]:
        """Write the router's measured reliability onto the entries it describes.

        Only providers that have served at least one request get a score; an
        untested provider is reported as unmeasured rather than given a number.
        """
        health = self.router.health_snapshot()
        providers = [provider] if provider else sorted(health)
        updated: list[dict[str, Any]] = []
        unmeasured: list[dict[str, Any]] = []
        for name in providers:
            if name not in health:
                raise DiscoveryError(f"unknown provider {name!r}")
            record = health[name]
            successes = int(record.get("successes") or 0)
            failures = int(record.get("failures") or 0)
            requests = int(record.get("requests") or 0)
            # requests counts successes only, and a success clears the failure
            # streak, so the attempt count has to be the larger of the two.
            attempts = max(requests, successes + failures)
            if attempts <= 0:
                unmeasured.append({"provider": name,
                                   "reason": "no requests yet"})
                continue
            reliability = max(0.0, min(1.0, successes / attempts))
            base = validated_endpoint(self._spec(name).base_url)
            touched = 0
            for item in self.catalog.list(kind="provider"):
                if not item["source_url"].startswith(base):
                    continue
                self.catalog.set_reliability(
                    item["name"], reliability,
                    note=f"{successes}/{requests} успешных вызовов",
                    source=f"router:{name}")
                touched += 1
            updated.append({"provider": name, "reliability": round(reliability, 6),
                            "attempts": attempts, "successes": successes,
                            "failures": failures, "entries": touched})
        return {"updated": updated, "unmeasured": unmeasured}
