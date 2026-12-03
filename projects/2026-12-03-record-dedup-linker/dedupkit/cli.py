"""Command line: python -m dedupkit run INPUT.csv --out DIR [--truth-column COL]."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from dedupkit.matcher import Record, default_config, deduplicate
from dedupkit.report import evaluate, golden_records


def read_csv(path: Path) -> list[Record]:
    with path.open(newline="", encoding="utf-8") as fh:
        return [dict(row) for row in csv.DictReader(fh)]


def write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def run(args: argparse.Namespace) -> dict:
    records = read_csv(Path(args.input))
    if args.truth_column and records and args.truth_column not in records[0]:
        raise SystemExit(f"truth column {args.truth_column!r} not in input")
    config = default_config()
    config.match_threshold = args.match_threshold
    config.review_threshold = min(args.review_threshold, args.match_threshold)
    scoring_input = [
        {k: v for k, v in r.items() if k != args.truth_column} for r in records
    ]
    result = deduplicate(scoring_input, config)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    golden = golden_records(scoring_input, result)
    write_csv(out / "golden.csv", golden, list(golden[0].keys()) if golden else ["cluster_id"])
    membership = [
        {"id": rid, "cluster_id": g["cluster_id"]}
        for g in golden for rid in g["source_ids"].split(";")
    ]
    write_csv(out / "clusters.csv", membership, ["id", "cluster_id"])
    review_rows = [
        {"left": p.left, "right": p.right, "score": p.score,
         "field_scores": json.dumps(p.field_scores, sort_keys=True)}
        for p in result.reviews
    ]
    write_csv(out / "review.csv", review_rows, ["left", "right", "score", "field_scores"])

    summary: dict = {
        "records": len(records),
        "clusters": len(result.clusters),
        "duplicates_removed": len(records) - len(result.clusters),
        "candidate_pairs": result.candidate_pairs,
        "all_pairs": len(records) * (len(records) - 1) // 2,
        "matches": len(result.matches),
        "needs_review": len(result.reviews),
        "skipped_blocks": result.skipped_blocks,
    }
    if args.truth_column:
        summary["evaluation"] = evaluate(records, result, args.truth_column)
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dedupkit", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("run", help="deduplicate a CSV file")
    p.add_argument("input")
    p.add_argument("--out", required=True, help="output directory")
    p.add_argument("--truth-column", help="label column to evaluate against (excluded from matching)")
    p.add_argument("--match-threshold", type=float, default=0.85)
    p.add_argument("--review-threshold", type=float, default=0.70)
    args = parser.parse_args(argv)
    summary = run(args)
    json.dump(summary, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0
