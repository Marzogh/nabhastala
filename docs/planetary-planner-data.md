# Planetary observing planner data

The published 2026 and 2027 editions cover South East Queensland (`Australia/Brisbane`), Southern
Tasmania (`Australia/Hobart`), and the Malabar Coast (`Asia/Kolkata`).
The generator can build other years when the source ephemerides cover them.
The planetary curves, satellite tracks and GRS forecasts are static files.
The existing CSVs, legacy calendar-day meanings, database schema, DE440s
kernel and Galactic Centre generator remain intact.

## Planner and sky chart

Open **Planets** in any edition with the complete planetary and satellite
datasets. Both the planner and the sky chart read the edition’s local
data files. Choose Jupiter or Saturn in the sky chart to see its calculated
appearance at the selected time. The images use historical spacecraft
textures with the published apparent diameters, pole angle and latitudes.
When the geometry is unavailable, the sky chart displays its archival image.
A missing Great Red Spot forecast leaves Jupiter’s banded globe available.

The eyepiece scales objects from the optical field diameter. The larger
portrait shows the same render at a readable size. The Great Red Spot uses
the published projected east and north offsets, and Saturn’s ring opening
uses the signed sub-observer latitude. See Sources & Disclaimers for credits
and limitations.

To refresh the HTML using cached scientific outputs and sky data, run
`nabhastala render --year 2027 --site se_qld --format html --reuse-sky`.
Use the normal [annual release workflow](ANNUAL_WORKFLOW.md) to verify and
stage the intended editions.

## Build and scientific conventions

Build from a checkout with the normal populated DE440s source cache.

```sh
nabhastala build --year 2027 --site se_qld --sections planetary_nights --skip-db
nabhastala build --year 2027 --site se_qld --sections jupiter_grs --skip-db
nabhastala validate --year 2027 --site se_qld
python scripts/audit_planetary_planner.py --year 2027
```

Repeat the build and validation commands for `southern_tasmania` and
`malabar_coast`. The first command produces planetary tracks and nightly
summaries. The second builds any missing lunar-system geometry and then the
GRS forecast. Each stage is independently fingerprinted. Updating
`config/jupiter_grs.yaml` only makes the GRS stage stale. The planner datasets
are optional for older editions. An edition with any of the new stage's
outputs must have the complete current set for validation. The standard
render and release commands publish the new files under the edition's
`data/` directory.

All instants are UTC-based. Observing date is the local date on which the
night starts at noon. The next local noon ends coverage for that night.
The edition starts at noon on 1 January and runs to noon on 1 January of
the following year, covering the morning after 31 December. UTC elapsed
time is used for intervals and sample grids. Local timestamps include the
actual UTC offset, including both occurrences of a repeated hour. Zenith
distances and azimuths are airless and topocentric. Azimuth is degrees
eastward from true north. Dates are ISO 8601. Numeric missing values are
blank in CSV or null in JSON.

## Planetary files

The new tracks use the same Skyfield apparent positions, DE440s center
selection, and magnitude model as the full sky chart. That chart's hourly
coordinates are useful for display. The data here is computed directly
from DE440s because contacts, altitude maxima and the finer samples require
additional instants. The legacy Astropy calendar-day CSVs remain separate.
The monthly almanac uses the new observing-night summary when present.

- `planet_observing_nights.csv` contains one row per evening date and
  planet. `above_horizon_seconds` counts seconds with the geometric
  center above 0°. `criteria_seconds` requires the same and the Sun at or
  below −4°. `maximum_time_*` and `maximum_altitude_deg` describe the
  unconstrained maximum over the noon-to-noon span. `best_time_*` and
  `best_altitude_deg` describe the greatest altitude within the applicable
  observing intervals, with solar altitude, twilight, elongation,
  apparent visual magnitude and approximate relative airmass at that time.
  An unconstrained maximum can occur at the noon boundary. A missing
  best time means no interval met the geometric criteria.
- `planet_observing_events.csv` lists `rise`, `set`, `upper_transit` and
  `local_altitude_maximum`, with all five planetary quantities and the
  three Sun/Moon quantities listed below. Rise and set here are 0° airless
  center crossings. The existing daily ephemeris continues to use its
  standard apparent horizon conventions. Upper transit is the increasing
  zero crossing of apparent local hour angle. Maximum altitude is
  optimized separately and can fall at a different instant. Candidate
  roots and peaks are bracketed on the UTC grid and refined by direct
  ephemeris evaluations down to a 0.1-second search bracket.
- `planet_observing_intervals.csv` lists separate `above_horizon` and
  `altitude_criteria` windows for each planet and evening date. Timestamps
  mark geometric contacts or the edge of the observing-night span.
- `planetary-nights-index.json.gz` supplies annual summaries as row arrays
  keyed by `summary_fields`, the region, edition, timezone, criteria
  and the list of available monthly payloads.
- `planetary-nights-MM.json.gz` contains parallel `times`, `common`,
  and `planets[planet]` arrays at five-minute UTC spacing. The three
  order arrays `time_fields`, `common_fields` and `planet_fields` name
  their columns. Times carry UTC, offset-local timestamp and observing
  date. Common values are solar altitude, lunar altitude and illuminated
  fraction from 0 to 1. Planet values are altitude, azimuth, solar
  elongation, V magnitude and angular separation from the Moon. Use the
  refined `events` and `intervals` for geometric contacts and peaks.
  Plot directions with angle wrapping at north. Preserve the month split
  when interpolating across midnight or loading the next file.

Twilight categories use 0°, −6°, −12° and −18° solar-center altitude.
The labels are `daylight`, `civil`, `nautical`, `astronomical` and
`darkness`. Altitude ratings retain the existing configured thresholds of
25° and 45° with the existing intermediate and low categories. These are
altitude ratings only. They do not model weather, terrain, sky brightness,
extinction, equipment, or visual detectability. Airmass is Kasten and
Young's standard atmosphere approximation applied to the airless angle
above 0°. It is particularly sensitive to altitude near the horizon.
[Kasten and Young (1989)](https://doi.org/10.1364/AO.28.004735)

## Jupiter and Saturn satellite files

`satellite-systems.json` describes the schemas, the angle and offset
conventions, expected monthly files, source IDs and raw response hashes.
`satellite-jupiter-MM.json.gz` and `satellite-saturn-MM.json.gz` each
contain the parent array and one array per satellite, including the
closing sample. Row `i` is `start_utc + i * step_seconds` with 600-second
cadence. Convert that instant to the index's IANA timezone for a local
timestamp. Track coordinates are available in daylight and below the
horizon. Sky conditions and whether the parent meets the altitude
criteria are separate fields.

### JPL Horizons quantities

| Quantity | Meaning and use |
|---|---|
| 1 | Astrometric ICRF RA/Dec. This remains the legacy downloadable offset basis. |
| 2 | Airless apparent RA/Dec in Earth's equator and equinox of date. Used to verify both apparent differential offsets. |
| 4 | Airless apparent azimuth and elevation of the topocentric parent. |
| 6 | Apparent east and north offsets from the primary in arcseconds and a position angle. |
| 9 | Apparent visual magnitude and surface brightness. Only magnitude is exported. |
| 10 | Percent of the parent disc illuminated. |
| 12 | Satellite-center separation plus a limb-to-limb visibility code. It accounts for light time and uses equatorial radii. |
| 13 | Equatorial angular diameter in arcseconds. |
| 14, 15 | Observer and Sun sub-longitude and planetodetic latitude, in degrees. Jovian longitude is System III west-positive. |
| 16, 17 | Subsolar and north-pole position angles eastward from north. |
| 20, 21, 24 | Range in AU, one-way down-leg light time in minutes and Sun-target-observer phase angle. |

The apparent east and north offsets stay in the scientific frame. For
north-up/east-left, draw east on the left and north upward. Inverted or
mirrored telescope modes change only the presentation transform. Interpolate
east and north independently between neighboring samples. Do not interpolate
visibility codes or treat a minute-by-minute slider as a new ephemeris.
Linearly interpolated angular fields that wrap must first be unwrapped.
The range difference is positive for the more distant satellite. Event
classification uses the Horizons visibility code and does not infer depth
from a projected position. The old annual strip chart still uses its
original astrometric offsets. Its JSON now carries `dra_arcsec` and
`ddec_arcsec` and loads only when approached on the page.

The parent row includes equatorial and apparent polar diameters. The
polar diameter is derived from the 1-bar reference spheroid and converted
planetocentric sub-observer latitude. The pole position angle orients
the apparent disc. The solar subpoint, phase and solar position angle
describe illumination. For Saturn, the signed ring opening is the
planetocentric sub-observer latitude `B`. The ring ellipse minor to
major radius ratio is `abs(sin(B))` and its major-axis position angle
is the pole angle plus 90° modulo 180°. The near half projects south
of the apparent equator when `B > 0` and north when `B < 0`. The
index provides C, B, and A ring edges in kilometres.
[JPL Horizons observer quantities](https://ssd.jpl.nasa.gov/horizons/manual.html)
· [NASA 1-bar radii](https://lambda.gsfc.nasa.gov/product/wmap/dr4/pub_papers/sevenyear/calibrators/wmap_7yr_calibrators.pdf)
· [NASA ring radii](https://nssdc.gsfc.nasa.gov/planetary/factsheet/satringfact.html)

Horizons sources are cached separately from the legacy queries under
`output/_sources/horizons/apparent/`. The cache key covers the endpoint,
query schema, observer coordinates and elevation, target, quantities,
cadence, coverage or discrete epochs, and the output flags. The exported
metadata records the requests, JPL source model strings, and response SHA-256
hashes. Further builds reuse the same raw responses.

### Satellite contacts

`satellite_events.csv` and `satellite-events.json.gz` carry equivalent
event rows. Horizons code changes and close disc or shadow approaches are
checked at one-minute intervals using separate, cached Horizons requests.
An exported `horizons_visibility_code` event gives the enclosing UTC
minute bracket at each contact and its midpoint as the estimate. The
events are planet-disc `transit` and `occultation`, `umbral_eclipse`
(partial or total), and the nested `total_eclipse` interval. Codes can
represent both eclipse and occultation at once. Year-edge clips have a
`coverage` boundary and no contact bracket. Very short grazes between
reference times may be missed. These are JPL radius-convention contacts,
which differ from almanacs that use crossing of the satellite center.

`shadow_axis_transit` is a separate event for Io, Europa and Ganymede. The model casts
the central ray from the moon away from the Sun to Jupiter's visible
oblate reference surface, using apparent sky positions and the range
difference. It refines the crossing of that ray using interpolation
between Horizons samples. The reported times are model estimates, with
additional uncertainty from the ephemeris sampling, timing of the shadow
ray and Jupiter's adopted limb. They describe axis crossings. Umbra and penumbra edges require a separate model. A trial Callisto egress disagreed with an independent
April prediction by almost six minutes. Callisto and Saturn shadow
contacts, Saturn ring occultations and moon mutual events are marked
unsupported in the metadata. Event rows give
UTC and local estimates plus observing circumstances at the midpoint.
For visibility throughout an event, intersect its span with the parent
planet's refined observing intervals.

## Jupiter Great Red Spot

`jupiter-grs.json.gz` contains the model and its hash, status, a 10-minute
track with `track_fields`, central-meridian crossings, and three kinds
of interval. The separate `jupiter_grs_events.csv` and
`jupiter_grs_intervals.csv` expose the same events and intervals for
independent analysis. `earth_facing` describes the visible hemisphere,
`near_meridian` adds the configurable longitude cutoff, and
`near_meridian_meets_altitude_criteria` also requires Jupiter to meet the
geometric observing criteria for the location. The projected center
uses the model's representative planetodetic latitude. It does not
describe the storm's size or shape.

Horizons quantity 14 already reports the apparent central meridian in
System III. The System II conversion applies the published difference
between rotational phases at the light-time-retarded TDB epoch
using quantity 21. Light time is not subtracted again from the
reported meridian. The spot uses the shortest signed west-positive
displacement from the meridian, and meridian roots exclude the
far-side longitude wrap. [NASA PDS longitude systems](https://pds-atmospheres.nmsu.edu/education_and_outreach/encyclopedia/longitude.htm)

The adopted model uses the published 91.0° west-positive System II
reference on 1 June 2026 and 1.75°/mean calendar month drift.
The local forecast cap ends at 00:00 UTC on 1 June 2027. Only January
through the end of May is covered in the 2027 edition. Forecast accuracy
is limited by real motion of the storm. A different measured longitude
shifts the crossing by about 1.65 minutes per degree. Outside the valid
range, the central meridian remains available and the spot position
and forecast are withheld. A missing model is also reported explicitly.
[Sky & Telescope reference forecast](https://skyandtelescope.org/stargazing-and-observing/interactive-stargazing-tools/transit-times-of-jupiters-great-red-spot/)

## Independent checks

The audit script compares Skyfield to Astropy at 1,260 instants, including
planetary risings and four local times per month at each location.
Maximum directional difference using DE440s in both libraries was
0.00160°. The maximum against the legacy built-in Astropy calculation
was 0.01331°. Astropy used mean polar motion for dates beyond its
bundled prediction table. The compared methods should retain separate
provenance. Refined upper transits agreed with Skyfield's separate meridian
search within 0.037 seconds for the sampled cases. Magnitudes for all seven
planets agreed with the published sky-chart model to its 0.00001-mag
rounding. Jupiter and Saturn magnitudes differed from Horizons by at most
0.0021 mag in the sampled comparisons.

The satellite audit checks 43,260 one-minute positions across the three
sites and ten moons. Maximum two-dimensional error from linear
interpolation was 0.01078 arcseconds overall and 0.00510 arcseconds
for Enceladus. These are tested sample errors, separate from the quality
of Horizons underlying ephemerides. For apparent coordinate sign and
precision, quantity 6 is also checked against differencing apparent
quantity 2 over the annual track. The maximum 2027 discrepancy was
0.000765 arcseconds. All 58 sampled contact transitions reproduced the
independently queried one-minute brackets.

Jovian shadow-axis estimates are checked against independent published
February and April 2027 predictions using JPL DE431, jup365 and a flattened
disc. The 18 supported shadow-axis contacts compared here differed
by at most 151 seconds. The independent GRS check uses Project Pluto's
approximate System II calculation with the same spot longitude and drift.
The largest differences across the three editions were 2.82° in central
meridian and 247.1 seconds over 1,095 site-specific transit comparisons. For the
published David Astro example on 1 June 2026, the worked prediction
gives System II central meridian 307.6° at 06:00 UTC and a transit near
09:57 UTC. The Horizons-based implementation gave 305.924° and
10:00:10 UTC, a difference of about three minutes at transit. The
comparison checks the longitude system and light-time convention. It
does not bound variations in the real storm.
[February shadow predictions](https://occult.alokm.com/jupiter-moons-2027-02)
· [April shadow predictions](https://occult.alokm.com/jupiter-moons-2027-04)
· [Project Pluto formula](https://www.projectpluto.com/grs_form.htm)
· [David Astro worked example](https://tools.davidastro.com/en/tools/jupiter-grs-transit-calculator)
