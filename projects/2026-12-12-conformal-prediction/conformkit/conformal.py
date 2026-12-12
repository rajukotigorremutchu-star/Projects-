"""Split conformal prediction for regression intervals and classification sets.

All predictors follow the same two steps:

1. ``fit`` computes a nonconformity score for every row of a held-out calibration
   split and stores the finite-sample corrected quantile of those scores.
2. ``predict`` turns a new model output into an interval or a label set using that
   quantile.

If calibration and test rows are exchangeable, the marginal coverage guarantee is
``P(y in prediction) >= 1 - alpha``. Nothing here retrains the underlying model:
the inputs are its point predictions or class probabilities.
"""

from __future__ import annotations

import math
import random
from typing import Dict, List, Mapping, Sequence, Tuple


def _check_alpha(alpha: float) -> float:
    if not 0.0 < alpha < 1.0:
        raise ValueError(f"alpha must be in (0, 1), got {alpha}")
    return float(alpha)


def conformal_quantile(scores: Sequence[float], alpha: float) -> float:
    """Return the ceil((n + 1)(1 - alpha))-th smallest score.

    This is the finite-sample corrected quantile used by split conformal
    prediction. When that rank exceeds ``n`` (too few calibration rows for the
    requested alpha) the result is ``math.inf``, which yields an unbounded
    interval or the full label set rather than a silently under-covering one.
    """
    alpha = _check_alpha(alpha)
    n = len(scores)
    if n == 0:
        raise ValueError("need at least one calibration score")
    if any(math.isnan(s) for s in scores):
        raise ValueError("calibration scores contain NaN")
    rank = math.ceil((n + 1) * (1.0 - alpha))
    if rank > n:
        return math.inf
    return sorted(scores)[rank - 1]


def min_calibration_size(alpha: float) -> int:
    """Smallest n for which ``conformal_quantile`` is finite at this alpha."""
    alpha = _check_alpha(alpha)
    # need ceil((n + 1)(1 - alpha)) <= n  <=>  n >= (1 - alpha) / alpha
    n = math.ceil((1.0 - alpha) / alpha - 1e-12)
    return max(n, 1)


class _Fitted:
    alpha: float
    qhat: float | None = None
    n_calibration: int = 0

    def _require_fit(self) -> float:
        if self.qhat is None:
            raise RuntimeError(f"{type(self).__name__} is not fitted")
        return self.qhat


class AbsoluteResidualRegressor(_Fitted):
    """Symmetric interval ``pred +/- qhat`` with score ``|y - pred|``."""

    name = "absolute"

    def __init__(self, alpha: float = 0.1):
        self.alpha = _check_alpha(alpha)

    def scores(self, y: Sequence[float], pred: Sequence[float]) -> List[float]:
        if len(y) != len(pred):
            raise ValueError("y and pred must have the same length")
        return [abs(a - b) for a, b in zip(y, pred)]

    def fit(self, y: Sequence[float], pred: Sequence[float]) -> "AbsoluteResidualRegressor":
        s = self.scores(y, pred)
        self.qhat = conformal_quantile(s, self.alpha)
        self.n_calibration = len(s)
        return self

    def predict(self, pred: Sequence[float]) -> List[Tuple[float, float]]:
        q = self._require_fit()
        return [(p - q, p + q) for p in pred]


class NormalizedResidualRegressor(_Fitted):
    """Adaptive interval ``pred +/- qhat * sigma`` with score ``|y - pred| / sigma``.

    ``sigma`` is any positive per-row difficulty estimate (for example a predicted
    standard deviation or a model of the absolute residual). Intervals widen where
    sigma is large; the coverage guarantee still holds marginally whatever sigma
    is, but how evenly coverage is spread depends on how good sigma is.
    """

    name = "normalized"

    def __init__(self, alpha: float = 0.1, min_sigma: float = 1e-9):
        self.alpha = _check_alpha(alpha)
        self.min_sigma = min_sigma

    def _sigma(self, sigma: Sequence[float]) -> List[float]:
        out = []
        for s in sigma:
            if s < 0 or math.isnan(s):
                raise ValueError(f"sigma must be non-negative, got {s}")
            out.append(max(s, self.min_sigma))
        return out

    def scores(self, y: Sequence[float], pred: Sequence[float], sigma: Sequence[float]) -> List[float]:
        if not len(y) == len(pred) == len(sigma):
            raise ValueError("y, pred and sigma must have the same length")
        return [abs(a - b) / s for a, b, s in zip(y, pred, self._sigma(sigma))]

    def fit(self, y, pred, sigma) -> "NormalizedResidualRegressor":
        s = self.scores(y, pred, sigma)
        self.qhat = conformal_quantile(s, self.alpha)
        self.n_calibration = len(s)
        return self

    def predict(self, pred: Sequence[float], sigma: Sequence[float]) -> List[Tuple[float, float]]:
        q = self._require_fit()
        if len(pred) != len(sigma):
            raise ValueError("pred and sigma must have the same length")
        return [(p - q * s, p + q * s) for p, s in zip(pred, self._sigma(sigma))]


Probs = Mapping[str, float]


def _ranked(probs: Probs) -> List[Tuple[str, float]]:
    # Sort by probability descending, then label, so ties are deterministic.
    return sorted(probs.items(), key=lambda kv: (-kv[1], kv[0]))


class LACClassifier(_Fitted):
    """Least-ambiguous set-valued classifier: score ``1 - p(true label)``.

    Produces the smallest average sets among the methods here, but sets are
    computed per label independently, so a hard example can get an empty set.
    """

    name = "lac"

    def __init__(self, alpha: float = 0.1):
        self.alpha = _check_alpha(alpha)

    @staticmethod
    def score(probs: Probs, label: str) -> float:
        if label not in probs:
            raise KeyError(f"label {label!r} not among predicted classes")
        return 1.0 - probs[label]

    def fit(self, probs: Sequence[Probs], labels: Sequence[str]) -> "LACClassifier":
        if len(probs) != len(labels):
            raise ValueError("probs and labels must have the same length")
        s = [self.score(p, y) for p, y in zip(probs, labels)]
        self.qhat = conformal_quantile(s, self.alpha)
        self.n_calibration = len(s)
        return self

    def predict_set(self, probs: Probs) -> List[str]:
        q = self._require_fit()
        return [label for label, p in _ranked(probs) if 1.0 - p <= q]

    def predict(self, probs: Sequence[Probs]) -> List[List[str]]:
        return [self.predict_set(p) for p in probs]


class APSClassifier(_Fitted):
    """Adaptive prediction sets: score is the cumulative probability mass of all
    labels ranked at or above the true label.

    This is the non-randomised variant, so sets are never empty and coverage is
    typically somewhat above ``1 - alpha``.
    """

    name = "aps"

    def __init__(self, alpha: float = 0.1):
        self.alpha = _check_alpha(alpha)

    @staticmethod
    def score(probs: Probs, label: str) -> float:
        if label not in probs:
            raise KeyError(f"label {label!r} not among predicted classes")
        total = 0.0
        for name, p in _ranked(probs):
            total += p
            if name == label:
                return total
        raise AssertionError("unreachable")

    def fit(self, probs: Sequence[Probs], labels: Sequence[str]) -> "APSClassifier":
        if len(probs) != len(labels):
            raise ValueError("probs and labels must have the same length")
        s = [self.score(p, y) for p, y in zip(probs, labels)]
        self.qhat = conformal_quantile(s, self.alpha)
        self.n_calibration = len(s)
        return self

    def predict_set(self, probs: Probs) -> List[str]:
        q = self._require_fit()
        out: List[str] = []
        total = 0.0
        for label, p in _ranked(probs):
            out.append(label)
            total += p
            # Small tolerance so floating-point sums equal to qhat are included.
            if total >= q - 1e-12:
                break
        return out

    def predict(self, probs: Sequence[Probs]) -> List[List[str]]:
        return [self.predict_set(p) for p in probs]


class RandomizedAPSClassifier(_Fitted):
    """APS with the randomised score ``mass above y + u * p(y)``, ``u ~ U(0, 1)``.

    Randomisation removes the conservativeness of plain APS: coverage is close to
    ``1 - alpha`` instead of above it, and sets are smaller. The price is that
    results depend on the random draws (seeded here for reproducibility) and a
    set can be empty. Each row uses one ``u`` for all of its labels.
    """

    name = "aps-randomized"

    def __init__(self, alpha: float = 0.1, seed: int = 0):
        self.alpha = _check_alpha(alpha)
        self.seed = seed
        self._rng = random.Random(seed)

    @staticmethod
    def score(probs: Probs, label: str, u: float) -> float:
        if label not in probs:
            raise KeyError(f"label {label!r} not among predicted classes")
        above = 0.0
        for name, p in _ranked(probs):
            if name == label:
                return above + u * p
            above += p
        raise AssertionError("unreachable")

    def fit(self, probs: Sequence[Probs], labels: Sequence[str]) -> "RandomizedAPSClassifier":
        if len(probs) != len(labels):
            raise ValueError("probs and labels must have the same length")
        s = [self.score(p, y, self._rng.random()) for p, y in zip(probs, labels)]
        self.qhat = conformal_quantile(s, self.alpha)
        self.n_calibration = len(s)
        return self

    def predict_set(self, probs: Probs, u: float | None = None) -> List[str]:
        q = self._require_fit()
        if u is None:
            u = self._rng.random()
        out: List[str] = []
        above = 0.0
        for label, p in _ranked(probs):
            if above + u * p > q:
                break
            out.append(label)
            above += p
        return out

    def predict(self, probs: Sequence[Probs]) -> List[List[str]]:
        return [self.predict_set(p) for p in probs]


REGRESSORS: Dict[str, type] = {
    AbsoluteResidualRegressor.name: AbsoluteResidualRegressor,
    NormalizedResidualRegressor.name: NormalizedResidualRegressor,
}
CLASSIFIERS: Dict[str, type] = {
    LACClassifier.name: LACClassifier,
    APSClassifier.name: APSClassifier,
    RandomizedAPSClassifier.name: RandomizedAPSClassifier,
}
