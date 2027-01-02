"""Build a runnable, verifiable Brain release without third-party tooling.

The Brain is standard-library only, so the release is a single ``.pyz`` file
built with :mod:`zipapp`. A build writes the bundle plus a manifest that lists
the hash of every packaged module and of the bundle itself, and ``verify``
recomputes those hashes and executes the bundle's own CLI, so "it builds" means
"the built file ran and reported success", not "a directory exists".
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Iterable

VERSION = "0.1.0"
PACKAGE = "implementations.brain"
# Fixed timestamp so the same sources produce byte-identical archives.
_FIXED_MTIME = 315532800  # 1980-01-01T00:00:00Z, the zip epoch
_MAIN = '''"""Entry point for the packaged Brain."""
import sys

from implementations.brain.cli import main

sys.exit(main())
'''


class ReleaseError(RuntimeError):
    """The release could not be built or verified."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _package_files(source: Path) -> list[Path]:
    """Every module of the package, excluding tests, caches and data files."""
    files: list[Path] = []
    for path in sorted(source.rglob("*.py")):
        relative = path.relative_to(source.parent.parent)
        if "__pycache__" in relative.parts or "tests" in relative.parts:
            continue
        files.append(path)
    return files


def _git_commit(root: Path) -> str:
    try:
        result = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                                capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _stage(root: Path, staging: Path) -> list[dict[str, str]]:
    """Copy the package into a clean tree and return the staged file list."""
    source = root / "implementations" / "brain"
    if not source.is_dir():
        raise ReleaseError(f"package not found: {source}")
    packaged: list[dict[str, str]] = []
    for path in _package_files(source):
        relative = path.relative_to(root)
        target = staging / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        os.utime(target, (0, _FIXED_MTIME))
        packaged.append({"path": relative.as_posix(), "sha256": _sha256(target)})
    init = root / "implementations" / "__init__.py"
    if init.is_file():
        target = staging / "implementations" / "__init__.py"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(init, target)
        os.utime(target, (0, _FIXED_MTIME))
        packaged.append({"path": "implementations/__init__.py",
                         "sha256": _sha256(target)})
    entry = staging / "__main__.py"
    entry.write_text(_MAIN, encoding="utf-8")
    os.utime(entry, (0, _FIXED_MTIME))
    packaged.append({"path": "__main__.py", "sha256": _sha256(entry)})
    return sorted(packaged, key=lambda item: item["path"])


def _zipapp(staging: Path, target: Path) -> None:
    """Archive the staged tree with sorted members and fixed timestamps."""
    target.parent.mkdir(parents=True, exist_ok=True)
    members = sorted(path for path in staging.rglob("*") if path.is_file())
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in members:
            relative = path.relative_to(staging).as_posix()
            info = zipfile.ZipInfo(relative, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, path.read_bytes())
    # The shebang makes the bundle directly executable on POSIX systems.
    payload = target.read_bytes()
    target.write_bytes(b"#!/usr/bin/env python3\n" + payload)


def build_release(out_dir: Path, root: Path | None = None,
                  version: str = VERSION) -> dict[str, Any]:
    """Build the bundle and manifest into ``out_dir``; returns the manifest."""
    root = Path(root) if root is not None else Path(__file__).resolve().parents[2]
    out_dir = Path(out_dir)
    name = f"osiris-brain-{version}.pyz"
    target = out_dir / name
    with tempfile.TemporaryDirectory(prefix="osiris-build-") as tmp:
        staging = Path(tmp)
        packaged = _stage(root, staging)
        _zipapp(staging, target)
    manifest = {
        "name": "osiris-brain",
        "version": version,
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
        "commit": _git_commit(root),
        "artifacts": [{
            "path": name,
            "sha256": _sha256(target),
            "bytes": target.stat().st_size,
        }],
        "files": packaged,
        "entry_point": "__main__.py",
        "built_with": "python -m zipapp (stdlib)",
        "verified": False,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    return manifest


def _run_bundle(bundle: Path, args: Iterable[str], workdir: Path,
                timeout: float = 300.0) -> dict[str, Any]:
    command = [sys.executable, str(bundle), "--offline", *args]
    result = subprocess.run(command, capture_output=True, text=True,
                            cwd=workdir, timeout=timeout)
    if result.returncode != 0:
        raise ReleaseError(
            f"bundle command failed ({result.returncode}): {' '.join(command)}\n"
            f"{result.stderr.strip()[:2000]}")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise ReleaseError(f"bundle printed no JSON: {exc}") from exc


def verify_release(out_dir: Path, run_bundle: bool = True) -> dict[str, Any]:
    """Recompute the hashes and run the built bundle's own checks."""
    out_dir = Path(out_dir)
    manifest_path = out_dir / "manifest.json"
    if not manifest_path.is_file():
        raise ReleaseError(f"manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    problems: list[str] = []
    for artifact in manifest.get("artifacts", []):
        path = out_dir / artifact["path"]
        if not path.is_file():
            problems.append(f"missing artifact: {artifact['path']}")
            continue
        if _sha256(path) != artifact["sha256"]:
            problems.append(f"hash mismatch: {artifact['path']}")
        elif path.stat().st_size != artifact["bytes"]:
            problems.append(f"size mismatch: {artifact['path']}")
    report: dict[str, Any] = {
        "ok": not problems,
        "version": manifest.get("version"),
        "commit": manifest.get("commit", ""),
        "artifacts": [artifact["path"] for artifact in manifest.get("artifacts", [])],
        "files": len(manifest.get("files", [])),
        "problems": problems,
        "ran": False,
        "simulation": None,
    }
    if problems or not run_bundle:
        return report
    # Resolve: the bundle is executed from a throwaway working directory.
    bundle = (out_dir / manifest["artifacts"][0]["path"]).resolve()
    with tempfile.TemporaryDirectory(prefix="osiris-verify-") as tmp:
        workdir = Path(tmp)
        db = workdir / "brain.db"
        _run_bundle(bundle, ["--db", str(db), "init", "smoke"], workdir)
        status = _run_bundle(bundle, ["--db", str(db), "status", "smoke"], workdir)
        if (status.get("project") or {}).get("project_id") != "smoke":
            raise ReleaseError(f"bundle status is wrong: {status}")
        simulation = _run_bundle(
            bundle, ["--db", str(db), "simulate", "--report-dir",
                     str(workdir / "sim")], workdir)
    report["ran"] = True
    report["simulation"] = {
        "scenarios": len(simulation.get("scenarios", [])),
        "checks_passed": simulation.get("checks_passed"),
        "checks_failed": simulation.get("checks_failed"),
        "ok": simulation.get("ok"),
    }
    if not simulation.get("ok"):
        raise ReleaseError(f"bundle simulation failed: {report['simulation']}")
    return report


def release(out_dir: Path, root: Path | None = None,
            verify: bool = True) -> dict[str, Any]:
    """Build, then optionally verify, and record the result in the manifest."""
    manifest = build_release(out_dir, root=root)
    if not verify:
        return {"manifest": manifest, "verification": None}
    report = verify_release(out_dir)
    manifest["verified"] = bool(report["ok"] and report["ran"])
    (Path(out_dir) / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    return {"manifest": manifest, "verification": report}
