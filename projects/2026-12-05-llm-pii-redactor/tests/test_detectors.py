import pytest

from redactkit.detectors import detect, iban_valid, ipv4_valid, luhn_valid, ssn_valid


def kinds(text, **kw):
    return [(s.kind, s.text) for s in detect(text, **kw)]


@pytest.mark.parametrize("value,ok", [
    ("4111 1111 1111 1111", True),
    ("5500-0000-0000-0004", True),
    ("4111111111111112", False),
    ("1234", False),
])
def test_luhn(value, ok):
    assert luhn_valid(value) is ok


def test_ipv4_rules():
    assert ipv4_valid("192.0.2.1")
    assert not ipv4_valid("10.0.0.256")
    assert not ipv4_valid("10.01.0.1")


def test_iban_checksum():
    assert iban_valid("GB82 WEST 1234 5698 7654 32")
    assert not iban_valid("GB83 WEST 1234 5698 7654 32")


def test_ssn_rules():
    assert ssn_valid("123-45-6789")
    for bad in ("000-12-3456", "666-12-3456", "912-12-3456", "123-00-4567", "123-45-0000"):
        assert not ssn_valid(bad)


def test_detects_each_kind():
    text = ("a@b.io, 4111 1111 1111 1111, GB82 WEST 1234 5698 7654 32, "
            "123-45-6789, 192.0.2.7, +44 20 7946 0958")
    assert [k for k, _ in kinds(text)] == ["EMAIL", "CREDIT_CARD", "IBAN", "SSN", "IPV4", "PHONE"]


def test_rejects_shapes_that_fail_validation():
    text = "card 4111 1111 1111 1112, ip 300.1.1.1, ssn 999-12-3456"
    assert kinds(text) == []


def test_dates_times_and_short_numbers_are_not_flagged():
    assert kinds("order 884512 placed 2026-11-28 at 14:05, v1.2") == []


def test_card_wins_over_phone_overlap():
    assert kinds("pay 4111 1111 1111 1111 now") == [("CREDIT_CARD", "4111 1111 1111 1111")]


def test_kind_filter():
    assert kinds("x@y.com 192.0.2.7", kinds=["IPV4"]) == [("IPV4", "192.0.2.7")]


def test_offsets_point_at_source():
    text = "mail me: someone@example.com."
    (span,) = detect(text)
    assert text[span.start:span.end] == "someone@example.com"
