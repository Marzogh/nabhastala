"""Presentation summaries and file metadata for the edition pages."""

from __future__ import annotations

import calendar
import csv
import gzip
import json
from collections import defaultdict
from pathlib import Path

from paa.render.almanac_views import _moon_illuminated_path, _number, _read_rows

PLANETS = ("Mercury", "Venus", "Mars", "Jupiter", "Saturn", "Uranus", "Neptune")
WINDOW_FILES = ("solar_dark_windows.csv", "moon_dark_windows.csv", "milky_way_windows.csv")
SHARD_FAMILIES = {
    "planetary-nights": ("Planetary night tracks", "planetary-nights-{month:02}.json.gz"),
    "satellite-jupiter": ("Jupiter satellite tracks", "satellite-jupiter-{month:02}.json.gz"),
    "satellite-saturn": ("Saturn satellite tracks", "satellite-saturn-{month:02}.json.gz"),
    "today": ("Regional Today night summaries", "today/{year}-{month:02}.json"),
}
GROUPS = (
    ("night-planning", "Night planning"),
    ("galactic-centre", "Galactic Centre"),
    ("planets-and-satellites", "Planets and satellites"),
    ("events-and-targets", "Events and targets"),
    ("planner-datasets", "Planner datasets"),
)
FILE_FIELDS = {
    "galactic_centre_policy.json": "Observing thresholds, window ranking and lunar policy.",
    "satellite-systems.json": "System definitions, sample fields, units and monthly file names.",
    "planetary-nights-index.json.gz": "Edition, cadence, observing criteria and nightly summary fields.",
    "satellite-events.json.gz": "Event field names and event intervals.",
    "jupiter-grs.json.gz": "System II model, validity period, central-meridian crossings and viewing intervals.",
    "planetary-nights": "Sample columns are defined in the planetary nights index.",
    "satellite-jupiter": "Parent and satellite sample columns are defined in the satellite systems index.",
    "satellite-saturn": "Parent and satellite sample columns are defined in the satellite systems index.",
    "today": "Keyed by local evening date. Includes twilight, darkness, Moon information, and planetary and Galactic Centre windows. Instants use Unix milliseconds.",
}


def annual_measures(data: Path, year: int) -> list[dict]:
    tables = [_read_rows(data, filename) for filename in WINDOW_FILES]
    lunar_samples = _read_rows(data, "moon_phase.csv")
    results = []
    for month in range(1, 13):
        stamp = f"{year}-{month:02d}"
        rows = [[r for r in table if r["date"].startswith(stamp)] for table in tables]
        days = calendar.monthrange(year, month)[1]
        means = [
            sum(float(row["duration_minutes"]) for row in group if row.get("duration_minutes")) / days
            if (data / name).is_file() else None
            for name, group in zip(WINDOW_FILES, rows, strict=True)
        ]
        best = [
            max((row for row in group if row.get("duration_minutes")),
                default={}, key=lambda row: float(row["duration_minutes"]))
            for group in rows[1:]
        ]
        samples = [(row["date"], float(row["moon_illumination_fraction"]))
                   for row in lunar_samples if row["date"].startswith(stamp)
                   and row.get("moon_illumination_fraction")]
        results.append({
            "month": month, "name": calendar.month_name[month], "means": means,
            "best_dark": best[0], "best_core": best[1],
            "core_nights": len({row["date"] for row in rows[2]}) if means[2] is not None else None,
            "darkest": min(samples, key=lambda sample: sample[1])[0] if samples else None,
            "brightest": max(samples, key=lambda sample: sample[1])[0] if samples else None,
        })
    return results


def opposition_dates(data: Path, year: int) -> dict[str, str]:
    """Use the published event instant for opposition copy on the web pages."""
    return {row["target"]: row["datetime_local"]
            for row in _read_rows(data, "astronomical_phenomena.csv")
            if row.get("event") == "Opposition"
            and row.get("datetime_local", "").startswith(f"{year}-")}


def planet_matrix(data: Path, year: int) -> dict:
    rows = _read_rows(data, "planet_visibility_monthly_summary.csv")
    index = {(row.get("planet", "").title(), row.get("month")): row for row in rows}
    return {planet: [index.get((planet, f"{year}-{month:02d}"), {}) for month in range(1, 13)]
            for planet in PLANETS}


def month_nights(guide, data: Path) -> dict:
    prefix = f"{guide.year}-{guide.month:02d}-"
    phase = {r["date"]: r for r in _read_rows(data, "moon_phase.csv")
             if r.get("date", "").startswith(prefix)}
    indexed = {row["date"]: row for row in guide.night_plans}
    nights = {}
    for day in range(1, calendar.monthrange(guide.year, guide.month)[1] + 1):
        stamp = f"{prefix}{day:02d}"
        record = indexed.get(stamp, {})
        fields = phase.get(stamp, {})
        fraction = _number(fields.get("moon_illumination_fraction"))
        index = _number(fields.get("moon_phase_index"))
        nights[stamp] = {**record, "date": stamp,
                         "moon_path": _moon_illuminated_path(index, fraction)
                         if index is not None and fraction is not None else "",
                         "illumination": fraction,
                         "dark": record.get("dark") if (data / WINDOW_FILES[1]).is_file() else None,
                         "milky": record.get("milky") if (data / WINDOW_FILES[2]).is_file() else None}
    return nights


def _metadata(path: Path) -> tuple[str, int | None, tuple[str, ...]]:
    compressed = path.suffix == ".gz"
    name = path.stem if compressed else path.name
    opener = gzip.open if compressed else open
    if name.endswith(".csv"):
        with opener(path, "rt", encoding="utf-8", newline="") as stream:
            reader = csv.reader(stream)
            fields = tuple(next(reader, []))
            return "CSV.gz" if compressed else "CSV", sum(1 for _ in reader), fields
    with opener(path, "rt", encoding="utf-8") as stream:
        obj = json.load(stream)
    if isinstance(obj, list):
        count = len(obj)
        fields = tuple(obj[0].keys()) if obj and isinstance(obj[0], dict) else ()
    elif isinstance(obj, dict):
        stamp_keys = bool(obj) and all(len(k) == 10 and k[4] == "-" and k[7] == "-" for k in obj)
        fields = tuple(next(iter(obj.values())).keys()) if stamp_keys else tuple(obj.keys())
        records = next((obj[key] for key in ("summaries", "events", "samples", "parent")
                        if isinstance(obj.get(key), list)), None)
        count = len(obj) if stamp_keys else len(records) if records is not None else None
    else:
        count, fields = None, ()
    return "JSON.gz" if compressed else "JSON", count, fields


def data_catalogue(data: Path, year: int, titles: dict, descriptions: dict, categories: dict) -> list:
    grouped = defaultdict(list)
    shard_names = set()

    def file_detail(path: Path, month: int | None = None) -> dict:
        local = data / "daily_ephemeris.csv" if path.name == "daily_ephemeris.csv.gz" else path
        format_, count, fields = _metadata(local if local.is_file() else path)
        if path.name == "daily_ephemeris.csv.gz":
            format_ = "CSV.gz"
        return {"filename": path.relative_to(data).as_posix(), "format": format_,
                "count": count, "fields": fields, "bytes": path.stat().st_size,
                "month": calendar.month_name[month] if month else ""}

    for key, (title, pattern) in SHARD_FAMILIES.items():
        files = []
        for month in range(1, 13):
            path = data / pattern.format(year=year, month=month)
            if path.is_file():
                shard_names.add(path.name)
                files.append(file_detail(path, month))
        if files:
            grouped["planner-datasets"].append({
                "title": title, "description": FILE_FIELDS[key], "files": files,
            })

    for path in sorted(data.iterdir()):
        name = path.name
        if (not path.is_file() or name in shard_names or name.startswith("ui_notes")
                or not name.endswith((".csv", ".csv.gz", ".json", ".json.gz"))
                or name == "daily_ephemeris.csv"):
            continue
        if name.endswith((".json", ".json.gz")):
            group = "planner-datasets"
        elif name.startswith(("planet", "satellite", "jupiter", "saturn")):
            group = "planets-and-satellites"
        else:
            group = categories.get(name, "planner-datasets")
        label = name.removesuffix(".gz").rsplit(".", 1)[0].replace("_", " ").replace("-", " ")
        grouped[group].append({
            "title": titles.get(name, label.capitalize()),
            "description": descriptions.get(name, FILE_FIELDS.get(name, "")),
            "files": [file_detail(path)],
        })
    return [{"id": key, "name": title, "datasets": grouped[key]}
            for key, title in GROUPS if grouped[key]]
