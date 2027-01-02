"""Operator CLI for the unified Brain.

Runs in-process against a local SQLite brain, so no token or HTTP server is
needed. Every command prints JSON so scripts can consume it.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import signal
import sys
import threading
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from .backup import BackupError, create_backup, restore_backup, verify_backup
from .deploy import validate_units
from .release import ReleaseError, release, verify_release
from .replay import reconcile, reconcile_all
from .vault import VaultError
from .workspace import WorkspaceError
from .config import BrainConfig
from .benchmark import run_benchmark
from .catalog import Capability
from .tools import ToolSpec
from .science import Quantity, evaluate
from .secrets import scan_paths
from .orchestrator import BrainCore
from .router import RouterError
from .report import render_markdown
from . import monitoring
from .notify import Progress
from .runtime import BrainRuntime


def _brain(args: argparse.Namespace) -> BrainCore:
    config = BrainConfig.from_env()
    changes: dict[str, Any] = {}
    if args.db:
        changes["sqlite_path"] = Path(args.db)
    if args.offline:
        changes["offline"] = True
        changes["providers"] = ()
    if getattr(args, "judge", False):
        changes["judge_enabled"] = True
    if getattr(args, "no_judge", False):
        changes["judge_enabled"] = False
    return BrainCore(config=replace(config, **changes))


def _params(pairs: Sequence[str]) -> dict[str, Any]:
    """Turn repeated key=value flags into a parameter object."""
    params: dict[str, Any] = {}
    for pair in pairs:
        key, sep, raw = pair.partition("=")
        key = key.strip()
        if not sep or not key:
            raise ValueError(f"expected key=value, got {pair!r}")
        if key in params:
            raise ValueError(f"parameter {key!r} was given twice")
        if raw.startswith("@"):
            params[key] = json.loads(Path(raw[1:]).read_text(encoding="utf-8"))
        elif raw[:1] in "[{":
            params[key] = json.loads(raw)
        else:
            params[key] = _scalar(raw)
    return params


def _scalar(raw: str) -> Any:
    for cast in (int, float):
        try:
            return cast(raw)
        except ValueError:
            continue
    return raw


def _csv(value: str, default: str = "") -> tuple[str, ...]:
    parts = tuple(part.strip() for part in (value or "").split(",") if part.strip())
    return parts or ((default,) if default else ())


def _parse_steps(raw: list[str]) -> list[dict[str, str]]:
    steps = []
    for item in raw:
        name, _, rest = item.partition("=")
        expression, _, note = rest.partition(":")
        steps.append({"name": name.strip(), "expression": expression.strip(),
                      "note": note.strip()})
    return steps


def _parse_options(raw: list[str]) -> list[dict[str, str]]:
    options = []
    for item in raw:
        key, _, rest = item.partition("=")
        title, _, tradeoff = rest.partition(":")
        options.append({"key": key.strip(), "title": (title or key).strip(),
                        "tradeoff": tradeoff.strip()})
    return options


def _read_export(path: str) -> Any:
    """Read a wearable export: a list of samples or an object holding one."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        raw = raw.get("observations", [])
    if not isinstance(raw, list):
        raise ValueError("a wearable export must be a list of observations")
    return raw


def _parse_property_specs(specs: Sequence[str]) -> dict[str, dict[str, Any]]:
    """Turn `name:type[:required][:marking=M]` into an object-type schema."""
    properties: dict[str, dict[str, Any]] = {}
    for spec in specs:
        parts = [part for part in str(spec).split(":") if part]
        if len(parts) < 2:
            raise ValueError("property must look like name:type[:required]"
                             "[:marking=NAME]")
        name, kind = parts[0], parts[1]
        definition: dict[str, Any] = {"type": kind}
        for flag in parts[2:]:
            if flag == "required":
                definition["required"] = True
            elif flag.startswith("marking="):
                definition["marking"] = flag.split("=", 1)[1]
            else:
                raise ValueError(f"unknown property flag {flag!r}")
        properties[name] = definition
    return properties


def _coerce_values(type_spec: Mapping[str, Any],
                   pairs: Sequence[str]) -> dict[str, Any]:
    """Coerce `name=value` strings to the declared property types."""
    values: dict[str, Any] = {}
    for pair in pairs:
        if "=" not in str(pair):
            raise ValueError("value must look like name=value")
        name, raw = str(pair).split("=", 1)
        name = name.strip()
        definition = type_spec.get(name)
        if definition is None:
            raise ValueError(f"{name} is not a property of this type")
        kind = definition.get("type")
        if kind == "number":
            values[name] = float(raw)
        elif kind == "boolean":
            if raw.strip().lower() not in ("true", "false"):
                raise ValueError(f"{name} must be true or false")
            values[name] = raw.strip().lower() == "true"
        else:
            values[name] = raw
    return values


def _emit(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _serve(args: argparse.Namespace) -> int:
    """Run the HTTP API from this bundle, without a separate uvicorn command."""
    try:
        import uvicorn
    except ModuleNotFoundError:
        _emit({"ok": False, "error": "uvicorn is not installed: "
               "pip install -r implementations/brain/requirements.txt"})
        return 2
    if args.db:
        # The API builds its Brain lazily from the environment.
        os.environ["OSIRIS_BRAIN_DB"] = str(Path(args.db).expanduser())
    from .config import https_files
    from .server import app

    try:
        tls = https_files(args.https_cert, args.https_key)
    except ValueError as exc:
        _emit({"ok": False, "error": str(exc)})
        return 2

    progress = Progress()
    scheme = "https" if tls else "http"
    progress.ready(f"api: {scheme}://{args.host}:{args.port}")
    try:
        uvicorn.run(app, host=args.host, port=int(args.port), log_level="info",
                    **({"ssl_certfile": tls[0], "ssl_keyfile": tls[1]}
                       if tls else {}))
    finally:
        progress.stop("api stopped")
    return 0


def _kinds(values: Sequence[str] | None) -> list[str]:
    """Flatten repeated ``--allow-kind`` values, splitting on commas."""
    kinds: list[str] = []
    for value in values or ():
        kinds.extend(part.strip() for part in str(value).split(",") if part.strip())
    return kinds


def _install_stop_handlers(runtime: BrainRuntime):
    """Turn SIGINT/SIGTERM into a graceful stop, and return the undo callable.

    Handlers can only be installed from the main thread; elsewhere the loop is
    still stopped by ``runtime.stop()`` or a stop file.
    """
    def undo() -> None:
        return None

    if threading.current_thread() is not threading.main_thread():
        return undo
    installed: dict[int, Any] = {}

    def handler(signum: int, frame: Any) -> None:
        runtime.stop()

    for name in ("SIGINT", "SIGTERM"):
        signum = getattr(signal, name, None)
        if signum is None:
            continue
        try:
            installed[signum] = signal.signal(signum, handler)
        except (ValueError, OSError):  # not the main thread, or unsupported
            installed.pop(signum, None)

    def restore() -> None:
        for installed_signum, previous in installed.items():
            try:
                signal.signal(installed_signum, previous)
            except (ValueError, OSError):
                continue

    return restore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m implementations.brain",
        description="OSIRIS unified Brain operator CLI",
    )
    parser.add_argument("--db", default="", help="path to the SQLite brain database")
    parser.add_argument("--judge", action="store_true",
                        help="let a model review answers the deterministic "
                             "checks accepted")
    parser.add_argument("--no-judge", action="store_true",
                        help="disable the semantic judge for this command")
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
    p.add_argument("--domain", default=None,
                   help="ecosystem project domain the work belongs to")

    p = sub.add_parser("run", help="execute queued work once")
    p.add_argument("project")
    p.add_argument("--max-parallel", type=int, default=None)
    p.add_argument("--max-tasks", type=int, default=None)
    p.add_argument("--seconds", type=float, default=None,
                   help="wall-clock limit for this run")

    p = sub.add_parser("work", help="run cycles continuously")
    p.add_argument("project", nargs="+")
    p.add_argument("--interval", type=float, default=2.0)
    p.add_argument("--cycles", type=int, default=1)
    p.add_argument("--seconds", type=float, default=None,
                   help="stop after this many seconds of wall-clock time")
    p.add_argument("--stop-file", default=None,
                   help="stop as soon as this path exists")
    p.add_argument("--quiet-cycles", action="store_true",
                   help="do not write a runtime_cycle audit event per cycle")
    p.add_argument("--allow-kind", action="append", default=[], metavar="KIND",
                   help="approved task kind for this run; repeatable, default all")
    p.add_argument("--snapshot-every", type=float, default=None,
                   metavar="SECONDS",
                   help="capture the fleet series at most this often (0: every"
                        " cycle); off by default")

    p = sub.add_parser("status", help="project status snapshot")
    p.add_argument("project")

    p = sub.add_parser("metrics", help="operational metrics")
    p.add_argument("project", nargs="?", default=None,
                   help="omit to report every project")
    p.add_argument("--prom", action="store_true",
                   help="render Prometheus text exposition instead of JSON")

    p = sub.add_parser("alerts", help="evaluate operational thresholds")
    p.add_argument("project", nargs="?", default=None)
    p.add_argument("--queue-seconds", type=float, default=None,
                   help="warn when a queued task is older than this")
    p.add_argument("--approval-seconds", type=float, default=None,
                   help="warn when a pending approval is older than this")
    p.add_argument("--blocked", type=float, default=None,
                   help="warn when this many tasks are blocked")
    p.add_argument("--retried", type=float, default=None,
                   help="warn when this many tasks needed a retry")
    p.add_argument("--strict", action="store_true",
                   help="exit 1 when a critical alert fires")

    p = sub.add_parser("tasks", help="list tasks")
    p.add_argument("project")
    p.add_argument("--status", default=None)

    p = sub.add_parser("approvals", help="list approvals")
    p.add_argument("project")
    p.add_argument("--status", default="pending")

    p = sub.add_parser("approve",
                       help="request, decide or inspect a gated approval")
    p.add_argument("project")
    p.add_argument("approval_id", nargs="?", default="")
    p.add_argument("--deny", action="store_true")
    p.add_argument("--by", default="operator")
    p.add_argument("--note", default="")
    p.add_argument("--request", default=None, metavar="ACTION",
                   help="open an approval for this action instead of deciding")
    p.add_argument("--details", default="", help="JSON object for the action")
    p.add_argument("--quorum", type=int, default=1,
                   help="how many distinct approvers are required")
    p.add_argument("--votes", action="store_true",
                   help="list recorded votes for the approval")

    p = sub.add_parser("spec",
                       help="add or list requirements, constraints, rejections, "
                            "milestones, acceptance criteria and questions")
    p.add_argument("project")
    p.add_argument("--kind", default=None,
                   choices=["requirement", "constraint", "rejected_option",
                            "milestone", "acceptance_criterion", "question"])
    p.add_argument("--title", default=None)
    p.add_argument("--detail", default="")
    p.add_argument("--record-id", type=int, default=None)
    p.add_argument("--set-status", default=None)
    p.add_argument("--goal", default=None, help="read this goal into a draft")
    p.add_argument("--draft", default="", help="a draft id to show, edit or apply")
    p.add_argument("--list", action="store_true", help="list drafts")
    p.add_argument("--apply", default="", metavar="DRAFT",
                   help="write the draft into the spec ledger")
    p.add_argument("--drop", action="append", default=[],
                   help="draft item key to drop")
    p.add_argument("--retitle", action="append", default=[],
                   help="key=text, to rename a draft item")
    p.add_argument("--add", default="", help="JSON item to add to the draft")
    p.add_argument("--criterion", type=int, default=0,
                   help="acceptance criterion id to evaluate")
    p.add_argument("--evidence", default="", help="JSON {kind, id} evidence")
    p.add_argument("--failed", action="store_true",
                   help="record the criterion as failed instead of met")
    p.add_argument("--note", default="")
    p.add_argument("--coverage", action="store_true")
    p.add_argument("--markdown", action="store_true",
                   help="with --report: render the specification as markdown")

    p = sub.add_parser("knowledge",
                       help="formula packs and a notebook built from one")
    p.add_argument("project", nargs="?", default=None)
    p.add_argument("--pack", default="")
    p.add_argument("--value", action="append", default=[],
                   help="name=quantity, repeat for every required input")
    p.add_argument("--title", default="")
    p.add_argument("--id", default=None)

    p = sub.add_parser("notebook",
                       help="save, re-run or read a chain of checked calculations")
    p.add_argument("project")
    p.add_argument("--title", default="")
    p.add_argument("--id", default=None, help="notebook id, defaults to the title")
    p.add_argument("--step", action="append", default=[],
                   help="name=expression[:note], repeat in order")
    p.add_argument("--run", default="", metavar="NOTEBOOK_ID")
    p.add_argument("--show", default="", metavar="NOTEBOOK_ID")
    p.add_argument("--markdown", action="store_true", help="with --show")
    p.add_argument("--list", action="store_true")

    p = sub.add_parser("dialogue",
                       help="ask the human, record the answer and the design chosen")
    p.add_argument("project")
    p.add_argument("--ask", default="", help="the question to ask")
    p.add_argument("--because", default="", help="why the question matters")
    p.add_argument("--option", action="append", default=[],
                   help="key=title[:trade-off], repeat for alternatives")
    p.add_argument("--answer", type=int, default=0, metavar="QUESTION_ID",
                   help="question id to answer")
    p.add_argument("--text", default="", help="the human's answer")
    p.add_argument("--choose", default=None, help="option key the human picked")
    p.add_argument("--reason", default="", help="why, or why all options were rejected")
    p.add_argument("--threads", action="store_true", help="show the discussion")

    p = sub.add_parser("report", help="progress report with blockers and next steps")
    p.add_argument("project")
    p.add_argument("--markdown", action="store_true",
                   help="render the report as markdown instead of JSON")
    p.add_argument("--save", action="store_true",
                   help="keep the rendered document as an artifact with its hash")

    p = sub.add_parser("catalog", help="capability catalogue and sandbox trials")
    p.add_argument("--kind", default=None, choices=["tool", "skill", "agent",
                                                    "provider"])
    p.add_argument("--status", default=None,
                   choices=["screened", "trialled", "approved", "rejected"])
    p.add_argument("--register", default=None, metavar="NAME")
    p.add_argument("--version", default="")
    p.add_argument("--license", dest="license_name", default="")
    p.add_argument("--source-url", default="")
    p.add_argument("--entrypoint", default="")
    p.add_argument("--description", default="")
    p.add_argument("--confidence", type=float, default=0.5)
    p.add_argument("--evaluated-at", default="", metavar="YYYY-MM-DD")
    p.add_argument("--project", default="")
    p.add_argument("--request-trial", default=None, metavar="NAME")
    p.add_argument("--run-trial", default=None, metavar="APPROVAL_ID")
    p.add_argument("--approve", default=None, metavar="NAME")
    p.add_argument("--note", default="")
    p.add_argument("--discover", default=None, metavar="INDEX",
                   help="register every valid candidate from a local JSON index")
    p.add_argument("--assess", default=None, metavar="NAME",
                   help="score a registered capability from its evidence")
    p.add_argument("--models", default=None, metavar="PROVIDER",
                   help="ask a configured provider which models it serves")
    p.add_argument("--discover-provider", default=None, metavar="PROVIDER",
                   help="register every model the provider reports (screened)")
    p.add_argument("--price-model", default="unknown",
                   choices=["free", "paid", "unknown"])
    p.add_argument("--monthly-cost", type=float, default=0.0)
    p.add_argument("--quota-note", default="")
    p.add_argument("--sync-reliability", nargs="?", const="", default=None,
                   metavar="PROVIDER",
                   help="write measured reliability from the router; omit the "
                        "value to sync every provider")
    p.add_argument("--refresh", action="store_true",
                   help="one recurring pass: discover, measure, score, and list "
                        "the decisions a human still has to make")

    p = sub.add_parser("tool", help="tool registry, permission scopes and runs")
    p.add_argument("--register", default=None, metavar="NAME")
    p.add_argument("--description", default="")
    p.add_argument("--argv", default="",
                   help="shell-quoted argv template, e.g. 'python3 -c print(1)'")
    p.add_argument("--actions", default="run",
                   help="comma-separated actions the tool exposes")
    p.add_argument("--projects", default="*",
                   help="comma-separated project ids allowed to use the tool")
    p.add_argument("--parameters", default="",
                   help="comma-separated placeholder names used by argv")
    p.add_argument("--timeout", type=int, default=30)
    p.add_argument("--no-approval", action="store_true",
                   help="declare a read-only tool that needs no approval")
    p.add_argument("--project", default="")
    p.add_argument("--request", default=None, metavar="NAME")
    p.add_argument("--values", default="",
                   help="comma-separated key=value parameter values")
    p.add_argument("--run", default=None, metavar="APPROVAL_ID")
    p.add_argument("--delete", default=None, metavar="NAME")

    p = sub.add_parser("eva", help="companion persona: consent, health timeline")
    p.add_argument("--project", default="")
    p.add_argument("--name", default=None)
    p.add_argument("--language", default=None)
    p.add_argument("--voice", default=None)
    p.add_argument("--warmth", type=float, default=None)
    p.add_argument("--initiative", type=float, default=None)
    p.add_argument("--memory", dest="memory_preference", default=None,
                   choices=["project", "session", "minimal"])
    p.add_argument("--grant", default=None, metavar="PURPOSE")
    p.add_argument("--revoke", default=None, metavar="PURPOSE")
    p.add_argument("--scope", default="")
    p.add_argument("--consent", action="store_true",
                   help="list every purpose and whether it is granted")
    p.add_argument("--log", nargs=3, default=None,
                   metavar=("KIND", "VALUE", "UNIT"))
    p.add_argument("--at", default="", metavar="ISO8601")
    p.add_argument("--source", default="device",
                   choices=["device", "user", "estimated"])
    p.add_argument("--quality", default="")
    p.add_argument("--note", default="")
    p.add_argument("--timeline", nargs="?", const="", default=None,
                   metavar="KIND")
    p.add_argument("--summary", default=None, metavar="KIND")
    p.add_argument("--ask", default=None, metavar="QUESTION")
    p.add_argument("--import", dest="import_path", default=None,
                   metavar="FILE",
                   help="import a simulated wearable export (JSON)")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--audit", action="store_true")
    p.add_argument("--export", action="store_true")
    p.add_argument("--delete", action="store_true")
    p.add_argument("--confirm", action="store_true")

    p = sub.add_parser("ontology",
                       help="typed objects, links, actions and markings")
    p.add_argument("--project", default="")
    p.add_argument("--types", action="store_true")
    p.add_argument("--link-types", action="store_true")
    p.add_argument("--actions", action="store_true")
    p.add_argument("--objects", action="store_true")
    p.add_argument("--object", default="")
    p.add_argument("--type", default="")
    p.add_argument("--key", default="")
    p.add_argument("--search", default="")
    p.add_argument("--traverse", default="")
    p.add_argument("--link", default="")
    p.add_argument("--depth", type=int, default=1)
    p.add_argument("--links", action="store_true")
    p.add_argument("--lineage", action="store_true")
    p.add_argument("--summary", action="store_true")
    p.add_argument("--markings", action="store_true")
    p.add_argument("--define-type", default="")
    p.add_argument("--prop", action="append", default=[])
    p.add_argument("--description", default="")
    p.add_argument("--define-link", default="")
    p.add_argument("--from-type", default="")
    p.add_argument("--to-type", default="")
    p.add_argument("--define-action", default="")
    p.add_argument("--target", default="")
    p.add_argument("--no-approval", action="store_true")
    p.add_argument("--purpose", default="ontology_write")
    p.add_argument("--put", action="store_true")
    p.add_argument("--set", action="append", default=[])
    p.add_argument("--marking", action="append", default=[])
    p.add_argument("--source", default="")
    p.add_argument("--merge", action="store_true")
    p.add_argument("--delete", action="store_true")
    p.add_argument("--link-objects", default="")
    p.add_argument("--from-object", default="")
    p.add_argument("--to-object", default="")
    p.add_argument("--register-source", default="")
    p.add_argument("--kind", default="")
    p.add_argument("--grant-marking", default="")
    p.add_argument("--revoke-marking", default="")
    p.add_argument("--apply", default="")
    p.add_argument("--approval", default="")
    p.add_argument("--requested-by", default="")
    p.add_argument("--define-function", default="",
                   help="declare a computed property from a JSON expression")
    p.add_argument("--expression", default="",
                   help="JSON expression tree for --define-function")
    p.add_argument("--functions", action="store_true")
    p.add_argument("--delete-function", default="")
    p.add_argument("--compute", default="",
                   help="function name to evaluate for --object")
    p.add_argument("--confirm", action="store_true")

    p = sub.add_parser("money", help="bookkeeping: revenue, expenses, statement")
    p.add_argument("--project", default="")
    p.add_argument("--revenue", type=float, default=None)
    p.add_argument("--expense", type=float, default=None)
    p.add_argument("--infrastructure", type=float, default=None)
    p.add_argument("--currency", default="RUB")
    p.add_argument("--note", default="")
    p.add_argument("--at", default="", metavar="ISO8601")
    p.add_argument("--since", default="")
    p.add_argument("--statement", action="store_true")
    p.add_argument("--delete", action="store_true")
    p.add_argument("--confirm", action="store_true")

    p = sub.add_parser("retention",
                       help="what may age out, what may never age out")
    p.add_argument("--project", default="")
    p.add_argument("--days", type=int, default=365)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--policies", action="store_true")
    p.add_argument("--archive", default="")

    p = sub.add_parser("fitness",
                       help="training journal (opt-in private module)")
    p.add_argument("--project", default="",
                   help="project whose consent covers this training data")
    p.add_argument("--athlete", required=True)
    p.add_argument("--date", default="")
    p.add_argument("--kind", default="cardio")
    p.add_argument("--minutes", type=float, default=0.0)
    p.add_argument("--distance", type=float, default=None)
    p.add_argument("--load", type=float, default=None)
    p.add_argument("--notes", default="")
    p.add_argument("--weeks", type=int, default=8)
    p.add_argument("--export", action="store_true")
    p.add_argument("--delete", action="store_true")
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--chart", default=None,
                   choices=["load", "duration_min", "distance_km"],
                   help="print an SVG chart of weekly totals")

    p = sub.add_parser("sync", help="device document sync")
    p.add_argument("project")
    p.add_argument("--device", default="")
    p.add_argument("--document", default="")
    p.add_argument("--base", type=int, default=0)
    p.add_argument("--payload", default="")
    p.add_argument("--op", default="")
    p.add_argument("--resolution", default="", choices=["", "server", "client"])
    p.add_argument("--revoke", action="store_true")
    p.add_argument("--queue", action="store_true",
                   help="store the write in the offline outbox instead of sending it")
    p.add_argument("--flush", action="store_true",
                   help="try to apply every queued write")
    p.add_argument("--outbox", action="store_true", help="list queued writes")
    p.add_argument("--retry", default="", metavar="OP_ID",
                   help="return a conflicted or rejected write to the queue")
    p.add_argument("--discard", default="", metavar="OP_ID")
    p.add_argument("--issue-token", action="store_true",
                   help="mint a device token (shown once)")
    p.add_argument("--revoke-token", action="store_true",
                   help="revoke the device token")
    p.add_argument("--device-status", action="store_true",
                   help="print the device registration and token state")
    p.add_argument("--device-token", default="",
                   help="token of the device performing the write")
    p.add_argument("--encrypt-at-rest", action="store_true",
                   help="encrypt stored documents with OSIRIS_SYNC_KEY")
    p.add_argument("--rotate-key", action="store_true",
                   help="re-encrypt every stored payload from OSIRIS_SYNC_KEY_OLD"
                        " to OSIRIS_SYNC_KEY")
    p.add_argument("--dry-run", action="store_true",
                   help="with --rotate-key: report what would change")

    p = sub.add_parser("ecosystem",
                       help="project domains: manifests, registry and task policy")
    p.add_argument("--list", action="store_true", help="registered domains")
    p.add_argument("--show", default="", metavar="DOMAIN")
    p.add_argument("--register", default="", metavar="MANIFEST_OR_DIR",
                   help="register one osiris.project.json or a directory of them")
    p.add_argument("--replace", action="store_true",
                   help="update an already registered domain")
    p.add_argument("--remove", default="", metavar="DOMAIN")
    p.add_argument("--check", default="", metavar="DOMAIN",
                   help="ask whether a task is allowed in this domain")
    p.add_argument("--kind", default="analysis")
    p.add_argument("--payload", default="", help="JSON payload for --check")
    p.add_argument("--report", action="store_true")

    p = sub.add_parser("sync-entities",
                       help="publish, pull or import project entities as sync documents")
    p.add_argument("project")
    p.add_argument("--device", default="", help="device id performing the write")
    p.add_argument("--publish", action="store_true",
                   help="write the live entities as documents")
    p.add_argument("--status", action="store_true",
                   help="compare live entities with the published documents")
    p.add_argument("--document", default="", help="limit the pull to one document")
    p.add_argument("--import-task", default="", metavar="DOC_ID",
                   help="create the task described by this document")
    p.add_argument("--base", type=int, default=0)
    p.add_argument("--op", default="")
    p.add_argument("--payload", default="", help="JSON body for --import-task")
    p.add_argument("--device-token", default="",
                   help="token of the device performing the write")

    p = sub.add_parser("scan-secrets",
                       help="scan files for credentials (values are redacted)")
    p.add_argument("paths", nargs="*", default=[])
    p.add_argument("--root", default=".",
                   help="root used for relative paths in the report")

    p = sub.add_parser("calculate",
                       help="evaluate an expression with units, e.g. \"10 kg * 9.81 m/s^2\"")
    p.add_argument("expression")
    p.add_argument("--to", default="", help="restate the result in this unit")
    p.add_argument("--project", default=None,
                   help="record the result as a calculation claim in this project")
    p.add_argument("--method", default="", help="how the calculation was performed")

    p = sub.add_parser("convert", help="convert a value between compatible units")
    p.add_argument("value", type=float)
    p.add_argument("source")
    p.add_argument("target")

    p = sub.add_parser("claim", help="add, list or verify a typed claim")
    p.add_argument("project")
    p.add_argument("--add", default=None)
    p.add_argument("--kind", default=None,
                   choices=["fact", "sourced", "calculation", "hypothesis",
                            "suggestion"], help="claim kind (default: fact)")
    p.add_argument("--source-url", default="")
    p.add_argument("--source-date", default="")
    p.add_argument("--method", default="")
    p.add_argument("--input", action="append", default=[])
    p.add_argument("--confidence", type=float, default=0.0)
    p.add_argument("--verify", type=int, default=None)
    p.add_argument("--by", default="operator")
    p.add_argument("--evidence", default="")

    p = sub.add_parser("dashboard",
                       help="the whole fleet: per-project state, history and"
                            " every attention item in one view")
    p.add_argument("--projects", default="",
                   help="comma separated; every registered project by default")
    p.add_argument("--budget", type=float, default=None)
    p.add_argument("--currency", default="RUB")
    p.add_argument("--history-days", type=int, default=7)
    p = sub.add_parser("snapshot",
                       help="store the fleet's condensed state, or inspect the"
                            " stored series")
    p.add_argument("--projects", default="")
    p.add_argument("--budget", type=float, default=None)
    p.add_argument("--currency", default="RUB")
    p.add_argument("--list", action="store_true", help="list stored snapshots")
    p.add_argument("--verify", action="store_true",
                   help="recompute every digest and its link")
    p.add_argument("--prune-days", type=float, default=None,
                   help="drop snapshots older than this many days")
    p.add_argument("--days", type=int, default=None,
                   help="window for --list, in days")
    p = sub.add_parser("trend",
                       help="stored snapshots over a window and what changed")
    p.add_argument("--project", default="")
    p.add_argument("--days", type=int, default=30)
    p = sub.add_parser("overview",
                       help="one project's queue, approvals, money, ontology,"
                            " retention and consent in a single view")
    p.add_argument("project")
    p.add_argument("--budget", type=float, default=None)
    p.add_argument("--currency", default="RUB")
    p.add_argument("--days", type=int, default=365)
    p = sub.add_parser("budget",
                       help="recorded spend, booked costs and remaining budget")
    p.add_argument("project")
    p.add_argument("--budget", type=float, default=None)
    p.add_argument("--currency", default="RUB")
    p.add_argument("--text", action="store_true")

    p = sub.add_parser("backup", help="write a verified database backup")
    p.add_argument("--dest", required=True, help="backup directory")
    p.add_argument("--label", default="")

    p = sub.add_parser("reconcile",
                       help="replay the audit log and compare it with stored state")
    p.add_argument("--project", default=None,
                   help="project to check; default is every project")

    p = sub.add_parser("verify-backup", help="verify a backup against its manifest")
    p.add_argument("file")

    p = sub.add_parser("restore", help="restore a verified backup over the database")
    p.add_argument("file")
    p.add_argument("--confirm", action="store_true")

    p = sub.add_parser("server",
                       help="serve the HTTP API (needs the optional fastapi/uvicorn extras)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8090)
    p.add_argument("--https-cert", default=None,
                   help="PEM certificate; serve HTTPS instead of HTTP")
    p.add_argument("--https-key", default=None,
                   help="PEM private key, mode 600, used with --https-cert")

    p = sub.add_parser("deploy-check",
                       help="validate the shipped systemd units")
    p.add_argument("--dir", default="deploy")

    p = sub.add_parser("build", help="build a runnable release bundle and manifest")
    p.add_argument("--out", default="dist", help="output directory for the bundle")
    p.add_argument("--no-verify", action="store_true",
                   help="skip running the built bundle")

    p = sub.add_parser("verify-release",
                       help="verify hashes and run a built bundle")
    p.add_argument("--dir", default="dist", help="directory holding the release")

    p = sub.add_parser("verify-run", help="check a stored simulation run manifest")
    p.add_argument("directory")

    p = sub.add_parser("benchmark", help="measure configured providers on a fixed suite")
    p.add_argument("--provider", action="append", default=None,
                   help="benchmark only this provider (repeatable)")

    p = sub.add_parser("clarify", help="questions the human still has to answer")
    p.add_argument("project")

    p = sub.add_parser("decision", help="append a decision with alternatives")
    p.add_argument("project")
    p.add_argument("text")
    p.add_argument("--reason", default="")
    p.add_argument("--alternatives", default="")
    p.add_argument("--rationale", default="")
    p.add_argument("--supersedes", type=int, default=None,
                   help="id of the decision this one replaces")

    p = sub.add_parser("decisions", help="read the decision log, newest first")
    p.add_argument("project")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--standing", action="store_true",
                   help="hide decisions that a later one replaced")

    p = sub.add_parser("answer", help="answer a recorded project question")
    p.add_argument("project")
    p.add_argument("record_id", type=int)
    p.add_argument("--text", default="")

    p = sub.add_parser("export",
                       help="export project memory, or one task with its evidence")
    p.add_argument("project")
    p.add_argument("--task", default="", help="export one task instead")

    p = sub.add_parser("pause", help="pause or resume the runtime")
    p.add_argument("state", choices=["on", "off"])

    p = sub.add_parser("worker", help="drain a project queue with a worker pool")
    p.add_argument("--project", required=True)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--max-tasks", type=int, default=50)
    p.add_argument("--forever", action="store_true",
                   help="poll until the queue stays idle")
    p.add_argument("--goal", default="")
    p.add_argument("--allow-kind", action="append", default=[], metavar="KIND",
                   help="approved task kind for this run; repeatable, default all")

    p = sub.add_parser("github", help="GitHub scopes and approval-gated calls")
    p.add_argument("--project", default="")
    p.add_argument("--grant", action="store_true",
                   help="grant the project access to --repos")
    p.add_argument("--revoke", action="store_true")
    p.add_argument("--repos", default="", help="comma-separated owner/name list")
    p.add_argument("--write", action="store_true",
                   help="allow write operations for this project")
    p.add_argument("--request", default=None, metavar="OPERATION")
    p.add_argument("--run", default=None, metavar="APPROVAL_ID")
    p.add_argument("--operation", default="", metavar="OPERATION")
    p.add_argument("--repo", default="")
    p.add_argument("--params", default="", help="JSON object of operation params")

    p = sub.add_parser("resources",
                       help="host resource snapshot for the database volume")

    p = sub.add_parser("providers", help="show provider health or clear cool-downs")
    p.add_argument("--reset", action="store_true",
                   help="clear failure counters and cool-downs")
    p.add_argument("--name", default=None, help="limit the reset to one provider")
    p.add_argument("--probe", action="store_true",
                   help="call every configured provider once and report the result")

    p = sub.add_parser("vault", help="RSLN vault: health, approvals, seal, open")
    p.add_argument("--status", action="store_true",
                   help="ask the vault which contract it speaks")
    p.add_argument("--request", default="",
                   help="open an approval: vault.seal | vault.open")
    p.add_argument("--project")
    p.add_argument("--purpose", default="")
    p.add_argument("--approval")
    p.add_argument("--in", dest="infile", default="", help="file to seal")
    p.add_argument("--envelope", default="", help="envelope JSON file to open")
    p.add_argument("--out", default="", help="write the result to this file")

    p = sub.add_parser("workspace",
                       help="domain work: a bounded checkout, a patch, tests, evidence")
    p.add_argument("--domain", required=True, metavar="DOMAIN")
    p.add_argument("--task", required=True, metavar="TASK_ID")
    p.add_argument("--project", default="", help="project that receives the evidence")
    p.add_argument("--source", default="",
                   help="local checkout to clone; a remote needs "
                        "OSIRIS_WORKSPACE_ALLOW_REMOTE=1")
    p.add_argument("--patch", default="", metavar="FILE",
                   help="unified diff to apply inside the domain policy")
    p.add_argument("--message", default="", help="commit message for the patch")
    p.add_argument("--no-tests", action="store_true",
                   help="skip the manifest's test commands")
    p.add_argument("--keep", action="store_true",
                   help="keep the checkout instead of removing it")
    p.add_argument("--queue", action="store_true",
                   help="enqueue a domain_change task instead of running it now")
    p.add_argument("--run", action="store_true",
                   help="with --queue, run the project queue afterwards")

    p = sub.add_parser("proposal",
                       help="propose, simulate, accept or reject a change to OSIRIS")
    p.add_argument("--project", required=True)
    p.add_argument("--id", default="")
    p.add_argument("--list", action="store_true")
    p.add_argument("--summary", action="store_true")
    p.add_argument("--propose", action="store_true")
    p.add_argument("--kind", default="self_modification")
    p.add_argument("--title", default="")
    p.add_argument("--rationale", default="")
    p.add_argument("--file", action="append", default=[])
    p.add_argument("--change-summary", default="")
    p.add_argument("--requested-by", default="")
    p.add_argument("--simulate", default="", help="a passing scenario run id")
    p.add_argument("--accept", action="store_true")
    p.add_argument("--reject", action="store_true")
    p.add_argument("--by", default="")
    p.add_argument("--reason", default="")

    p = sub.add_parser("scenario",
                       help="run, list or replay an owner-authored scenario file")
    p.add_argument("--project", required=True)
    p.add_argument("--file", default=None, help="the scenario JSON file")
    p.add_argument("--example", action="store_true",
                   help="write a working example scenario to stdout")
    p.add_argument("--list", action="store_true")
    p.add_argument("--replay", default="")

    p = sub.add_parser("sim", help="run, list or replay a simulation model")
    p.add_argument("--project", required=True)
    p.add_argument("--adapter", default="")
    p.add_argument("--param", action="append", default=[],
                   help="key=value, or key=@file.json for a JSON value")
    p.add_argument("--list", action="store_true")
    p.add_argument("--adapters", action="store_true")
    p.add_argument("--replay", default="")
    p.add_argument("--summary", action="store_true")

    p = sub.add_parser("source", help="keep a source's text for quote checking")
    p.add_argument("--project", required=True)
    p.add_argument("--url", required=True)
    p.add_argument("--title", default="")
    p.add_argument("--kind", default="web")
    p.add_argument("--file", default=None, help="read the text from this file")
    p.add_argument("--text", default=None, help="the text itself")

    p = sub.add_parser("research",
                       help="create, inspect or render a research brief")
    p.add_argument("--project", required=True)
    p.add_argument("--question", default="")
    p.add_argument("--brief", default="")
    p.add_argument("--report", action="store_true")
    p.add_argument("--analyst", action="store_true",
                   help="read the brief as an analyst: bottom line, unknowns, "
                        "next collection steps")
    p.add_argument("--stale-days", type=int, default=90)
    p.add_argument("--list", action="store_true")
    p.add_argument("--sources", action="store_true")

    p = sub.add_parser("finding", help="record a finding with its evidence")
    p.add_argument("--project", required=True)
    p.add_argument("--brief", required=True)
    p.add_argument("--statement", required=True)
    p.add_argument("--kind", default="sourced")
    p.add_argument("--quote", default="")
    p.add_argument("--cite", action="append", default=[])
    p.add_argument("--confidence", type=float, default=None)
    p.add_argument("--basis", default="")
    p.add_argument("--expression", default="")
    p.add_argument("--value", default="")

    p = sub.add_parser("ci", help="read the CI result of a delivered commit")
    p.add_argument("--project", required=True)
    p.add_argument("--repo", required=True)
    p.add_argument("--ref", required=True)

    p = sub.add_parser("overlaps",
                       help="files touched by more than one delivery")
    p.add_argument("--projects", default="")

    p = sub.add_parser("graph",
                       help="submit, inspect or run a cross-project task graph")
    p.add_argument("--file", default="", metavar="NODES.json",
                   help="JSON list of nodes; a dependency may be project:task")
    p.add_argument("--projects", default="",
                   help="comma-separated project ids to inspect or run")
    p.add_argument("--status", action="store_true", help="show the graph")
    p.add_argument("--run", action="store_true",
                   help="dispatch the projects until the graph is terminal")
    p.add_argument("--max-rounds", type=int, default=8)

    p = sub.add_parser("context",
                       help="read or write a project's durable context")
    p.add_argument("--project", required=True)
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    p.add_argument("--delete", default="", metavar="KEY")
    p.add_argument("--show", action="store_true")

    p = sub.add_parser("deliver",
                       help="push an approved branch and open its pull request")
    p.add_argument("--domain", required=True, metavar="DOMAIN")
    p.add_argument("--task", required=True, metavar="TASK_ID")
    p.add_argument("--project", default="",
                   help="project that owns the GitHub scope and the evidence")
    p.add_argument("--source", default="", help="local checkout to clone")
    p.add_argument("--patch", required=True, metavar="FILE",
                   help="unified diff to deliver")
    p.add_argument("--message", default="", help="commit message for the patch")
    p.add_argument("--title", default="", help="pull request title")
    p.add_argument("--body", default="", help="pull request body")
    p.add_argument("--base", default="",
                   help="base branch; defaults to the manifest default branch")
    p.add_argument("--remote", default="",
                   help="push target; defaults to the manifest repository")
    p.add_argument("--purpose", default="deliver a verified domain change")
    p.add_argument("--approval", default="", metavar="ID",
                   help="run this already-approved delivery instead of requesting")
    p.add_argument("--request-only", action="store_true",
                   help="only create the approval, do not push")

    p = sub.add_parser("simulate",
                       help="run end-to-end Brain simulations on temporary databases")
    p.add_argument("--scenario", action="append", default=[],
                   help="scenario name (repeatable); default runs every scenario")
    p.add_argument("--report-dir", default="",
                   help="keep artefacts in this directory instead of a temp dir")

    return parser


def _vault_command(brain: Any, args: Any) -> None:
    """Operator surface for the RSLN vault; it never prints a key."""
    import base64
    from pathlib import Path as _Path

    if args.status:
        _emit(brain.vault_client().health())
        return
    if args.request:
        if not args.project or not args.purpose:
            raise SystemExit("error: --project and --purpose are required")
        _emit(brain.request_vault_action(args.project, args.request, args.purpose))
        return
    if not (args.project and args.purpose and args.approval):
        raise SystemExit("error: --project, --purpose and --approval are required")
    if args.infile:
        plaintext = _Path(args.infile).read_bytes()
        sealed = brain.vault_seal(args.project, args.approval, args.purpose, plaintext)
        if args.out:
            # the envelope alone, so it can be fed back to --envelope later
            _Path(args.out).write_text(json.dumps(sealed["envelope"], indent=2) + "\n",
                                       encoding="utf-8")
            _emit({"written": args.out, "key_id": sealed["envelope"]["key_id"]})
        else:
            _emit(sealed)
        return
    if args.envelope:
        envelope = json.loads(_Path(args.envelope).read_text(encoding="utf-8"))
        if isinstance(envelope.get("envelope"), dict):
            envelope = envelope["envelope"]
        opened = brain.vault_open(args.project, args.approval, args.purpose, envelope)
        _emit({"approval_id": opened["approval_id"], "purpose": args.purpose,
               "plaintext_b64": base64.b64encode(opened["plaintext"]).decode()})
        return
    raise SystemExit("error: pass --status, --request, --in FILE or --envelope FILE")


def _workspace_command(brain: Any, args: Any) -> None:
    """Run one bounded piece of domain work and print its evidence."""
    patch = ""
    if args.patch:
        patch = Path(args.patch).read_text(encoding="utf-8")
        if not args.message:
            raise SystemExit("error: --patch needs a --message for the commit")
    project = args.project or f"domain-{args.domain}"
    if project not in {row["project_id"] for row in brain.store.list_projects()}:
        brain.store.create_project(project, f"{args.domain} domain work")
    if args.queue:
        _emit(_queue_domain_change(brain, project, args, patch))
        return
    evidence = brain.run_domain_task(
        project, args.domain, args.task,
        source=args.source or None, patch=patch or None,
        message=args.message or None, run_tests=not args.no_tests,
        keep=args.keep)
    _emit(evidence)


def _graph_command(brain: Any, args: Any) -> None:
    projects = _csv(args.projects) or None
    if args.file:
        nodes = json.loads(Path(args.file).read_text(encoding="utf-8"))
        if not isinstance(nodes, list):
            raise ValueError("--file must hold a JSON list of nodes")
        _emit(brain.submit_task_graph(nodes))
        return
    if args.run:
        if not projects:
            raise ValueError("--run needs --projects")
        _emit(brain.run_graph(projects, max_rounds=args.max_rounds))
        return
    _emit(brain.task_graph(projects))


def _context_command(brain: Any, args: Any) -> None:
    if args.set:
        written = []
        for item in args.set:
            key, sep, value = item.partition("=")
            if not sep:
                raise ValueError("--set needs KEY=VALUE")
            written.append(brain.set_context(args.project, key, value))
        _emit({"project_id": args.project, "written": written})
        return
    if args.delete:
        _emit(brain.delete_context(args.project, args.delete))
        return
    _emit(brain.get_context(args.project))


def _deliver_command(brain: Any, args: Any) -> None:
    """Request, then run, the one delivery a human approved."""
    project = args.project or f"domain-{args.domain}"
    if project not in {row["project_id"] for row in brain.store.list_projects()}:
        brain.store.create_project(project, f"{args.domain} domain delivery")
    if args.approval:
        _emit(brain.run_delivery(project, args.approval))
        return
    patch = Path(args.patch).read_text(encoding="utf-8")
    if not args.message:
        raise SystemExit("error: --patch needs a --message for the commit")
    if not args.title:
        raise SystemExit("error: a delivery needs --title for the pull request")
    request = brain.request_delivery(
        project, args.domain, args.task, purpose=args.purpose,
        title=args.title, body=args.body, base=args.base or None,
        source=args.source or None, patch=patch, message=args.message,
        push_remote=args.remote or None)
    if args.request_only:
        _emit(request)
        return
    _emit({"request": request,
           "next": f"approve {request['approval_id']}, then run "
                   f"deliver --approval {request['approval_id']}"})


def _queue_domain_change(brain: Any, project: str, args: Any, patch: str) -> dict:
    """Put the same work on the queue, where leases, retries and verification live."""
    if not patch:
        raise SystemExit("error: --queue needs --patch to know what to change")
    payload = {"domain": args.domain, "patch": patch,
               "message": args.message, "run_tests": not args.no_tests,
               "keep": args.keep}
    if args.source:
        payload["source"] = args.source
    task = brain.store.add_task(project, args.task, "domain_change",
                                f"change {args.domain} in a bounded workspace",
                                payload)
    queued = {"task_id": task["task_id"], "status": task["status"],
              "kind": task["kind"], "project_id": project}
    if args.run:
        queued["run"] = brain.run(project)
        queued["task"] = brain.store.get_task(project, args.task)
    return queued


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "simulate":
        from . import simulation

        root = Path(args.report_dir) if args.report_dir else None
        try:
            if args.scenario:
                results = [simulation.run_scenario(name, root)
                           for name in args.scenario]
                report = {"ok": all(item.ok for item in results),
                          "scenarios": [item.to_dict() for item in results]}
            else:
                report = simulation.run_all(root)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if root is not None:
            paths = simulation.write_run(
                root, report, command="python -m implementations.brain simulate")
            report = {**report, "artifacts": {name: str(path)
                                              for name, path in paths.items()}}
        _emit(report)
        return 0 if report["ok"] else 1
    if args.command == "server":
        return _serve(args)
    if args.command == "deploy-check":
        report = validate_units(Path(args.dir))
        _emit(report)
        return 0 if report["ok"] else 1
    if args.command == "build":
        try:
            payload = release(Path(args.out), verify=not args.no_verify)
        except ReleaseError as exc:
            _emit({"ok": False, "error": str(exc)})
            return 1
        _emit(payload)
        return 0 if (payload["verification"] is None
                     or payload["verification"]["ok"]) else 1
    if args.command == "verify-release":
        try:
            report = verify_release(Path(args.dir))
        except ReleaseError as exc:
            _emit({"ok": False, "error": str(exc)})
            return 1
        _emit(report)
        return 0 if report["ok"] and report["ran"] else 1
    if args.command == "verify-run":
        from . import simulation

        result = simulation.verify_run(Path(args.directory))
        _emit(result)
        return 0 if result["ok"] else 1
    brain = _brain(args)
    try:
        if args.command == "init":
            _emit(brain.ensure_project(args.project, args.name))
        elif args.command == "goal":
            _emit(brain.submit_goal(args.project, args.goal,
                                    use_model=not args.no_model,
                                    idempotency_key=args.idempotency_key,
                                    domain=args.domain))
        elif args.command == "run":
            _emit(brain.run(args.project, max_parallel=args.max_parallel,
                            max_tasks=args.max_tasks))
        elif args.command == "work":
            runtime = BrainRuntime(brain, interval_sec=args.interval,
                                   stop_file=args.stop_file,
                                   cycle_audit=not args.quiet_cycles,
                                   allowed_kinds=_kinds(args.allow_kind),
                                   snapshot_every_sec=args.snapshot_every)
            restore = _install_stop_handlers(runtime)
            progress = Progress()
            progress.ready("work: " + ",".join(args.project))
            try:
                reports = runtime.run_forever(
                    args.project, max_cycles=args.cycles,
                    max_seconds=args.seconds,
                    on_cycle=lambda _report: progress.beat())
            finally:
                restore()
                progress.stop(runtime.status().get("stop_reason", ""))
            _emit({"cycles": [report.to_dict() for report in reports],
                   "status": runtime.status()})
        elif args.command == "status":
            _emit(brain.project_status(args.project))
        elif args.command == "metrics":
            if args.prom:
                sys.stdout.write(monitoring.prometheus(
                    brain, [args.project] if args.project else None))
            elif args.project:
                _emit(brain.metrics(args.project))
            else:
                _emit(monitoring.snapshot(brain))
        elif args.command == "tasks":
            _emit({"items": brain.store.list_tasks(args.project, status=args.status)})
        elif args.command == "approvals":
            _emit({"items": brain.store.list_approvals(args.project, status=args.status)})
        elif args.command == "approve":
            if args.request:
                _emit(brain.request_gated_action(
                    args.project, args.request,
                    json.loads(args.details or "{}"),
                    required_approvals=args.quorum,
                    approval_id=args.approval_id))
            elif args.votes:
                if not args.approval_id:
                    raise ValueError("--votes requires an approval id")
                _emit({"approval_id": args.approval_id,
                       "votes": brain.approval_votes(args.project,
                                                     args.approval_id)})
            else:
                if not args.approval_id:
                    raise ValueError("an approval id is required")
                _emit(brain.approve(args.project, args.approval_id, not args.deny,
                                    args.by, args.note))
        elif args.command == "spec":
            if args.goal is not None:
                _emit(brain.draft_spec(args.project, args.goal))
            elif args.apply:
                _emit(brain.apply_spec(args.project, args.apply))
            elif args.criterion:
                evidence = json.loads(args.evidence) if args.evidence else {}
                _emit(brain.satisfy_criterion(args.project, args.criterion,
                                              evidence=evidence,
                                              met=not args.failed, note=args.note))
            elif args.coverage:
                _emit(brain.spec_coverage(args.project))
            elif args.markdown:
                print(brain.spec_report(args.project))
            elif args.list:
                _emit({"items": brain.spec_drafts(args.project)})
            elif args.draft and (args.drop or args.add or args.retitle):
                update: dict[str, dict[str, str]] = {}
                for pair in args.retitle:
                    key, sep, text = pair.partition("=")
                    if not sep or not key.strip():
                        raise ValueError(f"expected key=text, got {pair!r}")
                    update.setdefault(key.strip(), {})["title"] = text
                added = [json.loads(args.add)] if args.add else []
                _emit(brain.edit_spec_draft(args.project, args.draft, add=added,
                                            update=update, drop=args.drop))
            elif args.draft:
                _emit(brain.get_spec_draft(args.project, args.draft))
            elif args.record_id is not None and args.set_status:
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
        elif args.command == "knowledge":
            if not args.pack:
                _emit({"packs": brain.knowledge_packs()})
            elif not args.value:
                _emit(brain.knowledge_pack(args.pack))
            else:
                values = {}
                for item in args.value:
                    key, _, value = item.partition("=")
                    values[key.strip()] = value.strip()
                _emit(brain.calculate_from_pack(args.project, args.pack, values,
                                                title=args.title,
                                                notebook_id=args.id))

        elif args.command == "notebook":
            if args.step:
                _emit(brain.create_notebook(args.project, args.title,
                                            _parse_steps(args.step), args.id))
            elif args.run:
                _emit(brain.run_notebook(args.project, args.run))
            elif args.show:
                if args.markdown:
                    print(brain.notebook_markdown(args.project, args.show))
                else:
                    _emit(brain.notebook.get(args.project, args.show))
            else:
                _emit(brain.list_notebooks(args.project))

        elif args.command == "dialogue":
            if args.ask:
                _emit(brain.ask_human(args.project, args.ask, because=args.because,
                                      options=_parse_options(args.option)))
            elif args.answer:
                _emit(brain.answer_human(args.project, args.answer, args.text,
                                         chosen=args.choose, reason=args.reason))
            else:
                _emit(brain.dialogue_threads(args.project))

        elif args.command == "report":
            if args.save:
                _emit(brain.deliverable(args.project, save=True))
            elif args.markdown:
                print(render_markdown(brain.progress_report(args.project)), end="")
            else:
                _emit(brain.progress_report(args.project))
        elif args.command == "catalog":
            if args.register:
                entrypoint = tuple(shlex.split(args.entrypoint)) if args.entrypoint else ()
                _emit(brain.register_capability(Capability(
                    name=args.register, kind=args.kind or "tool",
                    version=args.version, license=args.license_name,
                    source_url=args.source_url, entrypoint=entrypoint,
                    description=args.description,
                    confidence=args.confidence,
                    evaluated_at=args.evaluated_at)))
            elif args.request_trial:
                if not args.project:
                    raise ValueError("--project is required to request a trial")
                _emit(brain.request_capability_trial(args.project,
                                                     args.request_trial))
            elif args.run_trial:
                if not args.project:
                    raise ValueError("--project is required to run a trial")
                _emit(brain.run_capability_trial(args.project, args.run_trial))
            elif args.discover:
                _emit(brain.discover_capabilities(args.discover))
            elif args.models:
                _emit(brain.provider_models(args.models))
            elif args.discover_provider:
                _emit(brain.discover_provider_models(
                    args.discover_provider, license_name=args.license_name,
                    price_model=args.price_model,
                    monthly_cost_usd=args.monthly_cost,
                    quota_note=args.quota_note))
            elif args.sync_reliability is not None:
                _emit(brain.sync_model_reliability(args.sync_reliability or None))
            elif args.refresh:
                providers = ([args.discover_provider] if args.discover_provider
                             else None)
                _emit(brain.refresh_catalogue(
                    license_name=args.license_name, providers=providers,
                    price_model=args.price_model,
                    monthly_cost_usd=args.monthly_cost,
                    quota_note=args.quota_note))
            elif args.assess:
                _emit(brain.assess_capability(args.assess))
            elif args.approve:
                _emit(brain.approve_capability(args.approve, note=args.note))
            else:
                _emit({"capabilities": brain.capabilities(kind=args.kind,
                                                          status=args.status),
                       "summary": brain.catalog.summary()})
        elif args.command == "tool":
            if args.register:
                _emit(brain.register_tool(ToolSpec(
                    name=args.register, description=args.description,
                    argv=tuple(shlex.split(args.argv)),
                    actions=_csv(args.actions, "run"),
                    projects=_csv(args.projects, "*"),
                    parameters=_csv(args.parameters),
                    requires_approval=not args.no_approval,
                    timeout_seconds=args.timeout)))
            elif args.request:
                if not args.project:
                    raise ValueError("--project is required to request a tool run")
                values = {}
                for pair in (part for part in args.values.split(",") if part):
                    key, _, value = pair.partition("=")
                    values[key.strip()] = value.strip()
                _emit(brain.request_tool_run(args.project, args.request,
                                             values=values))
            elif args.run:
                if not args.project:
                    raise ValueError("--project is required to run a tool")
                _emit(brain.run_tool(args.project, args.run))
            elif args.delete:
                brain.delete_tool(args.delete)
                _emit({"deleted": args.delete})
            else:
                _emit({"tools": brain.tools_list()})
        elif args.command == "worker":
            from .worker import WorkerPool

            pool = WorkerPool(brain.dispatcher, args.project,
                              workers=args.workers, goal=args.goal,
                              allowed_kinds=_kinds(args.allow_kind))
            if args.forever:
                _emit(pool.run_forever(max_cycles=args.max_tasks).to_dict())
            else:
                _emit(pool.run_until_idle(max_rounds=args.max_tasks).to_dict())
        elif args.command == "github":
            if not args.project:
                raise ValueError("--project is required")
            if args.grant:
                _emit(brain.grant_github(args.project, _csv(args.repos),
                                         write=args.write))
            elif args.revoke:
                _emit(brain.revoke_github(args.project))
            elif args.request:
                _emit(brain.request_github(args.project, args.request, args.repo,
                                           params=json.loads(args.params or "{}")))
            elif args.run:
                _emit(brain.run_github(args.project, args.run,
                                       operation=args.operation, repo=args.repo,
                                       params=json.loads(args.params or "{}")))
            else:
                scope = brain.github.scopes.get(args.project)
                _emit({"project_id": args.project,
                       "scope": scope.to_dict() if scope else None})
        elif args.command == "resources":
            _emit(brain.resources().to_dict())
        elif args.command == "ontology":
            if not args.project:
                raise ValueError("--project is required for ontology")
            if args.define_type:
                _emit(brain.ontology_define_object_type(
                    args.project, args.define_type,
                    _parse_property_specs(args.prop),
                    description=args.description))
            elif args.define_link:
                _emit(brain.ontology_define_link_type(
                    args.project, args.define_link, args.from_type,
                    args.to_type, description=args.description))
            elif args.define_action:
                _emit(brain.ontology_define_action(
                    args.project, args.define_action, args.target,
                    description=args.description,
                    requires_approval=not args.no_approval,
                    required_purpose=args.purpose))
            elif args.put:
                if not args.type or not args.key:
                    raise ValueError("--put needs --type and --key")
                spec = {item["type_name"]: item["properties"] for item in
                        brain.ontology_object_types(args.project)}
                if args.type not in spec:
                    raise ValueError(f"object type {args.type!r} is not defined")
                _emit(brain.ontology_put_object(
                    args.project, args.type, args.key,
                    _coerce_values(spec[args.type], args.set),
                    markings=args.marking, source_id=args.source,
                    merge=args.merge))
            elif args.delete:
                _emit(brain.ontology_delete_object(
                    args.project, args.object, confirm=args.confirm))
            elif args.link_objects:
                _emit(brain.ontology_link_objects(
                    args.project, args.link_objects, args.from_object,
                    args.to_object))
            elif args.register_source:
                _emit(brain.ontology_register_source(
                    args.project, args.register_source, args.kind,
                    description=args.description))
            elif args.grant_marking:
                _emit(brain.ontology_grant_marking(args.project,
                                                   args.grant_marking))
            elif args.revoke_marking:
                _emit(brain.ontology_revoke_marking(args.project,
                                                    args.revoke_marking))
            elif args.apply:
                if not args.object:
                    raise ValueError("--apply needs --object")
                spec = {item["type_name"]: item["properties"] for item in
                        brain.ontology_object_types(args.project)}
                target = brain.ontology_object(args.project, args.object)
                _emit(brain.ontology_apply_action(
                    args.project, args.apply, args.object,
                    _coerce_values(spec[target["type_name"]], args.set),
                    approval_id=args.approval or None,
                    requested_by=args.requested_by))
            elif args.define_function:
                if not args.target or not args.expression:
                    raise ValueError("--define-function needs --target and"
                                     " --expression")
                _emit(brain.ontology_define_function(
                    args.project, args.define_function, args.target,
                    json.loads(args.expression),
                    description=args.description))
            elif args.delete_function:
                _emit(brain.ontology_delete_function(args.project,
                                                     args.delete_function))
            elif args.functions:
                _emit({"functions": brain.ontology_functions(args.project)})
            elif args.compute:
                if not args.object:
                    raise ValueError("--compute needs --object")
                _emit(brain.ontology_compute(args.project, args.compute,
                                             args.object))
            elif args.types:
                _emit({"object_types": brain.ontology_object_types(
                    args.project)})
            elif args.link_types:
                _emit({"link_types": brain.ontology_link_types(args.project)})
            elif args.actions:
                _emit({"actions": brain.ontology_actions(args.project)})
            elif args.object:
                _emit(brain.ontology_object(args.project, args.object))
            elif args.search:
                _emit(brain.ontology_search(args.project, args.search,
                                            type_name=args.type or None))
            elif args.traverse:
                _emit(brain.ontology_traverse(
                    args.project, args.traverse,
                    link_name=args.link or None, depth=args.depth))
            elif args.links:
                _emit({"links": brain.ontology_links(
                    args.project, args.object or None)})
            elif args.lineage:
                _emit(brain.ontology_lineage(args.project))
            elif args.markings:
                _emit({"markings": brain.ontology_markings(args.project)})
            else:
                _emit(brain.ontology_summary(args.project))
        elif args.command == "money":
            if not args.project:
                raise ValueError("--project is required for money")
            booked = [(kind, getattr(args, kind)) for kind in
                      ("revenue", "expense", "infrastructure")
                      if getattr(args, kind) is not None]
            if args.delete:
                _emit(brain.delete_money_entries(args.project,
                                                 confirm=args.confirm))
            elif booked:
                _emit({"project_id": args.project, "entries": [
                    brain.record_money(args.project, kind, amount,
                                       currency=args.currency, note=args.note,
                                       occurred=args.at)
                    for kind, amount in booked]})
            else:
                _emit(brain.money_statement(args.project, since=args.since))
        elif args.command == "retention":
            if args.policies:
                _emit(brain.retention_policies())
            elif not args.project:
                raise ValueError("--project is required for retention")
            elif args.apply:
                _emit(brain.retention_apply(args.project, args.days,
                                            confirm=args.confirm,
                                            archive_dir=args.archive or None))
            else:
                _emit(brain.retention_plan(args.project, args.days))
        elif args.command == "eva":
            if not args.project:
                raise ValueError("--project is required for eva")
            if args.grant:
                _emit(brain.eva_consent(args.project, args.grant, grant=True,
                                        scope=args.scope))
            elif args.revoke:
                _emit(brain.eva_consent(args.project, args.revoke, revoke=True))
            elif args.consent:
                _emit(brain.eva_consent(args.project))
            elif args.log:
                kind, value, unit = args.log
                _emit(brain.record_health_observation(args.project, {
                    "kind": kind, "value": float(value), "unit": unit,
                    "measured_at": args.at or datetime.now(timezone.utc).isoformat(),
                    "source": args.source, "quality": args.quality,
                    "note": args.note}))
            elif args.timeline is not None:
                _emit(brain.health_timeline(args.project,
                                            kind=args.timeline or None))
            elif args.summary:
                _emit(brain.health_summary(args.project, args.summary))
            elif args.ask:
                _emit(brain.ask_eva(args.project, args.ask))
            elif args.import_path:
                _emit(brain.import_health_samples(
                    args.project, _read_export(args.import_path),
                    dry_run=args.dry_run))
            elif args.audit:
                _emit({"project_id": args.project,
                       "audit": brain.eva_audit(args.project)})
            elif args.export:
                _emit(brain.eva_export(args.project))
            elif args.delete:
                _emit(brain.eva_delete(args.project, confirm=args.confirm))
            elif any(value is not None for value in (
                    args.name, args.language, args.voice, args.warmth,
                    args.initiative, args.memory_preference)):
                _emit(brain.configure_eva(
                    args.project, name=args.name, language=args.language,
                    voice=args.voice, warmth=args.warmth,
                    initiative=args.initiative,
                    memory_preference=args.memory_preference))
            else:
                _emit(brain.eva_profile(args.project))
        elif args.command == "fitness":
            if not args.project:
                raise ValueError("--project is required for fitness: the module"
                                 " is opt-in and needs a consent scope")
            if args.chart:
                print(brain.training_chart(args.project, args.athlete,
                                           metric=args.chart,
                                           weeks=args.weeks))
            elif args.delete:
                _emit(brain.delete_training(args.project, args.athlete,
                                            confirm=args.confirm))
            elif args.date:
                _emit({"session_id": brain.log_training(
                    args.project, args.athlete, args.date, args.kind,
                    args.minutes, distance_km=args.distance, load=args.load,
                    notes=args.notes)})
            elif args.export:
                brain.companion.require(args.project, "fitness_reading")
                print(brain.journal.export_csv(args.athlete), end="")
            else:
                _emit(brain.training_summary(args.project, args.athlete,
                                             weeks=args.weeks))
        elif args.command == "sync":
            device_token = args.device_token or None
            if args.device_status or args.issue_token or args.revoke_token:
                if not args.device:
                    raise SystemExit("--device is required for token operations")
                if args.issue_token:
                    _emit(brain.issue_device_token(args.project, args.device))
                elif args.revoke_token:
                    _emit(brain.revoke_device_token(args.project, args.device))
                else:
                    _emit(brain.sync.device_status(args.device))
            elif args.encrypt_at_rest:
                _emit(brain.sync.encrypt_at_rest())
            elif args.rotate_key:
                _emit(brain.sync_rotate_key(dry_run=args.dry_run))
            elif args.outbox:
                _emit({"pending": brain.outbox.pending(args.device or None)})
            elif args.flush:
                _emit(brain.outbox.flush(brain.sync, device_id=args.device or None,
                                         token=device_token))
            elif args.retry:
                _emit(brain.outbox.retry(args.retry))
            elif args.discard:
                _emit(brain.outbox.discard(args.discard))
            elif args.queue:
                _emit(brain.outbox.enqueue(
                    args.project, args.document, args.device,
                    base_revision=args.base,
                    payload=json.loads(args.payload or "null"),
                    op_id=args.op or None))
            elif not args.device:
                _emit({"documents": brain.sync.list_documents(args.project)})
            elif args.revoke:
                _emit(brain.sync.revoke_device(args.device))
            elif args.resolution:
                _emit(brain.sync.resolve(args.project, args.document, args.device,
                                         op_id=args.op,
                                         resolution=args.resolution,
                                         token=device_token).to_dict())
            elif args.payload:
                _emit(brain.sync.apply(
                    args.project, args.document, args.device,
                    base_revision=args.base,
                    payload=json.loads(args.payload), op_id=args.op,
                    token=device_token).to_dict())
            else:
                _emit(brain.sync.register_device(args.device, args.project))
        elif args.command == "vault":
            _vault_command(brain, args)
        elif args.command == "workspace":
            _workspace_command(brain, args)
        elif args.command == "deliver":
            _deliver_command(brain, args)
        elif args.command == "proposal":
            if args.summary:
                _emit(brain.proposal_summary(args.project))
            elif args.list:
                _emit({"items": brain.list_proposals(args.project)})
            elif args.propose:
                _emit(brain.propose_change(
                    args.project, args.kind, args.title, args.rationale,
                    args.file, change_summary=args.change_summary,
                    requested_by=args.requested_by))
            elif args.id and args.simulate:
                _emit(brain.simulate_proposal(args.project, args.id, args.simulate))
            elif args.id and args.accept:
                _emit(brain.accept_proposal(args.project, args.id, accepted_by=args.by))
            elif args.id and args.reject:
                _emit(brain.reject_proposal(args.project, args.id,
                                            rejected_by=args.by, reason=args.reason))
            elif args.id:
                _emit(brain.get_proposal(args.project, args.id))
            else:
                raise ValueError("proposal needs --propose, --list, --summary or --id")
        elif args.command == "scenario":
            if args.example:
                from .sim_scenarios import EXAMPLE_SCENARIO

                print(json.dumps(EXAMPLE_SCENARIO, ensure_ascii=False, indent=2))
            elif args.replay:
                _emit(brain.replay_scenario(args.project, args.replay))
            elif args.list:
                _emit({"runs": brain.scenario_runs(args.project)})
            elif args.file:
                _emit(brain.run_scenario(args.project, Path(args.file)))
            else:
                raise ValueError("scenario needs --file, --list, --replay or --example")
        elif args.command == "sim":
            if args.adapters:
                _emit({"adapters": brain.simulation_adapters()})
            elif args.summary:
                _emit(brain.simulation_summary(args.project))
            elif args.replay:
                _emit(brain.replay_simulation(args.project, args.replay))
            elif args.list:
                _emit({"runs": brain.simulation_runs(args.project)})
            elif args.adapter:
                _emit(brain.run_simulation(args.project, args.adapter,
                                           _params(args.param)))
            else:
                raise ValueError("sim needs --adapter, --list, --adapters,"
                                 " --summary or --replay")
        elif args.command == "source":
            _emit(brain.research_source(
                args.project, args.url, title=args.title, kind=args.kind,
                content=args.text, path=args.file))
        elif args.command == "research":
            if args.sources:
                _emit({"sources": brain.research_sources(args.project)})
            elif args.list:
                _emit({"briefs": brain.research_briefs(args.project)})
            elif args.brief:
                if args.analyst:
                    _emit(brain.analyst_brief(args.project, args.brief,
                                              stale_days=args.stale_days))
                elif args.report:
                    print(brain.research_report(args.project, args.brief))
                else:
                    _emit(brain.research_brief(args.project, args.brief))
            elif args.question:
                _emit(brain.create_research_brief(args.project, args.question))
            else:
                raise ValueError("research needs --question, --brief, --list or --sources")
        elif args.command == "finding":
            _emit(brain.add_research_finding(
                args.project, args.brief, args.statement, kind=args.kind,
                quote=args.quote, cite=args.cite, confidence=args.confidence,
                basis=args.basis, expression=args.expression, value=args.value))
        elif args.command == "ci":
            _emit(brain.collect_ci_evidence(args.project, args.repo, args.ref))
        elif args.command == "overlaps":
            _emit(brain.delivery_overlaps(_csv(args.projects) or None))
        elif args.command == "graph":
            _graph_command(brain, args)
        elif args.command == "context":
            _context_command(brain, args)
        elif args.command == "ecosystem":
            if args.register:
                target = Path(args.register)
                if target.is_dir():
                    _emit(brain.register_project_domains(target, replace=args.replace))
                else:
                    _emit(brain.register_domain(target, replace=args.replace))
            elif args.remove:
                _emit(brain.remove_domain(args.remove))
            elif args.check:
                _emit(brain.check_domain_task(
                    args.check, args.kind, json.loads(args.payload or "{}")))
            elif args.show:
                _emit(brain.domain(args.show))
            elif args.report:
                _emit(brain.domain_report())
            else:
                _emit({"domains": brain.domains()})
        elif args.command == "sync-entities":
            if args.import_task:
                op_id = args.op or f"import:{args.import_task}:{args.base + 1}"
                _emit(brain.sync_import(
                    args.project, args.import_task, args.device,
                    base_revision=args.base, op_id=op_id,
                    payload=json.loads(args.payload) if args.payload else None,
                    device_token=args.device_token or None))
            elif args.publish:
                if not args.device:
                    raise SystemExit("--device is required to publish")
                _emit(brain.sync_publish(args.project, args.device,
                                         device_token=args.device_token or None))
            elif args.status:
                _emit(brain.sync_entity_status(args.project))
            else:
                doc_ids = [args.document] if args.document else None
                _emit(brain.sync_entities(args.project, doc_ids=doc_ids))
        elif args.command == "backup":
            _emit(create_backup(brain.config.sqlite_path, args.dest,
                                label=args.label))
        elif args.command == "reconcile":
            report = (reconcile(brain.store, args.project) if args.project
                      else reconcile_all(brain.store))
            _emit(report)
            return 0 if report["ok"] else 1
        elif args.command == "verify-backup":
            _emit(verify_backup(args.file))
        elif args.command == "restore":
            _emit(restore_backup(args.file, brain.config.sqlite_path,
                                 confirm=args.confirm))
        elif args.command == "scan-secrets":
            root = Path(args.root).resolve()
            targets = [Path(item) for item in args.paths] or [root]
            report = scan_paths(targets, root=root)
            _emit(report.to_dict())
            return 0 if report.ok else 1
        elif args.command == "calculate":
            quantity = evaluate(args.expression)
            if args.to:
                quantity = quantity.to(args.to)
            result = {"value": quantity.value, "unit": quantity.unit.symbol,
                      "expression": args.expression}
            if args.project:
                result["claim_id"] = brain.add_claim(
                    args.project, f"{args.expression} = {quantity.value:g} "
                                  f"{quantity.unit.symbol}",
                    kind="calculation",
                    method=args.method or f"brain calculate {args.expression}",
                    inputs=[args.expression])
            _emit(result)
        elif args.command == "convert":
            converted = Quantity.of(args.value, args.source).to(args.target)
            _emit({"value": converted.value, "unit": converted.unit.symbol})
        elif args.command == "claim":
            if args.add:
                claim_id = brain.add_claim(
                    args.project, args.add, kind=args.kind or "fact",
                    source_url=args.source_url, source_date=args.source_date,
                    method=args.method, inputs=tuple(args.input),
                    confidence=args.confidence)
                _emit({"claim_id": claim_id})
            elif args.verify is not None:
                _emit(brain.verify_claim(args.project, args.verify,
                                         by=args.by, evidence=args.evidence))
            else:
                _emit({"claims": brain.list_claims(args.project, kind=args.kind
                                                   if args.kind else None),
                       "summary": brain.claim_summary(args.project)})
        elif args.command == "dashboard":
            chosen = [item.strip() for item in args.projects.split(",")
                      if item.strip()] or None
            _emit(monitoring.dashboard(brain, chosen, budget=args.budget,
                                       currency=args.currency,
                                       history_days=args.history_days))
        elif args.command == "snapshot":
            if args.verify:
                _emit(monitoring.verify_captures(brain))
            elif args.prune_days is not None:
                _emit(monitoring.prune_captures(brain,
                                                keep_days=args.prune_days))
            elif args.list:
                _emit({"snapshots": monitoring.captures(
                    brain, days=args.days, limit=1000),
                    "status": monitoring.captures_status(brain)})
            else:
                chosen = [item.strip() for item in args.projects.split(",")
                          if item.strip()] or None
                _emit(monitoring.capture(brain, chosen, budget=args.budget,
                                         currency=args.currency))
        elif args.command == "trend":
            _emit(monitoring.trend(brain, days=args.days,
                                   project_id=args.project or None))
        elif args.command == "overview":
            _emit(monitoring.overview(brain, args.project, budget=args.budget,
                                      currency=args.currency, days=args.days))
        elif args.command == "budget":
            result = brain.budget(args.project, args.budget,
                                  currency=args.currency)
            if args.text:
                _emit({"text": result["text"]})
            else:
                _emit(result)
        elif args.command == "benchmark":
            if brain.router is None:
                raise ValueError("no model providers configured for benchmarking")
            _emit(run_benchmark(brain.router, providers=args.provider))
        elif args.command == "clarify":
            _emit(brain.clarify(args.project))
        elif args.command == "decisions":
            _emit(brain.decisions(args.project, limit=args.limit,
                                  include_superseded=not args.standing))
        elif args.command == "decision":
            _emit({"project_id": args.project,
                   "decision_id": brain.record_decision(
                       args.project, args.text, reason=args.reason,
                       alternatives=args.alternatives, rationale=args.rationale,
                       supersedes=args.supersedes)})
        elif args.command == "answer":
            _emit(brain.answer_question(args.project, args.record_id, args.text))
        elif args.command == "export":
            if args.task:
                _emit(brain.export_task(args.project, args.task))
            else:
                _emit(brain.export_project(args.project))
        elif args.command == "providers":
            if args.probe:
                _emit(brain.router.probe())
            else:
                _emit(brain.reset_providers(args.name) if args.reset
                      else {"items": brain.router.health_snapshot()})
        elif args.command == "alerts":
            overrides = {key: value for key, value in (
                ("oldest_queued_seconds", args.queue_seconds),
                ("pending_approval_seconds", args.approval_seconds),
                ("blocked_tasks", args.blocked),
                ("retried_tasks", args.retried),
            ) if value is not None}
            report = monitoring.alerts(
                brain, [args.project] if args.project else None, overrides)
            _emit(report)
            if args.strict and not report["ok"]:
                return 1
        elif args.command == "pause":
            _emit(brain.pause(args.state == "on", actor="cli"))
        else:  # pragma: no cover - argparse enforces the command list
            parser.error("unknown command")
    except (ValueError, KeyError, PermissionError, RouterError,
            BackupError, VaultError, WorkspaceError) as exc:
        detail = exc.args[0] if isinstance(exc, KeyError) and exc.args else exc
        print(f"error: {detail}", file=sys.stderr)
        return 2
    return 0
