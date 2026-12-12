"""Build screen PDFs from Nabhastala Atlas PDFs without rerendering the almanac.

Run with the project's pdf extra installed:
python scripts/red_light_pdfs.py site/downloads output/red-light
"""

import argparse
from pathlib import Path

from paa.render.red_light import render_red_light_pdf


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("atlas_dir", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    sources = sorted(args.atlas_dir.glob("nabhastala-*-field-edition.pdf"))
    if not sources:
        parser.error("No Atlas PDFs found")
    args.destination.mkdir(parents=True, exist_ok=True)
    for i, source in enumerate(sources, 1):
        target = args.destination / (source.stem + "-red-light.pdf")
        print(f"[{i}/{len(sources)}] {target}", flush=True)
        render_red_light_pdf(source, target)


if __name__ == "__main__":
    main()
