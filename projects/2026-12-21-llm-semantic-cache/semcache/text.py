"""Prompt normalization, feature extraction and similarity.

Everything here is deterministic and stdlib-only. A prompt becomes a sparse,
L2-normalized vector of word unigrams, word bigrams and character trigrams
(the trigrams make the match tolerant of typos and inflections). Similarity
is cosine. Separately, ``signature`` extracts the parts of a prompt that must
match *exactly* for a cached answer to be safe to reuse: numbers, quoted
strings and whether the prompt is negated.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

_WS = re.compile(r"\s+")
_WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_QUOTED = re.compile(r"[\"“”']([^\"“”']{2,})[\"“”']")
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"))

STOP_WORDS = frozenset(
    "a an the to of for in on at by with and or is are was be been it this that "
    "my me i you your we our please can could would will do does how what".split()
)
NEGATIONS = frozenset(
    "not no never without cannot can't don't doesn't didn't isn't aren't won't "
    "shouldn't wouldn't couldn't nor except".split()
)

# Feature-family weights: words carry most of the meaning, trigrams add typo
# tolerance, bigrams add a little word-order sensitivity.
UNIGRAM_WEIGHT = 1.0
BIGRAM_WEIGHT = 0.5
TRIGRAM_WEIGHT = 0.5


def normalize(prompt: str) -> str:
    """Canonical form used for the exact-match layer.

    NFKC folds width/compatibility variants, zero-width characters are
    removed, case and runs of whitespace are folded, and trailing
    punctuation is dropped ("How do I reset?" == "how do i reset").
    """
    text = unicodedata.normalize("NFKC", prompt).translate(_ZERO_WIDTH)
    text = text.replace("’", "'").lower()
    text = _WS.sub(" ", text).strip()
    return text.rstrip(" ?!.。")


def words(prompt: str) -> list[str]:
    return _WORD.findall(normalize(prompt))


@dataclass(frozen=True)
class Signature:
    """Parts of a prompt that must agree exactly before an answer is reused."""

    numbers: tuple[str, ...]
    quoted: tuple[str, ...]
    negated: bool


def signature(prompt: str) -> Signature:
    text = normalize(prompt)
    numbers = tuple(sorted(n.replace(",", "") for n in _NUMBER.findall(text)))
    quoted = tuple(sorted(q.strip() for q in _QUOTED.findall(text)))
    negated = any(w in NEGATIONS for w in _WORD.findall(text))
    return Signature(numbers=numbers, quoted=quoted, negated=negated)


def guard_conflicts(a: Signature, b: Signature) -> list[str]:
    """Reasons two prompts must not share an answer (empty list = compatible)."""
    reasons = []
    if a.numbers != b.numbers:
        reasons.append("number_mismatch")
    if a.quoted != b.quoted:
        reasons.append("quoted_mismatch")
    if a.negated != b.negated:
        reasons.append("negation_mismatch")
    return reasons


Vector = dict[str, float]


def vectorize(prompt: str) -> Vector:
    """Sparse L2-normalized feature vector with sublinear term frequency."""
    toks = words(prompt)
    content = [t for t in toks if t not in STOP_WORDS] or toks
    feats: Counter[str] = Counter()
    for tok in content:
        feats["w:" + tok] += UNIGRAM_WEIGHT
        padded = f"#{tok}#"
        for i in range(len(padded) - 2):
            feats["c:" + padded[i : i + 3]] += TRIGRAM_WEIGHT
    for left, right in zip(content, content[1:]):
        feats[f"b:{left}_{right}"] += BIGRAM_WEIGHT
    vec = {k: 1.0 + math.log(v) if v >= 1 else v for k, v in feats.items()}
    norm = math.sqrt(sum(v * v for v in vec.values()))
    return {k: v / norm for k, v in vec.items()} if norm else {}


def cosine(a: Vector, b: Vector) -> float:
    """Cosine similarity of two already-normalized sparse vectors."""
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(k, 0.0) for k, v in a.items())
