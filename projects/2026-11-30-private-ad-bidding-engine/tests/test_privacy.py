import json
import random
from dataclasses import asdict

import pytest

from bidengine.privacy import (InvalidRequest, Pseudonymizer, age_bucket, k_anonymous, laplace_count,
                               sanitize_request, sanitize_url, scrub_text)
from conftest import bid_request

P = Pseudonymizer(b"k" * 32, rotation_seconds=86_400)
NOW = 1_800_000_000.0


def test_raw_pii_never_survives_sanitisation():
    req = sanitize_request(bid_request(text="call me on +44 20 7946 0958 or mail jane@example.com, card 4111111111111111"), P, NOW)
    dumped = json.dumps(asdict(req))
    for leaked in ("198.51.100.23", "jane.doe@example.com", "jane@example.com", "415 555", "7946",
                   "4111111111111111", "51.5", "Mozilla", "u-1", "leak@example.com", "email="):
        assert leaked not in dumped, leaked
    assert req.page_url == "blog.example.com/run/1"
    assert req.country == "US" and req.device_type == "mobile" and req.age_bucket == "25-34"


def test_pseudonym_is_stable_within_epoch_and_rotates_across_epochs():
    a = P.key("u-1", NOW)
    assert a == P.key("u-1", NOW + 10)
    assert a != P.key("u-2", NOW)
    assert a != P.key("u-1", NOW + 86_400)
    assert len(a) == 32 and int(a, 16) >= 0
    assert a != Pseudonymizer(b"z" * 32).key("u-1", NOW)  # depends on the server secret


def test_no_consent_means_no_pseudonym_and_no_demographics():
    req = sanitize_request(bid_request(consent=False), P, NOW)
    assert req.user_key is None and req.age_bucket is None
    assert req.segment == "US|mobile|unknown"
    assert sanitize_request(bid_request(consent="yes"), P, NOW).user_key is None  # only literal true counts


def test_unknown_country_and_device_are_generalised():
    req = sanitize_request(bid_request(country="United States", device="fridge"), P, NOW)
    assert req.country == "ZZ" and req.device_type == "other"


@pytest.mark.parametrize("bad", [
    {}, {"request_id": "r"}, [], {"request_id": "r", "page": "x"},
    {"request_id": "r", "page": {"text": "hi"}, "floor_cpm": -1},
    {"request_id": "r", "page": {"text": "hi"}, "floor_cpm": "nan"},
    {"request_id": "r", "page": {"text": 5}},
])
def test_invalid_requests_are_rejected(bad):
    with pytest.raises(InvalidRequest):
        sanitize_request(bad, P, NOW)


def test_scrub_keeps_ordinary_numbers():
    assert scrub_text("best phones of 2025 and 2026") == "best phones of 2025 and 2026"
    assert "555" not in scrub_text("ring 415-555-0100 now")


def test_sanitize_url():
    assert sanitize_url("https://user:pw@Shop.Example.com:8443/a/b?x=1#frag") == "shop.example.com/a/b"
    assert sanitize_url("example.com/orders/12345678") == "example.com/orders/"
    assert sanitize_url("") == ""


def test_age_bucket():
    assert age_bucket(12) is None and age_bucket("17") == "13-17" and age_bucket(70) == "65+"
    assert age_bucket(None) is None and age_bucket("x") is None


def test_k_anonymity_and_laplace():
    rows = [{"segment": "a", "users": 25}, {"segment": "b", "users": 3}]
    assert [r["segment"] for r in k_anonymous(rows, 20)] == ["a"]
    rng = random.Random(0)
    noisy = [laplace_count(1000, 0.5, rng) for _ in range(4000)]
    assert abs(sum(noisy) / len(noisy) - 1000) < 0.5  # unbiased
    assert len(set(noisy)) > 10                        # actually noisy
    with pytest.raises(ValueError):
        laplace_count(1, 0)
