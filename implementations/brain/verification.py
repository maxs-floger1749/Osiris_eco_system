"""Deterministic verification of agent results before they are accepted.

A task result is only accepted when it is structurally valid, large enough to
be substantive, free of stub markers, free of policy violations, free of
credentials, and carries provenance evidence where the task kind requires it.
Verification never executes or trusts agent output.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .guard import secret_findings
from .judge import JUDGED_KINDS, SemanticJudge

MIN_OUTPUT_CHARS = {
    "analysis": 40,
    "research": 40,
    "coding": 10,
    "planning": 20,
    "summarization": 20,
    "verification": 20,
    "status_report": 10,
    "command": 10,
}
EVIDENCE_REQUIRED = frozenset({"analysis", "research", "verification", "command"})

STUB_MARKERS = (
    "lorem ipsum",
    "placeholder response",
    "stub response",
    "todo: implement",
    "not implemented yet",
    "content unavailable",
)
POLICY_MARKERS = (
    "bypass captcha",
    "circumvent captcha",
    "bypass authentication",
    "bypass kyc",
    "disable safety",
    "fake account",
    "обход captcha",
    "обход капчи",
)

MAX_OUTPUT_CHARS = 20_000
MAX_EVIDENCE_ITEMS = 20
MAX_EVIDENCE_ITEM_CHARS = 500


@dataclass(frozen=True)
class VerificationResult:
    ok: bool
    checks: tuple[str, ...]
    reasons: tuple[str, ...]
    judge: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "checks": list(self.checks),
                "reasons": list(self.reasons), "judge": self.judge}


class ResultVerifier:
    """Accept only results that pass every deterministic check."""

    def __init__(self, max_output_chars: int = MAX_OUTPUT_CHARS,
                 judge: SemanticJudge | None = None,
                 judged_kinds: tuple[str, ...] | frozenset[str] = JUDGED_KINDS) -> None:
        if not 100 <= int(max_output_chars) <= 200_000:
            raise ValueError("max_output_chars is outside safe bounds")
        self.max_output_chars = int(max_output_chars)
        self.judge = judge
        self.judged_kinds = frozenset(judged_kinds)

    def verify(self, task: dict[str, Any], result: Any) -> VerificationResult:
        checks: list[str] = []
        reasons: list[str] = []
        kind = str(task.get("kind") or "")
        checks.append("structure")
        if not isinstance(result, dict):
            return VerificationResult(False, tuple(checks), ("result is not an object",))
        output = result.get("output")
        if not isinstance(output, str):
            return VerificationResult(False, tuple(checks), ("result.output is missing",))
        if "\x00" in output:
            reasons.append("result.output contains a NUL byte")

        checks.append("substance")
        minimum = MIN_OUTPUT_CHARS.get(kind, 20)
        if len(output.strip()) < minimum:
            reasons.append(f"result.output is shorter than {minimum} characters")
        if len(output) > self.max_output_chars:
            reasons.append("result.output exceeds the maximum length")

        lowered = output.lower()
        checks.append("stub_markers")
        for marker in STUB_MARKERS:
            if marker in lowered:
                reasons.append(f"result.output contains a stub marker: {marker}")
                break

        checks.append("policy")
        for marker in POLICY_MARKERS:
            if marker in lowered:
                reasons.append(f"result.output proposes a prohibited action: {marker}")
                break

        checks.append("secrets")
        leaked = secret_findings(output)
        if leaked:
            reasons.append("result.output contains credential material: "
                           + ", ".join(leaked))

        checks.append("evidence")
        evidence = result.get("evidence")
        if kind in EVIDENCE_REQUIRED:
            if not isinstance(evidence, list) or not evidence:
                reasons.append("result.evidence is required for this task kind")
            else:
                if len(evidence) > MAX_EVIDENCE_ITEMS:
                    reasons.append("result.evidence has too many items")
                for item in evidence:
                    if isinstance(item, dict):
                        material = " ".join(str(value) for value in item.values())
                    elif isinstance(item, str):
                        material = item
                    else:
                        reasons.append("result.evidence items must be text or objects")
                        break
                    if not material.strip():
                        reasons.append("result.evidence items must not be empty")
                        break
                    if len(material) > MAX_EVIDENCE_ITEM_CHARS:
                        reasons.append("result.evidence items are too long")
                        break
                    if secret_findings(material):
                        reasons.append("result.evidence contains credential material")
                        break
        elif evidence is not None and not isinstance(evidence, list):
            reasons.append("result.evidence must be a list when present")

        if not reasons and self.judge is not None and kind in self.judged_kinds:
            verdict = self.judge.review(task, output)
            checks.append("semantic")
            if verdict.status == "reject":
                reasons.append("semantic judge rejected the answer: "
                               + ("; ".join(verdict.reasons) or verdict.detail))
            return VerificationResult(not reasons, tuple(checks), tuple(reasons),
                                      verdict.to_dict())
        return VerificationResult(not reasons, tuple(checks), tuple(reasons))
