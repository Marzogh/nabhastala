import json
import shutil
from importlib import resources
from pathlib import Path

import pytest

import paa.release as release_module
from paa.release import assemble_release, validate_release_tree


def _write(path: Path, content: str = "fixture") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _release_fixture(tmp_path: Path) -> Path:
    output = tmp_path / "output"
    static = resources.files("paa.render").joinpath("static")
    with resources.as_file(static) as static_path:
        shutil.copytree(static_path, output / "assets", ignore=shutil.ignore_patterns("covers"))
    _write(
        output / "index.html",
        '<html><head>  </head><body><a href="se_qld/2026/almanac.html">Edition</a>'
        '<link href="assets/site.css"></body></html>',
    )
    _write(output / "assets" / "site.css", 'body{background:url("art/paper.webp")}')
    _write(output / "assets" / "art" / "paper.webp")
    edition = output / "se_qld" / "2026"
    _write(
        edition / "almanac.html",
        '<html><head>  </head><body><a href="../../index.html">Home</a>'
        '<a href="months/01.html">January</a>'
        '<a href="../../pdf/nabhastala-2026-se-qld-field-edition.pdf">PDF</a>'
        '<a href="../../pdf/nabhastala-2026-se-qld-field-edition-photo.pdf">Photo PDF</a>'
        '<script src="assets/site.js"></script></body></html>',
    )
    _write(
        edition / "months" / "01.html",
        '<html><head>  </head><body><a href="../almanac.html">Annual</a></body></html>',
    )
    _write(edition / "data" / "index.html", '<html><head>  </head><body></body></html>')
    _write(edition / "data" / "sun_twilight.csv", "date\n2026-01-01\n")
    _write(edition / "data" / "daily_ephemeris.csv", "event_type\nrise\n")
    _write(edition / "data" / "daily_ephemeris.csv.gz", "compressed fixture")
    _write(edition / "sky" / "index.html", '<html><head>  </head><body></body></html>')
    _write(edition / "assets" / "site.js", "void 0;")
    _write(edition / "charts" / "sky" / "month-01.svg", "<svg></svg>")
    _write(edition / "cache" / "private-source.txt", "must not publish")
    _write(edition / "logs" / "run.log", "must not publish")
    _write(output / "pdf" / "nabhastala-2026-se-qld-field-edition.pdf", "%PDF")
    _write(output / "pdf" / "nabhastala-2026-se-qld-field-edition-red-light.pdf", "%PDF-red")
    _write(output / "pdf" / "nabhastala-2026-se-qld-field-edition-photo.pdf", "%PDF-photo")
    return output


def test_release_assembles_stable_routes_without_private_build_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from paa.render.html import SITE_CATALOG, render_field_edition_viewers

    output = _release_fixture(tmp_path)
    monkeypatch.setattr(release_module, "validation_failures", lambda *_: [])
    _write(output / "assets/.DS_Store")
    _write(output / "se_qld/2026/assets/field_pdf.css",
           (output / "assets/field_pdf.css").read_text(encoding="utf-8"))
    _write(output / "se_qld/2026/charts/.DS_Store")
    edition = output / "se_qld/2026"
    for asset in ("brand/favicon-32.png", "brand/icon-192.png", "styles.css"):
        _write(edition / "assets" / asset)
    cover, photo, red = render_field_edition_viewers(edition, SITE_CATALOG[0], 2026, output / "pdf")
    assert cover and photo and red
    _write(edition / "data/index.html", f'<a href="../{photo}">Photographic cover (PDF)</a>')

    destination = assemble_release(
        years=(2026,),
        site_ids=("se_qld",),
        output_dir=output,
        destination=tmp_path / "site",
    )

    annual = destination / "sites" / "se-qld" / "2026" / "index.html"
    month = destination / "sites" / "se-qld" / "2026" / "months" / "01.html"
    assert annual.is_file()
    assert '../../../index.html' in annual.read_text(encoding="utf-8")
    assert '../../../downloads/nabhastala-2026-se-qld-field-edition.pdf' in annual.read_text(
        encoding="utf-8"
    )
    assert "../../../downloads/nabhastala-2026-se-qld-field-edition-photo.pdf" in annual.read_text(
        encoding="utf-8"
    )
    assert (destination / "downloads/nabhastala-2026-se-qld-field-edition-photo.pdf").read_text() == "%PDF-photo"
    assert (destination / "downloads/nabhastala-2026-se-qld-field-edition-red-light.pdf").read_text() == "%PDF-red"
    for viewer_path, filename in (
        (cover, "field-edition.pdf"), (photo, "field-edition-photo.pdf"),
        (red, "field-edition-red-light.pdf"),
    ):
        viewer = annual.parent / viewer_path
        html = viewer.read_text(encoding="utf-8")
        pdf = f"../../../../downloads/nabhastala-2026-se-qld-{filename}"
        assert '<link rel="icon" type="image/png" sizes="32x32" href="../assets/brand/favicon-32.png">' in html
        assert f'<iframe src="{pdf}" title=' in html
        assert 'src="../../../../assets/usage.js"' in html
        assert 'href="#privacy"' in html and 'id="privacy-title"' in html
        assert f'<a href="{pdf}" download>Download PDF</a>' in html
        assert 'href="../index.html#downloads"' in html
    assert f'href="../{photo}"' in (annual.parent / "data/index.html").read_text()
    assert '../index.html' in month.read_text(encoding="utf-8")
    assert 'href="sites/se-qld/2026/"' in (
        destination / "index.html"
    ).read_text(encoding="utf-8")
    assert 'rel="canonical"' in annual.read_text(encoding="utf-8")
    assert (
        'href="https://chipsncode.com/nabhastala/"'
        in (destination / "index.html").read_text(encoding="utf-8")
    )
    assert not list(destination.rglob("cache"))
    assert not list(destination.rglob("logs"))
    assert not list(destination.rglob(".DS_Store"))
    assert not list(destination.rglob("field_pdf.css"))
    published_data = destination / "sites" / "se-qld" / "2026" / "data"
    assert not (published_data / "daily_ephemeris.csv").exists()
    assert (published_data / "daily_ephemeris.csv.gz").exists()
    _write(published_data / ".DS_Store", "Finder metadata after assembly")
    assert validate_release_tree(destination) == []

    window = destination / "sites/se-qld/2026/data/sun_twilight.csv"
    window.write_text("updated but unverified\n", encoding="utf-8")
    assert "release file missing, unlisted or changed: sites/se-qld/2026/data/sun_twilight.csv" in (
        validate_release_tree(destination)
    )


def test_release_validator_reports_missing_internal_targets(tmp_path: Path) -> None:
    root = tmp_path / "site"
    _write(root / ".nojekyll", "")
    _write(root / "sitemap.xml", "<urlset></urlset>")
    _write(root / "robots.txt", "User-agent: *")
    _write(root / "release.json", "{}")
    _write(
        root / "index.html",
        '<html><body><a href="missing/page.html">Missing</a></body></html>',
    )

    errors = validate_release_tree(root)

    assert any("missing internal target" in error for error in errors)


def test_rebuilding_one_edition_preserves_other_reviewed_years(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    output = _release_fixture(tmp_path)
    monkeypatch.setattr(release_module, "validation_failures", lambda *_: [])
    stage = tmp_path / "review"
    orientation = Path("assets/sky/orientation-2026.json")
    _write(output / orientation, "reviewed orientation")
    assemble_release(years=(2026,), site_ids=("se_qld",), output_dir=output, destination=stage)
    original = stage / "sites/se-qld/2026/index.html"
    original_bytes = original.read_bytes()
    _write(output / orientation, "unreviewed cached change")

    shutil.copytree(output / "se_qld/2026", output / "se_qld/2027")
    edition = output / "se_qld/2027/almanac.html"
    photo_link = '<a href="../../pdf/nabhastala-2026-se-qld-field-edition-photo.pdf">Photo PDF</a>'
    edition.write_text(edition.read_text().replace(photo_link, "").replace("2026-", "2027-"))
    _write(output / "pdf/nabhastala-2027-se-qld-field-edition.pdf", "%PDF")
    _write(output / "pdf/nabhastala-2027-se-qld-field-edition-red-light.pdf", "%PDF-red")
    assemble_release(
        years=(2027,), site_ids=("se_qld",), output_dir=output, destination=stage, retain=stage,
    )

    assert validate_release_tree(stage) == []
    assert original.read_bytes() == original_bytes
    assert (stage / orientation).read_text() == "reviewed orientation"
    catalog = json.loads((stage / "edition-catalog.json").read_text())
    assert [entry["year"] for entry in catalog] == [2026, 2027]

    edition.write_text('<a href="missing.html">Missing</a>')
    with pytest.raises(ValueError, match="missing internal target"):
        assemble_release(
            years=(2027,), site_ids=("se_qld",), output_dir=output, destination=stage, retain=stage,
        )
    assert validate_release_tree(stage) == []


def test_local_today_route_discovers_future_edition(tmp_path: Path) -> None:
    from paa.render.html import render_landing_html

    output = _release_fixture(tmp_path)
    future = output / "se_qld/2032"
    shutil.copytree(output / "se_qld/2026", future)
    _write(future / "data/sun_twilight.csv", "date\n2032-02-29\n")
    homepage = render_landing_html(output).read_text()
    assert 'href="se_qld/"' in homepage
    assert 'href="se_qld/2032/almanac.html"' in homepage
    today = (output / "se_qld/index.html").read_text()
    assert '<option value="2032">2032</option>' in today
    assert 'id="toolSky"' not in today
    entries = json.loads((output / "edition-catalog.json").read_text())
    assert entries[1]["nights"] == ["2032-02"]
    assert entries[1]["today"] == entries[0]["today"] == "se_qld/index.html"



def test_release_manifest_does_not_hash_finder_metadata(tmp_path: Path) -> None:
    for name in ("index.html", ".nojekyll", "sitemap.xml", "robots.txt", ".DS_Store"):
        _write(tmp_path / name)
    release_module._write_release_manifest(
        tmp_path, years=(2026,), site_ids=("se_qld",), base_url=release_module.PUBLIC_BASE_URL,
    )
    _write(tmp_path / ".DS_Store", "Finder updated metadata during assembly")
    assert ".DS_Store" not in json.loads((tmp_path / "release.json").read_text())["files_sha256"]
    assert validate_release_tree(tmp_path) == []
