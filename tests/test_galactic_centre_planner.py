from __future__ import annotations

import csv
import gzip
import json
import shutil
import subprocess
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from paa.render.galactic_centre_planner import _complete_night, _day_span, planner_available

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src/paa/render/static"


def test_planner_requires_all_authoritative_inputs(tmp_path):
    (tmp_path / "galactic_centre_samples.csv.gz").touch()
    assert not planner_available(tmp_path)


def test_dst_night_keeps_the_repeated_hour_in_minute_samples():
    day = date(2027, 4, 3)
    zone = ZoneInfo("Australia/Hobart")
    start, end = _day_span(day, zone, 12)
    assert (end - start) / 60_000 == 1500
    payload, heatmap = _complete_night(day, [[0] * 7] * 1500, [], zone, [])
    assert payload["start"] == start
    assert payload["end"] == end
    assert len(payload["samples"]) == 1500
    assert len(heatmap["samples"]) == 97


def test_custom_preferences_apply_dark_duration_before_altitude():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is unavailable")
    subprocess.run(
        [node, "--input-type=module", "-"],
        cwd=STATIC,
        input="""
            import assert from 'node:assert/strict';
            import {observingWindows, MINUTE} from './gc-data.js';
            const first = 37 * MINUTE, second = 43 * MINUTE;
            const night = {
              start: 0, end: 120 * MINUTE, solar: [[0,120 * MINUTE]],
              samples:Array.from({length:120}, (_,i) => [-25,-5,100,.5,i >= 37 && i < 43 ? 25 : 10,30,45]),
              events:[
                [first,'test','galactic_centre_altitude_deg',20,20,'rising'],
                [second,'test','galactic_centre_altitude_deg',20,20,'setting'],
              ],
            };
            const policy = {moon_horizon:-.8392, lunar_policy:'moon_below_horizon',
                            minimum_dark_minutes:60, useful_altitude:20};
            const windows = observingWindows(night,policy);
            assert.equal(windows.length,1);
            assert.equal(windows[0][0],first);
            assert.equal(windows[0][1],second);
            assert.equal(windows[0][4],'limited');
            assert.deepEqual(observingWindows(night,{...policy, minimum_dark_minutes:121}),[]);
        """,
        text=True,
        check=True,
    )


@pytest.mark.parametrize("site", ("se_qld", "southern_tasmania", "malabar_coast"))
def test_generated_defaults_match_published_science(site):
    edition = ROOT / "output" / site / "2027"
    annual = edition / "galactic-centre" / "annual.json.gz"
    if not annual.is_file():
        pytest.skip("Render the local 2027 planner to compare the full edition")
    with gzip.open(annual, "rt") as handle:
        planner = json.load(handle)
    with (edition / "data/milky_way_windows.csv").open(newline="") as handle:
        actual = {
            (row["date"], row["start_utc"], row["end_utc"]): row for row in csv.DictReader(handle)
        }

    def to_ms(value):
        return round(datetime.fromisoformat(value).timestamp() * 1000)

    expected = {
        (day, to_ms(a), to_ms(b)): (
            to_ms(row["maximum_utc"]),
            float(row["max_altitude_deg"]),
            row["rating"],
        )
        for (day, a, b), row in actual.items()
    }
    received = {
        (night["date"], a, b): (peak, altitude, grade)
        for night in planner["nights"]
        for a, b, peak, altitude, grade in night["windows"]
    }
    assert received == expected
    assert len(planner["nights"]) == 365
    assert planner["policy"] == json.loads(
        (edition / "data/galactic_centre_policy.json").read_text()
    )
    assert all(
        (annual.parent / f"nights-2027-{month:02d}.json.gz").is_file() for month in range(1, 13)
    )
