"""Find orphan keys that *would* match after a normalization step.

A left-only key and a right-only key are a near miss when some normalization
maps both to the same value: '  42' vs '42', 'ABC' vs 'abc', '0042' vs '42',
'42.0' vs '42'. Each orphan is attributed to the first rule in RULES that
makes the pair equal, so the report says *why* the keys failed to match.
Rules are cumulative: 'case' also strips whitespace, and so on down the list.
"""

from __future__ import annotations

import re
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
    """Pair each orphan key with a key on the other side that it equals after normalization.

    Left-only keys are compared with *all* right keys (a mis-formatted '0023'
    should be reported even though a clean '23' already matches elsewhere), and
    right-only keys with all left keys. A pair is reported once.
    """
    left = analysis.left.counts
    right = analysis.right.counts
    found = []
    seen: set = set()

    def scan(orphans, others, orphan_is_left):
        done: set = set()
        for name, rule in RULES:
            index: dict = {}
            for k in sorted(others):
                index.setdefault(_apply(rule, k), k)
            for ok in orphans:
                if ok in done:
                    continue
                target = index.get(_apply(rule, ok))
                if target is None:
                    continue
                done.add(ok)
                lk, rk = (ok, target) if orphan_is_left else (target, ok)
                if (lk, rk) not in seen:
                    seen.add((lk, rk))
                    found.append(NearMiss(name, lk, rk, left[lk], right[rk]))

    scan(sorted(k for k in left if k not in right), right.keys(), True)
    scan(sorted(k for k in right if k not in left), left.keys(), False)
    found.sort(key=lambda m: (-(m.left_rows + m.right_rows), m.left_key, m.right_key))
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
