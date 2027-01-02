"""EVA, the companion persona: consent, provenance and honest health summaries.

EVA is a persona of the one Brain, not a second assistant: it owns no model, no
memory and no credentials. What it does own is the part that must not be improvised -
who agreed to what, which observation came from a device and which the person typed,
and what a summary is allowed to claim.

Three rules are enforced here rather than requested in a prompt:

* consent is per purpose and revocable; reading health data without the
  ``health_reading`` grant is refused, not merely discouraged;
* every observation keeps its unit, timestamp, quality and provenance, so a
  device reading, a typed value and an estimate never become one anonymous number;
* a summary reports counts, gaps and staleness, and never diagnoses, never adjusts
  medication and never turns a single reading into a clinical fact.

Health values do not leave this module's own tables: audit rows record the action,
the purpose and the kind of data, never the measured value.
"""
from __future__ import annotations

import math
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterator, Mapping, Sequence

from .science import UnitError, parse_unit

PURPOSES = (
    "health_reading",
    "fitness_reading",
    "ontology_write",
    "health_reminders",
    "microphone_session",
    "notifications",
    "personalization",
    "emergency_contact",
    "cloud_processing",
)
AUDIO_MODES = ("push_to_talk", "wake_word_local", "active_session")
SOURCES = ("device", "user", "estimated")
FIXTURE_MAX_SAMPLES = 5000
DEFAULT_STALE_DAYS = 7
SPARSE_POINTS = 3

DISCLAIMER = (
    "Это информационная сводка, а не медицинское заключение. Она не ставит "
    "диагноз, не оценивает неотложность и не предлагает менять лечение или "
    "дозировки; при вопросах о здоровье обратитесь к квалифицированному врачу, "
    "а при подозрении на неотложное состояние — в службу экстренной помощи."
)
TRANSPARENCY = (
    "Она ИИ-система, а не человек: не заявляет о чувствах, не изображает "
    "человеческие отношения, не поощряет зависимость и не заменяет живое общение."
)

_MEDICAL_ADVICE = re.compile(
    r"диагноз|диагностир|что у меня|чем лечить|какое лекарств|какую доз"
    r"|дозировк|назначь|выпиши рецепт|отмени лекарств|стоит ли прекратить приём"
    r"|diagnos|what disease|prescribe|dosage|should i stop taking",
    re.IGNORECASE,
)
_EMERGENCY = re.compile(r"болит сердц|не могу дышать|потерял сознани|инсульт"
                        r"|chest pain|can't breathe|can not breathe|stroke",
                        re.IGNORECASE)


class CompanionError(ValueError):
    """A companion request the module refuses to carry out."""


class ConsentError(CompanionError):
    """A purpose was used without an active grant."""


class MedicalBoundaryError(CompanionError):
    """The request asked the companion to act as a clinician."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _parse_moment(value: Any) -> datetime:
    if isinstance(value, datetime):
        moment = value
    else:
        text = str(value or "").strip()
        if not text:
            raise CompanionError("observation needs a measured_at timestamp")
        try:
            moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            try:
                moment = datetime.combine(date.fromisoformat(text),
                                         datetime.min.time())
            except ValueError:
                raise CompanionError(
                    f"measured_at {text!r} is not an ISO date or timestamp") from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    if moment > _now() + timedelta(days=1):
        raise CompanionError("measured_at cannot be in the future")
    return moment


@dataclass(frozen=True)
class CompanionProfile:
    """The user's choices about how the companion behaves."""

    name: str = "EVA"
    language: str = "ru"
    voice: str = ""
    warmth: float = 0.6
    initiative: float = 0.3
    memory_preference: str = "project"
    ai_disclosure: bool = True

    def problems(self) -> list[str]:
        issues: list[str] = []
        if not str(self.name or "").strip():
            issues.append("профиль требует имя")
        if not 0.0 <= float(self.warmth) <= 1.0:
            issues.append("warmth должна быть между 0 и 1")
        if not 0.0 <= float(self.initiative) <= 1.0:
            issues.append("initiative должна быть между 0 и 1")
        if self.memory_preference not in ("project", "session", "minimal"):
            issues.append("memory_preference: project, session или minimal")
        if not self.ai_disclosure:
            issues.append("раскрытие того, что это ИИ, отключать нельзя")
        return issues


@dataclass(frozen=True)
class HealthObservation:
    """One measurement with the provenance that makes it usable."""

    kind: str
    value: float
    unit: str
    measured_at: Any
    source: str = "device"
    note: str = ""
    quality: str = ""

    def problems(self) -> list[str]:
        issues: list[str] = []
        if not str(self.kind or "").strip():
            issues.append("наблюдение требует вид показателя (kind)")
        if self.source not in SOURCES:
            issues.append(f"source должен быть одним из {SOURCES}")
        if not isinstance(self.value, (int, float)) or isinstance(self.value, bool):
            issues.append("value должно быть числом")
        elif not math.isfinite(float(self.value)):
            issues.append("value должно быть конечным числом")
        try:
            parse_unit(str(self.unit or "").strip())
        except UnitError as exc:
            issues.append(f"unit: {exc}")
        return issues


def companion_system_prompt(profile: CompanionProfile) -> str:
    """The persona line the Brain appends to its own rules; it cannot relax them."""
    return (
        f"Ты {profile.name} — компаньон внутри OSIRIS, работающий на языке "
        f"{profile.language}. Твоя манера: теплота {profile.warmth:.1f}, "
        f"инициатива {profile.initiative:.1f}, память: "
        f"{profile.memory_preference}. {TRANSPARENCY} Данные о здоровье ты "
        "описываешь как измерения с источником и временем, а не как факты о "
        "человеке; диагнозы не ставишь и лечение не обсуждаешь. " + DISCLAIMER
    )


def medical_boundary(question: str) -> None:
    """Refuse a clinical request before it reaches a model."""
    text = str(question or "").strip()
    if _EMERGENCY.search(text):
        raise MedicalBoundaryError(
            "Похоже на неотложное состояние: обратитесь в местную службу "
            "экстренной помощи. Компаньон не оценивает неотложность и не "
            "заменяет врача.")
    if _MEDICAL_ADVICE.search(text):
        raise MedicalBoundaryError(
            "Компаньон не ставит диагнозы, не назначает и не отменяет лечение. "
            "Сформулируйте вопрос как наблюдение или обратитесь к врачу.")


@dataclass
class CompanionDesk:
    """Profiles, consent, the health timeline and its summaries."""

    db_path: Any
    store: Any = None
    stale_days: int = DEFAULT_STALE_DAYS
    _ready: bool = field(default=False, repr=False)
    _schema: tuple[str, ...] = field(default=(
        """CREATE TABLE IF NOT EXISTS eva_profiles (
               project_id TEXT PRIMARY KEY, name TEXT NOT NULL,
               language TEXT NOT NULL, voice TEXT NOT NULL DEFAULT '',
               warmth REAL NOT NULL, initiative REAL NOT NULL,
               memory_preference TEXT NOT NULL, ai_disclosure INTEGER NOT NULL,
               updated TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS eva_consent (
               project_id TEXT NOT NULL, purpose TEXT NOT NULL,
               scope TEXT NOT NULL DEFAULT '', granted INTEGER NOT NULL,
               updated TEXT NOT NULL, PRIMARY KEY (project_id, purpose))""",
        """CREATE TABLE IF NOT EXISTS eva_observations (
               observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
               project_id TEXT NOT NULL, kind TEXT NOT NULL,
               value REAL NOT NULL, unit TEXT NOT NULL,
               source TEXT NOT NULL, quality TEXT NOT NULL DEFAULT '',
               measured_at TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
               recorded TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS eva_audit (
               audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
               project_id TEXT NOT NULL, action TEXT NOT NULL,
               purpose TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '',
               created TEXT NOT NULL)""",
    ), repr=False)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(str(self.db_path), timeout=30)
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
        if self._ready:
            return
        with self._connect() as db:
            for statement in self._schema:
                db.execute(statement)
        self._ready = True

    def _audit(self, project_id: str, action: str, purpose: str = "",
               detail: str = "") -> None:
        """Record what happened without ever recording a measured value."""
        with self._connect() as db:
            db.execute("INSERT INTO eva_audit(project_id, action, purpose, detail,"
                       " created) VALUES(?,?,?,?,?)",
                       (project_id, action, purpose, detail[:300], _iso(_now())))
        if self.store is not None:
            self.store.log_event(project_id, f"eva_{action}",
                                 {"purpose": purpose, "detail": detail[:300]})

    # --- profile -------------------------------------------------------
    def set_profile(self, project_id: str, profile: CompanionProfile) -> dict[str, Any]:
        issues = profile.problems()
        if issues:
            raise CompanionError("; ".join(issues))
        self.init()
        with self._connect() as db:
            db.execute(
                "INSERT INTO eva_profiles(project_id, name, language, voice, warmth,"
                " initiative, memory_preference, ai_disclosure, updated)"
                " VALUES(?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(project_id) DO UPDATE SET name=excluded.name,"
                " language=excluded.language, voice=excluded.voice,"
                " warmth=excluded.warmth, initiative=excluded.initiative,"
                " memory_preference=excluded.memory_preference,"
                " ai_disclosure=excluded.ai_disclosure, updated=excluded.updated",
                (project_id, profile.name.strip(), profile.language.strip(),
                 profile.voice.strip(), float(profile.warmth),
                 float(profile.initiative), profile.memory_preference,
                 int(profile.ai_disclosure), _iso(_now())))
        self._audit(project_id, "profile_set", detail=profile.memory_preference)
        return self.profile(project_id)

    def profile(self, project_id: str) -> dict[str, Any]:
        self.init()
        with self._connect() as db:
            row = db.execute("SELECT * FROM eva_profiles WHERE project_id=?",
                             (project_id,)).fetchone()
        if row is None:
            return {**CompanionProfile().__dict__, "project_id": project_id,
                    "configured": False,
                    "persona": companion_system_prompt(CompanionProfile())}
        profile = CompanionProfile(
            name=row["name"], language=row["language"], voice=row["voice"],
            warmth=row["warmth"], initiative=row["initiative"],
            memory_preference=row["memory_preference"],
            ai_disclosure=bool(row["ai_disclosure"]))
        return {**profile.__dict__, "project_id": project_id, "configured": True,
                "updated": row["updated"],
                "persona": companion_system_prompt(profile)}

    # --- consent -------------------------------------------------------
    def grant(self, project_id: str, purpose: str, scope: str = "") -> dict[str, Any]:
        if purpose not in PURPOSES:
            raise CompanionError(f"назначение должно быть одним из {PURPOSES}")
        self.init()
        with self._connect() as db:
            db.execute("INSERT INTO eva_consent(project_id, purpose, scope, granted,"
                       " updated) VALUES(?,?,?,1,?) ON CONFLICT(project_id, purpose)"
                       " DO UPDATE SET scope=excluded.scope, granted=1,"
                       " updated=excluded.updated",
                       (project_id, purpose, str(scope or "").strip(), _iso(_now())))
        self._audit(project_id, "consent_granted", purpose)
        return self.consent(project_id, purpose)

    def revoke(self, project_id: str, purpose: str) -> dict[str, Any]:
        if purpose not in PURPOSES:
            raise CompanionError(f"назначение должно быть одним из {PURPOSES}")
        self.init()
        with self._connect() as db:
            current = db.execute(
                "SELECT granted FROM eva_consent WHERE project_id=? AND purpose=?",
                (project_id, purpose)).fetchone()
            if current is None:
                raise CompanionError(f"согласие {purpose!r} не выдавалось")
            db.execute("UPDATE eva_consent SET granted=0, updated=? WHERE"
                       " project_id=? AND purpose=?",
                       (_iso(_now()), project_id, purpose))
        self._audit(project_id, "consent_revoked", purpose)
        return self.consent(project_id, purpose)

    def consent(self, project_id: str, purpose: str) -> dict[str, Any]:
        self.init()
        with self._connect() as db:
            row = db.execute("SELECT * FROM eva_consent WHERE project_id=?"
                             " AND purpose=?", (project_id, purpose)).fetchone()
        if row is None:
            return {"project_id": project_id, "purpose": purpose, "scope": "",
                    "granted": False, "updated": ""}
        return {"project_id": project_id, "purpose": purpose, "scope": row["scope"],
                "granted": bool(row["granted"]), "updated": row["updated"]}

    def grants(self, project_id: str) -> list[dict[str, Any]]:
        self.init()
        with self._connect() as db:
            rows = db.execute("SELECT * FROM eva_consent WHERE project_id=?"
                              " ORDER BY purpose", (project_id,)).fetchall()
        return [{"purpose": row["purpose"], "scope": row["scope"],
                 "granted": bool(row["granted"]), "updated": row["updated"]}
                for row in rows]

    def _require(self, project_id: str, purpose: str) -> None:
        state = self.consent(project_id, purpose)
        if not state["granted"]:
            raise ConsentError(
                f"для {purpose} нет согласия: сначала явно выдайте его "
                f"(`eva --grant {purpose}`)")

    # --- observations --------------------------------------------------
    def record_observation(self, project_id: str,
                           observation: HealthObservation) -> dict[str, Any]:
        issues = observation.problems()
        if issues:
            raise CompanionError("; ".join(issues))
        self._require(project_id, "health_reading")
        moment = _parse_moment(observation.measured_at)
        # The unit is validated, then kept as given: rewriting 58 bpm into Hz
        # would make an honest reading harder to read back.
        unit = str(observation.unit).strip()
        parse_unit(unit)
        value = float(observation.value)
        self.init()
        with self._connect() as db:
            cursor = db.execute(
                "INSERT INTO eva_observations(project_id, kind, value, unit, source,"
                " quality, measured_at, note, recorded) VALUES(?,?,?,?,?,?,?,?,?)",
                (project_id, observation.kind.strip(), value, unit,
                 observation.source, str(observation.quality or "").strip(),
                 _iso(moment), str(observation.note or "").strip()[:500],
                 _iso(_now())))
            identifier = cursor.lastrowid
        self._audit(project_id, "observation_recorded",
                    detail=f"{observation.kind.strip()}/{observation.source}")
        return {"observation_id": identifier, "project_id": project_id,
                "kind": observation.kind.strip(), "value": value, "unit": unit,
                "source": observation.source, "measured_at": _iso(moment)}

    def import_samples(self, project_id: str,
                       samples: Sequence[Mapping[str, Any]],
                       *, dry_run: bool = False) -> dict[str, Any]:
        """Import a wearable export read-only, refusing to half-import it.

        Real integrations need a provider scope and device credentials nobody has
        approved yet, so the contract is exercised against fixtures instead: the
        same shape an adapter would produce. Nothing is written until every sample
        has passed validation, because a partially imported export is a timeline
        nobody can trust; a sample already present with the same kind, moment,
        value, unit and source is skipped, so re-importing a file is a no-op.
        """
        self._require(project_id, "health_reading")
        if isinstance(samples, (str, bytes)) or not isinstance(samples, Sequence):
            raise CompanionError("import needs a sequence of samples")
        rows = list(samples)
        if not rows:
            raise CompanionError("import needs at least one sample")
        if len(rows) > FIXTURE_MAX_SAMPLES:
            raise CompanionError(
                f"import is limited to {FIXTURE_MAX_SAMPLES} samples per call")

        prepared: list[tuple[HealthObservation, str]] = []
        for index, item in enumerate(rows):
            if not isinstance(item, Mapping):
                raise CompanionError(f"sample {index} is not an object")
            try:
                observation = HealthObservation(
                    kind=str(item.get("kind", "")),
                    value=item.get("value"),  # type: ignore[arg-type]
                    unit=str(item.get("unit", "")),
                    measured_at=item.get("measured_at"),
                    source=str(item.get("source", "device")),
                    note=str(item.get("note", "")),
                    quality=str(item.get("quality", "")))
                issues = observation.problems()
                if issues:
                    raise CompanionError("; ".join(issues))
                moment = _parse_moment(observation.measured_at)
            except CompanionError as exc:
                raise CompanionError(f"sample {index}: {exc}") from None
            prepared.append((observation, _iso(moment)))

        self.init()
        imported = 0
        skipped = 0
        with self._connect() as db:
            for observation, moment in prepared:
                exists = db.execute(
                    "SELECT 1 FROM eva_observations WHERE project_id=? AND kind=?"
                    " AND measured_at=? AND value=? AND unit=? AND source=?"
                    " LIMIT 1",
                    (project_id, observation.kind.strip(), moment,
                     float(observation.value), str(observation.unit).strip(),
                     observation.source)).fetchone()
                if exists is not None:
                    skipped += 1
                    continue
                if dry_run:
                    imported += 1
                    continue
                db.execute(
                    "INSERT INTO eva_observations(project_id, kind, value, unit,"
                    " source, quality, measured_at, note, recorded)"
                    " VALUES(?,?,?,?,?,?,?,?,?)",
                    (project_id, observation.kind.strip(),
                     float(observation.value), str(observation.unit).strip(),
                     observation.source, observation.quality.strip(), moment,
                     observation.note.strip()[:500], _iso(_now())))
                imported += 1

        kinds: dict[str, int] = {}
        for observation, _ in prepared:
            kinds[observation.kind.strip()] = kinds.get(observation.kind.strip(),
                                                        0) + 1
        moments = sorted(moment for _, moment in prepared)
        report = {
            "project_id": project_id,
            "dry_run": bool(dry_run),
            "received": len(prepared),
            "imported": imported,
            "skipped_duplicates": skipped,
            "kinds": kinds,
            "first_measured_at": moments[0],
            "last_measured_at": moments[-1],
        }
        self._audit(project_id, "import_validated" if dry_run
                    else "observations_imported",
                    detail=f"{imported} imported, {skipped} duplicates,"
                           f" {len(prepared)} received")
        return report

    def timeline(self, project_id: str, kind: str | None = None,
                 limit: int = 100) -> list[dict[str, Any]]:
        self._require(project_id, "health_reading")
        self.init()
        query = ("SELECT * FROM eva_observations WHERE project_id=?")
        params: list[Any] = [project_id]
        if kind:
            query += " AND kind=?"
            params.append(kind)
        query += " ORDER BY measured_at DESC, observation_id DESC LIMIT ?"
        params.append(max(1, min(int(limit), 1000)))
        with self._connect() as db:
            rows = db.execute(query, params).fetchall()
        return [{"observation_id": row["observation_id"], "kind": row["kind"],
                 "value": row["value"], "unit": row["unit"],
                 "source": row["source"], "quality": row["quality"],
                 "measured_at": row["measured_at"], "note": row["note"]}
                for row in rows]

    def require(self, project_id: str, purpose: str) -> None:
        """Refuse loudly when a purpose was never granted for this project."""
        self._require(project_id, purpose)

    def count_observations_before(self, project_id: str, cutoff: str) -> int:
        self.init()
        with self._connect() as db:
            row = db.execute("SELECT COUNT(*) AS rows FROM eva_observations"
                             " WHERE project_id=? AND measured_at < ?",
                             (project_id, cutoff)).fetchone()
        return int(row["rows"] or 0)

    def purge_observations_before(self, project_id: str, cutoff: str) -> int:
        """Erase old health data by policy; audited as a count, never a value."""
        self.init()
        with self._connect() as db:
            cursor = db.execute("DELETE FROM eva_observations WHERE project_id=?"
                                " AND measured_at < ?", (project_id, cutoff))
            removed = cursor.rowcount or 0
        self._audit(project_id, "observations_purged",
                    detail=f"{removed} removed before {cutoff}")
        return removed

    def kinds(self, project_id: str) -> list[str]:
        self._require(project_id, "health_reading")
        self.init()
        with self._connect() as db:
            rows = db.execute("SELECT DISTINCT kind FROM eva_observations"
                              " WHERE project_id=? ORDER BY kind",
                              (project_id,)).fetchall()
        return [row["kind"] for row in rows]

    def summary(self, project_id: str, kind: str) -> dict[str, Any]:
        """Describe what was measured and what is missing - never what it means."""
        observations = self.timeline(project_id, kind=kind, limit=1000)
        if not observations:
            return {"kind": kind, "count": 0, "by_source": dict.fromkeys(SOURCES, 0),
                    "latest": None, "gaps": ["нет наблюдений"], "stale": True,
                    "unit": "", "disclaimer": DISCLAIMER}
        units = sorted({item["unit"] for item in observations})
        if len(units) > 1:
            raise CompanionError(
                f"наблюдения {kind} записаны в разных единицах ({', '.join(units)});"
                " приведите их к одной единице перед сводкой")
        values = [float(item["value"]) for item in observations]
        by_source = {source: sum(1 for item in observations
                                 if item["source"] == source) for source in SOURCES}
        latest = observations[0]
        latest_at = _parse_moment(latest["measured_at"])
        age = _now() - latest_at
        gaps: list[str] = []
        if age > timedelta(days=self.stale_days):
            gaps.append(f"последнее измерение старше {self.stale_days} сут"
                        f" (от {latest['measured_at']})")
        if by_source["device"] < SPARSE_POINTS:
            gaps.append(f"измерений устройством меньше {SPARSE_POINTS}")
        if by_source["user"] or by_source["estimated"]:
            gaps.append("часть значений введена вручную или оценена, а не измерена"
                        " устройством")
        missing_sources = [source for source in SOURCES if not by_source[source]]
        return {
            "kind": kind,
            "count": len(observations),
            "unit": units[0],
            "by_source": by_source,
            "missing_sources": missing_sources,
            "latest": {"value": latest["value"], "unit": latest["unit"],
                       "source": latest["source"],
                       "measured_at": latest["measured_at"],
                       "age_hours": round(age.total_seconds() / 3600.0, 1)},
            "min": round(min(values), 12),
            "max": round(max(values), 12),
            "mean": round(sum(values) / len(values), 12),
            "gaps": gaps,
            "stale": age > timedelta(days=self.stale_days),
            "diagnosis": None,
            "disclaimer": DISCLAIMER,
            "note": "сводка описывает измерения и их полноту, а не состояние"
                    " здоровья",
        }

    # --- data control ---------------------------------------------------
    def export(self, project_id: str) -> dict[str, Any]:
        """Everything held about one project, for a person to take or review."""
        self.init()
        with self._connect() as db:
            rows = db.execute("SELECT * FROM eva_observations WHERE project_id=?"
                              " ORDER BY measured_at", (project_id,)).fetchall()
        return {"project_id": project_id, "profile": self.profile(project_id),
                "consent": self.grants(project_id),
                "observations": [{"kind": row["kind"], "value": row["value"],
                                  "unit": row["unit"], "source": row["source"],
                                  "quality": row["quality"],
                                  "measured_at": row["measured_at"],
                                  "note": row["note"]} for row in rows],
                "disclaimer": DISCLAIMER}

    def delete(self, project_id: str, *, confirm: bool = False) -> dict[str, Any]:
        """Remove observations and consent for a project; needs an explicit yes."""
        if not confirm:
            raise CompanionError("удаление требует явного подтверждения")
        self.init()
        with self._connect() as db:
            removed = db.execute("DELETE FROM eva_observations WHERE project_id=?",
                                 (project_id,)).rowcount
            db.execute("DELETE FROM eva_consent WHERE project_id=?", (project_id,))
        self._audit(project_id, "data_deleted", detail=f"observations removed={removed}")
        return {"project_id": project_id, "observations_removed": removed,
                "consent_cleared": True}

    def audit(self, project_id: str, limit: int = 100) -> list[dict[str, Any]]:
        self.init()
        with self._connect() as db:
            rows = db.execute("SELECT * FROM eva_audit WHERE project_id=?"
                              " ORDER BY audit_id DESC LIMIT ?",
                              (project_id, max(1, min(int(limit), 1000)))).fetchall()
        return [{"action": row["action"], "purpose": row["purpose"],
                 "detail": row["detail"], "created": row["created"]}
                for row in rows]


def render_summary(summary: dict[str, Any]) -> str:
    """A plain text summary a person can read without decoding JSON."""
    if not summary.get("count"):
        return (f"{summary['kind']}: наблюдений нет.\n{summary['disclaimer']}")
    latest = summary["latest"]
    lines = [
        f"{summary['kind']}: {summary['count']} наблюдений, единица"
        f" {summary['unit']}.",
        f"Последнее: {latest['value']} {latest['unit']} ({latest['measured_at']},"
        f" источник {latest['source']}, {latest['age_hours']} ч назад).",
        "Источники: " + ", ".join(f"{name}={count}"
                                  for name, count in summary["by_source"].items()),
        f"Диапазон: {summary['min']}..{summary['max']}, среднее {summary['mean']}.",
    ]
    if summary["gaps"]:
        lines.append("Пробелы: " + "; ".join(summary["gaps"]) + ".")
    lines.append(summary["disclaimer"])
    return "\n".join(lines)
