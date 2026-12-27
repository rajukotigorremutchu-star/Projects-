"""Join cardinality, predicted row counts, orphans and skew from two key profiles.

All numbers are exact: they are computed from the full key counts of both
sides, not from a sample. For a key k with l(k) rows on the left and r(k)
rows on the right, an inner equi-join emits l(k) * r(k) rows for k.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from joinaudit.keys import KeyColumn


@dataclass
class HotKey:
    key: tuple
    left_rows: int
    right_rows: int

    @property
    def output_rows(self) -> int:
        return self.left_rows * self.right_rows


@dataclass
class JoinAnalysis:
    left: KeyColumn
    right: KeyColumn
    matched_keys: int
    left_only_keys: int
    right_only_keys: int
    left_matched_rows: int
    right_matched_rows: int
    inner_rows: int
    hot_keys: list = field(default_factory=list)

    # --- predicted output sizes (SQL semantics, null keys never match) ---
    @property
    def left_unmatched_rows(self) -> int:
        return self.left.rows - self.left_matched_rows

    @property
    def right_unmatched_rows(self) -> int:
        return self.right.rows - self.right_matched_rows

    @property
    def left_join_rows(self) -> int:
        return self.inner_rows + self.left_unmatched_rows

    @property
    def right_join_rows(self) -> int:
        return self.inner_rows + self.right_unmatched_rows

    @property
    def full_join_rows(self) -> int:
        return self.inner_rows + self.left_unmatched_rows + self.right_unmatched_rows

    # --- ratios ---
    @property
    def left_match_rate(self) -> float:
        return self.left_matched_rows / self.left.rows if self.left.rows else 0.0

    @property
    def right_match_rate(self) -> float:
        return self.right_matched_rows / self.right.rows if self.right.rows else 0.0

    @property
    def fanout(self) -> float:
        """Left-join output rows per left input row (1.0 means no row explosion)."""
        return self.left_join_rows / self.left.rows if self.left.rows else 0.0

    @property
    def top_key_share(self) -> float:
        """Share of inner-join output produced by the single biggest key."""
        if not self.inner_rows or not self.hot_keys:
            return 0.0
        return self.hot_keys[0].output_rows / self.inner_rows

    @property
    def cardinality(self) -> str:
        """Observed relationship over *matched* keys: 1:1, 1:N, N:1, M:N or none."""
        if not self.matched_keys:
            return "none"
        left_many = any(
            self.left.counts[k] > 1 for k in self.left.counts if k in self.right.counts
        )
        right_many = any(
            self.right.counts[k] > 1 for k in self.right.counts if k in self.left.counts
        )
        return {
            (False, False): "1:1",
            (False, True): "1:N",
            (True, False): "N:1",
            (True, True): "M:N",
        }[(left_many, right_many)]


def analyze(left: KeyColumn, right: KeyColumn, top: int = 5) -> JoinAnalysis:
    if len(left.columns) != len(right.columns):
        raise ValueError(
            f"key arity differs: left {left.columns} vs right {right.columns}"
        )
    matched = left.counts.keys() & right.counts.keys()
    hot = sorted(
        (HotKey(k, left.counts[k], right.counts[k]) for k in matched),
        key=lambda h: (-h.output_rows, h.key),
    )
    return JoinAnalysis(
        left=left,
        right=right,
        matched_keys=len(matched),
        left_only_keys=len(left.counts.keys() - matched),
        right_only_keys=len(right.counts.keys() - matched),
        left_matched_rows=sum(left.counts[k] for k in matched),
        right_matched_rows=sum(right.counts[k] for k in matched),
        inner_rows=sum(h.output_rows for h in hot),
        hot_keys=hot[:top],
    )
