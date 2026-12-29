"""Fail-closed runtime configuration for the autonomous developer."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RuntimeConfig:
    state_dir: Path
    cycle_interval_seconds: int = 300
    max_tasks_per_run: int = 1
    max_source_bytes: int = 200_000
    autonomous_enabled: bool = False

    @classmethod
    def from_env(cls) -> "RuntimeConfig":
        def integer(name: str, default: int, minimum: int, maximum: int) -> int:
            raw = os.environ.get(name, str(default))
            try:
                value = int(raw)
            except ValueError as exc:
                raise ValueError(f"{name} must be an integer") from exc
            if not minimum <= value <= maximum:
                raise ValueError(f"{name} must be between {minimum} and {maximum}")
            return value

        state_dir = Path(os.environ.get(
            "OSIRIS_AD_HOME", str(Path.home() / ".osiris-autonomous-developer")
        )).expanduser()
        enabled_raw = os.environ.get("OSIRIS_AUTONOMOUS_ENABLED", "false").lower()
        if enabled_raw not in {"true", "false"}:
            raise ValueError("OSIRIS_AUTONOMOUS_ENABLED must be true or false")
        return cls(
            state_dir=state_dir,
            cycle_interval_seconds=integer("OSIRIS_CYCLE_INTERVAL", 300, 30, 86400),
            max_tasks_per_run=integer("OSIRIS_MAX_TASKS_PER_RUN", 1, 1, 10),
            max_source_bytes=integer("OSIRIS_MAX_SOURCE_BYTES", 200000, 1024, 2000000),
            autonomous_enabled=enabled_raw == "true",
        )
