from datetime import datetime, timedelta

import pytest

from cronspec.parser import parse
from cronspec.schedule import NeverRuns, next_run, next_runs, runs_between


def brute_force_next(spec, after):
    """Reference implementation: step one minute at a time."""
    t = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
    for _ in range(60 * 24 * 800):
        cron_dow = (t.weekday() + 1) % 7
        if (t.minute in spec.minutes and t.hour in spec.hours
                and t.month in spec.months and spec.day_matches(t.day, cron_dow)):
            return t
        t += timedelta(minutes=1)
    raise AssertionError("no run found")


@pytest.mark.parametrize("expression", [
    "*/15 9-17 * * MON-FRI",
    "0 0 29 2 *",
    "0 12 13 * FRI",
    "30 6 1 * *",
    "0 8 1-7 * MON",
    "5/20 23 31 * *",
    "0 0 */2 * 1",
    "@weekly",
])
@pytest.mark.parametrize("after", [
    datetime(2026, 12, 2, 0, 0),
    datetime(2026, 12, 31, 23, 59, 30),
    datetime(2027, 2, 28, 12, 0),
])
def test_matches_minute_by_minute_reference(expression, after):
    spec = parse(expression)
    assert next_run(spec, after) == brute_force_next(spec, after)


def test_next_run_is_strictly_after_and_ignores_seconds():
    assert next_run("0 9 * * *", datetime(2026, 12, 2, 9, 0, 0)) == datetime(2026, 12, 3, 9, 0)
    assert next_run("* * * * *", datetime(2026, 12, 2, 9, 0, 59)) == datetime(2026, 12, 2, 9, 1)


def test_business_hours_roll_over_the_weekend():
    runs = next_runs("*/15 9-17 * * MON-FRI", datetime(2026, 12, 4, 17, 40), 3)
    assert runs == [
        datetime(2026, 12, 4, 17, 45),  # Friday
        datetime(2026, 12, 7, 9, 0),    # Monday
        datetime(2026, 12, 7, 9, 15),
    ]


def test_leap_day_jumps_to_next_leap_year():
    assert next_run("0 0 29 2 *", datetime(2026, 12, 2)) == datetime(2028, 2, 29)


def test_dom_or_dow_semantics():
    # Fridays OR the 13th of the month.
    runs = next_runs("0 12 13 * FRI", datetime(2026, 12, 2), 3)
    assert runs == [datetime(2026, 12, 4, 12), datetime(2026, 12, 11, 12),
                    datetime(2026, 12, 13, 12)]


def test_impossible_date_never_runs():
    with pytest.raises(NeverRuns):
        next_run("0 0 30 2 *", datetime(2026, 1, 1))
    assert runs_between("0 0 31 4 *", datetime(2026, 1, 1), datetime(2027, 1, 1)) == []


def test_runs_between_is_half_open():
    start = datetime(2026, 12, 2, 0, 0)
    runs = runs_between("0 * * * *", start, start + timedelta(hours=3))
    assert runs == [start + timedelta(hours=h) for h in (1, 2, 3)]


def test_next_runs_zero_count():
    assert next_runs("0 0 30 2 *", datetime(2026, 1, 1), 0) == []
