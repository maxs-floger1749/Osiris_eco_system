"""Operator CLI for the unified Brain.

Runs in-process against a local SQLite brain, so no token or HTTP server is
needed. Every command prints JSON so scripts can consume it.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any, Sequence

from .config import BrainConfig
from .orchestrator import BrainCore
from .runtime import BrainRuntime


def _brain(args: argparse.Namespace) -> BrainCore:
    config = BrainConfig.from_env()
    changes: dict[str, Any] = {}
    if args.db:
        changes["sqlite_path"] = Path(args.db)
    if args.offline:
        changes["offline"] = True
        changes["providers"] = ()
    return BrainCore(config=replace(config, **changes))


def _emit(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m implementations.brain",
        description="OSIRIS unified Brain operator CLI",
    )
    parser.add_argument("--db", default="", help="path to the SQLite brain database")
    parser.add_argument("--offline", action="store_true",
                        help="disable every network provider (deterministic agents only)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="create a project")
    p.add_argument("project")
    p.add_argument("--name", default="")

    p = sub.add_parser("goal", help="plan a goal and enqueue its tasks")
    p.add_argument("project")
    p.add_argument("goal")
    p.add_argument("--idempotency-key", default=None)
    p.add_argument("--no-model", action="store_true")

    p = sub.add_parser("run", help="execute queued work once")
    p.add_argument("project")
    p.add_argument("--max-parallel", type=int, default=None)
    p.add_argument("--max-tasks", type=int, default=None)

    p = sub.add_parser("work", help="run cycles continuously")
    p.add_argument("project", nargs="+")
    p.add_argument("--interval", type=float, default=2.0)
    p.add_argument("--cycles", type=int, default=1)

    p = sub.add_parser("status", help="project status snapshot")
    p.add_argument("project")

    p = sub.add_parser("metrics", help="operational metrics")
    p.add_argument("project")

    p = sub.add_parser("tasks", help="list tasks")
    p.add_argument("project")
    p.add_argument("--status", default=None)

    p = sub.add_parser("approvals", help="list approvals")
    p.add_argument("project")
    p.add_argument("--status", default="pending")

    p = sub.add_parser("approve", help="decide an approval")
    p.add_argument("project")
    p.add_argument("approval_id")
    p.add_argument("--deny", action="store_true")
    p.add_argument("--by", default="operator")
    p.add_argument("--note", default="")

    p = sub.add_parser("spec", help="add or list requirements, constraints, rejections")
    p.add_argument("project")
    p.add_argument("--kind", default=None,
                   choices=["requirement", "constraint", "rejected_option"])
    p.add_argument("--title", default=None)
    p.add_argument("--detail", default="")
    p.add_argument("--record-id", type=int, default=None)
    p.add_argument("--set-status", default=None)

    p = sub.add_parser("export", help="export project memory")
    p.add_argument("project")

    p = sub.add_parser("pause", help="pause or resume the runtime")
    p.add_argument("state", choices=["on", "off"])

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    brain = _brain(args)
    try:
        if args.command == "init":
            _emit(brain.ensure_project(args.project, args.name))
        elif args.command == "goal":
            _emit(brain.submit_goal(args.project, args.goal,
                                    use_model=not args.no_model,
                                    idempotency_key=args.idempotency_key))
        elif args.command == "run":
            _emit(brain.run(args.project, max_parallel=args.max_parallel,
                            max_tasks=args.max_tasks))
        elif args.command == "work":
            runtime = BrainRuntime(brain, interval_sec=args.interval)
            reports = runtime.run_forever(args.project, max_cycles=args.cycles)
            _emit([report.to_dict() for report in reports])
        elif args.command == "status":
            _emit(brain.project_status(args.project))
        elif args.command == "metrics":
            _emit(brain.metrics(args.project))
        elif args.command == "tasks":
            _emit({"items": brain.store.list_tasks(args.project, status=args.status)})
        elif args.command == "approvals":
            _emit({"items": brain.store.list_approvals(args.project, status=args.status)})
        elif args.command == "approve":
            _emit(brain.approve(args.project, args.approval_id, not args.deny,
                                args.by, args.note))
        elif args.command == "spec":
            if args.record_id is not None and args.set_status:
                _emit(brain.set_spec_status(args.project, args.record_id,
                                           args.set_status))
            elif args.title:
                kind = args.kind or "requirement"
                record_id = brain.memory.add_spec(args.project, kind, args.title,
                                                 args.detail)
                _emit({"project_id": args.project, "kind": kind,
                       "record_id": record_id})
            else:
                _emit({"items": brain.project_spec(args.project, kind=args.kind)})
        elif args.command == "export":
            _emit(brain.export_project(args.project))
        elif args.command == "pause":
            _emit(brain.pause(args.state == "on", actor="cli"))
        else:  # pragma: no cover - argparse enforces the command list
            parser.error("unknown command")
    except (ValueError, KeyError, PermissionError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0
