"""JSON and text rendering of a join audit."""

from __future__ import annotations

from joinaudit.analyze import JoinAnalysis
from joinaudit.nearmiss import summarize


def _side(s) -> dict:
    return {
        "name": s.name,
        "columns": list(s.columns),
        "rows": s.rows,
        "null_key_rows": s.null_key_rows,
        "distinct_keys": s.distinct,
        "duplicate_keys": s.duplicate_keys,
        "max_rows_per_key": s.max_multiplicity,
        "unique": s.is_unique,
    }


def to_dict(a: JoinAnalysis, near_misses: list, violations: list) -> dict:
    return {
        "left": _side(a.left),
        "right": _side(a.right),
        "cardinality": a.cardinality,
        "keys": {
            "matched": a.matched_keys,
            "left_only": a.left_only_keys,
            "right_only": a.right_only_keys,
        },
        "predicted_rows": {
            "inner": a.inner_rows,
            "left": a.left_join_rows,
            "right": a.right_join_rows,
            "full": a.full_join_rows,
        },
        "left_match_rate": round(a.left_match_rate, 6),
        "right_match_rate": round(a.right_match_rate, 6),
        "fanout": round(a.fanout, 6),
        "top_key_share": round(a.top_key_share, 6),
        "hot_keys": [
            {"key": list(h.key), "left_rows": h.left_rows,
             "right_rows": h.right_rows, "output_rows": h.output_rows}
            for h in a.hot_keys
        ],
        "near_misses": [
            {"rule": m.rule, "left_key": list(m.left_key), "right_key": list(m.right_key),
             "left_rows": m.left_rows, "right_rows": m.right_rows}
            for m in near_misses
        ],
        "near_miss_summary": summarize(near_misses),
        "violations": [{"check": v.check, "message": v.message} for v in violations],
        "ok": not violations,
    }


def _fmt_key(key) -> str:
    return "|".join(repr(p) for p in key)


def render_text(a: JoinAnalysis, near_misses: list, violations: list) -> str:
    lines = [
        f"joinaudit: {a.left.name} [{', '.join(a.left.columns)}] "
        f"x {a.right.name} [{', '.join(a.right.columns)}]",
        f"cardinality {a.cardinality}; matched keys {a.matched_keys}, "
        f"left-only {a.left_only_keys}, right-only {a.right_only_keys}",
        "",
        f"{'side':<6} {'rows':>7} {'null key':>9} {'distinct':>9} {'dup keys':>9} {'max/key':>8}",
    ]
    for label, s in (("left", a.left), ("right", a.right)):
        lines.append(
            f"{label:<6} {s.rows:>7} {s.null_key_rows:>9} {s.distinct:>9} "
            f"{s.duplicate_keys:>9} {s.max_multiplicity:>8}"
        )
    lines += [
        "",
        f"predicted rows: inner {a.inner_rows}, left {a.left_join_rows}, "
        f"right {a.right_join_rows}, full {a.full_join_rows}",
        f"match rate: left {a.left_match_rate:.1%}, right {a.right_match_rate:.1%}; "
        f"fan-out {a.fanout:.3f}",
    ]
    if a.hot_keys:
        lines.append("hot keys (inner-join rows):")
        for h in a.hot_keys:
            lines.append(
                f"  {_fmt_key(h.key):<24} {h.left_rows} x {h.right_rows} = {h.output_rows}"
            )
    if near_misses:
        lines.append("near misses (orphans that match after normalization):")
        for m in near_misses:
            lines.append(
                f"  {m.rule:<15} {_fmt_key(m.left_key)} ~ {_fmt_key(m.right_key)}"
                f"  ({m.left_rows} left, {m.right_rows} right rows)"
            )
    lines.append("")
    if violations:
        lines.append(f"FAIL: {len(violations)} expectation(s) violated")
        lines += [f"  [{v.check}] {v.message}" for v in violations]
    else:
        lines.append("OK: all expectations met")
    return "\n".join(lines)
