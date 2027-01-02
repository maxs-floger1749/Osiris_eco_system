from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Dict, Optional


@dataclass
class IdempotencyRecord:
    key: str
    task_id: str
    created_at: float
    expires_at: float


class TaskIdempotencyGuard:
    """In-memory TTL deduplicator for client task submissions."""

    def __init__(self, ttl_sec: float = 300.0, max_entries: int = 2048) -> None:
        self.ttl_sec = max(1.0, float(ttl_sec))
        self.max_entries = max(16, int(max_entries))
        self._records: Dict[str, IdempotencyRecord] = {}

    def _evict_expired(self, now: float) -> None:
        expired = [k for k, v in self._records.items() if v.expires_at <= now]
        for k in expired:
            del self._records[k]
        while len(self._records) > self.max_entries:
            oldest_key = min(self._records, key=lambda k: self._records[k].created_at)
            del self._records[oldest_key]

    def register_or_get(self, key: str, task_id: str, now: Optional[float] = None) -> tuple[bool, IdempotencyRecord]:
        """Returns (is_new, record)."""
        ts = time.monotonic() if now is None else float(now)
        self._evict_expired(ts)
        existing = self._records.get(key)
        if existing is not None and existing.expires_at > ts:
            return False, existing
        rec = IdempotencyRecord(key=key, task_id=task_id, created_at=ts, expires_at=ts + self.ttl_sec)
        self._records[key] = rec
        return True, rec
