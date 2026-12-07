"""Read and write table snapshots as CSV.

A *state* file holds every key the merger knows about, including tombstones, plus two
bookkeeping columns: ``_lsn`` (LSN of the last applied change) and ``_deleted``
(``1`` for tombstones). It is the input to the next run. A *table* file holds only
live rows and data columns, which is what downstream consumers read.

CSV carries no types, so every value round-trips as a string; empty cells become
``None`` on read.
"""

from __future__ import annotations

import csv
import os

from cdcmerge.events import make_key, sort_key
from cdcmerge.merge import Row, Snapshot

META = ("_lsn", "_deleted")


def _by_key(item) -> tuple:
    return sort_key(item[0])


def read_snapshot(path, key_columns: list[str]) -> tuple[Snapshot, list[str]]:
    """Load a state CSV. A missing file is an empty snapshot (first run)."""
    if not os.path.exists(path):
        return Snapshot(), list(key_columns)
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        header = reader.fieldnames or []
        missing = [c for c in key_columns if c not in header]
        if missing:
            raise ValueError(f"snapshot {path} lacks key column(s): {', '.join(missing)}")
        has_meta = "_lsn" in header
        columns = [c for c in header if c not in META]
        rows: dict = {}
        for n, rec in enumerate(reader, start=2):
            values = {c: (rec[c] if rec[c] != "" else None) for c in columns}
            key = make_key(values, key_columns)
            if key in rows:
                raise ValueError(f"duplicate key {key} in snapshot at line {n}")
            lsn = int(rec["_lsn"]) if has_meta and rec["_lsn"] else 0
            deleted = has_meta and rec.get("_deleted") == "1"
            rows[key] = Row(values=values, lsn=lsn, deleted=deleted)
    return Snapshot(rows), columns


def collect_columns(snapshot: Snapshot, seed: list[str]) -> list[str]:
    """Seed columns first, then any new columns in first-seen order."""
    cols = list(seed)
    known = set(cols)
    for _, row in sorted(snapshot.rows.items(), key=_by_key):
        for c in row.values:
            if c not in known:
                cols.append(c)
                known.add(c)
    return cols


def _cell(v) -> str:
    return "" if v is None else str(v)


def write_state(path, snapshot: Snapshot, columns: list[str]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow([*columns, *META])
        for _, row in sorted(snapshot.rows.items(), key=_by_key):
            w.writerow([*(_cell(row.values.get(c)) for c in columns), row.lsn,
                        1 if row.deleted else 0])


def write_table(path, snapshot: Snapshot, columns: list[str]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(columns)
        for _, row in sorted(snapshot.live().items(), key=_by_key):
            w.writerow([_cell(row.values.get(c)) for c in columns])
