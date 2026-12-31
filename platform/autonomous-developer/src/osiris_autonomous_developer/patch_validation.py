"""Deterministic validation for proposed repository file updates.

This module validates data only. It never writes files, applies diffs, or runs commands.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from .policy import is_protected_path, normalize_repo_path


@dataclass(frozen=True)
class ValidatedUpdate:
    path: str
    content: str
    size_bytes: int


@dataclass(frozen=True)
class ValidationLimits:
    max_files: int = 20
    max_file_bytes: int = 256_000
    max_total_bytes: int = 1_000_000


def validate_file_updates(
    updates: Mapping[str, str],
    *,
    allowed_paths: set[str] | frozenset[str],
    limits: ValidationLimits = ValidationLimits(),
) -> tuple[ValidatedUpdate, ...]:
    """Validate a complete proposed file-update mapping against an exact allowlist.

    Paths are normalized before comparison. Duplicate normalized paths, protected
    paths, non-UTF-8 text, oversized content, and paths outside the allowlist fail
    closed. The caller remains responsible for sandboxed application and tests.
    """
    if not isinstance(updates, Mapping):
        raise ValueError("updates must be a mapping of repository paths to text")
    if not isinstance(allowed_paths, (set, frozenset)):
        raise ValueError("allowed_paths must be an explicit set of paths")
    if limits.max_files < 1 or limits.max_file_bytes < 1 or limits.max_total_bytes < 1:
        raise ValueError("validation limits must be positive")
    if len(updates) > limits.max_files:
        raise ValueError("proposal exceeds the maximum number of files")

    normalized_allowlist: set[str] = set()
    for raw_path in allowed_paths:
        safe_path = normalize_repo_path(raw_path)
        normalized_allowlist.add(safe_path)

    # A protected update target is a permission violation even when the caller
    # also allowlisted it, so report that before complaining about the allowlist.
    for raw_path in updates:
        if is_protected_path(normalize_repo_path(raw_path)):
            raise PermissionError("proposal targets a protected path")

    for raw_path in normalized_allowlist:
        if is_protected_path(raw_path):
            raise ValueError("allowlist contains a protected path")

    validated: list[ValidatedUpdate] = []
    seen: set[str] = set()
    total_bytes = 0
    for raw_path, content in updates.items():
        path = normalize_repo_path(raw_path)
        if path in seen:
            raise ValueError("proposal contains duplicate normalized paths")
        seen.add(path)
        if is_protected_path(path):
            raise PermissionError("proposal targets a protected path")
        if path not in normalized_allowlist:
            raise PermissionError("proposal targets a path outside the explicit allowlist")
        if not isinstance(content, str):
            raise ValueError("file content must be text")
        if "\x00" in content:
            raise ValueError("binary content is not accepted")
        try:
            encoded = content.encode("utf-8", errors="strict")
        except UnicodeEncodeError as exc:
            raise ValueError("file content must be valid UTF-8 text") from exc
        size = len(encoded)
        if size > limits.max_file_bytes:
            raise ValueError("proposed file exceeds the per-file size limit")
        total_bytes += size
        if total_bytes > limits.max_total_bytes:
            raise ValueError("proposal exceeds the total size limit")
        validated.append(ValidatedUpdate(path=path, content=content, size_bytes=size))

    return tuple(validated)
