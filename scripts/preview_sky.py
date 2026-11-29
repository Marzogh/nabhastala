"""Render sky interfaces over a published release for browser verification."""

import argparse
import json
from pathlib import Path, PurePosixPath
import shutil
from tempfile import TemporaryDirectory

from paa.release import _copy_html, _write_release_manifest, validate_release_tree
from paa.render.html import SITE_CATALOG, _render_sky_tool


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    baseline, dest = args.baseline, args.destination
    if dest.exists():
        parser.error("destination must be a new directory")
    manifest = json.loads((baseline / "release.json").read_text())
    print(f"[sky preview] Copy published data from {baseline}", flush=True)
    shutil.copytree(baseline, dest)
    static = Path(__file__).resolve().parents[1] / "src/paa/render/static/sky"
    allowed = set()
    for asset in sorted(static.iterdir()):
        if asset.suffix in {".css", ".js"}:
            path = PurePosixPath("assets/sky", asset.name)
            shutil.copyfile(asset, dest / path)
            allowed.add(str(path))

    years = tuple(manifest["years"])
    site_ids = tuple(manifest["sites"])
    with TemporaryDirectory() as scratch:
        for site in SITE_CATALOG:
            if site["id"] not in site_ids:
                continue
            for year in years:
                origin = PurePosixPath(site["id"], str(year))
                public = PurePosixPath("sites", site["slug"], str(year))
                year_dir = Path(scratch) / origin
                for planner in ("galactic-centre", "planetary-observing"):
                    if (dest / public / planner / "index.html").is_file():
                        marker = year_dir / planner / "index.html"
                        marker.parent.mkdir(parents=True)
                        marker.touch()
                source = _render_sky_tool(year_dir=year_dir, site_record=site, year=year)
                path = public / "sky/index.html"
                _copy_html(
                    source, dest / path, source_virtual=origin / "sky/index.html",
                    destination_virtual=path, site_ids=site_ids, base_url=manifest["base_url"],
                )
                allowed.add(str(path))
                print(f"[sky preview] Rendered {site['name']} {year}", flush=True)

    _write_release_manifest(dest, years=years, site_ids=site_ids, base_url=manifest["base_url"])
    actual = json.loads((dest / "release.json").read_text())["files_sha256"]
    original = manifest["files_sha256"]
    unexpected = {
        path for path in original.keys() | actual.keys()
        if original.get(path) != actual.get(path) and path not in allowed
    }
    if unexpected:
        raise ValueError(f"Files outside the sky interface changed: {sorted(unexpected)}")
    if errors := validate_release_tree(dest):
        raise ValueError("\n".join(errors))
    print("[sky preview] Validated the release tree.", flush=True)


if __name__ == "__main__":
    main()
