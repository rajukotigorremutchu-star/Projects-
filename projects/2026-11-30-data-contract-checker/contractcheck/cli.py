"""CLI: python -m contractcheck CONTRACT.json DATA.csv [--out report.json]

Exit codes: 0 = passes, 1 = violations found, 2 = bad contract or unreadable input.
"""
from __future__ import annotations

import argparse
import json
import sys

from .core import ContractError, check_file, load_contract


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="contractcheck", description=__doc__.splitlines()[0])
    p.add_argument("contract")
    p.add_argument("csv")
    p.add_argument("--out", help="write the JSON report here (default: stdout)")
    a = p.parse_args(argv)
    try:
        contract = load_contract(a.contract)
        report = check_file(contract, a.csv)
    except (ContractError, OSError, json.JSONDecodeError, UnicodeDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    text = json.dumps(report.to_dict(), indent=2, default=str)
    if a.out:
        with open(a.out, "w") as f:
            f.write(text + "\n")
    else:
        print(text)
    summary = "PASS" if report.ok else (
        f"FAIL: {len(report.schema_errors)} schema error(s), "
        f"{sum(v.count for v in report.violations)} value violation(s)")
    print(f"{contract.name}: {report.rows} rows, {summary}", file=sys.stderr)
    return 0 if report.ok else 1
