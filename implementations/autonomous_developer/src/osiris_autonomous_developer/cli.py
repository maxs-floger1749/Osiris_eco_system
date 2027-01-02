"""Operator CLI for inspecting local durable state."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .orchestrator import Orchestrator
from .store import StateStore
from .ai_engine import AIConfig, GeminiTextProvider
from .planner import TaskPlanner


def default_database() -> Path:
    root = Path(os.environ.get("OSIRIS_AD_HOME", Path.home() / ".osiris-autonomous-developer"))
    return root / "state.sqlite3"


def main() -> int:
    parser = argparse.ArgumentParser(prog="osiris-autonomous-developer")
    parser.add_argument("--db", type=Path, default=default_database())
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init")
    sub.add_parser("status")
    sub.add_parser("doctor", help="run a fail-closed launch preflight")
    sub.add_parser("cycle")
    plan = sub.add_parser("plan")
    plan.add_argument("task_id")
    plan.add_argument("title")
    plan.add_argument("description")
    plan.add_argument("--source-context", default="")
    add = sub.add_parser("add-task")
    add.add_argument("task_id")
    add.add_argument("title")
    control = sub.add_parser("kill-switch")
    control.add_argument("state", choices=("on", "off"))
    lease = sub.add_parser("lease")
    lease_sub = lease.add_subparsers(dest="lease_command", required=True)
    lease_claim = lease_sub.add_parser("claim")
    lease_claim.add_argument("--owner", required=True)
    lease_claim.add_argument("--seconds", type=int, default=300)
    lease_claim.add_argument("--max-attempts", type=int, default=3)
    lease_renew = lease_sub.add_parser("renew")
    lease_renew.add_argument("task_id")
    lease_renew.add_argument("--owner", required=True)
    lease_renew.add_argument("--fencing-token", type=int, required=True)
    lease_renew.add_argument("--seconds", type=int, default=300)
    lease_finish = lease_sub.add_parser("finish")
    lease_finish.add_argument("task_id")
    lease_finish.add_argument("status", choices=("queued", "blocked", "completed", "cancelled"))
    lease_finish.add_argument("--owner", required=True)
    lease_finish.add_argument("--fencing-token", type=int, required=True)
    lease_finish.add_argument("--note", default="")
    approval = sub.add_parser("approval")
    approval_sub = approval.add_subparsers(dest="approval_command", required=True)
    approval_request = approval_sub.add_parser("request")
    approval_request.add_argument("approval_id")
    approval_request.add_argument("action")
    approval_request.add_argument("--details", default="{}")
    approval_decide = approval_sub.add_parser("decide")
    approval_decide.add_argument("approval_id")
    approval_decide.add_argument("decision", choices=("approve", "reject"))
    approval_decide.add_argument("--by", required=True)
    approval_decide.add_argument("--note", default="")
    approval_list = approval_sub.add_parser("list")
    approval_list.add_argument("--status", choices=("pending", "approved", "rejected", "expired", "consumed"))
    args = parser.parse_args()

    store = StateStore(args.db)
    if args.command == "init":
        print(f"Initialized state database: {args.db}")
    elif args.command == "doctor":
        from .config import RuntimeConfig
        try:
            cfg = RuntimeConfig.from_env()
            config_error = None
        except ValueError as exc:
            cfg = None
            config_error = str(exc)
        checks = {
            "configuration_valid": cfg is not None,
            "state_directory": str(cfg.state_dir) if cfg else str(args.db.parent),
            "audit_chain_valid": store.verify_audit_chain(),
            "kill_switch_disabled": not store.is_enabled(),
            "autonomous_execution_disabled": cfg is not None and not cfg.autonomous_enabled,
            "worker_executor_available": False,
            "sandbox_available": False,
            "authenticated_approval_channel": False,
            "github_patch_and_pr_pipeline": False,
        }
        blockers = [key for key in ("configuration_valid", "audit_chain_valid",
                                    "kill_switch_disabled", "autonomous_execution_disabled")
                    if checks[key] is not True]
        blockers.extend(key for key in ("worker_executor_available", "sandbox_available",
                                        "authenticated_approval_channel",
                                        "github_patch_and_pr_pipeline") if not checks[key])
        result = {
            "status": "operator_only_ready" if not blockers else "not_ready_for_autonomous_execution",
            "checks": checks,
            "blockers": blockers,
        }
        if config_error:
            result["configuration_error"] = config_error
        print(json.dumps(result, indent=2))
        return 0 if not blockers else 2
    elif args.command == "status":
        print(json.dumps({
            "enabled": store.is_enabled(),
            "next_task": store.next_queued_task(),
            "audit_event_count": len(store.audit_events()),
            "audit_chain_valid": store.verify_audit_chain(),
        }, indent=2))
    elif args.command == "cycle":
        result = Orchestrator(store).run_one_cycle()
        print(json.dumps(result.__dict__, indent=2))
    elif args.command == "plan":
        provider = GeminiTextProvider(AIConfig.from_env())
        result = TaskPlanner(provider).plan(
            args.task_id, args.title, args.description, args.source_context
        )
        print(json.dumps(result.__dict__, indent=2))
    elif args.command == "add-task":
        store.add_task(args.task_id, args.title)
        print(f"Queued task: {args.task_id}")
    elif args.command == "kill-switch":
        store.set_enabled(args.state == "on")
        print(f"Autonomous cycle enabled: {args.state == 'on'}")
    elif args.command == "lease":
        if args.lease_command == "claim":
            if not store.is_enabled():
                parser.error("kill switch is disabled; enable it before claiming tasks")
            task = store.claim_next_task(args.owner, args.seconds, args.max_attempts)
            print(json.dumps(task, indent=2))
        elif args.lease_command == "renew":
            store.renew_task_lease(args.task_id, args.owner, args.fencing_token, args.seconds)
            print(f"Lease renewed: {args.task_id}")
        else:
            store.finish_leased_task(args.task_id, args.owner, args.fencing_token, args.status, args.note)
            print(f"Task {args.task_id}: {args.status}")
    elif args.command == "approval":
        if args.approval_command == "request":
            details = json.loads(args.details)
            if not isinstance(details, dict):
                parser.error("--details must be a JSON object")
            store.request_approval(args.approval_id, args.action, details)
            print(f"Approval requested: {args.approval_id}")
        elif args.approval_command == "decide":
            store.decide_approval(
                args.approval_id, args.decision == "approve", args.by, args.note
            )
            print(f"Approval {args.approval_id}: { 'approved' if args.decision == 'approve' else 'rejected' }")
        else:
            print(json.dumps(store.list_approvals(args.status), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
