"""Project entities exposed as revision-based sync documents.

``sync.SyncStore`` moves opaque JSON documents with revisions and conflict
detection; it does not know what those documents mean. This module gives them a
meaning: every task, memory note, decision and specification record of a project
becomes a document with a stable id, so a thin client (phone, desktop, CLI) can
pull the project state over the one authenticated HTTP boundary instead of a
second API.

Two rules keep the two directions safe:

* publishing is server-authoritative and change-detected — a document is written
  only when its payload actually differs, so repeated publishes do not churn
  revisions;
* importing is restricted to ``task:`` documents, because a client legitimately
  originates work. Memory, decisions and specification records are append-only
  ledgers written through their own APIs, so a client import of those is refused
  rather than silently appended to another device's history.
"""
from __future__ import annotations

import json
from typing import Any, Iterable, Sequence

from .memory import BrainMemory
from .store import BrainStore
from .sync import SyncConflict, SyncStore

DOC_TASKS = "task"
DOC_MEMORY = "memory"
DOC_DECISION = "decision"
DOC_SPEC = "spec"
DOC_PREFIXES = (DOC_TASKS, DOC_MEMORY, DOC_DECISION, DOC_SPEC)
IMPORTABLE_PREFIXES = (DOC_TASKS,)

TASK_STATUSES = ("queued", "in_progress", "completed", "failed", "blocked", "cancelled")
MAX_PUBLISH_DOCUMENTS = 1000
MAX_IMPORT_DEPTH = 32


def document_id(prefix: str, entity_id: Any) -> str:
    if prefix not in DOC_PREFIXES:
        raise ValueError(f"prefix must be one of {DOC_PREFIXES}")
    return f"{prefix}:{entity_id}"


def split_document_id(doc_id: str) -> tuple[str, str]:
    prefix, _, entity = str(doc_id).partition(":")
    if not _ or not entity.strip():
        raise ValueError(f"document id {doc_id!r} must look like 'kind:id'")
    if prefix not in DOC_PREFIXES:
        raise ValueError(f"document id {doc_id!r} has an unknown kind {prefix!r}")
    return prefix, entity


def _json_value(value: Any) -> Any:
    """Rows keep JSON in text columns; documents must carry real structures."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def task_document(task: dict[str, Any]) -> dict[str, Any]:
    return {
        "task_id": task["task_id"],
        "kind": task["kind"],
        "title": task["title"],
        "status": task["status"],
        "priority": int(task.get("priority", 0)),
        "attempts": int(task.get("attempts", 0)),
        "max_attempts": int(task.get("max_attempts", 3)),
        "depends_on": list(task.get("depends_on") or ()),
        "payload": _json_value(task.get("payload_json", task.get("payload", {}))) or {},
        "result": _json_value(task.get("result_json", task.get("result"))),
        "error": task.get("error"),
        "created": task.get("created"),
        "updated": task.get("updated"),
    }


def memory_document(note: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(note["id"]),
        "kind": note["kind"],
        "domain": note.get("domain", "general"),
        "task_id": note.get("task_id"),
        "content": note["content"],
        "created": note.get("created"),
    }


def decision_document(decision: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(decision["id"]),
        "task_id": decision.get("task_id"),
        "domain": decision.get("domain", "general"),
        "decision": decision["decision"],
        "reason": decision.get("reason", ""),
        "alternatives": decision.get("alternatives", ""),
        "rationale": decision.get("rationale", ""),
        "status": decision.get("status", "active"),
        "superseded_by": decision.get("superseded_by"),
        "outcome": decision.get("outcome", "pending"),
        "expected_value": decision.get("expected_value", 0.0),
        "actual_value": decision.get("actual_value"),
        "created": decision.get("created"),
        "updated": decision.get("updated"),
    }


def spec_document(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(record["id"]),
        "kind": record["kind"],
        "title": record["title"],
        "detail": record.get("detail", ""),
        "status": record["status"],
        "created": record.get("created"),
        "updated": record.get("updated"),
    }


class EntitySync:
    """Publish, pull and import project entities as sync documents."""

    def __init__(self, store: BrainStore, memory: BrainMemory,
                 sync: SyncStore) -> None:
        self.store = store
        self.memory = memory
        self.sync = sync

    # ------------------------------------------------------------ snapshot
    def snapshot(self, project_id: str, *,
                 limit: int = MAX_PUBLISH_DOCUMENTS) -> dict[str, dict[str, Any]]:
        """Current entity state of one project, keyed by document id."""
        if not 1 <= int(limit) <= MAX_PUBLISH_DOCUMENTS:
            raise ValueError(f"limit must be between 1 and {MAX_PUBLISH_DOCUMENTS}")
        documents: dict[str, dict[str, Any]] = {}
        for task in self.store.list_tasks(project_id):
            documents[document_id(DOC_TASKS, task["task_id"])] = task_document(task)
        for note in self.memory.recall(project_id=project_id, limit=1000):
            documents[document_id(DOC_MEMORY, note["id"])] = memory_document(note)
        for decision in self.memory.list_decisions(project_id, limit=1000):
            documents[document_id(DOC_DECISION, decision["id"])] = decision_document(decision)
        for record in self.memory.list_spec(project_id):
            documents[document_id(DOC_SPEC, record["id"])] = spec_document(record)
        if len(documents) > int(limit):
            ordered = sorted(documents)
            kept = ordered[:int(limit)]
            documents = {doc_id: documents[doc_id] for doc_id in kept}
        return documents

    # ------------------------------------------------------------- publish
    def publish(self, project_id: str, device_id: str, *,
                doc_ids: Iterable[str] | None = None,
                limit: int = MAX_PUBLISH_DOCUMENTS,
                token: str | None = None) -> dict[str, Any]:
        """Write changed entities as documents; unchanged ones keep their revision."""
        snapshot = self.snapshot(project_id, limit=limit)
        wanted = set(doc_ids) if doc_ids is not None else None
        published: list[str] = []
        unchanged: list[str] = []
        for doc_id in sorted(snapshot):
            if wanted is not None and doc_id not in wanted:
                continue
            payload = snapshot[doc_id]
            current = self.sync.get(project_id, doc_id)
            if current["payload"] == payload:
                unchanged.append(doc_id)
                continue
            revision = int(current["revision"])
            self.sync.apply(project_id, doc_id, device_id,
                            base_revision=revision, payload=payload,
                            op_id=f"publish:{project_id}:{doc_id}:{revision + 1}",
                            token=token)
            published.append(doc_id)
        return {"project_id": project_id, "published": published,
                "unchanged": unchanged,
                "published_count": len(published),
                "unchanged_count": len(unchanged)}

    # ---------------------------------------------------------------- pull
    def pull(self, project_id: str, *,
             doc_ids: Iterable[str] | None = None) -> dict[str, Any]:
        """Documents the server holds for a project, payloads included."""
        wanted = set(doc_ids) if doc_ids is not None else None
        documents: list[dict[str, Any]] = []
        for row in self.sync.list_documents(project_id):
            if wanted is not None and row["doc_id"] not in wanted:
                continue
            stored = self.sync.get(project_id, row["doc_id"])
            documents.append({
                "doc_id": stored["doc_id"],
                "revision": stored["revision"],
                "payload": stored["payload"],
                "updated_at": stored["updated_at"],
                "updated_by": stored["updated_by"],
            })
        return {"project_id": project_id, "documents": documents,
                "count": len(documents)}

    # -------------------------------------------------------------- import
    def import_document(self, project_id: str, doc_id: str, device_id: str, *,
                        base_revision: int, op_id: str,
                        payload: Any = None,
                        token: str | None = None) -> dict[str, Any]:
        """Create a task from a client document; refuse anything else.

        The revision is checked before the store is touched, so a stale base
        never creates a task. ``op_id`` makes a retried import a no-op, and the
        task itself is created through ``add_task_once`` with an idempotency key
        derived from the document, so a duplicate document cannot duplicate work.

        ``payload`` is the client's document body; when it is omitted the body
        already stored by ``sync.apply`` is used, which supports the two-step
        "write the document, then materialise it" flow of a thin client.
        """
        prefix, entity_id = split_document_id(doc_id)
        if prefix not in IMPORTABLE_PREFIXES:
            raise ValueError(
                f"only {IMPORTABLE_PREFIXES[0]}: documents can be imported; "
                f"{prefix!r} records are written through their own API")
        if not op_id.strip():
            raise ValueError("op_id is required")
        current = self.sync.get(project_id, doc_id)
        if int(base_revision) != int(current["revision"]):
            raise SyncConflict(
                f"document {doc_id!r} is at revision {current['revision']}, "
                f"client based on {base_revision}",
                server_revision=int(current["revision"]),
                server_payload=current["payload"])
        if payload is None:
            payload = current["payload"]
            if payload is None:
                raise KeyError(doc_id)
        fields = self._validate_task_document(payload)
        task, created = self.store.add_task_once(
            project_id, entity_id, fields["kind"], fields["title"],
            payload=fields["payload"], depends_on=fields["depends_on"],
            priority=fields["priority"], max_attempts=fields["max_attempts"],
            idempotency_key=f"sync:{doc_id}")
        # Store the server's own view of the task, not the client body: a
        # document that disagreed with the row would be reported stale by
        # status() the moment it was written.
        result = self.sync.apply(project_id, doc_id, device_id,
                                 base_revision=base_revision,
                                 payload=task_document(task),
                                 op_id=op_id, token=token)
        return {"doc_id": doc_id, "created": created, "task": task,
                "sync": result.to_dict()}

    @staticmethod
    def _validate_task_document(payload: Any) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("a task document must be an object")
        kind = payload.get("kind")
        title = payload.get("title")
        if not isinstance(kind, str) or not kind.strip():
            raise ValueError("a task document needs a non-empty kind")
        if not isinstance(title, str) or not title.strip():
            raise ValueError("a task document needs a non-empty title")
        status = payload.get("status", "queued")
        if status != "queued":
            raise ValueError(
                f"a client may only submit queued work, not status {status!r}; "
                "execution state belongs to the server")
        depends_on = payload.get("depends_on") or []
        if not isinstance(depends_on, (list, tuple)) or len(depends_on) > MAX_IMPORT_DEPTH:
            raise ValueError("depends_on must be a list of task ids")
        depends_on = [str(item) for item in depends_on]
        priority = payload.get("priority", 0)
        if not isinstance(priority, int):
            raise ValueError("priority must be an integer")
        max_attempts = payload.get("max_attempts", 3)
        if not isinstance(max_attempts, int) or not 1 <= max_attempts <= 20:
            raise ValueError("max_attempts must be between 1 and 20")
        body = payload.get("payload") or {}
        if not isinstance(body, dict):
            raise ValueError("payload must be an object")
        return {"kind": kind.strip(), "title": title.strip(),
                "depends_on": depends_on, "priority": priority,
                "max_attempts": max_attempts, "payload": body}

    # --------------------------------------------------------------- report
    def status(self, project_id: str) -> dict[str, Any]:
        """How much of the live project state has been published."""
        live = self.snapshot(project_id)
        stored = {row["doc_id"]: row["revision"]
                  for row in self.sync.list_documents(project_id)}
        missing = sorted(set(live) - set(stored))
        stale = sorted(doc_id for doc_id in set(live) & set(stored)
                       if self.sync.get(project_id, doc_id)["payload"] != live[doc_id])
        return {"project_id": project_id, "live": len(live),
                "published": len(stored), "missing": missing,
                "stale": stale,
                "in_sync": not missing and not stale}


def describe_document(doc_id: str, payload: Any) -> dict[str, Any]:
    """Small, redaction-safe summary used by the CLI and the server."""
    prefix, entity_id = split_document_id(doc_id)
    summary: dict[str, Any] = {"doc_id": doc_id, "kind": prefix, "id": entity_id}
    if isinstance(payload, dict):
        for field in ("title", "status", "kind"):
            if field in payload:
                summary[field] = payload[field]
    return summary


__all__ = [
    "DOC_PREFIXES",
    "IMPORTABLE_PREFIXES",
    "EntitySync",
    "decision_document",
    "describe_document",
    "document_id",
    "memory_document",
    "spec_document",
    "split_document_id",
    "task_document",
]
