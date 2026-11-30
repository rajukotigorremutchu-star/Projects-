"""Core contract checking. Standard library only.

A contract is JSON:
{
  "name": "orders",
  "primary_key": ["order_id"],
  "allow_extra_columns": false,
  "columns": {
    "order_id": {"type": "integer", "nullable": false},
    "status":   {"type": "string", "allowed": ["new", "paid"]},
    "amount":   {"type": "decimal", "min": 0},
    "email":    {"type": "string", "pattern": "^[^@]+@[^@]+$"},
    "created":  {"type": "date"}
  },
  "row_count": {"min": 1}
}
"""
from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable

TYPES = ("string", "integer", "decimal", "boolean", "date", "datetime")
_BOOL = {"true": True, "false": False, "1": True, "0": False, "t": True, "f": False,
         "yes": True, "no": False}
_COLUMN_KEYS = {"type", "nullable", "allowed", "min", "max", "pattern", "min_length",
                "max_length", "unique"}
MAX_EXAMPLES = 5


class ContractError(ValueError):
    """The contract itself is invalid."""


@dataclass(frozen=True)
class ColumnRule:
    name: str
    type: str = "string"
    nullable: bool = True
    allowed: tuple | None = None
    min: Any = None
    max: Any = None
    pattern: re.Pattern | None = None
    min_length: int | None = None
    max_length: int | None = None
    unique: bool = False


@dataclass(frozen=True)
class Contract:
    name: str
    columns: dict[str, ColumnRule]
    primary_key: tuple[str, ...] = ()
    allow_extra_columns: bool = False
    row_count_min: int | None = None
    row_count_max: int | None = None


def parse_value(raw: str, typ: str) -> Any:
    """Parse a non-empty CSV string into a Python value. Raises ValueError."""
    s = raw.strip()
    if typ == "string":
        return raw
    if typ == "integer":
        if not re.fullmatch(r"[+-]?\d+", s):
            raise ValueError(f"not an integer: {raw!r}")
        return int(s)
    if typ == "decimal":
        try:
            d = Decimal(s)
        except InvalidOperation:
            raise ValueError(f"not a decimal: {raw!r}") from None
        if not d.is_finite():
            raise ValueError(f"not a finite decimal: {raw!r}")
        return d
    if typ == "boolean":
        try:
            return _BOOL[s.lower()]
        except KeyError:
            raise ValueError(f"not a boolean: {raw!r}") from None
    if typ == "date":
        return date.fromisoformat(s)
    if typ == "datetime":
        return datetime.fromisoformat(s)
    raise ValueError(f"unknown type {typ}")


def _bound(value: Any, typ: str, col: str, key: str) -> Any:
    if value is None:
        return None
    if typ in ("integer", "decimal"):
        return Decimal(str(value))
    if typ in ("date", "datetime"):
        return parse_value(str(value), typ)
    if typ == "string":
        raise ContractError(f"column {col!r}: '{key}' is not supported for strings (use min_length)")
    raise ContractError(f"column {col!r}: '{key}' is not supported for type {typ}")


def load_contract(source: str | Path | dict) -> Contract:
    data = source if isinstance(source, dict) else json.loads(Path(source).read_text())
    cols = data.get("columns")
    if not isinstance(cols, dict) or not cols:
        raise ContractError("contract needs a non-empty 'columns' object")
    rules: dict[str, ColumnRule] = {}
    for name, spec in cols.items():
        unknown = set(spec) - _COLUMN_KEYS
        if unknown:
            raise ContractError(f"column {name!r}: unknown keys {sorted(unknown)}")
        typ = spec.get("type", "string")
        if typ not in TYPES:
            raise ContractError(f"column {name!r}: unknown type {typ!r}")
        allowed = spec.get("allowed")
        if allowed is not None:
            allowed = tuple(parse_value(str(a), typ) for a in allowed)
        pattern = spec.get("pattern")
        try:
            pattern = re.compile(pattern) if pattern is not None else None
        except re.error as e:
            raise ContractError(f"column {name!r}: bad pattern: {e}") from None
        rules[name] = ColumnRule(
            name=name, type=typ, nullable=bool(spec.get("nullable", True)),
            allowed=allowed,
            min=_bound(spec.get("min"), typ, name, "min"),
            max=_bound(spec.get("max"), typ, name, "max"),
            pattern=pattern,
            min_length=spec.get("min_length"), max_length=spec.get("max_length"),
            unique=bool(spec.get("unique", False)),
        )
    pk = tuple(data.get("primary_key", ()))
    missing_pk = [c for c in pk if c not in rules]
    if missing_pk:
        raise ContractError(f"primary_key columns not in contract: {missing_pk}")
    rc = data.get("row_count", {})
    return Contract(
        name=data.get("name", "contract"), columns=rules, primary_key=pk,
        allow_extra_columns=bool(data.get("allow_extra_columns", False)),
        row_count_min=rc.get("min"), row_count_max=rc.get("max"),
    )


@dataclass
class Violation:
    rule: str
    column: str | None
    count: int = 0
    examples: list[dict] = field(default_factory=list)

    def add(self, line: int, value: Any) -> None:
        self.count += 1
        if len(self.examples) < MAX_EXAMPLES:
            self.examples.append({"line": line, "value": value})


@dataclass
class Report:
    contract: str
    rows: int
    schema_errors: list[str]
    violations: list[Violation]

    @property
    def ok(self) -> bool:
        return not self.schema_errors and not self.violations

    def to_dict(self) -> dict:
        return {
            "contract": self.contract,
            "ok": self.ok,
            "rows": self.rows,
            "schema_errors": self.schema_errors,
            "violations": [
                {"rule": v.rule, "column": v.column, "count": v.count, "examples": v.examples}
                for v in sorted(self.violations, key=lambda v: (v.column or "", v.rule))
            ],
        }


def check_rows(contract: Contract, header: list[str], rows: Iterable[list[str]]) -> Report:
    """Check already-split CSV rows. Line numbers assume the header is line 1."""
    schema_errors: list[str] = []
    dupes = sorted({h for h in header if header.count(h) > 1})
    if dupes:
        schema_errors.append(f"duplicate header columns: {dupes}")
    missing = [c for c in contract.columns if c not in header]
    if missing:
        schema_errors.append(f"missing columns: {missing}")
    extra = list(dict.fromkeys(h for h in header if h not in contract.columns))
    if extra and not contract.allow_extra_columns:
        schema_errors.append(f"unexpected columns: {extra}")

    idx = {c: header.index(c) for c in contract.columns if c in header}
    viols: dict[tuple[str, str | None], Violation] = {}

    def flag(rule: str, col: str | None, line: int, value: Any) -> None:
        viols.setdefault((rule, col), Violation(rule, col)).add(line, value)

    seen: dict[str, set] = {c: set() for c, r in contract.columns.items() if r.unique}
    pk_seen: set = set()
    check_pk = bool(contract.primary_key) and all(c in idx for c in contract.primary_key)
    n = 0
    for n, row in enumerate(rows, start=1):
        line = n + 1
        if len(row) != len(header):
            flag("row_width", None, line, len(row))
            continue
        for col, i in idx.items():
            rule = contract.columns[col]
            raw = row[i]
            if raw.strip() == "":
                if not rule.nullable:
                    flag("not_null", col, line, raw)
                continue
            try:
                val = parse_value(raw, rule.type)
            except ValueError:
                flag("type", col, line, raw)
                continue
            if rule.allowed is not None and val not in rule.allowed:
                flag("allowed", col, line, raw)
            cmp = Decimal(val) if rule.type == "integer" else val
            if rule.min is not None and cmp < rule.min:
                flag("min", col, line, raw)
            if rule.max is not None and cmp > rule.max:
                flag("max", col, line, raw)
            if rule.pattern is not None and not rule.pattern.search(raw):
                flag("pattern", col, line, raw)
            if rule.min_length is not None and len(raw) < rule.min_length:
                flag("min_length", col, line, raw)
            if rule.max_length is not None and len(raw) > rule.max_length:
                flag("max_length", col, line, raw)
            if rule.unique:
                if val in seen[col]:
                    flag("unique", col, line, raw)
                seen[col].add(val)
        if check_pk:
            key = tuple(row[idx[c]].strip() for c in contract.primary_key)
            if any(k == "" for k in key):
                flag("primary_key_null", ",".join(contract.primary_key), line, list(key))
            elif key in pk_seen:
                flag("primary_key_duplicate", ",".join(contract.primary_key), line, list(key))
            else:
                pk_seen.add(key)

    if contract.row_count_min is not None and n < contract.row_count_min:
        schema_errors.append(f"row count {n} below minimum {contract.row_count_min}")
    if contract.row_count_max is not None and n > contract.row_count_max:
        schema_errors.append(f"row count {n} above maximum {contract.row_count_max}")
    return Report(contract.name, n, schema_errors, list(viols.values()))


def check_file(contract: Contract, csv_path: str | Path) -> Report:
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        try:
            header = next(reader)
        except StopIteration:
            return Report(contract.name, 0, ["file is empty (no header)"], [])
        return check_rows(contract, [h.strip() for h in header], reader)
