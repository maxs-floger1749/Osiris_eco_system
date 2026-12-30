from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional


@dataclass(frozen=True)
class VoiceConfig:
    provider: str = "text-fallback"  # "elevenlabs" | "openai-tts" | "piper-local" | "text-fallback"
    voice_id: str = "default-natural"
    language: str = "ru-RU"
    allow_text_fallback: bool = True


@dataclass(frozen=True)
class VoiceReply:
    mode: str  # "audio" | "text-fallback"
    text: str
    audio_path: Optional[str] = None
    error: Optional[str] = None


class VoiceEngine:
    """Provider-neutral voice layer with mandatory text fallback."""

    def __init__(
        self,
        config: VoiceConfig | None = None,
        tts_synth: Optional[Callable[[str, VoiceConfig], str]] = None,
        stt_transcribe: Optional[Callable[[str, VoiceConfig], str]] = None,
    ) -> None:
        self.config = config or VoiceConfig()
        self.tts_synth = tts_synth
        self.stt_transcribe = stt_transcribe

    def speak(self, text: str) -> VoiceReply:
        if self.tts_synth is not None and self.config.provider != "text-fallback":
            try:
                out_path = self.tts_synth(text, self.config)
                return VoiceReply(mode="audio", text=text, audio_path=out_path)
            except Exception as exc:
                if not self.config.allow_text_fallback:
                    raise
                return VoiceReply(mode="text-fallback", text=text, error=f"{type(exc).__name__}:{exc}")
        return VoiceReply(mode="text-fallback", text=text)

    def listen(self, audio_path: str) -> str:
        if self.stt_transcribe is None:
            raise RuntimeError("STT backend is not configured")
        return self.stt_transcribe(audio_path, self.config)
