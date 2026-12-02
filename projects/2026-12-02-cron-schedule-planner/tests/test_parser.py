import pytest

from cronspec.parser import CronParseError, parse


def test_star_expands_to_full_ranges():
    spec = parse("* * * * *")
    assert spec.minutes == frozenset(range(60))
    assert spec.hours == frozenset(range(24))
    assert spec.days == frozenset(range(1, 32))
    assert spec.months == frozenset(range(1, 13))
    assert spec.weekdays == frozenset(range(7))
    assert not spec.dom_restricted and not spec.dow_restricted


def test_ranges_steps_lists_and_names():
    spec = parse("*/15 9-17/4 1,15 JAN-mar mon-FRI")
    assert spec.minutes == {0, 15, 30, 45}
    assert spec.hours == {9, 13, 17}
    assert spec.days == {1, 15}
    assert spec.months == {1, 2, 3}
    assert spec.weekdays == {1, 2, 3, 4, 5}


def test_single_value_with_step_runs_to_end_of_range():
    assert parse("5/20 * * * *").minutes == {5, 25, 45}


def test_sunday_seven_folds_to_zero():
    assert parse("0 0 * * 7").weekdays == {0}
    assert parse("0 0 * * 5-7").weekdays == {0, 5, 6}


@pytest.mark.parametrize("macro, equivalent", [
    ("@daily", "0 0 * * *"),
    ("@HOURLY", "0 * * * *"),
    ("@weekly", "0 0 * * 0"),
    ("@yearly", "0 0 1 1 *"),
])
def test_macros(macro, equivalent):
    a, b = parse(macro), parse(equivalent)
    assert (a.minutes, a.hours, a.days, a.months, a.weekdays) == (
        b.minutes, b.hours, b.days, b.months, b.weekdays)


def test_star_step_in_day_fields_is_not_restricted():
    spec = parse("0 0 */2 * 1")
    assert not spec.dom_restricted
    assert spec.dow_restricted


@pytest.mark.parametrize("bad", [
    "* * * *",            # too few fields
    "* * * * * *",        # too many fields
    "60 * * * *",         # minute out of range
    "* 24 * * *",         # hour out of range
    "* * 0 * *",          # day 0
    "* * * 13 *",         # month 13
    "* * * * 8",          # weekday 8
    "*/0 * * * *",        # zero step
    "10-5 * * * *",       # backwards range
    "1,,2 * * * *",       # empty list item
    "* * * FOO *",        # unknown name
    "@fortnightly",       # unknown macro
])
def test_invalid_expressions_raise(bad):
    with pytest.raises(CronParseError):
        parse(bad)
