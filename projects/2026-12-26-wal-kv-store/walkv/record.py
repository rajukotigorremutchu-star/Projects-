"""Binary WAL record format and a log scanner.

Every record is one atomic batch of operations:

    +---------+-----------+------------------------------------------+
    | crc u32 | len u32   | payload (len bytes)                      |
    +---------+-----------+------------------------------------------+
    payload = seq u64 | count u32 | op * count
    op      = kind u8 | klen u32 | vlen u32 | key bytes | value bytes

All integers are little-endian. The CRC32 covers the 4 length bytes and the
payload, so a corrupted length field is caught as well. A delete is an op
with kind DEL and vlen 0.

``scan`` walks a log and stops at the first record it cannot trust. It says
why it stopped and whether any valid records appear *after* that point: a
damaged tail followed by nothing is the normal result of a crash mid-write,
while valid records after the damage mean the middle of the log was
corrupted and data after it would be lost by truncating.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field

PUT = 1
DEL = 2

HEADER = struct.Struct("<II")  # crc, length
PAYLOAD_HEAD = struct.Struct("<QI")  # seq, op count
OP_HEAD = struct.Struct("<BII")  # kind, key length, value length

MAX_RECORD = 16 * 1024 * 1024  # refuse to trust lengths above 16 MiB


class RecordError(ValueError):
    """A payload that passed its CRC but does not decode."""


@dataclass(frozen=True)
class Op:
    kind: int
    key: str
    value: str | None = None

    @staticmethod
    def put(key: str, value: str) -> "Op":
        return Op(PUT, key, value)

    @staticmethod
    def delete(key: str) -> "Op":
        return Op(DEL, key, None)


@dataclass(frozen=True)
class Record:
    offset: int
    end: int
    seq: int
    ops: tuple[Op, ...]


@dataclass
class ScanResult:
    records: list[Record]
    good_end: int  # byte offset just past the last trusted record
    size: int
    stop: str  # "eof", "torn_header", "torn_payload", "zero_fill",
    #            "bad_length", "bad_crc", "bad_payload", "seq_regression"
    stop_detail: str = ""
    later_valid: list[int] = field(default_factory=list)  # offsets after the damage

    @property
    def clean(self) -> bool:
        return self.stop == "eof"

    @property
    def mid_log_corruption(self) -> bool:
        return bool(self.later_valid)

    @property
    def discarded_bytes(self) -> int:
        return self.size - self.good_end


def encode(seq: int, ops: list[Op] | tuple[Op, ...]) -> bytes:
    if not ops:
        raise ValueError("a record needs at least one op")
    parts = [PAYLOAD_HEAD.pack(seq, len(ops))]
    for op in ops:
        key = op.key.encode("utf-8")
        if op.kind == PUT:
            if op.value is None:
                raise ValueError(f"put of {op.key!r} has no value")
            value = op.value.encode("utf-8")
        elif op.kind == DEL:
            value = b""
        else:
            raise ValueError(f"unknown op kind {op.kind}")
        parts.append(OP_HEAD.pack(op.kind, len(key), len(value)))
        parts.append(key)
        parts.append(value)
    payload = b"".join(parts)
    length = struct.pack("<I", len(payload))
    crc = zlib.crc32(length + payload)
    return struct.pack("<I", crc) + length + payload


def decode_payload(payload: bytes) -> tuple[int, tuple[Op, ...]]:
    if len(payload) < PAYLOAD_HEAD.size:
        raise RecordError("payload shorter than its header")
    seq, count = PAYLOAD_HEAD.unpack_from(payload, 0)
    pos = PAYLOAD_HEAD.size
    ops = []
    for i in range(count):
        if pos + OP_HEAD.size > len(payload):
            raise RecordError(f"op {i} header runs past the payload")
        kind, klen, vlen = OP_HEAD.unpack_from(payload, pos)
        pos += OP_HEAD.size
        if pos + klen + vlen > len(payload):
            raise RecordError(f"op {i} body runs past the payload")
        try:
            key = payload[pos:pos + klen].decode("utf-8")
            value = payload[pos + klen:pos + klen + vlen].decode("utf-8")
        except UnicodeDecodeError as exc:
            raise RecordError(f"op {i} is not valid UTF-8") from exc
        pos += klen + vlen
        if kind == PUT:
            ops.append(Op(PUT, key, value))
        elif kind == DEL:
            if vlen:
                raise RecordError(f"op {i} is a delete with a value")
            ops.append(Op(DEL, key))
        else:
            raise RecordError(f"op {i} has unknown kind {kind}")
    if pos != len(payload):
        raise RecordError(f"{len(payload) - pos} trailing bytes in payload")
    if count == 0:
        raise RecordError("record has no ops")
    return seq, tuple(ops)


def read_at(data: bytes, offset: int) -> tuple[Record | None, str, str]:
    """Try to read one record at ``offset``.

    Returns (record, "", "") on success or (None, reason, detail).
    """
    remaining = len(data) - offset
    if remaining < HEADER.size:
        if not any(data[offset:]):
            return None, "zero_fill", f"{remaining} zero bytes"
        return None, "torn_header", f"{remaining} of {HEADER.size} header bytes"
    crc, length = HEADER.unpack_from(data, offset)
    if crc == 0 and length == 0 and not any(data[offset:]):
        return None, "zero_fill", f"{remaining} zero bytes to end of log"
    if length > MAX_RECORD or length < PAYLOAD_HEAD.size:
        return None, "bad_length", f"length field {length}"
    start = offset + HEADER.size
    if start + length > len(data):
        return None, "torn_payload", f"{len(data) - start} of {length} payload bytes"
    payload = data[start:start + length]
    if zlib.crc32(data[offset + 4:start] + payload) != crc:
        return None, "bad_crc", f"crc mismatch for {length}-byte record"
    try:
        seq, ops = decode_payload(payload)
    except RecordError as exc:
        return None, "bad_payload", str(exc)
    return Record(offset, start + length, seq, ops), "", ""


def scan(data: bytes, resync: bool = True) -> ScanResult:
    """Read records from the start of ``data`` until the first untrusted one."""
    records: list[Record] = []
    offset = 0
    last_seq = 0
    while offset < len(data):
        rec, reason, detail = read_at(data, offset)
        if rec is None:
            result = ScanResult(records, offset, len(data), reason, detail)
            break
        if rec.seq <= last_seq:
            result = ScanResult(records, offset, len(data), "seq_regression",
                                f"seq {rec.seq} after {last_seq}")
            break
        records.append(rec)
        last_seq = rec.seq
        offset = rec.end
    else:
        return ScanResult(records, offset, len(data), "eof")

    if resync:
        result.later_valid = _find_later_records(data, result.good_end + 1, last_seq)
    return result


def _find_later_records(data: bytes, start: int, last_seq: int) -> list[int]:
    """Byte-by-byte search for CRC-valid records with a higher seq after damage.

    A random 8-byte window passes the length bounds and the CRC with odds of
    about 2**-32, so a hit is strong evidence of a real record.
    """
    found = []
    offset = start
    while offset + HEADER.size + PAYLOAD_HEAD.size <= len(data):
        rec, _, _ = read_at(data, offset)
        if rec is not None and rec.seq > last_seq:
            found.append(offset)
            last_seq = rec.seq
            offset = rec.end
        else:
            offset += 1
    return found
