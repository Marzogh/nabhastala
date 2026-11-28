"""A separately versioned Jovian System II Great Red Spot forecast."""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import yaml

from paa.compute.galactic_centre import local_noon, stamp
from paa.compute.planetary_nights import (
    SUN_LIMIT,
    PlanetaryCircumstances,
    _write_csv,
    twilight,
    write_payload,
)
from paa.compute.satellite_systems import RADII
from paa.models import Site

ROTATION_SOURCE = "https://pds-atmospheres.nmsu.edu/education_and_outreach/encyclopedia/longitude.htm"
EVENT_FIELDS = (
    "event", "observing_date", "timestamp_utc", "timestamp_local", "system_ii_meridian_deg",
    "spot_longitude_deg", "jupiter_altitude_deg", "jupiter_azimuth_deg",
    "sun_altitude_deg", "twilight", "meets_altitude_criteria",
)
INTERVAL_FIELDS = (
    "type", "observing_date", "start_utc", "start_local", "end_utc", "end_local",
    "duration_seconds",
)
TRACK_FIELDS = ("central_meridian_ii_west_deg", "spot_longitude_ii_west_deg", "spot_delta_west_deg",
                "east_arcsec", "north_arcsec", "earth_facing", "near_meridian")


def system_ii(system_iii, emission_jd_tdb):
    """PDS conversion at Jupiter's light-time-retarded epoch, west-positive degrees."""
    return (system_iii - 241.65 - .266 * (emission_jd_tdb - 2451545.0)) % 360


def displacement(spot, meridian):
    return (spot - meridian + 180.) % 360 - 180


def projection(delta, planetodetic_lat, observer_lat, pole_pa, equatorial_diameter):
    """Return east/north arcseconds and the ellipsoid normal dot the observer direction."""
    latitude, tilt, longitude, pa = (
        np.deg2rad(v) for v in (planetodetic_lat, observer_lat, delta, pole_pa)
    )
    a, c = RADII["Jupiter"]
    b2 = (c / a) ** 2
    scale = 1 / np.sqrt(1 - (1 - b2) * np.sin(latitude)**2)
    rho, z = scale * np.cos(latitude), scale * b2 * np.sin(latitude)
    east = rho * np.sin(longitude)
    north = z * np.cos(tilt) - rho * np.cos(longitude) * np.sin(tilt)
    radius = equatorial_diameter / 2
    normal = np.sin(latitude) * np.sin(tilt) + np.cos(latitude)*np.cos(tilt)*np.cos(longitude)
    return (
        radius * (east * np.cos(pa) + north * np.sin(pa)),
        radius * (north * np.cos(pa) - east * np.sin(pa)),
        normal,
    )


def _time(value: str) -> float:
    actual = datetime.fromisoformat(value)
    if actual.utcoffset() is None:
        raise ValueError("GRS model timestamps require an explicit UTC offset")
    return actual.timestamp()


def model_parameters(model):
    reference = _time(model["reference_utc"])
    start, stop = (_time(model[key]) for key in ("valid_from_utc", "valid_until_utc"))
    width = float(model["viewing_half_width_deg"])
    longitude = float(model["longitude_deg"])
    month = float(model["drift_month_days"])
    latitude = float(model["projection_planetodetic_latitude_deg"])
    drift = float(model["drift_deg_per_month"])
    if not (
        model["longitude_system"] == "Jovian System II, west positive"
        and 0 <= longitude < 360 and 0 < width <= 90 and 0 < month
        and -90 < latitude < 90 and np.isfinite(drift) and start <= reference < stop
    ):
        raise ValueError("Invalid System II GRS reference, drift, viewing angle or validity")
    return reference, start, stop


def _read(path: Path):
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        return json.load(stream)


def _intersections(left, right):
    j = 0
    for a, b in left:
        while j < len(right) and right[j][1] <= a:
            j += 1
        for c, d in right[j:]:
            if c >= b:
                break
            lo, hi = max(a, c), min(b, d)
            if lo < hi:
                yield lo, hi


def _linear_zero(a, b, x, y):
    return a - x * (b - a) / (y - x)


def _positive_intervals(times, values):
    transitions = [float(times[0])]
    for (a, x), (b, y) in pairwise(zip(times, values, strict=True)):
        if (x >= 0) != (y >= 0):
            transitions.append(float(_linear_zero(a, b, x, y)))
    transitions.append(float(times[-1]))
    pairs = pairwise(transitions)
    return [(a, b) for a, b in pairs
            if a < b and np.interp((a + b) / 2, times, values) >= 0]


def _meridian_crossings(times, delta):
    # A change across ±180° is the far-side longitude, not the visible meridian.
    return [float(_linear_zero(a, b, x, y))
            for (a, x), (b, y) in pairwise(zip(times, delta, strict=True))
            if (x > 0 >= y or x < 0 <= y) and abs(x - y) < 180]


def _interval_rows(samples, zone):
    for name, intervals in samples.items():
        for a, b in intervals:
            while a < b:
                first = stamp(a, zone)
                next_night = date.fromisoformat(first["observing_date"]) + timedelta(days=1)
                end = min(b, local_noon(next_night, zone).timestamp())
                last = stamp(end, zone)
                yield {
                    "type": name, "observing_date": first["observing_date"],
                    "start_utc": first["timestamp_utc"], "start_local": first["timestamp_local"],
                    "end_utc": last["timestamp_utc"], "end_local": last["timestamp_local"],
                    "duration_seconds": round(float(end - a), 3),
                }
                a = end


def generate(year: int, site: Site, kernel: Path, config: Path, out: Path) -> None:
    source = config / "jupiter_grs.yaml"
    raw = source.read_bytes() if source.is_file() else b""
    model = yaml.safe_load(raw) if raw else None
    reference, valid_from, valid_to = model_parameters(model) if model else (0, 0, 0)
    metadata = json.loads((out / "satellite-systems.json").read_text())
    fields = metadata["systems"]["jupiter"]["parent_fields"]
    idx = {field: i for i, field in enumerate(fields)}
    all_times, values = [], []
    for month in range(1, 13):
        payload = _read(out / f"satellite-jupiter-{month:02d}.json.gz")
        start, step = _time(payload["start_utc"]), payload["step_seconds"]
        rows = payload["parent"] if month == 12 else payload["parent"][:-1]
        all_times.extend(start + np.arange(len(rows)) * step)
        values.extend(row[:idx["twilight"]] for row in rows)
    seconds = np.array(all_times)
    parent = np.array(values, dtype=float)
    zone = ZoneInfo(site.timezone)
    if not np.all(np.isfinite(parent[:, [idx["observer_longitude_iii_west_deg"],
                                         idx["light_time_minutes"]]])):
        raise ValueError("Horizons Jupiter geometry is incomplete")
    with PlanetaryCircumstances(site, kernel) as engine:
        tdb = np.concatenate([engine.time(chunk).tdb for chunk in np.array_split(seconds, 12)])
        cm = system_ii(parent[:, idx["observer_longitude_iii_west_deg"]],
                       tdb - parent[:, idx["light_time_minutes"]] / 1440)
        status = "missing_reference" if not model else "outside_model_validity"
        if model and seconds[0] < valid_to and seconds[-1] >= valid_from:
            status = "partial" if seconds[0] < valid_from or seconds[-1] >= valid_to else "available"
        valid = (seconds >= valid_from) & (seconds < valid_to)
        tracks = [[float(round(value, 8)), None, None, None, None, None, None] for value in cm]
        intervals, events = [], []
        if model and valid.any():
            spot = (model["longitude_deg"] + (seconds - reference) / 86400 *
                    model["drift_deg_per_month"] / model["drift_month_days"]) % 360
            delta = displacement(spot, cm)
            east, north, facing = projection(
                delta, model["projection_planetodetic_latitude_deg"],
                parent[:, idx["observer_planetocentric_lat_deg"]],
                parent[:, idx["pole_position_angle_deg"]],
                parent[:, idx["equatorial_diameter_arcsec"]],
            )
            favourable = model["viewing_half_width_deg"] - np.abs(delta)
            for i in np.flatnonzero(valid):
                visible = bool(facing[i] > 0)
                tracks[i] = [round(float(v), 8) for v in (cm[i], spot[i], delta[i], east[i], north[i])]
                tracks[i] += [visible, visible and bool(favourable[i] >= 0)]
            # Search one sample either side to clip exactly to the model validity window.
            a, b = max(seconds[0], valid_from), min(seconds[-1], valid_to)
            span = slice(max(0, np.searchsorted(seconds, a) - 1),
                         min(len(seconds), np.searchsorted(seconds, b) + 1))
            facing_windows = list(_intersections(
                _positive_intervals(seconds[span], facing[span]), [(a, b)]))
            near_windows = list(_intersections(
                facing_windows, _positive_intervals(seconds[span], favourable[span])))
            with (out / "planet_observing_intervals.csv").open(encoding="utf-8") as stream:
                eligibility = [(_time(row["start_utc"]), _time(row["end_utc"]))
                               for row in csv.DictReader(stream)
                               if row["planet"] == "jupiter" and row["type"] == "altitude_criteria"]
            intervals = list(_interval_rows({
                "earth_facing": facing_windows, "near_meridian": near_windows,
                "near_meridian_meets_altitude_criteria": list(_intersections(near_windows, eligibility)),
            }, zone))
            crossings = [t for t in _meridian_crossings(seconds[span], delta[span]) if a <= t < b]
            if crossings:
                common, planets = engine.evaluate(crossings, ["jupiter"])
                for instant, data, common_row in zip(crossings, planets["jupiter"], common, strict=True):
                    longitude = (model["longitude_deg"] + (instant - reference) / 86400 *
                                 model["drift_deg_per_month"] / model["drift_month_days"]) % 360
                    altitude, azimuth = data[:2]
                    solar = common_row[0]
                    events.append({
                        **stamp(instant, zone), "event": "central_meridian_crossing",
                        "system_ii_meridian_deg": round(longitude, 8),
                        "spot_longitude_deg": round(longitude, 8),
                        "jupiter_altitude_deg": round(float(altitude), 6),
                        "jupiter_azimuth_deg": round(float(azimuth), 6),
                        "sun_altitude_deg": round(float(solar), 6), "twilight": twilight(solar),
                        "meets_altitude_criteria": bool(altitude > 0 and solar <= SUN_LIMIT),
                    })
    _write_csv(out / "jupiter_grs_events.csv", EVENT_FIELDS, events)
    _write_csv(out / "jupiter_grs_intervals.csv", INTERVAL_FIELDS, intervals)
    write_payload(out / "jupiter-grs.json.gz", {
        "schema": 1, "site": site.id, "year": year, "timezone": site.timezone, "status": status,
        "model": model, "model_sha256": hashlib.sha256(raw).hexdigest() if raw else None,
        "rotation_source": ROTATION_SOURCE, "track_fields": TRACK_FIELDS,
        "start_utc": datetime.fromtimestamp(seconds[0], UTC).isoformat(),
        "step_seconds": int(seconds[1] - seconds[0]), "track": tracks,
        "events": events, "intervals": intervals,
    })
    print(f"[GRS] {site.id} {year}: {status}, {len(events)} meridian crossings", flush=True)
