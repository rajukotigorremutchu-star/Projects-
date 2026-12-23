"""Per-table checks over a load log.

The load log is a CSV with columns ``table,partition,loaded_at,row_count``:
one row per successful load of a partition. A partition loaded more than once
(a rerun or backfill) takes its row count from the *last* load, is judged for
lateness by its *first* load, and the number of reloads is reported.

Checks, per table:

* ``missing`` (error): a due partition has no load.
* ``empty``   (error): the latest load of a partition wrote 0 rows.
* ``late``    (warn):  a partition arrived after its deadline.
* ``volume``  (warn):  the newest loaded partition's row count is far from the
  median of the partitions before it (robust z-score using the MAD).
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from statistics import median

from freshwatch.catalog import Catalog, TableSpec, parse_time

ERROR, WARN = "error", "warn"


@dataclass(frozen=True)
class Load:
    table: str
    partition: str
    loaded_at: datetime
    row_count: int


@dataclass
class Finding:
    table: str
    kind: str
    severity: str
    partition: str
    detail: str

    def to_dict(self) -> dict:
        return {
            "table": self.table,
            "kind": self.kind,
            "severity": self.severity,
            "partition": self.partition,
            "detail": self.detail,
        }


@dataclass
class TableResult:
    table: str
    due: int = 0
    loaded: int = 0
    latest_partition: str | None = None
    data_age: timedelta | None = None  # as_of minus end of the newest partition
    reloads: int = 0
    findings: list[Finding] = field(default_factory=list)

    @property
    def missing(self) -> list[str]:
        return [f.partition for f in self.findings if f.kind == "missing"]

    @property
    def has_errors(self) -> bool:
        return any(f.severity == ERROR for f in self.findings)


@dataclass
class LoadLog:
    # table -> partition -> loads in file order
    loads: dict[str, dict[str, list[Load]]]
    problems: list[str]  # rows that could not be used, with line numbers


def read_loads(path: str, catalog: Catalog) -> LoadLog:
    loads: dict[str, dict[str, list[Load]]] = {t: {} for t in catalog.tables}
    problems: list[str] = []
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        required = {"table", "partition", "loaded_at", "row_count"}
        if not reader.fieldnames or not required <= set(reader.fieldnames):
            raise ValueError(f"{path}: load log needs columns {sorted(required)}")
        for line, row in enumerate(reader, start=2):
            table = (row["table"] or "").strip()
            spec = catalog.tables.get(table)
            if spec is None:
                problems.append(f"line {line}: unknown table {table!r}")
                continue
            part = (row["partition"] or "").strip()
            try:
                spec.start_of(part)
            except ValueError:
                problems.append(f"line {line}: {table}: bad {spec.cadence} partition {part!r}")
                continue
            try:
                loaded_at = parse_time(row["loaded_at"] or "")
                count = int(row["row_count"])
            except (ValueError, TypeError):
                problems.append(f"line {line}: {table}: bad loaded_at or row_count")
                continue
            if count < 0:
                problems.append(f"line {line}: {table}: negative row_count")
                continue
            loads[table].setdefault(part, []).append(Load(table, part, loaded_at, count))
    return LoadLog(loads, problems)


def _final(loads: list[Load]) -> Load:
    return max(loads, key=lambda ld: ld.loaded_at)


def robust_z(value: float, history: list[float]) -> float:
    """0.6745 * (x - median) / MAD, with the MAD floored at 1% of the median
    (and at 1 row) so a perfectly flat history does not divide by zero."""
    med = median(history)
    mad = median(abs(h - med) for h in history)
    mad = max(mad, 0.01 * abs(med), 1.0)
    return 0.6745 * (value - med) / mad


def check_table(spec: TableSpec, parts: dict[str, list[Load]], as_of: datetime) -> TableResult:
    res = TableResult(spec.name)
    due = spec.due_partitions(as_of)
    res.due = len(due)
    # Only loads that had happened by as_of count, so a past as_of replays
    # what the monitor would have seen then.
    seen = {
        p: [ld for ld in loads if ld.loaded_at <= as_of]
        for p, loads in parts.items()
        if spec.start_of(p) >= spec.since
    }
    seen = {p: loads for p, loads in seen.items() if loads}
    final = {p: _final(loads) for p, loads in seen.items()}
    res.loaded = len(final)
    res.reloads = sum(len(loads) - 1 for loads in seen.values())

    for p in due:
        if p not in final:
            late_by = as_of - spec.deadline(p)
            res.findings.append(Finding(
                spec.name, "missing", ERROR, p,
                f"not loaded; deadline {spec.deadline(p):%Y-%m-%d %H:%M}Z passed {_hours(late_by)} ago",
            ))

    ordered = sorted(final, key=spec.start_of)
    for p in ordered:
        load = final[p]
        if load.row_count == 0:
            res.findings.append(Finding(spec.name, "empty", ERROR, p, "latest load wrote 0 rows"))
        # Lateness uses the first load: a later rerun or backfill does not make
        # a partition that arrived on time late.
        first = min(ld.loaded_at for ld in seen[p])
        overrun = first - spec.deadline(p)
        if overrun > timedelta(0):
            res.findings.append(Finding(
                spec.name, "late", WARN, p, f"arrived {_hours(overrun)} after its deadline",
            ))

    if ordered:
        newest = ordered[-1]
        res.latest_partition = newest
        res.data_age = as_of - spec.window(newest)[1]
        history = [final[p].row_count for p in ordered[:-1]][-spec.volume_window:]
        count = final[newest].row_count
        if len(history) >= spec.volume_min_history and count > 0:
            z = robust_z(count, history)
            if abs(z) >= spec.volume_threshold:
                res.findings.append(Finding(
                    spec.name, "volume", WARN, newest,
                    f"{count} rows vs median {median(history):g} of last {len(history)} "
                    f"(robust z {z:+.1f}, threshold {spec.volume_threshold:g})",
                ))
    res.findings.sort(key=lambda f: (spec.start_of(f.partition), f.kind))
    return res


def check_all(catalog: Catalog, log: LoadLog, as_of: datetime) -> dict[str, TableResult]:
    return {
        name: check_table(catalog.tables[name], log.loads.get(name, {}), as_of)
        for name in catalog.order
    }


def _hours(delta: timedelta) -> str:
    minutes = int(delta.total_seconds() // 60)
    h, m = divmod(minutes, 60)
    return f"{h}h{m:02d}m"
