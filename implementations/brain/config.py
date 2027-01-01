"""Fail-closed configuration for the unified OSIRIS Brain."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .sync_crypto import key_from_env

_ALL_CAPABILITIES = (
    "reasoning", "planning", "coding", "research", "verification", "summarization",
)


@dataclass(frozen=True)
class ProviderSpec:
    name: str
    kind: str  # "gemini" | "openai_compatible"
    model: str
    base_url: str = ""
    api_key: str = ""
    capabilities: tuple[str, ...] = ("reasoning",)
    timeout_sec: float = 25.0
    max_response_bytes: int = 1_000_000
    cost_per_1k_tokens: float = 0.0


def _int_env(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name, str(default))
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


def _float_env(name: str, default: float, minimum: float, maximum: float) -> float:
    raw = os.getenv(name, str(default))
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number") from exc
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


_TRUE = {"true", "1", "yes", "on"}
_FALSE = {"false", "0", "no", "off"}


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name, "true" if default else "false").strip().lower()
    if raw in _TRUE:
        return True
    if raw in _FALSE:
        return False
    raise ValueError(f"{name} must be true or false (also 1/0, yes/no, on/off)")


def _token_list_env(name: str) -> tuple[str, ...]:
    """Read-only tokens, deduplicated, with blanks dropped.

    A duplicate would only widen the read-only role to itself, but a blank entry
    would mean "no token", so both are cleaned here rather than at the call site.
    """
    raw = os.getenv(name, "")
    seen: list[str] = []
    for part in raw.split(","):
        token = part.strip()
        if token and token not in seen:
            seen.append(token)
    return tuple(seen)


def _path_env(name: str) -> "Path | None":
    raw = (os.getenv(name) or "").strip()
    return Path(raw).expanduser() if raw else None


def _allowlist_env(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.getenv(name)
    if raw is None:
        return default
    parts = tuple(part.strip() for part in raw.split(",") if part.strip())
    if not parts:
        raise ValueError(f"{name} must list at least one executable")
    return parts


def default_root() -> Path:
    """Data root for a checkout or a packaged bundle.

    Inside a ``.pyz`` the package path points into the archive file itself, so
    ``parents[2]`` is not a directory: fall back to the working directory, which
    the service units set to the state directory.
    """
    explicit = os.getenv("OSIRIS_HOME", "").strip()
    if explicit:
        return Path(explicit).expanduser()
    candidate = Path(__file__).resolve().parents[2]
    return candidate if candidate.is_dir() else Path.cwd()


@dataclass(frozen=True)
class BrainConfig:
    root_dir: Path = field(default_factory=default_root)
    sqlite_path: Path = field(
        default_factory=lambda: Path(
            os.getenv("OSIRIS_BRAIN_DB", "")
            or (default_root() / "data" / "osiris_brain.db")
        )
    )
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", "").strip())
    default_persona: str = field(default_factory=lambda: os.getenv("OSIRIS_PERSONA", "analytical"))
    providers: tuple[ProviderSpec, ...] = field(default_factory=list)
    max_parallel: int = 4
    lease_seconds: int = 300
    max_attempts: int = 3
    backoff_seconds: float = 0.5
    max_repairs: int = 1
    judge_enabled: bool = False
    judge_min_score: float = 0.6
    max_tasks_per_run: int = 20
    max_plan_tasks: int = 8
    max_goal_chars: int = 4000
    approval_ttl_seconds: int = 86400
    auth_token: str = ""
    sync_key: bytes | None = None
    vault_url: str = ""
    vault_token: str = ""
    readonly_tokens: tuple[str, ...] = ()
    require_auth: bool = True
    sandbox_enabled: bool = True
    sandbox_allowlist: tuple[str, ...] = ("python", "python3")
    sandbox_timeout_sec: float = 10.0
    sandbox_max_output_bytes: int = 20_000
    sandbox_root: Path | None = None
    workspace_root: Path | None = None
    workspace_allow_remote: bool = False
    offline: bool = False
    allow_replication: bool = False
    max_cost_per_project: float = 0.0
    db_busy_timeout_ms: int = 30000
    rate_limit_per_minute: int = 0
    rate_limit_burst: int = 0

    @classmethod
    def from_env(cls) -> "BrainConfig":
        gemini_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
        gemini_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
        ollama_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1").strip()
        ollama_model = os.getenv("OLLAMA_MODEL", "qwen2.5:7b").strip()
        openai_key = os.getenv("OPENAI_API_KEY", "").strip()
        openai_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip()
        openai_model = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()

        specs: list[ProviderSpec] = []
        if gemini_key:
            specs.append(
                ProviderSpec(
                    name="gemini-primary",
                    kind="gemini",
                    model=gemini_model,
                    base_url="https://generativelanguage.googleapis.com/v1beta",
                    api_key=gemini_key,
                    capabilities=_ALL_CAPABILITIES,
                    cost_per_1k_tokens=0.30,
                )
            )
        if openai_key:
            specs.append(
                ProviderSpec(
                    name="openai-compatible",
                    kind="openai_compatible",
                    model=openai_model,
                    base_url=openai_url,
                    api_key=openai_key,
                    capabilities=_ALL_CAPABILITIES,
                    cost_per_1k_tokens=0.60,
                )
            )
        specs.append(
            ProviderSpec(
                name="local-ollama",
                kind="openai_compatible",
                model=ollama_model,
                base_url=ollama_url,
                api_key="",
                capabilities=("reasoning", "summarization", "coding"),
                cost_per_1k_tokens=0.0,
            )
        )
        offline = _bool_env("OSIRIS_BRAIN_OFFLINE", False)
        return cls(
            providers=() if offline else tuple(specs),
            offline=offline,
            allow_replication=_bool_env("OSIRIS_ALLOW_REPLICATION", False),
            max_cost_per_project=_float_env("OSIRIS_BRAIN_MAX_COST_PER_PROJECT",
                                            0.0, 0.0, 1_000_000.0),
            sync_key=key_from_env(),
            vault_url=os.getenv("OSIRIS_VAULT_URL", "").strip(),
            vault_token=os.getenv("OSIRIS_VAULT_TOKEN", "").strip(),
            max_parallel=_int_env("OSIRIS_BRAIN_MAX_PARALLEL", 4, 1, 32),
            db_busy_timeout_ms=_int_env("OSIRIS_BRAIN_DB_TIMEOUT_MS", 30000, 0, 600000),
            rate_limit_per_minute=_int_env("OSIRIS_BRAIN_RATE_LIMIT_PER_MINUTE",
                                           0, 0, 100000),
            rate_limit_burst=_int_env("OSIRIS_BRAIN_RATE_LIMIT_BURST", 0, 0, 100000),
            lease_seconds=_int_env("OSIRIS_BRAIN_LEASE_SECONDS", 300, 10, 86400),
            max_attempts=_int_env("OSIRIS_BRAIN_MAX_ATTEMPTS", 3, 1, 20),
            backoff_seconds=_float_env("OSIRIS_BRAIN_BACKOFF_SECONDS", 0.5, 0.0, 3600.0),
            max_repairs=_int_env("OSIRIS_BRAIN_MAX_REPAIRS", 1, 0, 3),
            judge_enabled=_bool_env("OSIRIS_BRAIN_JUDGE", False),
            judge_min_score=_float_env("OSIRIS_BRAIN_JUDGE_MIN_SCORE", 0.6, 0.0, 1.0),
            max_tasks_per_run=_int_env("OSIRIS_BRAIN_MAX_TASKS_PER_RUN", 20, 1, 1000),
            max_plan_tasks=_int_env("OSIRIS_BRAIN_MAX_PLAN_TASKS", 8, 1, 20),
            max_goal_chars=_int_env("OSIRIS_BRAIN_MAX_GOAL_CHARS", 4000, 16, 20000),
            approval_ttl_seconds=_int_env("OSIRIS_BRAIN_APPROVAL_TTL", 86400, 60, 2592000),
            auth_token=os.getenv("OSIRIS_BRAIN_TOKEN", "").strip(),
            readonly_tokens=_token_list_env("OSIRIS_BRAIN_READONLY_TOKENS"),
            require_auth=_bool_env("OSIRIS_BRAIN_REQUIRE_AUTH", True),
            sandbox_enabled=_bool_env("OSIRIS_BRAIN_SANDBOX_ENABLED", True),
            sandbox_allowlist=_allowlist_env("OSIRIS_BRAIN_SANDBOX_ALLOWLIST",
                                             ("python", "python3")),
            sandbox_timeout_sec=_float_env("OSIRIS_BRAIN_SANDBOX_TIMEOUT", 10.0, 0.1, 600.0),
            sandbox_max_output_bytes=_int_env("OSIRIS_BRAIN_SANDBOX_MAX_OUTPUT",
                                              20_000, 1, 1_000_000),
            workspace_root=_path_env("OSIRIS_WORKSPACE_ROOT"),
            workspace_allow_remote=_bool_env("OSIRIS_WORKSPACE_ALLOW_REMOTE", False),
        )

    @property
    def sandbox_dir(self) -> Path:
        return Path(self.sandbox_root or (self.sqlite_path.parent / "sandbox"))

    @property
    def workspace_dir(self) -> Path:
        return Path(self.workspace_root or (self.sqlite_path.parent / "workspaces"))

def https_files(cert: str | None, key: str | None) -> tuple[str, str] | None:
    """Validate the TLS material for ``server``; None means plain HTTP.

    Both files or neither, and the private key must not be readable by anyone
    but its owner: serving an API over TLS while the key sits at 0644 is a
    worse posture than not offering TLS at all, because it looks safe.
    """
    if not cert and not key:
        return None
    if not cert or not key:
        raise ValueError("give both --https-cert and --https-key, or neither")
    paths = []
    for label, value in (("certificate", cert), ("key", key)):
        path = Path(value).expanduser()
        if not path.is_file():
            raise ValueError(f"https {label} file does not exist: {path}")
        paths.append(path)
    cert_path, key_path = paths
    mode = key_path.stat().st_mode & 0o777
    if mode & 0o077:
        raise ValueError(
            f"https key {key_path} is readable by group or others "
            f"(mode {mode:o}): chmod 600 it first")
    return str(cert_path), str(key_path)
