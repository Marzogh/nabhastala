"""Exercise the browser astronomy implementation against independently computed Skyfield positions."""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pytest
from skyfield.api import Loader, Star, wgs84

from paa.render.html import SITE_CATALOG
from paa.render.sky_charts import PLANETS, _load_stars

ROOT = Path(__file__).resolve().parents[1]
SKY = ROOT / "src/paa/render/static/sky"
OUTPUT = ROOT / "output"
SOURCES = OUTPUT / "_sources"


def node(source: str, arguments: list[str] | None = None) -> str:
    executable = shutil.which("node")
    if not executable:
        pytest.skip("Node.js is needed to exercise the browser modules")
    run = subprocess.run(
        [executable, "--input-type=module", "-", *(arguments or [])],
        input=source,
        text=True,
        cwd=SKY,
        check=False,
        capture_output=True,
    )
    assert run.returncode == 0, run.stderr
    return run.stdout


def test_browser_timezones_and_clock_discontinuities() -> None:
    node("""
        import assert from 'node:assert/strict';
        import {localInstants, localTime} from './sky-time.js';

        const instant = Date.parse('2026-12-31T13:30:00Z');
        assert.equal(localTime(instant, 'Australia/Hobart').date, '2027-01-01');
        assert.equal(localTime(instant, 'Australia/Brisbane').date, '2026-12-31');
        assert.deepEqual(localTime(instant, 'Asia/Kolkata'),
                         {date:'2026-12-31', time:'19:00', offset:'+05:30'});
        assert.deepEqual(localInstants('2026-10-04', '02:30', 'Australia/Hobart'), []);
        assert.deepEqual(localInstants('2026-02-30', '02:30', 'Australia/Hobart'), []);
        const repeated = localInstants('2026-04-05', '02:30', 'Australia/Hobart');
        assert.equal(repeated.length, 2);
        assert.equal(repeated[1] - repeated[0], 3600000);
        assert.equal(localTime(repeated[0], 'Australia/Hobart').offset, '+11:00');
        assert.equal(localTime(repeated[1], 'Australia/Hobart').offset, '+10:00');
        assert.deepEqual(localInstants('2026-04-05', '02:30:19.234', 'Australia/Hobart'),
                         repeated.map(instant => instant + 19234));
    """)


@pytest.mark.parametrize("year", [2026, 2027])
@pytest.mark.parametrize("site", SITE_CATALOG, ids=[site["id"] for site in SITE_CATALOG])
def test_browser_positions_agree_with_skyfield(site, year) -> None:
    ephemeris_path = OUTPUT / str(site["id"]) / str(year) / "assets/data/sky-data.json"
    orientation_path = OUTPUT / "assets/sky" / f"orientation-{year}.json"
    if not ephemeris_path.exists() or not orientation_path.exists():
        pytest.skip("Render the local chart edition to exercise its real generated data")
    if not (SOURCES / "occultations" / "de440s.bsp").is_file():
        pytest.skip("Cached Skyfield sources are unavailable")

    zone = ZoneInfo(str(site["timezone"]))
    dates = [
        datetime(year, 1, 1, 0, 7, tzinfo=zone),
        datetime(year, 12, 31, 23, 48, tzinfo=zone),
    ]
    for month in (1, 4, 7, 10):
        start = datetime(year, month, 17, 0, 13, tzinfo=UTC)
        dates.extend(start + timedelta(hours=3 * index) for index in range(8))
    dates_ms = [round(date.timestamp() * 1000) for date in dates]
    sample_stars = [7588, 11767, 30438, 32349, 71683, 87937, 91262]
    deep_catalogue = json.loads((SKY / "deep-sky.json").read_text())
    deep_ids = ["M31", "M42", "M45", "M104"]
    deep_objects = {row[0]: row for row in deep_catalogue if row[0] in deep_ids}

    calculated = json.loads(
        node(
            """
        import {readFileSync} from 'node:fs';
        import {createSky, starObject, vector} from './astronomy.js';
        const read = path => JSON.parse(readFileSync(path, 'utf8'));
        const [ephemeris, orientation, dates, hip, deepIds] = process.argv.slice(2);
        const data = read(ephemeris);
        const model = createSky(data, read(orientation));
        const stars = read('stars.json').stars.filter(row => JSON.parse(hip).includes(row[0])).map(starObject);
        const deep = read('deep-sky.json').filter(row => JSON.parse(deepIds).includes(row[0]))
            .map(([id, name, type, ra, dec]) => ({id, kind:'deep', vector:vector(ra, dec)}));
        const bodies = Object.keys(data.bodies).map(id => ({id, kind:'body'}));
        const times = JSON.parse(dates);
        console.log(JSON.stringify(Object.fromEntries([...stars, ...deep, ...bodies].map(object =>
            [object.id, times.map(time => {
                const {alt, az} = model.position(object, time);
                return [alt, az];
            })]))));
    """,
            [
                str(ephemeris_path),
                str(orientation_path),
                json.dumps(dates_ms),
                json.dumps(sample_stars),
                json.dumps(deep_ids),
            ],
        )
    )

    loader = Loader(str(SOURCES / "occultations"))
    kernel = loader("de440s.bsp")
    times = loader.timescale().from_datetimes(dates)
    observer = (
        kernel["earth"]
        + wgs84.latlon(
            float(site["latitude"]), float(site["longitude"]), elevation_m=float(site["elevation"])
        )
    ).at(times)
    stars = _load_stars(SOURCES)
    targets = {name: kernel[key] for name, key in {"Sun": "sun", "Moon": "moon", **PLANETS}.items()}
    targets.update(
        {
            f"HIP {hip}": Star.from_dataframe(stars.loc[hip])
            for hip in sample_stars
            if hip in stars.index
        }
    )
    targets.update(
        {
            obj_id: Star(ra_hours=row[3] / 15, dec_degrees=row[4])
            for obj_id, row in deep_objects.items()
        }
    )
    errors = {}
    for name, target in targets.items():
        alt, az, _ = observer.observe(target).apparent().altaz()
        actual = np.deg2rad(np.asarray(calculated[name]))
        expected = np.deg2rad(np.column_stack((alt.degrees, az.degrees)))
        separation = (
            np.sin((actual[:, 0] - expected[:, 0]) / 2) ** 2
            + np.cos(actual[:, 0])
            * np.cos(expected[:, 0])
            * np.sin((actual[:, 1] - expected[:, 1]) / 2) ** 2
        )
        errors[name] = float(np.max(2 * np.rad2deg(np.arcsin(np.sqrt(separation))) * 60))
    print(f"{site['id']} {year}: maximum errors in arcminutes {errors}")
    assert max(errors.values()) <= 1


@pytest.mark.parametrize("site", SITE_CATALOG, ids=[site["id"] for site in SITE_CATALOG])
def test_fixed_object_events_agree_with_skyfield(site) -> None:
    from skyfield import almanac

    ephemeris = OUTPUT / str(site["id"]) / "2026/assets/data/sky-data.json"
    orientation = OUTPUT / "assets/sky/orientation-2026.json"
    if not all(
        path.is_file()
        for path in (
            ephemeris,
            orientation,
            SOURCES / "occultations/de440s.bsp",
        )
    ):
        pytest.skip("Render the local 2026 chart to exercise its generated data")
    start = datetime(2026, 7, 15, tzinfo=UTC)
    result = json.loads(
        node(
            """
        import {readFileSync} from 'node:fs';
        import {createSky, nextFixedObjectEvents, starObject, vector} from './astronomy.js';
        const read = path => JSON.parse(readFileSync(path, 'utf8'));
        const [ephemeris, orientation, start] = process.argv.slice(2);
        const model = createSky(read(ephemeris), read(orientation));
        const stars = read('stars.json').stars
            .filter(row => [11767, 30438, 7588, 677].includes(row[0])).map(starObject);
        const deep = read('deep-sky.json').filter(row => ['M31', 'M42', 'M104'].includes(row[0]))
            .map(([id, , , ra, dec]) => ({id, kind:'deep', vector:vector(ra, dec)}));
        console.log(JSON.stringify(Object.fromEntries([...stars, ...deep].map(object =>
            [object.id, nextFixedObjectEvents(model, object, Date.parse(start))]))));
    """,
            [str(ephemeris), str(orientation), start.isoformat()],
        )
    )

    loader = Loader(str(SOURCES / "occultations"))
    kernel = loader("de440s.bsp")
    timescale = loader.timescale()
    begin = timescale.from_datetime(start)
    end = timescale.from_datetime(start + timedelta(days=2))
    observer = kernel["earth"] + wgs84.latlon(
        float(site["latitude"]), float(site["longitude"]), elevation_m=float(site["elevation"])
    )
    stars = _load_stars(SOURCES)
    deep = {row[0]: row for row in json.loads((SKY / "deep-sky.json").read_text())}
    worst = 0.0
    for name, computed in result.items():
        if name.startswith("HIP "):
            target = Star.from_dataframe(stars.loc[int(name[4:])])
        else:
            row = deep[name]
            target = Star(ra_hours=row[3] / 15, dec_degrees=row[4])
        upper = almanac.find_transits(observer, target, begin, end)[0]
        assert computed["transit"]
        expected = upper.utc_datetime().timestamp()
        worst = max(worst, abs(expected - computed["transit"]["time"] / 1000))
        geometric, _, _ = observer.at(upper).observe(target).apparent().altaz()
        assert computed["transit"]["altitude"] == pytest.approx(
            float(geometric.degrees), abs=1 / 60
        )
        for name_of_event, find in (("rise", almanac.find_risings), ("set", almanac.find_settings)):
            times, possible = find(observer, target, begin, end, horizon_degrees=-0.5667)
            legitimate = times[possible]
            if not len(legitimate):
                assert name_of_event not in computed
                continue
            expected = legitimate[0].utc_datetime().timestamp()
            worst = max(worst, abs(expected - computed[name_of_event]["time"] / 1000))
        if name == "HIP 11767":
            assert computed["state"] == ("Circumpolar" if site["latitude"] > 0 else "Never rises")
    print(f"{site['id']}: largest computed event error {worst:.1f} seconds")
    assert worst <= 60


def test_chart_marking_colours_meet_contrast_thresholds() -> None:
    changes = json.loads(
        node("""
        import {legibleInk} from './sky-colour.js';
        const phases = [
            ['#d8e8ed', '#82969e', '#405b51', '#728577', '#315d9e'],
            ['#526b83', '#69859e', '#92bbd7', '#718da6', '#599ae6'],
            ['#263c55', '#69859e', '#92bbd7', '#718da6', '#599ae6'],
            ['#12253a', '#69859e', '#92bbd7', '#718da6', '#599ae6'],
            ['#060e1a', '#69859e', '#92bbd7', '#718da6', '#599ae6'],
            ['#ffffff', '#aaaaaa', '#333333', '#777777', '#111111'],
        ];
        console.log(JSON.stringify(phases.flatMap(([field, grid, name, figure, planet]) =>
            [[grid, 3, 1], [grid, 4.5, 1], [name, 4.5, 1], [figure, 3, .82], [planet, 4.5, 1]]
            .map(([original, minimum, opacity]) =>
                [field, legibleInk(original, field, minimum, opacity), minimum, opacity]))));
    """)
    )

    def rgb(s: str) -> np.ndarray:
        return np.array([int(s[i : i + 2], 16) for i in (1, 3, 5)])

    def light(colour: np.ndarray) -> float:
        channels = colour / 255
        linear = np.where(
            channels <= 0.04045, channels / 12.92, ((channels + 0.055) / 1.055) ** 2.4
        )
        return float(linear @ np.array([0.2126, 0.7152, 0.0722]))

    for field, marking, minimum, opacity in changes:
        background = rgb(field)
        composite = np.floor(background + opacity * (rgb(marking) - background) + 0.5)
        a, b = sorted((light(background), light(composite)))
        assert (b + 0.05) / (a + 0.05) >= minimum, (field, marking)
