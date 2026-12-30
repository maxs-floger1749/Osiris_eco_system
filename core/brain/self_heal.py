from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List


@dataclass(frozen=True)
class CheckResult:
    name: str
    command: List[str]
    returncode: int
    stdout_tail: str
    stderr_tail: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


class SelfHealRunner:
    """Runs bounded diagnostics/tests and records failures for guarded patch proposals."""

    def __init__(self, repo_root: Path | str) -> None:
        self.repo_root = Path(repo_root)

    def run_check(self, name: str, command: List[str], timeout_sec: int = 120) -> CheckResult:
        proc = subprocess.run(
            command,
            cwd=str(self.repo_root),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        return CheckResult(
            name=name,
            command=command,
            returncode=proc.returncode,
            stdout_tail="\n".join(proc.stdout.splitlines()[-40:]),
            stderr_tail="\n".join(proc.stderr.splitlines()[-40:]),
        )

    def diagnose_python_syntax(self, targets: List[str]) -> List[CheckResult]:
        results: List[CheckResult] = []
        for rel in targets:
            path = self.repo_root / rel
            if not path.exists():
                continue
            results.append(
                self.run_check(
                    name=f"compileall:{rel}",
                    command=["python3", "-m", "compileall", "-q", str(path)],
                )
            )
        return results
