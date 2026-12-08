"""Per-query ranking metrics and run-level aggregation.

Conventions (stated because evaluation tools differ on them):

* A document is *relevant* when its grade is >= ``rel_threshold`` (default 1).
  Binary metrics (P@k, R@k, AP, RR) use that cut; nDCG uses the raw grades.
* nDCG gain is exponential, ``2**grade - 1``, discounted by ``log2(rank + 1)``.
  The ideal ranking is built from *all* judged documents for the query, not only
  those the system retrieved.
* P@k divides by ``k`` even when fewer than ``k`` documents were returned.
* Unjudged documents count as non-relevant.
* Queries with no relevant documents are skipped (every metric would be 0/0) and
  listed in the result so the caller can see them.
* Queries that are judged but missing from the run score 0 on every metric, so a
  system cannot improve its mean by staying silent on hard queries.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from rankeval.io import Qrels, Run


def precision_at_k(ranking: list[str], relevant: set[str], k: int) -> float:
    if k <= 0:
        raise ValueError("k must be positive")
    return sum(1 for doc in ranking[:k] if doc in relevant) / k


def recall_at_k(ranking: list[str], relevant: set[str], k: int) -> float:
    if k <= 0:
        raise ValueError("k must be positive")
    if not relevant:
        return 0.0
    return sum(1 for doc in ranking[:k] if doc in relevant) / len(relevant)


def average_precision(ranking: list[str], relevant: set[str]) -> float:
    """Mean of precision at each rank where a relevant doc appears, over all relevant docs."""
    if not relevant:
        return 0.0
    hits = 0
    total = 0.0
    for rank, doc in enumerate(ranking, start=1):
        if doc in relevant:
            hits += 1
            total += hits / rank
    return total / len(relevant)


def reciprocal_rank(ranking: list[str], relevant: set[str]) -> float:
    for rank, doc in enumerate(ranking, start=1):
        if doc in relevant:
            return 1.0 / rank
    return 0.0


def dcg_at_k(grades: list[int], k: int) -> float:
    return sum((2**g - 1) / math.log2(i + 2) for i, g in enumerate(grades[:k]))


def ndcg_at_k(ranking: list[str], judgments: dict[str, int], k: int) -> float:
    if k <= 0:
        raise ValueError("k must be positive")
    ideal = dcg_at_k(sorted(judgments.values(), reverse=True), k)
    if ideal == 0:
        return 0.0
    gained = [judgments.get(doc, 0) for doc in ranking]
    return dcg_at_k(gained, k) / ideal


def metric_names(ks: tuple[int, ...]) -> list[str]:
    names = ["map", "mrr"]
    for k in ks:
        names += [f"p@{k}", f"recall@{k}", f"ndcg@{k}"]
    return names


def evaluate_query(
    ranking: list[str], judgments: dict[str, int], ks: tuple[int, ...] = (5, 10), rel_threshold: int = 1
) -> dict[str, float]:
    relevant = {doc for doc, grade in judgments.items() if grade >= rel_threshold}
    scores = {"map": average_precision(ranking, relevant), "mrr": reciprocal_rank(ranking, relevant)}
    for k in ks:
        scores[f"p@{k}"] = precision_at_k(ranking, relevant, k)
        scores[f"recall@{k}"] = recall_at_k(ranking, relevant, k)
        scores[f"ndcg@{k}"] = ndcg_at_k(ranking, judgments, k)
    return scores


@dataclass
class RunResult:
    per_query: dict[str, dict[str, float]]
    means: dict[str, float]
    skipped_no_relevant: list[str] = field(default_factory=list)
    missing_from_run: list[str] = field(default_factory=list)
    unjudged_queries: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "queries_evaluated": len(self.per_query),
            "means": self.means,
            "per_query": self.per_query,
            "skipped_no_relevant": self.skipped_no_relevant,
            "missing_from_run": self.missing_from_run,
            "unjudged_queries": self.unjudged_queries,
        }


def evaluate_run(qrels: Qrels, run: Run, ks: tuple[int, ...] = (5, 10), rel_threshold: int = 1) -> RunResult:
    """Score every judged query that has at least one relevant document."""
    per_query: dict[str, dict[str, float]] = {}
    skipped, missing = [], []
    for qid in sorted(qrels):
        judgments = qrels[qid]
        if not any(grade >= rel_threshold for grade in judgments.values()):
            skipped.append(qid)
            continue
        if qid not in run:
            missing.append(qid)
        per_query[qid] = evaluate_query(run.get(qid, []), judgments, ks, rel_threshold)
    names = metric_names(ks)
    n = len(per_query)
    means = {name: (sum(s[name] for s in per_query.values()) / n if n else 0.0) for name in names}
    unjudged = sorted(set(run) - set(qrels))
    return RunResult(per_query, means, skipped, missing, unjudged)
