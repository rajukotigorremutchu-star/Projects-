# cronspec — cron expression parser, next-run planner and crontab linter

## Problem

Cron schedules are short strings that are easy to get subtly wrong: `0 0 30 2 *`
silently never runs, `0 8 1-7 * MON` runs on the first seven days **and** on every
Monday (not "the first Monday"), and a crontab that grows over time ends up starting
nine jobs in the same minute at midnight. `cronspec` answers three questions without
needing a running cron daemon:

1. What exactly does this expression mean?
2. When will it run next?
3. What is wrong with this crontab?

## Architecture

```
cronspec/
  parser.py    expression -> CronSpec (explicit sets of minutes/hours/days/months/weekdays)
  schedule.py  CronSpec + datetime -> next run(s), runs in a window
  lint.py      crontab text -> jobs + findings + busiest start minutes
  cli.py       `next` and `lint` subcommands (python -m cronspec ...)
data/
  crontab.txt         sample crontab with deliberate problems
  expected_lint.json  golden JSON report for the sample (used by a test)
```

- **Parser.** Each field is expanded into a `frozenset` of allowed values. Supports
  `*`, single values, ranges, steps (`*/15`, `1-30/5`, `5/20`), lists, month and
  weekday names (case-insensitive), weekday `7` as Sunday, and the macros `@hourly`,
  `@daily`/`@midnight`, `@weekly`, `@monthly`, `@yearly`/`@annually`.
- **Scheduler.** `next_run` starts one minute after the given time and skips whole
  months, days and hours that cannot match before choosing a minute. It applies the
  classic Vixie cron day rule: if both day-of-month and day-of-week are restricted, a
  day matches when **either** matches. A spec with no run within 28 years (the period
  after which the calendar and weekday pattern repeats) raises `NeverRuns`.
- **Linter.** Reports `parse-error`, `missing-command`, `never-runs`, `every-minute`,
  `dom-or-dow` (the OR rule above), `duplicate` (same schedule and command), and
  `start-collision` (minutes in a look-ahead window where more than
  `--max-concurrent` jobs start), with the busiest minutes listed.

## Setup

```bash
cd projects/2026-12-02-cron-schedule-planner
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # only pytest; the package itself is stdlib-only
```

## Usage

```bash
# Upcoming runs of one expression
python -m cronspec next "*/15 9-17 * * MON-FRI" --after 2026-12-04T17:40 -n 3
# 2026-12-04 17:45 Fri
# 2026-12-07 09:00 Mon
# 2026-12-07 09:15 Mon

# Lint a crontab (exit code 1 when there are errors)
python -m cronspec lint data/crontab.txt --now 2026-12-02T00:00 --hours 24
# 13 job(s), 6 finding(s)
#   ERROR   line 24  never-runs: '0 3 30 2 *' can never match a real date
#   ERROR   line 25  parse-error: hour: 25 outside 0-23
#   WARNING crontab  start-collision: 51 minute(s) in the next 24h start more than 3 jobs; worst is 9 at 2026-12-03 00:00
#   ...

# Machine-readable report
python -m cronspec lint data/crontab.txt --now 2026-12-02T00:00 --json

# Tests
python -m pytest -q     # 59 passed
```

From Python:

```python
from datetime import datetime
from cronspec.schedule import next_runs
next_runs("0 12 13 * FRI", datetime(2026, 12, 2), 3)
# Fridays OR the 13th: Dec 4, Dec 11, Dec 13 at 12:00
```

## Design decisions

- **Sets, not a regex or bit tricks.** Expanding fields to sets keeps matching code
  obvious and makes the parsed result easy to inspect and test.
- **Skip-ahead search with a brute-force oracle.** The fast search is verified in
  tests against a minute-by-minute reference across awkward cases (leap days, month
  ends, year rollover, the OR rule), so the optimisation is checked, not assumed.
- **Vixie semantics for `*/n` in day fields.** A day field that starts with `*`
  (including `*/2`) counts as unrestricted for the OR rule, matching Vixie cron.
- **Half-open windows.** `runs_between(start, end)` returns runs in `(start, end]`,
  consistent with `next_run` being strictly after its input, so consecutive windows
  never double-count a run.
- **Golden report test.** The sample crontab's JSON report is committed and compared
  in a test, so any behaviour change in the linter is visible in review.

## Limitations

- **No time zones or DST.** All times are naive datetimes in one implied zone. Real
  cron daemons skip or repeat runs around DST changes; this tool does not model that.
- Only the five-field format: no seconds field, no year field, and no Quartz-style
  `L`, `W`, `#` or `?` operators.
- Environment lines (`NAME=value`) are skipped, not validated. Per-user crontab
  formats with a user column (`/etc/crontab`) are not supported; the user name would
  be read as part of the command.
- The collision check counts job **starts** only. It does not know how long jobs run,
  so overlapping long-running jobs that start in different minutes are not reported.
- The `every-minute` warning only fires for literal every-minute schedules; a
  `*/2 * * * *` job that takes three minutes is not flagged.
- Performance was not benchmarked beyond the test suite (59 tests run in about one
  second on the build machine).
