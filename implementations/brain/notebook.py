"""A reproducible calculation notebook: several unit-checked steps, re-runnable.

A single recorded calculation proves one number. Engineering work needs a chain
of them sharing inputs, and it needs to be re-runnable: if the arithmetic or a
step changes, the notebook must say so instead of quietly reporting new numbers
under an old name.

A notebook is an ordered list of named steps. Each step is an expression that
`science.evaluate` can fold with dimensional checking; a later step may embed
``{{name}}`` to reuse an earlier result, so the inputs live in one place. On
save every step is evaluated, a failing step is refused by name, and the body is
stored with its sha256. On run the steps are evaluated again from the stored
expressions and each result is compared with the stored one; a difference is
reported as not reproducible, never smoothed over.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Mapping, Sequence

from .science import UnitError, evaluate
from .store import BrainStore

_REFERENCE = re.compile(r"\{\{\s*([A-Za-zА-Яа-яЁё0-9_]{1,40})\s*\}\}")


class NotebookError(ValueError):
    """A notebook that cannot be built or re-run as written."""


def _body(steps: Sequence[Mapping[str, Any]],
          results: Sequence[Mapping[str, Any]]) -> str:
    """The stored document: the steps and the numbers they produced."""
    return json.dumps({
        "steps": [dict(step) for step in steps],
        "results": [{"name": item["name"], "as_text": item["as_text"],
                     "resolved": item.get("resolved", ""),
                     "unit": item.get("unit", "")}
                    for item in results],
    }, ensure_ascii=False, sort_keys=True, indent=2)


def _hash(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _clean_steps(steps: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    if not steps:
        raise NotebookError("a notebook needs at least one step")
    cleaned: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in steps:
        if not isinstance(raw, Mapping):
            raise NotebookError("every step must be an object")
        name = str(raw.get("name") or "").strip()
        if not name:
            raise NotebookError("every step needs a name")
        if not re.fullmatch(r"[A-Za-zА-Яа-яЁё0-9_]{1,40}", name):
            raise NotebookError(
                f"step name {name!r} may only use letters, digits and underscores")
        if name in seen:
            raise NotebookError(f"step {name} is defined twice")
        seen.add(name)
        expression = str(raw.get("expression") or "").strip()
        if not expression:
            raise NotebookError(f"step {name} has no expression")
        cleaned.append({"name": name, "expression": expression,
                        "note": str(raw.get("note") or "").strip()[:500]})
    return cleaned


class Notebook:
    """Build, store and re-run calculation notebooks."""

    def __init__(self, store: BrainStore) -> None:
        self.store = store

    def evaluate(self, steps: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """Fold every step in order, substituting earlier results by name."""
        results: list[dict[str, Any]] = []
        values: dict[str, str] = {}
        for step in steps:
            expression = step["expression"]

            def substitute(match: re.Match[str]) -> str:
                key = match.group(1)
                if key not in values:
                    raise NotebookError(
                        f"step {step['name']} refers to {key}, which is not"
                        " defined above it")
                return values[key]

            resolved = _REFERENCE.sub(substitute, expression)
            try:
                quantity = evaluate(resolved)
            except UnitError as exc:
                raise NotebookError(f"step {step['name']}: {exc}") from exc
            value = f"{quantity.value:g} {quantity.unit.symbol}".strip()
            values[step["name"]] = value
            results.append({"name": step["name"], "expression": expression,
                            "resolved": resolved, "value": quantity.value,
                            "unit": quantity.unit.symbol, "as_text": value,
                            "note": step.get("note", "")})
        return results

    def create(self, project_id: str, title: Any, steps: Sequence[Mapping[str, Any]],
               notebook_id: str | None = None) -> dict[str, Any]:
        self.store.get_project(project_id)
        clean_title = str(title or "").strip()
        if not clean_title:
            raise NotebookError("a notebook needs a title")
        cleaned = _clean_steps(steps)
        results = self.evaluate(cleaned)
        body = _body(cleaned, results)
        identifier = (notebook_id or clean_title).strip()
        if not identifier:
            raise NotebookError("a notebook needs an id")
        saved = self.store.save_notebook(project_id, identifier, clean_title[:200],
                                        body, _hash(body))
        self.store.log_event(project_id, "notebook_saved", {
            "notebook_id": identifier, "steps": len(cleaned),
            "sha256": saved["sha256"]})
        return self.get(project_id, identifier)

    def get(self, project_id: str, notebook_id: str) -> dict[str, Any]:
        row = self.store.get_notebook(project_id, notebook_id)
        document = json.loads(row["body"])
        return {"notebook_id": row["notebook_id"], "project_id": row["project_id"],
                "title": row["title"], "steps": document["steps"],
                "results": document["results"], "sha256": row["sha256"],
                "created": row["created"], "updated": row["updated"]}

    def run(self, project_id: str, notebook_id: str) -> dict[str, Any]:
        """Re-evaluate the stored steps and compare with the numbers on record."""
        row = self.store.get_notebook(project_id, notebook_id)
        document = json.loads(row["body"])
        steps = document["steps"]
        recorded = {item["name"]: item["as_text"] for item in document["results"]}
        hash_ok = _hash(_body(steps, document["results"])) == row["sha256"]
        try:
            recomputed = self.evaluate(steps)
            error = None
        except NotebookError as exc:
            recomputed, error = [], str(exc)
        compared = []
        for item in recomputed:
            expected = recorded.get(item["name"])
            compared.append({"name": item["name"], "recorded": expected,
                             "recomputed": item["as_text"],
                             "matches": expected == item["as_text"]})
        reproducible = (hash_ok and error is None and bool(compared)
                        and all(item["matches"] for item in compared))
        self.store.log_event(project_id, "notebook_run", {
            "notebook_id": notebook_id, "reproducible": reproducible,
            "sha256": row["sha256"]})
        return {"notebook_id": notebook_id, "project_id": project_id,
                "title": row["title"], "reproducible": reproducible,
                "hash_matches": hash_ok, "steps": compared, "error": error,
                "sha256": row["sha256"]}

    def list(self, project_id: str) -> list[dict[str, Any]]:
        return self.store.list_notebooks(project_id)

    def markdown(self, project_id: str, notebook_id: str) -> str:
        notebook = self.get(project_id, notebook_id)
        lines = [f"# Расчётная тетрадь: {notebook['title']}", "",
                 f"sha256 тела: `{notebook['sha256']}`", "",
                 "| шаг | выражение | результат | примечание |",
                 "| --- | --- | --- | --- |"]
        by_name = {item["name"]: item for item in notebook["steps"]}
        for item in notebook["results"]:
            step = by_name.get(item["name"], {})
            lines.append(f"| {item['name']} | `{step.get('expression', '')}` |"
                         f" {item['as_text']} | {step.get('note', '')} |")
        lines += ["", "Каждый шаг пересчитывается с проверкой размерности; "
                      "повторный запуск сверяется с сохранённым телом по sha256."]
        return "\n".join(lines)
