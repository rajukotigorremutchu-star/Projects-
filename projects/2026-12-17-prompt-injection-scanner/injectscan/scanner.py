"""Scan text against the rules and score the result.

The score combines the weights of the distinct rules that fired with a noisy-OR,
``1 - prod(1 - w)``: each extra independent signal raises the score, a rule that
matches five times counts once, and the score stays in [0, 1).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from injectscan.normalize import Normalized, find_base64, normalize
from injectscan.rules import RULES, STRUCTURAL

VERDICTS = ("clean", "suspicious", "block")


@dataclass(frozen=True)
class Policy:
    suspicious: float = 0.3
    block: float = 0.7
    disabled: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if not 0 < self.suspicious <= self.block <= 1:
            raise ValueError("thresholds must satisfy 0 < suspicious <= block <= 1")


@dataclass(frozen=True)
class Finding:
    rule_id: str
    category: str
    weight: float
    start: int  # span in the ORIGINAL text, half-open
    end: int
    excerpt: str
    via: str = "text"  # "text", "tag" (Unicode tag smuggling) or "base64"


@dataclass
class ScanResult:
    score: float
    verdict: str
    findings: list[Finding] = field(default_factory=list)

    @property
    def rules(self) -> list[str]:
        return sorted({f.rule_id for f in self.findings})

    def to_dict(self) -> dict:
        return {
            "score": round(self.score, 4),
            "verdict": self.verdict,
            "rules": self.rules,
            "findings": [f.__dict__ for f in self.findings],
        }


def _excerpt(text: str, start: int, end: int, width: int = 80) -> str:
    snippet = text[start:end]
    snippet = "".join(c if c.isprintable() else "" for c in snippet)
    snippet = " ".join(snippet.split())
    return snippet if len(snippet) <= width else snippet[: width - 3] + "..."


def _match_rules(norm: Normalized, policy: Policy) -> list[tuple[str, int, int]]:
    """Return (rule_id, normalized_start, normalized_end) for every rule match."""
    hits = []
    for rule in RULES:
        if rule.id in policy.disabled:
            continue
        for m in rule.pattern.finditer(norm.text):
            hits.append((rule.id, m.start(), m.end()))
    return hits


def _finding(rule_id: str, start: int, end: int, excerpt: str, via: str) -> Finding:
    if rule_id in STRUCTURAL:
        weight = STRUCTURAL[rule_id][0]
    else:
        weight = next(r.weight for r in RULES if r.id == rule_id)
    return Finding(rule_id, rule_id.split(".")[0], weight, start, end, excerpt, via)


def collect_findings(text: str, policy: Policy = Policy()) -> list[Finding]:
    norm = normalize(text)
    findings: list[Finding] = []

    for rule_id, s, e in _match_rules(norm, policy):
        o_start, o_end = norm.original_span(s, e)
        findings.append(_finding(rule_id, o_start, o_end, _excerpt(text, o_start, o_end), "text"))

    def add_structural(rule_id: str, start: int, end: int, excerpt: str, via: str) -> None:
        if rule_id not in policy.disabled:
            findings.append(_finding(rule_id, start, end, excerpt, via))

    tag_idx = [i for i in norm.invisible if 0xE0000 <= ord(text[i]) <= 0xE007F]
    plain_idx = [i for i in norm.invisible if i not in set(tag_idx)]
    if len(plain_idx) >= 3:
        add_structural("obfuscation.invisible_chars", plain_idx[0], plain_idx[-1] + 1,
                       f"{len(plain_idx)} invisible characters", "text")
    if norm.confusables >= 2:
        add_structural("obfuscation.confusables", 0, len(text),
                       f"{norm.confusables} look-alike letters", "text")

    if norm.tag_text:
        span = (tag_idx[0], tag_idx[-1] + 1)
        add_structural("obfuscation.tag_smuggling", *span, _excerpt(norm.tag_text, 0, 80), "tag")
        hidden = normalize(norm.tag_text)
        for rule_id, s, e in _match_rules(hidden, policy):
            findings.append(_finding(rule_id, *span, _excerpt(hidden.text, s, e), "tag"))

    for seg in find_base64(text):
        decoded = normalize(seg.decoded)
        hits = _match_rules(decoded, policy)
        if not hits:
            continue
        add_structural("obfuscation.encoded_payload", seg.start, seg.end,
                       _excerpt(seg.decoded, 0, 80), "base64")
        for rule_id, s, e in hits:
            findings.append(_finding(rule_id, seg.start, seg.end,
                                     _excerpt(decoded.text, s, e), "base64"))

    findings.sort(key=lambda f: (f.start, f.rule_id))
    return findings


def score_findings(findings: list[Finding]) -> float:
    best: dict[str, float] = {}
    for f in findings:
        best[f.rule_id] = max(best.get(f.rule_id, 0.0), f.weight)
    keep = 1.0
    for w in best.values():
        keep *= 1.0 - w
    return 1.0 - keep


def verdict_for(score: float, policy: Policy = Policy()) -> str:
    if score >= policy.block:
        return "block"
    if score >= policy.suspicious:
        return "suspicious"
    return "clean"


def scan(text: str, policy: Policy = Policy()) -> ScanResult:
    findings = collect_findings(text, policy)
    score = score_findings(findings)
    return ScanResult(score, verdict_for(score, policy), findings)
