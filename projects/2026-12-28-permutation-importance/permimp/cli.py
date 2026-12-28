"""Command line: python -m permimp run --train T.csv --test E.csv --label y

Fits the built-in logistic regression on the training file, scores the
evaluation file, and prints permutation importances for every column and
every correlated group.

Exit codes: 0 report produced (and gate passed), 1 ``--fail-on-dominant``
and a single column carries at least ``--max-share`` of the lift,
2 bad input or arguments.
"""

from __future__ import annotations

import argparse
import json
import sys

from permimp.data import DataError, check_same_features, load_csv
from permimp.importance import audit
from permimp.metrics import METRICS, get_metric
from permimp.model import LogisticRegression


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="permimp", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="fit, score and report permutation importance")
    r.add_argument("--train", required=True)
    r.add_argument("--test", required=True, help="held-out file the importances are measured on")
    r.add_argument("--label", required=True)
    r.add_argument("--metric", default="auc", choices=sorted(METRICS))
    r.add_argument("--repeats", type=int, default=30)
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--group-threshold", type=float, default=0.8,
                   help="|Pearson r| at which columns are grouped (on the test file)")
    r.add_argument("--no-auto-groups", action="store_true", help="do not detect correlated groups")
    r.add_argument("--group", action="append", default=[], metavar="A,B",
                   help="extra column group to permute jointly (repeatable)")
    r.add_argument("--drop", action="append", default=[], metavar="COL",
                   help="exclude a column from training and scoring (repeatable)")
    r.add_argument("--max-share", type=float, default=0.5,
                   help="flag a single column whose importance is this share of the lift")
    r.add_argument("--tolerance", type=float, default=0.001,
                   help="effects inside +/- this many metric units count as no effect")
    r.add_argument("--fail-on-dominant", action="store_true", help="exit 1 if any column is flagged dominant")
    r.add_argument("--json", action="store_true", help="print the report as JSON")
    return p


def _fmt_share(v: float | None) -> str:
    return "  n/a" if v is None else f"{v:5.0%}"


def render_text(report: dict, coefs: dict[str, float]) -> str:
    lines = [
        f"metric {report['metric']} on {report['rows']} rows, {report['repeats']} repeats, seed {report['seed']}",
        f"baseline {report['baseline']:.4f}  chance {report['chance']:.4f}  lift {report['lift']:.4f}",
        "correlated groups: " + (", ".join(report["groups"]) or "none"),
        "",
        f"{'feature':<34} {'coef':>7} {'mean':>8} {'p05':>8} {'p95':>8} {'share':>6}  verdict",
    ]
    for imp in report["importances"]:
        coef = f"{coefs[imp.name]:7.3f}" if imp.name in coefs else " " * 7
        flags = f" [{', '.join(imp.flags)}]" if imp.flags else ""
        lines.append(
            f"{imp.name:<34} {coef} {imp.mean:8.4f} {imp.low:8.4f} {imp.high:8.4f} "
            f"{_fmt_share(imp.share):>6}  {imp.verdict}{flags}"
        )
    if report["dominant"]:
        lines += ["", f"possible leakage: {', '.join(report['dominant'])} carries >= "
                      f"{report['max_share']:.0%} of the lift on its own; check when it is recorded"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if not 0 < args.max_share:
            raise ValueError("--max-share must be positive")
        if args.tolerance < 0:
            raise ValueError("--tolerance must not be negative")
        train = load_csv(args.train, args.label, args.drop)
        test = load_csv(args.test, args.label, args.drop)
        check_same_features(train, test)
        groups = [tuple(c.strip() for c in g.split(",") if c.strip()) for g in args.group]
        model = LogisticRegression().fit(train.X, train.y)
        report = audit(
            model.predict_proba, test, get_metric(args.metric),
            repeats=args.repeats, seed=args.seed,
            group_threshold=None if args.no_auto_groups else args.group_threshold,
            extra_groups=groups, max_share=args.max_share, tolerance=args.tolerance,
        )
    except (DataError, ValueError, OSError) as exc:
        print(f"permimp: {exc}", file=sys.stderr)
        return 2
    coefs = model.coefficients(train.features)
    if args.json:
        out = dict(report, importances=[i.to_dict() for i in report["importances"]], coefficients=coefs)
        print(json.dumps(out, indent=2))
    else:
        print(render_text(report, coefs))
    return 1 if args.fail_on_dominant and report["dominant"] else 0
