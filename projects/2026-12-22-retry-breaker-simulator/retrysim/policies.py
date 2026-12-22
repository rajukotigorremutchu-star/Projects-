"""Backoff schedules, retry policies and a client-side retry budget.

Every random choice goes through a ``random.Random`` passed in by the caller,
so a simulation with a fixed seed is reproducible.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

BACKOFF_KINDS = ("none", "fixed", "exponential", "full_jitter", "decorrelated_jitter")


@dataclass(frozen=True)
class RetryPolicy:
    """How a client retries one logical request.

    max_attempts counts the first try, so ``max_attempts=1`` means no retries.
    Delays are in seconds. ``deadline`` bounds the whole request: no attempt
    starts after ``start + deadline``.
    """

    name: str
    max_attempts: int = 1
    backoff: str = "none"
    base: float = 0.1
    cap: float = 5.0
    deadline: float = 10.0
    budget_ratio: float | None = None  # retries allowed per first attempt; None = unlimited
    use_breaker: bool = False

    def __post_init__(self):
        if self.backoff not in BACKOFF_KINDS:
            raise ValueError(f"unknown backoff {self.backoff!r}; expected one of {BACKOFF_KINDS}")
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if self.base < 0 or self.cap < 0 or self.deadline <= 0:
            raise ValueError("base and cap must be >= 0 and deadline > 0")
        if self.budget_ratio is not None and self.budget_ratio < 0:
            raise ValueError("budget_ratio must be >= 0")

    def delay(self, retry_number: int, previous_delay: float, rng: random.Random) -> float:
        """Delay before retry ``retry_number`` (1 = first retry)."""
        if retry_number < 1:
            raise ValueError("retry_number starts at 1")
        if self.backoff == "none":
            return 0.0
        if self.backoff == "fixed":
            return min(self.cap, self.base)
        exp = min(self.cap, self.base * 2 ** (retry_number - 1))
        if self.backoff == "exponential":
            return exp
        if self.backoff == "full_jitter":
            return rng.uniform(0.0, exp)
        # decorrelated jitter: sleep = min(cap, uniform(base, previous * 3))
        prev = previous_delay if previous_delay > 0 else self.base
        return min(self.cap, rng.uniform(self.base, max(self.base, prev * 3)))

    @classmethod
    def from_dict(cls, d: dict) -> "RetryPolicy":
        allowed = set(cls.__dataclass_fields__)
        unknown = set(d) - allowed
        if unknown:
            raise ValueError(f"unknown policy fields: {sorted(unknown)}")
        return cls(**d)


class RetryBudget:
    """Token bucket that caps retries to a fraction of first attempts.

    Each first attempt deposits ``ratio`` tokens (up to ``max_tokens``); each
    retry spends one. This is the shape used by gRPC and Finagle retry
    budgets: under a full outage, retries add at most ``ratio`` extra load.
    """

    def __init__(self, ratio: float, max_tokens: float = 10.0, initial: float | None = None):
        self.ratio = ratio
        self.max_tokens = max_tokens
        self.tokens = max_tokens if initial is None else initial

    def on_first_attempt(self) -> None:
        self.tokens = min(self.max_tokens, self.tokens + self.ratio)

    def try_spend(self) -> bool:
        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return True
        return False
