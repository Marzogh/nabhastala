from pathlib import Path

import numpy as np
import pytest

from paa.render.sky_charts import (
    _compass_ring,
    _visible_arc,
    generate_placeholder_sky_charts,
    project_altaz,
)


def test_project_altaz_places_cardinal_horizon_points() -> None:
    x, y = project_altaz(np.array([0, 0, 0, 0]), np.array([0, 90, 180, 270]))

    assert (x[0], y[0]) == pytest.approx((400, 70))
    assert (x[1], y[1]) == pytest.approx((70, 400))
    assert (x[2], y[2]) == pytest.approx((400, 730))
    assert (x[3], y[3]) == pytest.approx((730, 400))


def test_placeholder_chart_set_keeps_partial_render_links_valid(tmp_path: Path) -> None:
    outputs = generate_placeholder_sky_charts(year=2026, destination=tmp_path)

    assert len(outputs) == 12
    assert outputs[0].name == "month-01.svg"
    assert "Sky chart unavailable" in outputs[0].read_text(encoding="utf-8")


def test_compass_ring_includes_intercardinal_points_and_degree_bearings() -> None:
    ring = _compass_ring()

    assert ">NE<" in ring
    assert ">SW<" in ring
    assert ">30°<" in ring
    assert ring.count('class="bearing-tick"') == 72


def test_constellation_arc_stops_at_the_horizon_and_keeps_long_visible_segments() -> None:
    arc = _visible_arc((-15, 90), (45, 90))
    assert arc[0] == pytest.approx((70, 400))
    assert arc[-1] == pytest.approx((235, 400))
    assert len(_visible_arc((20, 30), (20, 200))) > 20
    assert _visible_arc((-20, 30), (-20, 200)) == []


def test_shared_sky_catalogues_preserve_approved_content() -> None:
    import json

    assets = Path(__file__).resolve().parents[1] / "src/paa/render/static/sky"
    stellar = json.loads((assets / "stars.json").read_text())
    assert len(stellar["stars"]) == 8870
    assert len(stellar["colourIndex"]) == 212
    assert len(stellar["constellations"]) == 88
    hips = {row[0] for row in stellar["stars"] + stellar["figureStars"]}
    for _, _, figures in stellar["constellations"]:
        assert figures
        assert all(hip in hips for pair in figures for hip in pair)
    deep = json.loads((assets / "deep-sky.json").read_text())
    assert len(deep) == 136
    assert {f"M{number}" for number in range(1, 111)} <= {row[0] for row in deep}
