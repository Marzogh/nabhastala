"""Integrity and physical checks for separately versioned planetary planner exports."""

from __future__ import annotations

import csv
import gzip
import json
import math
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from paa.compute.ephemeris import PLANETS
from paa.compute.galactic_centre import local_noon, observing_date
from paa.compute.planetary_nights import STEP_SECONDS, SUN_LIMIT


def _rows(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _read(path):
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        return json.load(stream)


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _instant(stamp):
    result = datetime.fromisoformat(stamp)
    _check(result.utcoffset() is not None, "timestamp has no timezone offset")
    return result


def _month_bounds(year, month, zone):
    local = date(year, month, 1)
    following = (local + timedelta(days=32)).replace(day=1)
    return local_noon(local, zone), local_noon(following, zone)


def _planet_nights(data, year, zone):
    count = (date(year + 1, 1, 1) - date(year, 1, 1)).days
    summary = _rows(data / "planet_observing_nights.csv")
    labels = Counter((row["observing_date"], row["planet"]) for row in summary)
    _check(len(labels) == count * len(PLANETS) == len(summary), "night summaries incomplete")
    for row in summary:
        night = date.fromisoformat(row["observing_date"])
        _check(night.year == year and row["planet"] in PLANETS, "invalid observing-night key")
        a, b = (local_noon(day, zone).timestamp() for day in (night, night + timedelta(days=1)))
        peak = _instant(row["maximum_time_utc"]).timestamp()
        _check(a <= peak <= b, "unconstrained maximum outside observing night")
        above, eligible = float(row["above_horizon_seconds"]), float(row["criteria_seconds"])
        _check(0 <= eligible <= above <= (b-a) + .01, "invalid horizon or observing duration")
        _check(bool(row["best_time_utc"]) == (eligible > 0), "inconsistent best-time availability")
        if row["best_time_utc"]:
            best = _instant(row["best_time_utc"]).timestamp()
            _check(a <= best <= b, "best time outside observing night")
            _check(float(row["sun_altitude_deg"]) <= SUN_LIMIT + .001 and
                   float(row["best_altitude_deg"]) >= -.001, "best time outside criteria")
            _check(float(row["maximum_altitude_deg"]) >= float(row["best_altitude_deg"]) - .001,
                   "eligible maximum exceeds the full-night maximum")
        for prefix in ("maximum", "best"):
            if row[f"{prefix}_time_utc"]:
                utc = _instant(row[f"{prefix}_time_utc"])
                local = _instant(row[f"{prefix}_time_local"])
                _check(utc == local and local.utcoffset() == utc.astimezone(zone).utcoffset(),
                       "summary has an incompatible local offset")
    for row in _rows(data / "planet_observing_events.csv"):
        instant, local = (_instant(row[key]) for key in ("timestamp_utc", "timestamp_local"))
        _check(instant == local and local.utcoffset() == instant.astimezone(zone).utcoffset()
               and observing_date(local).isoformat() == row["observing_date"],
               "bad planetary event observing date or UTC offset")
        if row["event"] in {"rise", "set"}:
            _check(abs(float(row["altitude_deg"])) <= .001, "unrefined horizon crossing")
    for month in range(1, 13):
        item = _read(data / f"planetary-nights-{month:02d}.json.gz")
        start, stop = _month_bounds(year, month, zone)
        utc_rows = item["times"]
        size = int((stop - start).total_seconds() / STEP_SECONDS)
        _check(len(utc_rows) == size and item["step_seconds"] == STEP_SECONDS
               and set(item["planets"]) == PLANETS.keys(), f"bad planetary month {month}")
        _check(len(item["common"]) == size and all(
            len(arr) == size for arr in item["planets"].values()), "incomplete planetary curves")
        for i, (utc, local, night) in enumerate(utc_rows):
            instant, local_time = _instant(utc), _instant(local)
            _check(instant == local_time and
                   instant == start + timedelta(seconds=STEP_SECONDS*i) and
                   local_time.utcoffset() == instant.astimezone(zone).utcoffset() and
                   str(observing_date(local_time)) == night, f"bad UTC/local grid at row {i}")


def _satellites(data, year, zone):
    meta = json.loads((data / "satellite-systems.json").read_text(encoding="utf-8"))
    step = meta["cadence_seconds"]
    _check(meta["timezone"] == str(zone) and meta["year"] == year and step > 0,
           "invalid satellite manifest context")
    for name, system in meta["systems"].items():
        fields = {key: i for i, key in enumerate(system["parent_fields"])}
        for month, filename in enumerate(system["months"], start=1):
            track = _read(data / filename)
            start, stop = _month_bounds(year, month, zone)
            size = int((stop - start).total_seconds() // step) + 1
            _check(_instant(track["start_utc"]) == start and len(track["parent"]) == size and
                   track["step_seconds"] == step and set(track["moons"]) == set(system["moons"]),
                   f"incomplete {name} geometry for month {month}")
            _check(all(len(moon) == size for moon in track["moons"].values()),
                   f"incomplete {name} satellite offsets for month {month}")
            for row in track["parent"]:
                altitude, solar = (row[fields[key]] for key in ("altitude_deg", "sun_altitude_deg"))
                _check(row[fields["above_horizon"]] == (altitude > 0) and
                       row[fields["meets_altitude_criteria"]] == (altitude > 0 and solar <= SUN_LIMIT),
                       "mislabeled satellite system eligibility")
                a, b = (row[fields[key]] for key in
                        ("equatorial_diameter_arcsec", "polar_diameter_arcsec"))
                _check(0 < b <= a + 1e-7, "invalid oblate diameters")
    for row in _rows(data / "satellite_events.csv"):
        start, end = (_instant(row[f"{prefix}_utc"]) for prefix in ("start", "end"))
        _check(start < end, "reversed satellite contacts")
        _check(start == _instant(row["start_local"]) and end == _instant(row["end_local"]),
               "satellite contact UTC and local times disagree")
        for prefix in ("start", "end"):
            if row[f"{prefix}_boundary"] != "contact" or row["method"] != "horizons_visibility_code":
                continue
            a, b = (_instant(row[f"{prefix}_{edge}_utc"]) for edge in ("earliest", "latest"))
            _check(a <= _instant(row[f"{prefix}_utc"]) <= b and
                   0 < (b - a).total_seconds() <= meta["contact_bracket_seconds"],
                   "Horizons contact outside its one-minute bracket")


def _grs(data):
    result = _read(data / "jupiter-grs.json.gz")
    valid = result["model"]
    predicted = [i for i, row in enumerate(result["track"]) if row[1] is not None]
    if result["status"] in {"missing_reference", "outside_model_validity"}:
        _check(not predicted and not result["events"] and not result["intervals"],
               "stale GRS model emitted predictions")
    if valid:
        start, stop = (_instant(valid[f"valid_{name}_utc"]) for name in ("from", "until"))
        epoch = _instant(result["start_utc"])
        _check(all(start <= epoch + timedelta(seconds=result["step_seconds"] * i) < stop
                   for i in predicted), "GRS positions extend outside model validity")
        for row in result["events"]:
            _check(start <= _instant(row["timestamp_utc"]) < stop and
                   math.isclose(row["system_ii_meridian_deg"], row["spot_longitude_deg"]),
                   "invalid GRS transit")


def validate_planetary(data: Path, year: int, zone: ZoneInfo) -> list[str]:
    checks = (
        ("planetary nights", "planetary-nights-index.json.gz", lambda: _planet_nights(data, year, zone)),
        ("satellite systems", "satellite-systems.json", lambda: _satellites(data, year, zone)),
        ("Jupiter GRS", "jupiter-grs.json.gz", lambda: _grs(data)),
    )
    errors = []
    for group, filename, validation in checks:
        if (data / filename).is_file():
            try:
                validation()
            except (OSError, ValueError, IndexError, KeyError, TypeError) as error:
                errors.append(f"{group}: {error}")
    return errors
