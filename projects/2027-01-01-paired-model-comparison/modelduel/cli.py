"""python -m modelduel compare --data FILE --a COL --b COL [options]

Exit codes: 0 gate passed (or no gate), 1 gate failed, 2 bad input.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict

from modelduel.compare import METRICS, Comparison, compare, gate
from modelduel.data import DataError, load_paired


def render(result: Comparison, name_a: str, name_b: str, gate_line: str | None) -> str:
    pct = round(result.confidence * 100)
    lines = [
        f"A = {name_a} (current), B = {name_b} (candidate)",
        f"{result.rows} rows, {result.positives} positive, threshold {result.threshold:g}, "
        f"{pct}% intervals",
        "",
        f"{'metric':<10}{'A':>9}{'B':>9}{'B better by':>13}{'low':>10}{'high':>10}  method",
    ]
    for m in METRICS:
        iv = result.intervals[m]
        mark = "  <- primary" if m == result.primary else ""
        lines.append(f"{m:<10}{iv.value_a:>9.4f}{iv.value_b:>9.4f}{iv.improvement:>+13.4f}"
                     f"{iv.low:>+10.4f}{iv.high:>+10.4f}  {iv.method}{mark}")
    mc, dl = result.mcnemar, result.delong
    lines += [
        "",
        f"McNemar at threshold {result.threshold:g}: A right/B wrong {mc.a_only}, "
        f"B right/A wrong {mc.b_only}, both right {mc.both_right}, both wrong {mc.both_wrong}",
        f"  exact p {mc.p_exact:.4f}, mid-p {mc.p_mid:.4f}",
        f"DeLong AUC: diff {dl.diff:+.4f}, se {dl.se:.4f}, z {dl.z:.2f}, p {dl.p:.4f}, "
        f"correlation of the AUC estimates {dl.correlation:.2f}",
        "",
        f"verdict on {result.primary}: {result.verdict}"
        + (f"; non-inferior at margin {result.margin:g}: {'yes' if result.noninferior else 'no'}"
           if result.margin else ""),
    ]
    lines += [f"note: {n}" for n in result.notes]
    if gate_line:
        lines.append(gate_line)
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="modelduel",
                                     description="Paired comparison of two classifiers on the same rows.")
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("compare", help="compare score columns A and B")
    c.add_argument("--data", required=True, help="CSV with a label and two score columns")
    c.add_argument("--label", default="label")
    c.add_argument("--a", required=True, help="score column of the current model")
    c.add_argument("--b", required=True, help="score column of the candidate model")
    c.add_argument("--threshold", type=float, default=0.5)
    c.add_argument("--primary", choices=METRICS, default="auc")
    c.add_argument("--margin", type=float, default=0.0,
                   help="non-inferiority margin on the primary metric")
    c.add_argument("--require", choices=("none", "noninferior", "superior"), default="none")
    c.add_argument("--confidence", type=float, default=0.95)
    c.add_argument("--reps", type=int, default=1000, help="bootstrap resamples")
    c.add_argument("--seed", type=int, default=0)
    c.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.reps < 100:
            raise ValueError("--reps must be at least 100")
        data = load_paired(args.data, args.label, args.a, args.b)
        result = compare(data, args.threshold, args.primary, args.margin,
                         args.confidence, args.reps, args.seed)
    except (DataError, ValueError) as exc:
        print(f"modelduel: {exc}", file=sys.stderr)
        return 2
    passed, reason = gate(result, args.require)
    if args.json:
        doc = asdict(result)
        doc["gate"] = {"require": args.require, "passed": passed, "reason": reason}
        print(json.dumps(doc, indent=2))
    else:
        line = None if args.require == "none" else f"gate {args.require}: {'PASS' if passed else 'FAIL'} ({reason})"
        print(render(result, data.name_a, data.name_b, line))
    return 0 if passed else 1
