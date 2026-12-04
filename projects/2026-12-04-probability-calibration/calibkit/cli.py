"""Command line interface.

    python -m calibkit compare data/scores.csv --out out/
    python -m calibkit diagram data/scores.csv --split test

The input CSV needs a score column, a 0/1 label column and a split column
whose values say which rows are used to fit (``calib``) and which to evaluate
(``test``). Column names and split values are configurable.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from calibkit.calibrators import CALIBRATORS, make
from calibkit.metrics import reliability_bins, summarize


def load_csv(path, score_col="score", label_col="label", split_col="split"):
    """Return {split_value: (scores, labels)} from a CSV file."""
    splits: dict[str, tuple[list[float], list[int]]] = {}
    with open(path, newline="") as fh:
        reader = csv.DictReader(fh)
        missing = {score_col, label_col, split_col} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"missing columns: {sorted(missing)}")
        for line_no, row in enumerate(reader, start=2):
            try:
                score = float(row[score_col])
                label = int(row[label_col])
            except ValueError as exc:
                raise ValueError(f"line {line_no}: {exc}") from None
            scores, labels = splits.setdefault(row[split_col], ([], []))
            scores.append(score)
            labels.append(label)
    return splits


def compare(fit_scores, fit_labels, eval_scores, eval_labels, methods=None, n_bins=10):
    """Fit each calibrator on one split, score it on another. Returns rows sorted by ECE."""
    rows = []
    for name in methods or list(CALIBRATORS):
        cal = make(name).fit(fit_scores, fit_labels)
        probs = cal.predict(eval_scores)
        row = {"method": name, **summarize(probs, eval_labels, n_bins)}
        rows.append(row)
    rows.sort(key=lambda r: (r["ece"], r["brier"]))
    return rows


def ascii_diagram(probs, labels, n_bins=10, width=40) -> str:
    """Text reliability diagram: one row per bin, `#` = observed rate, `|` = confidence."""
    lines = [f"{'bin':>11}  {'n':>4}  {'conf':>5}  {'obs':>5}  {'gap':>6}"]
    for b in reliability_bins(probs, labels, n_bins):
        bar = [" "] * (width + 1)
        filled = round(b.frac_positive * width)
        for i in range(filled):
            bar[i] = "#"
        bar[round(b.mean_prob * width)] = "|"
        lines.append(
            f"[{b.lower:.2f},{b.upper:.2f})  {b.count:>4}  {b.mean_prob:5.3f}  "
            f"{b.frac_positive:5.3f}  {b.gap:+6.3f}  {''.join(bar)}"
        )
    return "\n".join(lines)


def format_table(rows) -> str:
    cols = ["method", "ece", "ece_quantile", "mce", "brier", "log_loss", "accuracy"]
    widths = {c: max(len(c), *(len(str(r[c])) for r in rows)) for c in cols}
    head = "  ".join(c.ljust(widths[c]) for c in cols)
    body = ["  ".join(str(r[c]).ljust(widths[c]) for c in cols) for r in rows]
    return "\n".join([head, "-" * len(head), *body])


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="calibkit", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("compare", "diagram"):
        s = sub.add_parser(name)
        s.add_argument("csv")
        s.add_argument("--score-col", default="score")
        s.add_argument("--label-col", default="label")
        s.add_argument("--split-col", default="split")
        s.add_argument("--bins", type=int, default=10)
    cmp_ = sub.choices["compare"]
    cmp_.add_argument("--fit-split", default="calib")
    cmp_.add_argument("--eval-split", default="test")
    cmp_.add_argument("--methods", nargs="+", choices=sorted(CALIBRATORS))
    cmp_.add_argument("--out", help="directory for report.json")
    dia = sub.choices["diagram"]
    dia.add_argument("--split", default="test")
    dia.add_argument("--method", default="uncalibrated", choices=sorted(CALIBRATORS))
    dia.add_argument("--fit-split", default="calib")
    return p


def main(argv=None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        splits = load_csv(args.csv, args.score_col, args.label_col, args.split_col)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.command == "compare":
        for s in (args.fit_split, args.eval_split):
            if s not in splits:
                print(f"error: split {s!r} not found (have {sorted(splits)})", file=sys.stderr)
                return 2
        rows = compare(*splits[args.fit_split], *splits[args.eval_split], args.methods, args.bins)
        print(format_table(rows))
        if args.out:
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            report = {
                "fit_split": args.fit_split,
                "eval_split": args.eval_split,
                "n_fit": len(splits[args.fit_split][0]),
                "bins": args.bins,
                "results": rows,
            }
            (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        return 0

    if args.split not in splits or args.fit_split not in splits:
        print(f"error: split not found (have {sorted(splits)})", file=sys.stderr)
        return 2
    cal = make(args.method).fit(*splits[args.fit_split])
    scores, labels = splits[args.split]
    print(f"{args.method} on {args.split}")
    print(ascii_diagram(cal.predict(scores), labels, args.bins))
    return 0
