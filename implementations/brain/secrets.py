"""Repository secret scanning that never echoes a secret value.

Findings carry only the kind, the file, the line number and a redacted preview.
Private runtime data directories are skipped unconditionally, so the scanner
cannot be used to read protected state.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator, Pattern

SKIP_DIRECTORIES = frozenset({
    ".git", ".hg", ".svn", ".osiris_data", "node_modules", "__pycache__",
    ".venv", "venv", ".mypy_cache", ".pytest_cache", ".ruff_cache", "dist",
    "build", ".agent_tmp", ".idea", ".vscode", ".ci-artifacts",
})
SKIP_SUFFIXES = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz",
    ".tar", ".whl", ".pyc", ".so", ".dylib", ".dll", ".sqlite", ".db", ".woff",
    ".woff2", ".ttf", ".mp3", ".mp4", ".bin",
})
MAX_FILE_BYTES = 1_000_000

_BODY_PATTERN = re.compile(r"^[A-Za-z0-9+/=]{20,}$")

_SECRET_PATTERNS: tuple[tuple[str, Pattern[str]], ...] = (
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    ("bearer_header", re.compile(r"Authorization\s*[:=]\s*['\"]?Bearer\s+[A-Za-z0-9._-]{20,}")),
    ("assigned_secret", re.compile(
        r"(?i)\b(api[_-]?key|secret[_-]?key|secret|token|password|passwd"
        r"|client[_-]?secret|access[_-]?key)"
        r"\s*[:=]\s*['\"]([^'\"\s]{16,})['\"]")),
)

# Placeholders and documentation examples must not fail the scan.
_ALLOW_MARKERS = ("<secret-hidden>", "REDACTED", "your_", "example", "dummy",
                  "changeme", "placeholder", "***", "xxx")


@dataclass(frozen=True)
class Finding:
    kind: str
    path: str
    line: int
    preview: str

    def to_dict(self) -> dict[str, object]:
        return {"kind": self.kind, "path": self.path, "line": self.line,
                "preview": self.preview}


@dataclass
class ScanReport:
    findings: list[Finding] = field(default_factory=list)
    files_scanned: int = 0
    skipped: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.findings

    def to_dict(self) -> dict[str, object]:
        return {"ok": self.ok, "files_scanned": self.files_scanned,
                "skipped": self.skipped,
                "findings": [item.to_dict() for item in self.findings],
                "counts": _counts(self.findings)}


def _counts(findings: Iterable[Finding]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for finding in findings:
        counts[finding.kind] = counts.get(finding.kind, 0) + 1
    return counts


def _preview(match: str) -> str:
    return f"<redacted:{len(match)}>"


def _is_allowed(match: str) -> bool:
    lowered = match.lower()
    return any(marker.lower() in lowered for marker in _ALLOW_MARKERS)


def scan_text(text: str, path: str = "<memory>") -> list[Finding]:
    """Find credential-shaped strings in one text blob."""
    findings: list[Finding] = []
    lines = text.splitlines()
    for number, line in enumerate(lines, start=1):
        specific = False
        for kind, pattern in _SECRET_PATTERNS:
            if kind == "assigned_secret" and specific:
                break
            for match in pattern.finditer(line):
                if _is_allowed(match.group(0)):
                    continue
                if kind == "private_key_block" and not any(
                        _BODY_PATTERN.match(candidate.strip())
                        for candidate in lines[number:number + 2]):
                    continue
                findings.append(Finding(kind=kind, path=path, line=number,
                                        preview=_preview(match.group(0))))
                specific = True
    return findings


def _parts_for_skip(path: Path, base: Path | None) -> tuple[str, ...]:
    """Skip rules apply to the scanned tree, not to where it happens to live."""
    if base is not None:
        try:
            return path.relative_to(base).parts
        except ValueError:
            pass
    return path.parts


def iter_files(root: Path, base: Path | None = None) -> Iterator[Path]:
    root = Path(root)
    base = root if base is None else base
    if root.is_file():
        yield root
        return
    for path in sorted(root.rglob("*")):
        if any(part in SKIP_DIRECTORIES for part in _parts_for_skip(path, base)):
            continue
        if not path.is_file() or path.suffix.lower() in SKIP_SUFFIXES:
            continue
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                continue
        except OSError:
            continue
        yield path


def scan_paths(paths: Iterable[Path | str], root: Path | None = None) -> ScanReport:
    """Scan files or directories, skipping protected and binary content."""
    report = ScanReport()
    base = Path(root).resolve() if root is not None else None
    for item in paths:
        path = Path(item).resolve()
        if any(part in SKIP_DIRECTORIES for part in _parts_for_skip(path, base)):
            report.skipped.append(str(path))
            continue
        for file_path in iter_files(path, base):
            if any(part in SKIP_DIRECTORIES
                   for part in _parts_for_skip(file_path, base)):
                report.skipped.append(str(file_path))
                continue
            try:
                text = file_path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                report.skipped.append(str(file_path))
                continue
            report.files_scanned += 1
            display = str(file_path)
            if base is not None:
                try:
                    display = str(file_path.relative_to(base))
                except ValueError:
                    display = str(file_path)
            report.findings.extend(scan_text(text, display))
    return report
