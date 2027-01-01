"""Self-modification and replication proposals, held in simulation and review.

This module does not change the codebase. It records a proposal, forces it
through simulation evidence and the existing approval gate, and refuses the
cases the roadmap calls out: a change that would remove a safeguard needs two
distinct approvers, a replication proposal is refused unless the deployment
explicitly enables it, and nothing is ever applied here - `accept` returns
instructions for a human-driven change, because an agent that can rewrite its
own guard rails and apply the result is not a system with guard rails.
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any, Sequence

PROPOSAL_KINDS = ("self_modification", "replication")
MAX_FILES = 40
MAX_PATH_CHARS = 200
ALLOWED_SUFFIXES = (".py", ".md", ".json", ".toml", ".yml", ".yaml", ".txt", ".cfg")
# Files whose failure removes a safeguard rather than adding a feature. A change
# to one of these is never routine: it needs two distinct approvers.
SAFETY_CRITICAL = (
    "guard.py", "secrets.py", "sandbox.py", "vault.py", "proposals.py",
    "store.py", "dispatch.py", "orchestrator.py", "server.py",
)
STATUSES = ("proposed", "simulated", "accepted", "rejected")


class ProposalError(ValueError):
    """A proposal the rules do not allow."""


def _normalise_path(raw: str) -> str:
    text = str(raw or "").strip().replace("\\", "/")
    if not text:
        raise ProposalError("a proposal needs the files it would change")
    if len(text) > MAX_PATH_CHARS:
        raise ProposalError(f"a path is limited to {MAX_PATH_CHARS} characters")
    if text.startswith("/") or (len(text) > 1 and text[1] == ":"):
        raise ProposalError(f"{text}: use a repository-relative path")
    parts = Path(text).parts
    if ".." in parts:
        raise ProposalError(f"{text}: a proposal cannot reach outside the repository")
    if parts and parts[0] in {".git", ".osiris_data"}:
        raise ProposalError(f"{text}: that path is never a proposal target")
    if Path(text).suffix.lower() not in ALLOWED_SUFFIXES:
        raise ProposalError(f"{text}: only {', '.join(ALLOWED_SUFFIXES)} may be proposed")
    return "/".join(parts)


def risk_of(kind: str, files: Sequence[str]) -> str:
    """How much review a proposal needs, from what it touches."""
    if kind == "replication":
        return "critical"
    names = {Path(path).name for path in files}
    if names & set(SAFETY_CRITICAL):
        return "critical"
    return "normal"


class ProposalDesk:
    """Proposals on top of the one approval gate and the one store."""

    def __init__(self, store: Any, *, allow_replication: bool = False) -> None:
        self.store = store
        self.allow_replication = allow_replication
        self._initialized = False

    def init(self) -> None:
        if self._initialized:
            return
        with self.store._tx() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS brain_proposals (
                    proposal_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    rationale TEXT NOT NULL,
                    files TEXT NOT NULL,
                    change_summary TEXT NOT NULL DEFAULT '',
                    risk TEXT NOT NULL,
                    status TEXT NOT NULL,
                    approval_id TEXT NOT NULL DEFAULT '',
                    scenario_run_id TEXT NOT NULL DEFAULT '',
                    requested_by TEXT NOT NULL DEFAULT '',
                    created TEXT NOT NULL,
                    updated TEXT NOT NULL
                )
                """
            )
        self._initialized = True

    # ------------------------------------------------------------------ write
    def propose(self, project_id: str, kind: str, title: str, rationale: str,
                files: Sequence[str], *, change_summary: str = "",
                requested_by: str = "") -> dict[str, Any]:
        self.init()
        self.store.get_project(project_id)
        kind = (kind or "").strip()
        if kind not in PROPOSAL_KINDS:
            raise ProposalError(f"kind must be one of {PROPOSAL_KINDS}")
        if kind == "replication" and not self.allow_replication:
            raise ProposalError(
                "replication proposals are disabled on this deployment;"
                " uncontrolled self-replication is never allowed")
        title = (title or "").strip()
        rationale = (rationale or "").strip()
        if not title:
            raise ProposalError("a proposal needs a title")
        if len(title) > 200:
            raise ProposalError("a title is limited to 200 characters")
        if not rationale:
            raise ProposalError("a proposal needs its rationale")
        if len(rationale) > 4000:
            raise ProposalError("a rationale is limited to 4000 characters")
        paths = [_normalise_path(item) for item in files]
        if not paths:
            raise ProposalError("a proposal needs the files it would change")
        if len(paths) > MAX_FILES:
            raise ProposalError(f"a proposal is limited to {MAX_FILES} files")
        if len(set(paths)) != len(paths):
            raise ProposalError("a file is listed twice")
        requested_by = (requested_by or "").strip()
        if not requested_by:
            raise ProposalError(
                "a proposal needs who requested it, so the approver can be a"
                " different person")
        risk = risk_of(kind, paths)

        proposal_id = "prop-" + uuid.uuid4().hex[:12]
        now = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
        approval = self.store.request_approval(
            project_id, f"gate-{proposal_id}", f"proposal:{kind}",
            details={"proposal_id": proposal_id, "kind": kind, "title": title,
                     "files": paths, "risk": risk},
            ttl_seconds=7 * 86400, required_approvals=2 if risk == "critical" else 1,
            requested_by=requested_by)
        with self.store._tx() as db:
            db.execute(
                "INSERT INTO brain_proposals(proposal_id, project_id, kind, title,"
                " rationale, files, change_summary, risk, status, approval_id,"
                " scenario_run_id, requested_by, created, updated)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (proposal_id, project_id, kind, title, rationale,
                 json.dumps(paths), change_summary.strip()[:4000], risk, "proposed",
                 approval["approval_id"], "", requested_by, now, now))
            self.store._append_event(db, project_id, "proposal_created", {
                "proposal_id": proposal_id, "kind": kind, "risk": risk,
                "files": paths, "approval_id": approval["approval_id"]})
        return self.get(project_id, proposal_id)

    def attach_simulation(self, project_id: str, proposal_id: str,
                          scenario_run_id: str) -> dict[str, Any]:
        """Attach a passing scenario run; a failing one proves nothing."""
        self.init()
        self.store.get_project(project_id)
        proposal = self.get(project_id, proposal_id)
        if proposal["status"] in {"accepted", "rejected"}:
            raise ProposalError(f"the proposal is already {proposal['status']}")
        run = self.store.get_scenario_run(project_id, (scenario_run_id or "").strip())
        if not run["ok"]:
            raise ProposalError(
                "that scenario run failed; a failed simulation cannot support a proposal")
        with self.store._tx() as db:
            db.execute(
                "UPDATE brain_proposals SET scenario_run_id=?, status='simulated',"
                " updated=? WHERE project_id=? AND proposal_id=?",
                (run["run_id"], time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()),
                 project_id, proposal_id))
            self.store._append_event(db, project_id, "proposal_simulated", {
                "proposal_id": proposal_id, "scenario_run_id": run["run_id"],
                "scenario": run["name"]})
        return self.get(project_id, proposal_id)

    def accept(self, project_id: str, proposal_id: str, *,
               accepted_by: str) -> dict[str, Any]:
        """Record an accepted proposal. It never applies the change itself."""
        self.init()
        self.store.get_project(project_id)
        accepted_by = (accepted_by or "").strip()
        if not accepted_by:
            raise ProposalError("accepting a proposal needs who accepted it")
        proposal = self.get(project_id, proposal_id)
        if proposal["status"] in {"accepted", "rejected"}:
            raise ProposalError(f"the proposal is already {proposal['status']}")
        if not proposal["scenario_run_id"]:
            raise ProposalError(
                "a proposal needs a passing scenario run before it can be accepted")
        approval = self.store.get_approval(project_id, proposal["approval_id"])
        if approval["status"] != "approved":
            raise ProposalError(
                f"the approval gate is {approval['status']}, not approved")
        now = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
        with self.store._tx() as db:
            db.execute(
                "UPDATE brain_proposals SET status='accepted', updated=?"
                " WHERE project_id=? AND proposal_id=? AND status<>'rejected'",
                (now, project_id, proposal_id))
            self.store._append_event(db, project_id, "proposal_accepted", {
                "proposal_id": proposal_id, "accepted_by": accepted_by,
                "risk": proposal["risk"],
                "scenario_run_id": proposal["scenario_run_id"]})
        accepted = self.get(project_id, proposal_id)
        accepted["applied"] = False
        accepted["next_steps"] = [
            f"review the change to {len(proposal['files'])} file(s) as a normal patch",
            "open a branch and a pull request; this module does not apply changes",
            "run the full test suite and the deterministic simulation before merging",
        ]
        return accepted

    def reject(self, project_id: str, proposal_id: str, *, rejected_by: str,
               reason: str = "") -> dict[str, Any]:
        self.init()
        self.store.get_project(project_id)
        rejected_by = (rejected_by or "").strip()
        if not rejected_by:
            raise ProposalError("rejecting a proposal needs who rejected it")
        proposal = self.get(project_id, proposal_id)
        if proposal["status"] in {"accepted", "rejected"}:
            raise ProposalError(f"the proposal is already {proposal['status']}")
        with self.store._tx() as db:
            db.execute(
                "UPDATE brain_proposals SET status='rejected', updated=?"
                " WHERE project_id=? AND proposal_id=?",
                (time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()), project_id,
                 proposal_id))
            self.store._append_event(db, project_id, "proposal_rejected", {
                "proposal_id": proposal_id, "rejected_by": rejected_by,
                "reason": (reason or "").strip()[:2000]})
        return self.get(project_id, proposal_id)

    # ------------------------------------------------------------------- read
    def get(self, project_id: str, proposal_id: str) -> dict[str, Any]:
        self.init()
        with self.store._ro() as db:
            row = db.execute(
                "SELECT * FROM brain_proposals WHERE project_id=? AND proposal_id=?",
                (project_id, (proposal_id or "").strip())).fetchone()
        if row is None:
            raise KeyError(proposal_id)
        item = dict(row)
        item["files"] = json.loads(item["files"])
        item["approval"] = self.store.get_approval(project_id, item["approval_id"])
        return item

    def list(self, project_id: str, status: str | None = None) -> list[dict[str, Any]]:
        self.init()
        self.store.get_project(project_id)
        with self.store._ro() as db:
            if status:
                rows = db.execute(
                    "SELECT * FROM brain_proposals WHERE project_id=? AND status=?"
                    " ORDER BY created DESC, proposal_id", (project_id, status)).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM brain_proposals WHERE project_id=?"
                    " ORDER BY created DESC, proposal_id", (project_id,)).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["files"] = json.loads(item["files"])
            items.append(item)
        return items

    def summary(self, project_id: str) -> dict[str, Any]:
        items = self.list(project_id)
        by_status: dict[str, int] = {}
        by_risk: dict[str, int] = {}
        for item in items:
            by_status[item["status"]] = by_status.get(item["status"], 0) + 1
            by_risk[item["risk"]] = by_risk.get(item["risk"], 0) + 1
        return {"project_id": project_id, "proposals": len(items),
                "by_status": by_status, "by_risk": by_risk,
                "replication_allowed": self.allow_replication,
                "applies_changes": False}
