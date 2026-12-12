"""Content-based annual edition provenance."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from paa.compute import ephemeris, galactic_centre
from paa.config import get_site, load_sites
from paa.paths import resolve_occult_cache_dir, site_year_dir

SECTION_ORDER = [
    "ephemeris",
    "galactic_centre",
    "sun_moon",
    "milky_way",
    "planets",
    "planetary_nights",
    "moons",
    "satellite_systems",
    "jupiter_grs",
    "minor_planets",
    "comets",
    "occultations",
    "phenomena",
    "meteors",
    "conjunctions",
    "ui_notes_context",
    "ui_notes_tonight",
    "ui_notes_milky_way",
    "ui_notes_events",
    "ui_notes_validation",
    "ui_notes_recommendations",
    "ui_notes_bundle",
]

SECTION_DEPS = {
    "ephemeris": set(),
    "galactic_centre": set(),
    "sun_moon": {"ephemeris", "galactic_centre"},
    "milky_way": {"sun_moon", "galactic_centre"},
    "planets": {"ephemeris"},
    "planetary_nights": set(),
    "moons": {"planets"},
    "satellite_systems": set(),
    "jupiter_grs": {"satellite_systems", "planetary_nights"},
    "minor_planets": set(),
    "comets": set(),
    "occultations": set(),
    "phenomena": set(),
    "meteors": set(),
    "conjunctions": set(),
    "ui_notes_context": {"sun_moon"},
    "ui_notes_tonight": {"sun_moon"},
    "ui_notes_milky_way": {"milky_way"},
    "ui_notes_events": {
        "sun_moon",
        "milky_way",
        "planets",
        "minor_planets",
        "comets",
        "occultations",
        "phenomena",
        "meteors",
        "conjunctions",
    },
    "ui_notes_validation": {"sun_moon", "milky_way", "planets", "moons", "occultations"},
    "ui_notes_recommendations": {"sun_moon", "occultations"},
    "ui_notes_bundle": {
        "ui_notes_context",
        "ui_notes_tonight",
        "ui_notes_milky_way",
        "ui_notes_events",
        "ui_notes_validation",
        "ui_notes_recommendations",
    },
}

SECTION_OUTPUTS = {
    "ephemeris": ["daily_ephemeris.csv", "daily_ephemeris.csv.gz"],
    "galactic_centre": ["galactic_centre_samples.csv.gz", "galactic_centre_events.csv"],
    "sun_moon": [
        "sun_twilight.csv",
        "moon_phase.csv",
        "moonrise_moonset.csv",
        "moon_dark_windows.csv",
        "solar_dark_windows.csv",
    ],
    "milky_way": [
        "milky_way_windows.csv",
        "milky_way_monthly_summary.csv",
        "galactic_centre_policy.json",
    ],
    "planets": ["planet_visibility_daily.csv", "planet_visibility_monthly_summary.csv"],
    "planetary_nights": [
        "planet_observing_nights.csv", "planet_observing_events.csv",
        "planet_observing_intervals.csv", "planetary-nights-index.json.gz",
        *(f"planetary-nights-{month:02d}.json.gz" for month in range(1, 13)),
    ],
    "moons": ["jupiter_moons.csv", "saturn_moons.csv"],
    "satellite_systems": [
        "satellite-systems.json", "satellite-events.json.gz", "satellite_events.csv",
        *(f"satellite-{system}-{month:02d}.json.gz"
          for system in ("jupiter", "saturn") for month in range(1, 13)),
    ],
    "jupiter_grs": ["jupiter-grs.json.gz", "jupiter_grs_events.csv", "jupiter_grs_intervals.csv"],
    "minor_planets": ["minor_planets.csv"],
    "comets": ["comets.csv"],
    "occultations": ["lunar_occultations.csv"],
    "phenomena": ["astronomical_phenomena.csv"],
    "meteors": ["meteor_showers.csv"],
    "conjunctions": ["conjunctions.csv"],
    "ui_notes_context": ["ui_notes.context.csv"],
    "ui_notes_tonight": ["ui_notes.tonight.csv"],
    "ui_notes_milky_way": ["ui_notes.milky_way.csv"],
    "ui_notes_events": ["ui_notes.events.csv"],
    "ui_notes_validation": ["ui_notes.validation.csv"],
    "ui_notes_recommendations": ["ui_notes.recommendations.csv"],
    "ui_notes_bundle": ["ui_notes.csv", "ui_notes.json"],
}

SECTION_CONFIG = {
    "ephemeris": ("ephemeris",),
    "sun_moon": ("darkness", "moon"),
    "milky_way": ("milky_way",),
    "planets": ("planets",),
    "planetary_nights": ("planets",),
    "minor_planets": ("minor_planets", "comets"),
    "comets": ("comets",),
    "occultations": ("occultations",),
    "phenomena": ("occultations",),
}
SECTION_CONFIG_FILES = {
    "moons": ("horizons_objects.yaml",),
    "satellite_systems": ("horizons_objects.yaml",),
    "jupiter_grs": ("jupiter_grs.yaml",),
    "minor_planets": ("horizons_objects.yaml",),
    "comets": ("horizons_objects.yaml",),
    "meteors": ("meteor_showers.yaml",),
}
SECTION_CODE = {
    "planetary_nights": ("planetary_nights", "planets", "ephemeris", "galactic_centre"),
    "satellite_systems": ("satellite_systems", "satellite_shadow", "planetary_nights", "galactic_centre"),
    "jupiter_grs": ("jupiter_grs", "satellite_systems", "planetary_nights", "galactic_centre"),
    "sun_moon": ("sun_moon", "dark_windows"),
    "milky_way": ("milky_way", "dark_windows", "sun_moon"),
    "moons": ("moons",),
    "comets": ("minor_planets",),
    "ui_notes_bundle": ("ui_notes",),
}
# Older editions without planner datasets can still be validated and rendered.
ADDITIVE_SECTIONS = {"planetary_nights", "satellite_systems", "jupiter_grs"}
IERS_SECTIONS = {"planets", "moons", "meteors", "conjunctions"}
COMPUTE = Path(__file__).with_name("compute")
RENDER = Path(__file__).with_name("render")


def digest(path: Path) -> str | None:
    if not path.is_file():
        return None
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def fingerprint(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def read_record(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def write_record(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


class BuildState:
    def __init__(self, year: int, site_id: str, config_dir: Path, output: Path):
        self.year = year
        self.site = get_site(load_sites(config_dir / "sites.yaml"), site_id)
        self.config_dir = config_dir
        self.config = yaml.safe_load((config_dir / "almanac.yaml").read_text()) or {}
        self.zone = ZoneInfo(self.site.timezone)
        self.edition = site_year_dir(output, site_id, year)
        self.output = output
        self.kernel_name = self.config.get("ephemeris", {}).get("ephemeris", "de440s.bsp")
        self.kernel_path, self.star_path = ephemeris.source_paths(
            output / "_sources", self.kernel_name
        )
        self.hashes: dict[Path, str | None] = {}

    def hash(self, path: Path, *, refresh: bool = False):
        if refresh or path not in self.hashes:
            self.hashes[path] = digest(path)
        return self.hashes[path]

    def outputs(self, section: str, *, refresh: bool = False) -> dict:
        files = {f"data/{name}" for name in SECTION_OUTPUTS[section]}
        if section == "milky_way":
            files.add("charts/milky_way_windows.png")
        result = {name: self.hash(self.edition / name, refresh=refresh) for name in sorted(files)}
        return result if all(result.values()) else {}

    def fingerprint(self, section: str, manifest: dict) -> str:
        cfg = {key: self.config.get(key) for key in SECTION_CONFIG.get(section, ())}
        code = SECTION_CODE.get(
            section, ("ui_notes",) if section.startswith("ui_notes_") else (section,)
        )
        inputs = {
            "section": section,
            "year": self.year,
            "site": asdict(self.site),
            "config": cfg,
            "config_files": {
                name: self.hash(self.config_dir / name)
                for name in SECTION_CONFIG_FILES.get(section, ())
            },
            "code": {name: self.hash(COMPUTE / f"{name}.py") for name in code},
            "upstream": {
                name: {
                    "fingerprint": manifest.get(name, {}).get("fingerprint"),
                    "outputs": self.outputs(name),
                }
                for name in sorted(SECTION_DEPS[section])
            },
        }
        if section in IERS_SECTIONS:
            from astropy.utils import iers

            # Match the local override that Astropy's offline IERS reader uses.
            local_table = Path("finals2000A.all")
            table = local_table if local_table.is_file() else Path(iers.IERS_A_FILE)
            inputs["earth_orientation"] = {
                "astropy": version("astropy"),
                "table_sha256": self.hash(table),
            }
        if section == "satellite_systems":
            source = Path(__file__).with_name("sources")
            inputs["horizons"] = {
                name: self.hash(source / name) for name in ("horizons.py", "horizons_apparent.py")
            }
        if section in ADDITIVE_SECTIONS | {"ephemeris", "galactic_centre", "occultations", "phenomena"}:
            kernel = self.hash(self.kernel_path)
            if kernel is None:
                raise RuntimeError(
                    f"Missing {self.kernel_path}. Run nabhastala fetch --year {self.year} "
                    f"--site {self.site.id} --config-dir {self.config_dir}"
                )
            inputs.update(kernel=kernel, skyfield=version("skyfield"))
        if section == "ephemeris":
            inputs.update(engine=ephemeris.ENGINE_VERSION, catalog=self.hash(self.star_path))
        if section == "galactic_centre":
            inputs.update(
                engine=galactic_centre.VERSION,
                moon_horizon=self.config.get("ephemeris", {}).get("moon_horizon_deg", -0.8392),
            )
        if section == "occultations":
            occult_cfg = self.config.get("occultations", {})
            imported = resolve_occult_cache_dir(self.output, self.site.id, self.year)
            inputs.update(
                occult_kernel=self.hash(
                    self.kernel_path.with_name(occult_cfg.get("ephemeris", "de440s.bsp"))
                ),
                catalog=self.hash(self.star_path),
                imports={path.name: self.hash(path) for path in sorted(imported.glob("*.csv"))},
            )
        return fingerprint(inputs)

    def failures(self) -> list[str]:
        manifest = read_record(self.edition / "logs/section_manifest.json")
        failures = []
        for section in SECTION_ORDER:
            entry = manifest.get(section, {})
            if section in ADDITIVE_SECTIONS and not entry and not any(
                (self.edition / "data" / name).exists() for name in SECTION_OUTPUTS[section]
            ):
                continue
            hashes = self.outputs(section)
            if not hashes or entry.get("outputs") != hashes:
                failures.append(f"{section} missing or changed outputs; rebuild {section}")
            elif entry.get("fingerprint") != self.fingerprint(section, manifest):
                failures.append(f"{section} outdated inputs; rebuild {section}")
        return failures

    def render_inputs(self) -> str:
        files = sorted(
            {
                *self.edition.glob("data/*.csv"),
                *self.edition.glob("data/*.csv.gz"),
                *self.edition.glob("data/*.json"),
            }
        )
        source_files = [
            *sorted(RENDER.glob("*.py")),
            *sorted((RENDER / "templates").glob("*.html")),
            *sorted((RENDER / "static").rglob("*")),
        ]
        from paa.render.field_covers import photograph_for

        photo = photograph_for(self.year, self.site.id, self.config_dir)
        return fingerprint(
            {
                "photo_cover": {"image": self.hash(photo.image), "subject": photo.subject,
                                "credit": photo.credit} if photo else None,
                "data": {path.name: self.hash(path) for path in files},
                "science": self.hash(self.edition / "logs/section_manifest.json"),
                "render": {
                    str(path.relative_to(RENDER)): self.hash(path)
                    for path in source_files
                    if path.is_file() and path.name != ".DS_Store"
                },
            }
        )

    def rendered_outputs(self, kind: str) -> dict:
        from paa.paths import field_pdf_filename

        if kind == "pdf":
            directory = self.output / "pdf"
            files = [
                directory / field_pdf_filename(self.year, self.site.id),
                directory / field_pdf_filename(self.year, self.site.id, red_light=True),
            ]
            photo = directory / field_pdf_filename(self.year, self.site.id, photographic=True)
            if photo.exists():
                files.append(photo)
        else:
            files = [
                self.edition / "almanac.html",
                self.edition / "data/index.html",
                *self.edition.glob("field-editions/*.html"),
                *self.edition.glob("months/*.html"),
                *self.edition.glob("sky/*.html"),
                *self.edition.glob("galactic-centre/*"),
                *self.edition.glob("planetary-observing/*.html"),
                *self.edition.glob("charts/**/*"),
                *self.edition.glob("assets/**/*"),
            ]
            files = [path for path in files if path.name != ".DS_Store" and not path.is_dir()]
        return {str(path.relative_to(self.output)): self.hash(path) for path in sorted(files)}

    def render_record(self, kind: str) -> dict:
        inputs = self.render_inputs()
        if kind == "html":
            # The viewer links depend on which PDFs existed when HTML was rendered.
            inputs = fingerprint({
                "render": inputs,
                "editions": sorted(name for name, digest in self.rendered_outputs("pdf").items()
                                   if digest),
            })
        return {"inputs": inputs, "outputs": self.rendered_outputs(kind)}

    def render_failures(self) -> list[str]:
        failures = []
        for kind in ("html", "pdf"):
            record = self.render_record(kind)
            previous = read_record(self.edition / f"logs/render_manifest.{kind}.json")
            if record != previous or not all(record["outputs"].values()):
                failures.append(f"{kind.upper()} missing or outdated; render {kind} again")
        return failures


def record_render(year: int, site_id: str, output: Path, config_dir: Path, kind: str) -> None:
    state = BuildState(year, site_id, config_dir, output)
    write_record(state.edition / f"logs/render_manifest.{kind}.json", state.render_record(kind))
