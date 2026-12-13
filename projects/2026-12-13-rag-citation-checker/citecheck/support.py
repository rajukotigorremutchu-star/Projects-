"""Support scoring between an answer sentence and a source passage.

A source is split into sentences and every window of one or two consecutive
sentences is compared with the claim. The best window is the evidence. The
score is lexical: how much of the claim's content vocabulary (and its word
order, via bigrams) appears in the window. It says nothing about meaning, so it
is paired with two cheap consistency checks that catch common hallucinations:
numbers in the claim that the window does not contain, and a negation present
on only one side.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from citecheck.text import content_tokens, has_negation, numbers, split_sentences

UNIGRAM_WEIGHT = 0.7
BIGRAM_WEIGHT = 0.3


@dataclass(frozen=True)
class Evidence:
    """The best matching window of one source for one claim."""

    source_id: str
    score: float
    unigram_recall: float
    bigram_recall: float
    snippet: str
    missing_numbers: tuple[str, ...] = field(default_factory=tuple)
    negation_mismatch: bool = False

    def to_dict(self) -> dict:
        return {
            "source_id": self.source_id,
            "score": round(self.score, 3),
            "unigram_recall": round(self.unigram_recall, 3),
            "bigram_recall": round(self.bigram_recall, 3),
            "snippet": self.snippet,
            "missing_numbers": list(self.missing_numbers),
            "negation_mismatch": self.negation_mismatch,
        }


def _bigrams(tokens: list[str]) -> set[tuple[str, str]]:
    return set(zip(tokens, tokens[1:]))


def windows(text: str, size: int = 2) -> list[str]:
    """All runs of 1..size consecutive sentences of the text."""
    sents = split_sentences(text)
    out = []
    for n in range(1, size + 1):
        for i in range(len(sents) - n + 1):
            out.append(" ".join(sents[i : i + n]))
    return out or [text]


def score_window(claim: str, window: str) -> tuple[float, float, float]:
    """Return (score, unigram recall, bigram recall) of the claim against one window."""
    claim_tokens = content_tokens(claim)
    if not claim_tokens:
        return 0.0, 0.0, 0.0
    window_tokens = content_tokens(window)
    claim_set = set(claim_tokens)
    unigram = len(claim_set & set(window_tokens)) / len(claim_set)
    claim_bigrams = _bigrams(claim_tokens)
    if not claim_bigrams:
        return unigram, unigram, unigram
    bigram = len(claim_bigrams & _bigrams(window_tokens)) / len(claim_bigrams)
    return UNIGRAM_WEIGHT * unigram + BIGRAM_WEIGHT * bigram, unigram, bigram


def best_evidence(claim: str, source_id: str, source_text: str, window_size: int = 2) -> Evidence:
    """Find the window of one source that best supports the claim.

    Ties go to the shorter, earlier window, so a single sentence is preferred
    to a pair that adds nothing.
    """
    best: tuple[float, float, float, str] | None = None
    for window in windows(source_text, window_size):
        score, uni, bi = score_window(claim, window)
        if best is None or score > best[0] + 1e-12:
            best = (score, uni, bi, window)
    assert best is not None
    score, uni, bi, window = best
    missing = tuple(sorted(numbers(claim) - numbers(window)))
    negation_mismatch = has_negation(claim) != has_negation(window)
    return Evidence(
        source_id=source_id,
        score=score,
        unigram_recall=uni,
        bigram_recall=bi,
        snippet=window,
        missing_numbers=missing,
        negation_mismatch=negation_mismatch,
    )


def rank_sources(claim: str, sources: dict[str, str], window_size: int = 2) -> list[Evidence]:
    """Best evidence from every source, strongest first (ties by source id)."""
    found = [best_evidence(claim, sid, text, window_size) for sid, text in sources.items()]
    return sorted(found, key=lambda e: (-e.score, e.source_id))
