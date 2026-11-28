from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
from skyfield import almanac

from paa.compute.dark_windows import Interval, overlap_intervals, state_intervals, union_intervals
from paa.compute.galactic_centre import (
    ILLUM,
    MOON,
    SOLAR_TWILIGHT,
    SUN,
    Circumstances,
    SampleGrid,
    local_noon,
    observing_date,
    utc_at,
)
from paa.models import Site

BELOW_HORIZON = "moon_below_horizon"
BELOW_OR_FAINT = "moon_below_or_faint"
DARK_FIELDS = ("date", "start_local", "end_local", "duration_minutes", "start_utc", "end_utc")
MOON_DARK_FIELDS = (*DARK_FIELDS, "moon_illumination_fraction", "lunar_policy")


@dataclass(frozen=True)
class ObservingPolicy:
    sun_altitude: float
    moon_horizon: float
    minimum_dark_minutes: float
    lunar_policy: str
    maximum_illumination: float
    useful_altitude: float
    excellent_altitude: float

    @classmethod
    def from_config(cls, config: dict):
        darkness = config.get("darkness", {})
        moon = config.get("moon", {})
        milky = config.get("milky_way", {})
        name = darkness.get("twilight", "astronomical")
        if name not in SOLAR_TWILIGHT and name != "custom":
            raise ValueError(f"Unknown twilight convention {name!r}")
        expected = SOLAR_TWILIGHT.get(name)
        solar = float(darkness.get("sun_altitude_deg", expected))
        if expected is not None and solar != expected:
            raise ValueError(f"{name} twilight uses {expected:g}°; select custom for {solar:g}°")
        lunar = moon.get("observing_policy")
        if lunar is None:
            lunar = BELOW_HORIZON if moon.get("require_moon_below_horizon") else BELOW_OR_FAINT
        policy = cls(
            solar,
            float(config.get("ephemeris", {}).get("moon_horizon_deg", -0.8392)),
            float(darkness.get("min_dark_window_minutes", 60)),
            lunar,
            float(moon.get("max_illumination_for_dark_imaging", 0.25)),
            float(milky.get("useful_altitude_deg", 20)),
            float(milky.get("excellent_altitude_deg", 25)),
        )
        if (
            lunar not in {BELOW_HORIZON, BELOW_OR_FAINT}
            or not 0 <= policy.maximum_illumination <= 1
            or not -90 < solar < 0
            or not -90 < policy.moon_horizon < 90
            or not 0 <= policy.minimum_dark_minutes <= 1440
            or not -90 < policy.useful_altitude <= policy.excellent_altitude <= 90
        ):
            raise ValueError(f"Invalid observing policy: {policy}")
        return policy


def generate_sun_moon_tables(
    year: int,
    site: Site,
    ephemeris_rows: list[dict],
    engine: Circumstances | None = None,
) -> tuple[list[dict], list[dict], list[dict]]:
    """Preserve civil-date tables; add the actual next dawn for each evening."""
    zone = ZoneInfo(site.timezone)
    names = {f"{twilight}_{event}" for twilight in SOLAR_TWILIGHT for event in ("dawn", "dusk")}
    by_date: dict[str, dict] = {}
    for row in ephemeris_rows:
        name = row.get("event", row.get("event_type"))
        if row.get("object_id") == "moon" and name in {"rise", "set"}:
            name = f"moon{name}"
        elif row.get("object_id", "sun") != "sun":
            continue
        if name not in names | {"moonrise", "moonset"}:
            continue
        instant = row.get("timestamp_local", row.get("event_time_local"))
        day = datetime.fromisoformat(instant).date().isoformat()
        by_date.setdefault(day, {}).setdefault(name, instant)

    first = date(year, 1, 1)
    days = [first + timedelta(days=i) for i in range((date(year + 1, 1, 1) - first).days)]
    twilight_rows, phase_rows, moon_rows = [], [], []
    if engine is not None:
        seconds = np.array([local_noon(day, zone).timestamp() for day in days])
        phases = almanac.moon_phase(engine.kernel, engine.time(seconds)).degrees * (28 / 360)
        illumination = engine.evaluate(seconds, (ILLUM,))[ILLUM]
        phase_rows = [
            {
                "date": day.isoformat(),
                "moon_phase_index": round(float(phase), 8),
                "moon_illumination_fraction": round(float(fraction), 9),
            }
            for day, phase, fraction in zip(days, phases, illumination, strict=True)
        ]
    for day in days:
        key = day.isoformat()
        events = by_date.get(key, {})
        tomorrow = by_date.get((day + timedelta(days=1)).isoformat(), {})
        twilight = {"date": key}
        for name in ("astronomical", "civil", "nautical"):
            twilight[f"dusk_{name}_local"] = events.get(f"{name}_dusk", "")
            twilight[f"dawn_{name}_local"] = events.get(f"{name}_dawn", "")
            twilight[f"following_dawn_{name}_local"] = tomorrow.get(f"{name}_dawn", "")
        twilight_rows.append(twilight)
        moon_rows.append(
            {
                "date": key,
                "moonrise_local": events.get("moonrise", ""),
                "moonset_local": events.get("moonset", ""),
            }
        )
    return twilight_rows, phase_rows, moon_rows


def threshold_intervals(
    grid: SampleGrid,
    engine: Circumstances,
    events: list[dict],
    field: str,
    threshold: float,
    *,
    above: bool,
    published: bool = False,
) -> list[Interval]:
    if published:
        crossings = [
            (datetime.fromisoformat(row["timestamp_utc"]).timestamp(), row["direction"] == "rising")
            for row in events
            if row["field"] == field and row["threshold"] and float(row["threshold"]) == threshold
        ]
    else:
        crossings = grid.crossings(engine, field, threshold)
    start, stop = utc_at(grid.seconds[0]), utc_at(grid.seconds[-1])
    is_above = grid.values[field][0] > threshold
    return state_intervals(
        start,
        stop,
        bool(is_above) == above,
        [(utc_at(instant), rising == above) for instant, rising in crossings],
    )


def by_observing_night(
    intervals: list[Interval], year: int, zone: ZoneInfo
) -> list[tuple[str, Interval]]:
    first = date(year, 1, 1)
    last = date(year + 1, 1, 1)
    result = []
    for interval in intervals:
        day = max(first, observing_date(interval.start.astimezone(zone)))
        while day < last:
            lower = local_noon(day, zone)
            if lower >= interval.end:
                break
            upper = local_noon(day + timedelta(days=1), zone)
            start, end = max(lower, interval.start), min(upper, interval.end)
            if start < end:
                result.append((day.isoformat(), Interval(start, end)))
            day += timedelta(days=1)
    return result


def interval_row(day: str, interval: Interval, zone: ZoneInfo) -> dict:
    return {
        "date": day,
        "start_local": interval.start.astimezone(zone).isoformat(),
        "end_local": interval.end.astimezone(zone).isoformat(),
        "duration_minutes": round(interval.minutes, 7),
        "start_utc": interval.start.isoformat(),
        "end_utc": interval.end.isoformat(),
    }


def build_dark_windows(
    year: int,
    grid: SampleGrid,
    engine: Circumstances,
    events: list[dict],
    policy: ObservingPolicy,
) -> tuple[list[dict], list[dict]]:
    dark = threshold_intervals(
        grid,
        engine,
        events,
        SUN,
        policy.sun_altitude,
        above=False,
        published=policy.sun_altitude in SOLAR_TWILIGHT.values(),
    )
    below = threshold_intervals(
        grid, engine, events, MOON, policy.moon_horizon, above=False, published=True
    )
    lunar = below
    if policy.lunar_policy == BELOW_OR_FAINT:
        faint = threshold_intervals(
            grid, engine, events, ILLUM, policy.maximum_illumination, above=False
        )
        lunar = union_intervals([*below, *faint])
    selected = [
        (day, interval)
        for day, interval in by_observing_night(overlap_intervals(dark, lunar), year, engine.zone)
        if interval.minutes >= policy.minimum_dark_minutes
    ]
    midpoints = [(span.start.timestamp() + span.end.timestamp()) / 2 for _, span in selected]
    illumination = engine.evaluate(midpoints, (ILLUM,))[ILLUM]
    return (
        [
            interval_row(day, span, engine.zone)
            for day, span in by_observing_night(dark, year, engine.zone)
        ],
        [
            {
                **interval_row(day, span, engine.zone),
                "moon_illumination_fraction": round(float(fraction), 9),
                "lunar_policy": policy.lunar_policy,
            }
            for (day, span), fraction in zip(selected, illumination, strict=True)
        ],
    )


def _moon_below_horizon_intervals(
    base: Interval, events: list[tuple[datetime, str]]
) -> list[Interval]:
    """Find Moon-down portions of a bounded interval from its rise/set sequence."""
    start, end = base.start.astimezone(UTC), base.end.astimezone(UTC)
    sequence = sorted((instant.astimezone(UTC), kind) for instant, kind in events)
    previous = [kind for instant, kind in sequence if instant < start]
    if not sequence:
        return []
    initially_down = previous[-1] == "set" if previous else sequence[0][1] == "rise"
    return state_intervals(
        start, end, initially_down, [(instant, kind == "set") for instant, kind in sequence]
    )
