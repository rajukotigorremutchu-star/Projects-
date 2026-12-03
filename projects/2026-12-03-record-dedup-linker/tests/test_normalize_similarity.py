import pytest

from dedupkit import normalize as norm
from dedupkit import similarity as sim


def test_text_strips_accents_punctuation_and_case():
    assert norm.text("  José  O'Neil-García ") == "jose o neil garcia"
    assert norm.text(None) == ""


def test_given_name_maps_nicknames():
    assert norm.given_name("Bob") == "robert"
    assert norm.given_name("Priya") == "priya"


def test_email_canonicalisation():
    assert norm.email("J.Smith+news@GoogleMail.com") == "jsmith@gmail.com"
    assert norm.email("first.last+x@example.org") == "first.last@example.org"
    assert norm.email("not-an-email") == ""


def test_phone_keeps_last_ten_digits():
    assert norm.phone("+1 (555) 010-2233") == norm.phone("555.010.2233") == "5550102233"


def test_address_abbreviates_street_types():
    assert norm.address("12 Oak Street, Apartment 4") == "12 oak st apt 4"


@pytest.mark.parametrize("a,b,expected", [
    ("martha", "marhta", 0.9611),
    ("dwayne", "duane", 0.84),
    ("dixon", "dicksonx", 0.8133),
])
def test_jaro_winkler_reference_values(a, b, expected):
    assert sim.jaro_winkler(a, b) == pytest.approx(expected, abs=1e-4)


def test_jaro_edge_cases():
    assert sim.jaro("", "") == 0.0
    assert sim.jaro("abc", "") == 0.0
    assert sim.jaro("abc", "xyz") == 0.0


def test_levenshtein():
    assert sim.levenshtein("kitten", "sitting") == 3
    assert sim.levenshtein_ratio("abc", "abc") == 1.0
    assert sim.levenshtein_ratio("", "") == 1.0


def test_token_jaccard_ignores_order():
    assert sim.token_jaccard("oak st 12", "12 oak st") == 1.0
    assert sim.token_jaccard("a b", "b c") == pytest.approx(1 / 3)


def test_exact_requires_non_empty():
    assert sim.exact("", "") == 0.0
    assert sim.exact("x", "x") == 1.0
