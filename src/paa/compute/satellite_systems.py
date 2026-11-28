"""Apparent Jupiter and Saturn systems built from cached JPL observer ephemerides."""

from __future__ import annotations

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
from paa.compute.satellite_shadow import shadow_contacts, vectors
from paa.models import Site
from paa.sources.horizons import HorizonsSite
from paa.sources.horizons_apparent import (
    PARENT_QUANTITIES,
    SATELLITE_QUANTITIES,
    fetch,
    observer_rows,
    parameters,
    series_parameters,
    source_record,
)

CADENCE = 10
CONTACT_STEP = 60
AU_KM = 149597870.7
# NASA planetary fact sheets, 1-bar reference spheroids.
RADII = {"Jupiter": (71492., 66854.), "Saturn": (60268., 54364.)}
# NASA Saturnian Rings Fact Sheet. The Cassini Division separates B and A.
SATURN_RINGS_KM = {"C": [74658, 91975], "B": [91975, 117507], "A": [122340, 136780]}
PARENT_COLUMNS = {
    "ra_deg": "R.A.__(a-app)", "dec_deg": "DEC___(a-app)",
    "azimuth_deg": "Azimuth_(a-app)", "altitude_deg": "Elevation_(a-app)",
    "magnitude": "APmag", "illuminated_percent": "Illu%",
    "equatorial_diameter_arcsec": "Ang-diam",
    "observer_longitude_iii_west_deg": "ObsSub-LON",
    "observer_planetodetic_lat_deg": "ObsSub-LAT",
    "sun_longitude_iii_west_deg": "SunSub-LON", "sun_planetodetic_lat_deg": "SunSub-LAT",
    "sun_position_angle_deg": "SN.ang", "pole_position_angle_deg": "NP.ang",
    "distance_au": "delta", "light_time_minutes": "1-way_down_LT", "phase_angle_deg": "S-T-O",
}
MOON_COLUMNS = {
    "east_arcsec": "X_(sat-prim)", "north_arcsec": "Y_(sat-prim)",
    "separation_arcsec": "ang-sep", "angular_diameter_arcsec": "Ang-diam",
    "distance_au": "delta", "magnitude": "APmag",
}
PARENT_INDEX = {name: i for i, name in enumerate(PARENT_COLUMNS)}
MOON_INDEX = {name: i for i, name in enumerate(MOON_COLUMNS)}
PARENT_FIELDS = (*PARENT_COLUMNS, "polar_diameter_arcsec", "observer_planetocentric_lat_deg",
                 "sun_planetocentric_lat_deg", "sun_altitude_deg", "twilight",
                 "above_horizon", "meets_altitude_criteria")
MOON_FIELDS = (*MOON_COLUMNS, "range_behind_planet_km", "visibility_code")
EVENT_FIELDS = (
    "system", "moon", "event", "method", "start_utc", "start_local", "end_utc", "end_local",
    "start_earliest_utc", "start_latest_utc", "end_earliest_utc", "end_latest_utc",
    "start_boundary", "end_boundary", "midpoint_altitude_deg", "midpoint_azimuth_deg",
    "midpoint_sun_altitude_deg", "midpoint_twilight", "midpoint_meets_altitude_criteria",
)
EVENT_CODES = {
    "*": frozenset(), "t": frozenset({"transit"}), "O": frozenset({"occultation"}),
    "p": frozenset({"umbral_eclipse"}), "u": frozenset({"umbral_eclipse", "total_eclipse"}),
    "P": frozenset({"occultation", "umbral_eclipse"}),
    "U": frozenset({"occultation", "umbral_eclipse", "total_eclipse"}),
}
UNSUPPORTED = {
    "callisto_shadow_transit": "Independent April timing differs by almost six minutes.",
    "saturn_shadow_transit": "No independent validation of Saturn shadow contacts.",
    "jupiter_shadow_finite_limb": "Only visible shadow-axis crossings are calculated.",
    "moon_moon_mutual_events": "Only contacts with a parent planet are calculated.",
    "ring_occultation": "Disc contacts exclude Saturn’s rings; ring contacts are unvalidated.",
}


def planetocentric_latitude(planetodetic_deg, radii):
    a, c = radii
    return np.rad2deg(np.arctan((c / a) ** 2 * np.tan(np.deg2rad(planetodetic_deg))))


def projected_polar_diameter(equatorial_diameter, centric_lat_deg, radii):
    a, c = radii
    tilt = np.deg2rad(centric_lat_deg)
    return equatorial_diameter * np.hypot(np.sin(tilt), (c / a) * np.cos(tilt))


def apparent_offsets(primary_ra, primary_dec, satellite_ra, satellite_dec):
    dra = (satellite_ra - primary_ra + 180.) % 360. - 180.
    return dra * np.cos(np.deg2rad(primary_dec)) * 3600, (satellite_dec - primary_dec) * 3600


def _value(row, name):
    value = row[name]
    return float(value) if value not in {"", "n.a.", "n/a"} else float("nan")


def _series(raw, columns, start, end, step, *, satellite=False):
    seconds, values, codes = [], [], []
    for at, row in observer_rows(raw):
        seconds.append(int(at.timestamp()))
        values.append([_value(row, label) for label in columns.values()])
        if satellite:
            codes.append(row["vis."].removeprefix("/"))
    if seconds != list(range(start, end + 1, step)):
        raise ValueError("Horizons series does not cover the requested complete UTC grid")
    if satellite and set(codes) - EVENT_CODES.keys():
        raise ValueError(f"Unexpected Horizons satellite visibility code: {set(codes)}")
    return np.array(values), codes


def _row(values):
    return [round(float(v), 8) if np.isfinite(v) else None for v in values]


def _timestamp(value):
    return datetime.fromtimestamp(float(value), UTC).isoformat()


def contact_brackets(times, coarse_codes, fine_codes, start, stop):
    """Pair changes in the authoritative limb-to-limb flags with UTC brackets."""
    codes = dict(zip(times, coarse_codes, strict=True))
    codes.update(fine_codes)
    ordered = sorted(codes.items())
    contacts = []
    active = {event: None for event in EVENT_CODES[ordered[0][1]]}
    for (left, old), (right, new) in pairwise(ordered):
        if old == new:
            continue
        before, after = EVENT_CODES[old], EVENT_CODES[new]
        for event in sorted(before - after):
            begin = active.pop(event)
            contacts.append((event, begin, (left, right)))
        for event in sorted(after - before):
            active[event] = left, right
    contacts.extend((event, begin, None) for event, begin in sorted(active.items()))
    for event, ingress, egress in contacts:
        begin = start if ingress is None else sum(ingress) / 2
        finish = stop if egress is None else sum(egress) / 2
        if begin < stop and finish > start:
            yield event, max(start, begin), min(stop, finish), ingress, egress


def refinement_epochs(times, coarse_codes, sat, parent, primary_radius):
    """Request one-minute classifications wherever an edge can cross the disc or shadow."""
    angles = np.deg2rad(sat[:, :2] / 3600)
    distance = sat[:, MOON_INDEX["distance_au"]] * AU_KM
    depth = parent[:, PARENT_INDEX["distance_au"]] * AU_KM - distance
    space = np.column_stack((angles * distance[:, None], depth))
    phase, pa = np.deg2rad(parent[:, PARENT_INDEX["phase_angle_deg"]]), np.deg2rad(
        parent[:, PARENT_INDEX["sun_position_angle_deg"]]
    )
    sun = np.column_stack((np.sin(phase) * np.sin(pa), np.sin(phase) * np.cos(pa),
                           np.cos(phase)))
    axial = np.sum(space * sun, axis=1)
    shadow_distance = np.linalg.norm(space - axial[:, None] * sun, axis=1)
    radius = np.deg2rad(sat[:, MOON_INDEX["angular_diameter_arcsec"]] / 7200) * distance
    margins = np.column_stack((
        np.linalg.norm(space[:, :2], axis=1) - primary_radius - radius,
        shadow_distance - primary_radius - radius,
    ))
    motion = np.linalg.norm(np.diff(space, axis=0), axis=1)
    near = np.min(np.abs(margins), axis=1)
    change = np.array(coarse_codes)
    candidate = (change[1:] != change[:-1]) | (
        np.minimum(near[1:], near[:-1]) <= motion * 1.1
    )
    return tuple(int(t + offset) for t in times[:-1][candidate]
                 for offset in range(CONTACT_STEP, CADENCE * 60, CONTACT_STEP))


def _contacts(target, station, times, codes, sat, parent, system, cache, sources):
    epochs = refinement_epochs(times, codes, sat, parent, RADII[system][0])
    fine = {}
    if not epochs:
        return fine
    params = parameters(target, station, "12")
    for start in range(0, len(epochs), 10000):
        batch = epochs[start:start + 10000]
        raw, key = fetch(params, cache, batch)
        rows = {int(at.timestamp()): row["vis."].removeprefix("/")
                for at, row in observer_rows(raw)}
        if rows.keys() != set(batch) or set(rows.values()) - EVENT_CODES.keys():
            raise ValueError("Horizons contact refinement returned unexpected times or flags")
        sources.append({**source_record(raw, key, params), "contact_epochs": len(batch)})
        fine.update(rows)
    return fine


def _event_rows(contacts, system, moon, zone, times, parent, solar_series, start, stop):
    for event, left, right, ingress, egress in contacts:
        if right <= left:
            continue
        mid = (left + right) / 2
        alt = float(np.interp(mid, times, parent[:, 3]))
        az = float(np.rad2deg(np.interp(mid, times, np.unwrap(np.deg2rad(parent[:, 2])))) % 360)
        sun = float(np.interp(mid, times, solar_series))
        boundaries = {"start_boundary": "coverage" if left == start else "contact",
                      "end_boundary": "coverage" if right == stop else "contact"}
        for prefix, bracket in (("start", ingress), ("end", egress)):
            if bracket and boundaries[f"{prefix}_boundary"] == "contact":
                boundaries.update({
                    f"{prefix}_earliest_utc": _timestamp(bracket[0]),
                    f"{prefix}_latest_utc": _timestamp(bracket[1]),
                })
        yield {
            "system": system, "moon": moon, "event": event, **boundaries,
            "method": ("oblate_disc_shadow_axis" if event == "shadow_axis_transit"
                       else "horizons_visibility_code"),
            "start_utc": _timestamp(left), "start_local": stamp(left, zone)["timestamp_local"],
            "end_utc": _timestamp(right), "end_local": stamp(right, zone)["timestamp_local"],
            "midpoint_altitude_deg": round(alt, 5), "midpoint_azimuth_deg": round(az, 5),
            "midpoint_sun_altitude_deg": round(sun, 5), "midpoint_twilight": twilight(sun),
            "midpoint_meets_altitude_criteria": alt > 0 and sun <= SUN_LIMIT,
        }


def generate(year: int, site: Site, kernel: Path, config: Path, cache: Path, out: Path) -> None:
    settings = yaml.safe_load((config / "horizons_objects.yaml").read_text())
    zone = ZoneInfo(site.timezone)
    site_spec = HorizonsSite(site.latitude_deg, site.longitude_deg, site.elevation_m)
    begin = local_noon(date(year, 1, 1), zone)
    end = local_noon(date(year + 1, 1, 1), zone)
    step = CADENCE * 60
    first, last = begin - timedelta(seconds=step), end + timedelta(seconds=step)
    times = np.arange(int(first.timestamp()), int(last.timestamp()) + 1, step)
    with PlanetaryCircumstances(site, kernel) as engine:
        sun = np.concatenate([engine.altitude(chunk, "sun")
                              for chunk in np.array_split(times, 24)])
    events, systems = [], {}
    out.mkdir(parents=True, exist_ok=True)
    for system, radii in RADII.items():
        sources = []
        system_id = system.lower()
        print(f"[satellite systems] {site.id} {year} {system}", flush=True)
        major_id = str(settings["major_planets"][system])
        params = series_parameters(major_id, site_spec, PARENT_QUANTITIES, first, last, CADENCE)
        raw, key = fetch(params, cache)
        parent, _ = _series(raw, PARENT_COLUMNS, times[0], times[-1], step)
        parent_source = source_record(raw, key, params)
        if not any("West-longitude positive" in line for line in parent_source["models"]):
            raise ValueError(f"Horizons {system} longitude convention changed")
        sources.append(parent_source)
        observer_lat = planetocentric_latitude(parent[:, PARENT_INDEX["observer_planetodetic_lat_deg"]], radii)
        sun_lat = planetocentric_latitude(parent[:, PARENT_INDEX["sun_planetodetic_lat_deg"]], radii)
        diam = projected_polar_diameter(parent[:, PARENT_INDEX["equatorial_diameter_arcsec"]], observer_lat, radii)
        extra = np.column_stack((diam, observer_lat, sun_lat, sun))
        tracks = {}
        moons = settings[f"{system_id}_moons"]
        coordinate_error = {}
        for moon, target in moons.items():
            print(f"[satellite systems] {site.id} {moon}: coordinates and contacts", flush=True)
            sat_columns = {**MOON_COLUMNS, "ra_deg": "R.A.__(a-app)", "dec_deg": "DEC___(a-app)"}
            p = series_parameters(str(target), site_spec, SATELLITE_QUANTITIES, first, last, CADENCE)
            raw, key = fetch(p, cache)
            satellite, codes = _series(raw, sat_columns, times[0], times[-1], step, satellite=True)
            sources.append(source_record(raw, key, p))
            x, y = apparent_offsets(parent[:, 0], parent[:, 1], satellite[:, -2], satellite[:, -1])
            error = float(np.max(np.hypot(x - satellite[:, 0], y - satellite[:, 1])))
            if error > .003:
                raise ValueError(f"Horizons ΔRA/ΔDec disagree with quantity 6 for {moon}: {error}")
            coordinate_error[moon] = round(error, 7)
            fine = _contacts(str(target), site_spec, times, codes, satellite, parent,
                             system, cache, sources)
            contacts = contact_brackets(times, codes, fine, begin.timestamp(), end.timestamp())
            events.extend(_event_rows(contacts, system, moon, zone, times, parent, sun,
                                      begin.timestamp(), end.timestamp()))
            moon_km = satellite[:, MOON_INDEX["distance_au"]] * AU_KM
            parent_km = parent[:, PARENT_INDEX["distance_au"]] * AU_KM
            if system == "Jupiter" and moon != "Callisto":
                geometry = vectors(
                    satellite[:, :2], moon_km, parent_km,
                    parent[:, PARENT_INDEX["phase_angle_deg"]],
                    parent[:, PARENT_INDEX["sun_position_angle_deg"]], observer_lat,
                    parent[:, PARENT_INDEX["pole_position_angle_deg"]],
                )
                shadows = shadow_contacts(times, geometry, radii, begin.timestamp(), end.timestamp())
                events.extend(_event_rows(shadows, system, moon, zone, times, parent, sun,
                                          begin.timestamp(), end.timestamp()))
            behind = moon_km - parent_km
            tracks[moon] = (np.column_stack((satellite[:, :6], behind)), codes)
        for month in range(1, 13):
            day = date(year, month, 1)
            following = (day + timedelta(days=32)).replace(day=1)
            lo, hi = np.searchsorted(times, [local_noon(day, zone).timestamp(),
                                              local_noon(following, zone).timestamp()])
            # Include closing sample for interpolation through the end of the last night.
            span = slice(lo, hi + 1)
            circumstances = [
                _row(np.concatenate((row, additions))) + [twilight(additions[-1]),
                    bool(row[3] > 0), bool(row[3] > 0 and additions[-1] <= SUN_LIMIT)]
                for row, additions in zip(parent[span], extra[span], strict=True)
            ]
            write_payload(out / f"satellite-{system_id}-{month:02d}.json.gz", {
                "start_utc": _timestamp(times[lo]), "step_seconds": step,
                "parent": circumstances, "moons": {moon: [_row(row) + [code] for row, code
                  in zip(values[span], codes[span], strict=True)]
                  for moon, (values, codes) in tracks.items()},
            })
        systems[system_id] = {
            "parent_fields": PARENT_FIELDS, "moon_fields": MOON_FIELDS, "moons": list(moons),
            "reference_radii_km": radii, "quantity_6_max_error_arcsec": coordinate_error,
            "months": [f"satellite-{system_id}-{month:02d}.json.gz" for month in range(1, 13)],
            "sources": sources,
        }
    systems["saturn"]["rings_km"] = SATURN_RINGS_KM
    events.sort(key=lambda row: (row["start_utc"], row["system"], row["moon"], row["event"]))
    _write_csv(out / "satellite_events.csv", EVENT_FIELDS, events)
    write_payload(out / "satellite-events.json.gz", {
        "fields": EVENT_FIELDS, "events": [[event.get(field) for field in EVENT_FIELDS]
                                          for event in events],
    })
    (out / "satellite-systems.json").write_text(json.dumps({
        "schema": 1, "year": year, "site": site.id, "timezone": site.timezone,
        "cadence_seconds": step, "contact_bracket_seconds": CONTACT_STEP,
        "axes": {"east_arcsec": "positive left in north-up", "north_arcsec": "positive up"},
        "frame": "Topocentric apparent Earth equator and equinox of date, airless Horizons",
        "interpolation": "linear east/north; unwrap angles before interpolation",
        "geometry": {"ring_opening": "signed observer_planetocentric_lat_deg",
                     "ring_major_pa": "(pole_position_angle_deg + 90) modulo 180",
                     "near_side": "south of projected equator when opening is positive"},
        "saturn_ring_radius_source": "https://nssdc.gsfc.nasa.gov/planetary/factsheet/satringfact.html",
        "shadow_model": "Central ray from Jupiter moon away from Sun to visible oblate limb",
        "unsupported": UNSUPPORTED, "systems": systems,
    }, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"[satellite systems] {site.id}: {len(events)} classified events", flush=True)
