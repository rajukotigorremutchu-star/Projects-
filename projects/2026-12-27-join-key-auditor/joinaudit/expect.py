"""Expectations a join must meet, checked against an analysis (CI gate).

Each check returns a Violation or None. The CLI exits 1 when any violation
is found, so a pipeline can refuse to run a join whose keys changed shape.
"""

from __future__ import annotations

from dataclasses import dataclass

from joinaudit.analyze import JoinAnalysis

CARDINALITIES = ("1:1", "1:N", "N:1", "M:N")


@dataclass
class Expectations:
    cardinality: str | None = None      # most permissive relationship allowed
    max_fanout: float | None = None     # left-join rows / left rows
    min_left_match: float | None = None  # share of left rows that find a match
    min_right_match: float | None = None
    max_null_key_rate: float | None = None  # per side
    max_top_key_share: float | None = None  # skew guard

    def __post_init__(self):
        if self.cardinality is not None and self.cardinality not in CARDINALITIES:
            raise ValueError(f"cardinality must be one of {CARDINALITIES}")


@dataclass
class Violation:
    check: str
    message: str


def _allowed(observed: str, expected: str) -> bool:
    """1:1 is allowed everywhere; 1:N only under 1:N or M:N; and so on."""
    if observed in ("none", "1:1") or expected == "M:N":
        return True
    return observed == expected


def check(analysis: JoinAnalysis, exp: Expectations) -> list:
    out = []
    a = analysis
    if exp.cardinality and not _allowed(a.cardinality, exp.cardinality):
        out.append(Violation(
            "cardinality",
            f"expected at most {exp.cardinality}, observed {a.cardinality} "
            f"(left max {a.left.max_multiplicity}/key, right max {a.right.max_multiplicity}/key)",
        ))
    if exp.max_fanout is not None and a.fanout > exp.max_fanout:
        out.append(Violation(
            "fanout",
            f"left join would emit {a.left_join_rows} rows from {a.left.rows} "
            f"(fan-out {a.fanout:.3f} > {exp.max_fanout:g})",
        ))
    if exp.min_left_match is not None and a.left_match_rate < exp.min_left_match:
        out.append(Violation(
            "left_match",
            f"{a.left_match_rate:.1%} of left rows match, below {exp.min_left_match:.1%}",
        ))
    if exp.min_right_match is not None and a.right_match_rate < exp.min_right_match:
        out.append(Violation(
            "right_match",
            f"{a.right_match_rate:.1%} of right rows match, below {exp.min_right_match:.1%}",
        ))
    if exp.max_null_key_rate is not None:
        for side in (a.left, a.right):
            rate = side.null_key_rows / side.rows if side.rows else 0.0
            if rate > exp.max_null_key_rate:
                out.append(Violation(
                    "null_keys",
                    f"{side.name}: {side.null_key_rows}/{side.rows} rows have a null key "
                    f"({rate:.1%} > {exp.max_null_key_rate:.1%})",
                ))
    if exp.max_top_key_share is not None and a.top_key_share > exp.max_top_key_share:
        hk = a.hot_keys[0]
        out.append(Violation(
            "skew",
            f"key {hk.key} produces {a.top_key_share:.1%} of inner-join rows "
            f"(> {exp.max_top_key_share:.1%})",
        ))
    return out
