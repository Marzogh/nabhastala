"""Prepare static planner data from the existing Galactic Centre datasets."""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from paa.render.almanac_views import _milky_session_rank

DATASETS = (
    "galactic_centre_samples.csv.gz",
    "galactic_centre_events.csv",
    "galactic_centre_policy.json",
    "solar_dark_windows.csv",
    "sun_twilight.csv",
    "moon_dark_windows.csv",
    "milky_way_windows.csv",
    "milky_way_monthly_summary.csv",
)
SAMPLE_FIELDS = (
    "sun_altitude_deg",
    "moon_altitude_deg",
    "moon_azimuth_deg",
    "moon_illumination_fraction",
    "galactic_centre_altitude_deg",
    "galactic_centre_azimuth_deg",
    "moon_gc_separation_deg",
)
HEAT_STEP = 10
MINUTE_MS = 60_000


def planner_available(data_dir: Path) -> bool:
    return all((data_dir / name).is_file() for name in DATASETS)


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _timestamp(value: str) -> int:
    return round(datetime.fromisoformat(value).timestamp() * 1000)


def _day_span(day: date, zone: ZoneInfo, hour: int) -> tuple[int, int]:
    start = datetime.combine(day, time(hour), zone)
    end = datetime.combine(day + timedelta(days=1), time(12 if hour == 12 else 8), zone)
    return round(start.timestamp() * 1000), round(end.timestamp() * 1000)


def _group_intervals(path: Path, *, windows: bool = False) -> dict[str, list]:
    result = defaultdict(list)
    rows = _rows(path)
    if windows:
        rows.sort(key=_milky_session_rank, reverse=True)
    for row in rows:
        entry = [_timestamp(row["start_utc"]), _timestamp(row["end_utc"])]
        if windows:
            entry.extend(
                (
                    _timestamp(row["maximum_utc"]),
                    float(row["max_altitude_deg"]),
                    row["rating"],
                )
            )
        result[row["date"]].append(entry)
    return dict(result)


def _events(path: Path) -> dict[str, list]:
    result = defaultdict(list)
    for row in _rows(path):
        result[row["observing_date"]].append(
            [
                _timestamp(row["timestamp_utc"]),
                row["event"],
                row["field"],
                float(row["value"]),
                float(row["threshold"]) if row["threshold"] else None,
                row["direction"],
            ]
        )
    return dict(result)


def _write_gzip(path: Path, data: dict) -> None:
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
    path.write_bytes(gzip.compress(payload, compresslevel=6, mtime=0))


def _complete_night(day, samples, events, zone, solar):
    start, end = _day_span(day, zone, 12)
    # Noon at the right edge also belongs to the next observing date. The final
    # minute of the current date is sufficient to bracket every displayed time.
    if len(samples) != (end - start) // MINUTE_MS:
        raise ValueError(f"Missing minute samples for observing date {day}")
    plot_start, plot_end = _day_span(day, zone, 16)
    heat = []
    for minute in range(0, 16 * 60 + 1, HEAT_STEP):
        wall = datetime.combine(day, time(16)) + timedelta(minutes=minute)
        instant = round(wall.replace(tzinfo=zone).timestamp() * 1000)
        i = (instant - start) // MINUTE_MS
        matches_wall = datetime.fromtimestamp(instant / 1000, zone).replace(tzinfo=None) == wall
        heat.append([round(samples[i][k], 4) for k in (0, 1, 3, 4)] if matches_wall else None)
    return (
        {"start": start, "end": end, "samples": samples, "events": events, "solar": solar},
        {"date": day.isoformat(), "start": plot_start, "end": plot_end, "samples": heat},
    )


def prepare_planner_data(data_dir: Path, destination: Path, year: int, timezone: str) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    zone = ZoneInfo(timezone)
    policy = json.loads((data_dir / "galactic_centre_policy.json").read_text())
    events = _events(data_dir / "galactic_centre_events.csv")
    published = _group_intervals(data_dir / "milky_way_windows.csv", windows=True)
    solar = _group_intervals(data_dir / "solar_dark_windows.csv")
    annual, month_data = [], {}
    previous_date, samples = None, []
    current_month = None

    def save_night(text: str, rows: list) -> None:
        nonlocal current_month, month_data
        month = text[:7]
        if current_month and month != current_month:
            _write_gzip(destination / f"nights-{current_month}.json.gz", month_data)
            month_data = {}
        current_month = month
        night, heat = _complete_night(
            date.fromisoformat(text),
            rows,
            events.get(text, []),
            zone,
            solar.get(text, []),
        )
        month_data[text] = night
        heat["windows"] = published.get(text, [])
        heat["peaks"] = [
            event[:1] + event[3:4]
            for event in night["events"]
            if event[1] == "galactic_centre_altitude_deg_maximum"
        ]
        annual.append(heat)

    sample_path = data_dir / "galactic_centre_samples.csv.gz"
    with gzip.open(sample_path, "rt", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            day = row["observing_date"]
            if day[:4] != str(year):
                continue
            if day != previous_date:
                if previous_date is not None:
                    save_night(previous_date, samples)
                previous_date, samples = day, []
                base, stop = _day_span(date.fromisoformat(day), zone, 12)
            instant = _timestamp(row["timestamp_utc"])
            if instant == stop:
                continue
            if instant != base + len(samples) * MINUTE_MS:
                raise ValueError(f"Discontinuous minute samples on observing date {day}")
            samples.append([float(row[field]) for field in SAMPLE_FIELDS])
    if previous_date:
        save_night(previous_date, samples)
        _write_gzip(destination / f"nights-{current_month}.json.gz", month_data)
    if len(annual) != (date(year + 1, 1, 1) - date(year, 1, 1)).days:
        raise ValueError(f"Incomplete Galactic Centre presentation data for {year}")
    provenance = {}
    for name in DATASETS:
        with (data_dir / name).open("rb") as handle:
            provenance[name] = hashlib.file_digest(handle, "sha256").hexdigest()
    _write_gzip(
        destination / "annual.json.gz",
        {
            "year": year,
            "timezone": timezone,
            "heatStep": HEAT_STEP,
            "policy": policy,
            "nights": annual,
            "sources": provenance,
        },
    )
