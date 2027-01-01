"""Metrics for one model's scores against 0/1 labels."""

from __future__ import annotations

from typing import Sequence

# Metrics where a larger value is better; Brier is the only lower-is-better one.
HIGHER_IS_BETTER = {"accuracy": True, "precision": True, "recall": True, "f1": True, "brier": False}


def predict(scores: Sequence[float], threshold: float) -> list[int]:
    """Predicted class per row: 1 when score >= threshold."""
    return [1 if s >= threshold else 0 for s in scores]


def confusion(labels: Sequence[int], preds: Sequence[int]) -> tuple[int, int, int, int]:
    """Return (tp, fp, fn, tn)."""
    tp = fp = fn = tn = 0
    for y, p in zip(labels, preds):
        if p:
            if y:
                tp += 1
            else:
                fp += 1
        elif y:
            fn += 1
        else:
            tn += 1
    return tp, fp, fn, tn


def from_confusion(tp: int, fp: int, fn: int, tn: int) -> dict[str, float]:
    """Accuracy, precision, recall and F1; an undefined ratio is 0.0."""
    n = tp + fp + fn + tn
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * tp / (2 * tp + fp + fn) if tp else 0.0
    return {"accuracy": (tp + tn) / n if n else 0.0, "precision": precision,
            "recall": recall, "f1": f1}


def brier(labels: Sequence[int], scores: Sequence[float]) -> float:
    """Mean squared error of scores as probabilities (expects scores in [0, 1])."""
    return sum((s - y) ** 2 for y, s in zip(labels, scores)) / len(labels)


def threshold_metrics(labels: Sequence[int], scores: Sequence[float], threshold: float) -> dict[str, float]:
    out = from_confusion(*confusion(labels, predict(scores, threshold)))
    out["brier"] = brier(labels, scores)
    return out


def midranks(values: Sequence[float]) -> list[float]:
    """1-based ranks where tied values share the average of their ranks."""
    order = sorted(range(len(values)), key=values.__getitem__)
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def auc(labels: Sequence[int], scores: Sequence[float]) -> float:
    """ROC AUC via the Mann-Whitney statistic; ties count one half."""
    ranks = midranks(scores)
    m = sum(labels)
    n = len(labels) - m
    if m == 0 or n == 0:
        raise ValueError("AUC needs both classes")
    rank_sum = sum(r for r, y in zip(ranks, labels) if y)
    return (rank_sum - m * (m + 1) / 2) / (m * n)
