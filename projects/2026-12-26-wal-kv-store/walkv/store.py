"""Key-value store over the write-ahead log.

Directory layout:

    <dir>/wal.dat        append-only log of records (see record.py)
    <dir>/snapshot.dat   optional compacted state: magic, crc, length, JSON

A write is acknowledged only after its record has been appended (and, with
``sync="always"``, fsynced). The in-memory dict is updated after the append,
so a failed write never shows up in reads.

Recovery on open:

1. load the snapshot if present (a bad snapshot CRC is an error: unlike the
   log tail, a snapshot is written atomically and should never be partial);
2. scan the log; records with seq <= snapshot seq are skipped (they are left
   over when a crash hits between the snapshot rename and the log truncate);
3. stop at the first untrusted record and truncate the log there, so the
   next append does not land after garbage. If valid records exist after the
   damage, the log was corrupted in the middle: ``strict=True`` refuses to
   open instead of discarding them.

Compaction writes the full state to ``snapshot.dat.tmp``, fsyncs it, renames
it over ``snapshot.dat``, fsyncs the directory, then truncates the log.
"""

from __future__ import annotations

import json
import os
import struct
import zlib
from dataclasses import asdict, dataclass

from .record import DEL, PUT, Op, encode, scan

WAL_NAME = "wal.dat"
SNAPSHOT_NAME = "snapshot.dat"
SNAPSHOT_MAGIC = b"WKVS"
SNAPSHOT_HEAD = struct.Struct("<4sII")  # magic, crc, length
SYNC_MODES = ("always", "flush")


class CorruptionError(RuntimeError):
    """The log or snapshot is damaged in a way recovery will not paper over."""


@dataclass
class RecoveryReport:
    snapshot_seq: int = 0
    records_replayed: int = 0
    records_skipped: int = 0  # already covered by the snapshot
    last_seq: int = 0
    stop: str = "eof"
    stop_detail: str = ""
    truncated_bytes: int = 0
    mid_log_corruption: bool = False
    records_after_damage: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


def apply_ops(state: dict[str, str], ops) -> None:
    for op in ops:
        if op.kind == PUT:
            state[op.key] = op.value
        elif op.kind == DEL:
            state.pop(op.key, None)


def _fsync_dir(path: str) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:  # not supported on every platform
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def write_snapshot(path: str, seq: int, state: dict[str, str]) -> None:
    body = json.dumps({"seq": seq, "data": state}, sort_keys=True,
                      ensure_ascii=False).encode("utf-8")
    blob = SNAPSHOT_HEAD.pack(SNAPSHOT_MAGIC, zlib.crc32(body), len(body)) + body
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(blob)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    _fsync_dir(os.path.dirname(path) or ".")


def read_snapshot(path: str) -> tuple[int, dict[str, str]]:
    with open(path, "rb") as fh:
        blob = fh.read()
    if len(blob) < SNAPSHOT_HEAD.size:
        raise CorruptionError(f"{path}: snapshot shorter than its header")
    magic, crc, length = SNAPSHOT_HEAD.unpack_from(blob, 0)
    body = blob[SNAPSHOT_HEAD.size:]
    if magic != SNAPSHOT_MAGIC:
        raise CorruptionError(f"{path}: bad magic {magic!r}")
    if len(body) != length or zlib.crc32(body) != crc:
        raise CorruptionError(f"{path}: snapshot checksum or length mismatch")
    doc = json.loads(body.decode("utf-8"))
    return int(doc["seq"]), dict(doc["data"])


class Store:
    def __init__(self, path: str, sync: str = "always", strict: bool = False,
                 repair: bool = True):
        if sync not in SYNC_MODES:
            raise ValueError(f"sync must be one of {SYNC_MODES}, got {sync!r}")
        self.path = path
        self.sync = sync
        self.strict = strict
        os.makedirs(path, exist_ok=True)
        self.wal_path = os.path.join(path, WAL_NAME)
        self.snapshot_path = os.path.join(path, SNAPSHOT_NAME)
        self._state: dict[str, str] = {}
        self.seq = 0
        self.report = self._recover(repair)
        self._fh = open(self.wal_path, "ab")

    # -- recovery ---------------------------------------------------------
    def _recover(self, repair: bool) -> RecoveryReport:
        report = RecoveryReport()
        if os.path.exists(self.snapshot_path):
            report.snapshot_seq, self._state = read_snapshot(self.snapshot_path)
            self.seq = report.snapshot_seq
        data = b""
        if os.path.exists(self.wal_path):
            with open(self.wal_path, "rb") as fh:
                data = fh.read()
        result = scan(data)
        report.stop, report.stop_detail = result.stop, result.stop_detail
        report.mid_log_corruption = result.mid_log_corruption
        report.records_after_damage = len(result.later_valid)
        if result.mid_log_corruption and self.strict:
            raise CorruptionError(
                f"{self.wal_path}: {result.stop} at byte {result.good_end} "
                f"({result.stop_detail}) with {len(result.later_valid)} valid "
                f"record(s) after it; refusing to truncate in strict mode")
        for rec in result.records:
            if rec.seq <= self.seq:
                report.records_skipped += 1
                continue
            apply_ops(self._state, rec.ops)
            self.seq = rec.seq
            report.records_replayed += 1
        report.last_seq = self.seq
        report.truncated_bytes = result.discarded_bytes
        if repair and result.discarded_bytes:
            with open(self.wal_path, "r+b") as fh:
                fh.truncate(result.good_end)
                fh.flush()
                os.fsync(fh.fileno())
        return report

    # -- writes -----------------------------------------------------------
    def write_batch(self, ops: list[Op]) -> int:
        """Append ``ops`` as one atomic record and apply them. Returns seq."""
        self._check_open()
        seq = self.seq + 1
        blob = encode(seq, ops)
        self._fh.write(blob)
        self._fh.flush()
        if self.sync == "always":
            os.fsync(self._fh.fileno())
        apply_ops(self._state, ops)
        self.seq = seq
        return seq

    def put(self, key: str, value: str) -> int:
        return self.write_batch([Op.put(key, value)])

    def delete(self, key: str) -> int:
        return self.write_batch([Op.delete(key)])

    # -- reads ------------------------------------------------------------
    def get(self, key: str, default: str | None = None) -> str | None:
        return self._state.get(key, default)

    def items(self) -> list[tuple[str, str]]:
        return sorted(self._state.items())

    def snapshot_state(self) -> dict[str, str]:
        return dict(self._state)

    def __contains__(self, key: str) -> bool:
        return key in self._state

    def __len__(self) -> int:
        return len(self._state)

    # -- maintenance ------------------------------------------------------
    def wal_size(self) -> int:
        self._check_open()
        self._fh.flush()
        return os.path.getsize(self.wal_path)

    def compact(self) -> int:
        """Write a snapshot of the current state and empty the log.

        Returns the number of log bytes reclaimed.
        """
        reclaimed = self.wal_size()
        write_snapshot(self.snapshot_path, self.seq, self._state)
        self._fh.close()
        with open(self.wal_path, "r+b") as fh:
            fh.truncate(0)
            fh.flush()
            os.fsync(fh.fileno())
        self._fh = open(self.wal_path, "ab")
        return reclaimed

    def close(self) -> None:
        if self._fh is not None and not self._fh.closed:
            self._fh.flush()
            if self.sync == "always":
                os.fsync(self._fh.fileno())
            self._fh.close()

    def _check_open(self) -> None:
        if self._fh is None or self._fh.closed:
            raise RuntimeError("store is closed")

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
