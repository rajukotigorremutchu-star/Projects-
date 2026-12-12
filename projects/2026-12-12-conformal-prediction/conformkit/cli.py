"""Command-line interface: calibrate on one split of a CSV, evaluate on another.

    python -m conformkit regress  data/regression.csv --alpha 0.1 --group-col segment
    python -m conformkit classify data/classification.csv --alpha 0.1 --method aps

Regression CSVs need columns for the target, the point prediction and (for the
``normalized`` method) a per-row sigma. Classification CSVs need one probability
column per class, named ``<prefix><label>`` (default prefix ``p_``), and a label
column. A split column selects calibration and evaluation rows.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from typing import Dict, List, Optional, Sequence

from conformkit.conformal import CLASSIFIERS, REGRESSORS, min_calibration_size
from conformkit.diagnostics import summarize_intervals, summarize_sets


def read_rows(path: str) -> List[Dict[str, str]]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _split(rows, split_col: str, name: str) -> List[Dict[str, str]]:
    if rows and split_col not in rows[0]:
        raise SystemExit(f"error: split column {split_col!r} not found")
    picked = [r for r in rows if r[split_col] == name]
    if not picked:
        raise SystemExit(f"error: no rows with {split_col} == {name!r}")
    return picked


def _floats(rows, col: str) -> List[float]:
    try:
        return [float(r[col]) for r in rows]
    except KeyError:
        raise SystemExit(f"error: column {col!r} not found")
    except ValueError as exc:
        raise SystemExit(f"error: non-numeric value in column {col!r}: {exc}")


def _groups(rows, col: Optional[str]) -> Optional[List[str]]:
    if col is None:
        return None
    if col not in rows[0]:
        raise SystemExit(f"error: group column {col!r} not found")
    return [r[col] for r in rows]


def _warn_small(n: int, alpha: float) -> None:
    need = min_calibration_size(alpha)
    if n < need:
        print(f"warning: {n} calibration rows < {need} needed for a finite quantile "
              f"at alpha={alpha}; predictions will be unbounded", file=sys.stderr)


def run_regress(args) -> Dict[str, object]:
    rows = read_rows(args.csv)
    cal = _split(rows, args.split_col, args.calib_split)
    ev = _split(rows, args.split_col, args.eval_split)
    out: Dict[str, object] = {"alpha": args.alpha, "n_calibration": len(cal), "methods": {}}
    _warn_small(len(cal), args.alpha)
    for name in args.methods:
        model = REGRESSORS[name](args.alpha)
        if name == "normalized":
            model.fit(_floats(cal, args.y_col), _floats(cal, args.pred_col), _floats(cal, args.sigma_col))
            intervals = model.predict(_floats(ev, args.pred_col), _floats(ev, args.sigma_col))
        else:
            model.fit(_floats(cal, args.y_col), _floats(cal, args.pred_col))
            intervals = model.predict(_floats(ev, args.pred_col))
        summary = summarize_intervals(_floats(ev, args.y_col), intervals, args.alpha,
                                      _groups(ev, args.group_col))
        summary["qhat"] = round(model.qhat, 6)
        out["methods"][name] = summary
    return out


def _prob_columns(rows, prefix: str) -> Dict[str, str]:
    cols = {c[len(prefix):]: c for c in rows[0] if c.startswith(prefix)}
    if len(cols) < 2:
        raise SystemExit(f"error: need at least two probability columns with prefix {prefix!r}")
    return cols


def _probs(rows, cols: Dict[str, str]) -> List[Dict[str, float]]:
    out = []
    for i, r in enumerate(rows):
        p = {label: float(r[c]) for label, c in cols.items()}
        if abs(sum(p.values()) - 1.0) > 1e-3:
            raise SystemExit(f"error: probabilities in row {i + 1} of split sum to {sum(p.values()):.4f}")
        out.append(p)
    return out


def run_classify(args) -> Dict[str, object]:
    rows = read_rows(args.csv)
    cal = _split(rows, args.split_col, args.calib_split)
    ev = _split(rows, args.split_col, args.eval_split)
    cols = _prob_columns(rows, args.prob_prefix)
    cal_p, ev_p = _probs(cal, cols), _probs(ev, cols)
    cal_y = [r[args.label_col] for r in cal]
    ev_y = [r[args.label_col] for r in ev]
    _warn_small(len(cal), args.alpha)
    out: Dict[str, object] = {"alpha": args.alpha, "n_calibration": len(cal),
                              "classes": sorted(cols), "methods": {}}
    for name in args.methods:
        model = CLASSIFIERS[name](args.alpha).fit(cal_p, cal_y)
        sets = model.predict(ev_p)
        summary = summarize_sets(ev_y, sets, args.alpha, _groups(ev, args.group_col))
        summary["qhat"] = round(model.qhat, 6)
        out["methods"][name] = summary
    return out


def format_table(result: Dict[str, object]) -> str:
    lines = [f"alpha={result['alpha']}  calibration rows={result['n_calibration']}"]
    for name, s in result["methods"].items():
        size_key = "mean_width" if "mean_width" in s else "mean_set_size"
        lines.append(f"{name:<15} coverage={s['coverage']:.4f} (target {s['target']})  "
                     f"{size_key}={s[size_key]}  qhat={s['qhat']}")
        for g in s.get("groups", []):
            lines.append(f"  {g['group']:<14} n={g['n']:<4} coverage={g['coverage']:.4f}  "
                         f"mean_size={g['mean_size']:<8} {g['status']}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="conformkit", description="Split conformal prediction diagnostics.")
    sub = p.add_subparsers(dest="command", required=True)

    def common(sp):
        sp.add_argument("csv")
        sp.add_argument("--alpha", type=float, default=0.1)
        sp.add_argument("--split-col", default="split")
        sp.add_argument("--calib-split", default="calib")
        sp.add_argument("--eval-split", default="test")
        sp.add_argument("--group-col", default=None)
        sp.add_argument("--json", action="store_true", help="print JSON instead of a table")

    r = sub.add_parser("regress", help="conformal intervals for a regression model")
    common(r)
    r.add_argument("--y-col", default="y")
    r.add_argument("--pred-col", default="pred")
    r.add_argument("--sigma-col", default="sigma")
    r.add_argument("--methods", nargs="+", choices=sorted(REGRESSORS), default=sorted(REGRESSORS))

    c = sub.add_parser("classify", help="conformal prediction sets for a classifier")
    common(c)
    c.add_argument("--label-col", default="label")
    c.add_argument("--prob-prefix", default="p_")
    c.add_argument("--methods", nargs="+", choices=sorted(CLASSIFIERS), default=sorted(CLASSIFIERS))
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if not 0 < args.alpha < 1:
        print("error: --alpha must be in (0, 1)", file=sys.stderr)
        return 2
    result = run_regress(args) if args.command == "regress" else run_classify(args)
    print(json.dumps(result, indent=2) if args.json else format_table(result))
    return 0
