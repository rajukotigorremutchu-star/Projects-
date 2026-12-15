"""Watermark-driven event-time aggregation with allowed lateness.

Events arrive in any order. The engine tracks a watermark, the point in event
time before which it assumes no more events will arrive:

    watermark = (largest event time seen so far) - max_delay

* A window is emitted once (``on_time``) when the watermark passes its end.
* An event for an already emitted window, arriving while the watermark is still
  before ``window.end + allowed_lateness``, updates the window and re-emits it
  (``late_update``) with the corrected totals.
* Once the watermark passes ``window.end + allowed_lateness`` the window state
  is discarded, and later events for it go to the ``dropped`` side output
  instead of being silently lost.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from winagg.windows import HoppingWindows, Window


@dataclass(frozen=True)
class Event:
    ts: int
    key: str
    value: float


@dataclass
class Aggregate:
    count: int = 0
    total: float = 0.0
    minimum: float = math.inf
    maximum: float = -math.inf

    def add(self, value: float) -> None:
        self.count += 1
        self.total += value
        self.minimum = min(self.minimum, value)
        self.maximum = max(self.maximum, value)

    @property
    def mean(self) -> float:
        return self.total / self.count if self.count else 0.0


@dataclass(frozen=True)
class Emission:
    key: str
    window: Window
    kind: str  # "on_time" or "late_update"
    trigger: str  # "watermark", "late_event" or "end_of_input"
    watermark: float
    count: int
    sum: float
    min: float
    max: float
    mean: float

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "window_start": self.window.start,
            "window_end": self.window.end,
            "kind": self.kind,
            "trigger": self.trigger,
            "watermark": None if math.isinf(self.watermark) else self.watermark,
            "count": self.count,
            "sum": round(self.sum, 6),
            "min": self.min,
            "max": self.max,
            "mean": round(self.mean, 6),
        }


@dataclass(frozen=True)
class Dropped:
    event: Event
    window: Window
    watermark: float
    reason: str


@dataclass
class Stats:
    events: int = 0
    on_time: int = 0
    late_updates: int = 0
    dropped: int = 0
    peak_open_windows: int = 0


@dataclass
class _State:
    agg: Aggregate = field(default_factory=Aggregate)
    fired: bool = False


class WindowAggregator:
    def __init__(self, windows: HoppingWindows, max_delay: int = 0, allowed_lateness: int = 0):
        if max_delay < 0 or allowed_lateness < 0:
            raise ValueError("max_delay and allowed_lateness must not be negative")
        self.windows = windows
        self.max_delay = max_delay
        self.allowed_lateness = allowed_lateness
        self.watermark: float = -math.inf
        self.stats = Stats()
        self.dropped: list[Dropped] = []
        self._state: dict[tuple[str, Window], _State] = {}

    def process(self, event: Event) -> list[Emission]:
        """Add one event; return the emissions it caused, in a stable order."""
        self.stats.events += 1
        out: list[Emission] = []
        for window in self.windows.assign(event.ts):
            if window.end + self.allowed_lateness <= self.watermark:
                reason = "window closed: watermark passed end + allowed lateness"
                self.dropped.append(Dropped(event, window, self.watermark, reason))
                self.stats.dropped += 1
                continue
            state = self._state.setdefault((event.key, window), _State())
            state.agg.add(event.value)
            if state.fired:
                out.append(self._emit(event.key, window, state, "late_update", "late_event"))
        self.stats.peak_open_windows = max(self.stats.peak_open_windows, len(self._state))
        new_watermark = event.ts - self.max_delay
        if new_watermark > self.watermark:
            out.extend(self.advance_watermark(new_watermark))
        return out

    def advance_watermark(self, watermark: float, trigger: str = "watermark") -> list[Emission]:
        """Move the watermark forward (never back), firing and purging windows."""
        if watermark <= self.watermark:
            return []
        self.watermark = watermark
        out = []
        for key, window in sorted(self._state, key=lambda kw: (kw[1].end, kw[1].start, kw[0])):
            state = self._state[(key, window)]
            if not state.fired and window.end <= watermark:
                state.fired = True
                out.append(self._emit(key, window, state, "on_time", trigger))
            if window.end + self.allowed_lateness <= watermark:
                del self._state[(key, window)]
        return out

    def flush(self) -> list[Emission]:
        """End of input: fire every window that has not been emitted yet."""
        return self.advance_watermark(math.inf, trigger="end_of_input")

    def run(self, events) -> list[Emission]:
        out: list[Emission] = []
        for event in events:
            out.extend(self.process(event))
        out.extend(self.flush())
        return out

    @property
    def open_windows(self) -> int:
        return len(self._state)

    def _emit(self, key: str, window: Window, state: _State, kind: str, trigger: str) -> Emission:
        if kind == "on_time":
            self.stats.on_time += 1
        else:
            self.stats.late_updates += 1
        agg = state.agg
        return Emission(key, window, kind, trigger, self.watermark,
                        agg.count, agg.total, agg.minimum, agg.maximum, agg.mean)
