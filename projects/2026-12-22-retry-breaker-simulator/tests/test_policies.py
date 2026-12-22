import random

import pytest

from retrysim.policies import RetryBudget, RetryPolicy


def test_exponential_doubles_and_caps():
    p = RetryPolicy("e", max_attempts=6, backoff="exponential", base=0.1, cap=0.5)
    rng = random.Random(0)
    assert [p.delay(i, 0, rng) for i in range(1, 6)] == pytest.approx([0.1, 0.2, 0.4, 0.5, 0.5])


def test_none_and_fixed():
    rng = random.Random(0)
    assert RetryPolicy("n", max_attempts=3).delay(2, 0, rng) == 0.0
    assert RetryPolicy("f", max_attempts=3, backoff="fixed", base=0.3).delay(5, 0, rng) == 0.3


def test_full_jitter_stays_under_exponential_envelope():
    p = RetryPolicy("j", max_attempts=8, backoff="full_jitter", base=0.1, cap=1.0)
    rng = random.Random(1)
    for i in range(1, 8):
        for _ in range(200):
            assert 0 <= p.delay(i, 0, rng) <= min(1.0, 0.1 * 2 ** (i - 1))


def test_decorrelated_jitter_bounds():
    p = RetryPolicy("d", max_attempts=8, backoff="decorrelated_jitter", base=0.1, cap=2.0)
    rng = random.Random(2)
    prev = 0.0
    for i in range(1, 50):
        d = p.delay(i, prev, rng)
        assert 0.1 <= d <= min(2.0, max(0.1, (prev or 0.1) * 3))
        prev = d


def test_jitter_is_reproducible_with_seed():
    p = RetryPolicy("j", max_attempts=4, backoff="full_jitter")
    a = [p.delay(1, 0, random.Random(9)) for _ in range(3)]
    b = [p.delay(1, 0, random.Random(9)) for _ in range(3)]
    assert a == b


@pytest.mark.parametrize("kwargs", [
    {"backoff": "linear"}, {"max_attempts": 0}, {"deadline": 0}, {"budget_ratio": -1},
])
def test_invalid_policy(kwargs):
    with pytest.raises(ValueError):
        RetryPolicy("x", **kwargs)


def test_from_dict_rejects_unknown_fields():
    with pytest.raises(ValueError, match="unknown policy fields"):
        RetryPolicy.from_dict({"name": "x", "retries": 3})


def test_delay_requires_retry_number():
    with pytest.raises(ValueError):
        RetryPolicy("x").delay(0, 0, random.Random())


def test_budget_limits_retries_to_ratio():
    b = RetryBudget(ratio=0.2, max_tokens=10, initial=0)
    spent = 0
    for _ in range(100):
        b.on_first_attempt()
        spent += b.try_spend()
    assert spent == 20


def test_budget_caps_tokens():
    b = RetryBudget(ratio=1.0, max_tokens=3, initial=0)
    for _ in range(10):
        b.on_first_attempt()
    assert [b.try_spend() for _ in range(4)] == [True, True, True, False]
