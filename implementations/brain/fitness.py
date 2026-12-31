"""Training journal with weekly aggregates, trends and personal bests.

This is a record-keeping tool. It reports what the log contains and never gives
medical advice or claims that a plan is safe.
"""
from __future__ import annotations

import csv
import io
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterator

SESSION_KINDS = ("strength", "cardio", "mobility", "skill", "recovery")
DISCLAIMER = ("Журнал фиксирует записи и не заменяет консультацию врача; "
              "нагрузка ниже — эвристика, а не медицинская рекомендация.")


def _parse_date(value: str | date) -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("date must be ISO YYYY-MM-DD") from exc


@dataclass(frozen=True)
class Session:
    athlete: str
    day: date
    kind: str
    duration_min: float
    distance_km: float | None = None
    load: float | None = None
    notes: str = ""

    def validate(self) -> None:
        if not self.athlete.strip():
            raise ValueError("athlete is required")
        if self.kind not in SESSION_KINDS:
            raise ValueError(f"kind must be one of {SESSION_KINDS}")
        if self.duration_min <= 0 or self.duration_min > 24 * 60:
            raise ValueError("duration_min must be within (0, 1440]")
        if self.distance_km is not None and self.distance_km < 0:
            raise ValueError("distance_km must be >= 0")
        if self.load is not None and self.load < 0:
            raise ValueError("load must be >= 0")


class TrainingJournal:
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
                CREATE TABLE IF NOT EXISTS fitness_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    athlete TEXT NOT NULL,
                    day TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    duration_min REAL NOT NULL,
                    distance_km REAL,
                    load REAL,
                    notes TEXT NOT NULL DEFAULT '',
                    created TEXT NOT NULL
                )
                """
            )
        self._initialized = True

    def log(self, session: Session) -> int:
        session.validate()
        self.init()
        with self._connect() as db:
            cur = db.execute(
                "INSERT INTO fitness_sessions(athlete, day, kind, duration_min,"
                " distance_km, load, notes, created)"
                " VALUES(?,?,?,?,?,?,?,datetime('now'))",
                (session.athlete.strip(), session.day.isoformat(), session.kind,
                 float(session.duration_min), session.distance_km,
                 session.load, session.notes.strip()[:2000]))
            return int(cur.lastrowid)

    def sessions(self, athlete: str, *, since: date | None = None) -> list[dict[str, Any]]:
        self.init()
        query = "SELECT * FROM fitness_sessions WHERE athlete=?"
        params: list[Any] = [athlete]
        if since is not None:
            query += " AND day >= ?"
            params.append(since.isoformat())
        query += " ORDER BY day, id"
        with self._connect() as db:
            rows = db.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def weekly(self, athlete: str, *, weeks: int = 8,
               today: date | None = None) -> list[dict[str, Any]]:
        """Aggregate the last ``weeks`` ISO weeks, oldest first."""
        if weeks <= 0:
            raise ValueError("weeks must be positive")
        today = today or date.today()
        start = today - timedelta(days=today.weekday(), weeks=weeks - 1)
        buckets: dict[str, dict[str, Any]] = {}
        for offset in range(weeks):
            monday = start + timedelta(weeks=offset)
            buckets[monday.isoformat()] = {
                "week_start": monday.isoformat(), "sessions": 0,
                "duration_min": 0.0, "distance_km": 0.0, "load": 0.0,
            }
        for item in self.sessions(athlete, since=start):
            day = _parse_date(item["day"])
            monday = (day - timedelta(days=day.weekday())).isoformat()
            bucket = buckets.get(monday)
            if bucket is None:
                continue
            bucket["sessions"] += 1
            bucket["duration_min"] += float(item["duration_min"])
            bucket["distance_km"] += float(item["distance_km"] or 0.0)
            bucket["load"] += float(item["load"] or 0.0)
        return [buckets[key] for key in sorted(buckets)]

    def personal_bests(self, athlete: str) -> dict[str, dict[str, float]]:
        bests: dict[str, dict[str, float]] = {}
        for item in self.sessions(athlete):
            entry = bests.setdefault(item["kind"], {})
            if item["distance_km"] is not None:
                entry["distance_km"] = max(entry.get("distance_km", 0.0),
                                           float(item["distance_km"]))
            if item["load"] is not None:
                entry["load"] = max(entry.get("load", 0.0), float(item["load"]))
            entry["duration_min"] = max(entry.get("duration_min", 0.0),
                                        float(item["duration_min"]))
        return bests

    def trend(self, athlete: str, metric: str = "load", *,
              weeks: int = 6) -> dict[str, Any]:
        """Least-squares slope of the weekly metric, in units per week."""
        if metric not in {"load", "duration_min", "distance_km", "sessions"}:
            raise ValueError("unsupported metric")
        series = [float(item[metric]) for item in self.weekly(athlete, weeks=weeks)]
        count = len(series)
        if count < 2:
            return {"metric": metric, "weeks": count, "slope": 0.0,
                    "direction": "стабильно", "series": series}
        mean_x = (count - 1) / 2
        mean_y = sum(series) / count
        numerator = sum((index - mean_x) * (value - mean_y)
                        for index, value in enumerate(series))
        denominator = sum((index - mean_x) ** 2 for index in range(count))
        slope = numerator / denominator if denominator else 0.0
        threshold = max(1e-9, 0.02 * (mean_y or 1.0))
        direction = ("растёт" if slope > threshold
                     else "падает" if slope < -threshold else "стабильно")
        return {"metric": metric, "weeks": count, "slope": round(slope, 4),
                "direction": direction, "series": series}

    def load_summary(self, athlete: str, *, today: date | None = None) -> dict[str, Any]:
        """Acute (7 day) versus chronic (28 day) average load."""
        today = today or date.today()
        acute_start = today - timedelta(days=6)
        chronic_start = today - timedelta(days=27)
        acute = [float(item["load"] or 0.0)
                 for item in self.sessions(athlete, since=acute_start)]
        chronic = [float(item["load"] or 0.0)
                   for item in self.sessions(athlete, since=chronic_start)]
        acute_avg = sum(acute) / 7
        chronic_avg = sum(chronic) / 28
        ratio = (acute_avg / chronic_avg) if chronic_avg > 0 else None
        return {
            "athlete": athlete,
            "acute_7d": round(acute_avg, 3),
            "chronic_28d": round(chronic_avg, 3),
            "ratio": None if ratio is None else round(ratio, 3),
            "band": _ratio_band(ratio),
            "disclaimer": DISCLAIMER,
        }

    def chart(self, athlete: str, *, metric: str = "load", weeks: int = 8,
              today: date | None = None) -> str:
        return render_svg(self.weekly(athlete, weeks=weeks, today=today),
                          metric=metric)

    def delete_athlete(self, athlete: str, *, confirm: bool = False) -> dict[str, Any]:
        """Remove every session of one athlete; requires explicit confirmation."""
        if not confirm:
            raise ValueError("deletion requires confirm=True")
        self.init()
        with self._connect() as db:
            cur = db.execute("DELETE FROM fitness_sessions WHERE athlete=?",
                             (athlete.strip(),))
        return {"athlete": athlete, "deleted": int(cur.rowcount)}

    def export_csv(self, athlete: str) -> str:
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(["day", "kind", "duration_min", "distance_km", "load", "notes"])
        for item in self.sessions(athlete):
            writer.writerow([item["day"], item["kind"], item["duration_min"],
                             item["distance_km"] if item["distance_km"] is not None else "",
                             item["load"] if item["load"] is not None else "",
                             item["notes"]])
        return buffer.getvalue()


_SVG_METRICS = {"load": "Нагрузка", "duration_min": "Минуты",
                "distance_km": "Километры"}


def render_svg(weeks: list[dict[str, Any]], *, metric: str = "load",
               width: int = 320, height: int = 120) -> str:
    """Render weekly totals as a dependency-free SVG line chart."""
    if metric not in _SVG_METRICS:
        raise ValueError(f"unsupported metric {metric!r}")
    if width < 80 or height < 60:
        raise ValueError("chart is too small to be readable")
    title = _SVG_METRICS[metric]
    values = [float(week.get(metric) or 0.0) for week in weeks]
    header = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
              f'height="{height}" role="img" aria-label="{title}">')
    if not weeks or max(values, default=0.0) <= 0.0:
        return (f'{header}<title>{title}</title>'
                f'<text x="8" y="{height // 2}" font-size="12">'
                f'нет данных за период</text></svg>')
    top = max(values)
    left, right, bottom, top_pad = 34, 8, 20, 12
    usable_w = width - left - right
    usable_h = height - bottom - top_pad
    step = usable_w / max(len(values) - 1, 1)
    points = []
    for index, value in enumerate(values):
        x = left + step * index
        y = top_pad + usable_h - (value / top) * usable_h
        points.append(f"{x:.1f},{y:.1f}")
    labels = "".join(
        f'<text x="{left + step * index:.1f}" y="{height - 6}" font-size="9" '
        f'text-anchor="middle">{week.get("week_start", "")[5:]}</text>'
        for index, week in enumerate(weeks))
    return (f'{header}<title>{title}</title>'
            f'<line x1="{left}" y1="{top_pad + usable_h}" x2="{width - right}" '
            f'y2="{top_pad + usable_h}" stroke="#888" stroke-width="1"/>'
            f'<line x1="{left}" y1="{top_pad}" x2="{left}" '
            f'y2="{top_pad + usable_h}" stroke="#888" stroke-width="1"/>'
            f'<text x="4" y="{top_pad + 8}" font-size="9">{top:g}</text>'
            f'<polyline fill="none" stroke="#2a7" stroke-width="2" '
            f'points="{" ".join(points)}"/>'
            f'{labels}</svg>')


def _ratio_band(ratio: float | None) -> str:
    if ratio is None:
        return "нет данных"
    if ratio < 0.8:
        return "ниже привычного"
    if ratio <= 1.3:
        return "в привычном диапазоне"
    return "выше привычного"
