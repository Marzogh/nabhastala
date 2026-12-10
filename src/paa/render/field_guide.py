"""Select field-guide entries from the edition's existing observing tables."""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from paa.compute.ephemeris import PLANETS
from paa.config import get_site, load_sites, load_yaml
from paa.paths import resolve_site_year_dir, site_year_dir
from paa.render.almanac_views import MINOR_PLANET_NAMES, _read_rows, _truthy, build_month_guide
from paa.render.field_pointings import prepare_pointings

EVENT_LABELS = {
    "transit": "Crosses the disc",
    "occultation": "Passes behind {planet}",
    "umbral_eclipse": "Enters the planet’s shadow",
    "shadow_axis_transit": "Its shadow crosses the disc",
}

FEATURE_ART = {
    "Meteor shower": "art/meteor-shower.webp",
    "Meteor showers": "art/meteor-shower.webp",
    "Galactic Centre": "art/tools/galactic-centre.png",
    "Milky Way": "art/tools/galactic-centre.png",
    "Comets": "art/comet-light.webp",
}


def _instant(value):
    instant = datetime.fromisoformat(value)
    if instant.utcoffset() is None:
        raise ValueError(f"Field-guide time has no UTC offset: {value}")
    return instant


def _midpoint(first, last):
    start = first.astimezone(UTC)
    return start + (last.astimezone(UTC) - start) / 2


def _time(instant, zone, *, date=True):
    local = (instant + timedelta(seconds=30)).astimezone(zone)
    label = local.strftime("%-d %b %H:%M" if date else "%H:%M")
    return f"{label} {local.tzname()}" if zone.key == "Australia/Hobart" else label


def _window(start, end, zone):
    same_day = (start + timedelta(seconds=30)).astimezone(zone).date() == (
        end + timedelta(seconds=30)
    ).astimezone(zone).date()
    return f"{_time(start, zone)} to {_time(end, zone, date=not same_day)}"


def _planets(guide):
    return [
        dict(target=planet.planet, instant=_instant(planet.best_time_local),
             detail=f"{group.period} · {planet.rating.capitalize()}",
             equipment="telescope" if planet.planet == "Neptune" else "",
             image=f"sky/bodies/{planet.planet.lower()}.webp")
        for group in guide.planet_groups for planet in group.planets
        if planet.planet.lower() in PLANETS and planet.best_time_local
    ]


def _satellites(data):
    windows = defaultdict(list)
    for row in _read_rows(data, "planet_observing_intervals.csv"):
        if row["type"] == "altitude_criteria":
            windows[row["planet"].title()].append(
                (_instant(row["start_local"]), _instant(row["end_local"]))
            )
    winners = {}
    for row in _read_rows(data, "satellite_events.csv"):
        event, planet = row["event"], row["system"]
        altitude, sun = (float(row[key]) for key in ("midpoint_altitude_deg", "midpoint_sun_altitude_deg"))
        if (event not in EVENT_LABELS or altitude < 25 or sun > -12
                or row["start_boundary"] != "contact" or row["end_boundary"] != "contact"):
            continue
        start, end = (_instant(row[key]) for key in ("start_local", "end_local"))
        overlaps = [(max(a, start), min(b, end)) for a, b in windows[planet] if a < end and start < b]
        if not overlaps:
            continue
        usable_start, usable_end = max(overlaps, key=lambda pair: pair[1]-pair[0])
        complete = usable_start == start and usable_end == end
        key = start.month, planet, event
        rank = complete, altitude, -start.timestamp()
        if key not in winners or rank > winners[key][0]:
            winners[key] = rank, dict(
                target=planet, label=row["moon"], detail=EVENT_LABELS[event].format(planet=planet),
                image=f"planetary/moons/{row['moon'].lower()}-icon.webp",
                start=start, end=end, instant=_midpoint(start, end),
                usable=None if complete else (usable_start, usable_end), altitude=altitude,
                azimuth=float(row["midpoint_azimuth_deg"]),
            )
    groups = defaultdict(list)
    for (month, _, _), (_, event) in winners.items():
        groups[month].append(event)

    crossings = defaultdict(list)
    for row in _read_rows(data, "jupiter_grs_events.csv"):
        if _truthy(row["meets_altitude_criteria"]) and float(row["sun_altitude_deg"]) <= -12:
            crossings[_instant(row["timestamp_local"]).month].append(row)
    for month, rows in crossings.items():
        row = max(rows, key=lambda r: float(r["jupiter_altitude_deg"]))
        groups[month].append(dict(
            target="Jupiter", label="Great Red Spot", detail="Crosses the centreline",
            instant=_instant(row["timestamp_local"]),
            altitude=float(row["jupiter_altitude_deg"]), azimuth=float(row["jupiter_azimuth_deg"]),
        ))
    return groups


def _other_targets(guide, data):
    prefix = f"{guide.year}-{guide.month:02}-"
    rows = []
    handled = set()
    for filename, kind in (("minor_planets.csv", "minor planet"), ("comets.csv", "comet")):
        for row in _read_rows(data, filename):
            instant = row.get("best_datetime_local", "")
            if not instant.startswith(prefix) or not row.get("best_apmag"):
                continue
            target = row["target"]
            magnitude = float(row["best_apmag"])
            if kind == "comet":
                if not _truthy(row.get("amateur_chaseable")) or row.get("calc_status") != "visible":
                    continue
                title = f"Comet {target}"
                command = f"DES={target};CAP"
            else:
                title = MINOR_PLANET_NAMES.get(target.rstrip(";"), f"Minor planet {target.rstrip(';')}")
                command = target
            handled.add(title)
            rows.append(dict(
                target=title, kind=kind, command=command, instant=_instant(instant),
                expected_altitude=float(row["best_altitude_deg"]),
                equipment="binoculars" if kind == "minor planet" and magnitude <= 8 else "telescope",
                detail=f"Mag. {magnitude:.1f}" + (" predicted" if kind == "comet" else ""),
            ))
    occultations = {(item.target, item.date_local[:10])
                    for item in guide.other_opportunities if item.category == "Occultations"}
    for row in _read_rows(data, "lunar_occultations.csv"):
        instant = row["datetime_local"]
        if not instant.startswith(prefix):
            continue
        pair = row["target"], instant[:10]
        if pair not in occultations and not _truthy(row["is_planetary"]):
            continue
        handled.add((f"Moon covers {row['target']}", instant[:10]))
        rows.append(dict(
            target="Moon", label=row["target"], instant=_instant(instant),
            kind="lunar occultation",
            detail=f"{row['event_type'].removeprefix('Geometric ')} · {row['limb']}",
            **({"altitude": float(row["moon_altitude_deg"])} if row.get("moon_altitude_deg") else {}),
        ))
    nightly = {(r["date"], r["planet"].lower()): r.get("twilight_best_time_local")
               for r in _read_rows(data, "planet_visibility_daily.csv")
               if r["date"].startswith(prefix)}
    for item in guide.other_opportunities:
        if item.category != "Planetary events":
            continue
        match = re.match(r"(\w+) (.+)", item.title)
        if not match or match[1].lower() not in PLANETS:
            continue
        time = nightly.get((item.date_local[:10], match[1].lower()))
        if time:
            rows.append(dict(target=match[1], instant=_instant(time), detail=match[2].capitalize(),
                             pointing_hint="Observing time"))
            handled.add(item.title)
    return rows, handled


def field_guide_data(year, site_id, output, config_dir, *, guides=None, database_url=None):
    site = get_site(load_sites(config_dir / "sites.yaml"), site_id)
    zone = ZoneInfo(site.timezone)
    data = resolve_site_year_dir(output, site_id, year, required="data") / "data"
    if guides is None:
        guides = tuple(build_month_guide(year, month, site_id, data) for month in range(1, 13))
    kernel_name = load_yaml(config_dir / "almanac.yaml").get("ephemeris", {}).get("ephemeris", "de440s.bsp")
    kernel = output / "_sources" / "occultations" / kernel_name
    cache = site_year_dir(output, site_id, year) / "cache" / "field-guide"
    satellite_events = _satellites(data)
    months, points = {}, []
    for guide in guides:
        planets = _planets(guide)
        events = satellite_events[guide.month]
        other, handled = _other_targets(guide, data)
        for row in [*planets, *events, *other]:
            row["time"] = _time(row["instant"], zone)
            if "end" in row:
                row["window"] = _window(row["start"], row["end"], zone)
                start_date = (row["start"] + timedelta(seconds=30)).astimezone(zone).date()
                point_date = (row["instant"] + timedelta(seconds=30)).astimezone(zone).date()
                row["coordinate_time"] = _time(row["instant"], zone, date=start_date != point_date)
                row["visible_window"] = _window(*row["usable"], zone) if row["usable"] else ""
            points.append(row)
        lead_planet = guide.lead_planet.lower()
        featured = (
            f"sky/bodies/{lead_planet}.webp"
            if lead_planet in PLANETS else FEATURE_ART.get(guide.lead_category, "")
        )
        months[guide.month] = dict(
            planets=planets, satellites=sorted(events, key=lambda r: (r["target"], r["instant"])),
            other=sorted((row for row in other if row.get("kind") != "lunar occultation"),
                         key=lambda row: row["instant"]),
            occultations=sorted((row for row in other if row.get("kind") == "lunar occultation"),
                                key=lambda row: row["instant"]),
            featured=featured,
            leads=[item for item in guide.other_opportunities
                   if item.title not in handled and (item.title, item.date_local[:10]) not in handled],
        )
    if points:
        if not kernel.is_file() and any("command" not in point for point in points):
            raise FileNotFoundError(f"Missing cached ephemeris {kernel}. Run nabhastala fetch for this edition.")
        prepare_pointings(points, site, year, kernel, cache, database_url)
    return months
