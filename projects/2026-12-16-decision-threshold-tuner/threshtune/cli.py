"""Command line interface.

    python -m threshtune VALIDATION.csv [--objective cost|fbeta|precision|fpr] [options]

Exit codes: 0 a threshold was selected, 1 no threshold satisfies the
constraint, 2 bad input or arguments.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from typing import Optional

from threshtune.curve import sweep
from threshtune.select import OBJECTIVES, CostMatrix, make_selector
from threshtune.stability import bootstrap, evaluate, group_report


def load_csv(path: str, score_col: str, label_col: str,
             group_col: Optional[str] = None) -> tuple[list, list, Optional[list]]:
    scores: list[float] = []
    labels: list[int] = []
    groups: Optional[list[str]] = [] if group_col else None
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        needed = [score_col, label_col] + ([group_col] if group_col else [])
        missing = [c for c in needed if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path}: missing column(s) {', '.join(missing)}")
        for line, row in enumerate(reader, start=2):
            try:
                scores.append(float(row[score_col]))
            except ValueError:
                raise ValueError(f"{path}:{line}: score {row[score_col]!r} is not a number") from None
            if row[label_col] not in ("0", "1"):
                raise ValueError(f"{path}:{line}: label must be 0 or 1, got {row[label_col]!r}")
            labels.append(int(row[label_col]))
            if groups is not None:
                groups.append(row[group_col])
    return scores, labels, groups


def _fmt(x) -> str:
    if x is None:
        return "-"
    if isinstance(x, float) and math.isinf(x):
        return "inf"
    return f"{x:.4f}"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="threshtune", description=__doc__.splitlines()[0])
    p.add_argument("validation", help="CSV with a score and a 0/1 label per row")
    p.add_argument("--objective", choices=OBJECTIVES, default="cost")
    p.add_argument("--fp-cost", type=float, default=1.0, help="cost of a false positive")
    p.add_argument("--fn-cost", type=float, default=1.0, help="cost of a false negative")
    p.add_argument("--beta", type=float, default=1.0, help="F-beta weight on recall")
    p.add_argument("--min-precision", type=float, default=0.9)
    p.add_argument("--max-fpr", type=float, default=0.05)
    p.add_argument("--score-col", default="score")
    p.add_argument("--label-col", default="label")
    p.add_argument("--group-col", help="report metrics per value of this column")
    p.add_argument("--eval", dest="eval_path", help="held-out CSV to apply the threshold to")
    p.add_argument("--bootstrap", type=int, default=0, metavar="N", help="bootstrap resamples (0 = off)")
    p.add_argument("--confidence", type=float, default=0.9)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--json", action="store_true", help="print one JSON object")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        scores, labels, groups = load_csv(args.validation, args.score_col, args.label_col, args.group_col)
        selector = make_selector(args.objective, fp_cost=args.fp_cost, fn_cost=args.fn_cost,
                                 beta=args.beta, min_precision=args.min_precision, max_fpr=args.max_fpr)
        selection = selector(sweep(scores, labels))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    out: dict = {"rows": len(scores), "positives": sum(labels), "objective": args.objective}
    if args.objective == "cost":
        out["bayes_threshold_if_calibrated"] = CostMatrix(fp=args.fp_cost, fn=args.fn_cost).bayes_threshold()
    out["selection"] = selection.as_dict() if selection else None

    if selection is not None:
        t = selection.threshold
        if args.bootstrap:
            out["bootstrap"] = bootstrap(scores, labels, selector, args.bootstrap,
                                         args.confidence, args.seed).as_dict()
        if groups is not None:
            out["groups"] = {g: p.as_dict() for g, p in group_report(scores, labels, groups, t).items()}
        if args.eval_path:
            try:
                es, el, _ = load_csv(args.eval_path, args.score_col, args.label_col)
                out["eval"] = evaluate(es, el, t).as_dict()
            except (OSError, ValueError) as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2

    if args.json:
        print(json.dumps(out, indent=2, default=lambda v: str(v)))
    else:
        _print_text(out)
    return 0 if selection is not None else 1


def _print_text(out: dict) -> None:
    print(f"rows={out['rows']}  positives={out['positives']}  objective={out['objective']}")
    sel = out["selection"]
    if sel is None:
        print("no threshold satisfies the constraint")
        return
    print(f"threshold={_fmt(sel['threshold'])}  value={sel['value']}  "
          f"precision={_fmt(sel['precision'])}  recall={_fmt(sel['recall'])}  "
          f"fpr={_fmt(sel['fpr'])}  tp={sel['tp']} fp={sel['fp']} tn={sel['tn']} fn={sel['fn']}")
    if out.get("bayes_threshold_if_calibrated") is not None:
        print(f"bayes cut-off if scores were calibrated: {_fmt(out['bayes_threshold_if_calibrated'])}")
    if "bootstrap" in out:
        b = out["bootstrap"]
        lo, hi = b["threshold_interval"]
        print(f"bootstrap n={b['resamples']}  threshold interval=[{_fmt(lo)}, {_fmt(hi)}]  "
              f"median={_fmt(b['threshold_median'])}  infeasible={b['infeasible']}")
    for g, p in out.get("groups", {}).items():
        print(f"  {g:<12} tp={p['tp']:<4} fp={p['fp']:<4} precision={_fmt(p['precision'])}  "
              f"recall={_fmt(p['recall'])}  fpr={_fmt(p['fpr'])}")
    if "eval" in out:
        e = out["eval"]
        print(f"eval: precision={_fmt(e['precision'])}  recall={_fmt(e['recall'])}  fpr={_fmt(e['fpr'])}  "
              f"tp={e['tp']} fp={e['fp']} tn={e['tn']} fn={e['fn']}")
