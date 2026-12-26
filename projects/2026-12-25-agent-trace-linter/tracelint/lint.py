"""Run every rule over every run and summarize the result."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from tracelint.rules import RULES, SEVERITY_RANK, Config, Finding, run_usage
from tracelint.trace import LoadError, Run


@dataclass
class Report:
    runs: list[Run]
    findings: list[Finding]
    load_errors: list[LoadError]
    usage: dict[str, dict[str, float]] = field(default_factory=dict)

    def counts(self) -> dict[str, int]:
        c = Counter(f.severity for f in self.findings)
        return {"error": c.get("error", 0), "warning": c.get("warning", 0),
                "load_error": len(self.load_errors)}

    def by_rule(self) -> dict[str, int]:
        return dict(sorted(Counter(f"{f.rule} {f.name}" for f in self.findings).items()))

    def clean_runs(self) -> list[str]:
        flagged = {f.run_id for f in self.findings}
        return [r.run_id for r in self.runs if r.run_id not in flagged]

    def worst_severity(self) -> str | None:
        if self.load_errors:
            return "error"
        if not self.findings:
            return None
        return max((f.severity for f in self.findings), key=SEVERITY_RANK.__getitem__)

    def as_dict(self) -> dict[str, Any]:
        return {
            "runs": len(self.runs),
            "clean_runs": self.clean_runs(),
            "counts": self.counts(),
            "by_rule": self.by_rule(),
            "usage": self.usage,
            "load_errors": [{"line": e.line, "message": e.message} for e in self.load_errors],
            "findings": [f.as_dict() for f in self.findings],
        }


def lint_runs(runs: list[Run], config: Config | None = None,
              load_errors: list[LoadError] | None = None,
              disabled: set[str] | None = None) -> Report:
    config = config or Config()
    disabled = disabled or set()
    findings: list[Finding] = []
    usage = {}
    for run in runs:
        for rule in RULES:
            findings.extend(f for f in rule(run, config)
                            if f.rule not in disabled and f.name not in disabled)
        usage[run.run_id] = run_usage(run, config)
    findings.sort(key=lambda f: (f.run_id, f.seq if f.seq is not None else -1, f.rule))
    return Report(runs=runs, findings=findings, load_errors=list(load_errors or []), usage=usage)


def should_fail(report: Report, fail_on: str) -> bool:
    """``fail_on`` is ``error``, ``warning`` or ``never``."""
    if fail_on == "never":
        return False
    worst = report.worst_severity()
    return worst is not None and SEVERITY_RANK[worst] >= SEVERITY_RANK[fail_on]
