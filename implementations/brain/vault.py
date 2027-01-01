"""Client for the RSLN vault contract: approved operations, no key material.

RSLN owns the keys. The Brain is allowed to ask for two things — seal this, open
that — and receives ciphertext or plaintext, never a key, a seed or a master
secret. Keeping that asymmetry is the whole point: a compromised Brain cannot
decrypt a vault it never held the key for, and a rotated key does not require a
Brain redeploy.

The wire contract is versioned and small (``docs/projects/RSLN-CONTRACT.md``);

    GET  /v1/health   -> {"service","contract_version","capabilities"}
    POST /v1/seal     {"purpose","plaintext_b64","aad"} -> ciphertext envelope
    POST /v1/open     {"purpose","ciphertext_b64","key_id","aad"} -> plaintext
    POST /v1/hash     {"password"} -> password record
    POST /v1/verify   {"password","record"} -> {"matches": bool}

Every response is validated before it is believed: an envelope without a key id
or with an unknown contract version is an error, not data.
"""
from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass, field
from typing import Any, Mapping

from .github import urllib_transport

CONTRACT_VERSION = 1
SERVICE_NAME = "rsln"
DEFAULT_TIMEOUT_SEC = 15.0
MAX_RESPONSE_BYTES = 4_000_000
MAX_PLAINTEXT_BYTES = 1_000_000

SEAL_ACTION = "vault.seal"
OPEN_ACTION = "vault.open"


class VaultError(RuntimeError):
    """The vault refused the request or answered something unusable."""


class VaultDenied(PermissionError):
    """Authentication or policy refused the request."""


class VaultUnavailable(VaultError):
    """The vault could not be reached; retrying may help later."""


@dataclass
class VaultClient:
    endpoint: str
    token: str = ""
    transport: Any = None
    timeout_sec: float = DEFAULT_TIMEOUT_SEC
    max_plaintext_bytes: int = MAX_PLAINTEXT_BYTES
    _capabilities: tuple[str, ...] = field(default=(), repr=False)

    def __post_init__(self) -> None:
        endpoint = str(self.endpoint or "").strip()
        if not endpoint:
            raise VaultError("a vault endpoint is required")
        if not endpoint.startswith(("http://", "https://")):
            raise VaultError("the vault endpoint must be an http(s) URL")
        self.endpoint = endpoint.rstrip("/")
        if self.transport is None:
            self.transport = urllib_transport
        if not 0 < float(self.timeout_sec) <= 120:
            raise VaultError("timeout_sec must be between 0 and 120")

    # ------------------------------------------------------------- plumbing
    def _url(self, path: str) -> str:
        return f"{self.endpoint}{path}"

    def _call(self, method: str, path: str, payload: Mapping[str, Any] | None
              ) -> dict[str, Any]:
        body = None if payload is None else json.dumps(
            payload, ensure_ascii=False).encode("utf-8")
        headers = {"Accept": "application/json",
                   "Content-Type": "application/json",
                   "User-Agent": "osiris-brain/1"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            status, raw = self.transport(method, self._url(path), body, headers,
                                         float(self.timeout_sec))
        except OSError as exc:  # connection refused, DNS, timeout
            raise VaultUnavailable(f"vault is unreachable: {exc}") from exc
        if status in (401, 403):
            raise VaultDenied(f"vault refused the request (HTTP {status})")
        if status == 404:
            raise VaultError(f"vault has no route {path}")
        if status >= 500:
            raise VaultUnavailable(f"vault failed with HTTP {status}")
        if status != 200:
            raise VaultError(f"vault answered HTTP {status}")
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise VaultError("vault answered with invalid JSON") from exc
        if not isinstance(data, dict):
            raise VaultError("vault answered with a non-object body")
        return data

    # ------------------------------------------------------------ operations
    def health(self) -> dict[str, Any]:
        data = self._call("GET", "/v1/health", None)
        version = data.get("contract_version")
        if version != CONTRACT_VERSION:
            raise VaultError(
                f"vault speaks contract version {version!r}, this client speaks "
                f"{CONTRACT_VERSION}")
        capabilities = tuple(str(item) for item in data.get("capabilities") or ())
        self._capabilities = capabilities
        return {"service": str(data.get("service") or ""),
                "contract_version": version,
                "capabilities": list(capabilities)}

    @property
    def capabilities(self) -> tuple[str, ...]:
        return self._capabilities

    def seal(self, purpose: str, plaintext: bytes, *,
             aad: Mapping[str, Any] | None = None) -> dict[str, Any]:
        if not isinstance(plaintext, (bytes, bytearray)):
            raise VaultError("seal needs bytes")
        if len(plaintext) > self.max_plaintext_bytes:
            raise VaultError("plaintext exceeds the configured size limit")
        data = self._call("POST", "/v1/seal", {
            "contract_version": CONTRACT_VERSION,
            "purpose": _purpose(purpose),
            "plaintext_b64": base64.b64encode(bytes(plaintext)).decode("ascii"),
            "aad": dict(aad or {}),
        })
        envelope = {
            "ciphertext_b64": str(data.get("ciphertext_b64") or ""),
            "key_id": str(data.get("key_id") or ""),
            "algorithm": str(data.get("algorithm") or ""),
            "version": data.get("version", CONTRACT_VERSION),
            "purpose": _purpose(purpose),
        }
        if not envelope["ciphertext_b64"] or not envelope["key_id"]:
            raise VaultError("vault returned an envelope without ciphertext or key id")
        if envelope["version"] != CONTRACT_VERSION:
            raise VaultError(f"vault returned envelope version {envelope['version']!r}")
        _decode_b64(envelope["ciphertext_b64"], "ciphertext")
        return envelope

    def open(self, purpose: str, envelope: Mapping[str, Any], *,
             aad: Mapping[str, Any] | None = None) -> bytes:
        if not isinstance(envelope, Mapping):
            raise VaultError("open needs an envelope")
        ciphertext = str(envelope.get("ciphertext_b64") or "")
        key_id = str(envelope.get("key_id") or "")
        if not ciphertext or not key_id:
            raise VaultError("an envelope needs ciphertext_b64 and key_id")
        data = self._call("POST", "/v1/open", {
            "contract_version": CONTRACT_VERSION,
            "purpose": _purpose(purpose),
            "ciphertext_b64": ciphertext,
            "key_id": key_id,
            "aad": dict(aad or {}),
        })
        plaintext = _decode_b64(str(data.get("plaintext_b64") or ""), "plaintext")
        if len(plaintext) > self.max_plaintext_bytes:
            raise VaultError("vault returned more plaintext than the size limit")
        return plaintext

    def hash_password(self, password: str) -> dict[str, Any]:
        if not isinstance(password, str) or not password:
            raise VaultError("a password is required")
        data = self._call("POST", "/v1/hash", {"password": password,
                                               "contract_version": CONTRACT_VERSION})
        record = {
            "algorithm": str(data.get("algorithm") or ""),
            "iterations": int(data.get("iterations") or 0),
            "salt_b64": str(data.get("salt_b64") or ""),
            "hash_b64": str(data.get("hash_b64") or ""),
        }
        if not record["algorithm"] or not record["salt_b64"] or not record["hash_b64"]:
            raise VaultError("vault returned an incomplete password record")
        if record["iterations"] < 100_000:
            raise VaultError(
                f"vault used {record['iterations']} iterations, which is below the "
                "100000 floor this client accepts")
        return record

    def verify_password(self, password: str, record: Mapping[str, Any]) -> bool:
        if not isinstance(password, str) or not password:
            raise VaultError("a password is required")
        if not isinstance(record, Mapping) or not record.get("hash_b64"):
            raise VaultError("verify needs a password record")
        data = self._call("POST", "/v1/verify", {
            "contract_version": CONTRACT_VERSION,
            "password": password,
            "record": dict(record),
        })
        matches = data.get("matches")
        if not isinstance(matches, bool):
            raise VaultError("vault answered verify without a boolean result")
        return matches


def _purpose(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise VaultError("a purpose is required")
    purpose = value.strip()
    if len(purpose) > 64:
        raise VaultError("a purpose must be 64 characters or fewer")
    return purpose


def _decode_b64(value: str, what: str) -> bytes:
    try:
        return base64.b64decode(value.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
        raise VaultError(f"vault returned invalid base64 for {what}") from exc


def plan_from_env(environ: Mapping[str, str]) -> dict[str, str]:
    """Read the vault settings without inventing defaults."""
    endpoint = str(environ.get("OSIRIS_VAULT_URL") or "").strip()
    token = str(environ.get("OSIRIS_VAULT_TOKEN") or "").strip()
    if not endpoint:
        raise VaultError("OSIRIS_VAULT_URL is not set")
    return {"endpoint": endpoint, "token": token}


__all__ = [
    "CONTRACT_VERSION",
    "OPEN_ACTION",
    "SEAL_ACTION",
    "VaultClient",
    "VaultDenied",
    "VaultError",
    "VaultUnavailable",
    "plan_from_env",
]
