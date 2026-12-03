"""Blocking, pairwise scoring and clustering of duplicate records."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations
from typing import Callable, Iterable

from dedupkit import normalize as norm
from dedupkit.similarity import MEASURES

Record = dict[str, str]


@dataclass(frozen=True)
class FieldRule:
    """How one column is compared: normalizer, similarity measure and weight."""

    column: str
    measure: str
    weight: float
    normalizer: Callable[[str | None], str] = norm.text

    def __post_init__(self) -> None:
        if self.measure not in MEASURES:
            raise ValueError(f"unknown measure {self.measure!r}; choose from {sorted(MEASURES)}")
        if self.weight <= 0:
            raise ValueError("weight must be positive")


@dataclass(frozen=True)
class BlockingKey:
    """A function that maps a record to a block label ('' means 'no block')."""

    name: str
    key: Callable[[Record], str]


@dataclass
class MatchConfig:
    rules: list[FieldRule]
    blocking: list[BlockingKey]
    match_threshold: float = 0.85
    review_threshold: float = 0.70
    max_block_size: int = 200
    id_column: str = "id"

    def __post_init__(self) -> None:
        if not 0 <= self.review_threshold <= self.match_threshold <= 1:
            raise ValueError("need 0 <= review_threshold <= match_threshold <= 1")


@dataclass(frozen=True)
class ScoredPair:
    left: str
    right: str
    score: float
    field_scores: dict[str, float]
    decision: str  # "match" | "review" | "non-match"


@dataclass
class MatchResult:
    pairs: list[ScoredPair]
    clusters: list[list[str]]
    candidate_pairs: int
    skipped_blocks: list[str] = field(default_factory=list)

    @property
    def matches(self) -> list[ScoredPair]:
        return [p for p in self.pairs if p.decision == "match"]

    @property
    def reviews(self) -> list[ScoredPair]:
        return [p for p in self.pairs if p.decision == "review"]


def candidate_pairs(
    records: list[Record], config: MatchConfig
) -> tuple[set[tuple[str, str]], list[str]]:
    """Union of within-block pairs across all blocking keys.

    Blocks larger than ``max_block_size`` are skipped (and reported) rather than
    expanded quadratically; a skipped block usually means a key is too coarse.
    """
    pairs: set[tuple[str, str]] = set()
    skipped: list[str] = []
    for blocking in config.blocking:
        blocks: dict[str, list[str]] = defaultdict(list)
        for rec in records:
            label = blocking.key(rec)
            if label:
                blocks[label].append(rec[config.id_column])
        for label, ids in sorted(blocks.items()):
            if len(ids) > config.max_block_size:
                skipped.append(f"{blocking.name}={label} ({len(ids)} records)")
                continue
            for a, b in combinations(sorted(set(ids)), 2):
                pairs.add((a, b))
    return pairs, skipped


def score_pair(left: Record, right: Record, rules: Iterable[FieldRule]) -> tuple[float, dict[str, float]]:
    """Weighted mean of per-field similarities.

    A field that is empty on either side is left out and the remaining weights
    are renormalised, so missing data neither rewards nor penalises a pair.
    """
    total_weight = 0.0
    weighted = 0.0
    per_field: dict[str, float] = {}
    for rule in rules:
        a = rule.normalizer(left.get(rule.column))
        b = rule.normalizer(right.get(rule.column))
        if not a or not b:
            continue
        sim = MEASURES[rule.measure](a, b)
        per_field[rule.column] = round(sim, 4)
        weighted += rule.weight * sim
        total_weight += rule.weight
    if total_weight == 0:
        return 0.0, per_field
    return weighted / total_weight, per_field


class UnionFind:
    def __init__(self, items: Iterable[str]) -> None:
        self.parent = {item: item for item in items}

    def find(self, item: str) -> str:
        root = item
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[item] != root:  # path compression
            self.parent[item], item = root, self.parent[item]
        return root

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            # Keep the lexicographically smallest id as root for stable output.
            if rb < ra:
                ra, rb = rb, ra
            self.parent[rb] = ra

    def groups(self) -> list[list[str]]:
        out: dict[str, list[str]] = defaultdict(list)
        for item in self.parent:
            out[self.find(item)].append(item)
        return sorted((sorted(g) for g in out.values()), key=lambda g: g[0])


def deduplicate(records: list[Record], config: MatchConfig) -> MatchResult:
    by_id = {rec[config.id_column]: rec for rec in records}
    if len(by_id) != len(records):
        raise ValueError(f"duplicate values in id column {config.id_column!r}")
    pairs, skipped = candidate_pairs(records, config)
    scored: list[ScoredPair] = []
    uf = UnionFind(by_id)
    for a, b in sorted(pairs):
        score, fields = score_pair(by_id[a], by_id[b], config.rules)
        if score >= config.match_threshold:
            decision = "match"
            uf.union(a, b)
        elif score >= config.review_threshold:
            decision = "review"
        else:
            decision = "non-match"
        scored.append(ScoredPair(a, b, round(score, 4), fields, decision))
    return MatchResult(scored, uf.groups(), len(pairs), skipped)


def default_config() -> MatchConfig:
    """Rules for person/customer records with the columns used in data/."""
    rules = [
        FieldRule("first_name", "jaro_winkler", 1.0, norm.given_name),
        FieldRule("last_name", "jaro_winkler", 2.0, norm.text),
        FieldRule("email", "exact", 3.0, norm.email),
        FieldRule("phone", "exact", 2.0, norm.phone),
        FieldRule("address", "token_jaccard", 1.5, norm.address),
        FieldRule("postcode", "exact", 1.0, norm.postcode),
    ]
    blocking = [
        BlockingKey("last3+postcode", lambda r: (
            f"{norm.text(r.get('last_name'))[:3]}|{norm.postcode(r.get('postcode'))}"
            if norm.text(r.get("last_name")) and norm.postcode(r.get("postcode")) else ""
        )),
        BlockingKey("email", lambda r: norm.email(r.get("email"))),
        BlockingKey("phone", lambda r: norm.phone(r.get("phone"))),
    ]
    return MatchConfig(rules=rules, blocking=blocking)
