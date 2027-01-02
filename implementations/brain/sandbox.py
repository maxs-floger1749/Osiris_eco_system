"""Bounded command execution boundary for the Brain.

The sandbox is deliberately small and stdlib-only. It does not try to make
arbitrary code safe: it bounds *how* a command runs. Every run gets a fresh
directory inside the workspace, no shell, a scrubbed environment, a wall-clock
timeout, and a hard cap on captured output. Command tasks are approval-gated by
the planner, so an operator sees the exact argv before anything executes.
"""
from __future__ import annotations

import os
import re
import signal
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

_DEFAULT_ALLOWLIST = ("python", "python3")
_SAFE_ENV = ("PATH", "LANG", "LC_ALL", "TZ", "TMPDIR")
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_.+-]+$")
_MAX_ARGS = 64
try:  # POSIX only; the sandbox degrades to timeouts alone without it
    import resource as _resource
except ImportError:  # pragma: no cover - non-POSIX platforms
    _resource = None  # type: ignore[assignment]

_MAX_ARG_CHARS = 4096

# Conservative defaults: a sandboxed command cannot exhaust the host.
_DEFAULT_LIMITS: dict[str, int] = {
    "cpu_seconds": 60,
    "address_space_mb": 2048,
    "file_size_mb": 64,
    "open_files": 256,
    "processes": 128,
}

_LIMIT_SCALE: dict[str, int] = {
    "cpu_seconds": 1,
    "address_space_mb": 1024 * 1024,
    "file_size_mb": 1024 * 1024,
    "open_files": 1,
    "processes": 1,
}

_LIMIT_NAMES: dict[str, str] = {
    "cpu_seconds": "RLIMIT_CPU",
    "address_space_mb": "RLIMIT_AS",
    "file_size_mb": "RLIMIT_FSIZE",
    "open_files": "RLIMIT_NOFILE",
    "processes": "RLIMIT_NPROC",
}


class SandboxError(ValueError):
    """The requested command violates the sandbox contract."""


@dataclass(frozen=True)
class CommandResult:
    argv: tuple[str, ...]
    exit_code: int | None
    stdout: str
    stderr: str
    duration_sec: float
    timed_out: bool
    truncated: bool
    cwd: str
    limits: dict[str, int] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out

    def to_dict(self) -> dict[str, Any]:
        return {
            "argv": list(self.argv),
            "exit_code": self.exit_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "duration_sec": round(self.duration_sec, 3),
            "timed_out": self.timed_out,
            "truncated": self.truncated,
            "cwd": self.cwd,
            "limits": dict(self.limits),
            "ok": self.ok,
        }


class CommandSandbox:
    def __init__(self, workspace: Path, allowlist: Iterable[str] = _DEFAULT_ALLOWLIST,
                 timeout_sec: float = 10.0, max_output_bytes: int = 20_000,
                 limits: dict[str, int] | None = None) -> None:
        self.workspace = Path(workspace).expanduser().resolve()
        self.allowlist = tuple(
            name.strip() for name in allowlist if str(name).strip()
        )
        if not self.allowlist:
            raise ValueError("sandbox allowlist must not be empty")
        for name in self.allowlist:
            if not _SAFE_NAME.match(name):
                raise ValueError(f"invalid allowlist entry: {name!r}")
        if not 0.1 <= float(timeout_sec) <= 600:
            raise ValueError("timeout_sec must be between 0.1 and 600")
        if not 1 <= int(max_output_bytes) <= 1_000_000:
            raise ValueError("max_output_bytes must be between 1 and 1000000")
        self.timeout_sec = float(timeout_sec)
        self.max_output_bytes = int(max_output_bytes)
        self.limits = self._validate_limits(limits or dict(_DEFAULT_LIMITS))
        self.workspace.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _validate_limits(limits: dict[str, int]) -> dict[str, int]:
        unknown = set(limits) - set(_DEFAULT_LIMITS)
        if unknown:
            raise ValueError(f"unknown sandbox limits: {sorted(unknown)}")
        clean: dict[str, int] = {}
        for name, value in limits.items():
            if not isinstance(value, int) or isinstance(value, bool):
                raise ValueError(f"limit {name} must be an integer")
            if not 0 < value <= _DEFAULT_LIMITS[name] * 16:
                raise ValueError(f"limit {name} out of range")
            clean[name] = int(value)
        return clean

    def apply_limits(self, pid: int) -> dict[str, int]:
        """Apply resource limits to a running child; returns what was applied.

        ``resource.prlimit`` acts from the parent, so no ``preexec_fn`` is needed
        and this stays safe when the Brain runs workers in threads.
        """
        applied: dict[str, int] = {}
        if _resource is None or not hasattr(_resource, "prlimit"):
            return applied
        for name, value in self.limits.items():
            kind = getattr(_resource, _LIMIT_NAMES[name], None)
            if kind is None:
                continue
            raw = int(value) * _LIMIT_SCALE[name]
            try:
                _resource.prlimit(pid, kind, (raw, raw))
            except (OSError, ValueError):
                continue
            applied[name] = value
        return applied

    # ------------------------------------------------------------- validation
    def validate(self, argv: Sequence[str]) -> tuple[str, ...]:
        if isinstance(argv, (str, bytes)) or not isinstance(argv, Sequence):
            raise SandboxError("argv must be a sequence of strings")
        args = list(argv)
        if not args:
            raise SandboxError("argv must not be empty")
        if len(args) > _MAX_ARGS:
            raise SandboxError(f"argv must contain at most {_MAX_ARGS} items")
        cleaned: list[str] = []
        for arg in args:
            if not isinstance(arg, str):
                raise SandboxError("argv items must be strings")
            if "\x00" in arg:
                raise SandboxError("argv must not contain NUL bytes")
            if len(arg) > _MAX_ARG_CHARS:
                raise SandboxError("argv item is too long")
            cleaned.append(arg)
        executable = cleaned[0]
        if any(sep and sep in executable for sep in (os.sep, "/", "\\")):
            raise SandboxError("executable must be a bare name, not a path")
        if executable not in self.allowlist:
            raise SandboxError(
                f"executable {executable!r} is not in the sandbox allowlist "
                f"{list(self.allowlist)}"
            )
        return tuple(cleaned)

    def _resolve_cwd(self, cwd_subdir: str | None) -> Path:
        base = self.workspace
        if cwd_subdir:
            candidate = (base / Path(cwd_subdir)).resolve()
            if base != candidate and base not in candidate.parents:
                raise SandboxError("cwd escapes the sandbox workspace")
            base = candidate
        base.mkdir(parents=True, exist_ok=True)
        return base

    def _environment(self) -> dict[str, str]:
        env = {
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUNBUFFERED": "1",
        }
        for name in _SAFE_ENV:
            value = os.environ.get(name)
            if value:
                env[name] = value
        return env

    # ---------------------------------------------------------------- execute
    def run(self, argv: Sequence[str], timeout_sec: float | None = None,
            cwd_subdir: str | None = None) -> CommandResult:
        """Run in a fresh directory under the workspace, as task commands do."""
        root = self._resolve_cwd(cwd_subdir)
        run_dir = root / f"run-{uuid.uuid4().hex[:12]}"
        run_dir.mkdir(parents=True, exist_ok=False)
        return self._execute(argv, cwd=run_dir, timeout_sec=timeout_sec, log_dir=run_dir)

    def run_in(self, argv: Sequence[str], cwd: Path,
               timeout_sec: float | None = None) -> CommandResult:
        """Run inside an existing directory of the workspace.

        A domain checkout needs its tests to see the repository root, so this
        variant keeps every other guarantee -- allowlist, scrubbed environment,
        resource limits, timeout with process-group kill, output cap -- but does
        not invent a working directory. Logs live outside the checkout so a test
        run cannot dirty the tree it is testing.
        """
        target = Path(cwd).resolve()
        if target != self.workspace and self.workspace not in target.parents:
            raise SandboxError("cwd escapes the sandbox workspace")
        if not target.is_dir():
            raise SandboxError("cwd must be an existing directory")
        log_dir = self.workspace / ".sandbox-logs" / f"run-{uuid.uuid4().hex[:12]}"
        log_dir.mkdir(parents=True, exist_ok=False)
        return self._execute(argv, cwd=target, timeout_sec=timeout_sec, log_dir=log_dir)

    def _execute(self, argv: Sequence[str], *, cwd: Path,
                 timeout_sec: float | None, log_dir: Path) -> CommandResult:
        args = self.validate(argv)
        timeout = self.timeout_sec if timeout_sec is None else float(timeout_sec)
        if not 0.1 <= timeout <= 600:
            raise SandboxError("timeout_sec out of range")
        if not log_dir.is_dir():
            raise SandboxError("log directory must exist")
        stdout_path = log_dir / "stdout.txt"
        stderr_path = log_dir / "stderr.txt"
        started = time.monotonic()
        timed_out = False
        exit_code: int | None = None
        with open(stdout_path, "wb") as out, open(stderr_path, "wb") as err:
            try:
                process = subprocess.Popen(
                    args,
                    cwd=str(cwd),
                    env=self._environment(),
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=err,
                    start_new_session=True,
                )
            except FileNotFoundError as exc:
                raise SandboxError(f"executable not found: {args[0]}") from exc
            applied = self.apply_limits(process.pid)
            try:
                exit_code = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                self._kill(process)
                exit_code = None
        duration = time.monotonic() - started
        stdout, stdout_truncated = self._read_limited(stdout_path)
        stderr, stderr_truncated = self._read_limited(stderr_path)
        return CommandResult(
            argv=args,
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            duration_sec=duration,
            timed_out=timed_out,
            truncated=stdout_truncated or stderr_truncated,
            cwd=str(cwd),
            limits=applied,
        )

    @staticmethod
    def _kill(process: subprocess.Popen) -> None:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            process.kill()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass

    def _read_limited(self, path: Path) -> tuple[str, bool]:
        with open(path, "rb") as handle:
            data = handle.read(self.max_output_bytes + 1)
        truncated = len(data) > self.max_output_bytes
        if truncated:
            data = data[: self.max_output_bytes]
        return data.decode("utf-8", errors="replace"), truncated
