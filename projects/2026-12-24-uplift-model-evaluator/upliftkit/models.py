"""Uplift models built on a small, deterministic logistic regression.

Uplift is ``P(y=1 | x, treated) - P(y=1 | x, control)``: how much exposure
changes the chance of a conversion for a unit like ``x``. Three standard
meta-approaches are implemented:

* ``TLearner``  two separate models, one per arm; uplift = p1(x) - p0(x).
* ``SLearner``  one model on ``[x, t, t*x]``; uplift = p(x, 1) - p(x, 0).
* ``ClassTransformation`` (Jaskowski & Jaroszewicz, 2012) one model for
  ``z = 1 if (t=1 and y=1) or (t=0 and y=0)``; uplift = 2 p(z=1|x) - 1.
  The identity needs P(t=1) = 0.5, so rows are reweighted to give each arm
  half of the total weight when the experiment was not split 50/50.
"""

from __future__ import annotations

import math

from upliftkit.data import Dataset


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


class LogisticRegression:
    """Full-batch gradient descent on standardized features with L2.

    Full batch (no shuffling) keeps results identical across runs, which the
    tests and the CI gate rely on.
    """

    def __init__(self, l2: float = 1e-3, lr: float = 0.5, epochs: int = 300, tol: float = 1e-7):
        self.l2, self.lr, self.epochs, self.tol = l2, lr, epochs, tol
        self.mean: list[float] = []
        self.scale: list[float] = []
        self.w: list[float] = []
        self.b = 0.0

    def fit(self, X: list[list[float]], y: list[int], weights: list[float] | None = None) -> "LogisticRegression":
        n, d = len(X), len(X[0])
        weights = weights or [1.0] * n
        wsum = sum(weights)
        self.mean = [sum(row[j] for row in X) / n for j in range(d)]
        self.scale = []
        for j in range(d):
            var = sum((row[j] - self.mean[j]) ** 2 for row in X) / n
            self.scale.append(math.sqrt(var) if var > 1e-12 else 1.0)
        Z = [self._standardize(row) for row in X]
        self.w = [0.0] * d
        self.b = 0.0
        prev = float("inf")
        for _ in range(self.epochs):
            gw = [0.0] * d
            gb = 0.0
            loss = 0.0
            for zi, yi, wi in zip(Z, y, weights):
                p = _sigmoid(self.b + sum(a * b for a, b in zip(self.w, zi)))
                err = (p - yi) * wi
                gb += err
                for j in range(d):
                    gw[j] += err * zi[j]
                p = min(max(p, 1e-12), 1 - 1e-12)
                loss -= wi * (yi * math.log(p) + (1 - yi) * math.log(1 - p))
            loss = loss / wsum + 0.5 * self.l2 * sum(v * v for v in self.w)
            self.b -= self.lr * gb / wsum
            self.w = [wj - self.lr * (g / wsum + self.l2 * wj) for wj, g in zip(self.w, gw)]
            if prev - loss < self.tol:
                break
            prev = loss
        return self

    def _standardize(self, row: list[float]) -> list[float]:
        return [(v - m) / s for v, m, s in zip(row, self.mean, self.scale)]

    def predict_proba(self, X: list[list[float]]) -> list[float]:
        out = []
        for row in X:
            z = self._standardize(row)
            out.append(_sigmoid(self.b + sum(a * b for a, b in zip(self.w, z))))
        return out


class TLearner:
    name = "t_learner"

    def __init__(self, **lr_kwargs):
        self.lr_kwargs = lr_kwargs

    def fit(self, ds: Dataset) -> "TLearner":
        arms = {}
        for arm in (0, 1):
            X = [x for x, t in zip(ds.X, ds.t) if t == arm]
            y = [v for v, t in zip(ds.y, ds.t) if t == arm]
            arms[arm] = LogisticRegression(**self.lr_kwargs).fit(X, y)
        self.control, self.treated = arms[0], arms[1]
        return self

    def predict_uplift(self, X: list[list[float]]) -> list[float]:
        p1 = self.treated.predict_proba(X)
        p0 = self.control.predict_proba(X)
        return [a - b for a, b in zip(p1, p0)]


class SLearner:
    name = "s_learner"

    def __init__(self, **lr_kwargs):
        self.lr_kwargs = lr_kwargs

    @staticmethod
    def _augment(x: list[float], t: int) -> list[float]:
        # Without the t*x interactions a linear S-learner predicts the same
        # sign of uplift for everyone, which defeats the purpose.
        return list(x) + [float(t)] + [v * t for v in x]

    def fit(self, ds: Dataset) -> "SLearner":
        X = [self._augment(x, t) for x, t in zip(ds.X, ds.t)]
        self.model = LogisticRegression(**self.lr_kwargs).fit(X, ds.y)
        return self

    def predict_uplift(self, X: list[list[float]]) -> list[float]:
        p1 = self.model.predict_proba([self._augment(x, 1) for x in X])
        p0 = self.model.predict_proba([self._augment(x, 0) for x in X])
        return [a - b for a, b in zip(p1, p0)]


class ClassTransformation:
    name = "class_transform"

    def __init__(self, **lr_kwargs):
        self.lr_kwargs = lr_kwargs

    def fit(self, ds: Dataset) -> "ClassTransformation":
        share = ds.treated_share
        z = [1 if t == y else 0 for t, y in zip(ds.t, ds.y)]
        weights = [0.5 / share if t == 1 else 0.5 / (1 - share) for t in ds.t]
        self.model = LogisticRegression(**self.lr_kwargs).fit(ds.X, z, weights)
        return self

    def predict_uplift(self, X: list[list[float]]) -> list[float]:
        return [2 * p - 1 for p in self.model.predict_proba(X)]


MODELS = {cls.name: cls for cls in (TLearner, SLearner, ClassTransformation)}


def make_model(name: str, **lr_kwargs):
    try:
        return MODELS[name](**lr_kwargs)
    except KeyError:
        raise ValueError(f"unknown model {name!r}; choose from {sorted(MODELS)}") from None
