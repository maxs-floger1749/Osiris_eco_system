"""Supervisor notification (systemd sd_notify) for long-running Brain processes.

A supervised process should say that it started, that it is still making
progress, and that it is stopping. Under systemd the supervisor passes a
datagram socket in ``NOTIFY_SOCKET``; outside systemd there is none and every
call here is a silent no-op, so the same code runs in a terminal, in a test and
under systemd.

Progress is reported from the work loop itself rather than from a timer: a loop
that is wedged reports nothing, so ``WatchdogSec`` restarts it instead of being
reassured by a live-but-stuck process.
"""
from __future__ import annotations

import os
import socket
import threading


def _target(socket_path: str) -> str | bytes:
    """Abstract sockets appear in NOTIFY_SOCKET with a leading ``@``."""
    if socket_path.startswith("@"):
        return b"\0" + socket_path[1:].encode("utf-8")
    return socket_path


def notify(state: str, socket_path: str | None = None) -> bool:
    """Send one state line; return ``False`` when no supervisor is listening."""
    path = socket_path if socket_path is not None else os.getenv("NOTIFY_SOCKET", "")
    if not path:
        return False
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        sock.sendto(state.encode("utf-8"), _target(path))
    except OSError:
        return False
    finally:
        sock.close()
    return True


class Progress:
    """Report readiness, liveness and shutdown to a supervisor."""

    def __init__(self, socket_path: str | None = None) -> None:
        self.socket_path = (socket_path if socket_path is not None
                            else os.getenv("NOTIFY_SOCKET", ""))
        self.beats = 0
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return bool(self.socket_path)

    def ready(self, status: str = "") -> bool:
        return notify("READY=1" + (f"\nSTATUS={status}" if status else ""),
                      self.socket_path)

    def beat(self) -> bool:
        with self._lock:
            self.beats += 1
        return notify("WATCHDOG=1", self.socket_path)

    def stop(self, status: str = "") -> bool:
        return notify("STOPPING=1" + (f"\nSTATUS={status}" if status else ""),
                      self.socket_path)
