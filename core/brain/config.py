from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class ProviderSpec:
    name: str
    kind: str  # "gemini" | "openai_compatible"
    model: str
    base_url: str = ""
    api_key: str = ""


@dataclass(frozen=True)
class BrainConfig:
    root_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parents[2])
    sqlite_path: Path = field(
        default_factory=lambda: Path(
            os.getenv("OSIRIS_BRAIN_DB", "")
            or (Path(__file__).resolve().parents[2] / "data" / "osiris_brain.db")
        )
    )
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", "").strip())
    default_persona: str = field(default_factory=lambda: os.getenv("OSIRIS_PERSONA", "analytical"))
    providers: tuple[ProviderSpec, ...] = field(default_factory=list)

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
                )
            )
        specs.append(
            ProviderSpec(
                name="local-ollama",
                kind="openai_compatible",
                model=ollama_model,
                base_url=ollama_url,
                api_key="",
            )
        )
        return cls(providers=tuple(specs))
