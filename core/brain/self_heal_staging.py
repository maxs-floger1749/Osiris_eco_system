from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from .staged_runner import StagedExecutionManager, StagedProposal


@dataclass
class HealStagingResult:
    staged: bool
    reason: str
    proposal: Optional[StagedProposal] = None


def _is_diagnostic_ok(diagnostic: Any) -> bool:
    if isinstance(diagnostic, bool):
        return diagnostic
    if isinstance(diagnostic, dict):
        if "ok" in diagnostic:
            return bool(diagnostic["ok"])
        if "passed" in diagnostic:
            return bool(diagnostic["passed"])
        return False
    for attr in ("ok", "passed", "healthy"):
        if hasattr(diagnostic, attr):
            return bool(getattr(diagnostic, attr))
    return False


def stage_repair_proposal(
    runner: StagedExecutionManager,
    diagnostic: Any,
    rel_path: str,
    patch_content: str,
    summary: str = "auto-staged repair candidate",
) -> HealStagingResult:
    """Stages a candidate patch only after a failed diagnostic, awaiting approval."""
    if _is_diagnostic_ok(diagnostic):
        return HealStagingResult(staged=False, reason="diagnostic_ok")
    try:
        prop = runner.stage_file(rel_path=rel_path, content=patch_content, summary=summary)
    except PermissionError as exc:
        return HealStagingResult(staged=False, reason=f"blocked:{exc}")
    return HealStagingResult(staged=True, reason="staged_pending_approval", proposal=prop)


def run_check_and_stage(
    runner: StagedExecutionManager,
    healer: Any,
    check_name: str,
    command: list[str],
    rel_path: str,
    patch_content: str,
    summary: str = "staged after SelfHealRunner failure",
    timeout_sec: int = 120,
) -> HealStagingResult:
    """Executes SelfHealRunner.run_check and stages a candidate patch only on failure."""
    result = healer.run_check(check_name, command, timeout_sec=timeout_sec)
    if _is_diagnostic_ok(result):
        return HealStagingResult(staged=False, reason="diagnostic_ok")
    return stage_repair_proposal(
        runner=runner,
        diagnostic=result,
        rel_path=rel_path,
        patch_content=patch_content,
        summary=f"{summary} [{check_name}: rc={getattr(result, 'returncode', 'unknown')}]",
    )
