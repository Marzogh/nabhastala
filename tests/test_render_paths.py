import csv
import json
from pathlib import Path

from paa.render.html import render_annual_html
from paa.validate.reports import generate_validation_report

FIXTURE = Path(__file__).parent / "fixtures" / "stage1_almanac.json"


def _write_fixture(data_dir: Path) -> None:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data_dir.mkdir(parents=True)
    for filename, table in fixture.items():
        rows = table["rows"]
        if table.get("repeat_to"):
            rows = [rows[0] for _ in range(table["repeat_to"])]
        with (data_dir / filename).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(table["headers"])
            writer.writerows(rows)


def _write_legacy_manifest(year_dir: Path, site_id: str = "se_qld") -> None:
    manifest = year_dir / "logs" / "run_manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"site_id": site_id}), encoding="utf-8")


def test_renderer_reads_legacy_data_but_only_writes_canonical_tree(tmp_path: Path) -> None:
    output = tmp_path / "output"
    legacy = output / "2027"
    _write_fixture(legacy / "data")
    _write_legacy_manifest(legacy)
    chart = legacy / "charts" / "milky_way_windows.png"
    chart.parent.mkdir(parents=True)
    chart.write_bytes(b"fixture-chart")

    rendered = render_annual_html(2027, "se_qld", output)

    assert rendered == output / "se_qld" / "2027" / "almanac.html"
    assert not (legacy / "almanac.html").exists()
    assert (rendered.parent / "months" / "01.html").exists()
    assert (rendered.parent / "charts" / "milky_way_windows.png").read_bytes() == b"fixture-chart"
    assert (rendered.parent / "data" / "moon_phase.csv").exists()
    assert (rendered.parent / "data" / "index.html").exists()
    assert (rendered.parent / "assets" / "data" / "jupiter-moons.json").exists()
    assert (rendered.parent / "assets" / "data" / "saturn-moons.json").exists()
    assert (output / "index.html").exists()
    html = rendered.read_text(encoding="utf-8")
    assert "The year at a glance" in html
    assert "Galactic Centre window" in html
    assert "Low-Moon darkness" in html
    assert "Planet visibility by month" in html
    assert "Jupiter and Saturn moons" not in html
    assert 'data-zone="Australia/Brisbane"' in (
        rendered.parent / "months" / "01.html"
    ).read_text(encoding="utf-8")
    assert 'id="year-overview" data-year-overview' in html
    assert 'src="../../assets/almanac-editorial.js?v=annual-highlight-chevron"' in html
    assert "Monthly observing guides" in html
    assert html.count('<a href="data/index.html">Data library</a>') == 1
    assert "Browse the data library" not in html
    assert html.count('class="pcell ') == 84
    assert "<script>unsafe</script>" not in html
    assert "&lt;script&gt;unsafe&lt;/script&gt;" not in html
    assert "<script>unsafe</script>" in (rendered.parent / "data" / "comets.csv").read_text(
        encoding="utf-8"
    )


def test_validation_reads_legacy_data_and_writes_canonical_report(tmp_path: Path) -> None:
    output = tmp_path / "output"
    legacy = output / "2027"
    _write_fixture(legacy / "data")
    _write_legacy_manifest(legacy)

    report = generate_validation_report(2027, "se_qld", output)

    assert report == output / "se_qld" / "2027" / "logs" / "validation_report.md"
    assert report.exists()
    assert not (output / "2027" / "logs" / "validation_report.md").exists()


def test_annual_chart_and_monthly_guide_pick_the_same_galactic_centre_session(tmp_path):
    from paa.render.almanac_views import (
        _best_milky_windows,
        build_month_guide,
        build_observing_instruments,
    )

    (tmp_path / "milky_way_windows.csv").write_text(
        "date,start_local,end_local,duration_minutes,max_altitude_deg,quality\n"
        "2026-07-10,2026-07-10T18:30:00+10:00,2026-07-11T02:30:00+10:00,480,80,excellent\n"
        "2026-07-11,2026-07-11T18:30:00+10:00,2026-07-11T19:30:00+10:00,60,89,excellent\n",
        encoding="utf-8",
    )
    best = _best_milky_windows(2026, tmp_path)[7]
    instruments = build_observing_instruments(2026, tmp_path)
    guide = build_month_guide(2026, 7, "se_qld", tmp_path)
    assert best["date"] == "2026-07-10"
    assert instruments["milky_way"]["summaries"][0]["date"] == best["date"]
    assert guide.milky_way_sessions[0].date == best["date"]
    assert guide.milky_way_sessions[0].rating == "excellent"
