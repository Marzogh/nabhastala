"""Additive geometric observing-night data, using the cached Skyfield DE440s kernel."""

from __future__ import annotations

import csv
import gzip
import json
from collections.abc import Callable
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
from skyfield.api import load, load_file, wgs84
from skyfield.magnitudelib import planetary_magnitude

from paa.compute.ephemeris import PLANETS
from paa.compute.galactic_centre import local_noon, stamp
from paa.compute.planets import OBSERVABLE_SUN_ALTITUDE_DEG, _rating
from paa.models import Site

STEP_SECONDS = 300
REFINEMENT_SECONDS = .1
SUN_LIMIT = OBSERVABLE_SUN_ALTITUDE_DEG
TIME_FIELDS = ("timestamp_utc", "timestamp_local", "observing_date")
COMMON_FIELDS = ("sun_altitude_deg", "moon_altitude_deg", "moon_illumination_fraction")
BODY_FIELDS = (
    "altitude_deg", "azimuth_deg", "solar_elongation_deg", "magnitude",
    "moon_separation_deg",
)
SUMMARY_FIELDS = (
    "observing_date", "planet", "above_horizon_seconds", "criteria_seconds",
    "maximum_time_utc", "maximum_time_local", "maximum_altitude_deg",
    "best_time_utc", "best_time_local", "best_altitude_deg", "sun_altitude_deg",
    "twilight", "solar_elongation_deg", "magnitude", "airmass", "altitude_rating",
)
EVENT_FIELDS = (*TIME_FIELDS, "planet", "event", *BODY_FIELDS, *COMMON_FIELDS)
INTERVAL_FIELDS = (
    "observing_date", "planet", "type", "start_utc", "start_local",
    "end_utc", "end_local", "duration_seconds",
)


def twilight(sun_altitude: float) -> str:
    if sun_altitude > 0:
        return "daylight"
    if sun_altitude > -6:
        return "civil"
    if sun_altitude > -12:
        return "nautical"
    if sun_altitude > -18:
        return "astronomical"
    return "darkness"


def airmass(altitude: float) -> float | None:
    """Kasten and Young (1989) optical relative airmass, above the geometric horizon."""
    if altitude <= 0:
        return None
    return float(1 / (np.sin(np.deg2rad(altitude)) + .50572 * (altitude + 6.07995)**-1.6364))


class PlanetaryCircumstances:
    def __init__(self, site: Site, path: Path):
        self.kernel = load_file(str(path))
        self.timescale = load.timescale()
        self.observer = self.kernel["earth"] + wgs84.latlon(
            site.latitude_deg, site.longitude_deg, elevation_m=site.elevation_m
        )
        self.longitude = site.longitude_deg

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.kernel.close()

    def time(self, seconds):
        days, rest = np.divmod(np.asarray(seconds, dtype=float), 86400)
        return self.timescale.utc(1970, 1, 1 + days, second=rest)

    def altitude(self, seconds, target):
        apparent = self.observer.at(self.time(seconds)).observe(self.kernel[target]).apparent()
        return apparent.altaz()[0].degrees

    def hour_angle(self, times, apparent):
        ra = apparent.radec(epoch="date")[0].hours * 15
        return (times.gast * 15 + self.longitude - ra + 180) % 360 - 180

    def meridian(self, seconds, target):
        times = self.time(seconds)
        apparent = self.observer.at(times).observe(self.kernel[target]).apparent()
        return self.hour_angle(times, apparent)

    def evaluate(self, seconds, targets=PLANETS):
        times = self.time(seconds)
        observer = self.observer.at(times)
        solar = observer.observe(self.kernel["sun"]).apparent()
        lunar_astrometric = observer.observe(self.kernel["moon"])
        lunar = lunar_astrometric.apparent()
        common = np.column_stack((
            solar.altaz()[0].degrees,
            lunar.altaz()[0].degrees,
            lunar_astrometric.fraction_illuminated(self.kernel["sun"]),
        ))
        bodies = {}
        for name in targets:
            astrometric = observer.observe(self.kernel[PLANETS[name]])
            apparent = astrometric.apparent()
            alt, az, _ = apparent.altaz()
            bodies[name] = np.column_stack((
                alt.degrees, az.degrees, apparent.separation_from(solar).degrees,
                planetary_magnitude(astrometric), apparent.separation_from(lunar).degrees,
                self.hour_angle(times, apparent),
            ))
        return common, bodies


def crossings(times, values, evaluate: Callable, level=0., *, ascending_only=False):
    """Return threshold crossings and directions, refined by direct evaluations."""
    above = values >= level
    selected = np.flatnonzero((~above[:-1] & above[1:]) if ascending_only
                              else (above[:-1] != above[1:]))
    if not len(selected):
        return []
    lo, hi = times[selected].astype(float), times[selected + 1].astype(float)
    ascending = above[selected + 1]
    while np.max(hi - lo) > REFINEMENT_SECONDS:
        mid = (lo + hi) / 2
        past = (evaluate(mid) >= level) == ascending
        hi, lo = np.where(past, mid, hi), np.where(past, lo, mid)
    return list(zip((lo + hi) / 2, ascending, strict=True))


def maxima(times, values, evaluate: Callable):
    """Find local maxima between samples, including peaks adjacent to a day boundary."""
    selected = np.flatnonzero((values[1:-1] >= values[:-2]) &
                              (values[1:-1] > values[2:])) + 1
    if not len(selected):
        return []
    lo, hi = times[selected - 1].astype(float), times[selected + 1].astype(float)
    while np.max(hi - lo) > REFINEMENT_SECONDS:
        a, b = (2 * lo + hi) / 3, (lo + 2 * hi) / 3
        y, z = np.split(evaluate(np.concatenate((a, b))), 2)
        hi, lo = np.where(y > z, b, hi), np.where(y > z, lo, a)
    return list((lo + hi) / 2)


def _round(values):
    return [round(float(value), 6) if np.isfinite(value) else None for value in values]


def _noon(day, zone):
    return int(local_noon(day, zone).timestamp())


def _write_csv(path, fields, rows):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)


def write_payload(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_bytes(gzip.compress(
        json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode(),
        mtime=0,
    ))
    temporary.replace(path)


def _windows(above, dark):
    for start, stop in above:
        for dusk, dawn in dark:
            left, right = max(start, dusk), min(stop, dawn)
            if left < right:
                yield left, right


def _generate_month(engine, start, stop, zone, minimum, excellent):
    # One extra sample on either side brackets extrema near the monthly endpoints.
    times = np.arange(start - STEP_SECONDS, stop + 2 * STEP_SECONDS, STEP_SECONDS)
    common, bodies = engine.evaluate(times)
    def solar(seconds):
        return engine.altitude(seconds, "sun")
    solar_roots = crossings(times, common[:, 0], solar, SUN_LIMIT)
    stamps = [stamp(t, zone) for t in times[1:-2]]
    dates = np.array([record["observing_date"] for record in stamps])
    nights = [(str(d), start + i * STEP_SECONDS, start + j * STEP_SECONDS)
              for d, i, j in _day_slices(dates)]
    summaries, events, spans = [], [], []
    for planet, columns in bodies.items():
        target = PLANETS[planet]
        def altitude(seconds, target=target):
            return engine.altitude(seconds, target)

        horizon = crossings(times, columns[:, 0], altitude)
        # Only the increasing hour-angle crossing corresponds to upper transit.
        transits = crossings(times, columns[:, -1], lambda t, target=target: engine.meridian(t, target),
                             ascending_only=True)
        peaks = maxima(times, columns[:, 0], altitude)
        positions = [(t, "rise" if up else "set") for t, up in horizon]
        positions += [(t, "upper_transit") for t, _ in transits]
        positions += [(t, "local_altitude_maximum") for t in peaks]
        positions = sorted((t, kind) for t, kind in positions if start <= t < stop)
        if positions:
            solar_lunar, refined = engine.evaluate([t for t, _ in positions], [planet])
            for (t, kind), body, surroundings in zip(positions, refined[planet], solar_lunar):
                events.append({
                    **stamp(t, zone), "planet": planet, "event": kind,
                    **dict(zip(BODY_FIELDS, _round(body[:-1]), strict=True)),
                    **dict(zip(COMMON_FIELDS, _round(surroundings), strict=True)),
                })

        cases = []
        for observing_date, left, right in nights:
            # Actual durations and all comparisons are in UTC epoch seconds.
            above = _classified_intervals(left, right, horizon, times, columns[:, 0], 0, True)
            dark = _classified_intervals(left, right, solar_roots, times, common[:, 0],
                                         SUN_LIMIT, False)
            eligible = list(_windows(above, dark))
            for label, ranges in (("above_horizon", above), ("altitude_criteria", eligible)):
                for a, b in ranges:
                    sa, sb = stamp(a, zone), stamp(b, zone)
                    spans.append({
                        "observing_date": observing_date, "planet": planet, "type": label,
                        "start_utc": sa["timestamp_utc"], "start_local": sa["timestamp_local"],
                        "end_utc": sb["timestamp_utc"], "end_local": sb["timestamp_local"],
                        "duration_seconds": round(float(b - a), 3),
                    })
            candidates = [left, *(t for t in peaks if left < t < right), right]
            best = [t for a, b in eligible for t in [a, *(p for p in peaks if a < p < b), b]]
            cases.append((observing_date, above, eligible, candidates, best))

        candidates = sorted({t for _, _, _, overall, eligible in cases for t in overall + eligible})
        solar_lunar, refined = engine.evaluate(candidates, [planet])
        values = dict(zip(candidates, zip(refined[planet], solar_lunar), strict=True))
        def by_altitude(instant, values=values):
            return values[instant][0][0]
        for observing_date, above, eligible, overall, usable in cases:
            maximum = max(overall, key=by_altitude)
            best = max(usable, key=by_altitude) if usable else None
            at_max = stamp(maximum, zone)
            row = {
                "observing_date": observing_date, "planet": planet,
                "above_horizon_seconds": round(sum(float(b - a) for a, b in above), 3),
                "criteria_seconds": round(sum(float(b - a) for a, b in eligible), 3),
                "maximum_time_utc": at_max["timestamp_utc"],
                "maximum_time_local": at_max["timestamp_local"],
                "maximum_altitude_deg": round(float(by_altitude(maximum)), 6),
                "altitude_rating": "not visible",
            }
            if best is not None:
                at_best = stamp(best, zone)
                (alt, _, elongation, mag, _, _), (sun, _, _) = values[best]
                row.update(
                    best_time_utc=at_best["timestamp_utc"], best_time_local=at_best["timestamp_local"],
                    best_altitude_deg=round(float(alt), 6), sun_altitude_deg=round(float(sun), 6),
                    twilight=twilight(sun), solar_elongation_deg=round(float(elongation), 6),
                    magnitude=round(float(mag), 6) if np.isfinite(mag) else None,
                    airmass=airmass(alt), altitude_rating=_rating(alt, excellent, minimum),
                )
            summaries.append(row)

    payload = {
        "start_utc": stamp(start, zone)["timestamp_utc"], "step_seconds": STEP_SECONDS,
        "common_fields": COMMON_FIELDS, "planet_fields": BODY_FIELDS,
        "time_fields": TIME_FIELDS,
        "times": [list(record.values()) for record in stamps],
        "common": [_round(row) for row in common[1:-2]],
        "planets": {name: [_round(row) for row in values[1:-2, :-1]]
                    for name, values in bodies.items()},
        "events": events, "intervals": spans,
    }
    return payload, summaries


def _day_slices(dates):
    bounds = np.r_[0, np.flatnonzero(dates[:-1] != dates[1:]) + 1, len(dates)]
    return [(dates[a], a, b) for a, b in pairwise(bounds)]


def _classified_intervals(start, stop, roots, times, values, limit, above):
    marks = [t for t, _ in roots if start < t < stop]
    edges = np.array([start, *marks, stop])
    # With no crossing inside each interval, a sample on the correct side identifies it.
    midpoint = (edges[:-1] + edges[1:]) / 2
    side = np.interp(midpoint, times, values) >= limit
    return list(zip(edges[:-1][side == above], edges[1:][side == above], strict=True))


def generate(year: int, site: Site, kernel: Path, destination: Path,
             minimum=25., excellent=45.) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    zone = ZoneInfo(site.timezone)
    all_summaries, all_events, all_intervals = [], [], []
    with PlanetaryCircumstances(site, kernel) as engine:
        for month in range(1, 13):
            day = date(year, month, 1)
            following = (day + timedelta(days=32)).replace(day=1)
            print(f"[planetary nights] {site.id} {day:%Y-%m}", flush=True)
            payload, summaries = _generate_month(
                engine, _noon(day, zone), _noon(following, zone), zone, minimum, excellent,
            )
            write_payload(destination / f"planetary-nights-{month:02d}.json.gz", payload)
            all_summaries.extend(summaries)
            all_events.extend(payload["events"])
            all_intervals.extend(payload["intervals"])
    all_summaries.sort(key=lambda row: (row["observing_date"], row["planet"]))
    all_events.sort(key=lambda row: (row["timestamp_utc"], row["planet"], row["event"]))
    all_intervals.sort(key=lambda row: (row["start_utc"], row["planet"], row["type"]))
    _write_csv(destination / "planet_observing_nights.csv", SUMMARY_FIELDS, all_summaries)
    _write_csv(destination / "planet_observing_events.csv", EVENT_FIELDS, all_events)
    _write_csv(destination / "planet_observing_intervals.csv", INTERVAL_FIELDS, all_intervals)
    write_payload(destination / "planetary-nights-index.json.gz", {
        "schema": 1, "year": year, "site": site.id, "timezone": site.timezone,
        "criteria": {"sun_limit_deg": SUN_LIMIT, "minimum_deg": minimum,
                     "excellent_deg": excellent, "horizon_deg": 0},
        "summary_fields": SUMMARY_FIELDS,
        "summaries": [[row.get(field) for field in SUMMARY_FIELDS] for row in all_summaries],
        "months": [f"planetary-nights-{month:02d}.json.gz" for month in range(1, 13)],
        "model": "Skyfield, DE440s, airless topocentric altitudes",
    })
    print(f"[planetary nights] {site.id} {year} complete", flush=True)
