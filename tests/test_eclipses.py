import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pytest
from skyfield.api import load, load_file, wgs84

from paa.cli import _write_csv
from paa.compute.phenomena import (
    _eclipse_rating,
    _lunar_eclipses,
    _solar_eclipses,
    _visible_intervals,
)
from paa.config import get_site, load_sites
from paa.render.almanac_views import build_annual_overview
from paa.render.html import _environment

KERNEL = Path("output/_sources/occultations/de440s.bsp")


@pytest.fixture(scope="module")
def circumstances():
    if not KERNEL.is_file():
        pytest.skip("Run nabhastala fetch to cache DE440s for eclipse prediction checks.")
    ephemeris = load_file(str(KERNEL))
    timescale = load.timescale()
    sites = load_sites(Path("config/sites.yaml"))

    def calculate(year, site_id, target, local_day):
        if site_id == "rome":
            lat, lon, elevation, zone = 41.9028, 12.4964, 0, "Europe/Rome"
        elif site_id == "reykjavik":
            lat, lon, elevation, zone = 64.1466, -21.9426, 0, "Atlantic/Reykjavik"
        else:
            site = get_site(sites, site_id)
            lat, lon, elevation, zone = (
                site.latitude_deg, site.longitude_deg, site.elevation_m, site.timezone
            )
        observer = ephemeris["earth"] + wgs84.latlon(lat, lon, elevation_m=elevation)
        compute = _lunar_eclipses if target == "Moon" else _solar_eclipses
        return next(row for row in compute(year, ephemeris, timescale, observer, ZoneInfo(zone))
                    if row["datetime_local"].startswith(local_day))

    yield calculate
    ephemeris.close()


def _near(actual, expected, seconds):
    difference = datetime.fromisoformat(actual) - datetime.fromisoformat(expected)
    assert abs(difference.total_seconds()) <= seconds


@pytest.mark.parametrize(("site", "day", "zone"), [
    ("se_qld", "2027-07-19", "+10:00"),
    ("southern_tasmania", "2027-07-19", "+10:00"),
    ("malabar_coast", "2027-07-18", "+05:30"),
])
def test_july_penumbral_graze_remains_in_table(circumstances, tmp_path, site, day, zone):
    row = circumstances(2027, site, "Moon", day)
    # EclipseWise DE430: 16:02:58 UT1, P1 15:54:18 and P4 16:11:57.
    maximum, start, end = (
        ("02:03:00", "01:54:18", "02:11:57") if zone == "+10:00" else
        ("21:33:00", "21:24:18", "21:41:57")
    )
    _near(row["datetime_local"], f"{day}T{maximum}{zone}", 10)
    phase, = json.loads(row["eclipse_phases"])
    assert phase["above_horizon"] == [[phase["start_local"], phase["end_local"]]]
    _near(phase["start_local"], f"{day}T{start}{zone}", 150)
    _near(phase["end_local"], f"{day}T{end}{zone}", 150)
    assert 0 < row["penumbral_magnitude"] < 0.005
    assert row["observing_rating"] == "poor"
    _write_csv(tmp_path / "astronomical_phenomena.csv", [row])
    overview = build_annual_overview(2027, site, tmp_path)
    assert not overview.highlights
    html = _environment().get_template("_eclipse_table.html").render(overview=overview)
    assert "No shading is expected to be visible." in html
    assert "Penumbral magnitude 0.00" in html


def test_deeper_february_eclipse_in_malabar_is_a_highlight(circumstances, tmp_path):
    row = circumstances(2027, "malabar_coast", "Moon", "2027-02-21")
    _near(row["datetime_local"], "2027-02-21T04:42:53+05:30", 10)
    phase, = json.loads(row["eclipse_phases"])
    _near(phase["start_local"], "2027-02-21T02:41:49+05:30", 100)
    _near(phase["end_local"], "2027-02-21T06:43:30+05:30", 100)
    assert row["visibility"] == "Entire eclipse above horizon"
    assert row["penumbral_magnitude"] == pytest.approx(0.92861, abs=0.006)
    _write_csv(tmp_path / "astronomical_phenomena.csv", [row])
    item, = build_annual_overview(2027, "malabar_coast", tmp_path).highlights
    assert item.rating == "good"
    assert "subtle shading" in item.reason


@pytest.mark.parametrize(("site", "nearby_moonrise"), [
    ("se_qld", "17:26"), ("southern_tasmania", "17:26"),
])
def test_august_lunar_tail_above_horizon_after_maximum(circumstances, site, nearby_moonrise):
    row = circumstances(2027, site, "Moon", "2027-08-17")
    _near(row["datetime_local"], "2027-08-17T17:13:45+10:00", 10)
    phase, = json.loads(row["eclipse_phases"])
    (rise, end), = phase["above_horizon"]
    _near(rise, f"2027-08-17T{nearby_moonrise}:00+10:00", 180)
    _near(end, "2027-08-17T19:03:14+10:00", 90)
    assert rise == row["best_visible_datetime_local"]
    assert row["visibility"] == "Part above horizon; maximum below horizon"
    assert 0.50 < row["penumbral_magnitude"] < 0.54758
    assert row["observing_rating"] == "poor"


def test_umbra_above_horizon_after_unseen_totality_in_malabar(circumstances, tmp_path):
    row = circumstances(2026, "malabar_coast", "Moon", "2026-03-03")
    _near(row["datetime_local"], "2026-03-03T17:03:00+05:30", 60)
    penumbra, umbra, totality = json.loads(row["eclipse_phases"])
    assert totality["phase"] == "Total" and not totality["above_horizon"]
    assert penumbra["above_horizon"][0][0] == umbra["above_horizon"][0][0]
    (rise, end), = umbra["above_horizon"]
    _near(rise, "2026-03-03T18:36:00+05:30", 180)
    _near(end, "2026-03-03T18:47:00+05:30", 90)
    assert 0 < row["umbral_magnitude"] < 0.25
    _write_csv(tmp_path / "astronomical_phenomena.csv", [row])
    item, = build_annual_overview(2026, "malabar_coast", tmp_path).highlights
    assert item.title == "Partial lunar eclipse"


def test_malabar_solar_magnitude_and_area_have_separate_fields(circumstances):
    row = circumstances(2027, "malabar_coast", "Sun", "2027-08-02")
    phase, = json.loads(row["eclipse_phases"])
    _near(row["datetime_local"], "2027-08-02T16:54:00+05:30", 90)
    _near(phase["start_local"], "2027-08-02T15:57:00+05:30", 60)
    _near(phase["end_local"], "2027-08-02T17:47:00+05:30", 60)
    assert phase["above_horizon"] == [[phase["start_local"], phase["end_local"]]]
    assert row["solar_magnitude"] == pytest.approx(0.552, abs=0.012)
    assert row["solar_obscuration_pct"] == pytest.approx(46.89, abs=0.4)
    assert row["observing_rating"] == "good"


def test_horizon_and_appearance_are_independent():
    # A shallow eclipse entirely above the horizon stays below the visual threshold.
    assert _visible_intervals(lambda offset: np.ones_like(offset), (-300, 300)) == [(-300, 300)]
    assert _eclipse_rating("Moon", "Penumbral", 0.002, 60)[0] == "poor"
    assert _eclipse_rating("Moon", "Penumbral", 0.93, 29)[0] == "good"

    # Sunset clips the above-horizon eclipse before maximum.
    (start, end), = _visible_intervals(lambda offset: -30 - offset, (-300, 300))
    assert start == -300
    assert end == pytest.approx(-30, abs=0.5)
    assert _eclipse_rating("Sun", "Partial", 0.75, -0.83)[0] == "fair"


def test_rome_solar_eclipse_clipped_at_sunset(circumstances):
    row = circumstances(2026, "rome", "Sun", "2026-08-12")
    phase, = json.loads(row["eclipse_phases"])
    (start, sunset), = phase["above_horizon"]
    _near(start, "2026-08-12T19:32:00+02:00", 90)
    _near(sunset, "2026-08-12T20:14:00+02:00", 120)
    assert row["visibility"] == "Part above horizon; maximum below horizon"
    assert row["best_visible_datetime_local"] == sunset
    assert phase["start_local"] == start
    assert sunset < row["datetime_local"] < phase["end_local"]
    assert row["observing_rating"] == "fair"


def test_total_solar_eclipse_exports_totality_inside_partial_contacts(circumstances):
    row = circumstances(2026, "reykjavik", "Sun", "2026-08-12")
    _near(row["datetime_local"], "2026-08-12T17:48:48+00:00", 45)
    partial, total = json.loads(row["eclipse_phases"])
    assert partial["phase"] == "Partial"
    assert total["phase"] == "Total"
    assert total["above_horizon"] == [[total["start_local"], total["end_local"]]]
    assert partial["start_local"] < total["start_local"] < row["datetime_local"]
    assert row["datetime_local"] < total["end_local"] < partial["end_local"]
    assert row["solar_obscuration_pct"] == 100
    assert row["solar_magnitude"] > 1
