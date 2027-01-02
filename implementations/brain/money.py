"""Bookkeeping for revenue, expenses and infrastructure costs.

This is a ledger, not a payment system: it records what a human says happened,
never moves money, never calls a bank or a marketplace, and never guesses a
currency. Model spend is metered separately (`brain_usage`), so a statement
shows both what was recorded by hand and what the system itself measured, and
keeps them apart instead of adding numbers that were produced by different
methods.

Currencies are never mixed in a total. A project that records roubles and
dollars gets two totals, because adding them would require an exchange rate this
module does not have and will not invent.
"""
from __future__ import annotations

import math
import sqlite3
from contextlib import contextmanager
from decimal import ROUND_HALF_UP, Decimal
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

KINDS = ("revenue", "expense", "infrastructure")
DEFAULT_CURRENCY = "RUB"
MAX_AMOUNT = 1e12

NOTICE = (
    "Это учёт, а не платёж: записи вносятся человеком, деньги не двигаются,"
    " курсы валют не подставляются."
)


class MoneyError(ValueError):
    """An entry that cannot be booked as stated."""


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _moment(value: Any) -> datetime:
    if isinstance(value, datetime):
        moment = value
    else:
        text = str(value or "").strip()
        if not text:
            return datetime.now(timezone.utc)
        try:
            moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            raise MoneyError(f"{text!r} is not an ISO date or timestamp") from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def _amount(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise MoneyError("amount must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise MoneyError("amount must be a number") from None
    if not math.isfinite(number):
        raise MoneyError("amount must be finite")
    if number <= 0:
        raise MoneyError("amount must be greater than zero: the kind carries"
                         " the sign")
    if number > MAX_AMOUNT:
        raise MoneyError(f"amount must be below {MAX_AMOUNT:g}")
    return float(Decimal(str(number)).quantize(Decimal("0.01"),
                                               rounding=ROUND_HALF_UP))


def _currency(value: Any) -> str:
    if value is None:
        return DEFAULT_CURRENCY
    text = str(value).strip().upper()
    if not 3 <= len(text) <= 8 or not text.isalpha():
        raise MoneyError("currency must be a short alphabetic code, e.g. RUB")
    return text


class MoneyLedger:
    """Append-only bookkeeping per project, with a statement that shows its basis."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.db_path)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        finally:
            db.close()

    def init(self) -> None:
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS money_entries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL,
                    kind TEXT NOT NULL CHECK(kind IN
                        ('revenue','expense','infrastructure')),
                    amount REAL NOT NULL,
                    currency TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    occurred TEXT NOT NULL,
                    created TEXT NOT NULL
                )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS idx_money_project"
                       " ON money_entries(project_id, occurred)")

    # ---------------------------------------------------------------- entries
    def record(self, project_id: str, kind: str, amount: Any, *,
               currency: str = DEFAULT_CURRENCY, note: str = "",
               occurred: Any = "") -> dict[str, Any]:
        if kind not in KINDS:
            raise MoneyError(f"kind must be one of {KINDS}")
        booked = _amount(amount)
        code = _currency(currency)
        moment = _iso(_moment(occurred))
        self.init()
        with self._connect() as db:
            cursor = db.execute(
                "INSERT INTO money_entries(project_id, kind, amount, currency,"
                " note, occurred, created) VALUES(?,?,?,?,?,?,?)",
                (project_id, kind, booked, code, str(note).strip()[:500],
                 moment, _iso(datetime.now(timezone.utc))))
            entry_id = int(cursor.lastrowid or 0)
        return {"id": entry_id, "project_id": project_id, "kind": kind,
                "amount": booked, "currency": code, "note": str(note).strip(),
                "occurred": moment}

    def entries(self, project_id: str, *, since: Any = "",
                limit: int = 200) -> list[dict[str, Any]]:
        if limit < 1 or limit > 5000:
            raise MoneyError("limit must be between 1 and 5000")
        self.init()
        query = ("SELECT * FROM money_entries WHERE project_id=?"
                 " ORDER BY occurred DESC, id DESC LIMIT ?")
        params: list[Any] = [project_id, int(limit)]
        if since:
            query = ("SELECT * FROM money_entries WHERE project_id=?"
                     " AND occurred >= ? ORDER BY occurred DESC, id DESC LIMIT ?")
            params = [project_id, _iso(_moment(since)), int(limit)]
        with self._connect() as db:
            rows = db.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    # -------------------------------------------------------------- statement
    def statement(self, project_id: str, *, since: Any = "") -> dict[str, Any]:
        rows = self.entries(project_id, since=since, limit=5000)
        totals: dict[str, dict[str, float]] = {}
        for row in rows:
            bucket = totals.setdefault(row["currency"],
                                       {"revenue": 0.0, "expense": 0.0,
                                        "infrastructure": 0.0})
            bucket[row["kind"]] = round(bucket[row["kind"]] + row["amount"], 2)
        currencies: list[dict[str, Any]] = []
        for code in sorted(totals):
            bucket = totals[code]
            spend = round(bucket["expense"] + bucket["infrastructure"], 2)
            net = round(bucket["revenue"] - spend, 2)
            currencies.append({
                "currency": code,
                "revenue": bucket["revenue"],
                "expense": bucket["expense"],
                "infrastructure": bucket["infrastructure"],
                "spend_total": spend,
                "net": net,
                "margin_percent": (round(net / bucket["revenue"] * 100, 2)
                                   if bucket["revenue"] > 0 else None),
            })
        return {"project_id": project_id, "entries": len(rows),
                "since": _iso(_moment(since)) if since else None,
                "currencies": currencies,
                "currencies_mixed": len(currencies) > 1,
                "notice": NOTICE,
                "basis": "записи внесены человеком; расходы на модели считаются"
                         " отдельно по журналу использования"}

    def delete_project_entries(self, project_id: str, *,
                               confirm: bool = False) -> dict[str, Any]:
        if not confirm:
            raise MoneyError("deletion requires confirm=True")
        self.init()
        with self._connect() as db:
            cursor = db.execute("DELETE FROM money_entries WHERE project_id=?",
                                (project_id,))
        return {"project_id": project_id, "deleted": int(cursor.rowcount or 0)}


def render_statement(statement: dict[str, Any]) -> str:
    """Plain-text statement; says out loud when currencies were not combined."""
    lines = [f"Проект {statement['project_id']}: записей {statement['entries']}"]
    if not statement["currencies"]:
        lines.append("Записей о деньгах нет.")
    for item in statement["currencies"]:
        margin = (f"{item['margin_percent']}%" if item["margin_percent"]
                  is not None else "нет данных")
        lines.append(
            f"{item['currency']}: доход {item['revenue']}, расходы"
            f" {item['expense']}, инфраструктура {item['infrastructure']},"
            f" итого расход {item['spend_total']}, чистыми {item['net']},"
            f" маржа {margin}")
    if statement["currencies_mixed"]:
        lines.append("Валюты не складывались: итог по каждой показан отдельно.")
    lines.append(statement["notice"])
    return "\n".join(lines)
