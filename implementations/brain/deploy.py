"""Validate the systemd units that ship with the Brain.

A deployment is code too: an ExecStart that names a subcommand the CLI no longer
has, a missing restart policy, or a database path outside ``ReadWritePaths``
turns into a unit that fails at boot — or worse, one that runs with more rights
than it needs. ``validate_units`` checks the shipped units against the real CLI
parser and against the safety rules the charter requires, so a test can fail
before a host does.
"""
from __future__ import annotations

import shlex
from pathlib import Path
from typing import Any

SECRET_MARKERS = ("token=", "password=", "secret=", "api_key=", "apikey=")
HARDENING = ("NoNewPrivileges", "ProtectSystem", "PrivateTmp", "ProtectHome")
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


def parse_unit(text: str) -> dict[str, dict[str, str]]:
    """Parse a systemd unit into ``{section: {key: value}}`` (last value wins)."""
    sections: dict[str, dict[str, str]] = {}
    current = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1]
            sections.setdefault(current, {})
            continue
        if "=" in line and current:
            key, value = line.split("=", 1)
            sections[current][key.strip()] = value.strip()
    return sections


def _cli_subcommands() -> set[str]:
    from .cli import build_parser

    parser = build_parser()
    for action in parser._actions:  # noqa: SLF001 - argparse has no public API
        if getattr(action, "choices", None):
            return set(action.choices)
    return set()


def _exec_args(value: str) -> list[str]:
    try:
        return shlex.split(value)
    except ValueError:
        return value.split()


def validate_unit_text(text: str, name: str, subcommands: set[str] | None = None,
                       ) -> list[str]:
    """Return the problems found in one unit, empty when it is acceptable."""
    subcommands = _cli_subcommands() if subcommands is None else subcommands
    problems: list[str] = []
    sections = parse_unit(text)
    service = sections.get("Service", {})
    if not service:
        return [f"{name}: no [Service] section"]
    if not sections.get("Install", {}).get("WantedBy"):
        problems.append(f"{name}: [Install] has no WantedBy")

    lowered = text.lower()
    for marker in SECRET_MARKERS:
        if marker in lowered:
            problems.append(f"{name}: embeds a secret ({marker.strip('=')}) instead of an EnvironmentFile")

    exec_start = service.get("ExecStart", "")
    args = _exec_args(exec_start)
    if not args:
        problems.append(f"{name}: no ExecStart")
        return problems
    if not args[0].startswith("/usr/bin/python"):
        problems.append(f"{name}: ExecStart must run the system python3")
    if not any(part.endswith(".pyz") for part in args):
        problems.append(f"{name}: ExecStart must run the built .pyz bundle")
    command = next((part for part in args[1:] if part in subcommands), "")
    if not command:
        problems.append(f"{name}: ExecStart names no known CLI subcommand")

    user = service.get("User", "")
    if not user:
        problems.append(f"{name}: no User= (the unit must not run as root by default)")
    elif user == "root":
        problems.append(f"{name}: User=root is not allowed")
    if service.get("Type", "simple") not in {"simple", "notify"}:
        problems.append(f"{name}: Type= must be simple or notify")

    restart = service.get("Restart", "")
    if restart not in {"on-failure", "always"}:
        problems.append(f"{name}: Restart= must be on-failure or always")
    if not service.get("RestartSec"):
        problems.append(f"{name}: RestartSec= is missing")
    if not service.get("EnvironmentFile"):
        problems.append(f"{name}: EnvironmentFile= is missing")

    for directive in HARDENING:
        if service.get(directive, "").lower() not in {"yes", "strict", "full"}:
            problems.append(f"{name}: {directive}= is not enabled")

    read_write = service.get("ReadWritePaths", "")
    writable = _exec_args(read_write)
    if not writable:
        problems.append(f"{name}: ReadWritePaths= is empty")
    db_index = args.index("--db") if "--db" in args else -1
    db_path = args[db_index + 1] if 0 <= db_index < len(args) - 1 else ""
    if not db_path:
        problems.append(f"{name}: ExecStart has no --db")
    elif writable and not any(db_path.startswith(path) for path in writable):
        problems.append(f"{name}: --db {db_path} is outside ReadWritePaths")

    if command == "server":
        host = args[args.index("--host") + 1] if "--host" in args else ""
        if host not in LOOPBACK_HOSTS:
            problems.append(f"{name}: server must bind a loopback address, got {host!r}")
        environment = service.get("Environment", "")
        if "OSIRIS_BRAIN_RATE_LIMIT_PER_MINUTE" not in environment:
            problems.append(
                f"{name}: set OSIRIS_BRAIN_RATE_LIMIT_PER_MINUTE in Environment= so a "
                "runaway client cannot spend the token budget")
    if command == "work":
        for flag in ("--seconds", "--stop-file", "--allow-kind"):
            if flag not in args:
                problems.append(f"{name}: worker run must set {flag}")
        stop_file = args[args.index("--stop-file") + 1] if "--stop-file" in args else ""
        runtime_dir = service.get("RuntimeDirectory", "")
        if stop_file and runtime_dir and not stop_file.startswith(f"/run/{runtime_dir}"):
            problems.append(f"{name}: --stop-file must live in RuntimeDirectory")
        if "%i" not in exec_start:
            problems.append(f"{name}: worker template must name its project with %i")
    return problems


def validate_units(directory: Path) -> dict[str, Any]:
    """Validate every ``*.service`` file in ``directory``."""
    directory = Path(directory)
    paths = sorted(directory.glob("*.service"))
    subcommands = _cli_subcommands()
    units: list[dict[str, Any]] = []
    problems: list[str] = []
    for path in paths:
        found = validate_unit_text(path.read_text(encoding="utf-8"), path.name,
                                   subcommands)
        units.append({"unit": path.name, "ok": not found, "problems": found})
        problems.extend(found)
    if not paths:
        problems.append(f"{directory}: no *.service units found")
    return {"ok": not problems, "units": units, "problems": problems}
