"""Score chunking strategies by what BM25 retrieves for labeled questions.

Per question, with the top-k retrieved chunks:

    full_hit   one retrieved chunk contains the whole evidence span
    coverage   share of evidence characters covered by the retrieved chunks
               (union, same document only)
    rank       1-based rank of the first retrieved chunk that overlaps the
               evidence (None if none does); MRR uses 1/rank
    context    words handed to the model (sum over retrieved chunks,
               heading prefixes included)
    split      no chunk in the whole chunking contains the evidence, so no
               retrieval result could return it in one piece
"""

from __future__ import annotations

from dataclasses import dataclass

from chunkbench.chunkers import Chunk, Strategy
from chunkbench.corpus import Document, Question
from chunkbench.retrieve import BM25Index


@dataclass(frozen=True)
class QuestionResult:
    qid: str
    full_hit: bool
    coverage: float
    rank: int | None
    context_words: int
    split: bool
    retrieved: tuple[tuple[str, int], ...]  # (doc_id, chunk index)


@dataclass(frozen=True)
class StrategyReport:
    label: str
    k: int
    chunk_count: int
    mean_chunk_words: float
    results: tuple[QuestionResult, ...]

    def _mean(self, values) -> float:
        values = list(values)
        return sum(values) / len(values) if values else 0.0

    @property
    def hit_rate(self) -> float:
        return self._mean(r.full_hit for r in self.results)

    @property
    def mean_coverage(self) -> float:
        return self._mean(r.coverage for r in self.results)

    @property
    def mrr(self) -> float:
        return self._mean(1 / r.rank if r.rank else 0.0 for r in self.results)

    @property
    def mean_context(self) -> float:
        return self._mean(r.context_words for r in self.results)

    @property
    def split_rate(self) -> float:
        return self._mean(r.split for r in self.results)

    @property
    def misses(self) -> list[str]:
        return [r.qid for r in self.results if not r.full_hit]

    def to_dict(self) -> dict:
        return {
            "strategy": self.label,
            "k": self.k,
            "chunks": self.chunk_count,
            "mean_chunk_words": round(self.mean_chunk_words, 2),
            "hit_rate": round(self.hit_rate, 4),
            "coverage": round(self.mean_coverage, 4),
            "mrr": round(self.mrr, 4),
            "mean_context_words": round(self.mean_context, 2),
            "split_rate": round(self.split_rate, 4),
            "misses": self.misses,
        }


def covered_chars(start: int, end: int, chunks: list[Chunk]) -> int:
    """Characters of [start, end) covered by the union of the chunks' spans."""
    pieces = sorted((max(start, c.start), min(end, c.end)) for c in chunks)
    total, cur_lo, cur_hi = 0, None, None
    for lo, hi in pieces:
        if lo >= hi:
            continue
        if cur_hi is None or lo > cur_hi:
            if cur_hi is not None:
                total += cur_hi - cur_lo
            cur_lo, cur_hi = lo, hi
        else:
            cur_hi = max(cur_hi, hi)
    if cur_hi is not None:
        total += cur_hi - cur_lo
    return total


def contains(chunk: Chunk, q: Question) -> bool:
    return chunk.doc_id == q.doc_id and chunk.start <= q.start and q.end <= chunk.end


def evaluate_question(q: Question, retrieved: list[Chunk], all_chunks: list[Chunk]) -> QuestionResult:
    same_doc = [c for c in retrieved if c.doc_id == q.doc_id]
    coverage = covered_chars(q.start, q.end, same_doc) / (q.end - q.start)
    rank = next(
        (n for n, c in enumerate(retrieved, 1) if c.doc_id == q.doc_id and c.start < q.end and q.start < c.end),
        None,
    )
    return QuestionResult(
        qid=q.qid,
        full_hit=any(contains(c, q) for c in retrieved),
        coverage=coverage,
        rank=rank,
        context_words=sum(c.words for c in retrieved),
        split=not any(contains(c, q) for c in all_chunks if c.doc_id == q.doc_id),
        retrieved=tuple((c.doc_id, c.index) for c in retrieved),
    )


def evaluate(
    strategy: Strategy, docs: dict[str, Document], questions: list[Question], k: int = 3
) -> StrategyReport:
    if k < 1:
        raise ValueError("k must be >= 1")
    chunks = [c for doc_id in sorted(docs) for c in strategy.chunk(docs[doc_id])]
    index = BM25Index(chunks)
    results = tuple(
        evaluate_question(q, [c for c, _ in index.search(q.question, k)], chunks) for q in questions
    )
    return StrategyReport(
        label=strategy.label,
        k=k,
        chunk_count=len(chunks),
        mean_chunk_words=sum(c.words for c in chunks) / len(chunks),
        results=results,
    )


def rank_reports(reports: list[StrategyReport]) -> list[StrategyReport]:
    """Best first: higher hit rate, then higher coverage, then less context."""
    return sorted(reports, key=lambda r: (-r.hit_rate, -r.mean_coverage, r.mean_context, r.label))
