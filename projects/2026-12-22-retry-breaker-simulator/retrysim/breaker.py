"""Count-window circuit breaker with closed, open and half-open states.

The clock is passed into every call, so the breaker works the same inside a
simulation as it would with ``time.monotonic()``.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

CLOSED, OPEN, HALF_OPEN = "closed", "open", "half_open"


@dataclass(frozen=True)
class BreakerConfig:
    window: int = 20  # last N completed calls considered
    min_calls: int = 10  # do not trip before this many calls are in the window
    failure_threshold: float = 0.5  # trip when failure rate >= this
    open_seconds: float = 5.0  # stay open this long before probing
    half_open_probes: int = 3  # probes allowed in half-open; all must succeed to close

    def __post_init__(self):
        if not 0 < self.failure_threshold <= 1:
            raise ValueError("failure_threshold must be in (0, 1]")
        if self.window < 1 or self.min_calls < 1 or self.min_calls > self.window:
            raise ValueError("need 1 <= min_calls <= window")
        if self.half_open_probes < 1 or self.open_seconds <= 0:
            raise ValueError("half_open_probes >= 1 and open_seconds > 0")


class CircuitBreaker:
    def __init__(self, config: BreakerConfig | None = None):
        self.config = config or BreakerConfig()
        self.state = CLOSED
        self._results: deque[bool] = deque(maxlen=self.config.window)
        self._opened_at = 0.0
        self._probes_in_flight = 0
        self._probe_successes = 0
        self.transitions: list[tuple[float, str, str]] = []

    def _move(self, now: float, new_state: str) -> None:
        self.transitions.append((now, self.state, new_state))
        self.state = new_state

    def allow(self, now: float) -> bool:
        """Ask permission to send a call at time ``now``."""
        if self.state == OPEN:
            if now - self._opened_at < self.config.open_seconds:
                return False
            self._move(now, HALF_OPEN)
            self._probes_in_flight = 0
            self._probe_successes = 0
        if self.state == HALF_OPEN:
            if self._probes_in_flight >= self.config.half_open_probes:
                return False
            self._probes_in_flight += 1
            return True
        return True

    def record(self, now: float, success: bool) -> None:
        """Report the outcome of a call that ``allow`` let through."""
        if self.state == HALF_OPEN:
            if not success:
                self._trip(now)
                return
            self._probe_successes += 1
            if self._probe_successes >= self.config.half_open_probes:
                self._results.clear()
                self._move(now, CLOSED)
            return
        if self.state == OPEN:
            return  # late result from a call sent before the trip
        self._results.append(success)
        if len(self._results) >= self.config.min_calls:
            failures = self._results.count(False)
            if failures / len(self._results) >= self.config.failure_threshold:
                self._trip(now)

    def _trip(self, now: float) -> None:
        self._opened_at = now
        self._results.clear()
        self._move(now, OPEN)

    def failure_rate(self) -> float:
        if not self._results:
            return 0.0
        return self._results.count(False) / len(self._results)
