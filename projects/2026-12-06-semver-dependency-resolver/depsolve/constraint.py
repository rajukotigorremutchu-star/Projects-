"""Version range expressions.

Grammar (npm/cargo flavoured):
    range      := alternative ("||" alternative)*
    alternative:= comparator ((","|" ") comparator)*
    comparator := "*" | op? partial
    op         := "^" | "~" | ">=" | "<=" | ">" | "<" | "=" | "=="
    partial    := major ("." minor ("." patch prerelease?)?)?   (x / * allowed as wildcards)

Prereleases only satisfy a range when one comparator in the matching
alternative names a prerelease of the same major.minor.patch (npm's rule),
so `^1.2.0` never silently picks `1.3.0-beta.1`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from depsolve.version import Version, VersionError

_COMPARATOR = re.compile(r"^(\^|~|>=|<=|>|<|==|=)?\s*(.+)$")
_PARTIAL = re.compile(r"^v?(\d+|[xX*])(?:\.(\d+|[xX*]))?(?:\.(\d+|[xX*])(-[0-9A-Za-z.-]+)?)?$")


class ConstraintError(ValueError):
    """Raised when a range expression cannot be parsed."""


@dataclass(frozen=True)
class Bound:
    op: str  # one of >=, >, <, <=
    version: Version

    def allows(self, v: Version) -> bool:
        if self.op == ">=":
            return v >= self.version
        if self.op == ">":
            return v > self.version
        if self.op == "<":
            return v < self.version
        return v <= self.version

    def __str__(self) -> str:
        return f"{self.op}{self.version}"


def _is_wild(part: str | None) -> bool:
    return part is None or part in ("x", "X", "*")


def _expand(op: str, text: str) -> list[Bound]:
    """Turn one comparator into a list of primitive bounds (all must hold)."""
    if text in ("*", "x", "X"):
        return []
    m = _PARTIAL.match(text)
    if not m:
        raise ConstraintError(f"bad version in constraint: {text!r}")
    ma, mi, pa, pre = m.groups()
    if _is_wild(ma):
        return []
    major = int(ma)
    if _is_wild(mi):
        lo, hi = Version(major, 0, 0), Version(major + 1, 0, 0)
        precision = 1
    elif _is_wild(pa):
        lo, hi = Version(major, int(mi), 0), Version(major, int(mi) + 1, 0)
        precision = 2
    else:
        try:
            lo = Version.parse(f"{major}.{mi}.{pa}{pre or ''}")
        except VersionError as exc:
            raise ConstraintError(str(exc)) from exc
        hi = None
        precision = 3

    if op == "^":
        if precision == 3:
            if lo.major > 0:
                hi = lo.bump_major()
            elif lo.minor > 0:
                hi = lo.bump_minor()
            else:
                hi = lo.bump_patch()
        elif precision == 2 and lo.major == 0:
            hi = lo.bump_minor()
        elif precision == 2:
            hi = lo.bump_major()
        return [Bound(">=", lo), Bound("<", hi)]
    if op == "~":
        if precision == 3:
            hi = lo.bump_minor()
        return [Bound(">=", lo), Bound("<", hi)]
    if op in ("", "=", "=="):
        if precision == 3:
            return [Bound(">=", lo), Bound("<=", lo)]
        return [Bound(">=", lo), Bound("<", hi)]
    if op == ">=":
        return [Bound(">=", lo)]
    if op == "<":
        return [Bound("<", lo)]
    if op == ">":
        return [Bound(">=", hi)] if precision < 3 else [Bound(">", lo)]
    if op == "<=":
        return [Bound("<", hi)] if precision < 3 else [Bound("<=", lo)]
    raise ConstraintError(f"unknown operator {op!r}")


@dataclass(frozen=True)
class Constraint:
    """A union (||) of intersections of bounds."""

    source: str
    alternatives: tuple[tuple[Bound, ...], ...]

    @classmethod
    def parse(cls, text: str) -> "Constraint":
        source = text.strip()
        if not source:
            source = "*"
        alts: list[tuple[Bound, ...]] = []
        for alt in source.split("||"):
            tokens = [t for t in re.split(r"[,\s]+", _join_ops(alt.strip())) if t]
            if not tokens:
                raise ConstraintError(f"empty alternative in {text!r}")
            bounds: list[Bound] = []
            for tok in tokens:
                m = _COMPARATOR.match(tok)
                if not m:
                    raise ConstraintError(f"bad comparator {tok!r}")
                bounds.extend(_expand(m.group(1) or "", m.group(2)))
            alts.append(tuple(bounds))
        return cls(source, tuple(alts))

    def allows(self, v: Version) -> bool:
        return any(self._alt_allows(alt, v) for alt in self.alternatives)

    @staticmethod
    def _alt_allows(alt: tuple[Bound, ...], v: Version) -> bool:
        if not all(b.allows(v) for b in alt):
            return False
        if v.is_prerelease:
            return any(b.version.is_prerelease and b.version.release_tuple() == v.release_tuple()
                       for b in alt)
        return True

    def filter(self, versions) -> list[Version]:
        """Allowed versions, newest first."""
        return sorted((v for v in versions if self.allows(v)), reverse=True)

    def __str__(self) -> str:
        return self.source


def _join_ops(alt: str) -> str:
    # Allow ">= 1.2.0" by gluing operators to the following version token.
    return re.sub(r"(\^|~|>=|<=|==|>|<|=)\s+", r"\1", alt)
