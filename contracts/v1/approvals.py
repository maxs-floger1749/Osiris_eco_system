from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Dict

from .schema import ApprovalRecord, ApprovalStatus, utc_now_iso


class ApprovalGateError(PermissionError):
    """Raised when an approval record is missing, expired, or out of scope."""


class ApprovalStore:
    """In-memory approval ledger with scope, principal, expiry, and revocation checks."""

    def __init__(self) -> None:
        self._records: Dict[str, ApprovalRecord] = {}

    def submit(self, record: ApprovalRecord) -> ApprovalRecord:
        existing = self._records.get(record.approval_id)
        if existing is not None:
            return existing
        self._records[record.approval_id] = record
        return record

    def get(self, approval_id: str) -> ApprovalRecord | None:
        return self._records.get(approval_id)

    def decide(
        self,
        approval_id: str,
        approve: bool,
        decided_by: str,
        reason: str = "",
        now_iso: str | None = None,
    ) -> ApprovalRecord:
        rec = self._records.get(approval_id)
        if rec is None:
            raise ApprovalGateError(f"Unknown approval_id: {approval_id}")
        now = datetime.fromisoformat((now_iso or utc_now_iso()).replace("Z", "+00:00"))
        exp = datetime.fromisoformat(rec.expires_at.replace("Z", "+00:00"))
        if now >= exp:
            expired = replace(rec, status=ApprovalStatus.EXPIRED, decided_by=decided_by, decided_at=utc_now_iso(), reason=reason or "expired")
            self._records[approval_id] = expired
            return expired
        status = ApprovalStatus.APPROVED if approve else ApprovalStatus.REJECTED
        updated = replace(rec, status=status, decided_by=decided_by, decided_at=utc_now_iso(), reason=reason)
        self._records[approval_id] = updated
        return updated

    def revoke(self, approval_id: str, revoked_by: str, reason: str = "revoked") -> ApprovalRecord:
        rec = self._records.get(approval_id)
        if rec is None:
            raise ApprovalGateError(f"Unknown approval_id: {approval_id}")
        revoked = replace(rec, status=ApprovalStatus.REJECTED, decided_by=revoked_by, decided_at=utc_now_iso(), reason=reason)
        self._records[approval_id] = revoked
        return revoked

    def revalidate_for_execution(
        self,
        approval_id: str,
        task_id: str,
        expected_scope: str,
        principal_id: str,
        now_iso: str | None = None,
    ) -> ApprovalRecord:
        rec = self._records.get(approval_id)
        if rec is None:
            raise ApprovalGateError("Approval record not found")
        if rec.task_id != task_id:
            raise ApprovalGateError("Approval task_id mismatch")
        if rec.action_scope != expected_scope:
            raise ApprovalGateError("Approval action_scope mismatch")
        if rec.requester_principal_id != principal_id:
            raise ApprovalGateError("Approval requester mismatch")
        now = datetime.fromisoformat((now_iso or utc_now_iso()).replace("Z", "+00:00"))
        exp = datetime.fromisoformat(rec.expires_at.replace("Z", "+00:00"))
        if now >= exp:
            expired = replace(rec, status=ApprovalStatus.EXPIRED, decided_at=utc_now_iso(), reason="expired_on_revalidate")
            self._records[approval_id] = expired
            raise ApprovalGateError("Approval expired")
        if rec.status is not ApprovalStatus.APPROVED:
            raise ApprovalGateError(f"Approval status is {rec.status.value}")
        return rec
