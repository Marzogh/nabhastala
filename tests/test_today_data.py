import csv
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from paa.render.today_data import moon_below, write_night_summaries

PUBLISHED = Path(__file__).resolve().parents[1] / "site"


def rows(path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def utc_ms(value):
    return round(datetime.fromisoformat(value).timestamp() * 1000) if value else None


def test_moon_free_intervals_respect_darkness_and_horizon():
    assert moon_below([[20, 80], [100, 120]], [
        (10, True), (30, False), (60, True), (70, False), (110, True),
    ]) == [[30, 60], [70, 80], [100, 110]]
    assert moon_below([[20, 80]], [(20, True), (80, False)]) == []
    assert moon_below([[20, 80]], [(20, False), (80, True)]) == [[20, 80]]


@pytest.mark.parametrize("site,zone", [
    ("se-qld", "Australia/Brisbane"),
    ("southern-tasmania", "Australia/Hobart"),
    ("malabar-coast", "Asia/Kolkata"),
])
@pytest.mark.parametrize("year", [2026, 2027])
def test_summaries_from_published_data(tmp_path, site, zone, year):
    data = PUBLISHED / "sites" / site / str(year) / "data"
    if not (data / "planet_observing_nights.csv").is_file():
        pytest.skip("Published tree is not present in this checkout")
    (tmp_path / "data").symlink_to(tmp_path / "source")
    (tmp_path / "source").mkdir()
    for filename in (
        "sun_twilight.csv", "solar_dark_windows.csv", "galactic_centre_events.csv",
        "moon_phase.csv", "milky_way_windows.csv", "planet_observing_nights.csv",
    ):
        (tmp_path / "source" / filename).symlink_to(data / filename)
    assert write_night_summaries(tmp_path, ZoneInfo(zone))
    summaries = {
        day: night for file in sorted((tmp_path / "data" / "today").glob("*.json"))
        for day, night in json.loads(file.read_text()).items()
    }
    twilight = rows(data / "sun_twilight.csv")
    planets = rows(data / "planet_observing_nights.csv")
    galactic = rows(data / "milky_way_windows.csv")
    phases = rows(data / "moon_phase.csv")
    assert len(summaries) == len(twilight) == 365
    for row in twilight:
        night = summaries[row["date"]]
        assert night["dusk"][-1] == utc_ms(row["dusk_astronomical_local"])
        assert night["dawn"][-1] == utc_ms(row["following_dawn_astronomical_local"])
        assert all(
            any(a <= start < end <= b for a, b in night["dark"])
            for start, end in night["moonFree"]
        )
        assert len(night["planets"]) == 7
    for row in phases:
        assert summaries[row["date"]]["phase"][0] == float(row["moon_illumination_fraction"])
    for row in planets:
        entry = next(p for p in summaries[row["observing_date"]]["planets"] if p[0] == row["planet"])
        assert entry[1] == utc_ms(row["best_time_utc"])
        assert entry[2] == (float(row["best_altitude_deg"]) if row["best_altitude_deg"] else None)
    for row in galactic:
        assert any(
            window[:3] == [utc_ms(row[key]) for key in ("start_utc", "end_utc", "maximum_utc")]
            for window in summaries[row["date"]]["gc"]
        )
    start, stop = summaries[f"{year}-12-31"]["span"]
    assert datetime.fromtimestamp(start / 1000, ZoneInfo(zone)).year == year
    assert datetime.fromtimestamp(stop / 1000, ZoneInfo(zone)).year == year + 1
    elapsed_hours = {(b - a) / 3_600_000 for a, b in (n["span"] for n in summaries.values())}
    assert elapsed_hours == ({23, 24, 25} if site == "southern-tasmania" else {24})
