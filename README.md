# नभस्तल — Nabhastala

**त्रिषु दिगन्तेष्वेकं नभः (Triṣu diganteṣv ekaṃ nabhaḥ)**
**One sky at three horizons.**

Local, reproducible annual astronomy and astrophotography almanac generator.

Nabhastala is being developed as a static field almanac published independently
and linked from Chips’nCode. The Python distribution retains the technical name
`personal-astro-almanac`. See the
[annual workflow](docs/ANNUAL_WORKFLOW.md) for build and review commands.

## What it does

Generates a full-year observing and imaging dataset for a configured site,
persists the established datasets to PostgreSQL, and renders annual, monthly,
interactive sky-chart and PDF outputs. The local annual build includes rise,
upper-transit and set events for the Sun, Moon, seven planets and 177
Hipparcos stars of magnitude 3 or brighter.

## Milestone status

- 0: project skeleton
- 1: Sun/Moon/dark windows
- 2: Milky Way planner
- 3: planetary visibility
- 4: Jupiter/Saturn moon offsets + charts
- 5: minor planets + comet catalog/opportunities
- 6: lunar occultation import/scoring
- 7: meteor shower local-usefulness scoring
- 8: annual index + monthly pages + validation report
- 9: PDF render
- 10-15: DB hardening, reproducibility manifest, portability scaffolding, API-readiness, CI workflow

## Install and open the almanac

Follow the [macOS installation and January rebuild guide](docs/ANNUAL_WORKFLOW.md).
Once installed, run:

```bash
nabhastala edition --year 2027
nabhastala view --year 2027
```

## Developer setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .[dev]
```

Run the baseline test suite from the repository root:

```bash
python -m pytest
```

## Database

Set a PostgreSQL URL (required for build):

```bash
export PAA_DATABASE_URL='postgresql://postgres:postgres@localhost:55432/astro'
nabhastala db-init
nabhastala db-check
```

You can run PostgreSQL quickly with Docker:

```bash
docker compose up -d postgres
```

## Main workflow

```bash
nabhastala init-config --output config
nabhastala fetch --year 2027 --site se_qld --config-dir config
nabhastala import-occult --year 2027 --site se_qld --file /path/to/occult_export.csv
nabhastala build --year 2027 --site se_qld --config-dir config
nabhastala render --year 2027 --site se_qld --format html
nabhastala render --year 2027 --site se_qld --format pdf
nabhastala release --years 2027 --sites se_qld --dest output/site
nabhastala view --year 2027 --root output/site
```

Outputs:

- `output/<site>/<year>/data/*.csv`
- `output/<site>/<year>/data/daily_ephemeris.csv.gz`
- `output/<site>/<year>/charts/*`
- `output/<site>/<year>/almanac.html`
- `output/pdf/nabhastala-<year>-<site-slug>-field-edition.pdf`
- `output/<site>/<year>/months/*.html`
- `output/<site>/<year>/logs/validation_report.md`
- `output/<site>/<year>/logs/run_manifest.json`

The fetch command downloads DE440s and the Hipparcos catalogue once into
`output/_sources/occultations/`. Later annual builds use those cached files and query JPL Horizons when a required response is missing from its cache. The full `daily_ephemeris.csv` remains in
the local edition. Public releases contain only its deterministic gzip copy.

The PDF is a dedicated A4 field edition. It contains annual priorities, a
technical Galactic Centre time chart and concise monthly planning sheets; full
daily and satellite tables remain in the HTML and CSV edition.

See [Galactic Centre data and validation](docs/galactic-centre-data.md) for the
observing policy, annual datasets and local staging workflow.

## Reviewed GitHub Pages release

Publishing never recalculates astronomy data. After reviewing and validating
the local HTML, CSV and PDF editions, assemble the exact static release tree:

```bash
nabhastala release --years 2026 --sites all --dest site
nabhastala release-check --dest site
```

The command writes stable routes below `site/sites/<site-slug>/<year>/`, copies
the curated PDFs to `site/downloads/`, creates the sitemap and release manifest,
and excludes caches and logs. The committed `site/` directory is the only input
to the GitHub Pages deployment workflow. The public site is
`https://chipsncode.com/nabhastala/`; the repository's standard
`marzogh.github.io/nabhastala/` address redirects there.

Existing `output/<year>/` trees are supported as read-only legacy inputs. New
commands never write to the legacy layout.

## API (read-only)

Run locally:

```bash
uvicorn paa.api.read_api:app --reload
```

Endpoints:

- `GET /health`
- `GET /runs`
- `GET /meteor-showers/{run_id}`
