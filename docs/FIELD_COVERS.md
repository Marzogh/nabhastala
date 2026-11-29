# Field edition covers

The default file remains `nabhastala-YEAR-SITE-field-edition.pdf`. An assigned
photograph produces `nabhastala-YEAR-SITE-field-edition-photo.pdf` beside it.
Render the PDFs before the HTML so the annual page and data library list the
available variants. Release assembly copies both and validates their links.

## Local photographs

Install the PDF dependencies with `pip install -e ".[pdf]"` before generating
photographic editions. The standard `field-guides` command uses the manifest
when it is present.

Copy the original files into an ignored local assets directory and set
`PAA_COVER_PHOTOS_MANIFEST` to the absolute path of a YAML file. The default is
`config/cover_photos.yaml` when the environment variable is unset. Paths in the
file resolve relative to the file. A year supplies a default and an optional
region can override its image and subject:

```yaml
photographs:
  2028:
    image: assets/photographs/example.jpg
    subject: Astronomical subject
    credit: Arcturus Photography (Prajwal Bhattaram)
    regions:
      malabar_coast:
        image: assets/photographs/alternate.jpg
        subject: Alternate subject
```

Original photographs remain the property of Prajwal Bhattaram. The project’s
software licence does not apply to these files. Preserve each original and its
embedded attribution. For the current review the originals and assigned image
manifest are under `output/cover-work`. Keep this directory and the review PDFs
containing the photographs out of GitHub until publication is authorised.

The artwork is fitted without changing its aspect ratio. The alternate PDF is
assembled by replacing page one of the atlas PDF, so the two variants share the
same interior, including page numbers.

## Atlas artwork

Run `python scripts/generate_polar_atlases.py` in the project environment with
`rsvg-convert` installed. The build embeds the resulting SVG. Standalone SVG,
vector PDF and 4800-pixel-square PNG exports go to `output/polar-atlas-artwork`.

The pole-centred azimuthal equidistant projection reaches the celestial equator
at the field edge. RA increases to the right in the north and to the left in
the south, viewed from within the celestial sphere, with 0 h at the top. The
month ring marks approximate meridian RA at local solar midnight near each
month's midpoint. It is an orientation guide for a fixed J2000 atlas.

- Existing Hipparcos stars, constellation figures and selected deep-sky
  objects come from the repository’s verified sky catalogues.
- Constellation boundary vertices are from [D3-Celestial][d3], revision
  `7e720a3de062059d4c5400a379146a601d9010e0`, from Davenhall and Leggett’s
  [VI/49 catalogue][cds]. The generator traces the boundaries along the original
  B1875 meridians and parallels, then precesses the samples to J2000.
- Grey contours follow smoothed image-intensity levels from NASA/Goddard’s
  [Deep Star Maps 2020][nasa] Galactic map in the existing sky assets. They
  indicate Milky Way structure and are not calibrated surface brightness.
- The original illustrated reference atlas is used for design comparison.
  Its distribution licence has not been established.

[d3]: https://github.com/ofrohn/d3-celestial/blob/7e720a3de062059d4c5400a379146a601d9010e0/data/constellations.bounds.json
[cds]: https://vizier.cfa.harvard.edu/viz-bin/VizieR-3?-source=VI%2F49%2Fbound_20
[nasa]: https://svs.gsfc.nasa.gov/4851/
