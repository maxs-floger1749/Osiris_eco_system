"""Ecosystem project domains: manifests, registry and task policy.

OSIRIS coordinates several separately owned projects — OSIRIS itself, TITAN and
RSLN — and the roadmap is explicit that they are not flattened into one
codebase: each keeps its repository, protected default branch and lifecycle, and
the Brain talks to it through a declared manifest and a reviewed interface.

This module is that interface. A project publishes ``osiris.project.json``; the
registry validates it, refuses configurations the roadmap forbids (vendoring an
unlicensed tree, writing to a protected branch, granting a ``full`` profile
without the owner's approval) and answers one question for every task the Brain
is about to run: is this work allowed in this domain, and under which scope.
"""
from __future__ import annotations

import fnmatch
import json
import re
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass, field, replace as dc_replace
from pathlib import Path
from typing import Any, Iterable, Iterator

MANIFEST_NAME = "osiris.project.json"
CONTRACT_VERSION = 1
INTEGRATION_MODES = ("adapter", "dependency", "vendored", "external")
PERMISSION_PROFILES = ("read_only", "branch_write", "full")
MUTATING_KINDS = frozenset({"command", "coding", "domain_change"})

DOMAIN_PATTERN = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
REQUIRED_FIELDS = ("name", "domain", "repository", "default_branch", "owner",
                   "integration", "permission_profile")

#: Licences that permit copying source into this repository with attribution.
COPYABLE_LICENSES = frozenset({
    "0BSD", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "MIT",
    "MPL-2.0", "Unlicense",
})
#: Licences that allow copying only under reciprocal obligations.
RECIPROCAL_LICENSES = frozenset({
    "AGPL-3.0", "GPL-2.0", "GPL-3.0", "LGPL-2.1", "LGPL-3.0",
})

_EXECUTABLE = re.compile(r"^[A-Za-z0-9_.+-]+$")


class ManifestError(ValueError):
    """A manifest is malformed or asks for something the roadmap forbids."""


class DomainDenied(PermissionError):
    """A task is not allowed in a project domain."""


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _strings(value: Any, field_name: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        raise ManifestError(f"{field_name} must be a list of strings")
    items = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ManifestError(f"{field_name} must contain non-empty strings")
        items.append(item.strip())
    return tuple(items)


@dataclass(frozen=True)
class DomainPolicy:
    """What the Brain may do inside one project domain."""

    allowed_kinds: tuple[str, ...] = ()
    denied_kinds: tuple[str, ...] = ()
    allowed_paths: tuple[str, ...] = ("**",)
    source_bound_kinds: tuple[str, ...] = ()
    required_payload_fields: tuple[str, ...] = ()
    forbidden_payload_fields: tuple[str, ...] = ()
    notes: str = ""

    @classmethod
    def from_dict(cls, data: Any) -> "DomainPolicy":
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise ManifestError("policy must be an object")
        return cls(
            allowed_kinds=_strings(data.get("allowed_kinds"), "policy.allowed_kinds"),
            denied_kinds=_strings(data.get("denied_kinds"), "policy.denied_kinds"),
            allowed_paths=_strings(data.get("allowed_paths"), "policy.allowed_paths") or ("**",),
            source_bound_kinds=_strings(data.get("source_bound_kinds"),
                                        "policy.source_bound_kinds"),
            required_payload_fields=_strings(data.get("required_payload_fields"),
                                             "policy.required_payload_fields"),
            forbidden_payload_fields=_strings(data.get("forbidden_payload_fields"),
                                              "policy.forbidden_payload_fields"),
            notes=str(data.get("notes") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed_kinds": list(self.allowed_kinds),
            "denied_kinds": list(self.denied_kinds),
            "allowed_paths": list(self.allowed_paths),
            "source_bound_kinds": list(self.source_bound_kinds),
            "required_payload_fields": list(self.required_payload_fields),
            "forbidden_payload_fields": list(self.forbidden_payload_fields),
            "notes": self.notes,
        }


@dataclass(frozen=True)
class ProjectManifest:
    name: str
    domain: str
    repository: str
    default_branch: str
    owner: str
    integration: str
    permission_profile: str
    license: str = ""
    approved_by_owner: bool = False
    allowed_paths: tuple[str, ...] = ("**",)
    build_commands: tuple[str, ...] = ()
    test_commands: tuple[str, ...] = ()
    capabilities: tuple[str, ...] = ()
    contract_version: int = CONTRACT_VERSION
    policy: DomainPolicy = field(default_factory=DomainPolicy)
    notes: str = ""
    registered_at: str = ""

    @classmethod
    def from_dict(cls, data: Any) -> "ProjectManifest":
        if not isinstance(data, dict):
            raise ManifestError("a manifest must be a JSON object")
        missing = [key for key in REQUIRED_FIELDS if not str(data.get(key) or "").strip()]
        if missing:
            raise ManifestError(f"manifest is missing {', '.join(missing)}")
        domain = str(data["domain"]).strip()
        if not DOMAIN_PATTERN.match(domain):
            raise ManifestError(
                f"domain {domain!r} must be a lowercase slug like 'titan'")
        repository = str(data["repository"]).strip()
        if not repository.startswith("https://"):
            raise ManifestError("repository must be an https URL")
        integration = str(data["integration"]).strip()
        if integration not in INTEGRATION_MODES:
            raise ManifestError(
                f"integration must be one of {', '.join(INTEGRATION_MODES)}")
        profile = str(data["permission_profile"]).strip()
        if profile not in PERMISSION_PROFILES:
            raise ManifestError(
                f"permission_profile must be one of {', '.join(PERMISSION_PROFILES)}")
        version = int(data.get("contract_version") or CONTRACT_VERSION)
        if version != CONTRACT_VERSION:
            raise ManifestError(
                f"unsupported contract_version {version}; this Brain speaks "
                f"version {CONTRACT_VERSION}")
        license_id = str(data.get("license") or "").strip()
        approved = bool(data.get("approved_by_owner") or False)
        allowed_paths = _strings(data.get("allowed_paths"), "allowed_paths") or ("**",)
        raw_policy = data.get("policy")
        policy = DomainPolicy.from_dict(raw_policy)
        if not isinstance(raw_policy, dict) or "allowed_paths" not in raw_policy:
            policy = dc_replace(policy, allowed_paths=allowed_paths)
        manifest = cls(
            name=str(data["name"]).strip(),
            domain=domain,
            repository=repository,
            default_branch=str(data["default_branch"]).strip(),
            owner=str(data["owner"]).strip(),
            integration=integration,
            permission_profile=profile,
            license=license_id,
            approved_by_owner=approved,
            allowed_paths=allowed_paths,
            build_commands=_strings(data.get("build_commands"), "build_commands"),
            test_commands=_strings(data.get("test_commands"), "test_commands"),
            capabilities=_strings(data.get("capabilities"), "capabilities"),
            contract_version=version,
            policy=policy,
            notes=str(data.get("notes") or ""),
            registered_at=str(data.get("registered_at") or ""),
        )
        manifest.validate()
        return manifest

    def validate(self) -> None:
        """Refuse the configurations the roadmap rules out."""
        if self.integration in ("vendored", "dependency") and not self.license:
            raise ManifestError(
                f"{self.domain}: integrating as {self.integration!r} needs a "
                "declared SPDX licence; without one the code may not be copied "
                "into this repository (use 'adapter' for interface-only work)")
        if self.integration == "vendored" and self.license not in COPYABLE_LICENSES:
            raise ManifestError(
                f"{self.domain}: licence {self.license!r} is not in the copyable "
                f"set {sorted(COPYABLE_LICENSES)}; a reciprocal licence needs an "
                "explicit reviewed decision")
        if self.permission_profile == "full" and not self.approved_by_owner:
            raise ManifestError(
                f"{self.domain}: the 'full' profile needs approved_by_owner=true")
        if self.permission_profile == "read_only" and self.policy.allowed_kinds:
            raise ManifestError(
                f"{self.domain}: a read_only domain cannot restrict kinds by "
                "allow-list; it already refuses mutating work")
        for pattern in self.policy.allowed_paths:
            if pattern.startswith("/") or ".." in pattern:
                raise ManifestError(
                    f"{self.domain}: allowed path {pattern!r} must be relative "
                    "and stay inside the repository")

    @property
    def writable(self) -> bool:
        return self.permission_profile in ("branch_write", "full")

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract_version": self.contract_version,
            "name": self.name,
            "domain": self.domain,
            "repository": self.repository,
            "default_branch": self.default_branch,
            "owner": self.owner,
            "license": self.license,
            "approved_by_owner": self.approved_by_owner,
            "integration": self.integration,
            "permission_profile": self.permission_profile,
            "allowed_paths": list(self.allowed_paths),
            "build_commands": list(self.build_commands),
            "test_commands": list(self.test_commands),
            "capabilities": list(self.capabilities),
            "policy": self.policy.to_dict(),
            "notes": self.notes,
            "registered_at": self.registered_at,
        }

    def test_command_executables(self) -> tuple[str, ...]:
        """The bare executables the declared test commands need, and nothing more.

        A workspace builds its sandbox allowlist from this, so a manifest cannot
        smuggle an interpreter it never declared into a test run.
        """
        names: list[str] = []
        for command in self.test_commands:
            parts = command.split()
            if not parts:
                continue
            name = parts[0]
            if any(sep in name for sep in ("/", "\\")) or not _EXECUTABLE.match(name):
                raise ManifestError(
                    f"{self.domain}: a test command must start with a bare "
                    f"executable name, got {command!r}")
            names.append(name)
        return tuple(dict.fromkeys(names))

    def path_allowed(self, path: str) -> bool:
        candidate = str(path).replace("\\", "/").lstrip("./")
        return any(fnmatch.fnmatch(candidate, pattern)
                   or fnmatch.fnmatch(candidate, pattern.rstrip("/*"))
                   for pattern in self.policy.allowed_paths)


@dataclass(frozen=True)
class PolicyDecision:
    domain: str
    allowed: bool
    reasons: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"domain": self.domain, "allowed": self.allowed,
                "reasons": list(self.reasons)}


def load_manifest(path: Path | str) -> ProjectManifest:
    source = Path(path)
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ManifestError(f"manifest not found: {source}") from exc
    except json.JSONDecodeError as exc:
        raise ManifestError(f"{source} is not valid JSON: {exc}") from exc
    return ProjectManifest.from_dict(data)


def discover_manifests(root: Path | str) -> list[Path]:
    """Every ``osiris.project.json`` under a directory, sorted for determinism."""
    base = Path(root)
    if not base.exists():
        return []
    return sorted(path for path in base.rglob(MANIFEST_NAME)
                  if "node_modules" not in path.parts)


class EcosystemRegistry:
    """The registered project domains and the policy they impose on tasks."""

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
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS ecosystem_domains (
                    domain TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    repository TEXT NOT NULL,
                    default_branch TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    license TEXT NOT NULL DEFAULT '',
                    integration TEXT NOT NULL,
                    permission_profile TEXT NOT NULL,
                    manifest_json TEXT NOT NULL,
                    registered TEXT NOT NULL,
                    updated TEXT NOT NULL
                );
                """
            )
        self._initialized = True

    # ------------------------------------------------------------ registry
    def register(self, manifest: ProjectManifest, *,
                 replace: bool = False) -> dict[str, Any]:
        manifest.validate()
        self.init()
        stamp = _now()
        record = ProjectManifest(**{**_as_kwargs(manifest), "registered_at": stamp})
        with self._connect() as db:
            existing = db.execute(
                "SELECT registered FROM ecosystem_domains WHERE domain=?",
                (manifest.domain,)).fetchone()
            if existing is not None and not replace:
                raise ManifestError(
                    f"domain {manifest.domain!r} is already registered; pass "
                    "replace=True to update it")
            registered = existing["registered"] if existing else stamp
            record = ProjectManifest(**{**_as_kwargs(record),
                                        "registered_at": registered})
            db.execute(
                "INSERT INTO ecosystem_domains(domain, name, repository,"
                " default_branch, owner, license, integration, permission_profile,"
                " manifest_json, registered, updated)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(domain) DO UPDATE SET name=excluded.name,"
                " repository=excluded.repository,"
                " default_branch=excluded.default_branch, owner=excluded.owner,"
                " license=excluded.license, integration=excluded.integration,"
                " permission_profile=excluded.permission_profile,"
                " manifest_json=excluded.manifest_json, updated=excluded.updated",
                (record.domain, record.name, record.repository,
                 record.default_branch, record.owner, record.license,
                 record.integration, record.permission_profile,
                 json.dumps(record.to_dict(), sort_keys=True, ensure_ascii=False),
                 registered, stamp))
        return {"domain": record.domain, "registered": registered,
                "updated": stamp, "replaced": existing is not None,
                "manifest": record.to_dict()}

    def register_file(self, path: Path | str, *,
                      replace: bool = False) -> dict[str, Any]:
        return self.register(load_manifest(path), replace=replace)

    def register_directory(self, root: Path | str, *,
                           replace: bool = False) -> dict[str, Any]:
        registered: list[str] = []
        skipped: list[str] = []
        for path in discover_manifests(root):
            try:
                result = self.register_file(path, replace=replace)
            except ManifestError as exc:
                skipped.append(f"{path}: {exc}")
                continue
            registered.append(result["domain"])
        return {"registered": registered, "skipped": skipped}

    def get(self, domain: str) -> ProjectManifest:
        self.init()
        with self._connect() as db:
            row = db.execute("SELECT manifest_json FROM ecosystem_domains"
                             " WHERE domain=?", (str(domain),)).fetchone()
        if row is None:
            raise KeyError(domain)
        return ProjectManifest.from_dict(json.loads(row["manifest_json"]))

    def list_domains(self) -> list[dict[str, Any]]:
        self.init()
        with self._connect() as db:
            rows = db.execute(
                "SELECT domain, name, repository, default_branch, owner, license,"
                " integration, permission_profile, registered, updated"
                " FROM ecosystem_domains ORDER BY domain").fetchall()
        return [dict(row) for row in rows]

    def remove(self, domain: str) -> dict[str, Any]:
        self.init()
        with self._connect() as db:
            cursor = db.execute("DELETE FROM ecosystem_domains WHERE domain=?",
                                (str(domain),))
            if cursor.rowcount == 0:
                raise KeyError(domain)
        return {"domain": domain, "removed": True}

    # -------------------------------------------------------------- policy
    def check_task(self, domain: str, kind: str, payload: dict[str, Any] | None = None,
                   *, paths: Iterable[str] = ()) -> PolicyDecision:
        """Can the Brain run this task inside this domain?"""
        payload = dict(payload or {})
        try:
            manifest = self.get(domain)
        except KeyError:
            return PolicyDecision(str(domain), False,
                                  (f"domain {domain!r} is not registered",))
        reasons: list[str] = []
        kind = str(kind or "").strip()
        policy = manifest.policy
        if not kind:
            reasons.append("a task needs a kind")
        if kind and policy.allowed_kinds and kind not in policy.allowed_kinds:
            reasons.append(
                f"kind {kind!r} is not in the allow-list {list(policy.allowed_kinds)}")
        if kind and kind in policy.denied_kinds:
            reasons.append(f"kind {kind!r} is denied in domain {domain!r}")
        if manifest.permission_profile == "read_only" and kind in MUTATING_KINDS:
            reasons.append(
                f"domain {domain!r} is read_only and cannot run mutating kind {kind!r}")
        branch = payload.get("branch")
        if isinstance(branch, str) and branch.strip() == manifest.default_branch:
            reasons.append(
                f"branch {branch!r} is the protected default branch of "
                f"{domain!r}; work must happen on a feature branch")
        if payload.get("writes_to_main"):
            reasons.append(f"domain {domain!r} forbids writes to the default branch")
        for key in policy.forbidden_payload_fields:
            if key in payload:
                reasons.append(
                    f"payload field {key!r} must not cross the {domain!r} boundary")
        if kind in policy.source_bound_kinds:
            for key in policy.required_payload_fields:
                if not payload.get(key):
                    reasons.append(
                        f"kind {kind!r} in domain {domain!r} requires payload "
                        f"field {key!r}")
        for path in paths:
            if not manifest.path_allowed(path):
                reasons.append(
                    f"path {path!r} is outside the declared scope "
                    f"{list(policy.allowed_paths)} of {domain!r}")
        return PolicyDecision(str(domain), not reasons, tuple(reasons))

    def require_task(self, domain: str, kind: str,
                     payload: dict[str, Any] | None = None,
                     *, paths: Iterable[str] = ()) -> PolicyDecision:
        decision = self.check_task(domain, kind, payload, paths=paths)
        if not decision.allowed:
            raise DomainDenied(
                f"{domain}: " + "; ".join(decision.reasons))
        return decision

    # -------------------------------------------------------------- report
    def report(self) -> dict[str, Any]:
        domains = self.list_domains()
        by_integration: dict[str, int] = {}
        for row in domains:
            by_integration[row["integration"]] = by_integration.get(
                row["integration"], 0) + 1
        return {
            "domains": len(domains),
            "by_integration": by_integration,
            "unlicensed": [row["domain"] for row in domains if not row["license"]],
            "writable": [row["domain"] for row in domains
                         if row["permission_profile"] in ("branch_write", "full")],
            "read_only": [row["domain"] for row in domains
                          if row["permission_profile"] == "read_only"],
            "contract_version": CONTRACT_VERSION,
        }


def _as_kwargs(manifest: ProjectManifest) -> dict[str, Any]:
    return {
        "name": manifest.name,
        "domain": manifest.domain,
        "repository": manifest.repository,
        "default_branch": manifest.default_branch,
        "owner": manifest.owner,
        "integration": manifest.integration,
        "permission_profile": manifest.permission_profile,
        "license": manifest.license,
        "approved_by_owner": manifest.approved_by_owner,
        "allowed_paths": manifest.allowed_paths,
        "build_commands": manifest.build_commands,
        "test_commands": manifest.test_commands,
        "capabilities": manifest.capabilities,
        "contract_version": manifest.contract_version,
        "policy": manifest.policy,
        "notes": manifest.notes,
        "registered_at": manifest.registered_at,
    }


__all__ = [
    "COPYABLE_LICENSES",
    "CONTRACT_VERSION",
    "DomainDenied",
    "DomainPolicy",
    "EcosystemRegistry",
    "INTEGRATION_MODES",
    "MANIFEST_NAME",
    "MUTATING_KINDS",
    "ManifestError",
    "PERMISSION_PROFILES",
    "PolicyDecision",
    "ProjectManifest",
    "RECIPROCAL_LICENSES",
    "discover_manifests",
    "load_manifest",
]
