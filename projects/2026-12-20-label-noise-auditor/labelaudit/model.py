"""Text model and cross-validated (out-of-fold) probabilities.

The audit needs, for every row, the model's probability for each class from a
model that did *not* see that row during training. Otherwise a flexible model
memorises the wrong label and the row looks clean. ``out_of_fold_proba`` does
stratified k-fold training and collects each row's held-out prediction.
"""

from __future__ import annotations

import math
import random
import re
from collections import Counter, defaultdict
from typing import Sequence

_TOKEN = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")

# A short stop list: removing the most common function words keeps rare,
# class-specific words from being drowned out in small datasets.
STOPWORDS = frozenset(
    "a an and are as at be but by for from has have i in is it its me my of on "
    "or our so that the this to was we were will with you your".split()
)


def tokenize(text: str, bigrams: bool = True) -> list[str]:
    """Lowercase word tokens without stop words, plus adjacent-word bigrams."""
    words = [w for w in _TOKEN.findall(text.lower()) if w not in STOPWORDS]
    if bigrams:
        words += [f"{a}_{b}" for a, b in zip(words, words[1:])]
    return words


class NaiveBayes:
    """Multinomial Naive Bayes with additive (Laplace/Lidstone) smoothing."""

    def __init__(self, alpha: float = 1.0, bigrams: bool = True):
        if alpha <= 0:
            raise ValueError("alpha must be > 0")
        self.alpha = alpha
        self.bigrams = bigrams
        self.classes: list[str] = []
        self._log_prior: dict[str, float] = {}
        self._log_lik: dict[str, dict[str, float]] = {}
        self._log_unseen: dict[str, float] = {}

    def fit(self, texts: Sequence[str], labels: Sequence[str]) -> "NaiveBayes":
        if len(texts) != len(labels):
            raise ValueError("texts and labels differ in length")
        if not texts:
            raise ValueError("cannot fit on zero rows")
        counts: dict[str, Counter] = defaultdict(Counter)
        docs = Counter(labels)
        for text, label in zip(texts, labels):
            counts[label].update(tokenize(text, self.bigrams))
        vocab = set().union(*counts.values()) if counts else set()
        v = len(vocab) + 1  # +1 slot for tokens never seen in training
        self.classes = sorted(docs)
        n = len(labels)
        for c in self.classes:
            total = sum(counts[c].values())
            denom = math.log(total + self.alpha * v)
            self._log_prior[c] = math.log(docs[c] / n)
            self._log_lik[c] = {t: math.log(k + self.alpha) - denom for t, k in counts[c].items()}
            self._log_unseen[c] = math.log(self.alpha) - denom
        return self

    def predict_proba(self, text: str) -> dict[str, float]:
        if not self.classes:
            raise RuntimeError("model is not fitted")
        tokens = tokenize(text, self.bigrams)
        scores = {}
        for c in self.classes:
            lik, unseen = self._log_lik[c], self._log_unseen[c]
            scores[c] = self._log_prior[c] + sum(lik.get(t, unseen) for t in tokens)
        top = max(scores.values())
        exp = {c: math.exp(s - top) for c, s in scores.items()}  # log-sum-exp
        z = sum(exp.values())
        return {c: e / z for c, e in exp.items()}


def stratified_folds(labels: Sequence[str], k: int, seed: int = 0) -> list[int]:
    """Assign each row a fold id in [0, k) so every class is spread evenly."""
    if k < 2:
        raise ValueError("need at least 2 folds")
    rng = random.Random(seed)
    by_class: dict[str, list[int]] = defaultdict(list)
    for i, y in enumerate(labels):
        by_class[y].append(i)
    fold = [0] * len(labels)
    offset = 0
    for y in sorted(by_class):
        idx = by_class[y]
        rng.shuffle(idx)
        for j, i in enumerate(idx):
            fold[i] = (j + offset) % k
        offset += len(idx)  # rotate start so small classes don't all hit fold 0
    return fold


def out_of_fold_proba(
    texts: Sequence[str],
    labels: Sequence[str],
    k: int = 5,
    seed: int = 0,
    alpha: float = 1.0,
    bigrams: bool = True,
) -> tuple[list[str], list[list[float]]]:
    """Return (classes, probs) where probs[i] comes from a model without row i.

    Classes absent from a training fold get probability 0 for that fold's rows.
    """
    classes = sorted(set(labels))
    if len(classes) < 2:
        raise ValueError("need at least 2 classes")
    k = min(k, len(texts))
    fold = stratified_folds(labels, k, seed)
    probs: list[list[float]] = [[] for _ in texts]
    for f in range(k):
        train = [i for i in range(len(texts)) if fold[i] != f]
        model = NaiveBayes(alpha=alpha, bigrams=bigrams).fit(
            [texts[i] for i in train], [labels[i] for i in train]
        )
        for i in range(len(texts)):
            if fold[i] == f:
                p = model.predict_proba(texts[i])
                probs[i] = [p.get(c, 0.0) for c in classes]
    return classes, probs
