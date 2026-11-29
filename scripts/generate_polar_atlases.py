"""Build matched J2000 polar atlases with NASA Galactic texture contours."""
from __future__ import annotations

import argparse
import calendar
from datetime import date
from html import escape
import json
from math import atan2, cos, hypot, radians, sin
from pathlib import Path
import subprocess

import astropy.units as u
from astropy.coordinates import FK4NoETerms, FK5, SkyCoord
from astropy.time import Time
import contourpy
import numpy as np
from PIL import Image, ImageFilter

STATIC = Path(__file__).resolve().parents[1] / "src/paa/render/static"
CENTRE, RADIUS = 500, 470
SIZE = 1000
GALACTIC = np.array([
    [-.0548755604, -.8734370902, -.4838350155],
    [.4941094279, -.4448296300, .7469822445],
    [-.8676661490, -.1980763734, .4559837762],
])
DEEP_SKY_LABELS = {
    "M1", "M3", "M8", "M13", "M16", "M20", "M22", "M27", "M31", "M33",
    "M42", "M45", "M51", "M57", "M81", "M82", "M104", "NGC 104",
    "NGC 253", "NGC 869", "NGC 2070", "NGC 3372", "NGC 5128", "NGC 5139",
    "NGC 7293",
}


def project(ra: float, dec: float, pole: int) -> tuple[float, float]:
    angle = radians(ra)
    radius = RADIUS * (90 - pole * dec) / 90
    return CENTRE + pole * radius * sin(angle), CENTRE - radius * cos(angle)


def vector(ra: float, dec: float) -> np.ndarray:
    a, d = radians(ra), radians(dec)
    return np.array([cos(d) * cos(a), cos(d) * sin(a), sin(d)])


def curve(coords: list, pole: int) -> str:
    result = []
    for ra, dec in coords:
        result.append(project(ra, dec, pole))
    return " ".join(f"{x:.2f},{y:.2f}" for x, y in result)


def spherical_segment(a: list, b: list) -> list:
    u, v = vector(*a[:2]), vector(*b[:2])
    count = max(2, int(np.degrees(np.arccos(np.clip(u @ v, -1, 1)))) + 1)
    positions = np.linspace(u, v, count)
    xyz = positions / np.linalg.norm(positions, axis=1)[:, None]
    return np.degrees(np.stack((np.arctan2(xyz[:, 1], xyz[:, 0]), np.arcsin(xyz[:, 2])), axis=1)).tolist()


def milky_way(texture: np.ndarray, pole: int) -> list[str]:
    axis = np.linspace(0, SIZE, 680)
    x, y = np.meshgrid(axis, axis)
    a = np.arctan2(pole * (x - CENTRE), CENTRE - y)
    d = np.radians(pole * (90 - np.minimum(175, np.hypot(x - CENTRE, y - CENTRE) * 90 / RADIUS)))
    equatorial = np.stack((np.cos(d) * np.cos(a), np.cos(d) * np.sin(a), np.sin(d)))
    gx, gy, gz = np.einsum("ij,jkl->ikl", GALACTIC, equatorial)
    lon = np.arctan2(gy, gx)
    lat = np.arcsin(np.clip(gz, -1, 1))
    height, width = texture.shape
    px = np.rint((.5 - lon / np.pi / 2) * width).astype(int) % width
    py = np.rint((.5 - lat / np.pi) * height).astype(int).clip(0, height - 1)
    surface = texture[py, px].astype(float)
    contour = contourpy.contour_generator(x=axis, y=axis, z=surface, fill_type="OuterOffset")
    output = []
    for threshold, color in ((30, "#eeece7"), (56, "#dedbd3"), (96, "#cdc9bf")):
        paths, offsets = contour.filled(threshold, 256)
        for rings, ends in zip(paths, offsets, strict=True):
            d_path = " ".join(
                "M" + " ".join(f"{x:.1f},{y:.1f}" for x, y in rings[first:last]) + "Z"
                for first, last in zip(ends[:-1], ends[1:], strict=True)
                if last - first >= 9
            )
            if d_path:
                output.append(f'<path d="{d_path}" fill="{color}" fill-rule="evenodd"/>')
    return output


def boundaries(path: Path) -> list[list]:
    """Densify Delporte edges in their native equator before projection."""
    features = json.loads(path.read_text())["features"]
    old = FK4NoETerms(equinox=Time("B1875"))
    j2000 = FK5(equinox=Time("J2000"))
    traces = {}
    for feature in features:
        for ring in feature["geometry"]["coordinates"]:
            coords = np.asarray(ring)
            native = SkyCoord(coords[:, 0] * u.deg, coords[:, 1] * u.deg, frame=j2000).transform_to(old)
            ra = native.ra.deg
            dec = native.dec.deg

            def changes(i, j):
                return ((ra[j] - ra[i] + 180) % 360 - 180, dec[j] - dec[i])

            def follows_grid(i, j):
                a, d = changes(i, j)
                return min(abs(a * cos(radians((dec[i] + dec[j]) / 2))), abs(d)) < .002

            i = 0
            while i < len(ring) - 1:
                j = i + 1
                # At +88°, the source inserts points along a projected chord.
                # Skip these to recover the original B1875 declination parallel.
                while j < len(ring) and not follows_grid(i, j):
                    j += 1
                if j == len(ring):
                    raise ValueError(f"Boundary does not follow the Delporte grid: {feature['id']}")
                a, d = changes(i, j)
                count = max(2, int(max(abs(a * cos(radians(dec[i]))), abs(d)) * 3) + 2)
                key = tuple(sorted((tuple(ring[i]), tuple(ring[j]))))
                if key not in traces and ring[i] != ring[j]:
                    if abs(d) < .002:
                        ra_points = np.linspace(ra[i], ra[i] + a, count)
                        dec_points = np.full(count, (dec[i] + dec[j]) / 2)
                    else:
                        ra_points = np.full(count, (ra[i] + a / 2) % 360)
                        dec_points = np.linspace(dec[i], dec[j], count)
                    dense = SkyCoord(ra_points * u.deg, dec_points * u.deg, frame=old).transform_to(j2000)
                    traces[key] = np.stack((dense.ra.deg, dense.dec.deg), axis=1).tolist()
                i = j
    return list(traces.values())


def write_atlas(path: Path, pole: int, texture: np.ndarray, outlines: list[list]) -> None:
    sky = json.loads((STATIC / "sky/stars.json").read_text())
    deep = json.loads((STATIC / "sky/deep-sky.json").read_text())
    stars = {r[0]: r for r in sky["stars"] + sky["figureStars"]}
    hemisphere = "Northern" if pole == 1 else "Southern"
    content = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{SIZE}" height="{SIZE}" viewBox="0 0 {SIZE} {SIZE}">',
        f'<title>{hemisphere} polar celestial atlas (J2000)</title>',
        '<desc>Azimuthal equidistant. Months mark approximate right ascension on the meridian at local solar midnight near mid-month.</desc>',
        f'<defs><clipPath id="field"><circle cx="500" cy="500" r="{RADIUS}"/></clipPath></defs>',
        '<rect width="1000" height="1000" fill="#fff"/>',
        '<g clip-path="url(#field)">',
        *milky_way(texture, pole),
        '<g stroke="#8b887e" stroke-width=".55" fill="none">',
    ]
    for delta in range(15, 90, 15):
        radius = RADIUS * delta / 90
        content.append(f'<circle cx="500" cy="500" r="{radius:.2f}"/>')
    for hour in range(24):
        px, py = project(hour * 15, 0, pole)
        content.append(f'<path d="M500 500 L{px:.2f} {py:.2f}"/>')
    content += ['</g>', '<g fill="none" stroke="#67645d" stroke-width="1" stroke-dasharray="3 2.5">']
    for trace in outlines:
        if max(pole * point[1] for point in trace) >= -1:
            content.append(f'<polyline points="{curve(trace, pole)}"/>')
    content += ['</g>', '<g fill="none" stroke="#31302c" stroke-width="1.18" stroke-linecap="round">']
    drawn = set()
    anchors = set()
    for _, _, segments in sky["constellations"]:
        for a, b in segments:
            edge = tuple(sorted((a, b)))
            if edge in drawn or not {a, b} <= stars.keys():
                continue
            drawn.add(edge)
            anchors.update((a, b))
            start, end = [stars[i][1:3] for i in (a, b)]
            if max(pole * start[1], pole * end[1]) > -5:
                content.append(f'<polyline points="{curve(spherical_segment(start, end), pole)}"/>')
    content += ['</g>', '<g fill="#1e1e19">']
    labels = []
    for hip, ra, dec, mag, name, *_ in stars.values():
        if pole * dec < 0 or (hip not in anchors and (mag is None or mag > 5.05)):
            continue
        x, y = project(ra, dec, pole)
        radius = 1.05 if mag is None else min(5.2, max(1.0, 4.3 - .64 * mag))
        content.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{radius:.2f}"/>')
        if name and mag is not None and mag <= 2.65:
            labels.append((mag + 1, x, y, name))
    content += ['</g>', '<g fill="#fff" stroke="#292824" stroke-width="1.15">']
    for ident, name, kind, ra, dec, _, *_ in deep:
        if pole * dec < 0 or ident not in DEEP_SKY_LABELS:
            continue
        x, y = project(ra, dec, pole)
        if "galaxy" in kind.lower():
            symbol = f'<ellipse cx="{x:.2f}" cy="{y:.2f}" rx="4.4" ry="2.3"/>'
        elif "nebula" in kind.lower() and "planetary" not in kind.lower():
            symbol = f'<rect x="{x-2.7:.2f}" y="{y-2.7:.2f}" width="5.4" height="5.4"/>'
        else:
            symbol = f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3.2"/>'
        content.append(symbol)
        labels.append((1.25, x, y, ident))
    content += ['</g>', '<g font-family="sans-serif" font-size="8.6" fill="#24231e">']
    boxes = []
    for _, x, y, name in sorted(labels):
        width = len(name) * 4.7 + 2
        for left, top in ((x + 7, y - 12), (x + 7, y + 4), (x - 6 - width, y - 12), (x - 6 - width, y + 4)):
            right, bottom = left + width, top + 11
            if max(hypot(xx - 500, yy - 500) for xx in (left, right) for yy in (top, bottom)) > 466:
                continue
            if any(left < br and right > bl and top < bb and bottom > bt for bl, bt, br, bb in boxes):
                continue
            label = f'<text x="{left:.1f}" y="{top+8:.1f}"'
            text = escape(name)
            content.append(f'{label} stroke="#fff" stroke-width="1.4" fill="#fff">{text}</text>')
            content.append(f'{label}>{text}</text>')
            boxes.append((left, top, right, bottom))
            break
    content += ['</g></g>', '<g fill="none" stroke="#44423b" stroke-width="1.25">',
                '<circle cx="500" cy="500" r="470"/><circle cx="500" cy="500" r="495"/></g>',
                '<g fill="#26251f" font-family="sans-serif" text-anchor="middle" dominant-baseline="central">']
    for hour in range(24):
        x, y = project(15 * hour, -pole * 2.2, pole)
        content.append(f'<text x="{x:.2f}" y="{y:.2f}" font-size="10">{hour}h</text>')
    for month, name in enumerate(calendar.month_name[1:], 1):
        lon = radians((date(2000, month, 15) - date(2000, 3, 20)).days * 360 / 365.2422)
        ra = np.degrees(atan2(cos(radians(23.44)) * sin(lon), cos(lon))) + 180
        x, y = project(ra, -pole * 3.75, pole)
        angle = (pole * ra + 90) % 180 - 90
        content.append(f'<text transform="translate({x:.2f} {y:.2f}) rotate({angle:.2f})" font-size="10" font-weight="bold">{name.upper()}</text>')
    for delta in range(15, 90, 15):
        dec = pole * (90 - delta)
        x, y = project(2, dec, pole)
        content.append(f'<text x="{x+12:.2f}" y="{y+1:.2f}" font-size="8" fill="#68665d">{dec:+d}°</text>')
    content += ['</g><path d="M496 500h8m-4 -4v8" stroke="#45443d" stroke-width=".9"/>', '</svg>']
    path.write_text("\n".join(content), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--boundaries", type=Path, default=STATIC / "covers/constellations.bounds.json")
    parser.add_argument("--artwork", type=Path, default=STATIC / "covers")
    parser.add_argument("--exports", type=Path, default=Path("output/polar-atlas-artwork"))
    args = parser.parse_args()
    args.artwork.mkdir(parents=True, exist_ok=True)
    args.exports.mkdir(parents=True, exist_ok=True)
    texture = np.asarray(Image.open(STATIC / "sky/milkyway_2020_4k_gal_print.jpg").convert("L").filter(ImageFilter.GaussianBlur(11)))
    outlines = boundaries(args.boundaries)
    for hemisphere, pole in (("north", 1), ("south", -1)):
        name = f"polar-{hemisphere}"
        svg = args.artwork / (name + ".svg")
        write_atlas(svg, pole, texture, outlines)
        (args.exports / svg.name).write_bytes(svg.read_bytes())
        for extension, options in (("pdf", ["-f", "pdf"]), ("png", ["-w", "4800", "-h", "4800"])):
            subprocess.run(["rsvg-convert", *options, "-o", str(args.exports / f"{name}.{extension}"), str(svg)], check=True)
        print(f"[polar atlas] Generated {hemisphere} vector SVG, PDF and 4800 px PNG.", flush=True)


if __name__ == "__main__":
    main()
