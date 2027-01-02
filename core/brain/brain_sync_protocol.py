from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List


@dataclass
class ClientSyncEnvelope:
    client_id: str
    platform: str
    project: str
    last_event_id: str = ""
    voice_available: bool = False
    pending_actions: List[Dict[str, Any]] = field(default_factory=list)

    def to_payload(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["transport_mode"] = "voice" if self.voice_available else "text-fallback"
        return payload


def build_android_sync_envelope(
    project: str,
    client_id: str = "osiris-ultimate-android",
    last_event_id: str = "",
    voice_available: bool = False,
) -> Dict[str, Any]:
    return ClientSyncEnvelope(
        client_id=client_id,
        platform="android",
        project=project,
        last_event_id=last_event_id,
        voice_available=voice_available,
    ).to_payload()
