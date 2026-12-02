"""Compute the run times of a :class:`CronSpec`.

The search skips whole months, days and hours that cannot match instead of
stepping minute by minute, so finding the next run of a yearly job costs a
few hundred comparisons rather than half a million.
"""

from __future__ import annotations

import calendar
from datetime import datetime, timedelta
from typing import Iterator

from cronspec.parser import CronSpec, parse

# Every day-of-month / month combination repeats within 28 years (leap
# cycle and weekday cycle), so a spec with no run in that span never runs.
SEARCH_LIMIT_YEARS = 28


class NeverRuns(ValueError):
    """Raised when a spec has no run time (for example ``0 0 30 2 *``)."""


def _cron_weekday(year: int, month: int, day: int) -> int:
    # Python: Monday = 0; cron: Sunday = 0.
    return (calendar.weekday(year, month, day) + 1) % 7


def _first_at_or_after(values, current: int):
    for value in sorted(values):
        if value >= current:
            return value
    return None


def next_run(spec: CronSpec | str, after: datetime) -> datetime:
    """Return the first run strictly after ``after`` (seconds are ignored)."""
    if isinstance(spec, str):
        spec = parse(spec)
    t = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
    limit_year = t.year + SEARCH_LIMIT_YEARS
    while t.year <= limit_year:
        if t.month not in spec.months:
            month = _first_at_or_after(spec.months, t.month)
            if month is None:
                t = datetime(t.year + 1, 1, 1)
            else:
                t = datetime(t.year, month, 1)
            continue
        days_in_month = calendar.monthrange(t.year, t.month)[1]
        if not spec.day_matches(t.day, _cron_weekday(t.year, t.month, t.day)):
            if t.day == days_in_month:
                t = _start_of_next_month(t)
            else:
                t = datetime(t.year, t.month, t.day) + timedelta(days=1)
            continue
        if t.hour not in spec.hours:
            hour = _first_at_or_after(spec.hours, t.hour)
            if hour is None:
                t = datetime(t.year, t.month, t.day) + timedelta(days=1)
            else:
                t = t.replace(hour=hour, minute=0)
            continue
        minute = _first_at_or_after(spec.minutes, t.minute)
        if minute is None:
            t = t.replace(minute=0) + timedelta(hours=1)
            continue
        return t.replace(minute=minute)
    raise NeverRuns(f"{spec.expression!r} has no run within {SEARCH_LIMIT_YEARS} years")


def _start_of_next_month(t: datetime) -> datetime:
    if t.month == 12:
        return datetime(t.year + 1, 1, 1)
    return datetime(t.year, t.month + 1, 1)


def iter_runs(spec: CronSpec | str, after: datetime) -> Iterator[datetime]:
    """Yield run times after ``after`` forever (or raise :class:`NeverRuns`)."""
    if isinstance(spec, str):
        spec = parse(spec)
    current = after
    while True:
        current = next_run(spec, current)
        yield current


def next_runs(spec: CronSpec | str, after: datetime, count: int) -> list[datetime]:
    """Return the next ``count`` run times after ``after``."""
    runs: list[datetime] = []
    if count <= 0:
        return runs
    for run in iter_runs(spec, after):
        runs.append(run)
        if len(runs) == count:
            break
    return runs


def runs_between(spec: CronSpec | str, start: datetime, end: datetime) -> list[datetime]:
    """Return every run in the half-open window ``(start, end]``."""
    runs = []
    try:
        for run in iter_runs(spec, start):
            if run > end:
                break
            runs.append(run)
    except NeverRuns:
        pass
    return runs
