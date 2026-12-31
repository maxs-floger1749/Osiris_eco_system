"""Bounded GitHub Contents API reader with deny-first path enforcement.

Only individually allowlisted repository files can be fetched. This module never
lists trees, downloads archives, follows arbitrary URLs, or reads local paths.
"""
from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import quote

from .policy import is_protected_path, normalize_repo_path


class ScopeError(PermissionError):
    """A requested repository read is outside the configured scope."""


@dataclass(frozen=True)
class GitHubReadConfig:
    repository: str
    ref: str
    allowed_paths: frozenset[str]
    token_env: str = "OSIRIS_GITHUB_TOKEN"

    @classmethod
    def from_env(cls) -> "GitHubReadConfig":
        repository = os.environ.get("OSIRIS_TARGET_REPOSITORY", "").strip()
        ref = os.environ.get("OSIRIS_TARGET_REF", "main").strip()
        raw = os.environ.get("OSIRIS_ALLOWED_SOURCE_PATHS", "")
        paths = frozenset(normalize_repo_path(p.strip()) for p in raw.split(",") if p.strip())
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}", repository):
            raise ValueError("OSIRIS_TARGET_REPOSITORY must be owner/repository")
        if not ref or ref.startswith("-") or ".." in ref:
            raise ValueError("OSIRIS_TARGET_REF is invalid")
        if not paths:
            raise ValueError("OSIRIS_ALLOWED_SOURCE_PATHS must explicitly list files")
        if any(is_protected_path(p) for p in paths):
            raise ValueError("Protected paths cannot be allowlisted")
        return cls(repository=repository, ref=ref, allowed_paths=paths)


class GitHubContentsReader:
    """Fetch exact approved files; deny all paths not explicitly allowlisted."""

    def __init__(self, config: GitHubReadConfig, token: str,
                 opener=None, timeout: int = 15, max_bytes: int = 200_000):
        if not token:
            raise ValueError("GitHub token is required")
        self.config = config
        self._token = token
        self._opener = opener or urllib.request.urlopen
        if not 1024 <= max_bytes <= 2_000_000:
            raise ValueError("max_bytes must be between 1024 and 2000000")
        self._timeout = timeout
        self._max_bytes = max_bytes

    def _validate_path(self, path: str) -> str:
        normalized = normalize_repo_path(path)
        if is_protected_path(normalized):
            raise ScopeError("Protected repository path is forbidden")
        if normalized not in self.config.allowed_paths:
            raise ScopeError("Repository path is not explicitly allowlisted")
        return normalized

    def read_text(self, path: str) -> str:
        normalized = self._validate_path(path)
        encoded_path = quote(normalized, safe="/")
        encoded_ref = quote(self.config.ref, safe="")
        url = (f"https://api.github.com/repos/{self.config.repository}/contents/"
               f"{encoded_path}?ref={encoded_ref}")
        request = urllib.request.Request(url, headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self._token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "OSIRIS-Autonomous-Developer",
        })
        try:
            with self._opener(request, timeout=self._timeout) as response:
                raw = response.read(self._max_bytes * 2 + 4096)
                if len(raw) > self._max_bytes * 2 + 4096:
                    raise RuntimeError("GitHub response exceeds configured size limit")
                payload = json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"GitHub read failed with HTTP {exc.code}") from exc
        if not isinstance(payload, dict) or payload.get("type") != "file" or payload.get("encoding") != "base64":
            raise RuntimeError("GitHub returned an unexpected content object")
        encoded_content = payload.get("content")
        if not isinstance(encoded_content, str):
            raise RuntimeError("GitHub content field is missing or invalid")
        try:
            encoded_content = encoded_content.replace("\n", "").replace("\r", "")
            decoded = base64.b64decode(encoded_content, validate=True)
            if len(decoded) > self._max_bytes:
                raise RuntimeError("Source file exceeds configured size limit")
            return decoded.decode("utf-8")
        except (ValueError, UnicodeDecodeError) as exc:
            raise RuntimeError("Approved source file is not valid UTF-8 content") from exc
