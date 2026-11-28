"""Routes and actual sky coverage for the editions in a static tree."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from paa.paths import public_site_slug

FILENAME = "edition-catalog.json"


def _sample_end(start: datetime, series: dict) -> datetime:
    if len(series["samples"]) < 2 or series["stepMinutes"] <= 0:
        raise ValueError("Incomplete sky sample series")
    return start + timedelta(minutes=(len(series["samples"]) - 1) * series["stepMinutes"])


def _sky_coverage(directory: Path, shared_sky: Path, year: int) -> dict | None:
    try:
        ephemeris = json.loads((directory / "assets/data/sky-data.json").read_text())
        orientation = json.loads((shared_sky / f"orientation-{year}.json").read_text())
        if ephemeris["year"] != year or not ephemeris["bodies"]:
            return None
        start = datetime.fromisoformat(ephemeris["start"])
        rotation_start = datetime.fromisoformat(orientation["start"])
        first = max(start, rotation_start, datetime.fromisoformat(ephemeris["localStart"]))
        sample_stop = min(
            _sample_end(rotation_start, orientation),
            *(_sample_end(start, body) for body in ephemeris["bodies"].values()),
        )
        stop = min(datetime.fromisoformat(ephemeris["localStop"]), sample_stop)
        if first < stop:
            coverage = {"start": first.isoformat(), "stop": stop.isoformat()}
            if sample_stop > stop:
                coverage["paddingStop"] = sample_stop.isoformat()
            return coverage
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return None
    return None


def write_catalog(root: Path, sites: tuple[dict, ...], *, public: bool = False) -> list[dict]:
    editions = []
    for site in sites:
        site_id = site["id"]
        parent = root / "sites" / public_site_slug(site_id) if public else root / site_id
        for annual in sorted(parent.glob("[0-9][0-9][0-9][0-9]/" + (
            "index.html" if public else "almanac.html"
        ))):
            year = int(annual.parent.name)
            directory = annual.parent
            edition = {
                "site": site_id,
                "name": site["name"],
                "year": year,
                "today": f"{parent.relative_to(root).as_posix()}/index.html",
                "annual": annual.relative_to(root).as_posix(),
                "months": {
                    path.stem: path.relative_to(root).as_posix()
                    for path in sorted(directory.glob("months/[0-9][0-9].html"))
                },
            }
            data = directory / "data/index.html"
            if data.is_file():
                edition["data"] = data.relative_to(root).as_posix()
            summaries = directory / "data/today"
            if any(summaries.glob("????-??.json")):
                edition["nights"] = sorted(p.stem for p in summaries.glob("????-??.json"))
            gc = directory / "galactic-centre/index.html"
            if gc.is_file():
                edition["galacticCentre"] = gc.relative_to(root).as_posix()
            planetary = directory / "planetary-observing/index.html"
            if planetary.is_file():
                edition["planetary"] = planetary.relative_to(root).as_posix()
            sky = directory / "sky/index.html"
            if sky.is_file() and (coverage := _sky_coverage(directory, root / "assets/sky", year)):
                edition["sky"] = {"url": sky.relative_to(root).as_posix(), **coverage}
            editions.append(edition)
    (root / FILENAME).write_text(json.dumps(editions, indent=2) + "\n", encoding="utf-8")
    return editions
