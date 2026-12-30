from __future__ import annotations

import json
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional
from uuid import uuid4


@dataclass
class StagedProposal:
    proposal_id: str
    rel_path: str
    summary: str
    created_at: float
    status: str = "pending"  # "pending" | "approved" | "rejected" | "executed" | "failed"
    last_returncode: Optional[int] = None
    last_stdout: str = ""
    last_stderr: str = ""


class StagedExecutionManager:
    """Stages generated/edited files and executes them only after explicit approval."""

    def __init__(
        self,
        repo_root: Path | str,
        state_file: Path | str | None = None,
        protected_prefixes: tuple[str, ...] = (".osiris_data", "OSIRIS-CORE", ".git"),
    ) -> None:
        self.repo_root = Path(repo_root).resolve()
        self.state_file = Path(state_file) if state_file else (self.repo_root / "data" / "staged_proposals.json")
        self.protected_prefixes = tuple(p.strip("/").replace("\\", "/") for p in protected_prefixes)
        self._proposals: Dict[str, StagedProposal] = {}
        self._load()

    def _load(self) -> None:
        if not self.state_file.exists():
            return
        raw = json.loads(self.state_file.read_text(encoding="utf-8"))
        for item in raw.get("proposals", []):
            prop = StagedProposal(**item)
            self._proposals[prop.proposal_id] = prop

    def _save(self) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {"proposals": [asdict(p) for p in self._proposals.values()]}
        self.state_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _is_protected_rel(self, rel_path: str) -> bool:
        norm = rel_path.replace("\\", "/").strip("/")
        parts = [part for part in norm.split("/") if part and part != "."]
        for prefix in self.protected_prefixes:
            p_parts = [part for part in prefix.split("/") if part and part != "."]
            if not p_parts:
                continue
            if parts[: len(p_parts)] == p_parts or prefix in parts:
                return True
        return False

    def _resolve_safe_path(self, rel_path: str) -> Path:
        if self._is_protected_rel(rel_path):
            raise PermissionError(f"Protected path blocked: {rel_path}")
        norm = rel_path.replace("\\", "/").lstrip("./")
        target = (self.repo_root / norm).resolve()
        if target != self.repo_root and self.repo_root not in target.parents:
            raise PermissionError(f"Path escapes repo root: {rel_path}")
        rel_from_root = target.relative_to(self.repo_root).as_posix()
        if self._is_protected_rel(rel_from_root):
            raise PermissionError(f"Protected path blocked: {rel_path}")
        return target

    def stage_file(self, rel_path: str, content: str, summary: str) -> StagedProposal:
        target = self._resolve_safe_path(rel_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        prop = StagedProposal(
            proposal_id=f"prop_{uuid4().hex[:10]}",
            rel_path=rel_path.replace("\\", "/").lstrip("./"),
            summary=summary,
            created_at=time.time(),
            status="pending",
        )
        self._proposals[prop.proposal_id] = prop
        self._save()
        return prop

    def approve(self, proposal_id: str) -> StagedProposal:
        prop = self._proposals[proposal_id]
        prop.status = "approved"
        self._save()
        return prop

    def run_approved(self, proposal_id: str, args: Optional[List[str]] = None, timeout_sec: int = 60) -> StagedProposal:
        prop = self._proposals[proposal_id]
        if prop.status not in ("approved", "executed", "failed"):
            raise PermissionError(f"Proposal {proposal_id} is not approved (status={prop.status})")
        target = self._resolve_safe_path(prop.rel_path)
        if not target.exists():
            raise FileNotFoundError(f"Staged file missing: {prop.rel_path}")
        cmd = ["python3", str(target)] + (args or [])
        proc = subprocess.run(
            cmd,
            cwd=str(self.repo_root),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        prop.last_returncode = proc.returncode
        prop.last_stdout = "\n".join(proc.stdout.splitlines()[-60:])
        prop.last_stderr = "\n".join(proc.stderr.splitlines()[-60:])
        prop.status = "executed" if proc.returncode == 0 else "failed"
        self._save()
        return prop

    def list_proposals(self) -> List[StagedProposal]:
        return list(self._proposals.values())
