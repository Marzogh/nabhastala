"""Cached, airless topocentric Horizons observer tables for planetary systems."""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import time
from datetime import UTC, datetime
from pathlib import Path

import requests

from paa.sources.horizons import API_URL, HorizonsSite

SOURCE_VERSION = 1
FILE_API_URL = "https://ssd.jpl.nasa.gov/api/horizons_file.api"
PARENT_QUANTITIES = "2,4,9,10,13,14,15,16,17,20,21,24"
SATELLITE_QUANTITIES = "2,6,9,12,13,20"


def parameters(target: str, site: HorizonsSite, quantities: str) -> dict[str, str]:
    return {
        "format": "text", "COMMAND": f"'{target}'", "OBJ_DATA": "'NO'",
        "MAKE_EPHEM": "'YES'", "EPHEM_TYPE": "'OBSERVER'", "CENTER": "'coord@399'",
        "COORD_TYPE": "'GEODETIC'",
        "SITE_COORD": f"'{site.longitude_deg},{site.latitude_deg},{site.elevation_m / 1000}'",
        "QUANTITIES": f"'{quantities}'", "ANG_FORMAT": "'DEG'", "CSV_FORMAT": "'YES'",
        "APPARENT": "'AIRLESS'", "EXTRA_PREC": "'YES'", "TIME_DIGITS": "'SECONDS'",
    }


def series_parameters(
    target: str, site: HorizonsSite, quantities: str, start: datetime, stop: datetime,
    minutes: int,
) -> dict[str, str]:
    return {
        **parameters(target, site, quantities),
        "START_TIME": f"'{start.astimezone(UTC):%Y-%m-%d %H:%M}'",
        "STOP_TIME": f"'{stop.astimezone(UTC):%Y-%m-%d %H:%M}'",
        "STEP_SIZE": f"'{minutes} m'",
    }


def query_key(params: dict, epochs: tuple[int, ...] = ()) -> str:
    endpoint = FILE_API_URL if epochs else API_URL
    query = [SOURCE_VERSION, endpoint, params]
    if epochs:
        query.append(epochs)
    body = json.dumps(query, sort_keys=True).encode()
    return hashlib.sha256(body).hexdigest()


def _complete(raw: str) -> bool:
    return "\n$$SOE\n" in raw and "\n$$EOE" in raw


def fetch(
    params: dict[str, str], cache: Path, epochs: tuple[int, ...] = (),
) -> tuple[str, str]:
    """Store raw responses under the complete query fingerprint. Keep old caches separate."""
    key = query_key(params, epochs)
    path = cache / f"{params['COMMAND'].strip(chr(39))}-{key}.txt.gz"
    if path.is_file():
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            raw = stream.read()
        if not _complete(raw):
            raise ValueError(f"Incomplete cached Horizons response: {path}")
        return raw, key

    raw = ""
    for attempt in range(3):
        try:
            if epochs:
                settings = [f"{key}={value}" for key, value in params.items() if key != "format"]
                times = [f"'{datetime.fromtimestamp(t, UTC):%Y-%m-%d %H:%M:%S}'" for t in epochs]
                commands = ["!$$SOF", *settings, "TLIST_TYPE='CAL'", "TIME_TYPE='UT'",
                            f"TLIST={times[0]}", *times[1:]]
                response = requests.post(
                    FILE_API_URL, data={"format": "text"}, timeout=120,
                    files={"input": ("ephemeris.txt", "\n".join(commands) + "\n")},
                )
            else:
                response = requests.get(API_URL, params=params, timeout=120)
            response.raise_for_status()
            raw = response.text
            break
        except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as error:
            if attempt == 2 or (
                isinstance(error, requests.HTTPError) and error.response is not None
                and error.response.status_code < 500 and error.response.status_code != 429
            ):
                raise
            print(f"[Horizons] {params['COMMAND']}: {error}; retrying", flush=True)
            time.sleep(2 ** attempt)
    if not _complete(raw):
        raise ValueError(f"Incomplete Horizons response for {params['COMMAND']}: {raw[-1000:]}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_bytes(gzip.compress(raw.encode(), mtime=0))
    temporary.replace(path)
    return raw, key


def observer_rows(raw: str):
    """Yield (UTC datetime, labelled fields), ignoring anonymous calendar flags."""
    preamble, body = raw.split("$$SOE", 1)
    data = body.split("$$EOE", 1)[0].strip()
    header = next(line for line in reversed(preamble.splitlines())
                  if "Date__(UT)" in line or "Date__(UTC)" in line)
    names = [name.strip() for name in next(csv.reader([header]))]
    for row in csv.reader(io.StringIO(data)):
        if len(row) != len(names):
            raise ValueError("Horizons row width differs from its observer header")
        date = row[0].strip()
        format_spec = "%Y-%b-%d %H:%M"
        if date.count(":") == 2:
            format_spec += ":%S.%f" if "." in date else ":%S"
        utc = datetime.strptime(date, format_spec).replace(tzinfo=UTC)
        yield utc, {name: value.strip() for name, value in zip(names[1:], row[1:]) if name}


def source_record(raw: str, key: str, params: dict) -> dict:
    lines = [line.strip() for line in raw.split("$$SOE", 1)[0].splitlines()
             if line.startswith(("Target body name:", "Center body name:", "Target pole/equ"))]
    return {"query_sha256": key, "response_sha256": hashlib.sha256(raw.encode()).hexdigest(),
            "query": params, "models": lines}
