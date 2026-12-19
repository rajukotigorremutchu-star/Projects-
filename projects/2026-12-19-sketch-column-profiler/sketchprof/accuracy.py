"""Exact column statistics, to measure how far the sketches are off on your data.

This keeps every value in memory, so it is meant for a sample or a single
partition, not for the data sets the sketches exist for.
"""

from __future__ import annotations

import bisect
import csv
from collections import Counter

from sketchprof.profile import NULL_TOKENS, TableProfile, parse_number


def exact_columns(paths: list[str], delimiter: str = ",") -> dict[str, dict]:
    stats: dict[str, dict] = {}
    for path in paths:
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter=delimiter):
                for name, raw in row.items():
                    if name is None:
                        continue
                    col = stats.setdefault(name, {"counts": Counter(), "numbers": []})
                    value = (raw or "").strip()
                    if value in NULL_TOKENS:
                        continue
                    col["counts"][value] += 1
                    x = parse_number(value)
                    if x is not None:
                        col["numbers"].append(x)
    for col in stats.values():
        col["numbers"].sort()
    return stats


def compare(table: TableProfile, exact: dict[str, dict], top: int = 5, qs=(0.5, 0.9, 0.99)) -> list[dict]:
    """Per column: distinct-count error, top-n recall and worst quantile rank error."""
    rows = []
    for name, col in table.columns.items():
        truth = exact.get(name, {"counts": Counter(), "numbers": []})
        true_distinct = len(truth["counts"])
        est = min(col.distinct.estimate(), col.non_null)
        rel = abs(est - true_distinct) / true_distinct if true_distinct else 0.0

        true_top = [v for v, _ in sorted(truth["counts"].items(), key=lambda x: (-x[1], x[0]))[:top]]
        # ties at the cut-off make the exact top-n ambiguous, so accept any value
        # whose true count reaches the n-th largest count
        cutoff = truth["counts"][true_top[-1]] if true_top else 0
        got = [v for v, _ in col.frequent.top(top)]
        hits = sum(1 for v in got if truth["counts"].get(v, 0) >= cutoff)
        recall = hits / len(true_top) if true_top else 1.0
        max_over = max((c - truth["counts"].get(v, 0) for v, c in col.frequent.top(top)), default=0)

        rank_err = None
        nums = truth["numbers"]
        if nums and col.numeric:
            rank_err = 0.0
            for q in qs:
                v = col.quantiles.quantile(q)
                lo = bisect.bisect_left(nums, v) / len(nums)
                hi = bisect.bisect_right(nums, v) / len(nums)
                # any rank within [lo, hi] is a correct answer for a repeated value
                err = 0.0 if lo <= q <= hi else min(abs(q - lo), abs(q - hi))
                rank_err = max(rank_err, err)
        rows.append({
            "column": name,
            "distinct_true": true_distinct,
            "distinct_estimate": round(est),
            "distinct_rel_error": round(rel, 4),
            "top_recall": round(recall, 4),
            "top_max_overcount": max_over,
            "quantile_max_rank_error": None if rank_err is None else round(rank_err, 4),
        })
    return rows
