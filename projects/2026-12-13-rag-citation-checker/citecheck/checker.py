"""Per-sentence verdicts and an overall report for one answer.

Verdicts, in the order they are decided:

skipped            fewer than ``min_content_tokens`` content words (e.g. "Here is
                   what I found."); not counted either way.
uncited            no citation marker; the best source is still reported as a hint.
invalid_citation   every cited id is unknown.
unsupported        best cited window scores below ``weak_threshold``.
number_mismatch    the claim has a number the best cited window does not contain.
negation_mismatch  negation on one side only (claim says "not", source does not,
                   or the reverse).
supported          score at or above ``supported_threshold``.
weak               in between; a warning, not a failure.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from citecheck.support import Evidence, rank_sources
from citecheck.text import Sentence, content_tokens, parse_answer

FAILING = frozenset({"unsupported", "invalid_citation", "number_mismatch", "negation_mismatch"})
VERDICTS = (
    "supported",
    "weak",
    "unsupported",
    "number_mismatch",
    "negation_mismatch",
    "invalid_citation",
    "uncited",
    "skipped",
)


@dataclass(frozen=True)
class Policy:
    supported_threshold: float = 0.6
    weak_threshold: float = 0.35
    min_content_tokens: int = 3
    require_citations: bool = True
    window_size: int = 2

    def __post_init__(self) -> None:
        if not 0 <= self.weak_threshold <= self.supported_threshold <= 1:
            raise ValueError("need 0 <= weak_threshold <= supported_threshold <= 1")
        if self.window_size < 1:
            raise ValueError("window_size must be at least 1")


@dataclass(frozen=True)
class SentenceResult:
    sentence: Sentence
    verdict: str
    reason: str
    evidence: Evidence | None = None
    unknown_citations: tuple[str, ...] = ()
    suggestion: str | None = None

    def to_dict(self) -> dict:
        return {
            "index": self.sentence.index,
            "text": self.sentence.text,
            "citations": list(self.sentence.citations),
            "verdict": self.verdict,
            "reason": self.reason,
            "evidence": self.evidence.to_dict() if self.evidence else None,
            "unknown_citations": list(self.unknown_citations),
            "suggestion": self.suggestion,
        }


@dataclass
class Report:
    name: str
    results: list[SentenceResult] = field(default_factory=list)
    policy: Policy = field(default_factory=Policy)

    @property
    def counts(self) -> dict[str, int]:
        c = Counter(r.verdict for r in self.results)
        return {v: c.get(v, 0) for v in VERDICTS}

    @property
    def checked(self) -> int:
        return sum(1 for r in self.results if r.verdict != "skipped")

    @property
    def groundedness(self) -> float:
        """Share of checked sentences that are supported (weak counts half)."""
        if not self.checked:
            return 0.0
        c = self.counts
        return (c["supported"] + 0.5 * c["weak"]) / self.checked

    @property
    def passed(self) -> bool:
        c = self.counts
        if any(c[v] for v in FAILING):
            return False
        if self.policy.require_citations and c["uncited"]:
            return False
        return self.checked > 0

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "passed": self.passed,
            "groundedness": round(self.groundedness, 3),
            "counts": self.counts,
            "sentences": [r.to_dict() for r in self.results],
        }


def _judge(sentence: Sentence, sources: dict[str, str], policy: Policy) -> SentenceResult:
    if len(set(content_tokens(sentence.text))) < policy.min_content_tokens:
        return SentenceResult(sentence, "skipped", "too few content words to check")

    ranked_all = rank_sources(sentence.text, sources, policy.window_size)
    best_any = ranked_all[0] if ranked_all else None

    if not sentence.citations:
        hint = None
        if best_any and best_any.score >= policy.supported_threshold:
            hint = f"cite {best_any.source_id} (score {best_any.score:.2f})"
        return SentenceResult(sentence, "uncited", "no citation", best_any, suggestion=hint)

    valid = [c for c in sentence.citations if c in sources]
    unknown = tuple(c for c in sentence.citations if c not in sources)
    if not valid:
        return SentenceResult(
            sentence, "invalid_citation", f"unknown source id(s): {', '.join(unknown)}",
            best_any, unknown,
        )

    cited = [e for e in ranked_all if e.source_id in valid]
    ev = cited[0]
    suggestion = None
    if (
        best_any is not None
        and best_any.source_id not in valid
        and best_any.score >= policy.supported_threshold
        and best_any.score - ev.score >= 0.2
    ):
        suggestion = f"better supported by {best_any.source_id} (score {best_any.score:.2f}); wrong citation?"

    if ev.score < policy.weak_threshold:
        verdict, reason = "unsupported", f"best cited score {ev.score:.2f} < {policy.weak_threshold:.2f}"
    elif ev.missing_numbers:
        verdict, reason = "number_mismatch", f"number(s) not in source: {', '.join(ev.missing_numbers)}"
    elif ev.negation_mismatch:
        verdict, reason = "negation_mismatch", "negation appears in only one of claim and source"
    elif ev.score >= policy.supported_threshold:
        verdict, reason = "supported", f"score {ev.score:.2f} from {ev.source_id}"
    else:
        verdict, reason = "weak", f"score {ev.score:.2f} from {ev.source_id} is below {policy.supported_threshold:.2f}"
    return SentenceResult(sentence, verdict, reason, ev, unknown, suggestion)


def check_answer(answer: str, sources: dict[str, str], policy: Policy | None = None, name: str = "answer") -> Report:
    """Check every sentence of ``answer`` against the sources it cites."""
    policy = policy or Policy()
    report = Report(name=name, policy=policy)
    for sentence in parse_answer(answer):
        report.results.append(_judge(sentence, sources, policy))
    return report
