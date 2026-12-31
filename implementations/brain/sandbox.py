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
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

_DEFAULT_ALLOWLIST = ("python", "python3")
_SAFE_ENV = ("PATH", "LANG", "LC_ALL", "TZ", "TMPDIR")
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_.+-]+$")
_MAX_ARGS = 64
_MAX_ARG_CHARS = 4096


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
            "ok": self.ok,
        }


class CommandSandbox:
    def __init__(self, workspace: Path, allowlist: Iterable[str] = _DEFAULT_ALLOWLIST,
                 timeout_sec: float = 10.0, max_output_bytes: int = 20_000) -> None:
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
        self.workspace.mkdir(parents=True, exist_ok=True)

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
        args = self.validate(argv)
        timeout = self.timeout_sec if timeout_sec is None else float(timeout_sec)
        if not 0.1 <= timeout <= 600:
            raise SandboxError("timeout_sec out of range")
        root = self._resolve_cwd(cwd_subdir)
        run_dir = root / f"run-{uuid.uuid4().hex[:12]}"
        run_dir.mkdir(parents=True, exist_ok=False)
        stdout_path = run_dir / "stdout.txt"
        stderr_path = run_dir / "stderr.txt"
        started = time.monotonic()
        timed_out = False
        exit_code: int | None = None
        with open(stdout_path, "wb") as out, open(stderr_path, "wb") as err:
            try:
                process = subprocess.Popen(
                    args,
                    cwd=str(run_dir),
                    env=self._environment(),
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=err,
                    start_new_session=True,
                )
            except FileNotFoundError as exc:
                raise SandboxError(f"executable not found: {args[0]}") from exc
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
            cwd=str(run_dir),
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
