import csv
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from paa.compute.dark_windows import Interval
from paa.compute.galactic_centre import (
    GC,
    MOON,
    SAMPLE_FIELDS,
    SUN,
    Circumstances,
    SampleGrid,
    coverage,
    local_noon,
    observing_date,
    stamp,
    utc_at,
)
from paa.compute.milky_way import compute_milky_way_outputs
from paa.compute.sun_moon import (
    BELOW_HORIZON,
    BELOW_OR_FAINT,
    ObservingPolicy,
    build_dark_windows,
    by_observing_night,
    generate_sun_moon_tables,
    interval_row,
)
from paa.config import get_site, load_sites
from paa.validate.galactic_centre import _check_interval_rows

SITES = load_sites(Path("config/sites.yaml"))
KERNEL = Path("output/_sources/occultations/de440s.bsp")


def test_regression_published_10_july_2026_is_rejected_and_corrected():
    if not KERNEL.is_file():
        pytest.skip("Use astro-almanac fetch to prepare the DE440s integration fixture")
    site = get_site(SITES, "se_qld")
    zone = ZoneInfo(site.timezone)
    day = date(2026, 7, 10)
    start = int(local_noon(day, zone).timestamp())
    stop = int(local_noon(day + timedelta(days=1), zone).timestamp())
    with Circumstances(site, KERNEL) as engine:
        minute_seconds = np.arange(start, stop + 1, 60)
        grid = SampleGrid(start, stop, engine.evaluate(minute_seconds))
        grid.calculate_extrema(engine)
        events = []
        for field, threshold, labels in (
            (SUN, -18.0, ("astronomical_dawn", "astronomical_dusk")),
            (MOON, -0.8392, ("moonrise", "moonset")),
            (GC, 20.0, ("20_up", "20_down")),
        ):
            for instant, rising in grid.crossings(engine, field, threshold):
                events.append(
                    {
                        **stamp(instant, zone),
                        "field": field,
                        "threshold": str(threshold),
                        "event": labels[not rising],
                        "direction": "rising" if rising else "falling",
                    }
                )
        events.sort(key=lambda row: row["timestamp_utc"])
        policy = ObservingPolicy(-18, -0.8392, 60, BELOW_OR_FAINT, 0.25, 20, 25)
        solar, dark = build_dark_windows(2026, grid, engine, events, policy)
        correct, _ = compute_milky_way_outputs(dark, grid, engine, events, policy)
        tw, _, _ = generate_sun_moon_tables(2026, site, events, engine)
        twilight = next(row for row in tw if row["date"] == str(day))
        assert correct[0]["start_local"].startswith("2026-07-10T18:31:04")
        assert correct[0]["end_local"].startswith("2026-07-11T03:45:32")
        assert twilight["following_dawn_astronomical_local"].startswith("2026-07-11T05:15:39")
        assert twilight["dawn_astronomical_local"] == ""  # outside this one-night test grid
        assert solar[0]["end_local"] == twilight["following_dawn_astronomical_local"]
        assert len(correct) == 1
        strict = replace(policy, lunar_policy=BELOW_HORIZON)
        _, strict_dark = build_dark_windows(2026, grid, engine, events, strict)
        strict_rows, _ = compute_milky_way_outputs(strict_dark, grid, engine, events, strict)
        assert strict_rows[0]["end_local"].startswith("2026-07-11T03:00:2")
        assert correct[0]["end_utc"] > strict_rows[0]["end_utc"]

        fixture = Path(__file__).parent / "fixtures/se_qld_2026-07-10_published_milky_way.csv"
        with fixture.open(newline="") as handle:
            published = next(csv.DictReader(handle))
        earlier = Interval(
            *(
                datetime.fromisoformat(published[key]).astimezone(UTC)
                for key in ("start_local", "end_local")
            )
        )
        stale = {**correct[0], **interval_row(str(day), earlier, zone)}
        assert published["start_local"] == stale["start_local"]
        errors = _check_interval_rows(
            "milky_way_windows.csv", [stale], grid, engine, policy, 2026, dark, []
        )
        assert any("Sun exceeds configured darkness threshold" in error for error in errors)
        assert any("outside eligible parent darkness" in error for error in errors)


@pytest.mark.parametrize(("day", "hours"), [(date(2026, 4, 4), 25), (date(2026, 10, 3), 23)])
def test_tasmania_observing_nights_use_elapsed_utc_across_dst(day, hours):
    zone = ZoneInfo(get_site(SITES, "southern_tasmania").timezone)
    start, stop = local_noon(day, zone), local_noon(day + timedelta(days=1), zone)
    [(label, span)] = by_observing_night([Interval(start, stop)], 2026, zone)
    assert label == str(day)
    assert span.minutes == hours * 60
    repeated = start + timedelta(hours=14)
    assert observing_date(repeated.astimezone(zone)) == day


def test_fractional_timezone_leap_year_and_year_end_coverage():
    zone = ZoneInfo(get_site(SITES, "malabar_coast").timezone)
    start, end = coverage(2028, zone)
    assert end - start == (366 * 24 + 12) * 3600
    assert utc_at(start).isoformat() == "2027-12-31T18:30:00+00:00"
    assert utc_at(end).astimezone(zone).isoformat() == "2029-01-01T12:00:00+05:30"
    for day in (date(2028, 2, 29), date(2028, 12, 31)):
        morning = datetime(day.year, day.month, day.day, 18, 30, tzinfo=UTC)
        noon = local_noon(day, zone)
        assert observing_date(morning.astimezone(zone)) == day
        rows = by_observing_night([Interval(noon, morning + timedelta(hours=5))], 2028, zone)
        assert rows[0][0] == day.isoformat()
        assert rows[0][1].end.astimezone(zone).date() == day + timedelta(days=1)


def test_lunar_policy_is_explicit_and_twilight_labels_cannot_have_wrong_thresholds():
    assert (
        ObservingPolicy.from_config({"moon": {"require_moon_below_horizon": True}}).lunar_policy
        == BELOW_HORIZON
    )
    assert (
        ObservingPolicy.from_config(
            {"moon": {"observing_policy": BELOW_OR_FAINT}}
        ).maximum_illumination
        == 0.25
    )
    with pytest.raises(ValueError, match="astronomical twilight uses"):
        ObservingPolicy.from_config({"darkness": {"sun_altitude_deg": -6}})


def test_release_sample_check_rejects_missing_and_duplicate_minutes(tmp_path):
    import gzip

    from paa.validate.galactic_centre import _verify_samples

    zone = ZoneInfo(get_site(SITES, "malabar_coast").timezone)
    start = coverage(2026, zone)[0]
    path = tmp_path / "samples.csv.gz"

    def write_samples(offsets):
        with gzip.open(path, "wt", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=SAMPLE_FIELDS)
            writer.writeheader()
            for offset in offsets:
                writer.writerow(
                    {**stamp(start + offset, zone), **dict.fromkeys(SAMPLE_FIELDS[3:], 0)}
                )

    write_samples([0, 60, 120])
    assert _verify_samples(path, start, start + 120, zone) is None
    write_samples([0, 120])
    assert "gap" in _verify_samples(path, start, start + 120, zone)
    write_samples([0, 60, 60, 120])
    assert "duplicate" in _verify_samples(path, start, start + 120, zone)


def test_both_tasmania_repeated_hour_offsets_are_valid_local_times():
    from paa.validate.galactic_centre import _matching_local

    zone = ZoneInfo(get_site(SITES, "southern_tasmania").timezone)
    first = datetime(2026, 4, 4, 15, 31, tzinfo=UTC)
    second = first + timedelta(hours=1)
    assert _matching_local(first, "2026-04-05T02:31:00+11:00", zone)
    assert _matching_local(second, "2026-04-05T02:31:00+10:00", zone)
    assert not _matching_local(first, "2026-04-05T02:31:00+10:00", zone)
    assert not _matching_local(second, "2026-04-05T02:31:00+11:00", zone)
