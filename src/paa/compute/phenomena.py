from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from math import acos, pi
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
from skyfield import almanac, eclipselib
from skyfield.api import Loader, wgs84
from skyfield.constants import ERAD
from skyfield.framelib import ecliptic_frame
from skyfield.functions import angle_between, length_of

SUN_RADIUS_KM = 695700.0
MOON_RADIUS_KM = 1737.4

PLANETS = {
    "Mercury": "mercury barycenter",
    "Venus": "venus barycenter",
    "Mars": "mars barycenter",
    "Jupiter": "jupiter barycenter",
    "Saturn": "saturn barycenter",
    "Uranus": "uranus barycenter",
    "Neptune": "neptune barycenter",
}


def circle_overlap_fraction(radius: float, occulter_radius: float, separation: float) -> float:
    """Return the fraction of the first circle covered by the second."""
    if separation >= radius + occulter_radius:
        return 0.0
    if separation <= abs(radius - occulter_radius):
        covered_radius = min(radius, occulter_radius)
        return min(1.0, (covered_radius / radius) ** 2)
    first_cosine = (separation**2 + radius**2 - occulter_radius**2) / (
        2 * separation * radius
    )
    second_cosine = (separation**2 + occulter_radius**2 - radius**2) / (
        2 * separation * occulter_radius
    )
    first = radius**2 * acos(max(-1.0, min(1.0, first_cosine)))
    second = occulter_radius**2 * acos(max(-1.0, min(1.0, second_cosine)))
    triangle = 0.5 * (
        (-separation + radius + occulter_radius)
        * (separation + radius - occulter_radius)
        * (separation - radius + occulter_radius)
        * (separation + radius + occulter_radius)
    ) ** 0.5
    return (first + second - triangle) / (pi * radius**2)


def _row(
    moment,
    timezone: ZoneInfo,
    *,
    category: str,
    target: str,
    event: str,
    value: str,
    visibility: str,
    altitude_deg: float | None,
    details: str,
) -> dict:
    return {
        "datetime_local": moment.utc_datetime().astimezone(timezone).isoformat(),
        "category": category,
        "target": target,
        "event": event,
        "value": value,
        "visibility": visibility,
        "altitude_deg": "" if altitude_deg is None else round(altitude_deg, 2),
        "details": details,
        **_ECLIPSE_FIELDS,
    }


def _local_iso(moment, timezone: ZoneInfo) -> str:
    return moment.utc_datetime().astimezone(timezone).isoformat(timespec="seconds")


def _peak_offset(depth, offsets) -> float:
    """Refine the best point in a sampled, single eclipse pass."""
    index = int(np.argmax(depth(offsets)))
    left = float(offsets[max(index - 1, 0)])
    right = float(offsets[min(index + 1, len(offsets) - 1)])
    while right - left > 0.5:
        first = (2 * left + right) / 3
        second = (left + 2 * right) / 3
        if depth(first) < depth(second):
            left = first
        else:
            right = second
    return float(max((left, (left + right) / 2, right), key=depth))


def _crossing(function, left: float, right: float) -> float:
    left_positive = function(left) > 0
    while right - left > 0.5:
        middle = (left + right) / 2
        if (function(middle) > 0) == left_positive:
            left = middle
        else:
            right = middle
    return (left + right) / 2


def _contacts(depth, peak: float) -> tuple[float, float] | None:
    if depth(peak) <= 0:
        return None
    limit = 4 * 3600
    return _crossing(depth, -limit, peak), _crossing(depth, peak, limit)


def _visible_intervals(horizon, bounds: tuple[float, float]) -> list[tuple[float, float]]:
    """Intersect the eclipse with the approximate upper-limb horizon."""
    start, end = bounds
    samples = np.linspace(start, end, max(2, int((end - start) / 30) + 2))
    above = horizon(samples) > 0
    edges = [start]
    for index in np.flatnonzero(above[:-1] != above[1:]):
        edges.append(_crossing(horizon, float(samples[index]), float(samples[index + 1])))
    edges.append(end)
    return list(zip(edges[int(not above[0])::2], edges[1 + int(not above[0])::2]))


def _intersect(bounds, intervals):
    start, end = bounds
    return [(max(start, a), min(end, b)) for a, b in intervals if max(start, a) < min(end, b)]


def _eclipse_rating(
    target: str, phase: str, magnitude: float, altitude: float
) -> tuple[str, str]:
    if target == "Sun":
        if phase == "Total":
            expectation = "The Moon covers the Sun completely during totality."
        elif phase == "Annular":
            expectation = "A bright ring surrounds the Moon during annularity."
        else:
            expectation = "The Moon takes a bite out of the Sun."
        expectation += " Use certified eclipse glasses for direct viewing whenever the Sun’s bright disc is visible."
        rating = "excellent" if phase == "Total" else "good"
    elif phase == "Total":
        expectation = "The Moon darkens and may turn copper-red during totality."
        rating = "excellent"
    elif phase == "Umbral":
        expectation = "Earth’s dark shadow takes a bite out of the Moon."
        rating = "good"
    elif magnitude < 0.6:
        return "poor", "No shading is expected to be visible."
    else:
        expectation = "Look for subtle shading along one edge of the Moon near maximum."
        rating = "good" if magnitude >= 0.8 else "fair"
    if altitude < 10:
        expectation += f" The {target} is low at greatest visible depth."
        rating = "fair"
    return rating, expectation


def _eclipse_row(
    *, centre, timezone: ZoneInfo, maximum: float, target: str, event: str,
    phases, altitude, horizon, depth, measures,
) -> dict:
    """Export the contacts, their above-horizon intervals and local depth."""
    def stamp(offset):
        return _local_iso(centre + offset / 86400, timezone)

    outer = phases[0][1]
    visible = _visible_intervals(horizon, outer)
    peak_visible = any(start <= maximum <= end for start, end in visible)
    result = _row(
        centre + maximum / 86400, timezone, category="Eclipse", target=target, event=event,
        value="", visibility="Below horizon", altitude_deg=float(altitude(maximum)),
        details=f"The {target} is below the horizon for this event.",
    )
    result["datetime_local"] = stamp(maximum)
    result["observing_rating"] = "poor"
    result["eclipse_phases"] = json.dumps([
        {
            "phase": name,
            "start_local": stamp(start),
            "end_local": stamp(end),
            "above_horizon": [
                [stamp(a), stamp(b)] for a, b in _intersect((start, end), visible)
            ],
        }
        for name, (start, end) in phases
    ], separators=(",", ":"))
    if not visible:
        return result

    candidates = [min(max(maximum, start), end) for start, end in visible]
    best = max(candidates, key=depth)
    best_altitude = float(altitude(best))
    deepest_phase = next(
        name for name, (start, end) in reversed(phases) if start <= best <= end
    )
    values, label, magnitude = measures(best, deepest_phase)
    rating, expectation = _eclipse_rating(target, deepest_phase, magnitude, best_altitude)
    all_visible = visible == [outer]
    result.update(
        value=label,
        visibility=("Entire eclipse above horizon" if all_visible else
                    "Part above horizon; maximum above horizon" if peak_visible else
                    "Part above horizon; maximum below horizon"),
        details=expectation,
        observing_rating=rating,
        best_visible_datetime_local=stamp(best),
        best_visible_phase=deepest_phase,
        best_visible_altitude_deg=round(best_altitude, 2),
        **values,
    )
    return result


_ECLIPSE_FIELDS = dict.fromkeys((
    "eclipse_phases", "best_visible_datetime_local", "best_visible_phase", "best_visible_altitude_deg",
    "solar_magnitude", "solar_obscuration_pct", "penumbral_magnitude", "umbral_magnitude",
    "observing_rating",
), "")


def _solar_eclipses(
    year: int, ephemeris, timescale, observer, timezone: ZoneInfo
) -> list[dict]:
    start, stop = _local_year(year, timescale, timezone)
    moments, phases = almanac.find_discrete(start - 1, stop + 1, almanac.moon_phases(ephemeris))
    sun, moon = ephemeris["sun"], ephemeris["moon"]
    rows = []
    for centre, phase in zip(moments, phases, strict=True):
        if int(phase) != 0:
            continue

        def geometry(offset, centre=centre):
            here = observer.at(centre + offset / 86400)
            solar = here.observe(sun).apparent()
            lunar = here.observe(moon).apparent()
            return (solar.separation_from(lunar).radians,
                    np.arcsin(SUN_RADIUS_KM / solar.distance().km),
                    np.arcsin(MOON_RADIUS_KM / lunar.distance().km))

        def depth(offset):
            separation, sun_radius, moon_radius = geometry(offset)
            return (sun_radius + moon_radius - separation) / (2 * sun_radius)

        def central_depth(offset):
            separation, sun_radius, moon_radius = geometry(offset)
            return abs(sun_radius - moon_radius) - separation

        def altitude(offset, centre=centre):
            return observer.at(centre + offset / 86400).observe(sun).apparent().altaz()[0].degrees

        def measures(offset, phase_name):
            separation, sun_radius, moon_radius = map(float, geometry(offset))
            magnitude = ((sun_radius + moon_radius - separation) / (2 * sun_radius)
                         if phase_name == "Partial" else moon_radius / sun_radius)
            obscuration = 100 * circle_overlap_fraction(sun_radius, moon_radius, separation)
            return (
                {"solar_magnitude": round(magnitude, 5), "solar_obscuration_pct": round(obscuration, 3)},
                f"Solar magnitude {magnitude:.3f}, {obscuration:.1f}% obscuration",
                magnitude,
            )

        maximum = _peak_offset(depth, np.arange(-14400, 14401, 60))
        contacts = _contacts(depth, maximum)
        if contacts is None or not start.tt <= (centre + maximum / 86400).tt < stop.tt:
            continue
        phase_windows = [("Partial", contacts)]
        central_maximum = _peak_offset(central_depth, np.linspace(*contacts, 41))
        central_contacts = _contacts(central_depth, central_maximum)
        if central_contacts:
            _, sun_radius, moon_radius = geometry(central_maximum)
            phase_windows.append(("Total" if moon_radius >= sun_radius else "Annular", central_contacts))
        rows.append(_eclipse_row(
            centre=centre, timezone=timezone, maximum=maximum, target="Sun",
            event=f"{phase_windows[-1][0]} solar eclipse", phases=phase_windows,
            altitude=altitude, horizon=lambda offset: altitude(offset) + 0.8333,
            depth=depth, measures=measures,
        ))
    return rows


def _local_year(year, timescale, timezone):
    return tuple(timescale.from_datetime(datetime(y, 1, 1, tzinfo=timezone)) for y in (year, year + 1))


def _lunar_eclipses(
    year: int, ephemeris, timescale, observer, timezone: ZoneInfo
) -> list[dict]:
    start, stop = _local_year(year, timescale, timezone)
    moments, kinds, _ = eclipselib.lunar_eclipses(start, stop, ephemeris)
    earth, moon, sun = ephemeris["earth"], ephemeris["moon"], ephemeris["sun"]
    rows = []
    for centre, kind in zip(moments, kinds, strict=True):
        def geometry(offset, centre=centre):
            time = centre + offset / 86400
            earth_at = earth.at(time)
            to_sun = (sun.at(time) - earth_at).position.km
            to_moon = (moon.at(time) - earth_at).position.km
            sun_distance, moon_distance = length_of(to_sun), length_of(to_moon)
            separation = angle_between(-to_sun, to_moon)
            moon_radius = np.arcsin(1737.1 / moon_distance)
            # Match Skyfield's Danjon shadow geometry throughout the eclipse.
            shadow = ERAD / 1000 * (1.01 / moon_distance + 1 / sun_distance)
            solar_radius = 696340.0 / sun_distance
            penumbral = (shadow + solar_radius + moon_radius - separation) / (2 * moon_radius)
            umbral = (shadow - solar_radius + moon_radius - separation) / (2 * moon_radius)
            return penumbral, umbral

        def altitude(offset, centre=centre):
            return observer.at(centre + offset / 86400).observe(moon).apparent().altaz()[0].degrees

        def measures(offset, phase_name):
            penumbral, umbral = geometry(offset)
            values = {"penumbral_magnitude": round(float(penumbral), 6),
                      "umbral_magnitude": round(float(umbral), 6)}
            label, magnitude = ("Penumbral", penumbral) if phase_name == "Penumbral" else ("Umbral", umbral)
            precision = 4 if magnitude < 0.01 else 3
            return values, f"{label} magnitude {magnitude:.{precision}f}", float(magnitude)

        phase_windows = []
        for name, depth in (
            ("Penumbral", lambda offset: geometry(offset)[0]),
            ("Umbral", lambda offset: geometry(offset)[1]),
            ("Total", lambda offset: geometry(offset)[1] - 1),
        ):
            bounds = _contacts(depth, 0)
            if bounds is not None:
                phase_windows.append((name, bounds))
        if not phase_windows:
            continue
        rows.append(_eclipse_row(
            centre=centre, timezone=timezone, maximum=0, target="Moon",
            event=f"{eclipselib.LUNAR_ECLIPSES[int(kind)]} lunar eclipse", phases=phase_windows,
            altitude=altitude, horizon=lambda offset: altitude(offset) + 0.8392,
            depth=lambda offset, kind=kind: geometry(offset)[int(kind != 0)], measures=measures,
        ))
    return rows


def _planetary_phenomena(year: int, ephemeris, timescale, timezone: ZoneInfo) -> list[dict]:
    datetimes = [
        datetime(year, 1, 1, tzinfo=UTC) + timedelta(days=day)
        for day in range((datetime(year + 1, 1, 2, tzinfo=UTC) - datetime(year, 1, 1, tzinfo=UTC)).days)
    ]
    times = timescale.from_datetimes(datetimes)
    earth_at = ephemeris["earth"].at(times)
    sun_position = earth_at.observe(ephemeris["sun"]).apparent()
    sun_longitude = sun_position.frame_latlon(ecliptic_frame)[1].radians
    rows: list[dict] = []

    for name in ("Mercury", "Venus"):
        position = earth_at.observe(ephemeris[PLANETS[name]]).apparent()
        separation = position.separation_from(sun_position).degrees
        longitude = position.frame_latlon(ecliptic_frame)[1].radians
        for index in range(1, len(separation) - 1):
            if not (
                separation[index] > separation[index - 1] >= 0
                and separation[index] >= separation[index + 1]
            ):
                continue
            moment = times[index]
            signed = (longitude[index] - sun_longitude[index] + pi) % (2 * pi) - pi
            direction = "Eastern" if signed > 0 else "Western"
            rows.append(
                _row(
                    moment,
                    timezone,
                    category="Planetary phenomena",
                    target=name,
                    event=f"Greatest {direction.lower()} elongation",
                    value=f"{float(separation[index]):.1f}°",
                    visibility="Evening sky" if direction == "Eastern" else "Morning sky",
                    altitude_deg=None,
                    details=f"{direction} of the Sun.",
                )
            )

    for name, ephemeris_name in PLANETS.items():
        position = earth_at.observe(ephemeris[ephemeris_name]).apparent()
        longitude = np.unwrap(position.frame_latlon(ecliptic_frame)[1].radians)
        rate = np.gradient(longitude)
        for index in range(1, len(rate)):
            if (
                rate[index - 1] == 0
                or rate[index] == 0
                or np.sign(rate[index - 1]) == np.sign(rate[index])
            ):
                continue
            moment = times[index]
            direction = (
                "Direct to retrograde" if rate[index - 1] > 0 else "Retrograde to direct"
            )
            rows.append(
                _row(
                    moment,
                    timezone,
                    category="Planetary phenomena",
                    target=name,
                    event="Stationary point",
                    value=direction,
                    visibility="Date applies worldwide",
                    altitude_deg=None,
                    details="Apparent motion changes direction.",
                )
            )

    start = timescale.utc(year, 1, 1)
    stop = timescale.utc(year + 1, 1, 1)
    for name in ("Mars", "Jupiter", "Saturn", "Uranus", "Neptune"):
        moments, states = almanac.find_discrete(
            start,
            stop,
            almanac.oppositions_conjunctions(ephemeris, ephemeris[PLANETS[name]]),
        )
        for moment, state in zip(moments, states, strict=True):
            if int(state) != 1:
                continue
            rows.append(
                _row(
                    moment,
                    timezone,
                    category="Planetary phenomena",
                    target=name,
                    event="Opposition",
                    value="180° solar elongation",
                    visibility="Best annual placement",
                    altitude_deg=None,
                    details="The planet is opposite the Sun and visible for most of the night.",
                )
            )
    return rows


def compute_astronomical_phenomena(
    *,
    year: int,
    latitude_deg: float,
    longitude_deg: float,
    elevation_m: float,
    timezone_name: str,
    source_cache: Path,
    ephemeris_name: str = "de440s.bsp",
) -> list[dict]:
    source_cache.mkdir(parents=True, exist_ok=True)
    loader = Loader(str(source_cache))
    ephemeris = loader(ephemeris_name)
    timescale = loader.timescale()
    observer = ephemeris["earth"] + wgs84.latlon(
        latitude_deg, longitude_deg, elevation_m=elevation_m
    )
    timezone = ZoneInfo(timezone_name)
    rows = [
        *_solar_eclipses(year, ephemeris, timescale, observer, timezone),
        *_lunar_eclipses(year, ephemeris, timescale, observer, timezone),
        *_planetary_phenomena(year, ephemeris, timescale, timezone),
    ]
    rows.sort(key=lambda row: (row["datetime_local"], row["target"], row["event"]))
    return rows
