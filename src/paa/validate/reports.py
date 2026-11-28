from __future__ import annotations

import csv
import gzip
from pathlib import Path

from paa.build_state import BuildState
from paa.compute.ephemeris import validate_ephemeris_rows
from paa.paths import resolve_site_year_dir, site_year_dir
from paa.validate.galactic_centre import validate_galactic_centre
from paa.validate.planetary import validate_planetary


def validation_failures(
    year: int, site_id: str, output_dir: Path, config_dir: Path = Path("config"),
) -> list[str]:
    source_dir = resolve_site_year_dir(output_dir, site_id, year, required="data")
    data_dir = source_dir / "data"
    failures = [name for name in EXPECTED_DATASETS if not (data_dir / name).exists()]
    ephemeris_path = data_dir / "daily_ephemeris.csv"
    if ephemeris_path.exists():
        with ephemeris_path.open(encoding="utf-8", newline="") as handle:
            failures.extend(
                validate_ephemeris_rows(csv.DictReader(handle), expected_year=year)
            )
    compressed_path = data_dir / "daily_ephemeris.csv.gz"
    if compressed_path.exists():
        try:
            with gzip.open(compressed_path, "rt", encoding="utf-8", newline="") as handle:
                if next(csv.DictReader(handle), None) is None:
                    failures.append("daily_ephemeris.csv.gz empty")
        except (OSError, UnicodeError) as error:
            failures.append(f"daily_ephemeris.csv.gz invalid: {error}")
    comet_path = data_dir / "comets.csv"
    if comet_path.exists():
        failed, total = _comet_query_failures(comet_path)
        if total and failed / total > 0.5:
            failures.append(f"comets.csv query_failed={failed}/{total}")
    occultation_path = data_dir / "lunar_occultations.csv"
    if occultation_path.exists() and not _csv_has_rows(occultation_path):
        failures.append("lunar_occultations.csv empty")
    phenomena_path = data_dir / "astronomical_phenomena.csv"
    if phenomena_path.exists() and not _csv_has_rows(phenomena_path):
        failures.append("astronomical_phenomena.csv empty")
    try:
        state = BuildState(year, site_id, config_dir, output_dir)
        provenance_failures = state.failures()
        failures.extend(provenance_failures)
        if not provenance_failures:
            failures.extend(validate_galactic_centre(state))
            failures.extend(validate_planetary(data_dir, year, state.zone))
    except (OSError, ValueError, KeyError, RuntimeError, TypeError) as error:
        failures.append(f"Galactic Centre scientific validation: {error}")
    return failures


EXPECTED_DATASETS = (
    "daily_ephemeris.csv",
    "daily_ephemeris.csv.gz",
    "sun_twilight.csv",
    "moon_phase.csv",
    "moonrise_moonset.csv",
    "solar_dark_windows.csv",
    "moon_dark_windows.csv",
    "galactic_centre_samples.csv.gz",
    "galactic_centre_events.csv",
    "milky_way_windows.csv",
    "milky_way_monthly_summary.csv",
    "planet_visibility_daily.csv",
    "jupiter_moons.csv",
    "saturn_moons.csv",
    "minor_planets.csv",
    "comets.csv",
    "lunar_occultations.csv",
    "astronomical_phenomena.csv",
    "meteor_showers.csv",
)


def _comet_query_failures(path: Path) -> tuple[int, int]:
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    return sum(row.get("calc_status") == "query_failed" for row in rows), len(rows)


def _csv_has_rows(path: Path) -> bool:
    with path.open(encoding="utf-8", newline="") as handle:
        return next(csv.DictReader(handle), None) is not None


def generate_validation_report(
    year: int, site_id: str, output_dir: Path, failures: list[str] | None = None,
) -> Path:
    source_dir = resolve_site_year_dir(output_dir, site_id, year, required="data")
    data_dir = source_dir / "data"
    report = site_year_dir(output_dir, site_id, year) / "logs" / "validation_report.md"
    report.parent.mkdir(parents=True, exist_ok=True)

    lines = ["# Validation report", "", f"- year: {year}", f"- site: {site_id}", ""]
    for name in EXPECTED_DATASETS:
        p = data_dir / name
        if not p.exists():
            lines.append(f"- [FAIL] missing `{name}`")
            continue
        if name.endswith(".gz"):
            try:
                with gzip.open(p, "rt", encoding="utf-8") as handle:
                    rows = max(0, sum(1 for _line in handle) - 1)
            except (OSError, UnicodeError) as error:
                lines.append(f"- [FAIL] `{name}` invalid gzip: {error}")
                continue
        else:
            with p.open(encoding="utf-8") as handle:
                rows = max(0, sum(1 for _line in handle) - 1)
        if name == "comets.csv" and rows:
            failed, total = _comet_query_failures(p)
            if failed / total > 0.5:
                lines.append(
                    f"- [FAIL] `{name}` rows={rows} query_failed={failed}/{total}"
                )
                continue
            lines.append(
                f"- [PASS] `{name}` rows={rows} query_failed={failed}/{total}"
            )
            continue
        required_nonempty = {
            "daily_ephemeris.csv",
            "daily_ephemeris.csv.gz",
            "lunar_occultations.csv",
            "astronomical_phenomena.csv",
        }
        status = "PASS" if rows > 0 else "FAIL" if name in required_nonempty else "WARN"
        lines.append(f"- [{status}] `{name}` rows={rows}")

    if failures is not None:
        lines.extend(["", "## Scientific and provenance validation", ""])
        if failures:
            lines.extend(f"- [FAIL] {site_id} {year}: {failure}" for failure in failures)
        else:
            lines.append("- [PASS] Relationships, interval conditions and calculation provenance")
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report
