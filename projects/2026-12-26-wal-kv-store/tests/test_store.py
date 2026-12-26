import os

import pytest

from walkv.record import Op
from walkv.store import SNAPSHOT_NAME, WAL_NAME, CorruptionError, Store


def test_writes_survive_reopen(tmp_path):
    with Store(str(tmp_path)) as s:
        assert s.put("a", "1") == 1
        assert s.write_batch([Op.put("b", "2"), Op.delete("a")]) == 2
    with Store(str(tmp_path)) as s:
        assert s.items() == [("b", "2")]
        assert s.seq == 2 and s.report.records_replayed == 2 and s.report.stop == "eof"


def test_torn_tail_is_truncated_and_next_write_is_readable(tmp_path):
    with Store(str(tmp_path)) as s:
        s.put("a", "1")
        good = s.wal_size()
    with open(tmp_path / WAL_NAME, "ab") as fh:
        fh.write(b"\x07\x00\x00")
    with Store(str(tmp_path)) as s:
        assert s.report.stop == "torn_header" and s.report.truncated_bytes == 3
        assert os.path.getsize(tmp_path / WAL_NAME) == good
        s.put("b", "2")
    with Store(str(tmp_path)) as s:
        assert s.items() == [("a", "1"), ("b", "2")] and s.report.stop == "eof"


def test_repair_false_leaves_file_alone(tmp_path):
    with Store(str(tmp_path)) as s:
        s.put("a", "1")
    with open(tmp_path / WAL_NAME, "ab") as fh:
        fh.write(b"junk")
    size = os.path.getsize(tmp_path / WAL_NAME)
    s = Store(str(tmp_path), repair=False)
    s._fh.close()
    assert os.path.getsize(tmp_path / WAL_NAME) == size


def _corrupt_first_record(tmp_path):
    with Store(str(tmp_path)) as s:
        s.put("a", "1")
        s.put("b", "2")
    raw = bytearray((tmp_path / WAL_NAME).read_bytes())
    raw[15] ^= 0x01
    (tmp_path / WAL_NAME).write_bytes(bytes(raw))


def test_strict_refuses_mid_log_corruption(tmp_path):
    _corrupt_first_record(tmp_path)
    with pytest.raises(CorruptionError, match="strict"):
        Store(str(tmp_path), strict=True)


def test_lenient_reports_mid_log_corruption(tmp_path):
    _corrupt_first_record(tmp_path)
    with Store(str(tmp_path)) as s:
        assert len(s) == 0
        assert s.report.mid_log_corruption and s.report.records_after_damage == 1


def test_compact_then_more_writes(tmp_path):
    with Store(str(tmp_path)) as s:
        for i in range(5):
            s.put(f"k{i}", str(i))
        s.delete("k0")
        assert s.compact() > 0 and s.wal_size() == 0
        s.put("k9", "9")
    with Store(str(tmp_path)) as s:
        assert s.report.snapshot_seq == 6 and s.report.records_replayed == 1
        assert s.get("k9") == "9" and "k0" not in s and len(s) == 5


def test_bad_snapshot_is_an_error(tmp_path):
    with Store(str(tmp_path)) as s:
        s.put("a", "1")
        s.compact()
    raw = bytearray((tmp_path / SNAPSHOT_NAME).read_bytes())
    raw[-2] ^= 0xFF
    (tmp_path / SNAPSHOT_NAME).write_bytes(bytes(raw))
    with pytest.raises(CorruptionError):
        Store(str(tmp_path))


def test_closed_store_and_bad_sync(tmp_path):
    s = Store(str(tmp_path), sync="flush")
    s.close()
    with pytest.raises(RuntimeError):
        s.put("a", "1")
    with pytest.raises(ValueError):
        Store(str(tmp_path), sync="sometimes")
