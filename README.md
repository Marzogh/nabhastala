# नभस्तल — Nabhastala

**त्रिषु दिगन्तेष्वेकं नभः (Triṣu diganteṣv ekaṃ nabhaḥ)**
**One sky at three horizons.**

Nabhastala builds annual observing almanacs for South East Queensland, Southern
Tasmania and the Malabar Coast. It produces annual and monthly guides, a live
and fixed-time sky chart, a Galactic Centre observing planner, downloadable
datasets and A4 field PDFs. The Python distribution and terminal command
are both named `nabhastala`.

- [Published almanac](https://chipsncode.com/nabhastala/)
- [Galactic Centre datasets and validation](docs/galactic-centre-data.md)
- [Planetary and satellite datasets](docs/planetary-planner-data.md)

## Build and review locally on a Mac

Follow the [installation guide](docs/ANNUAL_WORKFLOW.md#install-on-a-mac) once.
To use this checkout’s configuration, source caches and generated files, run
from its root with the project environment active.

```bash
nabhastala edition --year 2026 --data-dir "$PWD" --force
nabhastala edition --year 2027 --data-dir "$PWD" --force
nabhastala view --year 2027 --data-dir "$PWD"
```

Run one edition at a time in a shared workspace. Start 2027 after 2026 reports
that it is ready for review. The 2027 build retains the checked 2026 edition.
Leave out `--force` for routine builds that reuse current datasets and
recalculate sections with changed inputs. Omit `--data-dir` to use the default
macOS workspace at `~/Library/Application Support/Nabhastala`.

The edition command runs locally for all three locations with no PostgreSQL
requirement. It prints the build log path under `output/logs/` and assembles
the review site at `output/review/`. New cache entries may require downloads
from the source services. The completed build is ready to inspect locally.

If assembly fails after the datasets and rendered pages pass validation, retry
assembly using the [lower-level release command](docs/ANNUAL_WORKFLOW.md#assemble-the-reviewed-website).
Use `--dest output/review` to stage locally. Include all years you intend to
review, or use `--retain output/review` to carry forward another year from an
existing validated review tree.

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

To write the legacy database tables, configure PostgreSQL before using the
lower-level `build` command. Use `build --skip-db` for file-only builds.

```bash
export PAA_DATABASE_URL='postgresql://postgres:postgres@localhost:55432/astro'
nabhastala db-init
nabhastala db-check
```

You can run PostgreSQL quickly with Docker:

```bash
docker compose up -d postgres
```

## Build a single location from the repository

```bash
nabhastala init-config --output config
nabhastala fetch --year 2027 --site se_qld --config-dir config
nabhastala import-occult --year 2027 --site se_qld --file /path/to/occult_export.csv
nabhastala build --year 2027 --site se_qld --skip-db --config-dir config
nabhastala render --year 2027 --site se_qld --format pdf
nabhastala render --year 2027 --site se_qld --format html
nabhastala release --years 2027 --sites se_qld --dest output/site
nabhastala view --year 2027 --root output/site
```

### Local output

- `output/<site>/<year>/data/*.csv`
- `output/<site>/<year>/data/daily_ephemeris.csv.gz`
- `output/<site>/<year>/charts/*`
- `output/<site>/<year>/almanac.html`
- `output/pdf/nabhastala-<year>-<site-slug>-field-edition.pdf`
- `output/<site>/<year>/months/*.html`
- `output/<site>/<year>/logs/validation_report.md`
- `output/<site>/<year>/logs/run_manifest.json`

The fetch command downloads DE440s and the Hipparcos catalogue once into
`output/_sources/occultations/`. Later annual builds reuse those files and
query JPL Horizons when a required response is missing from its cache. The full `daily_ephemeris.csv` remains in
the local edition. Public releases contain only its deterministic gzip copy.

Render PDFs before HTML so the Annual and Data library pages link to every
available edition. Each build creates the colour Atlas and a red-on-black
screen edition (`-red-light.pdf`) with the Atlas cover. A configured cover
photograph also produces a photographic edition (`-photo.pdf`). Use the Atlas
for printing. PDF reader controls may still appear in other colours.

The PDF is a dedicated A4 field edition. It contains annual priorities, a
technical Galactic Centre time chart and concise monthly planning sheets. The
HTML and CSV editions include the full daily and satellite tables.

See [Galactic Centre data and validation](docs/galactic-centre-data.md) for the
observing policy, annual datasets and local staging workflow.

## Reviewed GitHub Pages release

Publishing never recalculates astronomy data. After reviewing and validating
the local HTML, CSV and PDF editions, assemble and check the static release.

```bash
nabhastala release --years 2026,2027 --sites all --dest site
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
