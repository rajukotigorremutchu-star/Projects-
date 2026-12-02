"""Parse five-field cron expressions into explicit sets of allowed values.

Supported syntax (Vixie cron style):
    minute hour day-of-month month day-of-week
    *            any value
    5            a single value
    1-5          an inclusive range
    */15, 1-30/5 a step over the full range or over a range
    1,15,30      a list of any of the above
    JAN-DEC, SUN-SAT   case-insensitive names for month and day-of-week
    @hourly @daily @midnight @weekly @monthly @yearly @annually   macros

Day-of-week accepts 0-7 where both 0 and 7 mean Sunday.
"""

from __future__ import annotations

from dataclasses import dataclass, field

MONTH_NAMES = {
    name: i
    for i, name in enumerate(
        ["JAN", "FEB", "MAR", "APR", "MAY", "JUN",
         "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"],
        start=1,
    )
}
DOW_NAMES = {name: i for i, name in enumerate(["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"])}

MACROS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}


class CronParseError(ValueError):
    """Raised when an expression is not valid cron syntax."""


@dataclass(frozen=True)
class FieldSpec:
    name: str
    low: int
    high: int
    names: dict = field(default_factory=dict)


FIELDS = (
    FieldSpec("minute", 0, 59),
    FieldSpec("hour", 0, 23),
    FieldSpec("day-of-month", 1, 31),
    FieldSpec("month", 1, 12, MONTH_NAMES),
    FieldSpec("day-of-week", 0, 7, DOW_NAMES),
)


@dataclass(frozen=True)
class CronSpec:
    """A parsed cron expression.

    ``dom_restricted`` / ``dow_restricted`` record whether the field did
    not start with ``*``. Classic cron matches a day when EITHER the
    day-of-month OR the day-of-week matches if both are restricted, and
    when the restricted one matches if only one is.
    """

    expression: str
    minutes: frozenset
    hours: frozenset
    days: frozenset
    months: frozenset
    weekdays: frozenset  # 0 = Sunday ... 6 = Saturday
    dom_restricted: bool
    dow_restricted: bool

    def day_matches(self, day: int, cron_weekday: int) -> bool:
        dom_ok = day in self.days
        dow_ok = cron_weekday in self.weekdays
        if self.dom_restricted and self.dow_restricted:
            return dom_ok or dow_ok
        if self.dom_restricted:
            return dom_ok
        if self.dow_restricted:
            return dow_ok
        return True


def _to_int(token: str, spec: FieldSpec) -> int:
    upper = token.upper()
    if upper in spec.names:
        return spec.names[upper]
    if not token.isdigit():
        raise CronParseError(f"{spec.name}: {token!r} is not a number or known name")
    value = int(token)
    if not spec.low <= value <= spec.high:
        raise CronParseError(f"{spec.name}: {value} outside {spec.low}-{spec.high}")
    return value


def parse_field(text: str, spec: FieldSpec) -> frozenset:
    """Expand one cron field into the set of values it allows."""
    if not text:
        raise CronParseError(f"{spec.name}: empty field")
    values: set[int] = set()
    for part in text.split(","):
        if not part:
            raise CronParseError(f"{spec.name}: empty list item in {text!r}")
        base, _, step_text = part.partition("/")
        step = 1
        if _:
            if not step_text.isdigit() or int(step_text) == 0:
                raise CronParseError(f"{spec.name}: invalid step {step_text!r}")
            step = int(step_text)
        if base == "*":
            start, end = spec.low, spec.high
        elif "-" in base:
            lo_text, hi_text = base.split("-", 1)
            start, end = _to_int(lo_text, spec), _to_int(hi_text, spec)
            if start > end:
                raise CronParseError(f"{spec.name}: range {base!r} runs backwards")
        else:
            start = _to_int(base, spec)
            # "5/10" means "from 5 to the end, every 10" as in Vixie cron.
            end = spec.high if _ else start
        values.update(range(start, end + 1, step))
    return frozenset(values)


def parse(expression: str) -> CronSpec:
    """Parse a cron expression or macro into a :class:`CronSpec`."""
    original = expression.strip()
    text = MACROS.get(original.lower(), original)
    if text.startswith("@"):
        raise CronParseError(f"unknown macro {original!r}")
    parts = text.split()
    if len(parts) != 5:
        raise CronParseError(f"expected 5 fields, got {len(parts)} in {original!r}")
    minutes, hours, days, months, weekdays = (
        parse_field(part, spec) for part, spec in zip(parts, FIELDS)
    )
    # Fold Sunday-as-7 onto 0.
    weekdays = frozenset(0 if d == 7 else d for d in weekdays)
    return CronSpec(
        expression=original,
        minutes=minutes,
        hours=hours,
        days=days,
        months=months,
        weekdays=weekdays,
        # Vixie cron treats any field starting with "*" (including "*/2")
        # as unrestricted for the day-of-month / day-of-week OR rule.
        dom_restricted=not parts[2].startswith("*"),
        dow_restricted=not parts[4].startswith("*"),
    )
