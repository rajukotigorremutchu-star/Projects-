"""Window assignment for tumbling and hopping (sliding) event-time windows.

Times are integer seconds (for example Unix epoch seconds). A window covers the
half-open interval [start, end): an event exactly at ``end`` belongs to the
next window.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, order=True)
class Window:
    start: int
    end: int

    def __post_init__(self) -> None:
        if self.end <= self.start:
            raise ValueError(f"window end {self.end} must be after start {self.start}")

    def contains(self, ts: int) -> bool:
        return self.start <= ts < self.end


@dataclass(frozen=True)
class HoppingWindows:
    """Windows of ``size`` seconds starting every ``slide`` seconds.

    Window starts are aligned to ``offset`` (start = offset + k * slide), so with
    the default offset of 0 and epoch seconds, hourly windows start on the hour.
    """

    size: int
    slide: int
    offset: int = 0

    def __post_init__(self) -> None:
        if self.size <= 0:
            raise ValueError("window size must be positive")
        if self.slide <= 0:
            raise ValueError("window slide must be positive")
        if self.slide > self.size:
            raise ValueError("slide larger than size would leave gaps between windows")

    def assign(self, ts: int) -> list[Window]:
        """All windows containing ``ts``, oldest start first."""
        last_start = ts - ((ts - self.offset) % self.slide)
        starts = []
        start = last_start
        while start + self.size > ts:
            starts.append(start)
            start -= self.slide
        return [Window(s, s + self.size) for s in reversed(starts)]

    def describe(self) -> str:
        if self.slide == self.size:
            return f"tumbling {self.size}s"
        return f"hopping {self.size}s every {self.slide}s"


def tumbling(size: int, offset: int = 0) -> HoppingWindows:
    """Non-overlapping windows: every event lands in exactly one window."""
    return HoppingWindows(size=size, slide=size, offset=offset)


def hopping(size: int, slide: int, offset: int = 0) -> HoppingWindows:
    """Overlapping windows: every event lands in ``ceil(size / slide)`` windows."""
    return HoppingWindows(size=size, slide=slide, offset=offset)
