"""BM25 retrieval over chunks (Okapi BM25 with the usual k1/b parameters)."""

from __future__ import annotations

import math
import re
from collections import Counter

from chunkbench.chunkers import Chunk

STOPWORDS = frozenset(
    "a an and are as at be by can do does for from how i if in into is it its of on or "
    "should so that the their then there this to was what when where which who why will "
    "with you your".split()
)
_TOKEN = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric tokens, stopwords removed, a trailing plural 's' stripped."""
    out = []
    for tok in _TOKEN.findall(text.lower()):
        if tok in STOPWORDS:
            continue
        if len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
            tok = tok[:-1]
        out.append(tok)
    return out


class BM25Index:
    def __init__(self, chunks: list[Chunk], k1: float = 1.5, b: float = 0.75):
        if not chunks:
            raise ValueError("cannot index an empty chunk list")
        self.chunks = chunks
        self.k1, self.b = k1, b
        self.tf = [Counter(tokenize(c.indexed_text)) for c in chunks]
        self.lengths = [sum(tf.values()) for tf in self.tf]
        self.avg_len = sum(self.lengths) / len(chunks) or 1.0
        df: Counter[str] = Counter()
        for tf in self.tf:
            df.update(tf.keys())
        n = len(chunks)
        self.idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    def score(self, query_terms: list[str], i: int) -> float:
        tf, length = self.tf[i], self.lengths[i]
        norm = self.k1 * (1 - self.b + self.b * length / self.avg_len)
        total = 0.0
        for t in query_terms:
            f = tf.get(t, 0)
            if f:
                total += self.idf[t] * f * (self.k1 + 1) / (f + norm)
        return total

    def search(self, query: str, k: int) -> list[tuple[Chunk, float]]:
        """Top-k chunks with a positive score; ties broken by document id and chunk order."""
        terms = tokenize(query)
        scored = [(self.score(terms, i), i) for i in range(len(self.chunks))]
        scored = [(s, i) for s, i in scored if s > 0]
        scored.sort(key=lambda si: (-si[0], self.chunks[si[1]].doc_id, self.chunks[si[1]].index))
        return [(self.chunks[i], s) for s, i in scored[:k]]
