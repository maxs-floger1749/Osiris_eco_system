"""Reproducible provider benchmark: quality, latency and cost per model.

The suite is fixed and offline: prompts, required terms and quality checks are
deterministic, so two runs against the same provider configuration produce
comparable numbers. It measures one provider at a time through
``ModelRouter.complete_with`` so the ranking is not distorted by fallback.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from .router import ModelRouter, RouterError

DEFAULT_MIN_CHARS = 60
STUB_MARKERS = ("todo: implement", "lorem ipsum", "as an ai language model",
                "заглушка", "not implemented")


@dataclass(frozen=True)
class BenchmarkTask:
    name: str
    capability: str
    prompt: str
    required_terms: tuple[str, ...] = ()
    forbidden_terms: tuple[str, ...] = STUB_MARKERS
    min_chars: int = DEFAULT_MIN_CHARS

    def evaluate(self, text: str) -> tuple[bool, list[str]]:
        reasons: list[str] = []
        body = (text or "").strip()
        if len(body) < self.min_chars:
            reasons.append(f"output shorter than {self.min_chars} characters")
        lowered = body.lower()
        for term in self.required_terms:
            if term.lower() not in lowered:
                reasons.append(f"missing required term: {term}")
        for term in self.forbidden_terms:
            if term.lower() in lowered:
                reasons.append(f"stub marker: {term}")
        return (not reasons, reasons)


DEFAULT_TASKS: tuple[BenchmarkTask, ...] = (
    BenchmarkTask(
        name="plan_steps",
        capability="planning",
        prompt="Составь план из трёх шагов для проверки резервного копирования.",
        required_terms=("шаг",),
        min_chars=80,
    ),
    BenchmarkTask(
        name="code_review",
        capability="coding",
        prompt="Найди ошибку: def f(x): return x / 0",
        required_terms=("делен",),
        min_chars=60,
    ),
    BenchmarkTask(
        name="reasoning_compare",
        capability="reasoning",
        prompt="Сравни SQLite и Postgres для офлайн-приложения.",
        required_terms=("sqlite", "postgres"),
        min_chars=80,
    ),
    BenchmarkTask(
        name="research_summary",
        capability="research",
        prompt="Кратко опиши, что такое детерминированная симуляция.",
        required_terms=("детермин",),
        min_chars=60,
    ),
    BenchmarkTask(
        name="verify_claim",
        capability="verification",
        prompt="Проверь утверждение: «все провайдеры всегда бесплатны».",
        required_terms=("неверно",),
        min_chars=50,
    ),
)


@dataclass
class ProviderReport:
    name: str
    model: str
    results: list[dict[str, Any]] = field(default_factory=list)
    latency_ms: float = 0.0
    cost: float = 0.0
    tokens: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def passed(self) -> int:
        return sum(1 for item in self.results if item["ok"])

    @property
    def total(self) -> int:
        return len(self.results)

    def to_dict(self) -> dict[str, Any]:
        total = self.total
        return {
            "name": self.name,
            "model": self.model,
            "passed": self.passed,
            "total": total,
            "pass_rate": round(self.passed / total, 4) if total else 0.0,
            "avg_latency_ms": round(self.latency_ms / total, 3) if total else 0.0,
            "cost": round(self.cost, 6),
            "tokens": self.tokens,
            "errors": self.errors,
            "results": self.results,
        }


def run_benchmark(router: ModelRouter,
                  tasks: Iterable[BenchmarkTask] = DEFAULT_TASKS,
                  providers: Iterable[str] | None = None) -> dict[str, Any]:
    """Measure every requested provider on the fixed suite and rank them."""
    suite = tuple(tasks)
    if not suite:
        raise ValueError("benchmark needs at least one task")
    names = list(providers) if providers is not None else router.adapter_names()
    if not names:
        raise RouterError("no providers configured for benchmarking")
    reports: list[ProviderReport] = []
    for name in names:
        spec = next((item for item in router.providers if item.name == name), None)
        if spec is None:
            raise RouterError(f"provider {name!r} is not configured")
        report = ProviderReport(name=name, model=spec.model)
        for task in suite:
            try:
                result = router.complete_with(name, "benchmark", task.prompt,
                                              capability=task.capability)
            except RouterError as exc:
                report.errors.append(str(exc))
                report.results.append({"task": task.name, "ok": False,
                                       "reasons": [str(exc)], "latency_ms": 0.0,
                                       "cost": 0.0, "tokens": 0})
                continue
            ok, reasons = task.evaluate(result.text) if result.ok else (
                False, [result.error or "provider call failed"])
            report.results.append({"task": task.name, "ok": ok, "reasons": reasons,
                                   "latency_ms": round(result.latency_ms, 3),
                                   "cost": result.estimated_cost,
                                   "tokens": result.estimated_tokens})
            report.latency_ms += result.latency_ms
            report.cost += result.estimated_cost
            report.tokens += result.estimated_tokens
        reports.append(report)

    ranked = sorted(reports, key=lambda item: (-item.passed, item.cost, item.name))
    return {
        "ok": bool(ranked and ranked[0].passed == len(suite)),
        "tasks": [task.name for task in suite],
        "providers": [item.to_dict() for item in reports],
        "ranking": [item.name for item in ranked],
        "best": ranked[0].name if ranked else None,
        "limits": ("Промпты и проверки фиксированы; качество оценивается по "
                   "наличию обязательных терминов, длине и отсутствию заглушек. "
                   "Результат не доказывает пригодность модели для "
                   "непроверенных доменов."),
    }
