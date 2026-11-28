# Galactic Centre data and validation

Nabhastala uses Skyfield with the cached JPL DE440s kernel and WGS84 observing
locations from `config/sites.yaml`. The Galactic Centre reference is the fixed
ICRS direction at right ascension 266.4051° and declination −28.936175°.
Positions are apparent, topocentric and airless. Azimuth is measured clockwise
from true north. The Galactic Centre rises and sets at geometric altitude 0°.
The Moon uses the existing −0.8392° topocentric centre cutoff for rise and set,
which incorporates a nominal limb/refraction allowance. This approximation
does not model weather, measured refraction, terrain or a local horizon mask.
[Skyfield position conventions](https://rhodesmill.org/skyfield/positions.html)

Civil, nautical and astronomical twilight use airless solar centre altitudes
of −6°, −12° and −18°. Results retain the actual dawn of the following local
morning. The evening date identifies an observing night and the local noon
boundaries define its dates even when a crossing does not occur. All interval
comparisons and durations use UTC. The annual minute grid begins at local
midnight on 1 January and includes the following 1 January through local noon.
The opening morning’s samples belong to the previous observing date. Only
nights whose evening date is in the edition are used for observing windows.

The grid supplies crossing brackets. Sampled turning points are refined using
Skyfield, which also detects short excursions around a grazing extremum.
Bisection reduces crossing brackets to at most 0.05 seconds. Quoted clock
precision does not account for limits of an assumed horizon. Upper meridian
transit comes from Skyfield’s meridian event search. The maximum altitude
within a session is taken from its endpoints and any refined altitude maxima
inside it. Transit and the instant of greatest altitude are distinct events.

The lunar illuminated fraction is calculated from the Sun–Moon–observer
phase angle at each instant. Moon altitude, disc fraction and angular
separation from the Galactic Centre are stored separately.
[Skyfield phase-angle convention](https://rhodesmill.org/skyfield/api-position.html)

## Observing policy

The 2026 edition permits any Moon phase below the configured horizon. Above
it, the Moon is allowed at an illuminated fraction of **25% or less**.
`moon.observing_policy: moon_below_or_faint` selects this rule, and
`moon.max_illumination_for_dark_imaging` sets the inclusive cutoff.
Set `moon.observing_policy: moon_below_horizon` for a strict Moon-down rule.
The previous configuration’s `require_moon_below_horizon: true` was ignored
by the old calculator. An older configuration that still supplies it and
omits `observing_policy` selects the strict rule.

Moon-eligible darkness must last at least 60 minutes before intersection with
the Galactic Centre altitude intervals (at least 20° by default). The
minimum applies to the parent interval, so the resulting Galactic Centre
session can be shorter. The CSV’s legacy `quality` column classifies peak
altitude as `useful` or `excellent` (at least 25° by default).
`rating` instead gives the session grade used in charts and recommendations.
The chart summary and monthly guide rank sessions by grade, then duration
and peak altitude.

| Rating | Minimum duration | Minimum peak altitude |
|---|---:|---:|
| Excellent | 7 h | 60° |
| Good | 4 h | 45° |
| Fair | 2 h | 30° |
| Limited | Other qualifying sessions | |

## Annual files

| File | Contents |
|---|---|
| `galactic_centre_samples.csv.gz` | UTC timestamp, offset-aware local timestamp, observing date, Sun and Moon altitude, Moon azimuth and illuminated fraction, Galactic Centre altitude and azimuth, Moon–Galactic Centre apparent angular separation. One row per UTC minute, including daytime and below-horizon positions. |
| `galactic_centre_events.csv` | Observing date, event name, measured field, direction, limit where applicable, UTC and local timestamps, measured value. Includes twilight, lunar horizon crossings, Galactic Centre rise/set and upper transit, 20°, 30°, 45°, 60° and 75° crossings, and extrema used to resolve policy changes. An absent crossing has no event row. |
| `solar_dark_windows.csv` | Observing date, start/end timestamps in UTC and local time, elapsed minutes at the configured solar cutoff. |
| `sun_twilight.csv` | Same-day civil, nautical and astronomical dawn and dusk, plus each actual following dawn. Missing events are blank. |
| `moon_phase.csv` | Calendar date, Moon phase index on the existing 0–28 scale and actual illuminated fraction, both evaluated at local noon. |
| `moonrise_moonset.csv` | Calendar date and local rise/set times. Missing events are blank. |
| `moon_dark_windows.csv` | Solar-darkness interval fields, midpoint lunar illuminated fraction and lunar policy. |
| `milky_way_windows.csv` | Interval fields, maximum altitude and its UTC/local instant, start/end azimuths, peak-time lunar altitude, illuminated fraction and separation, lunar policy, altitude classification and session rating. |
| `milky_way_monthly_summary.csv` | Month, session count, excellent-session count, highest altitude and excellent-altitude count. |
| `galactic_centre_policy.json` | Effective solar cutoff, lunar horizon and rule, minimum parent duration, lunar illumination cutoff and both Galactic Centre altitude thresholds. |

The minute samples are offered as a standalone download and are not loaded by
the existing browser charts. A compact heatmap or nightly browser payload can
be generated from these samples and events when the interface is redesigned.

## Reproduce and stage

Run from the repository root with the project and PDF renderer installed.

```bash
astro-almanac fetch --year 2026 --site se_qld --config-dir config
astro-almanac annual-release --year 2026 --sites all --sections all
python scripts/verify_galactic_centre.py --year 2026 --report output/galactic-centre-2026-independent.json
astro-almanac release --years 2026 --sites all --dest output/staged-2026-galactic-centre
astro-almanac release-check --dest output/staged-2026-galactic-centre
```

Use the chosen year in each command to stage another edition. Reuse the shared
DE440s and Hipparcos source files. Annual release assembles the local HTML and
field PDFs after validation. The separate release command packages those
artifacts into the chosen staging path. Neither command deploys.

To change observing thresholds, edit `config/almanac.yaml` and rerun the
annual command without `--force`. The engine hashes configuration, source
files, calculation code and dataset contents. It reuses the unchanged minute
grid and events and regenerates the affected intervals, recommendations and
views. Astropy sections also track the contents of the local IERS table.
A partial build can leave dependent outputs pending. Validation blocks
release when those outputs, their provenance or the rendered edition are
outdated. The staged tree’s SHA-256 manifest is checked again by
`release-check`.

Release validation checks sample times and coverage, physical ranges, event
locations and thresholds, interval containment and elapsed durations, peak
altitudes, monthly totals and recommendations. Interval checks include
endpoints, minute-grid samples, enclosed extrema, and times around lunar
constraint crossings. The independent comparison uses Astropy/ERFA with the
same DE440s input and zero pressure. Its pre-set tolerances are 0.003° for
altitude and separation, 0.02° for azimuth, 0.0001 for illuminated fraction and
two seconds for event times. The remaining numerical differences reflect
Earth-orientation inputs and apparent-position and search implementations.
At or above 85° altitude, the comparison uses angular separation between
the two sky positions with a 0.003° limit. It records raw azimuth differences
as diagnostics for those samples. The independent check records
when the bundled IERS table uses predictions and rejects dates outside the
table. [Astropy horizontal coordinates](https://docs.astropy.org/en/stable/api/astropy.coordinates.AltAz.html)

## Observing planner

The planner’s annual render writes a compressed heatmap and twelve compressed
monthly payloads under each applicable edition’s `galactic-centre/` directory.
The annual payload holds ten-minute display samples, published session
boundaries, refined altitude maxima, the effective policy and the hashes of
the authoritative inputs. Monthly payloads hold the original one-minute values
and refined events. The browser loads the selected month and caches it for
further visits. Personal preferences can load the remaining months to update
the year and recommendations. Default sessions use the published intervals.

The annual foreground uses the evening date and a local clock axis. Nightly
selection uses the UTC minute grid and converts each instant to the location’s
local time, including both occurrences of a repeated hour. Exact-time sky
links include the UTC offset. The planner address records the evening date
and the selected instant in UTC, so it restores either occurrence of a repeated
hour on reload. Browser history records changes of night. A planner link for the morning after 31 December
can explicitly select the originating edition’s existing boundary samples.
Live sky charts use the edition for the current local calendar year.

The nightly chart’s twilight changes use the published refined events. For
custom thresholds without a published crossing, the planner interpolates
between adjacent samples and considers intervening refined extrema. In the
2027 comparison across the three locations, sampled custom 35° crossings
differed from the direct Skyfield altitude by at most 0.000071°. Sampled
crossings at 27% lunar illumination differed by at most 0.00000001 in
illuminated fraction. These checks describe the sampled thresholds and dates.

The full sky chart and the three compact previews share the same JavaScript
renderer, catalogue, orientation model and NASA texture. The planner’s page,
its static presentation data and the source code are tracked by the HTML
render and release manifests. To refresh the HTML in a validated checkout
while keeping its existing sky data, use `astro-almanac render --year 2027
--site se_qld --format html --reuse-sky` and the equivalent command for each
location. The field PDF is rebuilt through its existing command when the
release’s render freshness checks require it.
