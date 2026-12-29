"""Chunking strategies. Every chunk keeps character offsets into its document.

Sizes are counted in whitespace-separated words, a stand-in for model tokens.

    fixed:size=N,overlap=M   sliding window of N words, stepping N-M words
    sentence:size=N[,overlap=S]
                             pack whole sentences (and list items/headings) up to
                             N words, optionally repeating the last S sentences
    heading:size=N           split at Markdown headings, pack paragraphs of a
                             section up to N words, and prefix each chunk with
                             its heading path (e.g. "Backups > Restore")
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from chunkbench.corpus import Document

Span = tuple[int, int]


@dataclass(frozen=True)
class Chunk:
    doc_id: str
    index: int
    start: int
    end: int
    text: str
    prefix: str = ""  # heading path, indexed with the chunk but not part of its span

    @property
    def indexed_text(self) -> str:
        return f"{self.prefix}\n{self.text}" if self.prefix else self.text

    @property
    def words(self) -> int:
        return len(self.indexed_text.split())


_WORD = re.compile(r"\S+")
_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def word_spans(text: str, lo: int = 0, hi: int | None = None) -> list[Span]:
    hi = len(text) if hi is None else hi
    return [(m.start() + lo, m.end() + lo) for m in _WORD.finditer(text[lo:hi])]


def _count(text: str, span: Span) -> int:
    return len(text[span[0] : span[1]].split())


def _strip(text: str, start: int, end: int) -> Span | None:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return (start, end) if start < end else None


def _lines(text: str, lo: int, hi: int) -> list[Span]:
    spans, pos = [], lo
    while pos < hi:
        nl = text.find("\n", pos, hi)
        end = hi if nl < 0 else nl
        spans.append((pos, end))
        pos = end + 1
    return spans


def paragraph_spans(text: str, lo: int = 0, hi: int | None = None) -> list[Span]:
    """Blocks separated by blank lines; a heading line is always its own block."""
    hi = len(text) if hi is None else hi
    blocks: list[Span] = []
    cur: Span | None = None
    for s, e in _lines(text, lo, hi):
        line = text[s:e]
        if not line.strip() or _HEADING.match(line):
            if cur:
                blocks.append(cur)
            cur = None
            if line.strip():
                blocks.append((s, e))
            continue
        cur = (cur[0], e) if cur else (s, e)
    if cur:
        blocks.append(cur)
    return [sp for b in blocks if (sp := _strip(text, *b))]


def sentence_spans(text: str, lo: int = 0, hi: int | None = None) -> list[Span]:
    """Sentences within paragraphs; list items and headings are separate units."""
    units: list[Span] = []
    for p_lo, p_hi in paragraph_spans(text, lo, hi):
        groups: list[Span] = []
        for s, e in _lines(text, p_lo, p_hi):
            if _LIST_ITEM.match(text[s:e]) or _HEADING.match(text[s:e]) or not groups:
                groups.append((s, e))
            else:
                groups[-1] = (groups[-1][0], e)
        for g_lo, g_hi in groups:
            pos = g_lo
            for m in _SENTENCE_END.finditer(text, g_lo, g_hi):
                if (sp := _strip(text, pos, m.start())):
                    units.append(sp)
                pos = m.end()
            if (sp := _strip(text, pos, g_hi)):
                units.append(sp)
    return units


def _pack(text: str, units: list[Span], size: int, overlap: int = 0) -> list[Span]:
    """Greedily pack consecutive units up to ``size`` words.

    A unit longer than ``size`` is split into fixed word windows. ``overlap``
    repeats the last N units of a chunk at the start of the next one.
    """
    out: list[Span] = []
    expanded: list[Span] = []
    for u in units:
        if _count(text, u) <= size:
            expanded.append(u)
        else:
            words = word_spans(text, *u)
            for i in range(0, len(words), size):
                part = words[i : i + size]
                expanded.append((part[0][0], part[-1][1]))
    i = 0
    while i < len(expanded):
        j, total = i, 0
        while j < len(expanded) and (j == i or total + _count(text, expanded[j]) <= size):
            total += _count(text, expanded[j])
            j += 1
        out.append((expanded[i][0], expanded[j - 1][1]))
        if j >= len(expanded):
            break
        # Repeat up to ``overlap`` trailing units, but only as many as still
        # leave room for the next new unit; otherwise the next chunk would be
        # a subset of this one.
        back = min(overlap, j - i - 1)
        while back and sum(_count(text, u) for u in expanded[j - back : j + 1]) > size:
            back -= 1
        i = j - back
    return out


def fixed_chunks(doc: Document, size: int, overlap: int = 0) -> list[Chunk]:
    words = word_spans(doc.text)
    step = size - overlap
    spans: list[Span] = []
    for i in range(0, len(words), step):
        part = words[i : i + size]
        spans.append((part[0][0], part[-1][1]))
        if i + size >= len(words):
            break
    return [Chunk(doc.doc_id, n, s, e, doc.text[s:e]) for n, (s, e) in enumerate(spans)]


def sentence_chunks(doc: Document, size: int, overlap: int = 0) -> list[Chunk]:
    spans = _pack(doc.text, sentence_spans(doc.text), size, overlap)
    return [Chunk(doc.doc_id, n, s, e, doc.text[s:e]) for n, (s, e) in enumerate(spans)]


def heading_sections(text: str) -> list[tuple[str, Span]]:
    """(heading path, body span) for each section; text before the first heading has path ''."""
    sections: list[tuple[str, Span]] = []
    path: list[tuple[int, str]] = []
    body_start, current = 0, ""
    for s, e in _lines(text, 0, len(text)):
        m = _HEADING.match(text[s:e])
        if not m:
            continue
        sections.append((current, (body_start, s)))
        level = len(m.group(1))
        path = [(lvl, t) for lvl, t in path if lvl < level] + [(level, m.group(2))]
        current = " > ".join(t for _, t in path)
        body_start = e
    sections.append((current, (body_start, len(text))))
    return [(p, sp) for p, sp in sections if text[sp[0] : sp[1]].strip()]


def heading_chunks(doc: Document, size: int) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path, (lo, hi) in heading_sections(doc.text):
        units: list[Span] = []
        for para in paragraph_spans(doc.text, lo, hi):
            if _count(doc.text, para) <= size:
                units.append(para)
            else:  # oversized paragraph: fall back to its sentences
                units.extend(sentence_spans(doc.text, *para))
        for s, e in _pack(doc.text, units, size):
            chunks.append(Chunk(doc.doc_id, len(chunks), s, e, doc.text[s:e], prefix=path))
    return chunks


@dataclass(frozen=True)
class Strategy:
    kind: str
    params: dict[str, int] = field(default_factory=dict)

    @property
    def label(self) -> str:
        args = ",".join(f"{k}={v}" for k, v in self.params.items())
        return f"{self.kind}:{args}" if args else self.kind

    def chunk(self, doc: Document) -> list[Chunk]:
        fn, _, _ = _KINDS[self.kind]
        return fn(doc, **self.params)


_KINDS: dict[str, tuple[Callable[..., list[Chunk]], tuple[str, ...], dict[str, int]]] = {
    "fixed": (fixed_chunks, ("size", "overlap"), {"overlap": 0}),
    "sentence": (sentence_chunks, ("size", "overlap"), {"overlap": 0}),
    "heading": (heading_chunks, ("size",), {}),
}


def parse_strategy(spec: str) -> Strategy:
    """Parse ``kind:key=value,...`` (e.g. ``fixed:size=60,overlap=20``)."""
    kind, _, rest = spec.strip().partition(":")
    if kind not in _KINDS:
        raise ValueError(f"unknown strategy {kind!r} (choose from {', '.join(_KINDS)})")
    _, allowed, defaults = _KINDS[kind]
    params = dict(defaults)
    for item in filter(None, (p.strip() for p in rest.split(","))):
        key, eq, value = item.partition("=")
        if not eq or key not in allowed:
            raise ValueError(f"{spec!r}: bad parameter {item!r} (allowed: {', '.join(allowed)})")
        try:
            params[key] = int(value)
        except ValueError:
            raise ValueError(f"{spec!r}: {key} must be an integer") from None
    if "size" not in params or params["size"] < 1:
        raise ValueError(f"{spec!r}: size must be a positive integer")
    if params.get("overlap", 0) < 0:
        raise ValueError(f"{spec!r}: overlap must be >= 0")
    if kind == "fixed" and params["overlap"] >= params["size"]:
        raise ValueError(f"{spec!r}: overlap must be smaller than size")
    ordered = {k: params[k] for k in allowed if k in params}
    return Strategy(kind, ordered)
