"""Build lightweight Today summaries from validated edition data."""

from __future__ import annotations

import csv
import json
from bisect import bisect_right
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TWILIGHT = ("civil", "nautical", "astronomical")


def _rows(data: Path, name: str) -> list[dict[str, str]]:
    path = data / f"{name}.csv"
    if not path.is_file():
        return []
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _group(rows, key):
    result = defaultdict(list)
    for row in rows:
        if row.get(key):
            result[row[key]].append(row)
    return result


def _instant(value):
    if value:
        date_time = datetime.fromisoformat(value)
        if date_time.utcoffset() is not None:
            return round(date_time.timestamp() * 1000)
    return None


def _finite(value):
    return float(value) if value else None


def _window(row):
    start, end = (_instant(row.get(field)) for field in ("start_local", "end_local"))
    return [start, end] if start is not None and end is not None and start < end else None


def moon_below(windows: list[list[int]], events: list[tuple[int, bool]]) -> list[list[int]]:
    """Clip each dark interval to refined Moon-set/Moon-rise crossings."""
    if not events:
        return []
    times = [t for t, _ in events]
    result = []
    for start, end in windows:
        index = bisect_right(times, start)
        # A recorded crossing either side establishes which side of the horizon we start on.
        below = not events[index - 1][1] if index else events[0][1]
        cursor = start
        for instant, rising in events[index:bisect_right(times, end)]:
            if below and cursor < instant:
                result.append([cursor, instant])
            cursor, below = instant, not rising
        if below and cursor < end:
            result.append([cursor, end])
    return result


def write_night_summaries(edition: Path, zone: ZoneInfo) -> bool:
    data = edition / "data"
    twilight = _rows(data, "sun_twilight")
    if not twilight:
        return False
    lunar = _rows(data, "galactic_centre_events")
    moon_events = sorted((instant, row["event"] == "moonrise") for row in lunar
                         if row.get("event") in ("moonrise", "moonset")
                         and (instant := _instant(row.get("timestamp_local"))) is not None)
    if not moon_events:
        moon_events = sorted(
            (instant, key == "moonrise_local") for row in _rows(data, "moonrise_moonset")
            for key in ("moonrise_local", "moonset_local")
            if (instant := _instant(row.get(key))) is not None
        )
    phases = {row["date"]: row for row in _rows(data, "moon_phase")}
    solar = _group(_rows(data, "solar_dark_windows"), "date")
    galactic = _group(_rows(data, "milky_way_windows"), "date")
    planets = _group(_rows(data, "planet_observing_nights"), "observing_date")
    by_day = {row["date"]: row for row in twilight}
    months = defaultdict(dict)
    for stamp, row in by_day.items():
        day = date.fromisoformat(stamp)
        following = day + timedelta(days=1)
        next_day = following.isoformat()
        dusk = [_instant(row.get(f"dusk_{level}_local")) for level in TWILIGHT]
        dawn = [
            _instant(row.get(f"following_dawn_{level}_local") or
                     by_day.get(next_day, {}).get(f"dawn_{level}_local"))
            for level in TWILIGHT
        ]
        span_start = _instant(datetime.combine(day, time(12), zone).isoformat())
        span_end = _instant(datetime.combine(following, time(12), zone).isoformat())
        # The approved twilight plot normally spans 18:00 to 06:00 local. Expand for early dusk
        # or late dawn, within the actual UTC night, including DST.
        plot_start = min(
            _instant(datetime.combine(day, time(18), zone).isoformat()),
            *(t or span_end for t in dusk),
        )
        plot_end = max(
            _instant(datetime.combine(following, time(6), zone).isoformat()),
            *(t or span_start for t in dawn),
        )
        dark = [window for x in solar[stamp] if (window := _window(x)) is not None]
        if not dark and dusk[-1] is not None and dawn[-1] is not None:
            dark = [[dusk[-1], dawn[-1]]]
        phase = phases.get(stamp, {})
        night_events = moon_events[bisect_right(moon_events, (span_start, False)):
                                  bisect_right(moon_events, (span_end, False))]
        months[stamp[:7]][stamp] = {
            "span": [span_start, span_end],
            "plot": [plot_start, plot_end],
            "dusk": dusk,
            "dawn": dawn,
            "dark": dark,
            "moonFree": moon_below(dark, moon_events) if moon_events else None,
            "moonEvents": night_events,
            "phase": [_finite(phase.get("moon_illumination_fraction")),
                      _finite(phase.get("moon_phase_index"))],
            "gc": [
                [*window, _instant(x.get("maximum_local")), _finite(x.get("max_altitude_deg")),
                 x.get("rating")]
                for x in galactic[stamp] if (window := _window(x)) is not None
            ],
            "planets": [
                [x["planet"], _instant(x.get("best_time_local")), _finite(x.get("best_altitude_deg")),
                 _finite(x.get("magnitude"))]
                for x in planets[stamp]
            ],
            "gcAvailable": (data / "milky_way_windows.csv").is_file(),
        }
    destination = data / "today"
    destination.mkdir(exist_ok=True)
    for month, nights in months.items():
        (destination / f"{month}.json").write_text(
            json.dumps(nights, separators=(",", ":")) + "\n", encoding="utf-8"
        )
    return True
