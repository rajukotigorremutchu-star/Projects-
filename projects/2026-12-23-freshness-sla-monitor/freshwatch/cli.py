"""Command line entry point.

    python -m freshwatch check --catalog C.json --loads L.csv [--as-of T]
                               [--json] [--fail-on error|warn]

Exit codes: 0 nothing at or above --fail-on, 1 findings at or above it,
2 the inputs could not be read.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

from freshwatch.catalog import CatalogError, load_catalog, parse_time
from freshwatch.checks import check_all, read_loads
from freshwatch.report import build_report, render_text
from freshwatch.rootcause import attribute


def run(catalog_path: str, loads_path: str, as_of: datetime) -> dict:
    catalog = load_catalog(catalog_path)
    log = read_loads(loads_path, catalog)
    results = check_all(catalog, log, as_of)
    return build_report(as_of, results, attribute(catalog, results), log.problems)


def _breaches(report: dict, fail_on: str) -> bool:
    bad = {"failing", "blocked"} | ({"warn"} if fail_on == "warn" else set())
    return any(t["status"] in bad for t in report["tables"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="freshwatch", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    chk = sub.add_parser("check", help="check every table in the catalog")
    chk.add_argument("--catalog", required=True)
    chk.add_argument("--loads", required=True)
    chk.add_argument("--as-of", help="ISO timestamp (UTC if no offset); default now")
    chk.add_argument("--json", action="store_true", help="print the JSON report")
    chk.add_argument("--fail-on", choices=["error", "warn"], default="error")
    args = parser.parse_args(argv)

    try:
        as_of = parse_time(args.as_of) if args.as_of else datetime.now(timezone.utc)
        report = run(args.catalog, args.loads, as_of)
    except (CatalogError, ValueError, OSError) as exc:
        print(f"freshwatch: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2) if args.json else render_text(report))
    return 1 if _breaches(report, args.fail_on) else 0
