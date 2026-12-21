"""Replay a labeled request log through the cache and score it.

Each log record is a JSON object with ``t`` (time), ``prompt``, ``intent``
(ground-truth label: two requests with the same intent may share an answer)
and optionally ``namespace``. On a miss the "LLM" is simulated: the answer
for an intent is stored with that intent as metadata. That makes every
outcome checkable:

- true hit: served from cache and the cached intent equals the request's;
- false hit: served from cache but the cached answer belongs to another
  intent (the user got a wrong answer; this is the number to keep at zero);
- missed reuse: a miss although a live entry with the same intent existed
  in the namespace (a call that could have been saved);
- guard block: the best above-threshold candidate was rejected by a guard;
  ``guard_saves`` counts blocks where the candidate's intent was different.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable

from semcache.cache import SemanticCache


@dataclass
class Request:
    t: float
    prompt: str
    intent: str
    namespace: str = "default"


@dataclass
class ReplayReport:
    threshold: float
    guards: bool
    requests: int = 0
    exact_hits: int = 0
    semantic_hits: int = 0
    false_hits: int = 0
    missed_reuse: int = 0
    guard_blocks: int = 0
    guard_saves: int = 0
    evictions: int = 0
    expirations: int = 0
    false_hit_examples: list[dict] = field(default_factory=list)

    @property
    def hits(self) -> int:
        return self.exact_hits + self.semantic_hits

    @property
    def hit_rate(self) -> float:
        return self.hits / self.requests if self.requests else 0.0

    @property
    def false_hit_rate(self) -> float:
        """Share of served-from-cache answers that were wrong."""
        return self.false_hits / self.hits if self.hits else 0.0

    @property
    def llm_calls(self) -> int:
        return self.requests - self.hits

    def to_dict(self) -> dict:
        data = asdict(self)
        data.update(
            hits=self.hits,
            hit_rate=round(self.hit_rate, 4),
            false_hit_rate=round(self.false_hit_rate, 4),
            llm_calls=self.llm_calls,
        )
        return data


def load_log(path: str | Path) -> list[Request]:
    requests = []
    with open(path, encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
                requests.append(
                    Request(
                        t=float(obj["t"]),
                        prompt=str(obj["prompt"]),
                        intent=str(obj["intent"]),
                        namespace=str(obj.get("namespace", "default")),
                    )
                )
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"{path}:{lineno}: bad record: {exc}") from exc
    return sorted(requests, key=lambda r: r.t)


def replay(
    requests: Iterable[Request],
    threshold: float = 0.8,
    ttl: float | None = None,
    capacity: int | None = None,
    guards: bool = True,
    max_examples: int = 10,
) -> ReplayReport:
    cache = SemanticCache(threshold=threshold, ttl=ttl, capacity=capacity, guards=guards)
    report = ReplayReport(threshold=threshold, guards=guards)
    for req in requests:
        report.requests += 1
        result = cache.lookup(req.prompt, req.namespace, req.t)
        if result.hit:
            if result.kind == "exact":
                report.exact_hits += 1
            else:
                report.semantic_hits += 1
            cached_intent = result.entry.meta.get("intent")
            if cached_intent != req.intent:
                report.false_hits += 1
                if len(report.false_hit_examples) < max_examples:
                    report.false_hit_examples.append(
                        {
                            "t": req.t,
                            "prompt": req.prompt,
                            "intent": req.intent,
                            "served_from": result.entry.prompt,
                            "served_intent": cached_intent,
                            "score": round(result.score, 4),
                        }
                    )
            continue

        if result.blocked:
            report.guard_blocks += 1
            if result.blocked_entry.meta.get("intent") != req.intent:
                report.guard_saves += 1
        if any(e.meta.get("intent") == req.intent for e in cache.entries(req.namespace)):
            report.missed_reuse += 1
        cache.store(req.prompt, f"answer for {req.intent}", req.namespace, req.t, {"intent": req.intent})

    report.evictions = cache.evictions
    report.expirations = cache.expirations
    return report


def sweep(
    requests: list[Request],
    thresholds: Iterable[float],
    max_false_hit_rate: float = 0.0,
    **kwargs,
) -> tuple[list[ReplayReport], ReplayReport | None]:
    """Replay at each threshold; recommend the one with the most hits whose
    false-hit rate is within budget (ties go to the higher, safer threshold)."""
    reports = [replay(requests, threshold=t, **kwargs) for t in sorted(set(thresholds))]
    ok = [r for r in reports if r.false_hit_rate <= max_false_hit_rate]
    best = max(ok, key=lambda r: (r.hits, r.threshold)) if ok else None
    return reports, best
