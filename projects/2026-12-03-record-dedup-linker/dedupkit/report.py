"""Golden-record survivorship and evaluation against labelled data."""

from __future__ import annotations

from collections import Counter
from itertools import combinations

from dedupkit.matcher import MatchResult, Record


def golden_record(members: list[Record], columns: list[str], id_column: str = "id") -> Record:
    """Merge a cluster into one record, column by column.

    Survivorship rule: the most frequent non-empty value wins; ties go to the
    longer value (usually the more complete one), then to the value from the
    record with the smallest id so the result is deterministic.
    """
    ordered = sorted(members, key=lambda r: r[id_column])
    merged: Record = {}
    for col in columns:
        if col == id_column:
            continue
        values = [r.get(col, "").strip() for r in ordered]
        values = [v for v in values if v]
        if not values:
            merged[col] = ""
            continue
        counts = Counter(values)
        first_seen = {v: i for i, v in reversed(list(enumerate(values)))}
        merged[col] = max(counts, key=lambda v: (counts[v], len(v), -first_seen[v]))
    merged["source_ids"] = ";".join(r[id_column] for r in ordered)
    return merged


def golden_records(records: list[Record], result: MatchResult, id_column: str = "id") -> list[Record]:
    by_id = {r[id_column]: r for r in records}
    columns = list(records[0].keys()) if records else []
    out = []
    for n, cluster in enumerate(result.clusters, start=1):
        merged = golden_record([by_id[i] for i in cluster], columns, id_column)
        out.append({"cluster_id": f"C{n:04d}", **merged})
    return out


def _true_pairs(records: list[Record], truth_column: str, id_column: str) -> set[tuple[str, str]]:
    groups: dict[str, list[str]] = {}
    for r in records:
        groups.setdefault(r[truth_column], []).append(r[id_column])
    pairs: set[tuple[str, str]] = set()
    for ids in groups.values():
        pairs.update(combinations(sorted(ids), 2))
    return pairs


def _cluster_pairs(clusters: list[list[str]]) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for cluster in clusters:
        pairs.update(combinations(sorted(cluster), 2))
    return pairs


def evaluate(
    records: list[Record],
    result: MatchResult,
    truth_column: str,
    id_column: str = "id",
) -> dict[str, float | int]:
    """Pairwise precision/recall/F1 of the final clusters, plus blocking recall.

    Pairs are counted after clustering, so a transitive merge (A~B, B~C => A,C)
    is scored like any other predicted pair. Blocking recall is the share of
    true duplicate pairs that blocking ever put in front of the scorer; it is
    an upper bound on what the scorer could find.
    """
    truth = _true_pairs(records, truth_column, id_column)
    predicted = _cluster_pairs(result.clusters)
    candidates = {(p.left, p.right) for p in result.pairs}
    tp = len(truth & predicted)
    precision = tp / len(predicted) if predicted else 1.0
    recall = tp / len(truth) if truth else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "true_pairs": len(truth),
        "predicted_pairs": len(predicted),
        "true_positives": tp,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "blocking_recall": round(len(truth & candidates) / len(truth), 4) if truth else 1.0,
    }
