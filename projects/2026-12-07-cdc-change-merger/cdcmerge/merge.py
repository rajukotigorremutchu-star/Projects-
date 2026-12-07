"""Per-key merge of ordered change events into a snapshot.

The snapshot keeps, for every key, the last applied row image and the LSN that
produced it. Deletes leave a *tombstone* (``deleted=True``) carrying the delete's LSN,
so an older event that arrives late cannot resurrect a deleted row.

Rules, applied to events in LSN order (ties broken by input line):

* ``lsn <= row.lsn`` for the key -> **stale**, skipped. This covers replays of an
  already-merged batch and late, out-of-order arrivals.
* Same key and same LSN seen twice in one batch -> **duplicate** if the payload is
  identical, **conflict** otherwise; the second copy is skipped either way.
* ``c`` on a live row, ``u`` on a missing/deleted row, ``d`` on a missing/deleted row,
  and a ``before`` image that disagrees with the stored row are **anomalies**.
  In ``lenient`` mode they are reported and still applied (``c``/``u`` become upserts,
  ``d`` writes a tombstone). In ``strict`` mode they are reported and skipped.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable

from cdcmerge.events import ChangeEvent, Key, sort_key

MODES = ("lenient", "strict")


@dataclass(frozen=True)
class Row:
    values: dict
    lsn: int
    deleted: bool = False


@dataclass
class Snapshot:
    rows: dict[Key, Row] = field(default_factory=dict)

    @property
    def watermark(self) -> int:
        """Highest LSN reflected in the snapshot (0 when empty)."""
        return max((r.lsn for r in self.rows.values()), default=0)

    def live(self) -> dict[Key, Row]:
        return {k: r for k, r in self.rows.items() if not r.deleted}

    def tombstones(self) -> dict[Key, Row]:
        return {k: r for k, r in self.rows.items() if r.deleted}


@dataclass(frozen=True)
class Anomaly:
    kind: str
    key: Key
    lsn: int
    line: int
    detail: str
    applied: bool


@dataclass
class MergeResult:
    snapshot: Snapshot
    stats: Counter
    anomalies: list[Anomaly]
    changed: dict[Key, str]  # key -> "insert" | "update" | "delete" (net effect)


def _norm(values: dict | None) -> dict:
    return {k: (None if v is None else str(v)) for k, v in (values or {}).items()}


def _before_mismatch(before: dict | None, current: Row) -> list[str]:
    if before is None:
        return []
    cur = _norm(current.values)
    want = _norm(before)
    return sorted(c for c in want if c in cur and cur[c] != want[c])


def merge(
    snapshot: Snapshot,
    events: Iterable[ChangeEvent],
    mode: str = "lenient",
    partial_updates: bool = False,
) -> MergeResult:
    """Apply ``events`` on top of ``snapshot`` and return a new snapshot.

    The input snapshot is not modified. ``partial_updates=True`` treats ``after``
    images of updates as sparse (columns missing from ``after`` keep their old value).
    """
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}, got {mode!r}")

    rows = dict(snapshot.rows)
    stats: Counter = Counter()
    anomalies: list[Anomaly] = []
    seen: dict[tuple[Key, int], ChangeEvent] = {}
    original = {k: r for k, r in snapshot.rows.items()}

    for ev in sorted(events, key=lambda e: (e.lsn, e.line)):
        stats["events"] += 1
        prior = seen.get((ev.key, ev.lsn))
        if prior is not None:
            same = (prior.op, _norm(prior.after)) == (ev.op, _norm(ev.after))
            if same:
                stats["duplicate"] += 1
            else:
                stats["conflict"] += 1
                stats["anomaly"] += 1
                anomalies.append(Anomaly("conflicting_duplicate", ev.key, ev.lsn, ev.line,
                                         f"differs from line {prior.line}", applied=False))
            continue
        seen[(ev.key, ev.lsn)] = ev

        current = rows.get(ev.key)
        if current is not None and ev.lsn <= current.lsn:
            stats["stale"] += 1
            continue

        live = current is not None and not current.deleted
        problem = None
        if ev.op == "c" and live:
            problem = ("create_on_existing", "row already exists; applied as upsert")
        elif ev.op == "u" and not live:
            problem = ("update_on_missing", "no live row; applied as upsert")
        elif ev.op == "d" and not live:
            problem = ("delete_on_missing", "no live row; tombstone recorded")
        elif live and ev.op in ("u", "d"):
            cols = _before_mismatch(ev.before, current)
            if cols:
                problem = ("before_image_mismatch", "columns differ: " + ", ".join(cols))

        if problem is not None:
            apply_it = mode == "lenient"
            anomalies.append(Anomaly(problem[0], ev.key, ev.lsn, ev.line, problem[1], apply_it))
            stats["anomaly"] += 1
            if not apply_it:
                stats["skipped"] += 1
                continue

        if ev.is_delete:
            # Keep the last known image (or the event's key/before image for keys we
            # never saw) so the tombstone still carries its key columns on disk.
            base = dict(current.values) if current else dict(ev.before or {})
            base.update(ev.key_values)
            rows[ev.key] = Row(values=base, lsn=ev.lsn, deleted=True)
            stats["delete"] += 1
        else:
            values = dict(ev.after)
            if partial_updates and live and ev.op == "u":
                values = {**current.values, **ev.after}
            rows[ev.key] = Row(values=values, lsn=ev.lsn)
            stats["upsert"] += 1

    changed = _net_changes(original, rows)
    return MergeResult(Snapshot(rows), stats, anomalies, changed)


def _net_changes(before: dict[Key, Row], after: dict[Key, Row]) -> dict[Key, str]:
    """Net effect per key between two snapshots, ignoring tombstone-only churn."""
    out: dict[Key, str] = {}
    for key, new in after.items():
        old = before.get(key)
        was_live = old is not None and not old.deleted
        if new.deleted:
            if was_live:
                out[key] = "delete"
        elif not was_live:
            out[key] = "insert"
        elif _norm(old.values) != _norm(new.values):
            out[key] = "update"
    return dict(sorted(out.items(), key=lambda kv: sort_key(kv[0])))


def compact_tombstones(snapshot: Snapshot, retain_lsns: int) -> tuple[Snapshot, int]:
    """Drop tombstones older than ``watermark - retain_lsns``.

    Returns the compacted snapshot and the number of tombstones removed. Once a
    tombstone is gone, a late event older than the delete can resurrect the row, so
    ``retain_lsns`` should cover the longest expected delivery delay.
    """
    if retain_lsns < 0:
        raise ValueError("retain_lsns must be >= 0")
    cutoff = snapshot.watermark - retain_lsns
    kept = {k: r for k, r in snapshot.rows.items() if not (r.deleted and r.lsn < cutoff)}
    return Snapshot(kept), len(snapshot.rows) - len(kept)
