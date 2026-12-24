"""python -m upliftkit evaluate --train TRAIN.csv --test TEST.csv

Fits each requested uplift model on the training log, scores the test log
and prints a comparison plus the decile table of the best model (by
normalized Qini). Exit codes: 0 ok, 1 the best model is below --min-qini,
2 bad input.
"""

from __future__ import annotations

import argparse
import json
import sys

from upliftkit.data import DataError, load_csv, summarize
from upliftkit.metrics import evaluate
from upliftkit.models import MODELS, make_model


def _pct(v):
    return "   n/a" if v is None else f"{100 * v:5.1f}%"


def build_report(train, test, model_names, bins, epochs):
    report = {"train": summarize(train), "test": summarize(test), "models": {}}
    for name in model_names:
        model = make_model(name, epochs=epochs).fit(train)
        scores = model.predict_uplift(test.X)
        report["models"][name] = evaluate(scores, test.t, test.y, bins=bins)
    best = max(report["models"], key=lambda m: report["models"][m]["normalized_qini"])
    report["best_model"] = best
    return report


def render(report) -> str:
    s = report["test"]
    lines = [
        f"test log: {s['rows']} rows, {s['treated']} treated / {s['control']} control, "
        f"conversion {_pct(s['rate_treated'])} vs {_pct(s['rate_control'])}, "
        f"average effect {100 * s['ate']:+.2f} pts",
        "",
        f"{'model':<16}{'qini':>9}{'norm qini':>11}{'auuc':>9}   incremental conv. at top 10/20/30/50%",
    ]
    for name, m in report["models"].items():
        gains = " / ".join(f"{p['incremental_top']:.1f}" for p in m["policy"])
        lines.append(f"{name:<16}{m['qini_coefficient']:9.2f}{m['normalized_qini']:11.3f}{m['auuc']:9.2f}   {gains}")
    best = report["best_model"]
    m = report["models"][best]
    lines += [
        "",
        f"treating everyone: {m['policy'][0]['incremental_all']:.1f} incremental conversions (test log scale)",
        "",
        f"deciles for {best} (bin 1 = highest predicted uplift):",
        f"{'bin':>4}{'n':>6}{'treat':>7}{'ctrl':>6}{'rate T':>9}{'rate C':>9}{'observed':>10}{'predicted':>11}",
    ]
    for b in m["bins"]:
        obs = "      n/a" if b["observed_uplift"] is None else f"{100 * b['observed_uplift']:+8.1f}p"
        lines.append(
            f"{b['index']:>4}{b['n']:>6}{b['treated']:>7}{b['control']:>6}"
            f"{_pct(b['rate_treated']):>9}{_pct(b['rate_control']):>9}{obs:>10}"
            f"{100 * b['mean_predicted']:+10.1f}p"
        )
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="upliftkit", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    ev = sub.add_parser("evaluate", help="fit uplift models and evaluate them on a test log")
    ev.add_argument("--train", required=True)
    ev.add_argument("--test", required=True)
    ev.add_argument("--models", default=",".join(MODELS), help="comma-separated: " + ", ".join(MODELS))
    ev.add_argument("--treatment-col", default="treatment")
    ev.add_argument("--outcome-col", default="outcome")
    ev.add_argument("--id-col", default="customer_id")
    ev.add_argument("--bins", type=int, default=10)
    ev.add_argument("--epochs", type=int, default=300)
    ev.add_argument("--min-qini", type=float, default=None,
                    help="fail (exit 1) if the best normalized Qini is below this")
    ev.add_argument("--json", dest="json_path", help="also write the full report as JSON")
    args = parser.parse_args(argv)

    names = [m.strip() for m in args.models.split(",") if m.strip()]
    unknown = [m for m in names if m not in MODELS]
    if unknown or not names:
        print(f"error: unknown models {unknown}; choose from {sorted(MODELS)}", file=sys.stderr)
        return 2
    try:
        kw = dict(treatment_col=args.treatment_col, outcome_col=args.outcome_col, id_col=args.id_col)
        train = load_csv(args.train, **kw)
        test = load_csv(args.test, features=train.feature_names, **kw)
    except (DataError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    report = build_report(train, test, names, args.bins, args.epochs)
    print(render(report))
    if args.json_path:
        with open(args.json_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
    if args.min_qini is not None:
        best = report["models"][report["best_model"]]["normalized_qini"]
        if best < args.min_qini:
            print(f"\nFAIL: best normalized Qini {best:.3f} < {args.min_qini}", file=sys.stderr)
            return 1
        print(f"\nOK: best normalized Qini {best:.3f} >= {args.min_qini}")
    return 0
