import pytest

from retrysim.breaker import CLOSED, HALF_OPEN, OPEN, BreakerConfig, CircuitBreaker


def make(**kw):
    cfg = dict(window=10, min_calls=5, failure_threshold=0.5, open_seconds=2.0, half_open_probes=2)
    cfg.update(kw)
    return CircuitBreaker(BreakerConfig(**cfg))


def test_stays_closed_below_min_calls():
    b = make()
    for t in range(4):
        b.record(t, False)
    assert b.state == CLOSED


def test_trips_at_threshold_and_rejects_while_open():
    b = make()
    for t, ok in enumerate([True, False, True, False, False]):
        b.record(t, ok)
    assert b.state == OPEN
    assert not b.allow(5.0)
    assert not b.allow(5.9)


def test_half_open_limits_probes_and_closes_on_success():
    b = make()
    for t in range(5):
        b.record(t, False)
    assert b.allow(6.5)  # 2.5 s after trip at t=4
    assert b.state == HALF_OPEN
    assert b.allow(6.6)
    assert not b.allow(6.7)  # only two probes
    b.record(6.8, True)
    assert b.state == HALF_OPEN
    b.record(6.9, True)
    assert b.state == CLOSED
    assert b.failure_rate() == 0.0


def test_failed_probe_reopens_and_restarts_timer():
    b = make()
    for t in range(5):
        b.record(t, False)
    assert b.allow(7.0)
    b.record(7.1, False)
    assert b.state == OPEN
    assert not b.allow(8.0)
    assert b.allow(9.2)


def test_transitions_are_logged():
    b = make(half_open_probes=1)
    for t in range(5):
        b.record(t, False)
    b.allow(10)
    b.record(10.1, True)
    assert [(old, new) for _, old, new in b.transitions] == [
        (CLOSED, OPEN), (OPEN, HALF_OPEN), (HALF_OPEN, CLOSED)]


def test_late_results_while_open_are_ignored():
    b = make()
    for t in range(5):
        b.record(t, False)
    b.record(4.5, True)
    assert b.state == OPEN


@pytest.mark.parametrize("kw", [
    {"failure_threshold": 0}, {"min_calls": 20}, {"half_open_probes": 0}, {"open_seconds": 0},
])
def test_invalid_config(kw):
    with pytest.raises(ValueError):
        make(**kw)
