import struct

import pytest

from walkv.record import Op, RecordError, decode_payload, encode, scan


def two_records():
    return encode(1, [Op.put("a", "1")]) + encode(2, [Op.delete("a"), Op.put("b", "é")])


def test_roundtrip_batch_and_unicode():
    r = scan(two_records())
    assert r.clean and r.good_end == r.size
    assert [rec.seq for rec in r.records] == [1, 2]
    assert r.records[1].ops == (Op.delete("a"), Op.put("b", "é"))


def test_empty_log_is_clean():
    r = scan(b"")
    assert r.clean and r.records == []


def test_encode_rejects_empty_and_valueless_put():
    with pytest.raises(ValueError):
        encode(1, [])
    with pytest.raises(ValueError):
        encode(1, [Op(1, "k", None)])


@pytest.mark.parametrize("cut,stop", [(3, "torn_header"), (12, "torn_payload")])
def test_torn_tail_after_first_record(cut, stop):
    data = two_records()
    first_end = len(encode(1, [Op.put("a", "1")]))
    r = scan(data[:first_end + cut])
    assert r.stop == stop
    assert r.good_end == first_end and len(r.records) == 1
    assert not r.mid_log_corruption


def test_zero_filled_tail():
    data = two_records()
    r = scan(data + b"\0" * 64)
    assert r.stop == "zero_fill" and r.good_end == len(data)


def test_crc_covers_length_field():
    data = bytearray(two_records())
    data[4] ^= 0x01  # length of record 1: 1 byte longer, still in bounds
    r = scan(bytes(data))
    assert r.stop in ("bad_crc", "torn_payload")
    assert r.good_end == 0


def test_mid_log_corruption_finds_later_records():
    data = bytearray(two_records())
    data[20] ^= 0x10  # inside record 1's payload
    r = scan(bytes(data))
    assert r.stop == "bad_crc" and r.good_end == 0
    assert r.mid_log_corruption
    assert r.later_valid == [len(encode(1, [Op.put("a", "1")]))]


def test_seq_regression_stops_scan():
    data = encode(5, [Op.put("a", "1")]) + encode(3, [Op.put("b", "2")])
    r = scan(data)
    assert r.stop == "seq_regression" and len(r.records) == 1


def test_bad_length_is_rejected_without_reading_past_end():
    blob = struct.pack("<II", 0xDEADBEEF, 2**31) + b"x" * 20
    assert scan(blob).stop == "bad_length"


def test_decode_payload_rejects_trailing_bytes_and_bad_kind():
    good = encode(1, [Op.put("k", "v")])[8:]
    with pytest.raises(RecordError):
        decode_payload(good + b"!")
    bad_kind = bytearray(good)
    bad_kind[12] = 9
    with pytest.raises(RecordError):
        decode_payload(bytes(bad_kind))
