from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Interval:
    start: datetime
    end: datetime

    @property
    def minutes(self) -> float:
        return (self.end - self.start).total_seconds() / 60.0


def intersect(a: Interval, b: Interval) -> Interval | None:
    start = max(a.start, b.start)
    end = min(a.end, b.end)
    if end <= start:
        return None
    return Interval(start=start, end=end)


def subtract_interval(base: Interval, cut: Interval) -> list[Interval]:
    overlap = intersect(base, cut)
    if overlap is None:
        return [base]

    pieces: list[Interval] = []
    if base.start < overlap.start:
        pieces.append(Interval(start=base.start, end=overlap.start))
    if overlap.end < base.end:
        pieces.append(Interval(start=overlap.end, end=base.end))
    return pieces


def subtract_many(base: Interval, cuts: list[Interval]) -> list[Interval]:
    remaining = [base]
    for cut in cuts:
        next_remaining: list[Interval] = []
        for chunk in remaining:
            next_remaining.extend(subtract_interval(chunk, cut))
        remaining = next_remaining
        if not remaining:
            break
    return remaining


def state_intervals(
    start: datetime, end: datetime, initial: bool, transitions: list[tuple[datetime, bool]]
) -> list[Interval]:
    """Build positive-length intervals from time-ordered state transitions in UTC."""
    active = initial
    opened = start
    result = []
    for instant, new_state in transitions:
        if instant < start or instant > end or new_state == active:
            continue
        if active and instant > opened:
            result.append(Interval(opened, instant))
        if new_state:
            opened = instant
        active = new_state
    if active and end > opened:
        result.append(Interval(opened, end))
    return result


def overlap_intervals(left: list[Interval], right: list[Interval]) -> list[Interval]:
    """Intersect two sorted, disjoint interval series."""
    result = []
    i = j = 0
    while i < len(left) and j < len(right):
        overlap = intersect(left[i], right[j])
        if overlap:
            result.append(overlap)
        if left[i].end <= right[j].end:
            i += 1
        else:
            j += 1
    return result


def union_intervals(intervals: list[Interval]) -> list[Interval]:
    result: list[Interval] = []
    for interval in sorted(intervals, key=lambda item: item.start):
        if result and interval.start <= result[-1].end:
            result[-1] = Interval(result[-1].start, max(result[-1].end, interval.end))
        else:
            result.append(interval)
    return result
