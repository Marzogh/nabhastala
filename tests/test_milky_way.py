from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import numpy as np

from paa.compute.galactic_centre import GC, GC_AZ, ILLUM, MOON, SEPARATION, SUN
from paa.compute.milky_way import compute_milky_way_outputs, observing_rating
from paa.compute.sun_moon import BELOW_HORIZON, ObservingPolicy, build_dark_windows

BASE = datetime(2026, 7, 10, 18, tzinfo=UTC)


def time(hour):
    return BASE + timedelta(hours=hour)


def event(hour, field, threshold, direction):
    return {
        "timestamp_utc": time(hour).isoformat(),
        "field": field,
        "threshold": str(threshold),
        "direction": direction,
    }


class TestCircumstances:
    __test__ = False
    zone = ZoneInfo("UTC")

    def evaluate(self, seconds, _fields=None):
        hour = (np.array(seconds) - BASE.timestamp()) / 3600
        return {
            GC: 55 - (hour - 4) ** 2,
            GC_AZ: 100 + hour,
            MOON: np.zeros(len(hour)),
            ILLUM: np.full(len(hour), 0.7),
            SEPARATION: np.full(len(hour), 120),
        }


def test_windows_are_intersections_of_darkness_moon_down_and_gc_altitude():
    events = [
        event(-4, GC, 20, "rising"),
        event(-3, GC, 20, "falling"),  # wholly outside astronomical darkness
        event(-1, GC, 20, "rising"),  # partially overlaps the beginning of darkness
        event(0, SUN, -18, "falling"),
        event(2, MOON, -0.8392, "rising"),
        event(5, MOON, -0.8392, "falling"),
        event(8, GC, 20, "falling"),
        event(9, SUN, -18, "rising"),
    ]
    grid = SimpleNamespace(
        seconds=[time(-5).timestamp(), time(10).timestamp()],
        values={SUN: [10], MOON: [-20], GC: [0]},
        extrema={GC: [(time(4).timestamp(), 55, "maximum")]},
    )
    engine = TestCircumstances()
    policy = ObservingPolicy(-18, -0.8392, 60, BELOW_HORIZON, 0.25, 20, 25)
    solar, dark = build_dark_windows(2026, grid, engine, events, policy)
    rows, months = compute_milky_way_outputs(dark, grid, engine, events, policy)
    assert solar[0]["end_utc"] == time(9).isoformat()
    assert [(row["start_utc"], row["end_utc"]) for row in rows] == [
        (time(0).isoformat(), time(2).isoformat()),
        (time(5).isoformat(), time(8).isoformat()),
    ]
    assert [row["maximum_utc"] for row in rows] == [time(2).isoformat(), time(5).isoformat()]
    assert [row["max_altitude_deg"] for row in rows] == [51, 54]
    assert [row["rating"] for row in rows] == ["fair", "fair"]
    assert months[0]["excellent_altitude_count"] == 2
    assert months[0]["excellent_count"] == 0


def test_night_with_no_qualifying_gc_altitude():
    grid = SimpleNamespace(
        seconds=[time(-5).timestamp(), time(10).timestamp()],
        values={GC: [15]},
        extrema={GC: []},
    )
    policy = ObservingPolicy(-18, -0.8392, 60, BELOW_HORIZON, 0.25, 20, 25)
    rows, months = compute_milky_way_outputs(
        [{"date": "2026-07-10", "start_utc": time(0).isoformat(), "end_utc": time(9).isoformat()}],
        grid,
        TestCircumstances(),
        [],
        policy,
    )
    assert rows == months == []


def test_session_quality_thresholds():
    assert observing_rating(420, 60) == "excellent"
    assert observing_rating(419, 60) == "good"
    assert observing_rating(240, 45) == "good"
    assert observing_rating(120, 30) == "fair"
    assert observing_rating(119, 30) == "limited"
    assert observing_rating(420, 29.999) == "limited"
