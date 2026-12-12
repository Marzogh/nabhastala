from __future__ import annotations

import calendar
import csv
import gzip
import json
import math
import posixpath
import re
import shutil
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from zoneinfo import ZoneInfo

from jinja2 import Environment, PackageLoader, StrictUndefined, select_autoescape

from paa.compute.ephemeris import write_compact_sky_events
from paa.config import load_sites
from paa.edition_catalog import write_catalog
from paa.paths import field_pdf_filename, public_site_slug, resolve_site_year_dir, site_year_dir
from paa.render.almanac_views import (
    build_annual_overview,
    build_month_guide,
    build_observing_instruments,
)
from paa.render.editorial_data import (
    annual_measures,
    data_catalogue,
    month_nights,
    opposition_dates,
    planet_matrix,
)
from paa.render.galactic_centre_planner import planner_available, prepare_planner_data
from paa.render.sky_charts import (
    generate_interactive_sky_data,
    generate_monthly_sky_charts,
    generate_placeholder_sky_charts,
)
from paa.render.today_data import write_night_summaries
from paa.render.view_models import (
    format_display_value,
    format_duration_minutes,
    format_local_date,
    format_local_time,
    humanize_label,
    rating_tone,
)

SECTIONS = [
    ("daily_ephemeris.csv.gz", "Rise, transit and set events"),
    ("sun_twilight.csv", "Sun and twilight"),
    ("moon_phase.csv", "Moon phase and illumination"),
    ("moonrise_moonset.csv", "Moonrise and moonset"),
    ("solar_dark_windows.csv", "Darkness intervals"),
    ("galactic_centre_events.csv", "Galactic Centre events and crossings"),
    ("galactic_centre_samples.csv.gz", "Galactic Centre minute samples"),
    ("moon_dark_windows.csv", "Low-Moon dark periods"),
    ("milky_way_windows.csv", "Milky Way core visibility"),
    ("milky_way_monthly_summary.csv", "Milky Way monthly summary"),
    ("planet_visibility_daily.csv", "Daily planet visibility"),
    ("planet_visibility_monthly_summary.csv", "Monthly planet visibility"),
    ("jupiter_moons.csv", "Jupiter moon offsets"),
    ("saturn_moons.csv", "Saturn moon offsets"),
    ("minor_planets.csv", "Minor planet opportunities"),
    ("comets.csv", "Comet opportunities"),
    ("lunar_occultations.csv", "Lunar occultations"),
    ("astronomical_phenomena.csv", "Eclipses and planetary phenomena"),
    ("meteor_showers.csv", "Meteor showers"),
]

CHARTS = [
    ("charts/milky_way_windows.png", "Milky Way visibility through the year"),
    ("charts/jupiter_moons/strip_chart.png", "Jupiter moon relative offsets"),
    ("charts/saturn_moons/strip_chart.png", "Saturn moon relative offsets"),
]

SITE_NAMES = {
    "se_qld": "South East Queensland, Australia",
    "southern_tasmania": "Southern Tasmania, Australia",
    "malabar_coast": "Malabar Coast, India",
}

SITE_CATALOG = (
    {
        "id": "se_qld",
        "slug": public_site_slug("se_qld"),
        "name": SITE_NAMES["se_qld"],
        "timezone": "Australia/Brisbane",
        "latitude": -27.5,
        "longitude": 153.0,
        "elevation": 50,
        "horizon": "27.5° S · 153.0° E",
    },
    {
        "id": "southern_tasmania",
        "slug": public_site_slug("southern_tasmania"),
        "name": SITE_NAMES["southern_tasmania"],
        "timezone": "Australia/Hobart",
        "latitude": -42.75,
        "longitude": 146.98,
        "elevation": 120,
        "horizon": "42.75° S · 146.98° E",
    },
    {
        "id": "malabar_coast",
        "slug": public_site_slug("malabar_coast"),
        "name": SITE_NAMES["malabar_coast"],
        "timezone": "Asia/Kolkata",
        "latitude": 11.2588,
        "longitude": 75.7804,
        "elevation": 5,
        "horizon": "11.26° N · 75.78° E",
    },
)

DATASET_DESCRIPTIONS = {
    "daily_ephemeris.csv.gz": (
        "Sun, Moon, planet and bright-star rise, upper-transit and set events."
    ),
    "sun_twilight.csv": "Civil, nautical and astronomical twilight, including the following dawn.",
    "solar_dark_windows.csv": "Darkness intervals at the edition’s configured solar altitude.",
    "galactic_centre_events.csv": "Refined crossings, transits and extrema for this location.",
    "galactic_centre_samples.csv.gz": "One-minute Sun, Moon and Galactic Centre circumstances.",
    "moon_phase.csv": "Daily lunar phase index and illuminated fraction.",
    "moonrise_moonset.csv": "Local Moon rise and set times.",
    "moon_dark_windows.csv": "Darkness intervals that satisfy the edition’s lunar observing policy.",
    "milky_way_windows.csv": "Computed Milky Way core observing windows.",
    "milky_way_monthly_summary.csv": "Monthly Milky Way opportunity totals and maxima.",
    "planet_visibility_daily.csv": "Daily planet visibility calculations.",
    "planet_visibility_monthly_summary.csv": "Best monthly dates and ratings by planet.",
    "jupiter_moons.csv": "Jupiter satellite positions at sampled times.",
    "saturn_moons.csv": "Saturn satellite positions at sampled times.",
    "minor_planets.csv": "Ranked minor-planet opportunities.",
    "comets.csv": "Comet calculations, including unavailable query results.",
    "lunar_occultations.csv": "Site-specific disappearance and reappearance predictions.",
    "astronomical_phenomena.csv": "Eclipses, elongations, oppositions and stationary dates.",
    "meteor_showers.csv": "Meteor shower peaks and local observing conditions.",
    "conjunctions.csv": "Computed close approaches and conjunction circumstances.",
}

DATASET_GROUPS = {
    "daily_ephemeris.csv.gz": "night-planning",
    "sun_twilight.csv": "night-planning",
    "moon_phase.csv": "night-planning",
    "moonrise_moonset.csv": "night-planning",
    "moon_dark_windows.csv": "night-planning",
    "solar_dark_windows.csv": "night-planning",
    "galactic_centre_events.csv": "galactic-centre",
    "galactic_centre_samples.csv.gz": "galactic-centre",
    "milky_way_windows.csv": "galactic-centre",
    "milky_way_monthly_summary.csv": "galactic-centre",
    "planet_visibility_daily.csv": "planets-and-satellites",
    "planet_visibility_monthly_summary.csv": "planets-and-satellites",
    "jupiter_moons.csv": "planets-and-satellites",
    "saturn_moons.csv": "planets-and-satellites",
    "minor_planets.csv": "events-and-targets",
    "comets.csv": "events-and-targets",
    "lunar_occultations.csv": "events-and-targets",
    "astronomical_phenomena.csv": "events-and-targets",
    "meteor_showers.csv": "events-and-targets",
    "conjunctions.csv": "events-and-targets",
}

@dataclass(frozen=True)
class TableView:
    title: str
    section_id: str
    headers: list[str]
    rows: list[list[str]]
    total_rows: int
    truncated: bool


def _read_csv(path: Path) -> tuple[list[str], list[list[str]]]:
    if not path.exists():
        return [], []
    with path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    if not rows:
        return [], []
    return rows[0], rows[1:]


def _month_filter(headers: list[str], rows: list[list[str]], month: int) -> list[list[str]]:
    if not headers:
        return []
    index = None
    for candidate in ("date", "month", "peak_date_local", "best_date", "datetime_local"):
        if candidate in headers:
            index = headers.index(candidate)
            break
    if index is None:
        return rows
    return [
        row
        for row in rows
        if index < len(row)
        and len(row[index]) >= 7
        and row[index][5:7].isdigit()
        and int(row[index][5:7]) == month
    ]


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _table_view(
    title: str,
    headers: list[str],
    rows: list[list[str]],
    max_rows: int | None = None,
) -> TableView:
    selected = rows if max_rows is None else rows[:max_rows]
    display_rows = [
        [
            format_display_value(headers[index], value) if index < len(headers) else str(value)
            for index, value in enumerate(row)
        ]
        for row in selected
    ]
    return TableView(
        title=title,
        section_id=_slug(title),
        headers=[humanize_label(header) for header in headers],
        rows=display_rows,
        total_rows=len(rows),
        truncated=len(selected) < len(rows),
    )


def _environment() -> Environment:
    environment = Environment(
        loader=PackageLoader("paa.render", "templates"),
        autoescape=select_autoescape(("html", "xml")),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    environment.globals["rating_tone"] = rating_tone
    environment.globals["format_local_date"] = format_local_date
    environment.globals["format_local_time"] = format_local_time
    environment.globals["format_duration_minutes"] = format_duration_minutes
    return environment


def _copy_static_assets(year_dir: Path, *, shared_sky_root: Path | None = None) -> None:
    static = resources.files("paa.render").joinpath("static")
    with resources.as_file(static) as static_path:
        common_only = (
            "usage.js", "planetary", "gc-*.js", "gc-planner.css",
            "entry.css", "almanac-editorial.*", "homepage.js", "today*.js", "today.css", "tools",
        ) if shared_sky_root else ()
        shutil.copytree(
            static_path, year_dir / "assets", dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("sky", "sky.js", "covers", *common_only),
        )
        if shared_sky_root is not None:
            shutil.copytree(static_path / "sky", shared_sky_root, dirs_exist_ok=True)
            shutil.copytree(static_path / "planetary", shared_sky_root.parent / "planetary",
                            dirs_exist_ok=True)
            (year_dir / "assets" / "sky.js").unlink(missing_ok=True)


def _copy_data_files(source_data_dir: Path, target_data_dir: Path) -> None:
    target_data_dir.mkdir(parents=True, exist_ok=True)
    if source_data_dir == target_data_dir:
        return
    for pattern in ("*.csv", "*.csv.gz", "*.json", "*.json.gz"):
        for source in source_data_dir.glob(pattern):
            shutil.copy2(source, target_data_dir / source.name)


def _identity_context() -> dict[str, str]:
    return {
        "identity_devanagari": "नभस्तल",
        "identity_english": "Nabhastala",
        "motto_sanskrit": "त्रिषु दिगन्तेष्वेकं नभः",
        "motto_transliteration": "Triṣu diganteṣv ekaṃ nabhaḥ",
        "motto_english": "One sky at three horizons.",
    }


def _entry_sites(config_dir: Path) -> tuple[dict, ...]:
    path = config_dir / "sites.yaml"
    configured = {site.id: site for site in load_sites(path)} if path.is_file() else {}
    result = []
    for item in SITE_CATALOG:
        site = configured.get(item["id"])
        if site is not None:
            item = {
                **item, "timezone": site.timezone,
                "latitude": site.latitude_deg, "longitude": site.longitude_deg,
            }
        short_name, _, country = item["name"].rpartition(", ")
        result.append({**item, "short_name": short_name, "country": country})
    return tuple(result)


def render_regional_entries(
    root: Path, *, public: bool = False, config_dir: Path = Path("config"),
) -> tuple[list[dict], list[Path]]:
    """Create the location chooser and stable regional pages from available editions."""
    sites = _entry_sites(config_dir)
    zones = {x["id"]: ZoneInfo(x["timezone"]) for x in sites}
    # The edition data is already validated. Read it once and create small monthly
    # summary shards even for editions retained from a previous release.
    for site in sites:
        region = root / "sites" / site["slug"] if public else root / site["id"]
        annual_name = "index.html" if public else "almanac.html"
        for annual in region.glob(f"[0-9][0-9][0-9][0-9]/{annual_name}"):
            write_night_summaries(annual.parent, zones[site["id"]])
    editions = write_catalog(root, sites, public=public)
    paths = []
    locations = []
    environment = _environment()
    common = {**_identity_context(), "page_class": "nabhastala-entry", "main_class": "shell"}
    for site in sites:
        rows = sorted((x for x in editions if x["site"] == site["id"]),
                      key=lambda x: x["year"], reverse=True)
        region = {**site, "years": [{"year": row["year"], "href": row["annual"].removesuffix("index.html") if public else row["annual"]} for row in rows]}
        locations.append(region)
        if not rows:
            continue
        route = Path(rows[0]["today"])
        region["today"] = route.parent.as_posix() + "/"
        prefix = posixpath.relpath(".", route.parent.as_posix()) + "/"

        def href(path, prefix=prefix):
            return prefix + path if path else None

        selected = rows[0]
        sky = next((row["sky"]["url"] for row in rows if "sky" in row), None)
        today = root / route
        today.write_text(environment.get_template("regional_today.html").render(
            **{**common, "page_class": "nabhastala-entry nabhastala-today"},
            document_title=f"{site['short_name']} Today | Nabhastala",
            page_description=f"Today’s observing conditions and night sky for {site['short_name']}.",
            asset_prefix=prefix + "assets/", identity_href=prefix + "index.html", root_prefix=prefix,
            site_name=None, year=None, planner_sources=True,
            region=site, edition=site, editions=rows,
            sky_href=href(sky) + "?now=1" if sky else None,
            annual_href=href(selected["annual"]), data_href=href(selected.get("data")),
            gc_href=href(selected.get("galacticCentre")),
            planetary_href=href(selected.get("planetary")), months=selected["months"],
            month_names=tuple(calendar.month_abbr),
            nav_items=(
                {"href": "#today", "label": "Today", "current": True},
                *(({"href": href(sky) + "?now=1", "label": "Sky", "current": False, "view": "regional-sky"},)
                  if sky else ()),
                {"href": "#tools", "label": "Planners", "current": False},
                {"href": "#edition", "label": "Almanac", "current": False},
                {"href": "https://chipsncode.com/", "label": "Chips’nCode", "current": False},
            ),
        ), encoding="utf-8")
        paths.append(today)
    landing = root / "index.html"
    landing.write_text(environment.get_template("landing.html").render(
        **common, document_title="Nabhastala astronomy almanacs",
        page_description=(
            "Astronomy almanacs for South East Queensland, Southern Tasmania and the Malabar Coast."
        ),
        asset_prefix="assets/", identity_href="index.html", site_name=None, year=None,
        nav_items=(
            {"href": "#horizons", "label": "Locations", "current": False},
            {"href": "#tools", "label": "Observing tools", "current": False},
            {"href": "https://chipsncode.com/", "label": "Chips’nCode", "current": False},
        ),
        editions=locations,
    ), encoding="utf-8")
    return editions, [landing, *paths]


def render_landing_html(output_dir: Path) -> Path:
    """Render the development landing page and its available regional entries."""
    output_dir.mkdir(parents=True, exist_ok=True)
    _copy_static_assets(output_dir)
    _, pages = render_regional_entries(output_dir)
    return pages[0]


def _editorial_context(site: dict, *, page: str, nested: bool) -> dict:
    return {
        "region": {**site, "short_name": site["name"].rsplit(", ", 1)[0]},
        "site_timezone": site["timezone"],
        "page_class": f"nabhastala-entry almanac-editorial almanac-{page}",
        "main_class": "shell",
        "planner_sources": True,
        "shared_assets": "../../../assets/" if nested else "../../assets/",
    }


def _almanac_tools(prefix: str, sky: str, *, gc: bool, planets: bool) -> list[dict]:
    rows = [
        ("sky-chart", "Monthly reference sky" if prefix else "Interactive sky chart",
         sky, "Explore the sky at a chosen date and time."),
        ("galactic-centre", "Galactic Centre planner",
         prefix + "galactic-centre/index.html" if gc else None, "Inspect Milky Way observing windows."),
        ("planetary-observing", "Planetary observing",
         prefix + "planetary-observing/index.html" if planets else None, "Explore visibility and satellite systems."),
        ("data-library", "Data library", prefix + "data/index.html", "Published astronomical datasets."),
    ]
    return [{"art": art, "title": title, "href": href, "description": description}
            for art, title, href, description in rows if href]


def render_field_edition_viewers(
    year_dir: Path,
    site_record: dict,
    year: int,
    pdf_dir: Path,
    *,
    annual_href: str = "../almanac.html",
) -> tuple[str | None, str | None, str | None]:
    """Write a branded page for each available Field edition PDF."""
    template = _environment().get_template("field_viewer.html")
    viewer_dir = year_dir / "field-editions"
    links: list[str | None] = []
    variants = (
        ("Polar atlas cover", {}),
        ("Photographic cover", {"photographic": True}),
        ("Red light edition", {"red_light": True}),
    )
    for cover, options in variants:
        pdf = pdf_dir / field_pdf_filename(year, site_record["id"], **options)
        viewer = viewer_dir / pdf.with_suffix(".html").name
        if not pdf.is_file():
            viewer.unlink(missing_ok=True)
            links.append(None)
            continue
        viewer_dir.mkdir(parents=True, exist_ok=True)
        viewer.write_text(
            template.render(
                annual_href=annual_href,
                cover=cover,
                red_light=options.get("red_light", False),
                pdf_href=posixpath.relpath(pdf, viewer_dir),
                site_name=site_record["name"],
                year=year,
            ),
            encoding="utf-8",
        )
        links.append(viewer.relative_to(year_dir).as_posix())
    return links[0], links[1], links[2]


def _render_data_library(
    *, year_dir: Path, site_record: dict, year: int, field_viewer_href: str | None,
    photo_viewer_href: str | None, red_viewer_href: str | None,
) -> Path:
    data_dir = year_dir / "data"
    site_id, site_name = site_record["id"], site_record["name"]
    groups = data_catalogue(data_dir, year, dict(SECTIONS), DATASET_DESCRIPTIONS, DATASET_GROUPS)
    page = (
        _environment()
        .get_template("data_library.html")
        .render(
            **_identity_context(),
            document_title=f"Data and downloads: {site_name}, {year}",
            **_editorial_context(site_record, page="library", nested=True),
            page_title="Data library",
            page_kicker=f"{year} edition",
            field_viewer_href="../" + field_viewer_href if field_viewer_href else None,
            photo_viewer_href="../" + photo_viewer_href if photo_viewer_href else None,
            red_viewer_href="../" + red_viewer_href if red_viewer_href else None,
            dataset_count=sum(len(group["datasets"]) for group in groups),
            edition_view="data",
            page_description=f"CSV astronomy data for {site_name}, {year}.",
            site_id=site_id,
            site_name=site_name,
            hero_slug=public_site_slug(site_id),
            year=year,
            groups=groups,
            asset_prefix="../assets/",
            identity_href="../../../index.html",
            today_href="../../index.html",
            annual_href="../almanac.html",
            nav_items=(
                {"href": "../almanac.html", "label": "Annual", "view": "annual", "current": False},
                {"href": "../almanac.html#months", "label": "Months", "view": "months", "current": False},
                {"href": "../sky/index.html", "label": "Sky", "view": "sky", "current": False},
                {"href": "index.html", "label": "Data", "view": "data", "current": True},
                *(({"href": "../galactic-centre/index.html", "label": "Galactic Centre", "view": "galacticCentre", "current": False},)
                  if (year_dir / "galactic-centre/index.html").is_file() else ()),
                *_planetary_nav(year_dir, "../"),
                {"href": "https://chipsncode.com/", "label": "Chips’nCode", "current": False},
            ),
        )
    )
    output = data_dir / "index.html"
    output.write_text(page, encoding="utf-8")
    return output


def _render_sky_tool(
    *, year_dir: Path, site_record: dict[str, object], year: int
) -> Path:
    sky_dir = year_dir / "sky"
    sky_dir.mkdir(parents=True, exist_ok=True)
    site_id = str(site_record["id"])
    site_name = str(site_record["name"])
    page = (
        _environment()
        .get_template("sky.html")
        .render(
            **_identity_context(),
            document_title=f"Night sky chart: {site_name}, {year}",
            page_title="Night sky chart",
            page_description=f"Interactive sky chart for {site_name}, {year}.",
            site_id=site_id,
            site_name=site_name,
            hero_slug=public_site_slug(site_id),
            site_timezone=site_record["timezone"],
            chart_sites=SITE_CATALOG,
            sky_sources=True,
            year=year,
            month_links=tuple(
                {
                    "label": calendar.month_name[month],
                    "href": f"../charts/sky/month-{month:02d}.svg",
                }
                for month in range(1, 13)
            ),
            asset_prefix="../../../assets/",
            identity_href="../../../index.html",
            today_href="../../index.html",
            annual_href="../almanac.html",
            nav_items=(
                {"href": "../almanac.html", "label": "Annual", "view": "annual", "current": False},
                {"href": "../almanac.html#months", "label": "Months", "view": "months", "current": False},
                {"href": "index.html", "label": "Sky", "view": "sky", "current": True},
                {"href": "../data/index.html", "label": "Data", "view": "data", "current": False},
                *(({"href": "../galactic-centre/index.html", "label": "Galactic Centre", "view": "galacticCentre", "current": False},)
                  if (year_dir / "galactic-centre/index.html").is_file() else ()),
                *_planetary_nav(year_dir, "../"),
                {
                    "href": "https://chipsncode.com/",
                    "label": "Chips’nCode",
                    "current": False,
                },
            ),
        )
    )
    output = sky_dir / "index.html"
    output.write_text(page, encoding="utf-8")
    return output


def planetary_available(data: Path, site: str, year: int, zone: str) -> bool:
    """Only offer the planner for editions with the complete published data set."""
    try:
        with gzip.open(data / "planetary-nights-index.json.gz", "rt", encoding="utf-8") as stream:
            index = json.load(stream)
        satellites = json.loads((data / "satellite-systems.json").read_text(encoding="utf-8"))
        for metadata in (index, satellites):
            if (metadata["schema"], metadata["site"], metadata["year"], metadata["timezone"]) != (
                1, site, year, zone
            ):
                return False
        required = {"jupiter-grs.json.gz", "satellite-events.json.gz"}
        for prefix, months in (
            ("planetary-nights", index["months"]),
            ("satellite-jupiter", satellites["systems"]["jupiter"]["months"]),
            ("satellite-saturn", satellites["systems"]["saturn"]["months"]),
        ):
            filenames = {f"{prefix}-{month:02d}.json.gz" for month in range(1, 13)}
            if set(months) != filenames:
                return False
            required.update(filenames)
        return all((data / name).is_file() for name in required)
    except (OSError, ValueError, KeyError, TypeError, EOFError):
        return False


def _planetary_nav(year_dir: Path, prefix: str) -> tuple[dict[str, object], ...]:
    if not (year_dir / "planetary-observing/index.html").is_file():
        return ()
    return ({"href": prefix + "planetary-observing/index.html", "label": "Planets",
             "view": "planetary", "current": False},)


def _render_planetary(year_dir: Path, site: dict[str, object], year: int) -> None:
    directory = year_dir / "planetary-observing"
    directory.mkdir(parents=True, exist_ok=True)
    print(f"[render] {site['id']} {year}: planetary observing planner", flush=True)
    page = _environment().get_template("planetary_observing.html").render(
        **_identity_context(),
        document_title=f"Planetary observing: {site['name']}, {year}",
        page_description=f"Planetary observing planner for {site['name']}, {year}.",
        site_id=site["id"],
        site_name=site["name"],
        site_timezone=site["timezone"],
        year=year,
        planner_sources=True,
        asset_prefix="../../../assets/",
        identity_href="../../../index.html",
        today_href="../../index.html",
        nav_items=(
            {"href": "../almanac.html", "label": "Annual", "view": "annual", "current": False},
            {"href": "../almanac.html#months", "label": "Months", "view": "months", "current": False},
            {"href": "../sky/index.html", "label": "Sky", "view": "sky", "current": False},
            {"href": "../data/index.html", "label": "Data", "view": "data", "current": False},
            *(({"href": "../galactic-centre/index.html", "label": "Galactic Centre", "view": "galacticCentre", "current": False},)
              if (year_dir / "galactic-centre/index.html").is_file() else ()),
            {"href": "index.html", "label": "Planets", "view": "planetary", "current": True},
            {"href": "https://chipsncode.com/", "label": "Chips’nCode", "current": False},
        ),
    )
    (directory / "index.html").write_text(page, encoding="utf-8")


def _render_galactic_centre(
    year_dir: Path, site_record: dict[str, object], year: int, *, has_planets: bool = False
) -> None:
    destination = year_dir / "galactic-centre"
    print(f"[render] {site_record['id']} {year}: Galactic Centre planner", flush=True)
    prepare_planner_data(year_dir / "data", destination, year, str(site_record["timezone"]))
    page = _environment().get_template("galactic_centre.html").render(
        **_identity_context(),
        document_title=f"Galactic Centre: {site_record['name']}, {year}",
        page_description=f"Galactic Centre observing planner for {site_record['name']}, {year}.",
        site_id=site_record["id"],
        site_name=site_record["name"],
        year=year,
        planner_sources=True,
        asset_prefix="../../../assets/",
        identity_href="../../../index.html",
        today_href="../../index.html",
        nav_items=(
            {"href": "../almanac.html", "label": "Annual", "view": "annual", "current": False},
            {"href": "../almanac.html#months", "label": "Months", "view": "months", "current": False},
            {"href": "../sky/index.html", "label": "Sky", "view": "sky", "current": False},
            {"href": "../data/index.html", "label": "Data", "view": "data", "current": False},
            {"href": "index.html", "label": "Galactic Centre", "view": "galacticCentre", "current": True},
            *(({"href": "../planetary-observing/index.html", "label": "Planets",
                "view": "planetary", "current": False},) if has_planets else ()),
            {"href": "https://chipsncode.com/", "label": "Chips’nCode", "current": False},
        ),
    )
    (destination / "index.html").write_text(page, encoding="utf-8")


def _copy_charts(source_year_dir: Path, year_dir: Path) -> list[dict[str, str]]:
    charts: list[dict[str, str]] = []
    for relative, alt in CHARTS:
        source = source_year_dir / relative
        if not source.exists():
            continue
        target = year_dir / relative
        if source != target:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        charts.append({"src": relative, "alt": alt, "title": alt})
    return charts


def render_annual_html(
    year: int, site_id: str, output_dir: Path, *, reuse_sky: bool = False,
) -> Path:
    print(f"[render] {site_id} {year}: assets and data", flush=True)
    year_dir = site_year_dir(output_dir, site_id, year)
    source_year_dir = resolve_site_year_dir(output_dir, site_id, year, required="data")
    data_dir = source_year_dir / "data"
    months_dir = year_dir / "months"
    months_dir.mkdir(parents=True, exist_ok=True)
    _copy_static_assets(year_dir, shared_sky_root=output_dir / "assets" / "sky")
    _copy_data_files(data_dir, year_dir / "data")
    site_record = next(site for site in SITE_CATALOG if site["id"] == site_id)
    sky_destination = year_dir / "charts" / "sky"
    source_root = output_dir / "_sources"
    if reuse_sky:
        required = [
            sky_destination / f"month-{month:02d}.svg" for month in range(1, 13)
        ] + [
            year_dir / "assets" / "data" / "sky-data.json",
            output_dir / "assets" / "sky" / f"orientation-{year}.json",
        ]
        if missing := [str(path) for path in required if not path.is_file()]:
            raise ValueError("Cannot reuse missing sky data: " + ", ".join(missing))
        print(f"[render] {site_id} {year}: reuse existing sky data", flush=True)
    elif (source_root / "occultations" / "hip_main.dat").exists():
        print(f"[render] {site_id} {year}: monthly and interactive sky charts", flush=True)
        generate_monthly_sky_charts(
            year=year,
            site_name=str(site_record["name"]),
            latitude_deg=float(site_record["latitude"]),
            longitude_deg=float(site_record["longitude"]),
            elevation_m=float(site_record["elevation"]),
            timezone_name=str(site_record["timezone"]),
            destination=sky_destination,
            source_root=source_root,
        )
        generate_interactive_sky_data(
            year=year,
            latitude_deg=float(site_record["latitude"]),
            longitude_deg=float(site_record["longitude"]),
            elevation_m=float(site_record["elevation"]),
            timezone_name=str(site_record["timezone"]),
            destination=year_dir / "assets" / "data" / "sky-data.json",
            orientation_destination=output_dir / "assets" / "sky" / f"orientation-{year}.json",
            source_root=source_root,
        )
    else:
        generate_placeholder_sky_charts(year=year, destination=sky_destination)
        sky_data = year_dir / "assets" / "data" / "sky-data.json"
        sky_data.parent.mkdir(parents=True, exist_ok=True)
        sky_data.write_text(
            json.dumps(
                {
                    "year": year,
                    "latitude": site_record["latitude"],
                    "longitude": site_record["longitude"],
                    "timezone": site_record["timezone"],
                    "stars": [],
                    "constellations": [],
                    "bodies": {},
                },
                separators=(",", ":"),
            ),
            encoding="utf-8",
        )
    ephemeris_csv = data_dir / "daily_ephemeris.csv"
    sky_events = year_dir / "assets" / "data" / "sky-events.json"
    if ephemeris_csv.is_file():
        print(f"[render] {site_id} {year}: compact object events", flush=True)
        write_compact_sky_events(
            ephemeris_csv,
            sky_events,
            year,
            str(site_record["timezone"]),
        )
    else:
        sky_events.parent.mkdir(parents=True, exist_ok=True)
        sky_events.write_text(
            json.dumps(
                {
                    "year": year,
                    "timezone": site_record["timezone"],
                    "event_types": {},
                    "objects": {},
                },
                separators=(",", ":"),
            ),
            encoding="utf-8",
        )

    month_links = [
        {
            "number": month,
            "label": calendar.month_abbr[month],
            "href": f"months/{month:02d}.html",
        }
        for month in range(1, 13)
    ]
    common = {
        "year": year,
        "has_planner": planner_available(year_dir / "data"),
        "site_id": site_id,
        "site_name": SITE_NAMES.get(site_id, humanize_label(site_id)),
        "hero_slug": public_site_slug(site_id),
        "site_timezone": next(
            (site["timezone"] for site in SITE_CATALOG if site["id"] == site_id), "UTC"
        ),
        "site_latitude": site_record["latitude"],
        "site_longitude": site_record["longitude"],
        **_identity_context(),
    }
    environment = _environment()
    has_planets = planetary_available(year_dir / "data", site_id, year, str(site_record["timezone"]))
    if common["has_planner"]:
        _render_galactic_centre(year_dir, site_record, year, has_planets=has_planets)
    elif (year_dir / "galactic-centre").exists():
        shutil.rmtree(year_dir / "galactic-centre")

    if has_planets:
        _render_planetary(year_dir, site_record, year)
    elif (year_dir / "planetary-observing").exists():
        shutil.rmtree(year_dir / "planetary-observing")

    overview = build_annual_overview(year, site_id, data_dir)
    oppositions = opposition_dates(data_dir, year)
    opposition_by_month = {
        month.month: (planet, stamp)
        for month in overview.months if month.lead_category == "Planet opposition"
        for planet, stamp in oppositions.items() if month.verdict.startswith(f"{planet} reaches opposition")
    }
    field_viewer_href, photo_viewer_href, red_viewer_href = render_field_edition_viewers(
        year_dir, site_record, year, output_dir / "pdf"
    )
    for month in range(1, 13):
        if month in {1, 4, 7, 10}:
            print(f"[render] {site_id} {year}: month {month}/12", flush=True)
        guide = build_month_guide(year, month, site_id, data_dir)
        stamp = f"{year}-{month:02d}"
        reference = f"../sky/index.html?date={stamp}-15&time=22:00"
        monthly_context = _editorial_context(site_record, page="month", nested=True)
        monthly_context.pop("site_timezone")
        page = environment.get_template("monthly.html").render(
            **common,
            document_title=f"{calendar.month_name[month]} {year} — Nabhastala",
            **monthly_context,
            page_title=f"{calendar.month_name[month]} {year}",
            page_kicker="Monthly observing guide",
            edition_view="months",
            has_planets=has_planets,
            reference_sky=reference,
            first_night=f"{stamp}-01",
            tools=_almanac_tools("../", reference, gc=common["has_planner"], planets=has_planets),
            nights=month_nights(guide, data_dir),
            weekdays=tuple(calendar.day_abbr),
            leading_days=calendar.monthrange(year, month)[0],
            all_month_names=tuple(calendar.month_name),
            window_available=(data_dir / "moon_dark_windows.csv").is_file(),
            core_available=(data_dir / "milky_way_windows.csv").is_file(),
            page_description=(
                f"Astronomy data and observing times for {common['site_name']}, "
                f"{calendar.month_name[month]} {year}."
            ),
            guide=guide,
            opposition=opposition_by_month.get(month),
            month_links=[{**item, "href": f"{item['number']:02d}.html"} for item in month_links],
            active_month=month,
            annual_href="../almanac.html",
            asset_prefix="../assets/",
            identity_href="../../../index.html",
            today_href="../../index.html",
            nav_items=(
                {"href": "../almanac.html", "label": "Annual", "view": "annual", "current": False},
                {"href": f"{month:02d}.html", "label": "Months", "view": "months", "current": True},
                {"href": "../sky/index.html", "label": "Sky", "view": "sky", "current": False},
                {"href": "../data/index.html", "label": "Data", "view": "data", "current": False},
                *(({"href": "../galactic-centre/index.html", "label": "Galactic Centre", "view": "galacticCentre", "current": False},)
                  if common["has_planner"] else ()),
                *_planetary_nav(year_dir, "../"),
                {
                    "href": "https://chipsncode.com/",
                    "label": "Chips’nCode",
                    "current": False,
                },
            ),
        )
        (months_dir / f"{month:02d}.html").write_text(page, encoding="utf-8")

    _copy_charts(source_year_dir, year_dir)
    instruments = build_observing_instruments(year, data_dir)
    moon_asset_dir = year_dir / "assets" / "data"
    moon_asset_dir.mkdir(parents=True, exist_ok=True)
    for system in instruments["moon_systems"]:
        filename = f"{str(system['system']).lower()}-moons.json"
        (moon_asset_dir / filename).write_text(
            json.dumps(system["nights"], ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
    measures = annual_measures(data_dir, year)
    max_hours = max((value / 60 for row in measures for value in row["means"]
                     if value is not None), default=0)
    upper = max(12, math.ceil(max_hours / 3) * 3)
    annual_context = _editorial_context(site_record, page="annual", nested=False)
    annual_context.pop("site_timezone")
    annual = environment.get_template("annual.html").render(
        **common,
        document_title=f"Nabhastala: {year} field almanac",
        **annual_context,
        page_title=str(year),
        page_kicker="Field almanac",
        page_description=f"{year} astronomy data and observing times for {common['site_name']}.",
        field_viewer_href=field_viewer_href,
        photo_viewer_href=photo_viewer_href,
        red_viewer_href=red_viewer_href,
        overview=overview,
        measures=measures,
        duration_ticks=tuple(range(0, upper + 1, 3)),
        matrix=planet_matrix(data_dir, year),
        has_planets=has_planets,
        tools=_almanac_tools("", "sky/index.html?now=1", gc=common["has_planner"], planets=has_planets),
        month_links=month_links,
        active_month=None,
        annual_href="almanac.html",
        asset_prefix="assets/",
        identity_href="../../index.html",
        today_href="../index.html",
        nav_items=(
            {"href": "almanac.html", "label": "Annual", "view": "annual", "current": True},
            {"href": "#months", "label": "Months", "view": "months", "current": False},
            {"href": "sky/index.html", "label": "Sky", "view": "sky", "current": False},
            {"href": "data/index.html", "label": "Data", "view": "data", "current": False},
            *(({"href": "galactic-centre/index.html", "label": "Galactic Centre", "view": "galacticCentre", "current": False},)
              if common["has_planner"] else ()),
            *_planetary_nav(year_dir, ""),
            {"href": "https://chipsncode.com/", "label": "Chips’nCode", "current": False},
        ),
    )
    output = year_dir / "almanac.html"
    output.write_text(annual, encoding="utf-8")
    _render_sky_tool(year_dir=year_dir, site_record=site_record, year=year)
    write_night_summaries(year_dir, ZoneInfo(str(site_record["timezone"])))
    _render_data_library(
        year_dir=year_dir, site_record=site_record, year=year, field_viewer_href=field_viewer_href,
        photo_viewer_href=photo_viewer_href,
        red_viewer_href=red_viewer_href,
    )
    render_landing_html(output_dir)
    print(f"[render] {site_id} {year}: complete", flush=True)
    return output


def render_milestone1_html(year: int, site_id: str, output_dir: Path) -> Path:
    return render_annual_html(year=year, site_id=site_id, output_dir=output_dir)
