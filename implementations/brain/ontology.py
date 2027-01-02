"""An operational ontology: typed objects, links, actions and markings.

Palantir's Foundry/Gotham/AIP differ from a warehouse by one idea: data is not
exposed as tables, it is exposed as *things* with a schema, relationships,
permitted changes and per-object security. An analyst, and more importantly a
model, gets "this aircraft, its parts, its work orders" instead of joins, and
every change goes through a declared action rather than an ad hoc update.

This module is a small, honest version of that idea for OSIRIS, built on the
existing store so nothing here is a second Brain:

- object types and link types give the vocabulary;
- objects carry validated properties and markings;
- actions are the only sanctioned way to change an object, may require a human
  approval, and are applied atomically with the approval being consumed;
- markings decide visibility per object and per property, deny by default, and
  the answer says how many objects were withheld instead of pretending there
  were none;
- sources give lineage: which system produced an object.

What is deliberately absent: functions, interfaces, the OSDK, writeback to
external systems, and dataset transforms. Those are named as remaining work in
the roadmap rather than faked here.
"""
from __future__ import annotations

import hashlib
import json
import math
import time
from datetime import datetime
from typing import Any, Iterable, Mapping, Sequence

PROPERTY_TYPES = ("string", "number", "boolean", "datetime")
SOURCE_KINDS = ("human", "dataset", "model", "import", "external")
MAX_PROPERTY_TEXT = 2000
MAX_PROPERTIES = 40
MAX_MARKINGS = 8
MAX_DEPTH = 4
MAX_NODES = 200
DEFAULT_PURPOSE = "ontology_write"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ontology_object_types (
    project_id TEXT NOT NULL,
    type_name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    properties_json TEXT NOT NULL,
    created REAL NOT NULL,
    PRIMARY KEY (project_id, type_name)
);
CREATE TABLE IF NOT EXISTS ontology_link_types (
    project_id TEXT NOT NULL,
    link_name TEXT NOT NULL,
    from_type TEXT NOT NULL,
    to_type TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created REAL NOT NULL,
    PRIMARY KEY (project_id, link_name)
);
CREATE TABLE IF NOT EXISTS ontology_objects (
    project_id TEXT NOT NULL,
    object_id TEXT NOT NULL,
    type_name TEXT NOT NULL,
    business_key TEXT NOT NULL,
    properties_json TEXT NOT NULL,
    markings_json TEXT NOT NULL,
    source_id TEXT NOT NULL DEFAULT '',
    created REAL NOT NULL,
    updated REAL NOT NULL,
    PRIMARY KEY (project_id, object_id)
);
CREATE TABLE IF NOT EXISTS ontology_links (
    project_id TEXT NOT NULL,
    link_id TEXT NOT NULL,
    link_name TEXT NOT NULL,
    from_object TEXT NOT NULL,
    to_object TEXT NOT NULL,
    created REAL NOT NULL,
    PRIMARY KEY (project_id, link_id)
);
CREATE TABLE IF NOT EXISTS ontology_actions (
    project_id TEXT NOT NULL,
    action_name TEXT NOT NULL,
    target_type TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    requires_approval INTEGER NOT NULL DEFAULT 1,
    required_purpose TEXT NOT NULL,
    created REAL NOT NULL,
    PRIMARY KEY (project_id, action_name)
);
CREATE TABLE IF NOT EXISTS ontology_sources (
    project_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created REAL NOT NULL,
    PRIMARY KEY (project_id, source_id)
);
CREATE TABLE IF NOT EXISTS ontology_markings (
    project_id TEXT NOT NULL,
    marking TEXT NOT NULL,
    granted_at REAL NOT NULL,
    PRIMARY KEY (project_id, marking)
);
CREATE INDEX IF NOT EXISTS idx_ontology_objects_type
    ON ontology_objects(project_id, type_name);
CREATE INDEX IF NOT EXISTS idx_ontology_links_from
    ON ontology_links(project_id, from_object);
CREATE INDEX IF NOT EXISTS idx_ontology_links_to
    ON ontology_links(project_id, to_object);
"""


class OntologyError(ValueError):
    """A definition, an object or an action that cannot be accepted as stated."""


def _text(value: Any, field: str, *, limit: int = 120) -> str:
    if not isinstance(value, str) or not value.strip():
        raise OntologyError(f"{field} must be a non-empty string")
    text = value.strip()
    if len(text) > limit:
        raise OntologyError(f"{field} exceeds {limit} characters")
    if any(ch in text for ch in "\x00\n\r"):
        raise OntologyError(f"{field} contains control characters")
    return text


def _name(value: Any, field: str) -> str:
    text = _text(value, field, limit=64)
    if not all(ch.isalnum() or ch in "_-. " for ch in text):
        raise OntologyError(f"{field} may contain letters, digits, space, _ - .")
    return text


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def _digest(*parts: Any) -> str:
    material = "|".join(_canonical(part) if not isinstance(part, str) else part
                        for part in parts)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def _marking(value: Any) -> str:
    text = _text(value, "marking", limit=64)
    if not all(ch.isalnum() or ch in "_-" for ch in text):
        raise OntologyError("marking may contain letters, digits, _ and -")
    return text


def _check_value(spec: Mapping[str, Any], name: str, value: Any) -> Any:
    kind = spec["type"]
    if kind == "string":
        if not isinstance(value, str):
            raise OntologyError(f"{name} must be a string")
        if len(value) > MAX_PROPERTY_TEXT:
            raise OntologyError(f"{name} exceeds {MAX_PROPERTY_TEXT} characters")
        return value
    if kind == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise OntologyError(f"{name} must be a number")
        if not math.isfinite(float(value)):
            raise OntologyError(f"{name} must be finite")
        return float(value)
    if kind == "boolean":
        if not isinstance(value, bool):
            raise OntologyError(f"{name} must be true or false")
        return value
    if kind == "datetime":
        if not isinstance(value, str) or not value.strip():
            raise OntologyError(f"{name} must be an ISO datetime string")
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise OntologyError(f"{name} is not an ISO datetime") from None
        return value.strip()
    raise OntologyError(f"{name} has unsupported type {kind!r}")


class Ontology:
    """Typed, linked, marked objects with governed actions, on the shared store."""

    def __init__(self, store: Any) -> None:
        self.store = store
        self.init()

    # --------------------------------------------------------------- schema
    def init(self) -> None:
        with self.store._tx() as db:
            db.executescript(_SCHEMA)

    def _project(self, project_id: str) -> str:
        project = self.store.get_project(project_id)
        return project["project_id"]

    def define_object_type(self, project_id: str, type_name: str,
                           properties: Mapping[str, Mapping[str, Any]], *,
                           description: str = "") -> dict[str, Any]:
        project_id = self._project(project_id)
        type_name = _name(type_name, "type_name")
        if not isinstance(properties, Mapping) or not properties:
            raise OntologyError("properties must be a non-empty object")
        if len(properties) > MAX_PROPERTIES:
            raise OntologyError(f"properties exceeds {MAX_PROPERTIES} entries")
        spec: dict[str, dict[str, Any]] = {}
        for name, definition in properties.items():
            name = _name(name, "property name")
            if not isinstance(definition, Mapping):
                raise OntologyError(f"{name} must be an object with a type")
            kind = definition.get("type")
            if kind not in PROPERTY_TYPES:
                raise OntologyError(f"{name}.type must be one of {PROPERTY_TYPES}")
            entry: dict[str, Any] = {"type": kind,
                                     "required": bool(definition.get("required"))}
            if definition.get("marking"):
                entry["marking"] = _marking(definition["marking"])
            spec[name] = entry
        with self.store._tx() as db:
            db.execute(
                "INSERT INTO ontology_object_types(project_id, type_name,"
                " description, properties_json, created) VALUES(?,?,?,?,?)"
                " ON CONFLICT(project_id, type_name) DO UPDATE SET"
                " description=excluded.description,"
                " properties_json=excluded.properties_json",
                (project_id, type_name, str(description).strip(), _canonical(spec),
                 time.time()))
            self.store._append_event(db, project_id, "ontology_type_defined",
                                     {"type_name": type_name,
                                      "properties": sorted(spec)})
        return {"project_id": project_id, "type_name": type_name,
                "properties": spec}

    def object_types(self, project_id: str) -> list[dict[str, Any]]:
        project_id = self._project(project_id)
        with self.store._ro() as db:
            rows = db.execute(
                "SELECT * FROM ontology_object_types WHERE project_id=?"
                " ORDER BY type_name", (project_id,)).fetchall()
        return [{"type_name": row["type_name"],
                 "description": row["description"],
                 "properties": json.loads(row["properties_json"])}
                for row in rows]

    def define_link_type(self, project_id: str, link_name: str, from_type: str,
                         to_type: str, *, description: str = "") -> dict[str, Any]:
        project_id = self._project(project_id)
        link_name = _name(link_name, "link_name")
        known = {item["type_name"] for item in self.object_types(project_id)}
        for value, field in ((from_type, "from_type"), (to_type, "to_type")):
            if value not in known:
                raise OntologyError(f"{field} must be a defined object type")
        with self.store._tx() as db:
            db.execute(
                "INSERT INTO ontology_link_types(project_id, link_name, from_type,"
                " to_type, description, created) VALUES(?,?,?,?,?,?)"
                " ON CONFLICT(project_id, link_name) DO UPDATE SET"
                " from_type=excluded.from_type, to_type=excluded.to_type,"
                " description=excluded.description",
                (project_id, link_name, from_type, to_type,
                 str(description).strip(), time.time()))
            self.store._append_event(db, project_id, "ontology_link_type_defined",
                                     {"link_name": link_name,
                                      "from_type": from_type,
                                      "to_type": to_type})
        return {"project_id": project_id, "link_name": link_name,
                "from_type": from_type, "to_type": to_type}

    def link_types(self, project_id: str) -> list[dict[str, Any]]:
        project_id = self._project(project_id)
        with self.store._ro() as db:
            rows = db.execute(
                "SELECT * FROM ontology_link_types WHERE project_id=?"
                " ORDER BY link_name", (project_id,)).fetchall()
        return [{"link_name": row["link_name"], "from_type": row["from_type"],
                 "to_type": row["to_type"], "description": row["description"]}
                for row in rows]

    def define_action(self, project_id: str, action_name: str, target_type: str,
                      *, description: str = "",
                      requires_approval: bool = True,
                      required_purpose: str = DEFAULT_PURPOSE) -> dict[str, Any]:
        project_id = self._project(project_id)
        action_name = _name(action_name, "action_name")
        if target_type not in {item["type_name"]
                               for item in self.object_types(project_id)}:
            raise OntologyError("target_type must be a defined object type")
        purpose = _name(required_purpose, "required_purpose")
        with self.store._tx() as db:
            db.execute(
                "INSERT INTO ontology_actions(project_id, action_name, target_type,"
                " description, requires_approval, required_purpose, created)"
                " VALUES(?,?,?,?,?,?,?) ON CONFLICT(project_id, action_name)"
                " DO UPDATE SET target_type=excluded.target_type,"
                " description=excluded.description,"
                " requires_approval=excluded.requires_approval,"
                " required_purpose=excluded.required_purpose",
                (project_id, action_name, target_type, str(description).strip(),
                 1 if requires_approval else 0, purpose, time.time()))
            self.store._append_event(db, project_id, "ontology_action_defined",
                                     {"action_name": action_name,
                                      "target_type": target_type,
                                      "requires_approval": bool(requires_approval)})
        return {"project_id": project_id, "action_name": action_name,
                "target_type": target_type,
                "requires_approval": bool(requires_approval),
                "required_purpose": purpose}

    def actions(self, project_id: str) -> list[dict[str, Any]]:
        project_id = self._project(project_id)
        with self.store._ro() as db:
            rows = db.execute(
                "SELECT * FROM ontology_actions WHERE project_id=?"
                " ORDER BY action_name", (project_id,)).fetchall()
        return [{"action_name": row["action_name"],
                 "target_type": row["target_type"],
                 "description": row["description"],
                 "requires_approval": bool(row["requires_approval"]),
                 "required_purpose": row["required_purpose"]}
                for row in rows]

    # ------------------------------------------------------------- markings
    def grant_marking(self, project_id: str, marking: str) -> dict[str, Any]:
        project_id = self._project(project_id)
        marking = _marking(marking)
        with self.store._tx() as db:
            db.execute(
                "INSERT INTO ontology_markings(project_id, marking, granted_at)"
                " VALUES(?,?,?) ON CONFLICT(project_id, marking) DO NOTHING",
                (project_id, marking, time.time()))
            self.store._append_event(db, project_id, "ontology_marking_granted",
                                     {"marking": marking})
        return {"project_id": project_id, "marking": marking, "granted": True}

    def revoke_marking(self, project_id: str, marking: str) -> dict[str, Any]:
        project_id = self._project(project_id)
        marking = _marking(marking)
        with self.store._tx() as db:
            cursor = db.execute(
                "DELETE FROM ontology_markings WHERE project_id=? AND marking=?",
                (project_id, marking))
            self.store._append_event(db, project_id, "ontology_marking_revoked",
                                     {"marking": marking})
        return {"project_id": project_id, "marking": marking,
                "revoked": bool(cursor.rowcount)}

    def markings(self, project_id: str) -> list[str]:
        project_id = self._project(project_id)
        with self.store._ro() as db:
            rows = db.execute(
                "SELECT marking FROM ontology_markings WHERE project_id=?"
                " ORDER BY marking", (project_id,)).fetchall()
        return [row["marking"] for row in rows]

    # -------------------------------------------------------------- sources
    def register_source(self, project_id: str, source_id: str, kind: str, *,
                        description: str = "") -> dict[str, Any]:
        project_id = self._project(project_id)
        source_id = _name(source_id, "source_id")
        if kind not in SOURCE_KINDS:
            raise OntologyError(f"kind must be one of {SOURCE_KINDS}")
        with self.store._tx() as db:
            db.execute(
                "INSERT INTO ontology_sources(project_id, source_id, kind,"
                " description, created) VALUES(?,?,?,?,?)"
                " ON CONFLICT(project_id, source_id) DO UPDATE SET"
                " kind=excluded.kind, description=excluded.description",
                (project_id, source_id, kind, str(description).strip(),
                 time.time()))
            self.store._append_event(db, project_id, "ontology_source_registered",
                                     {"source_id": source_id, "kind": kind})
        return {"project_id": project_id, "source_id": source_id, "kind": kind}

    def lineage(self, project_id: str) -> dict[str, Any]:
        project_id = self._project(project_id)
        with self.store._ro() as db:
            sources = db.execute(
                "SELECT * FROM ontology_sources WHERE project_id=?"
                " ORDER BY source_id", (project_id,)).fetchall()
            counts = db.execute(
                "SELECT source_id, type_name, COUNT(*) AS rows FROM ontology_objects"
                " WHERE project_id=? GROUP BY source_id, type_name",
                (project_id,)).fetchall()
        per_source: dict[str, dict[str, int]] = {}
        for row in counts:
            per_source.setdefault(row["source_id"], {})[row["type_name"]] = int(
                row["rows"])
        return {"project_id": project_id,
                "sources": [{"source_id": row["source_id"], "kind": row["kind"],
                             "description": row["description"],
                             "objects": sum(per_source.get(
                                 row["source_id"], {}).values()),
                             "by_type": per_source.get(row["source_id"], {})}
                            for row in sources],
                "unattributed": per_source.get("", {})}

    # -------------------------------------------------------------- objects
    def _type_spec(self, project_id: str, type_name: str) -> dict[str, Any]:
        for item in self.object_types(project_id):
            if item["type_name"] == type_name:
                return item["properties"]
        raise OntologyError(f"object type {type_name!r} is not defined")

    def _clearances(self, project_id: str) -> set[str]:
        return set(self.markings(project_id))

    def _require_clearance(self, project_id: str, markings: Iterable[str]) -> None:
        clearances = self._clearances(project_id)
        missing = sorted(set(markings) - clearances)
        if missing:
            raise OntologyError(
                "нет допуска к меткам: " + ", ".join(missing)
                + " (выдайте его явно: ontology --grant-marking)")

    def _object_id(self, type_name: str, business_key: str) -> str:
        return f"{type_name}:{business_key}"

    def upsert_object(self, project_id: str, type_name: str, business_key: str,
                      properties: Mapping[str, Any], *,
                      markings: Sequence[str] = (), source_id: str = "",
                      merge: bool = False) -> dict[str, Any]:
        project_id = self._project(project_id)
        type_name = _name(type_name, "type_name")
        business_key = _text(business_key, "business_key", limit=200)
        spec = self._type_spec(project_id, type_name)
        if not isinstance(properties, Mapping):
            raise OntologyError("properties must be an object")
        marks = sorted({_marking(item) for item in markings})
        if len(marks) > MAX_MARKINGS:
            raise OntologyError(f"markings exceeds {MAX_MARKINGS} entries")
        self._require_clearance(project_id, marks)
        if source_id:
            source_id = _name(source_id, "source_id")
        object_id = self._object_id(type_name, business_key)
        now = time.time()
        with self.store._tx() as db:
            row = db.execute(
                "SELECT * FROM ontology_objects WHERE project_id=? AND object_id=?",
                (project_id, object_id)).fetchone()
            existing: dict[str, Any] = {}
            existing_marks: list[str] = []
            if row is not None:
                existing = json.loads(row["properties_json"])
                existing_marks = json.loads(row["markings_json"])
                self._require_clearance(project_id, existing_marks)
            merged = dict(existing) if merge else {}
            for name, value in properties.items():
                if name not in spec:
                    raise OntologyError(
                        f"{name} is not a property of {type_name}")
                marking = spec[name].get("marking")
                if marking:
                    self._require_clearance(project_id, [marking])
                merged[name] = _check_value(spec[name], name, value)
            missing = [name for name, definition in spec.items()
                       if definition["required"] and name not in merged]
            if missing:
                raise OntologyError(
                    f"обязательные свойства не заполнены: {', '.join(sorted(missing))}")
            db.execute(
                "INSERT INTO ontology_objects(project_id, object_id, type_name,"
                " business_key, properties_json, markings_json, source_id,"
                " created, updated) VALUES(?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(project_id, object_id) DO UPDATE SET"
                " properties_json=excluded.properties_json,"
                " markings_json=excluded.markings_json,"
                " source_id=excluded.source_id, updated=excluded.updated",
                (project_id, object_id, type_name, business_key,
                 _canonical(merged), _canonical(marks), source_id, now, now))
            self.store._append_event(
                db, project_id,
                "ontology_object_updated" if row is not None
                else "ontology_object_created",
                {"object_id": object_id, "type_name": type_name,
                 "properties": sorted(merged), "markings": marks})
        return {"project_id": project_id, "object_id": object_id,
                "type_name": type_name, "business_key": business_key,
                "properties": merged, "markings": marks,
                "source_id": source_id, "updated": now}

    def _visible(self, clearances: set[str], markings: Sequence[str]) -> bool:
        return set(markings) <= clearances

    def _render(self, row: Mapping[str, Any], spec: Mapping[str, Any],
                clearances: set[str]) -> dict[str, Any]:
        properties = json.loads(row["properties_json"])
        redacted: list[str] = []
        visible: dict[str, Any] = {}
        for name, value in properties.items():
            marking = (spec.get(name) or {}).get("marking")
            if marking and marking not in clearances:
                redacted.append(name)
                continue
            visible[name] = value
        return {"object_id": row["object_id"], "type_name": row["type_name"],
                "business_key": row["business_key"], "properties": visible,
                "redacted": sorted(redacted),
                "markings": json.loads(row["markings_json"]),
                "source_id": row["source_id"], "updated": row["updated"]}

    def objects(self, project_id: str, type_name: str | None = None, *,
                limit: int = 200) -> dict[str, Any]:
        project_id = self._project(project_id)
        if limit < 1 or limit > 1000:
            raise OntologyError("limit must be between 1 and 1000")
        clearances = self._clearances(project_id)
        specs = {item["type_name"]: item["properties"]
                 for item in self.object_types(project_id)}
        query = "SELECT * FROM ontology_objects WHERE project_id=?"
        params: list[Any] = [project_id]
        if type_name is not None:
            if type_name not in specs:
                raise OntologyError(f"object type {type_name!r} is not defined")
            query += " AND type_name=?"
            params.append(type_name)
        query += " ORDER BY type_name, business_key"
        with self.store._ro() as db:
            rows = db.execute(query, params).fetchall()
        visible = [self._render(row, specs[row["type_name"]], clearances)
                   for row in rows if self._visible(
                       clearances, json.loads(row["markings_json"]))]
        return {"project_id": project_id, "objects": visible[:int(limit)],
                "returned": min(len(visible), int(limit)),
                "hidden": len(rows) - len(visible),
                "truncated": len(visible) > int(limit)}

    def object(self, project_id: str, object_id: str) -> dict[str, Any]:
        project_id = self._project(project_id)
        object_id = _text(object_id, "object_id", limit=300)
        clearances = self._clearances(project_id)
        specs = {item["type_name"]: item["properties"]
                 for item in self.object_types(project_id)}
        with self.store._ro() as db:
            row = db.execute(
                "SELECT * FROM ontology_objects WHERE project_id=? AND object_id=?",
                (project_id, object_id)).fetchone()
        if row is None:
            raise OntologyError(f"object {object_id!r} does not exist")
        if not self._visible(clearances, json.loads(row["markings_json"])):
            raise OntologyError(
                f"object {object_id!r} скрыт: нет допуска к его меткам")
        return self._render(row, specs[row["type_name"]], clearances)

    def search(self, project_id: str, text: str, *, type_name: str | None = None,
               limit: int = 50) -> dict[str, Any]:
        needle = _text(text, "text", limit=200).casefold()
        listing = self.objects(project_id, type_name, limit=1000)
        hits = []
        for item in listing["objects"]:
            haystack = [item["business_key"]]
            haystack.extend(value for value in item["properties"].values()
                            if isinstance(value, str))
            if any(needle in value.casefold() for value in haystack):
                hits.append(item)
            if len(hits) >= limit:
                break
        return {"project_id": project_id, "query": text, "results": hits,
                "returned": len(hits), "hidden": listing["hidden"]}

    def delete_object(self, project_id: str, object_id: str, *,
                      confirm: bool = False) -> dict[str, Any]:
        project_id = self._project(project_id)
        object_id = _text(object_id, "object_id", limit=300)
        if not confirm:
            raise OntologyError("deletion requires confirm=True")
        self.object(project_id, object_id)
        with self.store._tx() as db:
            db.execute("DELETE FROM ontology_links WHERE project_id=?"
                       " AND (from_object=? OR to_object=?)",
                       (project_id, object_id, object_id))
            cursor = db.execute(
                "DELETE FROM ontology_objects WHERE project_id=? AND object_id=?",
                (project_id, object_id))
            self.store._append_event(db, project_id, "ontology_object_deleted",
                                     {"object_id": object_id})
        return {"project_id": project_id, "object_id": object_id,
                "deleted": bool(cursor.rowcount)}

    # ---------------------------------------------------------------- links
    def link_objects(self, project_id: str, link_name: str, from_object: str,
                     to_object: str) -> dict[str, Any]:
        project_id = self._project(project_id)
        link_name = _name(link_name, "link_name")
        definition = {item["link_name"]: item for item in
                      self.link_types(project_id)}.get(link_name)
        if definition is None:
            raise OntologyError(f"link type {link_name!r} is not defined")
        ends = {}
        for object_id, expected in ((from_object, definition["from_type"]),
                                    (to_object, definition["to_type"])):
            item = self.object(project_id, object_id)
            if item["type_name"] != expected:
                raise OntologyError(
                    f"{link_name} expects {expected} here, got {item['type_name']}")
            ends[object_id] = item
        link_id = "lnk-" + _digest(link_name, from_object, to_object)
        with self.store._tx() as db:
            db.execute(
                "INSERT INTO ontology_links(project_id, link_id, link_name,"
                " from_object, to_object, created) VALUES(?,?,?,?,?,?)"
                " ON CONFLICT(project_id, link_id) DO NOTHING",
                (project_id, link_id, link_name, from_object, to_object,
                 time.time()))
            self.store._append_event(db, project_id, "ontology_link_created",
                                     {"link_name": link_name, "link_id": link_id,
                                      "from_object": from_object,
                                      "to_object": to_object})
        return {"project_id": project_id, "link_id": link_id,
                "link_name": link_name, "from_object": from_object,
                "to_object": to_object}

    def links(self, project_id: str, object_id: str | None = None) -> list[dict[str, Any]]:
        project_id = self._project(project_id)
        query = "SELECT * FROM ontology_links WHERE project_id=?"
        params: list[Any] = [project_id]
        if object_id is not None:
            query += " AND (from_object=? OR to_object=?)"
            params.extend([object_id, object_id])
        with self.store._ro() as db:
            rows = db.execute(query + " ORDER BY link_name, link_id",
                              params).fetchall()
        return [{"link_id": row["link_id"], "link_name": row["link_name"],
                 "from_object": row["from_object"], "to_object": row["to_object"]}
                for row in rows]

    def traverse(self, project_id: str, object_id: str, *,
                 link_name: str | None = None, depth: int = 1) -> dict[str, Any]:
        project_id = self._project(project_id)
        if depth < 1 or depth > MAX_DEPTH:
            raise OntologyError(f"depth must be between 1 and {MAX_DEPTH}")
        root = self.object(project_id, object_id)
        nodes = {root["object_id"]: root}
        edges: list[dict[str, Any]] = []
        frontier = [root["object_id"]]
        truncated = False
        for _ in range(int(depth)):
            next_frontier: list[str] = []
            for current in frontier:
                for edge in self.links(project_id, current):
                    if link_name is not None and edge["link_name"] != link_name:
                        continue
                    other = (edge["to_object"] if edge["from_object"] == current
                             else edge["from_object"])
                    if other in nodes:
                        if edge not in edges:
                            edges.append(edge)
                        continue
                    try:
                        node = self.object(project_id, other)
                    except OntologyError:
                        continue
                    if len(nodes) >= MAX_NODES:
                        truncated = True
                        break
                    nodes[other] = node
                    edges.append(edge)
                    next_frontier.append(other)
            if truncated or not next_frontier:
                break
            frontier = next_frontier
        return {"project_id": project_id, "root": object_id,
                "nodes": list(nodes.values()), "edges": edges,
                "truncated": truncated}

    # -------------------------------------------------------------- actions
    def apply_action(self, project_id: str, action_name: str, object_id: str,
                     patch: Mapping[str, Any], *, approval_id: str | None = None,
                     requested_by: str = "", ttl_seconds: int = 3600) -> dict[str, Any]:
        """Stage the change, or apply it atomically when an approval covers it."""
        project_id = self._project(project_id)
        action_name = _name(action_name, "action_name")
        definition = {item["action_name"]: item for item in
                      self.actions(project_id)}.get(action_name)
        if definition is None:
            raise OntologyError(f"action {action_name!r} is not defined")
        target = self.object(project_id, object_id)
        if target["type_name"] != definition["target_type"]:
            raise OntologyError(
                f"{action_name} targets {definition['target_type']},"
                f" not {target['type_name']}")
        if not isinstance(patch, Mapping) or not patch:
            raise OntologyError("patch must be a non-empty object")
        spec = self._type_spec(project_id, target["type_name"])
        validated: dict[str, Any] = {}
        for name, value in patch.items():
            if name not in spec:
                raise OntologyError(f"{name} is not a property of"
                                    f" {target['type_name']}")
            marking = spec[name].get("marking")
            if marking:
                self._require_clearance(project_id, [marking])
            validated[name] = _check_value(spec[name], name, value)
        scope = {"action": action_name, "object_id": object_id,
                 "patch": validated}
        if definition["requires_approval"] and approval_id is None:
            staged_id = "ont-" + _digest(action_name, object_id, validated,
                                         str(time.time_ns()))
            self.store.request_approval(
                project_id, staged_id, action_name, details=scope,
                ttl_seconds=ttl_seconds, requested_by=requested_by)
            return {"project_id": project_id, "status": "staged",
                    "action_name": action_name, "object_id": object_id,
                    "approval_id": staged_id, "scope": scope,
                    "note": "изменение не применено: ждёт решения человека"}
        now = time.time()
        with self.store._tx() as db:
            if approval_id is not None:
                self.store._consume_approval_locked(db, project_id,
                                                    approval_id, scope)
            row = db.execute(
                "SELECT properties_json FROM ontology_objects"
                " WHERE project_id=? AND object_id=?",
                (project_id, object_id)).fetchone()
            if row is None:
                raise OntologyError(f"object {object_id!r} disappeared")
            merged = json.loads(row["properties_json"])
            merged.update(validated)
            db.execute(
                "UPDATE ontology_objects SET properties_json=?, updated=?"
                " WHERE project_id=? AND object_id=?",
                (_canonical(merged), now, project_id, object_id))
            self.store._append_event(
                db, project_id, "ontology_action_applied",
                {"action_name": action_name, "object_id": object_id,
                 "properties": sorted(validated),
                 "approval_id": approval_id})
        return {"project_id": project_id, "status": "applied",
                "action_name": action_name, "object_id": object_id,
                "properties": sorted(validated), "approval_id": approval_id,
                "updated": now}

    # -------------------------------------------------------------- summary
    def summary(self, project_id: str) -> dict[str, Any]:
        project_id = self._project(project_id)
        with self.store._ro() as db:
            per_type = db.execute(
                "SELECT type_name, COUNT(*) AS rows FROM ontology_objects"
                " WHERE project_id=? GROUP BY type_name ORDER BY type_name",
                (project_id,)).fetchall()
            links = db.execute(
                "SELECT COUNT(*) AS rows FROM ontology_links WHERE project_id=?",
                (project_id,)).fetchone()
            marked = db.execute(
                "SELECT COUNT(*) AS rows FROM ontology_objects WHERE project_id=?"
                " AND markings_json<>'[]'", (project_id,)).fetchone()
        hidden = self.objects(project_id, limit=1000)["hidden"]
        clearances = self._clearances(project_id)
        return {"project_id": project_id,
                "object_types": len(self.object_types(project_id)),
                "link_types": len(self.link_types(project_id)),
                "actions": len(self.actions(project_id)),
                "objects": sum(int(row["rows"]) for row in per_type),
                "by_type": {row["type_name"]: int(row["rows"])
                            for row in per_type},
                "links": int(links["rows"] or 0),
                "marked_objects": int(marked["rows"] or 0),
                "markings_granted": sorted(clearances),
                "objects_withheld": hidden}
