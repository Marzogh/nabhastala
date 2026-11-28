"""Compare the planetary planner data with Astropy and separately sampled Horizons data."""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
from datetime import date, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import yaml
from astropy import units as u
from astropy.coordinates import AltAz, EarthLocation, get_body, get_sun, solar_system_ephemeris
from astropy.time import Time
from astropy.utils import iers

from paa.compute.ephemeris import PLANETS
from paa.compute.galactic_centre import local_noon
from paa.compute.jupiter_grs import displacement
from paa.compute.planetary_nights import PlanetaryCircumstances
from paa.compute.satellite_systems import (
    CADENCE,
    EVENT_CODES,
    MOON_COLUMNS,
    _series,
)
from paa.config import load_sites
from paa.paths import site_year_dir
from paa.sources.horizons import HorizonsSite
from paa.sources.horizons_apparent import SATELLITE_QUANTITIES, fetch, series_parameters


def _read(path):
    with path.open(encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def _direction(altitude, azimuth):
    altitude, azimuth = np.deg2rad(altitude), np.deg2rad(azimuth)
    return np.column_stack((
        np.cos(altitude) * np.cos(azimuth),
        np.cos(altitude) * np.sin(azimuth),
        np.sin(altitude),
    ))


def planets(site, year, data, kernel):
    zone = ZoneInfo(site.timezone)
    events = _read(data / "planet_observing_events.csv")
    summaries = _read(data / "planet_observing_nights.csv")
    altaz = EarthLocation.from_geodetic(
        site.longitude_deg * u.deg, site.latitude_deg * u.deg, site.elevation_m * u.m
    )
    dates = np.array([local_noon(date(year, m, 15), zone).timestamp() for m in range(1, 13)])
    report = {}
    with PlanetaryCircumstances(site, kernel) as engine, solar_system_ephemeris.set(str(kernel)):
        for planet in PLANETS:
            selected = [float(datetime.fromisoformat(row["timestamp_utc"]).timestamp())
                        for row in events if row["planet"] == planet and row["event"] == "rise"][::31]
            seconds = np.unique(np.r_[np.concatenate([dates + k * 3600 for k in (0, 6, 12, 18)]),
                                      selected])
            common, computed = engine.evaluate(seconds, [planet])
            sky = computed[planet]
            at = Time(seconds, format="unix", scale="utc")
            frame = AltAz(obstime=at, location=altaz, pressure=0 * u.hPa)
            jpl = get_body(planet, at, altaz).transform_to(frame)
            jpl_sun = get_body("sun", at, altaz).transform_to(frame)
            with solar_system_ephemeris.set("builtin"):
                legacy = get_body(planet, at).transform_to(frame)
                legacy_sun = get_sun(at).transform_to(frame)
            direction = _direction(sky[:, 0], sky[:, 1])
            errors = {}
            for name, other, sun in (("astropy_de440s", jpl, jpl_sun),
                                      ("astropy_legacy", legacy, legacy_sun)):
                angular = np.linalg.norm(direction - _direction(other.alt.deg, other.az.deg), axis=1)
                errors[name] = {
                    "altitude_max_deg": float(np.max(np.abs(sky[:, 0] - other.alt.deg))),
                    "sky_separation_max_deg": float(np.rad2deg(2 * np.arcsin(np.max(angular) / 2))),
                    "azimuth_max_deg_below_85": float(np.max(np.abs(displacement(
                        sky[sky[:, 0] < 85, 1], other.az.deg[sky[:, 0] < 85]
                    )))),
                    "solar_altitude_max_deg": float(np.max(np.abs(common[:, 0] - sun.alt.deg))),
                    "elongation_max_deg": float(
                        np.max(np.abs(sky[:, 2] - other.separation(sun).deg))
                    ),
                }
                assert errors[name]["sky_separation_max_deg"] < (
                    .005 if name == "astropy_de440s" else .1
                ), (site.id, planet, errors)
            report[planet] = {"count": len(seconds), **errors}
    assert len(summaries) == len(PLANETS) * (date(year + 1, 1, 1) - date(year, 1, 1)).days
    return report


def satellites(site, year, cache, settings, data):
    loc = HorizonsSite(site.latitude_deg, site.longitude_deg, site.elevation_m)
    zone = ZoneInfo(site.timezone)
    begin = local_noon(date(year, 1, 1), zone) - timedelta(minutes=CADENCE)
    end = local_noon(date(year + 1, 1, 1), zone) + timedelta(minutes=CADENCE)
    result = {}
    exported = _read(data / "satellite_events.csv")

    def read(target, first, last, step):
        params = series_parameters(target, loc, SATELLITE_QUANTITIES, first, last, step)
        raw, digest = fetch(params, cache)
        values, codes = _series(
            raw, MOON_COLUMNS, int(first.timestamp()), int(last.timestamp()), step*60,
            satellite=True,
        )
        return values, codes, digest

    for system in ("jupiter", "saturn"):
        for moon, target in settings[f"{system}_moons"].items():
            print(f"[comparison] {site.id} {moon}: one-minute Horizons reference", flush=True)
            coarse, _, _ = read(str(target), begin, end, CADENCE)
            coarse_time = int(begin.timestamp()) + np.arange(len(coarse)) * CADENCE * 60
            residuals, transitions, references = [], 0, []
            contact_edges = {}
            for row in exported:
                if row["moon"] != moon or row["method"] != "horizons_visibility_code":
                    continue
                for endpoint in ("start", "end"):
                    earliest = row[f"{endpoint}_earliest_utc"]
                    if earliest:
                        latest = row[f"{endpoint}_latest_utc"]
                        contact_edges.setdefault((row["event"], endpoint), set()).add((
                            _epoch(earliest), _epoch(latest),
                        ))

            for month in (3, 8):
                first = local_noon(date(year, month, 9), zone)
                fine, codes, reference = read(str(target), first, first+timedelta(hours=12), 1)
                fine_time = int(first.timestamp()) + np.arange(len(fine))*60
                for axis in (0, 1):
                    assert np.isfinite(fine[:, axis]).all()
                interpolated = np.column_stack([np.interp(fine_time, coarse_time, coarse[:, i])
                                                for i in (0, 1)])
                residuals.extend(np.linalg.norm(interpolated - fine[:, :2], axis=1))
                references.append(reference)
                for i, (a, b) in enumerate(pairwise(codes)):
                    if a == b:
                        continue
                    bracket = (fine_time[i], fine_time[i+1])
                    for endpoint, changed in (
                        ("start", EVENT_CODES[b] - EVENT_CODES[a]),
                        ("end", EVENT_CODES[a] - EVENT_CODES[b]),
                    ):
                        for event in changed:
                            assert bracket in contact_edges[(event, endpoint)], (
                                site.id, moon, event, endpoint, bracket,
                            )
                            transitions += 1
            assert max(residuals) < .05, (site.id, moon, max(residuals))
            result[moon] = {
                "reference_sample_count": len(residuals),
                "maximum_arcsec": float(max(residuals)),
                "rms_arcsec": float(np.sqrt(np.mean(np.square(residuals)))),
                "visibility_code_changes": transitions, "query_sha256": references,
            }
    return result


def magnitudes_and_transits(site, data, kernel):
    from skyfield.almanac import find_discrete, meridian_transits
    from skyfield.api import wgs84

    sky = json.loads((data.parent / "assets/data/sky-data.json").read_text())
    start = _epoch(sky["start"])
    source = json.loads((data / "satellite-systems.json").read_text())
    rows = _read(data / "planet_observing_events.csv")
    result = {"sky_chart_magnitude_max": {}, "horizons_magnitude_model_max": {},
              "meridian_transit_max_seconds": {}}
    with PlanetaryCircumstances(site, kernel) as engine:
        site_topos = wgs84.latlon(site.latitude_deg, site.longitude_deg, elevation_m=site.elevation_m)
        for planet, target in PLANETS.items():
            curve = sky["bodies"][planet.capitalize()]
            idx = np.arange(72, len(curve["samples"])-72, 173)
            shared = np.array([curve["samples"][i][2] for i in idx], dtype=float)
            values = engine.evaluate(start+idx*curve["stepMinutes"]*60, [planet])[1][planet]
            error = float(np.nanmax(np.abs(shared - values[:, 3])))
            assert error < .00001, (site.id, planet, error)
            result["sky_chart_magnitude_max"][planet] = error
            dates = [row for row in rows if row["planet"] == planet
                     and row["event"] == "upper_transit"][::97]
            horizon = meridian_transits(engine.kernel, engine.kernel[target], site_topos)
            errors = []
            for row in dates:
                t = _epoch(row["timestamp_utc"])
                hits, states = find_discrete(engine.time(t-600), engine.time(t+600), horizon)
                actual = [h.utc_datetime().timestamp() for h, state in zip(hits, states, strict=True)
                          if state]
                assert len(actual) == 1
                errors.append(abs(actual[0] - t))
            bound = float(max(errors))
            assert bound < .1, (site.id, planet, bound)
            result["meridian_transit_max_seconds"][planet] = bound
        for system in ("jupiter", "saturn"):
            fields = source["systems"][system]["parent_fields"]
            samples, reference = [], []
            for name in source["systems"][system]["months"]:
                with gzip.open(data / name, "rt") as stream:
                    track = json.load(stream)
                for i in range(0, len(track["parent"]), 491):
                    samples.append(_epoch(track["start_utc"])+i*track["step_seconds"])
                    reference.append(track["parent"][i][fields.index("magnitude")])
            values = engine.evaluate(samples, [system])[1][system][:, 3]
            result["horizons_magnitude_model_max"][system] = float(np.nanmax(
                np.abs(values - np.array(reference, dtype=float))
            ))
    return result


def _epoch(value):
    return datetime.fromisoformat(value).timestamp()


def published_shadow_comparison(data):
    # New Delhi list uses IST. Compare the same astronomical contacts from the Malabar edition.
    reference = [
        ("Io", "02-03T05:04", "02-03T07:21"), ("Io", "02-12T01:27", "02-12T03:43"),
        ("Europa", "02-06T21:51", "02-07T00:45"), ("Europa", "02-14T00:29", "02-14T03:21"),
        ("Ganymede", "02-19T18:27", "02-19T22:04"), ("Ganymede", "02-26T22:24", "02-27T02:02"),
        ("Ganymede", "04-03T18:21", "04-03T21:54"), ("Europa", "04-04T18:45", "04-04T21:33"),
        ("Io", "04-07T22:13", "04-08T00:29"),
    ]
    rows = _read(data / "satellite_events.csv")
    errors = []
    for moon, enter, leave in reference:
        ingress, egress = (_epoch(f"2027-{when}:00+05:30") for when in (enter, leave))
        predicted = min(
            (row for row in rows if row["moon"] == moon and row["event"] == "shadow_axis_transit"),
            key=lambda row: abs(_epoch(row["start_utc"]) - ingress),
        )
        errors.extend((abs(_epoch(predicted["start_utc"]) - ingress),
                       abs(_epoch(predicted["end_utc"]) - egress)))
    maximum = float(max(errors))
    assert maximum < 240, maximum
    return {
        "contacts": len(errors), "maximum_seconds": maximum,
        "rms_seconds": float(np.sqrt(np.mean(np.square(errors)))),
        "sources": ["https://occult.alokm.com/jupiter-moons-2027-02",
                    "https://occult.alokm.com/jupiter-moons-2027-04"],
    }


def _pluto_system_ii(seconds):
    # Independent published approximate formula, evaluated with the same spot model.
    jd = seconds / 86400 + 2440587.5
    mean = np.deg2rad((jd - 2455636.938) * 360 / 4332.89709)
    centre = 5.55 * np.sin(mean)
    angle = np.deg2rad((jd - 2451870.628) * 360 / 398.884 - centre)
    return (181.62 + 870.1869147 * jd + 11*np.sin(angle) + 5*np.cos(angle)
            - 1.25*np.cos(mean) - centre) % 360


def grs_comparison(data):
    out = {}
    with gzip.open(data / "jupiter-grs.json.gz", "rt") as stream:
        export = json.load(stream)
    start, step = _epoch(export["start_utc"]), export["step_seconds"]
    times = start + np.arange(len(export["track"])) * step
    actual = np.array([row[0] for row in export["track"]])
    residuals = displacement(actual, _pluto_system_ii(times))
    transits = export["events"]
    events = np.array([_epoch(row["timestamp_utc"]) for row in transits])
    spot = np.array([row["spot_longitude_deg"] for row in transits])
    difference = np.abs(displacement(spot, _pluto_system_ii(events))) * 86400 / 870.27
    assert float(max(abs(residuals))) < 3.5
    assert not len(difference) or float(max(difference)) < 300
    out["system_ii_reference"] = "https://www.projectpluto.com/grs_form.htm"
    out["system_ii_max_deg"] = float(max(abs(residuals)))
    out["crossing_max_seconds"] = float(max(difference)) if len(difference) else None
    out["crossings_compared"] = len(transits)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=2027)
    parser.add_argument("--output", type=Path, default=Path("output"))
    parser.add_argument("--config", type=Path, default=Path("config"))
    parser.add_argument("--planet-only", action="store_true")
    args = parser.parse_args()
    iers.conf.auto_download = False
    iers.conf.auto_max_age = None
    cfg = yaml.safe_load((args.config / "almanac.yaml").read_text())
    horizon = yaml.safe_load((args.config / "horizons_objects.yaml").read_text())
    kernel = args.output / "_sources/occultations" / cfg["ephemeris"]["ephemeris"]
    with kernel.open("rb") as stream:
        result = {"kernel_sha256": hashlib.file_digest(stream, "sha256").hexdigest(), "sites": {}}
    for site in load_sites(args.config / "sites.yaml"):
        data = site_year_dir(args.output, site.id, args.year) / "data"
        print(f"[comparison] {site.id}: DE440s and legacy Astropy planet directions", flush=True)
        site_result = {"planets": planets(site, args.year, data, kernel)}
        if not args.planet_only:
            site_result["satellites"] = satellites(
                site, args.year, args.output / "_sources/horizons/apparent", horizon, data,
            )
            site_result["grs"] = grs_comparison(data)
            site_result["additional"] = magnitudes_and_transits(site, data, kernel)
            if site.id == "malabar_coast" and args.year == 2027:
                site_result["shadow"] = published_shadow_comparison(data)
        result["sites"][site.id] = site_result
    destination = args.output / f"planetary-audit-{args.year}.json"
    with destination.open("w") as stream:
        json.dump(result, stream, indent=2, sort_keys=True)
    print(f"[comparison] report written to {destination}", flush=True)


if __name__ == "__main__":
    main()
