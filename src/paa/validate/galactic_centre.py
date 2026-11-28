"""Release checks for annual circumstances, intervals and their relationships."""

from __future__ import annotations

import csv
import gzip
import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise

import numpy as np

from paa.build_state import BuildState, read_record
from paa.compute.galactic_centre import (
    GC,
    GC_AZ,
    ILLUM,
    MOON,
    MOON_AZ,
    SAMPLE_FIELDS,
    SEPARATION,
    STEP_SECONDS,
    SUN,
    Circumstances,
    SampleGrid,
    coverage,
    local_noon,
    observing_date,
    read_events,
    utc_at,
)
from paa.compute.milky_way import compute_milky_way_outputs, monthly_summary, observing_rating
from paa.compute.sun_moon import (
    BELOW_OR_FAINT,
    ObservingPolicy,
    build_dark_windows,
    generate_sun_moon_tables,
)
from paa.compute.ui_notes import edition_notes, group_edition_notes

ANGLE_TOLERANCE = 0.001
FRACTION_TOLERANCE = 1e-6
PHYSICAL_RANGE = {
    SUN: (-90, 90),
    MOON: (-90, 90),
    GC: (-90, 90),
    MOON_AZ: (0, 360),
    GC_AZ: (0, 360),
    SEPARATION: (0, 180),
    ILLUM: (0, 1),
}


def _matching_local(utc: datetime, text: str, zone) -> bool:
    local = datetime.fromisoformat(text)
    expected = utc.astimezone(zone)
    return (
        local.tzinfo is not None and local.astimezone(UTC) == utc and local.utcoffset() == expected.utcoffset()
    )


def _rows(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _verify_samples(path, expected_start, expected_end, zone) -> str | None:
    with gzip.open(path, "rt", encoding="utf-8", newline="") as handle:
        rows = csv.reader(handle)
        if tuple(next(rows, ())) != SAMPLE_FIELDS:
            return "incorrect sample columns"
        instant = utc_at(expected_start)
        step = timedelta(seconds=STEP_SECONDS)
        for row in rows:
            local = instant.astimezone(zone)
            if len(row) != len(SAMPLE_FIELDS) or row[0] != instant.isoformat():
                return f"UTC gap, duplicate, unordered or invalid row at {instant.isoformat()}"
            if row[1] != local.isoformat() or row[2] != observing_date(local).isoformat():
                return f"{row[0]} local timestamp or observing date mismatch"
            for field, text in zip(SAMPLE_FIELDS[3:], row[3:], strict=True):
                lower, upper = PHYSICAL_RANGE[field]
                value = float(text)
                if not lower <= value <= upper or (field in {GC_AZ, MOON_AZ} and value == 360):
                    return f"{row[0]} invalid {field}={text}"
            instant += step
        if instant != utc_at(expected_end) + step:
            return f"expected coverage through {utc_at(expected_end).isoformat()}, got {instant - step}"
    return None


def _compare_rows(name: str, actual: list[dict], expected: list[dict]) -> list[str]:
    if len(actual) != len(expected):
        return [f"{name} expected {len(expected)} rows; found {len(actual)}"]
    for row, target in zip(actual, expected, strict=True):
        canonical = {key: str(value) for key, value in target.items()}
        if row != canonical:
            diff = ", ".join(
                key
                for key in sorted(row.keys() | canonical.keys())
                if row.get(key) != canonical.get(key)
            )
            location = f"{row.get('date', row.get('month', ''))} {row.get('start_utc', '')}"
            return [f"{name} {location.strip()} differs from source calculation: {diff}"]
    return []


def _verify_events(
    events: list[dict], grid: SampleGrid, engine: Circumstances, moon_horizon: float
) -> list[str]:
    from paa.compute.galactic_centre import GC_ALTITUDES, SOLAR_TWILIGHT

    failures = []
    by_field = defaultdict(list)
    seconds = []
    for event in events:
        instant = datetime.fromisoformat(event["timestamp_utc"])
        timestamp = instant.timestamp()
        seconds.append(timestamp)
        by_field[event["field"]].append((timestamp, event))
        if (
            instant.utcoffset() != timedelta(0)
            or not _matching_local(instant, event["timestamp_local"], engine.zone)
            or observing_date(instant.astimezone(engine.zone)).isoformat()
            != event["observing_date"]
        ):
            failures.append(f"galactic_centre_events.csv {instant} inconsistent timestamps or date")
    if seconds != sorted(seconds) or any(
        timestamp < grid.seconds[0] or timestamp > grid.seconds[-1] for timestamp in seconds
    ):
        failures.append("galactic_centre_events.csv unsorted or outside sample coverage")
    expected_limits = {SUN: SOLAR_TWILIGHT.values(), MOON: (moon_horizon,), GC: GC_ALTITUDES}
    for field, entries in by_field.items():
        values = engine.evaluate([second for second, _ in entries], (field,))[field]
        for (_second, event), value in zip(entries, values, strict=True):
            numerical_tolerance = FRACTION_TOLERANCE if field == ILLUM else ANGLE_TOLERANCE
            reported = float(event["value"])
            lower, upper = PHYSICAL_RANGE[field]
            if not lower <= reported <= upper or abs(value - reported) > numerical_tolerance:
                failures.append(
                    f"galactic_centre_events.csv {event['timestamp_utc']} "
                    f"{event['event']} incorrect {field}"
                )
    for field, limits in expected_limits.items():
        expected = grid.crossings_for(engine, field, limits)
        for limit, crossing in expected.items():
            actual = [
                (second, event["direction"] == "rising")
                for second, event in by_field[field]
                if event["threshold"] and float(event["threshold"]) == limit
            ]
            if len(crossing) != len(actual) or any(
                abs(first[0] - second[0]) > 0.10 or first[1] != second[1]
                for first, second in zip(crossing, actual)
            ):
                failures.append(
                    f"galactic_centre_events.csv inconsistent {field} crossings at {limit:g}°"
                )
    dense_grid = SampleGrid(int(grid.seconds[0]), int(grid.seconds[-1]), grid.values)
    dense_grid.calculate_extrema(engine)
    for field, extrema in dense_grid.extrema.items():
        actual = grid.extrema[field]
        if len(extrema) != len(actual) or any(
            abs(a[0] - b[0]) > 0.15 or a[2] != b[2] for a, b in zip(extrema, actual)
        ):
            failures.append(f"galactic_centre_events.csv incomplete or incorrect {field} extrema")
    transits = engine.upper_transits(int(grid.seconds[0]), int(grid.seconds[-1]))
    recorded = [instant for instant, row in by_field[GC] if row["direction"] == "transit"]
    if len(transits) != len(recorded) or not np.allclose(transits, recorded, rtol=0, atol=0.1):
        failures.append("galactic_centre_events.csv incomplete or incorrect upper transits")
    return failures


def _check_interval_rows(
    name: str,
    rows: list[dict],
    grid: SampleGrid,
    engine: Circumstances,
    policy: ObservingPolicy,
    year: int,
    parents: list[dict] | None = None,
    lunar_crossings: Sequence[float] = (),
) -> list[str]:
    failures = []
    parent_by_date = defaultdict(list)
    for row in parents or []:
        parent_by_date[row["date"]].append(
            (datetime.fromisoformat(row["start_utc"]), datetime.fromisoformat(row["end_utc"]))
        )
    gc_required = name == "milky_way_windows.csv"
    lunar = name != "solar_dark_windows.csv"
    all_checks = set()
    spans = []
    last_end = None
    for row in rows:
        start, stop = [datetime.fromisoformat(row[key]) for key in ("start_utc", "end_utc")]
        day = date.fromisoformat(row["date"])
        label = f"{name} {day} {start.isoformat()} to {stop.isoformat()}"
        allowed_night = (
            local_noon(day, engine.zone),
            local_noon(day + timedelta(days=1), engine.zone),
        )
        if (
            day.year != year
            or not allowed_night[0] <= start < stop <= allowed_night[1]
            or start.utcoffset() != timedelta(0)
            or stop.utcoffset() != timedelta(0)
            or (last_end is not None and start < last_end)
        ):
            failures.append(f"{label}: invalid duration, night assignment or interval ordering")
            continue
        last_end = stop
        duration = float(row["duration_minutes"])
        if not abs((stop - start).total_seconds() - duration * 60) <= 0.001:
            failures.append(f"{label}: reported duration differs from UTC elapsed time")
        if not (
            _matching_local(start, row["start_local"], engine.zone)
            and _matching_local(stop, row["end_local"], engine.zone)
        ):
            failures.append(f"{label}: UTC/local mismatch")
        if parents is not None and not any(
            a <= start < stop <= b for a, b in parent_by_date[row["date"]]
        ):
            failures.append(f"{label}: outside eligible parent darkness")
        if lunar and row["lunar_policy"] != policy.lunar_policy:
            failures.append(f"{label}: incompatible lunar policy")
        a, b = start.timestamp(), stop.timestamp()
        checks = {a, b, (a + b) / 2}
        for field in (SUN, MOON, ILLUM, GC):
            checks.update(t for t, _value, _kind in grid.extrema[field] if a < t < b)
        if lunar and policy.lunar_policy == BELOW_OR_FAINT:
            # Endpoints and extrema alone miss an overlap in which the Moon is
            # above the horizon while becoming faint, or vice versa.
            checks.update(t for t in lunar_crossings if a < t < b)
        ordered = sorted(checks)
        checks.update((left + right) / 2 for left, right in pairwise(ordered))
        peak = None
        if gc_required:
            peak_dt = datetime.fromisoformat(row["maximum_utc"])
            peak = peak_dt.timestamp()
            if (
                not start <= peak_dt <= stop
                or peak_dt.utcoffset() != timedelta(0)
                or not _matching_local(peak_dt, row["maximum_local"], engine.zone)
            ):
                failures.append(f"{label}: maximum time outside interval or UTC/local mismatch")
            checks.add(peak)
        all_checks.update(checks)
        spans.append((row, label, sorted(checks), peak))
    seconds = sorted(all_checks)
    positions = engine.evaluate(seconds)
    lookup = {second: index for index, second in enumerate(seconds)}
    for row, label, checks, peak in spans:
        indices = [lookup[point] for point in checks]
        start, stop = [
            datetime.fromisoformat(row[key]).timestamp() for key in ("start_utc", "end_utc")
        ]
        first, last = np.searchsorted(grid.seconds, (start, stop), side="left")
        sun = positions[SUN][indices]
        moon = positions[MOON][indices]
        illum = positions[ILLUM][indices]
        if np.any(sun > policy.sun_altitude + ANGLE_TOLERANCE) or np.any(
            grid.values[SUN][first:last] > policy.sun_altitude + ANGLE_TOLERANCE
        ):
            failures.append(f"{label}: Sun exceeds configured darkness threshold")
        if lunar:
            bright_up = moon > policy.moon_horizon + ANGLE_TOLERANCE
            grid_bright_up = grid.values[MOON][first:last] > policy.moon_horizon + ANGLE_TOLERANCE
            if policy.lunar_policy == BELOW_OR_FAINT:
                bright_up &= illum > policy.maximum_illumination + FRACTION_TOLERANCE
                grid_bright_up &= (
                    grid.values[ILLUM][first:last]
                    > policy.maximum_illumination + FRACTION_TOLERANCE
                )
            if np.any(bright_up) or np.any(grid_bright_up):
                failures.append(f"{label}: lunar constraint fails inside interval")
        if gc_required:
            altitudes = positions[GC][indices]
            if np.any(altitudes < policy.useful_altitude - ANGLE_TOLERANCE) or np.any(
                grid.values[GC][first:last] < policy.useful_altitude - ANGLE_TOLERANCE
            ):
                failures.append(f"{label}: Galactic Centre falls below configured altitude")
            altitude = float(row["max_altitude_deg"])
            if (
                not abs(positions[GC][lookup[peak]] - altitude) <= ANGLE_TOLERANCE
                or altitude < max(altitudes) - ANGLE_TOLERANCE
            ):
                failures.append(f"{label}: reported maximum is incorrect")
            if row["rating"] != observing_rating(float(row["duration_minutes"]), altitude):
                failures.append(f"{label}: inconsistent observing rating")
    return failures


def _verify_legacy_events(path, twilight: list[dict], lunar: list[dict]) -> list[str]:
    index = {}
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            event = row["event_type"]
            if row["object_id"] == "sun" and event.endswith(("_dusk", "_dawn")):
                kind, direction = event.split("_")
                key = f"{direction}_{kind}_local"
            elif row["object_id"] == "moon" and event in {"rise", "set"}:
                key = f"moon{event}_local"
            else:
                continue
            index.setdefault((row["local_date"], key), row["event_time_utc"])
    failures = []
    for row in [*twilight, *lunar]:
        for key, value in row.items():
            if key == "date" or key.startswith("following_"):
                continue
            legacy = index.get((row["date"], key), "")
            if bool(value) != bool(legacy) or (
                value
                and abs(
                    (datetime.fromisoformat(value) - datetime.fromisoformat(legacy)).total_seconds()
                )
                > 1
            ):
                failures.append(
                    f"daily_ephemeris.csv {row['date']} {key} disagrees with refined event"
                )
    return failures


def validate_galactic_centre(state: BuildState) -> list[str]:
    data = state.edition / "data"
    starts = coverage(state.year, state.zone)
    samples = data / "galactic_centre_samples.csv.gz"
    error = _verify_samples(samples, *starts, state.zone)
    if error:
        return [f"galactic_centre_samples.csv.gz {error}"]
    events = read_events(data / "galactic_centre_events.csv")
    grid = SampleGrid.read(samples, *starts, events)
    policy = ObservingPolicy.from_config(state.config)
    with Circumstances(state.site, state.kernel_path) as engine:
        failures = _verify_events(events, grid, engine, policy.moon_horizon)
        if failures:
            return failures
        twilight, phases, moon = generate_sun_moon_tables(state.year, state.site, events, engine)
        failures += _verify_legacy_events(data / "daily_ephemeris.csv", twilight, moon)
        solar, dark = build_dark_windows(state.year, grid, engine, events, policy)
        windows, _ = compute_milky_way_outputs(dark, grid, engine, events, policy)
        lunar_crossings = [
            datetime.fromisoformat(row["timestamp_utc"]).timestamp()
            for row in events
            if row["field"] == MOON and row["threshold"]
        ]
        if policy.lunar_policy == BELOW_OR_FAINT:
            lunar_crossings.extend(
                t for t, _ in grid.crossings(engine, ILLUM, policy.maximum_illumination)
            )
        solar_rows = _rows(data / "solar_dark_windows.csv")
        dark_rows = _rows(data / "moon_dark_windows.csv")
        gc_rows = _rows(data / "milky_way_windows.csv")
        for filename, rows, expected, parents in (
            ("solar_dark_windows.csv", solar_rows, solar, None),
            ("moon_dark_windows.csv", dark_rows, dark, solar_rows),
            ("milky_way_windows.csv", gc_rows, windows, dark_rows),
        ):
            failures += _check_interval_rows(
                filename, rows, grid, engine, policy, state.year, parents, lunar_crossings
            )
            failures += _compare_rows(filename, rows, expected)
        for filename, expected in (
            ("sun_twilight.csv", twilight),
            ("moon_phase.csv", phases),
            ("moonrise_moonset.csv", moon),
            ("milky_way_monthly_summary.csv", monthly_summary(gc_rows)),
        ):
            failures += _compare_rows(filename, _rows(data / filename), expected)
    if read_record(data / "galactic_centre_policy.json") != asdict(policy):
        failures.append("galactic_centre_policy.json disagrees with the edition config")
    notes = group_edition_notes(
        edition_notes(
            load_csv=lambda name: _rows(data / f"{name}.csv"),
            year=state.year,
            site_name=state.site.name,
            timezone=state.site.timezone,
        )
    )
    expected_bundle = []
    for group, expected in notes.items():
        filename = f"ui_notes.{group}.csv"
        failures += _compare_rows(filename, _rows(data / filename), expected)
        expected_bundle.extend(expected)
    failures += _compare_rows("ui_notes.csv", _rows(data / "ui_notes.csv"), expected_bundle)
    if json.loads((data / "ui_notes.json").read_text()) != expected_bundle:
        failures.append("ui_notes.json differs from the recommendations derived from source data")
    return failures
