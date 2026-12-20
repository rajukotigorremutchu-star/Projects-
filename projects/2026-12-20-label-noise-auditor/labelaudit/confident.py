"""Confident-learning audit over out-of-fold probabilities.

Following Northcutt et al., "Confident Learning" (2021):

* threshold t_j = mean predicted probability of class j over rows *labeled* j.
  It adapts to how confident the model is per class, so a hard class is not
  flagged wholesale.
* a row with given label i is counted as "likely truly j" when p_j >= t_j;
  if several classes pass, the one with the largest p_j wins. Rows passing no
  threshold are left out of the confident joint.
* the confident joint C[i][j] is calibrated so each row i sums to the number
  of rows labeled i, then normalised into an estimate of the joint
  distribution Q[i][j] of (given, true) labels.
* the number of label issues is estimated as n * sum of off-diagonal Q. The
  rows flagged are those off the diagonal of C, ranked by self-confidence
  (the probability the model gives to the row's own label, lowest first) and
  capped at that estimate ("prune by noise rate" is not used; see README).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence


@dataclass
class Issue:
    row: int
    given: str
    suggested: str
    self_confidence: float
    suggested_confidence: float
    margin: float  # suggested_confidence - self_confidence


@dataclass
class AuditResult:
    classes: list[str]
    thresholds: dict[str, float]
    confident_joint: list[list[int]]
    joint: list[list[float]]
    noise_rate: dict[str, float]  # P(true != given | given), per given label
    estimated_issues: int
    issues: list[Issue] = field(default_factory=list)
    quality: list[float] = field(default_factory=list)  # self-confidence per row

    @property
    def n(self) -> int:
        return len(self.quality)


def per_class_thresholds(classes: Sequence[str], labels: Sequence[str],
                         probs: Sequence[Sequence[float]]) -> list[float]:
    idx = {c: j for j, c in enumerate(classes)}
    sums = [0.0] * len(classes)
    counts = [0] * len(classes)
    for y, p in zip(labels, probs):
        j = idx[y]
        sums[j] += p[j]
        counts[j] += 1
    return [s / c if c else 1.0 for s, c in zip(sums, counts)]


def confident_joint(classes: Sequence[str], labels: Sequence[str],
                    probs: Sequence[Sequence[float]], thresholds: Sequence[float]):
    """Return (C, assignment) where assignment[row] is the likely true class index or None."""
    k = len(classes)
    idx = {c: j for j, c in enumerate(classes)}
    C = [[0] * k for _ in range(k)]
    assignment: list[int | None] = []
    for y, p in zip(labels, probs):
        passing = [j for j in range(k) if p[j] >= thresholds[j]]
        if not passing:
            assignment.append(None)
            continue
        j = max(passing, key=lambda m: (p[m], -m))
        C[idx[y]][j] += 1
        assignment.append(j)
    return C, assignment


def calibrate(C: Sequence[Sequence[int]], label_counts: Sequence[int]) -> list[list[float]]:
    """Rescale each row of C to the observed count of that given label, then normalise."""
    rows = []
    for row, n_i in zip(C, label_counts):
        s = sum(row)
        rows.append([v * n_i / s for v in row] if s else [0.0] * len(row))
    total = sum(map(sum, rows))
    return [[v / total for v in row] for row in rows] if total else rows


def audit(labels: Sequence[str], classes: Sequence[str],
          probs: Sequence[Sequence[float]]) -> AuditResult:
    if len(labels) != len(probs):
        raise ValueError("labels and probs differ in length")
    classes = list(classes)
    idx = {c: j for j, c in enumerate(classes)}
    unknown = sorted(set(labels) - set(idx))
    if unknown:
        raise ValueError(f"labels not in classes: {unknown}")
    k = len(classes)
    t = per_class_thresholds(classes, labels, probs)
    C, assignment = confident_joint(classes, labels, probs, t)
    label_counts = [0] * k
    for y in labels:
        label_counts[idx[y]] += 1
    Q = calibrate(C, label_counts)
    n = len(labels)
    off_diag = sum(Q[i][j] for i in range(k) for j in range(k) if i != j)
    estimated = round(n * off_diag)
    noise_rate = {}
    for i, c in enumerate(classes):
        row = sum(Q[i])
        noise_rate[c] = (row - Q[i][i]) / row if row else 0.0

    quality = [p[idx[y]] for y, p in zip(labels, probs)]
    candidates = []
    for r, (y, p, j) in enumerate(zip(labels, probs, assignment)):
        if j is not None and j != idx[y]:
            candidates.append(Issue(r, y, classes[j], quality[r], p[j], p[j] - quality[r]))
    candidates.sort(key=lambda s: (s.self_confidence, -s.margin, s.row))
    return AuditResult(
        classes=classes,
        thresholds={c: t[j] for j, c in enumerate(classes)},
        confident_joint=C,
        joint=Q,
        noise_rate=noise_rate,
        estimated_issues=estimated,
        issues=candidates[:estimated] if estimated < len(candidates) else candidates,
        quality=quality,
    )
