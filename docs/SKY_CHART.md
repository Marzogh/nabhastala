# Interactive sky chart

## Time and editions

The year, month and day selectors use the chart coverage for the selected
location. Changing a month or year keeps the selected calendar day when
possible and uses the nearest available day otherwise. The location selector
keeps the same instant when that location has coverage. Playback stops when
it reaches the end of available data.

A date and time in the URL select a fixed observation. Shared links include
the local UTC offset to distinguish repeated clock times. An unavailable
date opens the nearest time in the linked edition. Use **Now** to follow
the current sky when today's date is covered. The annual and monthly **View
sky chart** links also start with the current sky when it is available.
Monthly pages link to the 10 pm reference for the fifteenth.

## Calculations

The annual renderer samples Skyfield with DE440s for the configured
latitude, longitude and elevation. The samples are topocentric apparent
directions in fixed ICRF axes, at 30-minute intervals for the Moon and
one-hour intervals for the Sun and planets. Six-hour Skyfield samples of
Earth orientation supply precession, nutation and apparent sidereal time.
The browser interpolates these quantities, handling right ascension and
sidereal-time wraparound, and uses a single horizontal position for the
marker and object readout. The extra days outside the local edition cover
interpolation and fixed-object event searches at the boundaries.

Hipparcos positions use the catalogue epoch J1991.25 and measured proper
motion. The fixed-object display does not model stellar parallax,
aberration or light deflection. Deep-sky coordinates are fixed ICRF
directions. The acceptance check measures angular separation on the sky
against Skyfield, with a one-arcminute target. The chart uses geometric
altitude, so it cannot predict terrain, extinction or real-time refraction.

The solar altitude determines daylight, civil, nautical or astronomical
twilight, and astronomical darkness. Plotted objects and the celestial
field have the same colours in both interface themes. The projection puts
zenith at the centre and east on the left. The Galactic map is sampled with
longitude increasing to the left of its centre at Galactic longitude 0°.
Monthly SVGs use the same projection and clip great-circle constellation
segments at the horizon.

The sidebar uses the existing Skyfield event tables for the Sun, Moon,
planets and 177 bright stars. Other catalogue targets use the browser’s
fixed-object position and the almanac’s standard point-source horizon
(−0.5667°). Event comparisons use a one-minute target. A plotted object
must clear the geometric horizon, which is distinct from the almanac’s
standard rise and set definitions. A blank event value means the required
event was unavailable.

## Source and publication layout

- `src/paa/render/sky_charts.py` builds annual ephemerides and monthly SVGs.
- `src/paa/render/templates/sky.html` and `_sky_sources.html` use the existing
  site header, footer and theme preference. Annual and monthly templates
  provide the chart links.
- `src/paa/render/static/sky/` contains the chart controller, clock,
  astronomy, cartography and media modules, scoped styles, catalogues and
  licence notices. See `THIRD_PARTY_NOTICES.md` and `media.json` for sources.
- In a release, `assets/sky/` holds one copy of the common files and one
  orientation table per year. Each edition retains its own local ephemeris
  and event data under `assets/data/`. The chart uses local static resources.
  Selecting the Sun also requests the latest NASA SDO image. The
  bundled 31 August 2012 image covers interruptions to that feed.

The root `edition-catalog.json` lists the pages and chart coverage present in
the staged release. Each chart's coverage is the intersection of its local
edition year, body samples and Earth-orientation samples. Use the
[annual workflow](ANNUAL_WORKFLOW.md) to build and review an edition.

The Python suite checks the generated editions against Skyfield when their
local files and cached sources are present. The Playwright suite at
`tests/sky_browser.cjs` expects a locally served publication tree and an
installed Playwright package. Set `TARGET` to the local release URL,
`SKY_2027=1` for two-year coverage and `SCREENSHOTS` to a directory when
capturing the review images and print output.

## Data records

`stars.json` stores HIP number, ICRF right ascension and declination in
degrees, visual magnitude, common name, two proper-motion components in
milliarcseconds per year, and the constellation abbreviation. The right
ascension motion includes the cosine of declination. Figure-only stars
use the same coordinate fields. The two colour maps distinguish the
approved display colours from the additional measured indices used in
the object sidebar.

`deep-sky.json` stores catalogue ID, name, classification, ICRF right
ascension and declination in degrees, magnitude where known, and an
alternate identifier. Each body ephemeris sample contains right
ascension, declination, and magnitude where the engine supplies it.
The orientation table stores apparent Greenwich sidereal time in
degrees followed by the nine elements of Skyfield’s rotation matrix
in row order.

Label and line colours keep the preview palette where contrast allows.
The renderer adjusts affected markings against the unchanged sky
background, including constellation names and grid lines during civil
twilight. Small text targets 4.5:1 and essential lines target 3:1.
