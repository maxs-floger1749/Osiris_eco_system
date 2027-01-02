"""Resource and component health: disk, memory, load and database growth.

Everything is read through small injectable probes so tests never depend on the
host. Thresholds are advisory by default: ``snapshot`` reports ``warnings`` and a
``status`` of ``ok|degraded|critical``, while ``preflight`` lets the runtime
refuse to start new work when the machine cannot support it (fail-closed).
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

DISK_WARN_PERCENT = 85.0
DISK_CRITICAL_PERCENT = 95.0
MEMORY_WARN_PERCENT = 85.0
MEMORY_CRITICAL_PERCENT = 95.0
LOAD_WARN_PER_CPU = 2.0
LOAD_CRITICAL_PER_CPU = 4.0


class ResourceBlocked(RuntimeError):
    """The host cannot safely start new work."""


@dataclass(frozen=True)
class ResourceSnapshot:
    disk_total_bytes: int
    disk_free_bytes: int
    memory_total_bytes: int
    memory_available_bytes: int
    cpu_count: int
    load_1m: float
    db_bytes: int
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def disk_used_percent(self) -> float:
        if self.disk_total_bytes <= 0:
            return 0.0
        used = self.disk_total_bytes - self.disk_free_bytes
        return round(100.0 * used / self.disk_total_bytes, 2)

    @property
    def memory_used_percent(self) -> float:
        if self.memory_total_bytes <= 0:
            return 0.0
        used = self.memory_total_bytes - self.memory_available_bytes
        return round(100.0 * used / self.memory_total_bytes, 2)

    @property
    def load_per_cpu(self) -> float:
        return round(self.load_1m / max(self.cpu_count, 1), 3)

    @property
    def status(self) -> str:
        if (self.disk_used_percent >= DISK_CRITICAL_PERCENT
                or self.memory_used_percent >= MEMORY_CRITICAL_PERCENT
                or self.load_per_cpu >= LOAD_CRITICAL_PER_CPU):
            return "critical"
        if self.warnings:
            return "degraded"
        return "ok"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "disk_total_bytes": self.disk_total_bytes,
            "disk_free_bytes": self.disk_free_bytes,
            "disk_used_percent": self.disk_used_percent,
            "memory_total_bytes": self.memory_total_bytes,
            "memory_available_bytes": self.memory_available_bytes,
            "memory_used_percent": self.memory_used_percent,
            "cpu_count": self.cpu_count,
            "load_1m": self.load_1m,
            "load_per_cpu": self.load_per_cpu,
            "db_bytes": self.db_bytes,
            "warnings": list(self.warnings),
            "thresholds": {
                "disk_warn_percent": DISK_WARN_PERCENT,
                "disk_critical_percent": DISK_CRITICAL_PERCENT,
                "memory_warn_percent": MEMORY_WARN_PERCENT,
                "memory_critical_percent": MEMORY_CRITICAL_PERCENT,
                "load_warn_per_cpu": LOAD_WARN_PER_CPU,
                "load_critical_per_cpu": LOAD_CRITICAL_PER_CPU,
            },
        }


def _memory_from_proc(path: str = "/proc/meminfo") -> tuple[int, int]:
    """Return (total, available) bytes from /proc/meminfo, or (0, 0)."""
    try:
        with open(path, encoding="utf-8") as handle:
            fields: dict[str, int] = {}
            for line in handle:
                key, _, rest = line.partition(":")
                parts = rest.split()
                if parts and parts[0].isdigit():
                    fields[key.strip()] = int(parts[0]) * 1024
    except OSError:
        return 0, 0
    return fields.get("MemTotal", 0), fields.get("MemAvailable", 0)


def _probe_load() -> tuple[float, float, float]:
    """Read the load average, or refuse on platforms that do not expose it.

    ``os.getloadavg`` is missing on Android (Termux) and Windows, so it must be
    looked up at call time: as a default argument it aborted the import of this
    module and, with it, the whole Brain.
    """
    probe = getattr(os, "getloadavg", None)
    if probe is None:
        raise OSError("load average is unavailable on this platform")
    return probe()


def snapshot(db_path: Path | str, *,
             disk_usage: Callable[[str], tuple[int, int, int]] = shutil.disk_usage,
             memory_probe: Callable[[], tuple[int, int]] = _memory_from_proc,
             load_probe: Callable[[], tuple[float, float, float]] | None = None,
             cpu_count: Callable[[], int] = os.cpu_count) -> ResourceSnapshot:
    """Collect one resource snapshot; every probe is replaceable in tests."""
    if load_probe is None:
        load_probe = _probe_load
    path = Path(db_path)
    directory = path.parent if path.parent.exists() else Path.cwd()
    total, _used, free = disk_usage(str(directory))
    memory_total, memory_available = memory_probe()
    try:
        load_1m = float(load_probe()[0])
    except (OSError, AttributeError):
        load_1m = 0.0
    cores = int(cpu_count() or 1)
    try:
        db_bytes = path.stat().st_size
    except OSError:
        db_bytes = 0

    warnings: list[str] = []
    disk_percent = 100.0 * (total - free) / total if total > 0 else 0.0
    if disk_percent >= DISK_WARN_PERCENT:
        warnings.append(f"disk {disk_percent:.1f}% used")
    if memory_total > 0:
        memory_percent = 100.0 * (memory_total - memory_available) / memory_total
        if memory_percent >= MEMORY_WARN_PERCENT:
            warnings.append(f"memory {memory_percent:.1f}% used")
    if load_1m / max(cores, 1) >= LOAD_WARN_PER_CPU:
        warnings.append(f"load {load_1m:.2f} on {cores} cpu")

    return ResourceSnapshot(
        disk_total_bytes=int(total), disk_free_bytes=int(free),
        memory_total_bytes=int(memory_total),
        memory_available_bytes=int(memory_available),
        cpu_count=cores, load_1m=round(load_1m, 3), db_bytes=int(db_bytes),
        warnings=tuple(warnings),
    )


def preflight(snapshot_value: ResourceSnapshot) -> None:
    """Refuse to start work when a hard resource limit is already breached."""
    if snapshot_value.status == "critical":
        raise ResourceBlocked(
            "host resources are critical: " + "; ".join(snapshot_value.warnings))
