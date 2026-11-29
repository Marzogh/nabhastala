from __future__ import annotations

import argparse
import csv
import fcntl
import hashlib
import json
import os
import subprocess
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import yaml

from paa import local_edition
from paa.build_state import (
    IERS_SECTIONS,
    SECTION_DEPS,
    SECTION_ORDER,
    BuildState,
    record_render,
    write_record,
)
from paa.compute.conjunctions import compute_conjunctions
from paa.compute.ephemeris import (
    compute_daily_ephemeris,
    fetch_sources,
    validate_ephemeris_rows,
    write_deterministic_gzip,
)
from paa.compute.galactic_centre import Circumstances, SampleGrid, coverage, generate, read_events
from paa.compute.jupiter_grs import generate as generate_grs
from paa.compute.meteors import compute_meteor_showers
from paa.compute.milky_way import (
    SUMMARY_FIELDS,
    WINDOW_FIELDS,
    compute_milky_way_outputs,
    save_milky_way_chart,
)
from paa.compute.minor_planets import compute_minor_planets_and_comets
from paa.compute.moons import compute_moon_offsets
from paa.compute.occultations import compute_lunar_occultations
from paa.compute.phenomena import compute_astronomical_phenomena
from paa.compute.planetary_nights import generate as generate_planetary_nights
from paa.compute.planets import compute_planet_visibility
from paa.compute.satellite_systems import generate as generate_systems
from paa.compute.sun_moon import (
    DARK_FIELDS,
    MOON_DARK_FIELDS,
    ObservingPolicy,
    build_dark_windows,
    generate_sun_moon_tables,
)
from paa.compute.ui_notes import NOTE_GROUPS, edition_notes, group_edition_notes
from paa.config import get_site, load_sites
from paa.io.field_database import field_database_url
from paa.io.postgres import ensure_schema, replace_rows, resolve_database_url, upsert_run
from paa.io.provenance import write_run_manifest
from paa.logging_config import configure_logging
from paa.paths import occult_cache_dir, resolve_site_year_dir, site_year_dir
from paa.release import assemble_release, validate_release_tree
from paa.render.field_guide import field_guide_data
from paa.render.html import render_annual_html
from paa.render.pdf import render_field_pdf
from paa.sources.occult_import import import_latest_occult_cache
from paa.validate.reports import generate_validation_report, validation_failures

DEFAULT_SITES = {
    "sites": [
        {
            "id": "se_qld",
            "name": "South East Queensland, Australia",
            "latitude_deg": -27.5,
            "longitude_deg": 153.0,
            "elevation_m": 50,
            "timezone": "Australia/Brisbane",
            "bortle": None,
        },
        {
            "id": "southern_tasmania",
            "name": "Southern Tasmania, Australia",
            "latitude_deg": -42.75,
            "longitude_deg": 146.98,
            "elevation_m": 120,
            "timezone": "Australia/Hobart",
            "bortle": None,
        },
        {
            "id": "malabar_coast",
            "name": "Malabar Coast, India",
            "latitude_deg": 11.2588,
            "longitude_deg": 75.7804,
            "elevation_m": 5,
            "timezone": "Asia/Kolkata",
            "bortle": None,
        },
    ]
}

DEFAULT_ALMANAC = {
    "year": 2027,
    "ephemeris": {
        "ephemeris": "de440s.bsp",
        "star_magnitude_limit": 3.0,
        "sun_horizon_deg": -0.8333,
        "moon_horizon_deg": -0.8392,
        "point_horizon_deg": -0.5667,
    },
    "darkness": {
        "twilight": "astronomical",
        "sun_altitude_deg": -18,
        "min_dark_window_minutes": 60,
    },
    "moon": {"max_illumination_for_dark_imaging": 0.25, "observing_policy": "moon_below_or_faint"},
    "milky_way": {"useful_altitude_deg": 20, "excellent_altitude_deg": 25},
    "planets": {"min_altitude_deg": 25, "excellent_altitude_deg": 45},
}

SECTION_ALIASES = {
    "ui_notes_all": {
        "ui_notes_context",
        "ui_notes_tonight",
        "ui_notes_milky_way",
        "ui_notes_events",
        "ui_notes_validation",
        "ui_notes_recommendations",
        "ui_notes_bundle",
    }
}


def cmd_init_config(args: argparse.Namespace) -> int:
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    files = {
        "sites.yaml": DEFAULT_SITES,
        "almanac.yaml": DEFAULT_ALMANAC,
        "horizons_objects.yaml": {"major_planets": {}},
        "meteor_showers.yaml": {"showers": []},
        "target_catalog.yaml": {"targets": []},
    }
    for name, content in files.items():
        path = output / name
        if not path.exists():
            path.write_text(yaml.safe_dump(content, sort_keys=False), encoding="utf-8")
    print(f"Initialized config in {output}")
    return 0


def cmd_fetch(args: argparse.Namespace) -> int:
    config_dir = Path(args.config_dir)
    sites = load_sites(config_dir / "sites.yaml")
    selected = get_site(sites, args.site)
    almanac = yaml.safe_load((config_dir / "almanac.yaml").read_text(encoding="utf-8")) or {}
    ephemeris_name = str(
        almanac.get("ephemeris", {}).get("ephemeris", "de440s.bsp")
    )
    print("[fetch] shared annual ephemeris sources", flush=True)
    fetch_sources(Path("output") / "_sources", ephemeris_name)
    out = site_year_dir(Path("output"), selected.id, args.year) / "cache" / "_run"
    out.mkdir(parents=True, exist_ok=True)
    (out / "fetch_sources.txt").write_text(
        f"cached sources prepared for {selected.id} {args.year}\n", encoding="utf-8"
    )
    print(f"[fetch] complete for {selected.id} ({args.year})")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    directory = site_year_dir(Path("output"), args.site, args.year) / "logs"
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "build.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"[build] Waiting for the current build of {args.site} {args.year}", flush=True)
            fcntl.flock(lock, fcntl.LOCK_EX)
        return _build_edition(args)


def _build_edition(args: argparse.Namespace) -> int:
    config_dir = Path(args.config_dir)
    sites = load_sites(config_dir / "sites.yaml")
    site = get_site(sites, args.site)
    almanac = yaml.safe_load((config_dir / "almanac.yaml").read_text(encoding="utf-8")) or {}

    policy = ObservingPolicy.from_config(almanac)
    state = BuildState(args.year, args.site, config_dir, Path("output"))

    year_out = site_year_dir(Path("output"), args.site, args.year)
    out = year_out / "data"
    out.mkdir(parents=True, exist_ok=True)
    explicit_requested = _parse_explicit_sections(args.sections)
    requested = _resolve_requested_sections(args.sections)
    if requested & IERS_SECTIONS:
        from astropy.utils import iers

        # Keep section-only builds on the same offline table as annual builds.
        iers.conf.auto_download = False
        iers.conf.auto_max_age = None
    manifest_path = year_out / "logs" / "section_manifest.json"
    section_manifest = _read_json(manifest_path) if manifest_path.exists() else {}
    ctx: dict[str, list[dict]] = {}

    def load_csv(name: str) -> list[dict]:
        if name in ctx:
            return ctx[name]
        p = out / f"{name}.csv"
        rows = _read_csv(p) if p.exists() else []
        ctx[name] = rows
        return rows

    grid = None
    events = None
    note_groups = None

    def load_circumstances():
        nonlocal grid, events
        if grid is None:
            events = read_events(out / "galactic_centre_events.csv")
            start, stop = coverage(args.year, state.zone)
            grid = SampleGrid.read(out / "galactic_centre_samples.csv.gz", start, stop, events)
        return grid, events

    for section in SECTION_ORDER:
        if section not in requested:
            continue
        fp = state.fingerprint(section, section_manifest)
        prev = section_manifest.get(section, {})
        force_this = args.force and section in explicit_requested
        if (
            (not force_this)
            and prev.get("fingerprint") == fp
            and bool(prev.get("outputs"))
            and prev.get("outputs") == state.outputs(section)
        ):
            print(f"[build] {section}: unchanged; skip", flush=True)
            continue

        if section == "ephemeris":
            ephemeris_cfg = almanac.get("ephemeris", {})
            print(f"[build] ephemeris: start for {site.id}", flush=True)
            event_rows = compute_daily_ephemeris(
                year=args.year,
                site=site,
                source_root=Path("output") / "_sources",
                ephemeris_name=str(ephemeris_cfg.get("ephemeris", "de440s.bsp")),
                star_magnitude_limit=float(
                    ephemeris_cfg.get("star_magnitude_limit", 3.0)
                ),
                sun_horizon_deg=float(ephemeris_cfg.get("sun_horizon_deg", -0.8333)),
                moon_horizon_deg=float(ephemeris_cfg.get("moon_horizon_deg", -0.8392)),
                point_horizon_deg=float(ephemeris_cfg.get("point_horizon_deg", -0.5667)),
            )
            event_path = out / "daily_ephemeris.csv"
            compressed_path = out / "daily_ephemeris.csv.gz"
            _write_csv(event_path, event_rows)
            write_deterministic_gzip(event_path, compressed_path)
            ephemeris_failures = validate_ephemeris_rows(
                event_rows,
                expected_year=args.year,
                expected_star_count=(
                    177
                    if float(ephemeris_cfg.get("star_magnitude_limit", 3.0)) == 3.0
                    else None
                ),
            )
            if ephemeris_failures:
                raise RuntimeError(
                    "Ephemeris validation failed: " + "; ".join(ephemeris_failures)
                )
            print(
                f"[build] ephemeris: validated {len(event_rows)} rows; "
                f"CSV {event_path.stat().st_size / 1024 / 1024:.1f} MiB; "
                f"gzip {compressed_path.stat().st_size / 1024 / 1024:.1f} MiB",
                flush=True,
            )
            ctx["daily_ephemeris"] = event_rows
        elif section == "galactic_centre":
            generate(args.year, site, state.kernel_path, out, policy.moon_horizon)
        elif section == "sun_moon":
            print("[build] Sun, Moon and darkness intervals...", flush=True)
            grid, events = load_circumstances()
            with Circumstances(site, state.kernel_path) as engine:
                twilight_rows, moon_phase_rows, moonrise_rows = generate_sun_moon_tables(
                    args.year, site, events, engine
                )
                solar_rows, dark_rows = build_dark_windows(args.year, grid, engine, events, policy)
            _write_csv(out / "sun_twilight.csv", twilight_rows)
            _write_csv(out / "moon_phase.csv", moon_phase_rows)
            _write_csv(out / "moonrise_moonset.csv", moonrise_rows)
            _write_csv(out / "solar_dark_windows.csv", solar_rows, DARK_FIELDS)
            _write_csv(out / "moon_dark_windows.csv", dark_rows, MOON_DARK_FIELDS)
            (
                ctx["sun_twilight"], ctx["moon_phase"], ctx["moonrise_moonset"],
                ctx["moon_dark_windows"],
            ) = twilight_rows, moon_phase_rows, moonrise_rows, dark_rows
        elif section == "milky_way":
            print("[build] Galactic Centre observing windows...", flush=True)
            grid, events = load_circumstances()
            dark_rows = load_csv("moon_dark_windows")
            with Circumstances(site, state.kernel_path) as engine:
                mw_rows, mw_monthly_rows = compute_milky_way_outputs(
                    dark_rows, grid, engine, events, policy
                )
            _write_csv(out / "milky_way_windows.csv", mw_rows, WINDOW_FIELDS)
            _write_csv(out / "milky_way_monthly_summary.csv", mw_monthly_rows, SUMMARY_FIELDS)
            write_record(out / "galactic_centre_policy.json", asdict(policy))
            save_milky_way_chart(dark_rows, grid, policy, year_out / "charts/milky_way_windows.png")
            ctx["milky_way_windows"], ctx["milky_way_monthly_summary"] = mw_rows, mw_monthly_rows
        elif section == "planets":
            print("[build] planet visibility...", flush=True)
            planets_cfg = almanac.get("planets", {})
            planet_daily, planet_monthly = compute_planet_visibility(
                year=args.year,
                latitude_deg=site.latitude_deg,
                longitude_deg=site.longitude_deg,
                elevation_m=site.elevation_m,
                timezone=site.timezone,
                min_alt_deg=float(planets_cfg.get("min_altitude_deg", 25)),
                excellent_alt_deg=float(planets_cfg.get("excellent_altitude_deg", 45)),
                ephemeris_rows=load_csv("daily_ephemeris"),
            )
            _write_csv(out / "planet_visibility_daily.csv", planet_daily)
            _write_csv(out / "planet_visibility_monthly_summary.csv", planet_monthly)
            ctx["planet_visibility_daily"], ctx["planet_visibility_monthly_summary"] = (
                planet_daily,
                planet_monthly,
            )
        elif section == "planetary_nights":
            criteria = almanac.get("planets", {})
            generate_planetary_nights(
                args.year, site, state.kernel_path, out,
                minimum=float(criteria.get("min_altitude_deg", 25)),
                excellent=float(criteria.get("excellent_altitude_deg", 45)),
            )
        elif section == "moons":
            print("[build] moon offsets...", flush=True)
            jupiter_moons, saturn_moons = compute_moon_offsets(
                year=args.year,
                site_lat=site.latitude_deg,
                site_lon=site.longitude_deg,
                site_elev=site.elevation_m,
                site_tz=site.timezone,
                config_dir=config_dir,
                planet_daily_csv=out / "planet_visibility_daily.csv",
                cache_dir=year_out / "cache" / "horizons" / "moons",
            )
            _write_csv(out / "jupiter_moons.csv", jupiter_moons)
            _write_csv(out / "saturn_moons.csv", saturn_moons)
            ctx["jupiter_moons"], ctx["saturn_moons"] = jupiter_moons, saturn_moons
        elif section == "satellite_systems":
            generate_systems(
                args.year, site, state.kernel_path, config_dir,
                Path("output/_sources/horizons/apparent"), out,
            )
        elif section == "jupiter_grs":
            generate_grs(args.year, site, state.kernel_path, config_dir, out)
        elif section in {"minor_planets", "comets"}:
            print(f"[build] {section.replace('_', ' ')}...", flush=True)
            minor_rows = ctx.get("minor_planets")
            comet_rows = ctx.get("comets")
            if minor_rows is None or comet_rows is None:
                minor_rows, comet_rows = compute_minor_planets_and_comets(
                    year=args.year,
                    site_lat=site.latitude_deg,
                    site_lon=site.longitude_deg,
                    site_elev=site.elevation_m,
                    timezone_name=site.timezone,
                    config_dir=config_dir,
                    cache_dir=year_out / "cache" / "horizons" / "small-bodies",
                )
            if section == "minor_planets":
                _write_csv(out / "minor_planets.csv", minor_rows)
            else:
                _write_csv(out / "comets.csv", comet_rows)
            ctx["minor_planets"], ctx["comets"] = minor_rows, comet_rows
        elif section == "occultations":
            print("[build] lunar occultations...", flush=True)
            occult_rows = import_latest_occult_cache(
                args.year,
                args.site,
                site.timezone,
                almanac.get("occultations", {}),
                output_dir=Path("output"),
            )
            if not occult_rows:
                occult_rows = compute_lunar_occultations(
                    year=args.year,
                    latitude_deg=site.latitude_deg,
                    longitude_deg=site.longitude_deg,
                    elevation_m=site.elevation_m,
                    timezone_name=site.timezone,
                    cfg=almanac.get("occultations", {}),
                    source_cache=Path("output") / "_sources" / "occultations",
                )
            _write_csv(out / "lunar_occultations.csv", occult_rows)
            ctx["lunar_occultations"] = occult_rows
        elif section == "phenomena":
            print("[build] eclipses and planetary phenomena...", flush=True)
            phenomena_rows = compute_astronomical_phenomena(
                year=args.year,
                latitude_deg=site.latitude_deg,
                longitude_deg=site.longitude_deg,
                elevation_m=site.elevation_m,
                timezone_name=site.timezone,
                source_cache=Path("output") / "_sources" / "occultations",
                ephemeris_name=str(
                    almanac.get("occultations", {}).get("ephemeris", "de440s.bsp")
                ),
            )
            _write_csv(out / "astronomical_phenomena.csv", phenomena_rows)
            ctx["astronomical_phenomena"] = phenomena_rows
        elif section == "meteors":
            print("[build] meteor showers...", flush=True)
            meteor_rows = compute_meteor_showers(
                args.year,
                site.latitude_deg,
                site.longitude_deg,
                site.elevation_m,
                site.timezone,
                config_dir,
            )
            _write_csv(out / "meteor_showers.csv", meteor_rows)
            ctx["meteor_showers"] = meteor_rows
        elif section == "conjunctions":
            print("[build] conjunctions...", flush=True)
            conjunction_rows = compute_conjunctions(
                year=args.year,
                latitude_deg=site.latitude_deg,
                longitude_deg=site.longitude_deg,
                elevation_m=site.elevation_m,
                timezone=site.timezone,
            )
            _write_csv(out / "conjunctions.csv", conjunction_rows)
            ctx["conjunctions"] = conjunction_rows
        elif section == "ui_notes_bundle":
            print("[build] UI notes bundle...", flush=True)
            notes = [row for group in NOTE_GROUPS for row in _read_csv(out / f"ui_notes.{group}.csv")]
            _write_csv(out / "ui_notes.csv", notes)
            (out / "ui_notes.json").write_text(json.dumps(notes, indent=2), encoding="utf-8")
            ctx["ui_notes"] = notes
        elif section.startswith("ui_notes_"):
            group = section.removeprefix("ui_notes_")
            print(f"[build] UI notes for {group}...", flush=True)
            if note_groups is None:
                note_groups = group_edition_notes(edition_notes(
                    load_csv=load_csv, year=args.year, site_name=site.name, timezone=site.timezone
                ))
            _write_csv(out / f"ui_notes.{group}.csv", note_groups[group])
        section_manifest[section] = {"fingerprint": fp, "outputs": state.outputs(section, refresh=True)}
        write_record(manifest_path, section_manifest)

    twilight_rows = load_csv("sun_twilight")
    moon_phase_rows = load_csv("moon_phase")
    moonrise_rows = load_csv("moonrise_moonset")
    dark_rows = load_csv("moon_dark_windows")
    mw_rows = load_csv("milky_way_windows")
    mw_monthly_rows = load_csv("milky_way_monthly_summary")
    planet_daily = load_csv("planet_visibility_daily")
    planet_monthly = load_csv("planet_visibility_monthly_summary")
    jupiter_moons = load_csv("jupiter_moons")
    saturn_moons = load_csv("saturn_moons")
    minor_rows = load_csv("minor_planets")
    comet_rows = load_csv("comets")
    occult_rows = load_csv("lunar_occultations")
    meteor_rows = load_csv("meteor_showers")
    conjunction_rows = load_csv("conjunctions")
    ui_notes = load_csv("ui_notes")

    run_id = None
    if not args.skip_db:
        database_url = resolve_database_url(args.database_url)
        ensure_schema(database_url)
        run_id = upsert_run(database_url, args.year, args.site)
        replace_rows(database_url, "sun_twilight", run_id, twilight_rows)
        replace_rows(database_url, "moon_phase", run_id, moon_phase_rows)
        replace_rows(database_url, "moonrise_moonset", run_id, moonrise_rows)
        replace_rows(database_url, "moon_dark_windows", run_id, dark_rows)
        replace_rows(database_url, "milky_way_windows", run_id, mw_rows)
        replace_rows(database_url, "milky_way_monthly_summary", run_id, mw_monthly_rows)
        replace_rows(database_url, "planet_visibility_daily", run_id, planet_daily)
        replace_rows(database_url, "planet_visibility_monthly", run_id, planet_monthly)
        replace_rows(database_url, "jupiter_moon_offsets", run_id, jupiter_moons)
        replace_rows(database_url, "saturn_moon_offsets", run_id, saturn_moons)
        replace_rows(database_url, "minor_planet_opportunities", run_id, minor_rows)
        replace_rows(database_url, "comet_opportunities", run_id, comet_rows)
        replace_rows(database_url, "lunar_occultations", run_id, occult_rows)
        replace_rows(database_url, "meteor_showers", run_id, meteor_rows)
        replace_rows(database_url, "conjunctions", run_id, conjunction_rows)
        replace_rows(database_url, "ui_notes", run_id, ui_notes)
        if args.sections.strip().lower() == "all":
            field_guide_data(args.year, args.site, Path("output"), config_dir, database_url=database_url)

    report = generate_validation_report(args.year, args.site, Path("output"))
    manifest = write_run_manifest(
        args.year, args.site, config_dir=config_dir, output_dir=Path("output"), run_id=run_id
    )

    print(f"Build complete for {args.site} ({args.year}) through Milestone 7; run_id={run_id}")
    print(f"Validation: {report}")
    print(f"Manifest: {manifest}")
    return 0


def cmd_import_occult(args: argparse.Namespace) -> int:
    source = Path(args.file)
    if not source.exists():
        raise SystemExit(f"File not found: {source}")
    cache_dir = occult_cache_dir(Path("output"), args.site, args.year)
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / source.name
    target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"Imported Occult file to {target}")
    return 0


def _optional_database_url(args: argparse.Namespace) -> str | None:
    return getattr(args, "database_url", None) or os.getenv("PAA_DATABASE_URL") or os.getenv("DATABASE_URL")


def cmd_field_guides(args: argparse.Namespace) -> int:
    config = Path(args.config_dir)
    sites = _release_site_ids(args.sites, config)
    for site_id in sites:
        directory = resolve_site_year_dir(Path("output"), site_id, args.year, required="data") / "data"
        if not directory.is_dir():
            raise SystemExit(f"Missing built edition data: {directory}")
    print("[field guide] Check PostgreSQL.", flush=True)
    try:
        database = field_database_url(_optional_database_url(args), config.resolve().parent / "docker-compose.yml")
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Field guide database setup failed: {error}") from error
    for site_id in sites:
        print(f"[field guide] Prepare and render {site_id} ({args.year})", flush=True)
        path = render_field_pdf(args.year, site_id, Path("output"),
                                config_dir=config, database_url=database)
        record_render(args.year, site_id, Path("output"), config, "pdf")
        print(f"[field guide] Local PDF: {path}", flush=True)
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    config_dir = Path(args.config_dir)
    if args.format == "html":
        options = {"reuse_sky": True} if getattr(args, "reuse_sky", False) else {}
        html_path = render_annual_html(args.year, args.site, Path("output"), **options)
        record_render(args.year, args.site, Path("output"), config_dir, "html")
        print(f"Rendered HTML: {html_path}")
        return 0
    if args.format == "pdf":
        pdf_path = render_field_pdf(args.year, args.site, Path("output"),
                                    config_dir=config_dir, database_url=_optional_database_url(args))
        record_render(args.year, args.site, Path("output"), config_dir, "pdf")
        print(f"Rendered PDF: {pdf_path}")
        return 0
    raise SystemExit("format must be one of: html, pdf")


def cmd_validate(args: argparse.Namespace) -> int:
    log_path = site_year_dir(Path("output"), args.site, args.year) / "logs" / "run.log"
    configure_logging(log_path)
    config_dir = Path(args.config_dir)
    failures = validation_failures(args.year, args.site, Path("output"), config_dir)
    report = generate_validation_report(args.year, args.site, Path("output"), failures)
    print(f"Validation complete: {report}")
    if failures:
        print("\n".join(failures), flush=True)
    return int(bool(failures))


def cmd_annual_release(args: argparse.Namespace) -> int:
    """Regenerate a complete reviewed local edition without publishing it."""
    config_dir = Path(args.config_dir)
    configured_sites = load_sites(config_dir / "sites.yaml")
    if args.sites.strip().lower() == "all":
        site_ids = [site.id for site in configured_sites]
    else:
        site_ids = [item.strip() for item in args.sites.split(",") if item.strip()]
        for site_id in site_ids:
            get_site(configured_sites, site_id)
    if not site_ids:
        raise SystemExit("No observing sites selected")

    completed: list[dict[str, str]] = []
    for site_id in site_ids:
        print(f"[annual-release] regenerate {site_id} ({args.year})", flush=True)
        cmd_build(
            argparse.Namespace(
                year=args.year,
                site=site_id,
                config_dir=args.config_dir,
                database_url=None,
                skip_db=True,
                sections=args.sections,
                force=args.force,
            )
        )
        print(f"[annual-release] validate astronomy and provenance for {site_id}", flush=True)
        failures = validation_failures(args.year, site_id, Path("output"), config_dir)
        report = generate_validation_report(args.year, site_id, Path("output"), failures)
        if failures:
            raise SystemExit(
                f"Validation failed for {site_id}: {', '.join(failures)}. See {report}"
            )
        print(f"[annual-release] render field PDF for {site_id} ({args.year})", flush=True)
        pdf_path = render_field_pdf(args.year, site_id, Path("output"),
                                    config_dir=config_dir, database_url=_optional_database_url(args))
        record_render(args.year, site_id, Path("output"), config_dir, "pdf")
        html_path = render_annual_html(args.year, site_id, Path("output"))
        record_render(args.year, site_id, Path("output"), config_dir, "html")
        completed.append(
            {
                "site_id": site_id,
                "html": str(html_path),
                "pdf": str(pdf_path),
                "validation_report": str(report),
            }
        )

    release_root = Path("output") / "releases" / str(args.year)
    release_root.mkdir(parents=True, exist_ok=True)
    file_hashes: dict[str, str] = {}
    for site_id in site_ids:
        edition_root = site_year_dir(Path("output"), site_id, args.year)
        for path in sorted(edition_root.rglob("*")):
            if path.is_file():
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                file_hashes[str(path.relative_to(Path("output")))] = digest
    manifest = release_root / "annual_release.json"
    manifest.write_text(
        json.dumps(
            {
                "generated_at_utc": datetime.now(UTC).isoformat(),
                "year": args.year,
                "sites": completed,
                "sections": args.sections,
                "files_sha256": file_hashes,
                "published": False,
            },
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    print(f"Annual release ready for review: {manifest}")
    return 0


def _comma_separated_years(raw: str) -> tuple[int, ...]:
    try:
        years = tuple(dict.fromkeys(int(item.strip()) for item in raw.split(",") if item.strip()))
    except ValueError as error:
        raise SystemExit("--years must be a comma-separated list of years") from error
    if not years:
        raise SystemExit("At least one release year is required")
    return years


def _release_site_ids(raw: str, config_dir: Path) -> tuple[str, ...]:
    configured = load_sites(config_dir / "sites.yaml")
    if raw.strip().lower() == "all":
        return tuple(site.id for site in configured)
    site_ids = tuple(dict.fromkeys(item.strip() for item in raw.split(",") if item.strip()))
    for site_id in site_ids:
        get_site(configured, site_id)
    if not site_ids:
        raise SystemExit("At least one release site is required")
    return site_ids


def cmd_release(args: argparse.Namespace) -> int:
    years = _comma_separated_years(args.years)
    site_ids = _release_site_ids(args.sites, Path(args.config_dir))
    destination = assemble_release(
        years=years,
        site_ids=site_ids,
        output_dir=Path("output"),
        destination=Path(args.dest),
        base_url=args.base_url,
        config_dir=Path(args.config_dir),
        retain=Path(args.retain) if args.retain else None,
    )
    file_count = sum(1 for path in destination.rglob("*") if path.is_file())
    print(f"Reviewed release assembled: {destination} ({file_count} files)")
    return 0


def cmd_release_check(args: argparse.Namespace) -> int:
    errors = validate_release_tree(Path(args.dest))
    if errors:
        raise SystemExit("Release validation failed:\n" + "\n".join(errors))
    print(f"Release tree is valid: {args.dest}")
    return 0


def cmd_db_init(args: argparse.Namespace) -> int:
    db = resolve_database_url(args.database_url)
    ensure_schema(db)
    print("Database schema ready")
    return 0


def cmd_db_check(args: argparse.Namespace) -> int:
    db = resolve_database_url(args.database_url)
    import psycopg

    with psycopg.connect(db) as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM paa.runs")
        runs = cur.fetchone()[0]
        cur.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema='paa' ORDER BY table_name"
        )
        tables = [r[0] for r in cur.fetchall()]
    print(f"runs={runs}")
    print("tables=" + ",".join(tables))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nabhastala", description="Nabhastala field almanac"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init-config")
    p.add_argument("--output", default="config")
    p.set_defaults(func=cmd_init_config)

    p = sub.add_parser("fetch")
    p.add_argument("--year", type=int, required=True)
    p.add_argument("--site", required=True)
    p.add_argument("--config-dir", default="config")
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("build")
    p.add_argument("--year", type=int, required=True)
    p.add_argument("--site", required=True)
    p.add_argument("--config-dir", default="config")
    p.add_argument("--database-url", default=None)
    p.add_argument("--skip-db", action="store_true")
    p.add_argument(
        "--sections",
        default="all",
        help=f"Comma-separated sections: {', '.join(SECTION_ORDER)}, ui_notes_all, or 'all'",
    )
    p.add_argument(
        "--force",
        action="store_true",
        help="Rebuild selected sections even when fingerprint is unchanged",
    )
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("import-occult")
    p.add_argument("--year", type=int, required=True)
    p.add_argument("--site", required=True)
    p.add_argument("--file", required=True)
    p.set_defaults(func=cmd_import_occult)

    p = sub.add_parser("render")
    p.add_argument("--year", type=int, required=True)
    p.add_argument("--site", required=True)
    p.add_argument("--format", default="html")
    p.add_argument("--reuse-sky", action="store_true",
                   help="Reuse existing sky data when refreshing HTML for a reviewed edition.")
    p.add_argument("--config-dir", default="config")
    p.add_argument("--database-url", help="Read and save PDF pointing data in PostgreSQL")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("field-guides", help="Generate pointing data and rebuild field PDFs only")
    p.add_argument("--year", type=int, required=True)
    p.add_argument("--sites", default="all", help="'all' or comma-separated site IDs")
    p.add_argument("--config-dir", default="config")
    p.add_argument("--database-url", help="Use a configured PostgreSQL URL instead of the local service")
    p.set_defaults(func=cmd_field_guides)

    p = sub.add_parser("validate")
    p.add_argument("--config-dir", default="config")
    p.add_argument("--year", type=int, required=True)
    p.add_argument("--site", required=True)
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser(
        "annual-release",
        help="Regenerate, validate, render, and hash a local annual edition",
    )
    p.add_argument("--year", type=int, required=True)
    p.add_argument("--sites", default="all", help="'all' or comma-separated configured site IDs")
    p.add_argument("--config-dir", default="config")
    p.add_argument("--sections", default="all")
    p.add_argument("--force", action="store_true")
    p.add_argument("--database-url", help="Read and save field-guide pointings in PostgreSQL")
    p.set_defaults(func=cmd_annual_release)

    p = sub.add_parser(
        "release",
        help="Package previously generated and validated artifacts for GitHub Pages",
    )
    p.add_argument("--years", required=True, help="Comma-separated publication years")
    p.add_argument("--sites", default="all", help="'all' or comma-separated site IDs")
    p.add_argument("--dest", default="site")
    p.add_argument("--config-dir", default="config")
    p.add_argument("--base-url", default="https://chipsncode.com/nabhastala")
    p.add_argument("--retain", help="Keep other editions from a validated static release")
    p.set_defaults(func=cmd_release)

    p = sub.add_parser("release-check", help="Validate a committed static release tree")
    p.add_argument("--dest", default="site")
    p.set_defaults(func=cmd_release_check)

    p = sub.add_parser("db-init")
    p.add_argument("--database-url", default=None)
    p.set_defaults(func=cmd_db_init)

    p = sub.add_parser("db-check")
    p.add_argument("--database-url", default=None)
    p.set_defaults(func=cmd_db_check)

    p = sub.add_parser("edition", help="Build and stage a reviewed annual edition")
    p.add_argument("--year", type=int, required=True)
    p.add_argument("--data-dir", type=Path, help="Local config, cache, logs and review output")
    p.add_argument("--force", action="store_true", help="Recompute every scientific section")
    p.add_argument("--retain", type=Path, help="Seed the review site from an existing static release")
    p.set_defaults(func=local_edition.build)

    p = sub.add_parser("view", help="Open a local almanac window")
    p.add_argument("--data-dir", type=Path, help="Local directory used by edition")
    p.add_argument("--root", type=Path, help="Serve an existing checked static release")
    p.add_argument("--year", type=int, default=None)
    p.add_argument("--site", default="se_qld")
    p.add_argument("--2027", dest="year", action="store_const", const=2027)
    p.set_defaults(func=local_edition.view)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


def _write_csv(path: Path, rows: list[dict], fields: tuple[str, ...] = ()) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows and not fields:
        path.write_text("", encoding="utf-8")
        return
    fieldnames = fields or list(rows[0].keys())
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _read_csv(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")


def _resolve_requested_sections(raw: str) -> set[str]:
    s = (raw or "all").strip().lower()
    if s == "all":
        return set(SECTION_ORDER)
    requested = {x.strip() for x in s.split(",") if x.strip()}
    expanded_aliases: set[str] = set()
    for item in requested:
        if item in SECTION_ALIASES:
            expanded_aliases.update(SECTION_ALIASES[item])
        else:
            expanded_aliases.add(item)
    requested = expanded_aliases
    unknown = requested.difference(set(SECTION_ORDER))
    if unknown:
        raise SystemExit(f"Unknown sections: {','.join(sorted(unknown))}")
    expanded = set()
    stack = list(requested)
    while stack:
        cur = stack.pop()
        if cur in expanded:
            continue
        expanded.add(cur)
        stack.extend(SECTION_DEPS.get(cur, set()))
    return expanded


def _parse_explicit_sections(raw: str) -> set[str]:
    s = (raw or "all").strip().lower()
    if s == "all":
        return set(SECTION_ORDER)
    requested = {x.strip() for x in s.split(",") if x.strip()}
    expanded_aliases: set[str] = set()
    for item in requested:
        if item in SECTION_ALIASES:
            expanded_aliases.update(SECTION_ALIASES[item])
        else:
            expanded_aliases.add(item)
    unknown = expanded_aliases.difference(set(SECTION_ORDER))
    if unknown:
        raise SystemExit(f"Unknown sections: {','.join(sorted(unknown))}")
    return expanded_aliases


if __name__ == "__main__":
    raise SystemExit(main())
