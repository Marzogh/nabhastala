"""Compare staged Skyfield/DE440s data with Astropy/ERFA using the same kernel."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

import numpy as np
from astropy import units as u
from astropy.constants import c
from astropy.coordinates import (
    AltAz,
    EarthLocation,
    SkyCoord,
    angular_separation,
    get_body,
    get_body_barycentric,
    solar_system_ephemeris,
)
from astropy.time import Time
from astropy.utils import iers

from paa.build_state import BuildState
from paa.compute.galactic_centre import (
    DEC_DEG,
    GC,
    GC_AZ,
    ILLUM,
    MOON,
    MOON_AZ,
    RA_DEG,
    SEPARATION,
    SUN,
    Circumstances,
    local_noon,
    read_events,
)
from paa.config import load_sites

TOLERANCES = {
    SUN: 0.003,
    MOON: 0.003,
    MOON_AZ: 0.02,
    GC: 0.003,
    GC_AZ: 0.02,
    SEPARATION: 0.003,
    ILLUM: 0.0001,
    "event_seconds": 2,
}
QUARTER_MONTHS = (1, 4, 7, 10)
NEAR_ZENITH_ALTITUDE_DEG = 85.0
NEAR_ZENITH_SEPARATION_DEG = 0.003
ALTITUDE_BY_AZIMUTH = {MOON_AZ: MOON, GC_AZ: GC}


class AstropyObservations:
    def __init__(self, site):
        self.location = EarthLocation.from_geodetic(
            site.longitude_deg * u.deg, site.latitude_deg * u.deg, site.elevation_m * u.m
        )
        self.target = SkyCoord(ra=RA_DEG * u.deg, dec=DEC_DEG * u.deg, frame="icrs")

    def evaluate(self, seconds, fields):
        instants = Time(seconds, format="unix", scale="utc", location=self.location)
        _, status = iers.earth_orientation_table.get().ut1_utc(instants, return_status=True)
        if np.any(status < 0):
            raise ValueError("Independent check falls outside the bundled IERS UT1 table")
        frame = AltAz(obstime=instants, location=self.location, pressure=0 * u.hPa)
        results = {}
        if SUN in fields:
            results[SUN] = get_body("sun", instants, self.location).transform_to(frame).alt.deg
        if {MOON, MOON_AZ, ILLUM, SEPARATION}.intersection(fields):
            moon_position = get_body("moon", instants, self.location)
            moon = moon_position.transform_to(frame)
            results.update({MOON: moon.alt.deg, MOON_AZ: moon.az.deg})
            if ILLUM in fields:
                # Independent phase geometry, with the Moon at emission and
                # the Sun and topocentric observer at reception.
                moon_bary = get_body_barycentric("moon", instants - moon_position.distance / c)
                solar = get_body_barycentric("sun", instants) - moon_bary
                observer = (
                    get_body_barycentric("earth", instants)
                    + self.location.get_gcrs_posvel(instants)[0]
                    - moon_bary
                )
                cosine = np.sum(solar.xyz * observer.xyz, axis=0) / (solar.norm() * observer.norm())
                results[ILLUM] = ((1 + cosine) / 2).value
        if {GC, GC_AZ, SEPARATION}.intersection(fields):
            gc = self.target.transform_to(frame)
            results.update({GC: gc.alt.deg, GC_AZ: gc.az.deg})
        if SEPARATION in fields:
            results[SEPARATION] = moon.separation(gc).deg
        return results


def independent_event_seconds(observer, events):
    groups = defaultdict(list)
    for row in events:
        groups[row["field"] if row["direction"] != "transit" else "transit"].append(row)
    results = {}
    for group, grouped_events in groups.items():
        skyfield_seconds = np.array(
            [datetime.fromisoformat(row["timestamp_utc"]).timestamp() for row in grouped_events]
        )
        fields = (GC_AZ,) if group == "transit" else (group,)
        thresholds = (
            np.zeros(len(grouped_events))
            if group == "transit"
            else np.array([float(row["threshold"]) for row in grouped_events])
        )

        def residual(seconds, fields=fields, group=group, thresholds=thresholds):
            values = observer.evaluate(seconds, fields)[fields[0]]
            return np.sin(np.deg2rad(values)) if group == "transit" else values - thresholds

        left, right = skyfield_seconds - 20, skyfield_seconds + 20
        left_positive = residual(left) > 0
        if np.any(left_positive == (residual(right) > 0)):
            raise ValueError(f"Astropy could not bracket {group} within ±20 seconds")
        for _ in range(13):
            middle = (left + right) / 2
            move_left = left_positive == (residual(middle) > 0)
            left = np.where(move_left, middle, left)
            right = np.where(move_left, right, middle)
        for row, error in zip(
            grouped_events, abs((left + right) / 2 - skyfield_seconds), strict=True
        ):
            results[(row["event"], row["timestamp_utc"])] = float(error)
    return results


def position_errors(computed, reference) -> tuple[dict, dict]:
    maxima = {}
    azimuth_details = {}
    for field, expected in reference.items():
        difference = computed[field] - expected
        if field in ALTITUDE_BY_AZIMUTH:
            altitude = ALTITUDE_BY_AZIMUTH[field]
            reference_alt = reference[altitude]
            computed_alt = computed[altitude]
            near = np.maximum(reference_alt, computed_alt) >= NEAR_ZENITH_ALTITUDE_DEG
            difference = (difference + 180) % 360 - 180
            distance = angular_separation(
                computed[field][near] * u.deg,
                computed_alt[near] * u.deg,
                expected[near] * u.deg,
                reference_alt[near] * u.deg,
            ).to_value(u.deg)
            azimuth_details[field] = {
                "raw_max_azimuth_deg": float(np.max(np.abs(difference), initial=0)),
                "near_zenith_samples": int(near.sum()),
                "max_near_zenith_separation_deg": float(np.max(distance, initial=0)),
            }
            difference = difference[~near]
        maxima[field] = float(np.max(np.abs(difference), initial=0))
    return maxima, azimuth_details


def verify_site(state: BuildState) -> dict:
    year = state.year
    events = read_events(state.edition / "data/galactic_centre_events.csv")
    by_name = defaultdict(list)
    for row in events:
        if row["threshold"] or row["direction"] == "transit":
            by_name[row["event"]].append(row)
    selected_events = []
    regular = []
    for month in QUARTER_MONTHS:
        day = date(year, month, 15)
        noon = local_noon(day, state.zone).timestamp()
        regular.extend(noon + hours * 3600 for hours in (0, 6, 12, 18))
        for rows in by_name.values():
            closest = min(
                rows,
                key=lambda row: abs(
                    datetime.fromisoformat(row["timestamp_utc"]).timestamp() - noon
                ),
            )
            selected_events.append(closest)
    seconds = np.array(
        regular
        + [datetime.fromisoformat(row["timestamp_utc"]).timestamp() for row in selected_events]
    )
    fields = tuple(field for field in TOLERANCES if field != "event_seconds")
    observer = AstropyObservations(state.site)
    print(
        f"[independent] {state.site.id}: {len(seconds)} positions, {len(selected_events)} events",
        flush=True,
    )
    with solar_system_ephemeris.set(str(state.kernel_path.resolve())):
        reference = observer.evaluate(seconds, fields)
        event_errors = independent_event_seconds(observer, selected_events)
    with Circumstances(state.site, state.kernel_path) as engine:
        computed = engine.evaluate(seconds)
    maxima, azimuth_details = position_errors(
        computed, {field: reference[field] for field in fields}
    )
    maxima["event_seconds"] = max(event_errors.values())
    by_event = defaultdict(float)
    for (name, _), error in event_errors.items():
        by_event[name] = max(by_event[name], error)
    return {
        "positions": len(seconds),
        "events": len(event_errors),
        "max_errors": maxima,
        "azimuth_checks": azimuth_details,
        "max_event_seconds": dict(sorted(by_event.items())),
        "passed": all(
            np.isfinite(value) and value <= TOLERANCES[field] for field, value in maxima.items()
        )
        and all(
            details["max_near_zenith_separation_deg"] <= NEAR_ZENITH_SEPARATION_DEG
            for details in azimuth_details.values()
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", required=True, type=int)
    parser.add_argument("--config-dir", type=Path, default=Path("config"))
    parser.add_argument("--output", type=Path, default=Path("output"))
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    iers.conf.auto_download = False
    # Use the packaged IERS table even if its prediction date is older
    # than Astropy's default refresh interval. Reject extrapolated dates.
    iers.conf.auto_max_age = None
    print(f"[independent] tolerances {json.dumps(TOLERANCES)}", flush=True)
    print(
        f"[independent] at or above {NEAR_ZENITH_ALTITUDE_DEG:g}° altitude, "
        f"check angular separation within {NEAR_ZENITH_SEPARATION_DEG:g}°",
        flush=True,
    )
    table = iers.earth_orientation_table.get()
    print(
        f"[independent] bundled IERS MJD coverage "
        f"{table['MJD'][0].value:g} to {table['MJD'][-1].value:g}; "
        f"predictions from {table.meta.get('predictive_mjd')}",
        flush=True,
    )
    results = {}
    for site in load_sites(args.config_dir / "sites.yaml"):
        result = verify_site(BuildState(args.year, site.id, args.config_dir, args.output))
        print(
            f"[independent] {site.id}: {'PASS' if result['passed'] else 'FAIL'} "
            f"{json.dumps(result['max_errors'])}",
            flush=True,
        )
        results[site.id] = result
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(
            {
                "year": args.year,
                "tolerances": TOLERANCES,
                "near_zenith": {
                    "min_altitude_deg": NEAR_ZENITH_ALTITUDE_DEG,
                    "max_separation_deg": NEAR_ZENITH_SEPARATION_DEG,
                },
                "iers_prediction_starts_mjd": table.meta.get("predictive_mjd"),
                "sites": results,
            },
            indent=2,
        )
        + "\n"
    )
    return int(not all(result["passed"] for result in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
