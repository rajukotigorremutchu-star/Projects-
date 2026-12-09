"""Budget-aware context selection.

Given a list of items (system prompt, chat messages, retrieved documents) and a
token budget, decide which items go into the prompt. Pinned items are always kept;
the rest are considered in priority order (newer first on ties) and kept while they
fit. Every item gets a recorded decision with a reason, so callers can log why a
document or an old message was left out.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .shaping import jaccard, shingles, truncate_to_tokens
from .tokens import TokenCounter, estimate_tokens

KINDS = ("system", "document", "message")


class BudgetError(ValueError):
    """Raised when the pinned items alone do not fit the budget."""


@dataclass(frozen=True)
class Item:
    id: str
    kind: str
    text: str
    priority: float = 0.0
    pinned: bool = False
    position: int = 0
    role: str = ""
    truncatable: bool = False

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"item {self.id!r}: unknown kind {self.kind!r}")


@dataclass
class Decision:
    item: Item
    status: str  # "included" | "truncated" | "dropped"
    tokens: int
    reason: str
    text: str = ""

    @property
    def kept(self) -> bool:
        return self.status != "dropped"


@dataclass
class PackResult:
    budget: int
    reserve_output: int
    limit: int
    used: int
    decisions: list[Decision] = field(default_factory=list)

    @property
    def kept(self) -> list[Decision]:
        """Kept items in prompt order: system, documents (best first), messages (oldest first)."""
        kept = [d for d in self.decisions if d.kept]
        return sorted(kept, key=_output_key)

    @property
    def dropped(self) -> list[Decision]:
        return [d for d in self.decisions if not d.kept]

    def to_messages(self) -> list[dict]:
        """Render kept items as chat messages. Documents become one context block."""
        kept = self.kept
        out: list[dict] = []
        system = [d.text for d in kept if d.item.kind == "system"]
        docs = [d for d in kept if d.item.kind == "document"]
        if system or docs:
            parts = list(system)
            if docs:
                parts.append(
                    "Context:\n"
                    + "\n\n".join(f"[{d.item.id}] {d.text}" for d in docs)
                )
            out.append({"role": "system", "content": "\n\n".join(parts)})
        for d in kept:
            if d.item.kind == "message":
                out.append({"role": d.item.role or "user", "content": d.text})
        return out


def _output_key(d: Decision) -> tuple:
    rank = KINDS.index(d.item.kind)
    if d.item.kind == "document":
        return (rank, -d.item.priority, d.item.id)
    return (rank, d.item.position, d.item.id)


def _selection_key(item: Item) -> tuple:
    return (-item.priority, -item.position, item.id)


def pack(
    items: list[Item],
    budget: int,
    *,
    reserve_output: int = 0,
    counter: TokenCounter = estimate_tokens,
    overhead: int = 4,
    min_truncated_tokens: int = 24,
    dedup_threshold: float | None = None,
    contiguous_history: bool = True,
) -> PackResult:
    """Select items that fit ``budget - reserve_output`` tokens.

    ``overhead`` is charged per kept item for role markers and separators.
    A ``truncatable`` item that does not fit whole is cut to the space left, if
    that leaves at least ``min_truncated_tokens`` of text. With ``dedup_threshold``
    set, a document whose word-shingle Jaccard similarity to an already kept,
    higher-ranked document reaches the threshold is dropped as a near-duplicate.
    With ``contiguous_history`` (the default), chat messages older than a dropped
    message are dropped too, so the model never sees a conversation with a gap in
    the middle; their tokens are returned to the spare budget.
    """
    limit = budget - reserve_output
    if limit <= 0:
        raise ValueError(f"budget {budget} leaves no room after reserving {reserve_output}")
    seen: set[str] = set()
    for item in items:
        if item.id in seen:
            raise ValueError(f"duplicate item id {item.id!r}")
        seen.add(item.id)

    def cost(text: str) -> int:
        return counter(text) + overhead

    decisions: list[Decision] = []
    pinned = [i for i in items if i.pinned]
    pinned_cost = sum(cost(i.text) for i in pinned)
    if pinned_cost > limit:
        raise BudgetError(f"pinned items need {pinned_cost} tokens but the limit is {limit}")
    for item in pinned:
        decisions.append(Decision(item, "included", cost(item.text), "pinned", item.text))

    remaining = limit - pinned_cost
    kept_docs: list[tuple[str, frozenset]] = []
    for item in sorted((i for i in items if not i.pinned), key=_selection_key):
        sh = shingles(item.text) if item.kind == "document" else frozenset()
        if dedup_threshold is not None and item.kind == "document":
            dup = _near_duplicate(sh, kept_docs, dedup_threshold)
            if dup is not None:
                other, score = dup
                decisions.append(
                    Decision(item, "dropped", 0, f"near-duplicate of {other} (jaccard {score:.2f})")
                )
                continue
        c = cost(item.text)
        room = remaining - overhead
        if c <= remaining:
            decisions.append(Decision(item, "included", c, "fits", item.text))
            remaining -= c
        elif item.truncatable and room >= min_truncated_tokens:
            cut = truncate_to_tokens(item.text, room, counter)
            if cut and counter(cut) >= min_truncated_tokens:
                c = cost(cut)
                decisions.append(
                    Decision(item, "truncated", c, f"cut from {counter(item.text)} to {c - overhead} tokens", cut)
                )
                remaining -= c
            else:
                decisions.append(Decision(item, "dropped", 0, f"no clean cut within {room} tokens"))
        else:
            decisions.append(
                Decision(item, "dropped", 0, f"needs {c} tokens, {remaining} left")
            )

        if item.kind == "document" and decisions[-1].kept:
            kept_docs.append((item.id, sh))

    if contiguous_history:
        remaining += _enforce_contiguous_history(decisions)

    return PackResult(budget, reserve_output, limit, limit - remaining, decisions)


def _near_duplicate(
    sh: frozenset, kept: list[tuple[str, frozenset]], threshold: float
) -> tuple[str, float] | None:
    best: tuple[str, float] | None = None
    for other_id, other_sh in kept:
        score = jaccard(sh, other_sh)
        if score >= threshold and (best is None or score > best[1]):
            best = (other_id, score)
    return best


def _enforce_contiguous_history(decisions: list[Decision]) -> int:
    """Drop kept messages older than the newest dropped message; return tokens freed."""
    dropped_positions = [
        d.item.position for d in decisions if d.item.kind == "message" and not d.kept
    ]
    if not dropped_positions:
        return 0
    cut = max(dropped_positions)
    freed = 0
    for d in decisions:
        if d.item.kind == "message" and d.kept and not d.item.pinned and d.item.position < cut:
            freed += d.tokens
            d.status, d.tokens, d.text = "dropped", 0, ""
            d.reason = f"older than dropped message at position {cut}"
    return freed
