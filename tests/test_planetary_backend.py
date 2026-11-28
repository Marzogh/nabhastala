from __future__ import annotations

import csv
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from paa.compute.galactic_centre import local_noon, stamp
from paa.compute.jupiter_grs import (
    _meridian_crossings,
    displacement,
    model_parameters,
    projection,
    system_ii,
)
from paa.compute.planetary_nights import (
    PlanetaryCircumstances,
    _generate_month,
    airmass,
    crossings,
    maxima,
    twilight,
)
from paa.compute.satellite_shadow import shadow_margin
from paa.compute.satellite_systems import (
    RADII,
    apparent_offsets,
    contact_brackets,
    planetocentric_latitude,
    projected_polar_diameter,
)
from paa.config import get_site, load_sites
from paa.render.almanac_views import _moon_instrument
from paa.sources.horizons import HorizonsSite
from paa.sources.horizons_apparent import observer_rows, parameters, query_key, series_parameters


@pytest.mark.parametrize(("night", "zone", "elapsed"), [
    (date(2027, 4, 3), "Australia/Hobart", 25),
    (date(2027, 10, 2), "Australia/Hobart", 23),
    (date(2028, 2, 29), "Asia/Kolkata", 24),
    (date(2027, 12, 31), "Australia/Brisbane", 24),
])
def test_nights_use_actual_utc_duration_and_keep_morning_with_previous_evening(night, zone, elapsed):
    zone = ZoneInfo(zone)
    start = local_noon(night, zone)
    stop = local_noon(night + timedelta(days=1), zone)
    assert stop - start == timedelta(hours=elapsed)
    last = stamp(stop.timestamp() - 300, zone)
    assert last["observing_date"] == night.isoformat()
    assert datetime.fromisoformat(last["timestamp_local"]).date() == night + timedelta(days=1)


def test_refined_crossing_and_non_grid_maximum():
    def value(t):
        return 16 - (t - 12.25)**2

    grid = np.arange(0, 30, 3)
    roots = crossings(grid, value(grid), value)
    assert [t for t, _ in roots] == pytest.approx([8.25, 16.25], abs=.1)
    assert [bool(up) for _, up in roots] == [True, False]
    assert maxima(grid, value(grid), value) == pytest.approx([12.25], abs=.1)
    assert twilight(-7.5) == "nautical"
    assert airmass(-.01) is None
    assert airmass(90) == pytest.approx(1, abs=.001)


def test_real_predawn_best_time_and_independent_meridian():
    kernel = Path("output/_sources/occultations/de440s.bsp")
    if not kernel.is_file():
        pytest.skip("Run the normal DE440s source fetch to exercise the real observing night")
    site = get_site(load_sites(Path("config/sites.yaml")), "malabar_coast")
    night = date(2027, 3, 8)
    zone = ZoneInfo(site.timezone)
    start, stop = (int(local_noon(day, zone).timestamp())
                   for day in (night, night + timedelta(days=1)))
    with PlanetaryCircumstances(site, kernel) as engine:
        payload, summary = _generate_month(engine, start, stop, zone, 25, 45)
    assert len(payload["times"]) == 288
    assert all(row[2] == str(night) for row in payload["times"])
    predawn = [row for row in summary if row.get("best_time_local", "").startswith("2027-03-09")]
    assert predawn
    comparisons = {}
    for row in payload["events"]:
        comparisons.setdefault(row["planet"], {})[row["event"]] = row
    row = comparisons["mercury"]
    assert row["upper_transit"]["timestamp_utc"] != row["local_altitude_maximum"]["timestamp_utc"]
    assert all(abs(row["altitude_deg"]) < .001 for row in payload["events"]
               if row["event"] in {"rise", "set"})


def test_horizons_cache_fingerprint_includes_site_cadence_quantity_and_epoch():
    a = datetime(2027, 1, 1, tzinfo=UTC)
    b = a + timedelta(hours=1)
    loc = HorizonsSite(-27.5, 153, 50)
    base = series_parameters("501", loc, "2,6", a, b, 10)
    variants = [
        series_parameters("501", loc, "2,6", a, b, 1),
        series_parameters("501", loc, "12", a, b, 10),
        series_parameters("501", HorizonsSite(-27.5, 153, 60), "2,6", a, b, 10),
        series_parameters("501", loc, "2,6", a, b + timedelta(minutes=1), 10),
    ]
    assert len({query_key(q) for q in [base, *variants]}) == 5
    contact = parameters("501", loc, "12")
    assert query_key(contact, (1, 2)) != query_key(contact, (1, 3))


def test_horizons_parser_keeps_labelled_apparent_offsets_and_utc():
    raw = """Date__(UT)__HR:MN, , , X_(sat-prim), Y_(sat-prim), vis.,
$$SOE
2027-Jan-01 01:50,*,m, -10, 20, t,
2027-Jan-01 01:51:30,*,m, -15, 24, O,
$$EOE
"""
    first, second = observer_rows(raw)
    assert first[0] == datetime(2027, 1, 1, 1, 50, tzinfo=UTC)
    assert second[0].second == 30
    assert first[1]["X_(sat-prim)"] == "-10"
    assert first[1]["Y_(sat-prim)"] == "20"
    assert second[1]["vis."] == "O"
    assert apparent_offsets(359.999, 0, .001, .001) == pytest.approx((7.2, 3.6))


def test_contacts_keep_occultation_and_total_eclipse_separate():
    # A partial eclipse starts behind Jupiter, and becomes total after reappearance.
    times = [0, 600, 1200]
    fine = {540: "*", 600: "P", 660: "U", 720: "u", 780: "p", 840: "*"}
    items = {kind: (a, b) for kind, a, b, _, _ in
             contact_brackets(times, ["*", "P", "*"], fine, 0, 1200)}
    assert items == {"occultation": (570, 690), "total_eclipse": (630, 750),
                     "umbral_eclipse": (570, 810)}


def test_oblate_disc_and_shadow_use_depth_and_sun_direction():
    radii = RADII["Saturn"]
    lat = planetocentric_latitude(20, radii)
    assert 0 < lat < 20
    assert projected_polar_diameter(17, 0, radii) == pytest.approx(17*radii[1]/radii[0])
    assert projected_polar_diameter(17, 90, radii) == pytest.approx(17)
    pole = np.array([0., 1., 0.])
    sun = np.array([0., 0., 1.])
    assert shadow_margin(np.array([0., 0., 400000.]), sun, pole, radii) > 0
    assert shadow_margin(np.array([0., 0., -400000.]), sun, pole, radii) < 0
    assert shadow_margin(np.array([0., 56000., 400000.]), sun, pole, radii) < 0


def test_grs_no_far_side_crossing_and_reference_validation():
    assert system_ii(284.95, 2451545.) == pytest.approx(43.30)
    assert system_ii(284.95, 2451546.) == pytest.approx(43.034)
    assert displacement(1, 359) == 2
    assert _meridian_crossings([0, 10, 20, 30], [179, -179, -1, 1]) == [25]
    assert projection(30, -22, 0, 0, 40)[0] > 0
    assert projection(120, -22, 0, 0, 40)[2] < 0
    import yaml
    model = yaml.safe_load(Path("config/jupiter_grs.yaml").read_text())
    model_parameters(model)
    with pytest.raises(ValueError, match="Invalid System II"):
        model_parameters({**model, "longitude_system": "System III"})


def test_legacy_moon_presentation_keeps_north_and_east(tmp_path):
    path = tmp_path / "jupiter_moons.csv"
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("date", "datetime_local", "moon", "dra_arcsec", "ddec_arcsec"))
        writer.writerow(("2027-01-01", "2027-01-02T01:00:00+10:00", "Io", 20.5, -2.1))
    instrument = _moon_instrument(2027, tmp_path, path.name, "Jupiter")
    point = instrument["nights"][0]["points"][0]
    assert point["offset_arcsec"] == point["dra_arcsec"] == 20.5
    assert point["ddec_arcsec"] == -2.1


@pytest.mark.parametrize(("model_available", "expected"), [
    (False, "missing_reference"),
    (True, "outside_model_validity"),
])
def test_grs_keeps_central_meridian_when_spot_forecast_unavailable(
    tmp_path, model_available, expected,
):
    import gzip
    import json

    from paa.compute.jupiter_grs import generate
    from paa.compute.planetary_nights import write_payload

    kernel = Path("output/_sources/occultations/de440s.bsp")
    if not kernel.is_file():
        pytest.skip("Run the normal DE440s source fetch to exercise GRS exports")
    config = tmp_path / "config"
    config.mkdir()
    if model_available:
        (config / "jupiter_grs.yaml").write_bytes(Path("config/jupiter_grs.yaml").read_bytes())
    payload_dir = tmp_path / "data"
    payload_dir.mkdir()
    (payload_dir / "satellite-systems.json").write_text(json.dumps({
        "systems": {"jupiter": {"parent_fields": [
            "observer_longitude_iii_west_deg", "light_time_minutes", "twilight",
        ]}},
    }))
    for month in range(1, 13):
        write_payload(payload_dir / f"satellite-jupiter-{month:02d}.json.gz", {
            "start_utc": f"2028-{month:02d}-01T02:00:00+00:00",
            "step_seconds": 600,
            "parent": [[23., 38., "daylight"], [29., 38., "daylight"]],
        })
    site = get_site(load_sites(Path("config/sites.yaml")), "se_qld")
    generate(2028, site, kernel, config, payload_dir)
    with gzip.open(payload_dir / "jupiter-grs.json.gz", "rt") as stream:
        result = json.load(stream)
    assert result["status"] == expected
    assert result["events"] == result["intervals"] == []
    assert all(0 <= row[0] < 360 and row[1:] == [None] * 6 for row in result["track"])
