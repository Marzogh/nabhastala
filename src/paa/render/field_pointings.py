"""Prepare reusable, exact-time field-guide pointings from cached science inputs."""
from __future__ import annotations

import csv
import hashlib
import json
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

from paa.compute.ephemeris import ENGINE_VERSION, PLANETS
from paa.compute.planetary_nights import PlanetaryCircumstances
from paa.io.postgres import ensure_schema, read_field_pointings, save_field_pointings
from paa.sources.horizons import (
    HorizonsAmbiguousTarget,
    HorizonsQuery,
    HorizonsSite,
    fetch_observer_ephemeris,
    parse_horizons_observer_ra_dec,
)

FRAME = "ICRF"
BEARINGS = "N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW".split()


def _fingerprint(values):
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def _key(target, instant, source_key):
    return target, instant.astimezone(UTC).isoformat(), source_key


def _horizons(row, station, start, cache, source_key):
    # Existing small-body selections use whole-minute Horizons samples.
    if start.second or start.microsecond:
        raise ValueError(f"Horizons pointing time must be a whole minute: {start}")
    command = row["command"]
    query = HorizonsQuery(command, start, start + timedelta(minutes=1), 1, station, "1,4")
    try:
        text = fetch_observer_ephemeris(query, cache / f"{source_key}.txt")
    except HorizonsAmbiguousTarget:
        if row["kind"] != "comet":
            raise
        parent_command = command.removesuffix(";CAP") + ";NOFRAG;CAP"
        query = HorizonsQuery(parent_command, start, query.stop_utc, 1, station, "1,4")
        text = fetch_observer_ephemeris(query, cache / f"{source_key}-parent.txt")
    preamble, data = text.split("$$SOE", 1)
    header = next(line for line in reversed(preamble.splitlines()) if "Date__(UT)__HR:MN" in line)
    if "(ICRF)" not in header:
        raise ValueError("Horizons response did not supply ICRF coordinates")
    positions = parse_horizons_observer_ra_dec(text)
    position = next(p for p in positions if p["datetime_utc"].replace(tzinfo=UTC) == start)
    tag = start.strftime("%Y-%b-%d %H:%M")
    line = next(line for line in data.splitlines() if line.strip().startswith(tag + ","))
    fields = dict(zip((h.strip() for h in next(csv.reader([header]))), next(csv.reader([line])), strict=True))
    altitude = float(fields["Elev_(a-app)"])
    if abs(altitude - row["expected_altitude"]) > .1:
        raise ValueError(f"Horizons altitude for {row['target']} no longer agrees with the selected entry")
    source = next(line.strip().partition(":")[2].strip() for line in preamble.splitlines()
                  if line.startswith("Target body name:"))
    return position["ra_deg"], position["dec_deg"], altitude, float(fields["Azi_(a-app)"]), f"JPL Horizons: {source}"


def _local(engine, row, instant):
    name = row["target"].lower()
    target = PLANETS.get(name, name)
    observed = engine.observer.at(engine.timescale.from_datetime(instant)).observe(engine.kernel[target])
    ra, dec, _ = observed.radec()
    alt, az, _ = observed.apparent().altaz()
    altitude = row.get("altitude", alt.degrees)
    azimuth = row.get("azimuth", az.degrees)
    return ra.degrees, dec.degrees, altitude, azimuth, "Skyfield/DE440s"


def _atomic_export(destination, points):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent, delete=False) as stream:
        temp = Path(stream.name)
        json.dump({"frame": FRAME, "coordinates_unit": "degrees", "rows": points},
                  stream, indent=2, sort_keys=True)
        stream.write("\n")
    temp.replace(destination)


def prepare_pointings(rows, site, year, kernel, cache, database_url=None):
    export = cache / "pointings.json"
    local = json.loads(export.read_text())["rows"] if export.is_file() else []
    saved = {_key(p["target"], datetime.fromisoformat(p["instant_utc"]), p["source_key"]): p for p in local}
    db_keys = set()
    if database_url:
        ensure_schema(database_url)
        for p in read_field_pointings(database_url, year, site.id):
            key = _key(p["target"], p["instant_utc"], p["source_key"])
            db_keys.add(key)
            saved[key] = {**p, "instant_utc": key[1]}

    station = HorizonsSite(site.latitude_deg, site.longitude_deg, site.elevation_m)
    site_values = [site.latitude_deg, site.longitude_deg, site.elevation_m]
    kernel_hash = None
    hits = 0
    selected = {}
    with ExitStack() as stack:
        engine = None
        for row in rows:
            instant = row["instant"].astimezone(UTC)
            if "command" in row:
                source_inputs = ["horizons-1,4-v1", row["command"], instant.isoformat(), row["expected_altitude"]]
            else:
                if kernel_hash is None:
                    with kernel.open("rb") as stream:
                        kernel_hash = hashlib.file_digest(stream, "sha256").hexdigest()
                source_inputs = ["de440s-icrf-v1", ENGINE_VERSION, kernel_hash,
                                 row.get("altitude"), row.get("azimuth")]
            source_key = _fingerprint([site_values, FRAME, source_inputs])
            key = _key(row["target"], instant, source_key)
            if key in saved:
                hits += 1
            else:
                if "command" in row:
                    print(f"[field guide] Horizons {site.id} {year}: {row['target']}", flush=True)
                    ra, dec, alt, az, source = _horizons(row, station, instant, cache, source_key)
                else:
                    if engine is None:
                        engine = stack.enter_context(PlanetaryCircumstances(site, kernel))
                    ra, dec, alt, az, source = _local(engine, row, instant)
                saved[key] = dict(target=key[0], instant_utc=key[1], source_key=key[2],
                                  ra_deg=ra, dec_deg=dec, altitude_deg=alt, azimuth_deg=az, source=source)
            point = saved[key]
            selected[key] = point
            row["position"] = format_pointing(point)

    if database_url:
        missing = [point for key, point in selected.items() if key not in db_keys]
        if missing:
            save_field_pointings(database_url, year, site.id, missing)
    _atomic_export(export, list(selected.values()))
    print(f"[field guide] {site.id} {year}: {len(rows)} pointings, {hits} reused. Saved {export}", flush=True)


def _sexagesimal(seconds):
    major, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{major:02}:{minutes:02}:{seconds:02}"


def format_pointing(row):
    ra = _sexagesimal(round(row["ra_deg"] * 240) % 86400)
    dec = ("−" if row["dec_deg"] < 0 else "+") + _sexagesimal(round(abs(row["dec_deg"]) * 3600))
    az = row["azimuth_deg"]
    direction = BEARINGS[int((az + 11.25) % 360 / 22.5)]
    return dict(ra=ra, dec=dec, alt=f"{row['altitude_deg']:.0f}°", bearing=f"{round(az) % 360:03}° {direction}")
