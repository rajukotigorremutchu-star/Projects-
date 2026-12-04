"""Post-hoc calibrators: Platt scaling, isotonic regression, histogram binning.

Every calibrator follows the same tiny interface::

    cal = PlattScaler().fit(scores, labels)
    probs = cal.predict(new_scores)

``scores`` may be raw model probabilities or any real-valued score; Platt
scaling works in log-odds space, the other two only rely on ordering/binning.
"""

from __future__ import annotations

import bisect
import math
from typing import Sequence

_EPS = 1e-6


def _logit(p: float) -> float:
    p = min(max(p, _EPS), 1.0 - _EPS)
    return math.log(p / (1.0 - p))


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def _validate(scores: Sequence[float], labels: Sequence[int]) -> None:
    if len(scores) != len(labels):
        raise ValueError("scores and labels must have the same length")
    if not scores:
        raise ValueError("cannot fit on empty data")
    if any(y not in (0, 1) for y in labels):
        raise ValueError("labels must be 0 or 1")


class _Base:
    name = "base"
    fitted = False

    def predict(self, scores: Sequence[float]) -> list[float]:
        if not self.fitted:
            raise RuntimeError(f"{type(self).__name__} is not fitted")
        return [self._predict_one(s) for s in scores]

    def _predict_one(self, s: float) -> float:  # pragma: no cover - abstract
        raise NotImplementedError


class Identity(_Base):
    """No-op baseline: returns the scores unchanged (clipped to [0, 1])."""

    name = "uncalibrated"

    def fit(self, scores, labels):
        _validate(scores, labels)
        self.fitted = True
        return self

    def _predict_one(self, s):
        return min(max(s, 0.0), 1.0)


class PlattScaler(_Base):
    """Fit p = sigmoid(a * logit(score) + b) by Newton-Raphson on log loss.

    Uses Platt's smoothed targets ((N+ + 1)/(N+ + 2) and 1/(N- + 2)) so the
    fit stays finite on perfectly separable data.
    """

    name = "platt"

    def __init__(self, max_iter: int = 100, tol: float = 1e-10, use_logit: bool = True):
        self.max_iter = max_iter
        self.tol = tol
        self.use_logit = use_logit
        self.a = 1.0
        self.b = 0.0

    def _x(self, s: float) -> float:
        return _logit(s) if self.use_logit else s

    def fit(self, scores, labels):
        _validate(scores, labels)
        xs = [self._x(s) for s in scores]
        n_pos = sum(labels)
        n_neg = len(labels) - n_pos
        hi = (n_pos + 1.0) / (n_pos + 2.0)
        lo = 1.0 / (n_neg + 2.0)
        ts = [hi if y == 1 else lo for y in labels]
        a, b = 1.0, 0.0
        for _ in range(self.max_iter):
            g_a = g_b = h_aa = h_ab = h_bb = 0.0
            for x, t in zip(xs, ts):
                p = _sigmoid(a * x + b)
                d = p - t
                w = max(p * (1.0 - p), 1e-12)
                g_a += d * x
                g_b += d
                h_aa += w * x * x
                h_ab += w * x
                h_bb += w
            h_aa += 1e-9  # tiny ridge keeps the Hessian invertible
            h_bb += 1e-9
            det = h_aa * h_bb - h_ab * h_ab
            if det <= 0:
                break
            step_a = (h_bb * g_a - h_ab * g_b) / det
            step_b = (h_aa * g_b - h_ab * g_a) / det
            a -= step_a
            b -= step_b
            if abs(step_a) + abs(step_b) < self.tol:
                break
        self.a, self.b = a, b
        self.fitted = True
        return self

    def _predict_one(self, s):
        return _sigmoid(self.a * self._x(s) + self.b)


class IsotonicCalibrator(_Base):
    """Monotone non-decreasing step function fitted with pool-adjacent-violators.

    Prediction interpolates linearly between block centres and is clamped to
    the end blocks outside the fitted range.
    """

    name = "isotonic"

    def fit(self, scores, labels):
        _validate(scores, labels)
        # merge identical scores first so ties get one value
        agg: dict[float, list[float]] = {}
        for s, y in zip(scores, labels):
            cell = agg.setdefault(s, [0.0, 0.0])
            cell[0] += y
            cell[1] += 1
        # each block: [sum_y, weight, min_x, max_x]
        blocks: list[list[float]] = []
        for x in sorted(agg):
            sy, w = agg[x]
            blocks.append([sy, w, x, x])
            while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
                sy2, w2, _, hi2 = blocks.pop()
                blocks[-1][0] += sy2
                blocks[-1][1] += w2
                blocks[-1][3] = hi2
        self.xs = [(blk[2] + blk[3]) / 2.0 for blk in blocks]
        self.ys = [blk[0] / blk[1] for blk in blocks]
        self.fitted = True
        return self

    def _predict_one(self, s):
        xs, ys = self.xs, self.ys
        if s <= xs[0]:
            return ys[0]
        if s >= xs[-1]:
            return ys[-1]
        i = bisect.bisect_right(xs, s)
        x0, x1, y0, y1 = xs[i - 1], xs[i], ys[i - 1], ys[i]
        return y0 + (y1 - y0) * (s - x0) / (x1 - x0)


class HistogramBinning(_Base):
    """Replace each score by the (Laplace-smoothed) positive rate of its bin."""

    name = "histogram"

    def __init__(self, n_bins: int = 10):
        if n_bins < 1:
            raise ValueError("n_bins must be >= 1")
        self.n_bins = n_bins

    def _idx(self, s: float) -> int:
        return min(max(int(s * self.n_bins), 0), self.n_bins - 1)

    def fit(self, scores, labels):
        _validate(scores, labels)
        pos = [0] * self.n_bins
        tot = [0] * self.n_bins
        for s, y in zip(scores, labels):
            i = self._idx(s)
            pos[i] += y
            tot[i] += 1
        self.rates = [(pos[i] + 1.0) / (tot[i] + 2.0) for i in range(self.n_bins)]
        self.fitted = True
        return self

    def _predict_one(self, s):
        return self.rates[self._idx(s)]


CALIBRATORS = {
    "uncalibrated": Identity,
    "platt": PlattScaler,
    "isotonic": IsotonicCalibrator,
    "histogram": HistogramBinning,
}


def make(name: str) -> _Base:
    try:
        return CALIBRATORS[name]()
    except KeyError:
        raise ValueError(f"unknown calibrator {name!r}; choose from {sorted(CALIBRATORS)}") from None
