"""Fault injection for the store's recovery path.

A workload is a list of batches (each a list of Op). From it we build the
exact log bytes the store would write, plus the expected state after each
committed record. Then:

* ``truncation_test`` cuts the log at every byte offset (a crash mid-append)
  and checks that recovery yields exactly the state of the records that fit
  entirely before the cut, that the log is repaired, and that the store then
  accepts a new write that survives another reopen;
* ``bitflip_test`` flips single bits at seeded random offsets and checks
  that recovery never returns a state other than "every record before the
  damaged one", and counts how often the damage was reported as mid-log
  corruption;
* ``compaction_crash_test`` simulates a crash after the snapshot rename but
  before the log truncate and checks no record is applied twice.

Everything runs in temporary directories; nothing touches the caller's data.
"""

from __future__ import annotations

import json
import os
import random
import tempfile
from collections import Counter
from dataclasses import dataclass, field

from .record import Op, encode
from .store import SNAPSHOT_NAME, WAL_NAME, Store, apply_ops, write_snapshot


def load_workload(path: str) -> list[list[Op]]:
    """Read a JSON Lines workload: put, del or batch per line."""
    batches = []
    with open(path, encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                doc = json.loads(line)
                batches.append(_parse_entry(doc))
            except (ValueError, KeyError, TypeError) as exc:
                raise ValueError(f"{path}:{lineno}: {exc}") from exc
    return batches


def _parse_entry(doc: dict) -> list[Op]:
    kind = doc["op"]
    if kind == "put":
        return [Op.put(str(doc["key"]), str(doc["value"]))]
    if kind == "del":
        return [Op.delete(str(doc["key"]))]
    if kind == "batch":
        ops = [op for sub in doc["ops"] for op in _parse_entry(sub)]
        if not ops:
            raise ValueError("empty batch")
        return ops
    raise ValueError(f"unknown op {kind!r}")


@dataclass
class BuiltLog:
    data: bytes
    ends: list[int]  # ends[i] = byte offset just past record i
    states: list[dict[str, str]]  # states[k] = state after k records


def build_log(batches: list[list[Op]], first_seq: int = 1) -> BuiltLog:
    parts, ends, states = [], [], [{}]
    state: dict[str, str] = {}
    pos = 0
    for i, ops in enumerate(batches):
        blob = encode(first_seq + i, ops)
        parts.append(blob)
        pos += len(blob)
        ends.append(pos)
        apply_ops(state, ops)
        states.append(dict(state))
    return BuiltLog(b"".join(parts), ends, states)


def _committed_before(ends: list[int], offset: int) -> int:
    """Number of records that end at or before ``offset``."""
    return sum(1 for end in ends if end <= offset)


@dataclass
class TestSummary:
    name: str
    cases: int = 0
    failures: list[str] = field(default_factory=list)
    stops: Counter = field(default_factory=Counter)
    mid_log_reports: int = 0

    @property
    def ok(self) -> bool:
        return not self.failures

    def to_dict(self) -> dict:
        return {"name": self.name, "cases": self.cases, "ok": self.ok,
                "failures": self.failures[:20], "failure_count": len(self.failures),
                "stops": dict(sorted(self.stops.items())),
                "mid_log_reports": self.mid_log_reports}


def _write_wal(directory: str, data: bytes) -> None:
    with open(os.path.join(directory, WAL_NAME), "wb") as fh:
        fh.write(data)


def truncation_test(batches: list[list[Op]], step: int = 1) -> TestSummary:
    log = build_log(batches)
    summary = TestSummary("truncate")
    for cut in range(0, len(log.data) + 1, step):
        summary.cases += 1
        k = _committed_before(log.ends, cut)
        with tempfile.TemporaryDirectory() as d:
            _write_wal(d, log.data[:cut])
            with Store(d, sync="flush") as s:
                summary.stops[s.report.stop] += 1
                if s.snapshot_state() != log.states[k]:
                    summary.failures.append(f"cut {cut}: state != after {k} records")
                    continue
                if s.wal_size() != (log.ends[k - 1] if k else 0):
                    summary.failures.append(f"cut {cut}: log not truncated to record {k}")
                    continue
                s.put("__probe__", str(cut))
            with Store(d, sync="flush") as s:
                expected = dict(log.states[k], __probe__=str(cut))
                if s.snapshot_state() != expected or s.report.stop != "eof":
                    summary.failures.append(f"cut {cut}: write after recovery lost")
    return summary


def bitflip_test(batches: list[list[Op]], flips: int = 200, seed: int = 7) -> TestSummary:
    log = build_log(batches)
    rng = random.Random(seed)
    summary = TestSummary("bitflip")
    for _ in range(flips):
        summary.cases += 1
        offset = rng.randrange(len(log.data))
        bit = rng.randrange(8)
        damaged = bytearray(log.data)
        damaged[offset] ^= 1 << bit
        k = _committed_before(log.ends, offset)  # the record holding `offset` is k
        with tempfile.TemporaryDirectory() as d:
            _write_wal(d, bytes(damaged))
            with Store(d, sync="flush") as s:
                summary.stops[s.report.stop] += 1
                if s.report.mid_log_corruption:
                    summary.mid_log_reports += 1
                if s.snapshot_state() != log.states[k]:
                    summary.failures.append(
                        f"flip byte {offset} bit {bit}: state != after {k} records")
    return summary


def compaction_crash_test(batches: list[list[Op]]) -> TestSummary:
    """Crash after snapshot rename, before log truncate, at every record."""
    log = build_log(batches)
    summary = TestSummary("compaction-crash")
    for k in range(len(batches) + 1):
        summary.cases += 1
        with tempfile.TemporaryDirectory() as d:
            _write_wal(d, log.data)
            write_snapshot(os.path.join(d, SNAPSHOT_NAME), k, log.states[k])
            with Store(d, sync="flush") as s:
                summary.stops[s.report.stop] += 1
                if s.snapshot_state() != log.states[-1]:
                    summary.failures.append(f"snapshot at {k}: final state differs")
                elif s.report.records_skipped != k:
                    summary.failures.append(
                        f"snapshot at {k}: skipped {s.report.records_skipped} records")
    return summary


def run_all(batches: list[list[Op]], flips: int = 200, seed: int = 7) -> list[TestSummary]:
    return [truncation_test(batches), bitflip_test(batches, flips, seed),
            compaction_crash_test(batches)]
