# Third-party notices

Nabhastala bundles font subsets so generated pages remain readable offline.

## Atkinson Hyperlegible

Copyright 2020 Braille Institute of America, Inc. Atkinson Hyperlegible is
licensed under the SIL Open Font License, Version 1.1. The complete licence is
included at `src/paa/render/static/fonts/OFL-Atkinson-Hyperlegible.txt`.

## Noto Sans Devanagari

Noto Sans Devanagari is licensed under the SIL Open Font License, Version 1.1.
The complete licence is included at
`src/paa/render/static/fonts/OFL-Noto-Sans-Devanagari.txt`.

## Interactive sky chart

- Stellar positions and proper motion use the ESA Hipparcos Main Catalogue
  (CDS catalogue I/239). The shared catalogue retains the supplied preview’s
  common names and bright-star colour values. Other available Johnson B−V
  values come from Hipparcos field H37. Skyfield’s IAU constellation map
  supplies stellar constellation membership.
- The curated deep-sky catalogue and the 212 supplied stellar colour indices
  originate in [Olaf Frohn’s D3-Celestial data](https://github.com/ofrohn/d3-celestial/tree/master/data).
  The BSD 3-Clause notice is supplied in
  `src/paa/render/static/sky/D3-Celestial-LICENSE.txt`.
- The supplied figure segments match [astronoray’s constellation figures data](https://github.com/astronoray/constellation_figures/blob/main/constellationship.fab),
  the repository’s existing figure source. The upstream project identifies
  Stellarium and HYG sources and applies ODbL 1.0 to data it created.
- The unchanged Galactic map is Ernie Wright’s
  [Deep Star Maps 2020](https://svs.gsfc.nasa.gov/4851/), NASA/Goddard Space
  Flight Center Scientific Visualization Studio, with Gaia DR2 data
  credited to ESA/Gaia/DPAC.
- `src/paa/render/static/sky/media.json` identifies the source, credit, and
  original and cutout hashes for each supplied NASA planetary and lunar
  photograph. The Venus cutout uses the Mariner 10 photograph. The archive’s
  Moon image is `planets/moon.jpg`. The icons are archival views.
- The Sun uses the latest [NASA SDO AIA 304 Å image](https://sdo.gsfc.nasa.gov/data/)
  when selected. The bundled substitute is NASA/SDO observation
  [PIA18167](https://science.nasa.gov/photojournal/magnificent-outburst/),
  captured on 31 August 2012 at 19:48:07 UTC. Its background is transparent.

## Field edition covers

- Noto Serif and Noto Serif Devanagari are distributed under the SIL Open Font
  License 1.1. The original font files and licence texts are in
  `src/paa/render/static/covers/`.
- The polar atlas constellation boundaries are from D3-Celestial’s
  `constellations.bounds.json`, with the same BSD 3-Clause notice as the
  interactive chart. The data derive from Davenhall and Leggett, CDS VI/49.
  The atlas reuses the catalogues and NASA Galactic image credited above.
- Supplied astrophotographs are credited **Arcturus Photography (Prajwal
  Bhattaram)**. The software licence does not apply to these photographs.
