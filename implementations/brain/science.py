"""Dimensional analysis and a typed claim ledger.

Two small building blocks the scientific workflows need before any domain
formula is trusted:

* :class:`Quantity` carries a value with SI dimensions and refuses arithmetic
  that mixes incompatible dimensions (``UnitError``).
* :class:`ClaimLedger` stores claims with an explicit kind, so a sourced claim
  needs a link and a date, a calculation needs a method and inputs, and a
  hypothesis is never presented as a fact.
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Sequence, Iterator

# --------------------------------------------------------------- dimensions
_DIMENSION_SYMBOLS = ("m", "kg", "s", "A", "K", "mol", "cd")
_Dimension = tuple[int, ...]


class UnitError(ValueError):
    """A unit expression is invalid or dimensions do not match."""


def _dim(**kwargs: int) -> _Dimension:
    return tuple(int(kwargs.get(symbol, 0)) for symbol in _DIMENSION_SYMBOLS)


_LENGTH, _MASS, _TIME = _dim(m=1), _dim(kg=1), _dim(s=1)


@dataclass(frozen=True)
class Unit:
    symbol: str
    dimension: _Dimension
    scale: float = 1.0
    offset: float = 0.0

    def __post_init__(self) -> None:
        if not self.symbol:
            raise UnitError("unit symbol is required")
        if self.scale <= 0:
            raise UnitError("unit scale must be positive")


_UNITS: dict[str, Unit] = {
    # length
    "m": Unit("m", _LENGTH), "cm": Unit("cm", _LENGTH, 0.01),
    "mm": Unit("mm", _LENGTH, 0.001), "km": Unit("km", _LENGTH, 1000.0),
    # mass
    "kg": Unit("kg", _MASS), "g": Unit("g", _MASS, 0.001),
    "t": Unit("t", _MASS, 1000.0),
    # time
    "s": Unit("s", _TIME), "ms": Unit("ms", _TIME, 0.001),
    "min": Unit("min", _TIME, 60.0), "h": Unit("h", _TIME, 3600.0),
    # derived
    "N": Unit("N", _dim(m=1, kg=1, s=-2)),
    "J": Unit("J", _dim(m=2, kg=1, s=-2)),
    "W": Unit("W", _dim(m=2, kg=1, s=-3)),
    "Pa": Unit("Pa", _dim(m=-1, kg=1, s=-2)),
    "Hz": Unit("Hz", _dim(s=-1)),
    "V": Unit("V", _dim(m=2, kg=1, s=-3, A=-1)),
    "A": Unit("A", _dim(A=1)),
    "ohm": Unit("ohm", _dim(m=2, kg=1, s=-3, A=-2)),
    # temperature (offset applies only to absolute conversion)
    "K": Unit("K", _dim(K=1)),
    "degC": Unit("degC", _dim(K=1), 1.0, 273.15),
    # dimensionless
    "1": Unit("1", _dim()),
    # counted and health-adjacent quantities: a rate per minute, a count, a step
    "bpm": Unit("bpm", _dim(s=-1), 1.0 / 60.0),
    "count": Unit("count", _dim()),
    "step": Unit("step", _dim()),
}


# The symbol a result is reported in, so `m/s^2*s` reads as `m/s`.
_CANONICAL: dict[_Dimension, str] = {
    _dim(): "1",
    _dim(m=1): "m", _dim(m=2): "m^2", _dim(m=3): "m^3",
    _dim(kg=1): "kg", _dim(s=1): "s", _dim(A=1): "A", _dim(K=1): "K",
    _dim(m=1, s=-1): "m/s", _dim(m=1, s=-2): "m/s^2",
    _dim(m=2, s=-1): "m^2/s",
    _dim(m=1, kg=1, s=-2): "N", _dim(m=2, kg=1, s=-2): "J",
    _dim(m=2, kg=1, s=-3): "W", _dim(m=-1, kg=1, s=-2): "Pa",
    _dim(s=-1): "Hz",
}


def canonical_unit(dimension: _Dimension) -> Unit | None:
    symbol = _CANONICAL.get(tuple(dimension))
    return parse_unit(symbol) if symbol else None


def _tokenize(expression: str) -> list[str]:
    compact = expression.replace(" ", "").replace("**", "^")
    if not compact:
        return []
    tokens = re.findall(r"[*/^]|[A-Za-z_°]+|[+-]?\d+", compact)
    if "".join(tokens) != compact:
        raise UnitError(f"cannot parse unit expression {expression!r}")
    return tokens


def parse_unit(expression: str) -> Unit:
    """Parse ``m/s``, ``kg*m/s^2``, ``m^2`` and known simple units."""
    if expression is None:
        raise UnitError("unit expression is required")
    if expression in _UNITS:
        return _UNITS[expression]
    tokens = _tokenize(expression)
    if not tokens:
        return _UNITS["1"]
    dimension = [0] * len(_DIMENSION_SYMBOLS)
    scale = 1.0
    offset = 0.0
    sign = 1
    exponent = 1
    expect_symbol = True
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token in {"*", "/"}:
            if expect_symbol:
                raise UnitError(f"operator without a preceding unit in {expression!r}")
            sign = 1 if token == "*" else -1
            expect_symbol = True
            index += 1
            continue
        if token == "^":
            raise UnitError("exponent without a unit")
        if not expect_symbol:
            raise UnitError(f"unexpected token {token!r} in {expression!r}")
        if token not in _UNITS:
            raise UnitError(f"unknown unit {token!r}")
        unit = _UNITS[token]
        exponent = 1
        if index + 2 < len(tokens) and tokens[index + 1] == "^":
            try:
                exponent = int(tokens[index + 2])
            except ValueError as exc:
                raise UnitError(f"invalid exponent in {expression!r}") from exc
            index += 2
        if unit.offset:
            raise UnitError("units with an offset cannot be combined")
        for position, value in enumerate(unit.dimension):
            dimension[position] += sign * exponent * value
        scale *= unit.scale ** (sign * exponent)
        expect_symbol = False
        index += 1
    return Unit(expression, tuple(dimension), scale, offset)


@dataclass(frozen=True)
class Quantity:
    value: float
    unit: Unit

    @classmethod
    def of(cls, value: float, unit: str) -> "Quantity":
        return cls(float(value), parse_unit(unit))

    def to(self, target: str) -> "Quantity":
        other = parse_unit(target)
        if other.dimension != self.unit.dimension:
            raise UnitError(f"cannot convert {self.unit.symbol} to {other.symbol}")
        base = self.value * self.unit.scale + self.unit.offset
        return Quantity((base - other.offset) / other.scale, other)

    def _check(self, other: "Quantity") -> None:
        if self.unit.dimension != other.unit.dimension:
            raise UnitError(f"dimension mismatch: {self.unit.symbol} vs "
                            f"{other.unit.symbol}")

    def __add__(self, other: "Quantity") -> "Quantity":
        self._check(other)
        converted = other.to(self.unit.symbol)
        return Quantity(self.value + converted.value, self.unit)

    def __sub__(self, other: "Quantity") -> "Quantity":
        self._check(other)
        converted = other.to(self.unit.symbol)
        return Quantity(self.value - converted.value, self.unit)

    def __mul__(self, other: Any) -> "Quantity":
        if isinstance(other, (int, float)):
            return Quantity(self.value * float(other), self.unit)
        if not isinstance(other, Quantity):
            raise UnitError("can only multiply by a number or a quantity")
        dimension = tuple(a + b for a, b in zip(self.unit.dimension,
                                                other.unit.dimension))
        symbol = f"{self.unit.symbol}*{other.unit.symbol}"
        return Quantity(self.value * other.value,
                        Unit(symbol, dimension,
                             self.unit.scale * other.unit.scale))

    def __truediv__(self, other: Any) -> "Quantity":
        if isinstance(other, (int, float)):
            if float(other) == 0:
                raise UnitError("division by zero")
            return Quantity(self.value / float(other), self.unit)
        if not isinstance(other, Quantity):
            raise UnitError("can only divide by a number or a quantity")
        if other.value == 0:
            raise UnitError("division by zero quantity")
        dimension = tuple(a - b for a, b in zip(self.unit.dimension,
                                                other.unit.dimension))
        symbol = f"{self.unit.symbol}/{other.unit.symbol}"
        return Quantity(self.value / other.value,
                        Unit(symbol, dimension,
                             self.unit.scale / other.unit.scale))

    def __pow__(self, exponent: int) -> "Quantity":
        if not isinstance(exponent, int):
            raise UnitError("only integer powers are supported")
        dimension = tuple(value * exponent for value in self.unit.dimension)
        return Quantity(self.value ** exponent,
                        Unit(f"{self.unit.symbol}^{exponent}", dimension,
                             self.unit.scale ** exponent))

    def canonical(self) -> "Quantity":
        """Restate the same physical value in the conventional unit."""
        unit = canonical_unit(self.unit.dimension)
        if unit is None:
            return self
        return Quantity(self.value * self.unit.scale + self.unit.offset, unit)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Quantity):
            return NotImplemented
        try:
            converted = other.to(self.unit.symbol)
        except UnitError:
            return False
        return abs(self.value - converted.value) < 1e-9

    def __repr__(self) -> str:
        return f"{self.value:g} {self.unit.symbol}".strip()


_OPERATOR_SPLIT = re.compile(r"\s+([+\-*/])\s+")
_OPERAND = re.compile(r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(.*?)\s*$")


def parse_quantity(text: str) -> Quantity:
    """Read one `<number>[ <unit>]` operand, e.g. `9.81` or `40 cm`."""
    match = _OPERAND.match(text or "")
    if match is None:
        raise UnitError(f"not a number with an optional unit: {text!r}")
    value, unit = float(match.group(1)), match.group(2)
    return Quantity.of(value, unit or "1")


def evaluate(expression: str) -> Quantity:
    """Fold `<quantity> <op> <quantity> ...` left to right.

    Binary operators must be surrounded by spaces, which is what keeps a compound
    unit such as `m/s^2` from being read as a division. Nothing is handed to
    `eval`: the expression is split into operands and operators and folded with
    the arithmetic defined on :class:`Quantity`, so a unit mismatch or a division
    by zero is reported instead of executed.
    """
    text = (expression or "").strip()
    if not text:
        raise UnitError("expression is empty")
    parts = _OPERATOR_SPLIT.split(text)
    if len(parts) % 2 == 0:
        raise UnitError("expression must be <quantity> <op> <quantity> [<op> ...]")
    result = parse_quantity(parts[0])
    for index in range(1, len(parts), 2):
        operator, operand = parts[index], parse_quantity(parts[index + 1])
        if operator == "+":
            result = result + operand
        elif operator == "-":
            result = result - operand
        elif operator == "*":
            result = result * operand
        else:
            result = result / operand
    return result.canonical()


def dimensionless(quantity: Quantity) -> float:
    if any(quantity.unit.dimension):
        raise UnitError(f"{quantity.unit.symbol} is not dimensionless")
    return quantity.value * quantity.unit.scale


# ------------------------------------------------------------- claim ledger
CLAIM_KINDS = ("fact", "sourced", "calculation", "hypothesis", "suggestion")
_SOURCE_PATTERN = re.compile(r"^https?://[^\s]+$")


@dataclass(frozen=True)
class Claim:
    text: str
    kind: str
    source_url: str = ""
    source_date: str = ""
    method: str = ""
    inputs: Sequence[str] = ()
    confidence: float = 0.0

    def problems(self) -> list[str]:
        issues: list[str] = []
        if not (self.text or "").strip():
            issues.append("claim text is required")
        if self.kind not in CLAIM_KINDS:
            issues.append(f"kind must be one of {CLAIM_KINDS}")
        if not 0.0 <= self.confidence <= 1.0:
            issues.append("confidence must be within 0..1")
        if self.kind == "sourced":
            if not _SOURCE_PATTERN.match(self.source_url or ""):
                issues.append("a sourced claim needs an http(s) source URL")
            if not self.source_date:
                issues.append("a sourced claim needs a source date")
            else:
                try:
                    date.fromisoformat(self.source_date)
                except ValueError:
                    issues.append("source date must be ISO YYYY-MM-DD")
        if self.kind == "calculation":
            if not self.method:
                issues.append("a calculation needs a method")
            if not self.inputs:
                issues.append("a calculation needs its inputs")
        if self.kind == "fact" and self.source_url and not self.source_date:
            issues.append("a cited fact needs the source date")
        return issues


class ClaimLedger:
    """SQLite ledger that keeps claim kinds and verification separate."""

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
                CREATE TABLE IF NOT EXISTS science_claims (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL,
                    text TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    source_url TEXT NOT NULL DEFAULT '',
                    source_date TEXT NOT NULL DEFAULT '',
                    method TEXT NOT NULL DEFAULT '',
                    inputs_json TEXT NOT NULL DEFAULT '[]',
                    confidence REAL NOT NULL DEFAULT 0,
                    verified INTEGER NOT NULL DEFAULT 0,
                    verified_by TEXT NOT NULL DEFAULT '',
                    evidence TEXT NOT NULL DEFAULT '',
                    created TEXT NOT NULL,
                    updated TEXT
                )
                """
            )
        self._initialized = True

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """One transaction, shared with a caller that stores provenance too."""
        self.init()
        with self._connect() as db:
            yield db

    def add_in(self, db: sqlite3.Connection, project_id: str,
               claim: Claim) -> int:
        """Insert a claim inside the caller's transaction."""
        issues = claim.problems()
        if issues:
            raise ValueError("; ".join(issues))
        cur = db.execute(
            "INSERT INTO science_claims(project_id, text, kind, source_url,"
            " source_date, method, inputs_json, confidence, created)"
            " VALUES(?,?,?,?,?,?,?,?,datetime('now'))",
            (project_id, claim.text.strip()[:4000], claim.kind,
             claim.source_url.strip(), claim.source_date, claim.method[:2000],
             json.dumps(list(claim.inputs)), float(claim.confidence)),
        )
        return int(cur.lastrowid)

    def add(self, project_id: str, claim: Claim) -> int:
        self.init()
        with self._connect() as db:
            return self.add_in(db, project_id, claim)

    def list(self, project_id: str, kind: str | None = None) -> list[dict[str, Any]]:
        self.init()
        if kind is not None and kind not in CLAIM_KINDS:
            raise ValueError(f"kind must be one of {CLAIM_KINDS}")
        with self._connect() as db:
            if kind is None:
                rows = db.execute(
                    "SELECT * FROM science_claims WHERE project_id=? ORDER BY id",
                    (project_id,)).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM science_claims WHERE project_id=? AND kind=?"
                    " ORDER BY id", (project_id, kind)).fetchall()
        claims = []
        for row in rows:
            item = dict(row)
            item["inputs"] = json.loads(item.pop("inputs_json"))
            item["verified"] = bool(item["verified"])
            claims.append(item)
        return claims

    def verify(self, project_id: str, claim_id: int, *, by: str,
               evidence: str) -> dict[str, Any]:
        if not (by or "").strip():
            raise ValueError("verifier name is required")
        if not (evidence or "").strip():
            raise ValueError("verification evidence is required")
        self.init()
        with self._connect() as db:
            row = db.execute(
                "SELECT kind FROM science_claims WHERE id=? AND project_id=?",
                (int(claim_id), project_id)).fetchone()
            if row is None:
                raise KeyError(claim_id)
            if row["kind"] == "hypothesis":
                raise ValueError("a hypothesis cannot be marked verified; "
                                 "promote it to fact with evidence first")
            db.execute(
                "UPDATE science_claims SET verified=1, verified_by=?, evidence=?,"
                " updated=datetime('now') WHERE id=?",
                (by.strip()[:200], evidence.strip()[:2000], int(claim_id)),
            )
        return next(item for item in self.list(project_id)
                    if item["id"] == int(claim_id))

    def summary(self, project_id: str) -> dict[str, Any]:
        claims = self.list(project_id)
        by_kind = {kind: 0 for kind in CLAIM_KINDS}
        for item in claims:
            by_kind[item["kind"]] += 1
        return {
            "total": len(claims),
            "by_kind": by_kind,
            "verified": sum(1 for item in claims if item["verified"]),
            "unverified": sum(1 for item in claims if not item["verified"]),
            "kinds_are_distinct": True,
        }
