"""Ephemeral, allowlisted workspace for data-only source and patch materialization.

This is filesystem isolation from the checkout, not an OS security sandbox.
It deliberately executes no code and starts no subprocesses.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Mapping, Callable

from .patch_validation import ValidatedUpdate, ValidationLimits, validate_file_updates


class EphemeralWorkspace:
    def __init__(self, allowed_paths: set[str] | frozenset[str],
                 max_files: int = 40, max_file_bytes: int = 256_000,
                 max_total_bytes: int = 2_000_000):
        if not isinstance(allowed_paths, (set, frozenset)) or not allowed_paths:
            raise ValueError("an explicit non-empty path allowlist is required")
        if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
            raise NotImplementedError("platform lacks required no-follow directory primitives")
        self.allowed_paths = frozenset(allowed_paths)
        self._limits = dict(max_files=max_files, max_file_bytes=max_file_bytes,
                            max_total_bytes=max_total_bytes)
        self._temp = tempfile.TemporaryDirectory(prefix="osiris-worker-")
        self.root = Path(self._temp.name)
        self._closed = False

    def close(self) -> None:
        if not self._closed:
            self._temp.cleanup()
            self._closed = True

    def __enter__(self) -> "EphemeralWorkspace":
        if self._closed:
            raise RuntimeError("workspace is closed")
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _write(self, update: ValidatedUpdate, *, replace: bool) -> None:
        if self._closed:
            raise RuntimeError("workspace is closed")
        parts = update.path.split("/")
        directory_fd = os.open(self.root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            for part in parts[:-1]:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=directory_fd)
                except FileExistsError:
                    pass
                child_fd = os.open(part, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) |
                                   getattr(os, "O_NOFOLLOW", 0), dir_fd=directory_fd)
                os.close(directory_fd)
                directory_fd = child_fd
            flags = os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
            flags |= os.O_TRUNC if replace else os.O_EXCL
            file_fd = os.open(parts[-1], flags, 0o600, dir_fd=directory_fd)
            try:
                data = update.content.encode("utf-8")
                view = memoryview(data)
                while view:
                    written = os.write(file_fd, view)
                    view = view[written:]
            finally:
                os.close(file_fd)
        finally:
            os.close(directory_fd)

    def materialize(self, source_files: Mapping[str, str]) -> tuple[str, ...]:
        validated = validate_file_updates(source_files, allowed_paths=self.allowed_paths,
                                          limits=ValidationLimits(**self._limits))
        for update in validated:
            self._write(update, replace=False)
        return tuple(item.path for item in validated)

    def apply_updates(self, updates: Mapping[str, str], *,
                      lease_guard: Callable[[], None]) -> tuple[str, ...]:
        """Apply validated text updates, checking the lease immediately per file."""
        validated = validate_file_updates(updates, allowed_paths=self.allowed_paths,
                                          limits=ValidationLimits(**self._limits))
        if not callable(lease_guard):
            raise ValueError("lease_guard callback is required")
        for update in validated:
            lease_guard()
            self._write(update, replace=True)
        return tuple(item.path for item in validated)

    def read_text(self, path: str) -> str:
        validated = validate_file_updates({path: ""}, allowed_paths=self.allowed_paths,
                                          limits=ValidationLimits(**self._limits))
        normalized = validated[0].path
        parts = normalized.split("/")
        directory_fd = os.open(self.root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            for part in parts[:-1]:
                child_fd = os.open(part, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) |
                                   getattr(os, "O_NOFOLLOW", 0), dir_fd=directory_fd)
                os.close(directory_fd)
                directory_fd = child_fd
            file_fd = os.open(parts[-1], os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
                              dir_fd=directory_fd)
            try:
                chunks = []
                total = 0
                while True:
                    chunk = os.read(file_fd, 65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > self._limits["max_file_bytes"]:
                        raise ValueError("workspace file exceeds read limit")
                    chunks.append(chunk)
                return b"".join(chunks).decode("utf-8")
            finally:
                os.close(file_fd)
        finally:
            os.close(directory_fd)
