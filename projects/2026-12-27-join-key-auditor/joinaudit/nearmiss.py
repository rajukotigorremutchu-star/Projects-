"""Find orphan keys that *would* match after a normalization step.

A left-only key and a right-only key are a near miss when some normalization
maps both to the same value: '  42' vs '42', 'ABC' vs 'abc', '0042' vs '42',
'42.0' vs '42'. Each near miss is attributed to the first rule in RULES that
makes the pair equal, so the report says *why* the keys failed to match.
Rules are cumulative: 'case' also strips whitespace, and so on down the list.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from joinaudit.analyze import JoinAnalysis

_NUMERIC = re.compile(r"^[+-]?\d+(\.\d*)?$")


def _strip(v: str) -> str:
    return v.strip()


def _case(v: str) -> str:
    return v.strip().casefold()


def _zeros(v: str) -> str:
    v = v.strip().casefold()
    if v.isdigit():
        return v.lstrip("0") or "0"
    return v


def _numeric(v: str) -> str:
    v = _zeros(v)
    if _NUMERIC.match(v) and "." in v:
        whole, frac = v.split(".", 1)
        if frac.strip("0") == "":
            return whole.lstrip("+").lstrip("0") or "0"
    return v


RULES = (
    ("whitespace", _strip),
    ("case", _case),
    ("leading_zeros", _zeros),
    ("numeric_format", _numeric),
)


@dataclass
class NearMiss:
    rule: str
    left_key: tuple
    right_key: tuple
    left_rows: int
    right_rows: int


def _apply(rule, key: tuple) -> tuple:
    return tuple(rule(part) for part in key)


def find_near_misses(analysis: JoinAnalysis, limit: int = 20) -> list:
    """Pair left-only keys with right-only keys that collide after normalization."""
    left = analysis.left.counts
    right = analysis.right.counts
    left_only = sorted(k for k in left if k not in right)
    right_only = [k for k in right if k not in left]
    claimed_left: set = set()
    claimed_right: set = set()
    found = []
    for name, rule in RULES:
        index = defaultdict(list)
        for k in right_only:
            if k not in claimed_right:
                index[_apply(rule, k)].append(k)
        for lk in left_only:
            if lk in claimed_left:
                continue
            candidates = sorted(rk for rk in index.get(_apply(rule, lk), []) if rk not in claimed_right)
            if not candidates:
                continue
            rk = candidates[0]
            claimed_left.add(lk)
            claimed_right.add(rk)
            found.append(NearMiss(name, lk, rk, left[lk], right[rk]))
    found.sort(key=lambda m: (-(m.left_rows + m.right_rows), m.left_key))
    return found[:limit]


def summarize(near_misses: list) -> dict:
    """Count near misses and the left rows they would recover, per rule."""
    out: dict = {}
    for m in near_misses:
        entry = out.setdefault(m.rule, {"pairs": 0, "left_rows": 0, "right_rows": 0})
        entry["pairs"] += 1
        entry["left_rows"] += m.left_rows
        entry["right_rows"] += m.right_rows
    return out
