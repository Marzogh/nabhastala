"""Select local artwork and prepare A4 field-edition covers."""
from __future__ import annotations

from base64 import b64encode
from dataclasses import dataclass
import os
from pathlib import Path

from paa.config import load_yaml
from paa.paths import public_site_year_path
from paa.release import PUBLIC_BASE_URL

PHOTO_CREDIT = "Arcturus Photography (Prajwal Bhattaram)"
ATLAS_ROOT = Path(__file__).parent / "static" / "covers"


@dataclass(frozen=True)
class Photograph:
    image: Path
    subject: str
    credit: str = PHOTO_CREDIT


def photograph_for(year: int, site_id: str, config_dir: Path) -> Photograph | None:
    manifest = Path(os.environ.get("PAA_COVER_PHOTOS_MANIFEST", config_dir / "cover_photos.yaml"))
    if not manifest.is_file():
        return None
    photos = load_yaml(manifest).get("photographs", {})
    edition = photos.get(year, photos.get(str(year), {}))
    source = {**edition, **edition.get("regions", {}).get(site_id, {})}
    image_path = source.get("image")
    if not image_path:
        return None
    image = (manifest.parent / image_path).resolve()
    if not image.is_file():
        raise FileNotFoundError(f"Configured cover photograph missing: {image}")
    if source.get("credit", PHOTO_CREDIT) != PHOTO_CREDIT:
        raise ValueError(f"Cover photograph for {site_id} {year} must retain the supplied credit")
    return Photograph(image, source["subject"])


def _qr_uri(url: str) -> str:
    import qrcode

    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
    qr.add_data(url)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    size = len(matrix)
    path = "".join(
        f"M{x} {y}h1v1h-1z"
        for y, row in enumerate(matrix)
        for x, dark in enumerate(row) if dark
    )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}">'
        f'<rect width="{size}" height="{size}" fill="white"/><path d="{path}"/></svg>'
    )
    return "data:image/svg+xml;base64," + b64encode(svg.encode()).decode()


def cover_view(year: int, site_id: str, latitude: float, photo: Photograph | None = None) -> dict:
    page = public_site_year_path(site_id, year).parent.as_posix()
    url = f"{PUBLIC_BASE_URL}/{page}/"
    hemisphere = "north" if latitude >= 0 else "south"
    atlas = (ATLAS_ROOT / f"polar-{hemisphere}.svg").resolve()
    return {
        "artwork": (photo.image if photo else atlas).as_uri(),
        "description": photo.subject if photo else f"{hemisphere.capitalize()} polar celestial atlas (J2000)",
        "photo": photo,
        "url": url,
        "qr": _qr_uri(url),
    }
