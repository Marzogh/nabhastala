from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
import yaml

from paa.build_state import SECTION_ORDER, SECTION_OUTPUTS, BuildState, write_record
from paa.release import assemble_release


def inputs(tmp_path):
    config = tmp_path / "config"
    config.mkdir()
    for name in ("almanac.yaml", "sites.yaml"):
        shutil.copy2(Path("config") / name, config / name)
    output = tmp_path / "output"
    sources = output / "_sources/occultations"
    sources.mkdir(parents=True)
    (sources / "de440s.bsp").write_bytes(b"kernel A")
    (sources / "hip_main.dat").write_bytes(b"catalog")
    return config, output


def record_fake_edition(config, output):
    state = BuildState(2026, "se_qld", config, output)
    data = state.edition / "data"
    data.mkdir(parents=True)
    for names in SECTION_OUTPUTS.values():
        for name in names:
            (data / name).write_text("header\nvalue\n")
    chart = state.edition / "charts/milky_way_windows.png"
    chart.parent.mkdir()
    chart.write_bytes(b"chart")
    manifest = {}
    for section in SECTION_ORDER:
        manifest[section] = {
            "fingerprint": state.fingerprint(section, manifest),
            "outputs": state.outputs(section),
        }
    write_record(state.edition / "logs/section_manifest.json", manifest)
    return state, manifest


def test_same_size_and_mtime_scientific_input_change_invalidates_downstream(tmp_path):
    config, output = inputs(tmp_path)
    state, manifest = record_fake_edition(config, output)
    path = state.edition / "data/galactic_centre_events.csv"
    times = path.stat()
    path.write_text("header\nVALUE\n")
    os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))
    state = BuildState(2026, "se_qld", config, output)
    assert state.outputs("galactic_centre") != manifest["galactic_centre"]["outputs"]
    assert state.fingerprint("sun_moon", manifest) != manifest["sun_moon"]["fingerprint"]
    assert state.fingerprint("milky_way", manifest) != manifest["milky_way"]["fingerprint"]
    assert any("galactic_centre missing or changed outputs" in item for item in state.failures())


def test_policy_change_invalidates_derived_data_and_leaves_annual_astrometry_current(tmp_path):
    config, output = inputs(tmp_path)
    _, manifest = record_fake_edition(config, output)
    almanac = config / "almanac.yaml"
    settings = yaml.safe_load(almanac.read_text())
    settings["moon"]["max_illumination_for_dark_imaging"] = 0.23
    almanac.write_text(yaml.safe_dump(settings))
    state = BuildState(2026, "se_qld", config, output)
    initial_science = ("ephemeris", "galactic_centre")
    assert all(
        state.fingerprint(section, manifest) == manifest[section]["fingerprint"]
        for section in initial_science
    )
    sun = state.fingerprint("sun_moon", manifest)
    assert sun != manifest["sun_moon"]["fingerprint"]
    manifest["sun_moon"]["fingerprint"] = sun
    milky = state.fingerprint("milky_way", manifest)
    assert milky != manifest["milky_way"]["fingerprint"]
    manifest["milky_way"]["fingerprint"] = milky
    assert (
        state.fingerprint("ui_notes_milky_way", manifest)
        != manifest["ui_notes_milky_way"]["fingerprint"]
    )
    settings["milky_way"]["useful_altitude_deg"] = 21
    almanac.write_text(yaml.safe_dump(settings))
    changed = BuildState(2026, "se_qld", config, output)
    assert changed.fingerprint("sun_moon", manifest) == sun
    assert changed.fingerprint("milky_way", manifest) != milky


def test_release_refuses_mixed_versions_even_when_datasets_exist(tmp_path):
    config, output = inputs(tmp_path)
    state, _ = record_fake_edition(config, output)
    assert not state.failures()
    state.kernel_path.write_bytes(b"kernel B")
    destination = tmp_path / "stage"
    with pytest.raises(ValueError, match="galactic_centre outdated inputs"):
        assemble_release(
            years=(2026,),
            site_ids=("se_qld",),
            output_dir=output,
            destination=destination,
            config_dir=config,
        )
    assert not destination.exists()


def test_iers_content_change_only_invalidates_astropy_sections_and_their_dependants(
    tmp_path,
    monkeypatch,
):
    from astropy.utils import iers

    config, output = inputs(tmp_path)
    bundled = tmp_path / "bundled-iers.txt"
    bundled.write_bytes(b"table A")
    monkeypatch.setattr(iers, "IERS_A_FILE", bundled)
    monkeypatch.chdir(tmp_path)
    state, manifest = record_fake_edition(config, output)
    times = bundled.stat()
    bundled.write_bytes(b"table B")
    os.utime(bundled, ns=(times.st_atime_ns, times.st_mtime_ns))

    changed = BuildState(state.year, state.site.id, config, output)
    assert changed.failures() == [
        f"{section} outdated inputs; rebuild {section}"
        for section in ("planets", "moons", "meteors", "conjunctions")
    ]
    for section in ("planets", "moons", "meteors", "conjunctions"):
        manifest[section]["fingerprint"] = changed.fingerprint(section, manifest)
    for section in ("ui_notes_events", "ui_notes_validation"):
        assert changed.fingerprint(section, manifest) != manifest[section]["fingerprint"]
    assert changed.fingerprint("ephemeris", manifest) == manifest["ephemeris"]["fingerprint"]
    assert (
        changed.fingerprint("galactic_centre", manifest)
        == manifest["galactic_centre"]["fingerprint"]
    )


def test_finder_metadata_does_not_invalidate_rendered_editions(tmp_path):
    config, output = inputs(tmp_path)
    state, _ = record_fake_edition(config, output)
    for name in ("almanac.html", "data/index.html"):
        (state.edition / name).write_text("rendered")
    pdf = output / "pdf/nabhastala-2026-se-qld-field-edition.pdf"
    pdf.parent.mkdir()
    pdf.write_bytes(b"%PDF")
    red = pdf.with_name(pdf.stem + "-red-light.pdf")
    red.write_bytes(b"%PDF-red")
    for kind in ("html", "pdf"):
        write_record(state.edition / f"logs/render_manifest.{kind}.json", state.render_record(kind))

    metadata = state.edition / "charts/.DS_Store"
    metadata.write_bytes(b"Finder metadata")
    refreshed = BuildState(2026, "se_qld", config, output)
    assert refreshed.render_failures() == []

    red.unlink()
    assert "PDF missing or outdated; render pdf again" in BuildState(
        2026, "se_qld", config, output
    ).render_failures()
    red.write_bytes(b"%PDF-red")
    (state.edition / "almanac.html").write_text("modified")
    assert BuildState(2026, "se_qld", config, output).render_failures() == [
        "HTML missing or outdated; render html again"
    ]
