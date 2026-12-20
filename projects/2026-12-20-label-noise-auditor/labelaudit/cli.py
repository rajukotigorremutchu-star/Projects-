"""Command-line interface: python -m labelaudit.

    python -m labelaudit audit data/tickets.csv --text-col text --label-col label
    python -m labelaudit audit data/tickets.csv --issues-csv review.csv --json audit.json
    python -m labelaudit audit data/tickets.csv --truth-col true_label   # measure detection

Exit codes: 0 ok, 1 estimated noise rate above --fail-above, 2 bad input.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from typing import Sequence

from labelaudit.confident import AuditResult, audit
from labelaudit.model import out_of_fold_proba


def load_rows(path: str, text_col: str, label_col: str, id_col: str | None,
              truth_col: str | None):
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        need = [c for c in (text_col, label_col, id_col, truth_col) if c]
        missing = [c for c in need if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path}: missing columns {missing}; found {reader.fieldnames}")
        ids, texts, labels, truth = [], [], [], []
        for n, rec in enumerate(reader, start=2):  # line 1 is the header
            label = (rec[label_col] or "").strip()
            if not label:
                raise ValueError(f"{path}:{n}: empty label")
            ids.append(rec[id_col] if id_col else str(n - 2))
            texts.append(rec[text_col] or "")
            labels.append(label)
            if truth_col:
                truth.append((rec[truth_col] or "").strip())
    return ids, texts, labels, (truth if truth_col else None)


def detection_metrics(result: AuditResult, labels: Sequence[str],
                      truth: Sequence[str]) -> dict:
    """Precision/recall of flagged rows against known true labels."""
    noisy = {i for i, (y, t) in enumerate(zip(labels, truth)) if y != t}
    flagged = {s.row for s in result.issues}
    hit = len(noisy & flagged)
    fixed = sum(1 for s in result.issues if s.row in noisy and s.suggested == truth[s.row])
    return {
        "actual_issues": len(noisy),
        "flagged": len(flagged),
        "true_positives": hit,
        "precision": hit / len(flagged) if flagged else None,
        "recall": hit / len(noisy) if noisy else None,
        "suggestion_accuracy": fixed / hit if hit else None,
    }


def to_dict(result: AuditResult, ids: Sequence[str], texts: Sequence[str]) -> dict:
    return {
        "rows": result.n,
        "classes": result.classes,
        "thresholds": result.thresholds,
        "confident_joint": result.confident_joint,
        "noise_rate": result.noise_rate,
        "estimated_issues": result.estimated_issues,
        "estimated_noise_rate": result.estimated_issues / result.n if result.n else 0.0,
        "issues": [
            {"id": ids[s.row], "given": s.given, "suggested": s.suggested,
             "self_confidence": round(s.self_confidence, 4),
             "suggested_confidence": round(s.suggested_confidence, 4),
             "text": texts[s.row]}
            for s in result.issues
        ],
    }


def render(report: dict, top: int) -> str:
    classes = report["classes"]
    w = max(len(c) for c in classes + ["given\\likely"]) + 2
    out = [f"rows: {report['rows']}   estimated label issues: {report['estimated_issues']} "
           f"({report['estimated_noise_rate']:.1%})", "", "confident joint (rows = given label):",
           "given\\likely".ljust(w) + "".join(c.rjust(w) for c in classes) + "noise".rjust(8)]
    for c, row in zip(classes, report["confident_joint"]):
        out.append(c.ljust(w) + "".join(str(v).rjust(w) for v in row)
                   + f"{report['noise_rate'][c]:.1%}".rjust(8))
    out += ["", f"top {min(top, len(report['issues']))} rows to review (lowest self-confidence first):"]
    for s in report["issues"][:top]:
        text = s["text"] if len(s["text"]) <= 60 else s["text"][:57] + "..."
        out.append(f"  {s['id']:>6}  {s['given']} -> {s['suggested']}  "
                   f"p(given)={s['self_confidence']:.3f}  p(suggested)={s['suggested_confidence']:.3f}  {text}")
    if "detection" in report:
        d = report["detection"]
        fmt = lambda v: "n/a" if v is None else f"{v:.2f}"  # noqa: E731
        out += ["", f"against truth column: {d['actual_issues']} real issues, {d['flagged']} flagged, "
                    f"precision {fmt(d['precision'])}, recall {fmt(d['recall'])}, "
                    f"suggested label correct {fmt(d['suggestion_accuracy'])}"]
    return "\n".join(out)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="labelaudit", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("audit", help="find likely mislabeled rows in a CSV")
    a.add_argument("csv")
    a.add_argument("--text-col", default="text")
    a.add_argument("--label-col", default="label")
    a.add_argument("--id-col", default=None)
    a.add_argument("--truth-col", default=None, help="known true labels, to measure detection")
    a.add_argument("--folds", type=int, default=5)
    a.add_argument("--seed", type=int, default=0)
    a.add_argument("--alpha", type=float, default=1.0, help="Naive Bayes smoothing")
    a.add_argument("--no-bigrams", action="store_true")
    a.add_argument("--top", type=int, default=15)
    a.add_argument("--json", dest="json_path", help="write the full report as JSON")
    a.add_argument("--issues-csv", help="write flagged rows as a review CSV")
    a.add_argument("--fail-above", type=float, default=None,
                   help="exit 1 if the estimated noise rate is above this fraction")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        ids, texts, labels, truth = load_rows(args.csv, args.text_col, args.label_col,
                                              args.id_col, args.truth_col)
        classes, probs = out_of_fold_proba(texts, labels, k=args.folds, seed=args.seed,
                                           alpha=args.alpha, bigrams=not args.no_bigrams)
    except (OSError, ValueError) as exc:
        print(f"labelaudit: {exc}", file=sys.stderr)
        return 2
    result = audit(labels, classes, probs)
    report = to_dict(result, ids, texts)
    if truth is not None:
        report["detection"] = detection_metrics(result, labels, truth)
    print(render(report, args.top))
    if args.json_path:
        with open(args.json_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
    if args.issues_csv:
        with open(args.issues_csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["id", "given", "suggested", "self_confidence",
                                               "suggested_confidence", "text"])
            w.writeheader()
            w.writerows(report["issues"])
    if args.fail_above is not None and report["estimated_noise_rate"] > args.fail_above:
        return 1
    return 0
