"""Tool registry: declared tools, permission scopes and argv construction.

A tool is not a model provider. It is an executable capability with an explicit
permission scope: which projects may use it, which named actions it exposes, and
whether every call needs an Approval Gate record. The registry never executes
anything itself — the orchestrator builds the argv here and runs it through the
sandbox under an approval bound to that exact argv.
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Iterator

ACTIONS = re.compile(r"^[a-z][a-z0-9_.-]{1,63}$")
_SLUG = re.compile(r"^[a-z0-9][a-z0-9_.-]{1,63}$")
_PLACEHOLDER = re.compile(r"^\{([a-z][a-z0-9_]{0,31})\}$")
# Characters that would let a value escape a single argv slot if a shell were used.
_FORBIDDEN_ARG = re.compile(r"[\x00\n\r]")


class ToolError(ValueError):
    """A tool definition or call is invalid."""


class ToolDenied(PermissionError):
    """The caller is not allowed to use this tool for this project/action."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    argv: tuple[str, ...]
    actions: tuple[str, ...] = ("run",)
    projects: tuple[str, ...] = ("*",)
    requires_approval: bool = True
    timeout_seconds: int = 30
    parameters: tuple[str, ...] = field(default_factory=tuple)

    def problems(self) -> list[str]:
        issues: list[str] = []
        if not _SLUG.match(self.name or ""):
            issues.append("name must be a lowercase slug")
        if not (self.description or "").strip():
            issues.append("description is required")
        if not self.argv:
            issues.append("argv is required")
        elif not self.argv[0] or "/" in self.argv[0] or "\\" in self.argv[0]:
            issues.append("the executable must be a bare name, not a path")
        if not self.actions:
            issues.append("at least one action is required")
        for action in self.actions:
            if not ACTIONS.match(action):
                issues.append(f"action {action!r} must be a lowercase identifier")
        if not self.projects:
            issues.append("at least one project scope is required")
        if not 1 <= int(self.timeout_seconds) <= 3600:
            issues.append("timeout_seconds must be between 1 and 3600")
        placeholders = self.placeholders()
        for name in placeholders:
            if name not in self.parameters:
                issues.append(f"placeholder {name!r} is not declared in parameters")
        for name in self.parameters:
            if name not in placeholders:
                issues.append(f"declared parameter {name!r} is unused by argv")
        for token in self.argv[1:]:
            if _FORBIDDEN_ARG.search(token):
                issues.append("argv tokens must not contain control characters")
                break
        return issues

    def placeholders(self) -> tuple[str, ...]:
        names: list[str] = []
        for token in self.argv[1:]:
            match = _PLACEHOLDER.match(token)
            if match and match.group(1) not in names:
                names.append(match.group(1))
        return tuple(names)

    def allows_project(self, project_id: str) -> bool:
        return "*" in self.projects or project_id in self.projects


class ToolRegistry:
    """Durable tool definitions with explicit per-project permission scopes."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self._initialized = False

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def init(self) -> None:
        if self._initialized:
            return
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS brain_tools (
                    name TEXT PRIMARY KEY,
                    description TEXT NOT NULL,
                    argv_json TEXT NOT NULL,
                    actions_json TEXT NOT NULL,
                    projects_json TEXT NOT NULL,
                    parameters_json TEXT NOT NULL,
                    requires_approval INTEGER NOT NULL DEFAULT 1,
                    timeout_seconds INTEGER NOT NULL DEFAULT 30,
                    created TEXT NOT NULL,
                    updated TEXT NOT NULL
                )
                """
            )
        self._initialized = True

    def register(self, tool: ToolSpec) -> dict[str, Any]:
        issues = tool.problems()
        if issues:
            raise ToolError("; ".join(issues))
        self.init()
        with self._connect() as db:
            if db.execute("SELECT name FROM brain_tools WHERE name=?",
                          (tool.name,)).fetchone() is not None:
                raise ToolError(f"tool {tool.name!r} is already registered")
            db.execute(
                "INSERT INTO brain_tools(name, description, argv_json, actions_json,"
                " projects_json, parameters_json, requires_approval,"
                " timeout_seconds, created, updated)"
                " VALUES(?,?,?,?,?,?,?,?,datetime('now'),datetime('now'))",
                (tool.name, tool.description.strip()[:2000],
                 json.dumps(list(tool.argv)), json.dumps(list(tool.actions)),
                 json.dumps(list(tool.projects)), json.dumps(list(tool.parameters)),
                 int(tool.requires_approval), int(tool.timeout_seconds)))
        return self.get(tool.name)

    def get(self, name: str) -> dict[str, Any]:
        self.init()
        with self._connect() as db:
            row = db.execute("SELECT * FROM brain_tools WHERE name=?",
                             (name,)).fetchone()
        if row is None:
            raise KeyError(f"tool {name!r} is not registered")
        return _row(row)

    def list(self) -> list[dict[str, Any]]:
        self.init()
        with self._connect() as db:
            rows = db.execute("SELECT * FROM brain_tools ORDER BY name").fetchall()
        return [_row(row) for row in rows]

    def delete(self, name: str) -> None:
        self.init()
        with self._connect() as db:
            cursor = db.execute("DELETE FROM brain_tools WHERE name=?", (name,))
            if cursor.rowcount == 0:
                raise KeyError(f"tool {name!r} is not registered")

    def authorize(self, name: str, project_id: str, action: str = "run") -> ToolSpec:
        """Return the tool only if this project may invoke this action."""
        record = self.get(name)
        tool = _spec(record)
        if not tool.allows_project(project_id):
            raise ToolDenied(f"tool {name!r} is not permitted for project {project_id!r}")
        if action not in tool.actions:
            raise ToolDenied(f"tool {name!r} does not expose action {action!r}")
        return tool

    def build_argv(self, tool: ToolSpec, action: str, values: Mapping[str, str]) -> list[str]:
        """Substitute declared placeholders; reject unknown, missing or unsafe values."""
        argv = [tool.argv[0]]
        for token in tool.argv[1:]:
            if token == "{action}":
                argv.append(action)
                continue
            match = _PLACEHOLDER.match(token)
            if not match:
                argv.append(token)
                continue
            key = match.group(1)
            if key not in values:
                raise ToolError(f"missing value for parameter {key!r}")
            value = str(values[key])
            if not value or _FORBIDDEN_ARG.search(value):
                raise ToolError(f"parameter {key!r} has an unsafe value")
            if len(value) > 512:
                raise ToolError(f"parameter {key!r} is too long")
            argv.append(value)
        unknown = set(values) - set(tool.parameters) - {"action"}
        if unknown:
            raise ToolError(f"unknown parameters: {', '.join(sorted(unknown))}")
        return argv


def verify_argv(tool: ToolSpec, argv: list[str]) -> None:
    """Raise unless ``argv`` is exactly one substitution of the tool template."""
    template = list(tool.argv)
    if len(argv) != len(template):
        raise ToolError("argv does not match the tool template")
    for expected, actual in zip(template, argv):
        if expected == "{action}":
            if not ACTIONS.match(actual or ""):
                raise ToolError(f"unsafe action value {actual!r}")
            continue
        match = _PLACEHOLDER.match(expected)
        if match:
            if not actual or _FORBIDDEN_ARG.search(actual) or len(actual) > 512:
                raise ToolError(f"unsafe value for parameter {match.group(1)!r}")
            continue
        if expected != actual:
            raise ToolError("argv does not match the tool template")


def _row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "name": row["name"],
        "description": row["description"],
        "argv": tuple(json.loads(row["argv_json"])),
        "actions": tuple(json.loads(row["actions_json"])),
        "projects": tuple(json.loads(row["projects_json"])),
        "parameters": tuple(json.loads(row["parameters_json"])),
        "requires_approval": bool(row["requires_approval"]),
        "timeout_seconds": int(row["timeout_seconds"]),
        "created": row["created"],
        "updated": row["updated"],
    }


def _spec(record: Mapping[str, Any]) -> ToolSpec:
    return ToolSpec(
        name=record["name"], description=record["description"],
        argv=tuple(record["argv"]), actions=tuple(record["actions"]),
        projects=tuple(record["projects"]),
        parameters=tuple(record["parameters"]),
        requires_approval=bool(record["requires_approval"]),
        timeout_seconds=int(record["timeout_seconds"]),
    )


def specs_from(entries: Iterable[Mapping[str, Any]]) -> list[ToolSpec]:
    """Build validated specs from plain mappings (used by CLI/config loading)."""
    specs: list[ToolSpec] = []
    for entry in entries:
        specs.append(ToolSpec(
            name=str(entry.get("name", "")),
            description=str(entry.get("description", "")),
            argv=tuple(str(part) for part in entry.get("argv", ())),
            actions=tuple(str(part) for part in entry.get("actions", ("run",))),
            projects=tuple(str(part) for part in entry.get("projects", ("*",))),
            parameters=tuple(str(part) for part in entry.get("parameters", ())),
            requires_approval=bool(entry.get("requires_approval", True)),
            timeout_seconds=int(entry.get("timeout_seconds", 30)),
        ))
    return specs
