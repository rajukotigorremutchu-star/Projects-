"""Lint a crontab: invalid lines, schedules that never run, risky patterns,
and minutes where too many jobs start at once."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

from cronspec.parser import MACROS, CronParseError, CronSpec, parse
from cronspec.schedule import NeverRuns, next_run, runs_between


@dataclass(frozen=True)
class Job:
    line_no: int
    schedule: str
    command: str
    spec: CronSpec


@dataclass(frozen=True)
class Finding:
    severity: str  # "error", "warning" or "info"
    line_no: int | None
    code: str
    message: str


@dataclass
class LintReport:
    jobs: list[Job] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    peak_minutes: list[tuple[datetime, int]] = field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return any(f.severity == "error" for f in self.findings)

    def to_dict(self) -> dict:
        return {
            "jobs": len(self.jobs),
            "findings": [asdict(f) for f in self.findings],
            "peak_minutes": [
                {"minute": minute.isoformat(), "jobs": n} for minute, n in self.peak_minutes
            ],
        }


def split_line(line: str) -> tuple[str, str]:
    """Split a crontab line into (schedule, command)."""
    parts = line.split()
    if parts and parts[0].lower() in MACROS:
        return parts[0], " ".join(parts[1:])
    return " ".join(parts[:5]), " ".join(parts[5:])


def read_crontab(text: str, report: LintReport) -> None:
    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # Environment assignments such as MAILTO=ops are not jobs.
        first = line.split()[0]
        if "=" in first and not first.startswith("@"):
            continue
        schedule, command = split_line(line)
        try:
            spec = parse(schedule)
        except CronParseError as exc:
            report.findings.append(Finding("error", line_no, "parse-error", str(exc)))
            continue
        if not command:
            report.findings.append(
                Finding("error", line_no, "missing-command", "schedule has no command")
            )
            continue
        report.jobs.append(Job(line_no, schedule, command, spec))


def check_jobs(report: LintReport, now: datetime) -> None:
    seen: dict[tuple, int] = {}
    for job in report.jobs:
        spec = job.spec
        try:
            next_run(spec, now)
        except NeverRuns:
            report.findings.append(
                Finding("error", job.line_no, "never-runs",
                        f"{job.schedule!r} can never match a real date")
            )
        if len(spec.minutes) == 60 and len(spec.hours) == 24:
            report.findings.append(
                Finding("warning", job.line_no, "every-minute",
                        "runs every minute; confirm the job finishes in under 60s")
            )
        if spec.dom_restricted and spec.dow_restricted:
            report.findings.append(
                Finding("info", job.line_no, "dom-or-dow",
                        "day-of-month and day-of-week are both set, so cron runs "
                        "when EITHER matches, not both")
            )
        key = (spec.minutes, spec.hours, spec.days, spec.months, spec.weekdays,
               spec.dom_restricted, spec.dow_restricted, job.command)
        if key in seen:
            report.findings.append(
                Finding("warning", job.line_no, "duplicate",
                        f"same schedule and command as line {seen[key]}")
            )
        else:
            seen[key] = job.line_no


def check_collisions(report: LintReport, start: datetime, hours: int,
                     max_concurrent: int, top: int = 5) -> None:
    """Count job starts per minute over ``(start, start + hours]``."""
    end = start + timedelta(hours=hours)
    starts: Counter = Counter()
    for job in report.jobs:
        for run in runs_between(job.spec, start, end):
            starts[run] += 1
    busy = [(minute, n) for minute, n in starts.items() if n > max_concurrent]
    busy.sort(key=lambda item: (-item[1], item[0]))
    report.peak_minutes = busy[:top]
    if busy:
        worst_minute, worst = busy[0]
        report.findings.append(
            Finding("warning", None, "start-collision",
                    f"{len(busy)} minute(s) in the next {hours}h start more than "
                    f"{max_concurrent} jobs; worst is {worst} at "
                    f"{worst_minute:%Y-%m-%d %H:%M}")
        )


def lint(text: str, now: datetime, hours: int = 24, max_concurrent: int = 3) -> LintReport:
    report = LintReport()
    read_crontab(text, report)
    check_jobs(report, now)
    check_collisions(report, now, hours, max_concurrent)
    report.findings.sort(
        key=lambda f: ({"error": 0, "warning": 1, "info": 2}[f.severity],
                       f.line_no if f.line_no is not None else 0)
    )
    return report
