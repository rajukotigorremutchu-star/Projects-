"""Text processing: sentence splitting, citation markers and content tokens.

Everything here is deterministic and rule based. The goal is not linguistic
accuracy but stable, explainable features that the support scorer can compare.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# A citation marker is one or more ids in square brackets: [S1], [S1, S3], [kb-104].
CITATION_RE = re.compile(r"\[([A-Za-z0-9_\-]+(?:\s*[,;]\s*[A-Za-z0-9_\-]+)*)\]")
_LEADING_CITATIONS_RE = re.compile(r"^(?:\s*\[[^\]]*\])+")
_SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+(?=[\[\"'(A-Z0-9])")
_WORD_RE = re.compile(r"[a-z0-9]+(?:['.][a-z0-9]+)*")
_NUMBER_RE = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?%?")

ABBREVIATIONS = {"e.g.", "i.e.", "etc.", "vs.", "dr.", "mr.", "ms.", "approx.", "no.", "fig."}

STOPWORDS = frozenset(
    """
    a an and are as at be been being but by can could did do does for from had has have
    he her his how i if in into is it its itself may might more most must of on or our
    over she should so such than that the their them then there these they this those
    through to too under up was we were what when where which while who whom why will
    with would you your also about after before both each just only same any all other
    out very via per
    """.split()
)

NEGATIONS = frozenset({"not", "no", "never", "none", "cannot", "without", "nor", "neither"})
# n't contractions after the apostrophe is dropped in content_tokens().
_NEGATED_CONTRACTIONS = frozenset(
    {"dont", "doesnt", "didnt", "isnt", "arent", "wasnt", "werent", "wont", "cant", "couldnt", "shouldnt"}
)


@dataclass(frozen=True)
class Sentence:
    """One answer sentence with its citation markers removed from the text."""

    index: int
    text: str
    citations: tuple[str, ...]


def split_sentences(text: str) -> list[str]:
    """Split prose into sentences.

    Splits after ``.``, ``!`` or ``?`` followed by whitespace and an uppercase
    letter, digit, quote or ``[``. A split right after a known abbreviation is
    undone. Citation markers that start a piece (``"... fact. [S1] Next ..."``)
    are moved back onto the previous sentence, where they belong.
    """
    pieces = [p.strip() for p in _SENTENCE_END_RE.split(text.strip()) if p.strip()]
    merged: list[str] = []
    for piece in pieces:
        if merged and merged[-1].split()[-1].lower() in ABBREVIATIONS:
            merged[-1] = f"{merged[-1]} {piece}"
            continue
        lead = _LEADING_CITATIONS_RE.match(piece)
        if merged and lead:
            merged[-1] = f"{merged[-1]} {lead.group(0).strip()}"
            piece = piece[lead.end():].strip()
            if not piece:
                continue
        merged.append(piece)
    return merged


def extract_citations(sentence: str) -> tuple[str, tuple[str, ...]]:
    """Return the sentence without markers and the cited ids in first-seen order."""
    ids: list[str] = []
    for match in CITATION_RE.finditer(sentence):
        for raw in re.split(r"[,;]", match.group(1)):
            cid = raw.strip()
            if cid and cid not in ids:
                ids.append(cid)
    clean = CITATION_RE.sub("", sentence)
    clean = re.sub(r"\s+([.,;:!?])", r"\1", clean)
    clean = re.sub(r"\s{2,}", " ", clean).strip()
    return clean, tuple(ids)


def parse_answer(text: str) -> list[Sentence]:
    """Split an answer into sentences and attach each one's citations."""
    out = []
    for i, raw in enumerate(split_sentences(text)):
        clean, ids = extract_citations(raw)
        out.append(Sentence(index=i, text=clean, citations=ids))
    return out


def stem(word: str) -> str:
    """A deliberately small suffix stripper so that 'retries' matches 'retry'."""
    if word.isdigit() or len(word) <= 3:
        return word
    for suffix, replacement in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            if suffix == "s" and word.endswith("ss"):
                return word
            return word[: -len(suffix)] + replacement
    return word


def words(text: str) -> list[str]:
    """Lowercased word tokens, with contractions such as "don't" kept whole."""
    return _WORD_RE.findall(text.lower().replace("’", "'"))


def content_tokens(text: str) -> list[str]:
    """Stemmed tokens with stopwords, negations and bare punctuation removed."""
    out = []
    for w in words(text):
        w = w.replace("'", "")
        if w in STOPWORDS or w in NEGATIONS or w in _NEGATED_CONTRACTIONS:
            continue
        out.append(stem(w))
    return out


def has_negation(text: str) -> bool:
    """True when the text contains a negation word or an n't contraction."""
    return any(w in NEGATIONS or w.endswith("n't") for w in words(text))


def numbers(text: str) -> set[str]:
    """Numbers in the text, normalized: '1,000' -> '1000', '2.50' -> '2.5'."""
    out = set()
    for raw in _NUMBER_RE.findall(text):
        value = raw.replace(",", "")
        pct = value.endswith("%")
        value = value.rstrip("%")
        if "." in value:
            value = value.rstrip("0").rstrip(".")
        out.add(value + ("%" if pct else ""))
    return out
