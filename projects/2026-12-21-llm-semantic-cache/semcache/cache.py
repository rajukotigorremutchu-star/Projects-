"""Two-layer (exact + similarity) response cache.

Lookup order inside a namespace (a namespace should identify everything that
changes the answer besides the user prompt: model, system prompt, tool set,
temperature):

1. exact layer: dict keyed by the normalized prompt, O(1);
2. similarity layer: linear scan for the most similar live entry whose
   similarity is >= ``threshold`` and whose signature (numbers, quoted
   strings, negation) agrees with the request.

Entries expire ``ttl`` time units after they were stored and the least
recently used entry is evicted once ``capacity`` is exceeded. Time is passed
in explicitly so replays are deterministic.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

from semcache.text import Signature, Vector, cosine, guard_conflicts, normalize, signature, vectorize


@dataclass
class Entry:
    namespace: str
    prompt: str
    normalized: str
    vector: Vector
    signature: Signature
    response: Any
    stored_at: float
    meta: dict = field(default_factory=dict)
    hits: int = 0


@dataclass
class Lookup:
    """Result of a cache lookup.

    ``kind`` is "exact", "semantic" or None (miss). On a miss, ``blocked``
    holds the guard reasons of the most similar above-threshold candidate
    that the guards rejected, if any.
    """

    kind: str | None
    entry: Entry | None = None
    score: float = 0.0
    blocked: list[str] = field(default_factory=list)
    blocked_entry: Entry | None = None

    @property
    def hit(self) -> bool:
        return self.kind is not None


class SemanticCache:
    def __init__(
        self,
        threshold: float = 0.8,
        ttl: float | None = None,
        capacity: int | None = None,
        guards: bool = True,
    ) -> None:
        if not 0.0 < threshold <= 1.0:
            raise ValueError("threshold must be in (0, 1]")
        if capacity is not None and capacity < 1:
            raise ValueError("capacity must be >= 1")
        self.threshold = threshold
        self.ttl = ttl
        self.capacity = capacity
        self.guards = guards
        # (namespace, normalized) -> Entry, kept in LRU order (oldest first).
        self._entries: OrderedDict[tuple[str, str], Entry] = OrderedDict()
        self.evictions = 0
        self.expirations = 0

    def __len__(self) -> int:
        return len(self._entries)

    def entries(self, namespace: str | None = None) -> list[Entry]:
        return [e for e in self._entries.values() if namespace is None or e.namespace == namespace]

    def _expire(self, now: float) -> None:
        if self.ttl is None:
            return
        dead = [k for k, e in self._entries.items() if now - e.stored_at >= self.ttl]
        for key in dead:
            del self._entries[key]
        self.expirations += len(dead)

    def _touch(self, entry: Entry) -> None:
        entry.hits += 1
        self._entries.move_to_end((entry.namespace, entry.normalized))

    def lookup(self, prompt: str, namespace: str = "default", now: float = 0.0) -> Lookup:
        self._expire(now)
        norm = normalize(prompt)
        exact = self._entries.get((namespace, norm))
        if exact is not None:
            self._touch(exact)
            return Lookup("exact", exact, 1.0)

        vec = vectorize(prompt)
        sig = signature(prompt)
        best: tuple[float, Entry] | None = None
        best_blocked: tuple[float, Entry, list[str]] | None = None
        for entry in self._entries.values():
            if entry.namespace != namespace:
                continue
            score = cosine(vec, entry.vector)
            if score < self.threshold:
                continue
            reasons = guard_conflicts(sig, entry.signature) if self.guards else []
            if reasons:
                if best_blocked is None or score > best_blocked[0]:
                    best_blocked = (score, entry, reasons)
            elif best is None or score > best[0]:
                best = (score, entry)

        if best is not None:
            self._touch(best[1])
            return Lookup("semantic", best[1], best[0])
        if best_blocked is not None:
            score, entry, reasons = best_blocked
            return Lookup(None, None, score, reasons, entry)
        return Lookup(None)

    def store(
        self,
        prompt: str,
        response: Any,
        namespace: str = "default",
        now: float = 0.0,
        meta: dict | None = None,
    ) -> Entry:
        self._expire(now)
        norm = normalize(prompt)
        entry = Entry(
            namespace=namespace,
            prompt=prompt,
            normalized=norm,
            vector=vectorize(prompt),
            signature=signature(prompt),
            response=response,
            stored_at=now,
            meta=dict(meta or {}),
        )
        key = (namespace, norm)
        self._entries.pop(key, None)
        self._entries[key] = entry
        if self.capacity is not None:
            while len(self._entries) > self.capacity:
                self._entries.popitem(last=False)
                self.evictions += 1
        return entry
