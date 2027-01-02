"""The cross-project task graph: submit, inspect, and report shared context.

One Brain, several projects. A task in one project may depend on a task in
another, and the queue — not a new scheduler — enforces that order, because the
dependency edge is stored in the same table the dispatcher already reads. This
module only adds what the queue does not have: an atomic multi-project submit, a
graph-shaped view, and a decision log that spans projects.
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence

from .store import BrainStore

MAX_GRAPH_DECISIONS = 200


class GraphError(ValueError):
    """The requested graph cannot be built as asked."""


class TaskGraph:
    """A thin, read-mostly service over the store's dependency edges."""

    def __init__(self, store: BrainStore, memory: Any = None) -> None:
        self.store = store
        self.memory = memory

    def submit(self, nodes: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """Queue every node and edge at once, or refuse the whole graph."""
        try:
            return self.store.add_task_graph(nodes)
        except GraphError:
            raise
        except ValueError as exc:
            raise GraphError(str(exc)) from None

    def snapshot(self, project_ids: Sequence[str] | None = None) -> dict[str, Any]:
        return self.store.graph_snapshot(project_ids)

    def shared_decisions(self, project_ids: Sequence[str],
                         limit: int = 50) -> dict[str, Any]:
        """The decision log of several projects in one chronological view."""
        if not 1 <= int(limit) <= MAX_GRAPH_DECISIONS:
            raise ValueError(f"limit must be between 1 and {MAX_GRAPH_DECISIONS}")
        if self.memory is None:
            raise GraphError("a shared decision log needs the memory layer")
        items: list[dict[str, Any]] = []
        for project_id in project_ids:
            self.store.get_project(project_id)
            for row in self.memory.list_decisions(project_id, limit=limit):
                items.append({**row, "project_id": project_id})
        items.sort(key=lambda row: (row.get("created") or "", row.get("id") or 0),
                   reverse=True)
        return {"projects": list(project_ids), "items": items[:limit],
                "count": len(items[:limit])}

    def describe(self, project_ids: Sequence[str] | None = None) -> dict[str, Any]:
        """The graph, its readiness, the shared decisions and each project's context."""
        snapshot = self.snapshot(project_ids)
        projects = list(project_ids or snapshot["projects"])
        report: dict[str, Any] = {"graph": snapshot, "projects": projects}
        if projects:
            report["decisions"] = self.shared_decisions(projects, limit=20)
            report["context"] = {project_id: self.store.get_context(project_id)["items"]
                                 for project_id in projects}
        return report
