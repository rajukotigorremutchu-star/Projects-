"""A small, deterministic L2 logistic regression.

Full-batch gradient descent on standardized features: no shuffling, so the
same data always gives the same weights, which keeps importance runs and
the CI gate reproducible.
"""

from __future__ import annotations

import math


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


class LogisticRegression:
    def __init__(self, l2: float = 1e-3, lr: float = 0.5, epochs: int = 400, tol: float = 1e-8):
        self.l2, self.lr, self.epochs, self.tol = l2, lr, epochs, tol
        self.mean: list[float] = []
        self.scale: list[float] = []
        self.w: list[float] = []
        self.b = 0.0

    def fit(self, X: list[list[float]], y: list[int]) -> "LogisticRegression":
        n, d = len(X), len(X[0])
        self.mean = [sum(r[j] for r in X) / n for j in range(d)]
        self.scale = []
        for j in range(d):
            var = sum((r[j] - self.mean[j]) ** 2 for r in X) / n
            self.scale.append(math.sqrt(var) if var > 1e-12 else 1.0)
        Z = [self._standardize(r) for r in X]
        self.w, self.b = [0.0] * d, 0.0
        prev = float("inf")
        for _ in range(self.epochs):
            gw, gb, loss = [0.0] * d, 0.0, 0.0
            for zi, yi in zip(Z, y):
                p = _sigmoid(self.b + sum(w * z for w, z in zip(self.w, zi)))
                err = p - yi
                gb += err
                for j in range(d):
                    gw[j] += err * zi[j]
                p = min(max(p, 1e-12), 1 - 1e-12)
                loss -= yi * math.log(p) + (1 - yi) * math.log(1 - p)
            loss = loss / n + 0.5 * self.l2 * sum(w * w for w in self.w)
            self.b -= self.lr * gb / n
            self.w = [w - self.lr * (g / n + self.l2 * w) for w, g in zip(self.w, gw)]
            if prev - loss < self.tol:
                break
            prev = loss
        return self

    def _standardize(self, row: list[float]) -> list[float]:
        return [(v - m) / s for v, m, s in zip(row, self.mean, self.scale)]

    def predict_proba(self, X: list[list[float]]) -> list[float]:
        if not self.w:
            raise RuntimeError("model is not fitted")
        out = []
        for row in X:
            z = self._standardize(row)
            out.append(_sigmoid(self.b + sum(w * v for w, v in zip(self.w, z))))
        return out

    def coefficients(self, features: list[str]) -> dict[str, float]:
        """Standardized coefficients (per one standard deviation of the feature)."""
        return dict(zip(features, self.w))
