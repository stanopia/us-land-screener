# CLAUDE.md — Kaufman County raw-land screener

A one-county, batch-run demo for a land-entitlement firm. It filters, excludes,
scores, and grades vacant/ag parcels in Kaufman County, TX (FIPS 48257), then
produces a map, a top-50 CSV, a one-page PDF, and a funnel summary. It is a
demo, not a product: no server, database, users, or schedule.

## Milestone-gate rule (read first)

- Work proceeds milestone by milestone (M0–M8). **After each milestone: run that
  milestone's verification, then stop and report** what you did, what passed, and
  what you are unsure about. Do **not** start the next milestone until told to.
- When you reach a `[NEEDS DECISION]`, **stop and ask**. Never resolve one
  yourself. Open decisions are listed at the bottom of this file.
- One commit per milestone, message prefixed `M<n>:`.

## Conventions

- **Python 3.12**, managed with `uv`. Console script: `parcels`
  (`uv run parcels <cmd>`). Commands: check-data, profile, filter, enrich,
  score, export, run.
- **Runtime deps, exactly these**: geopandas>=1.0 (pyogrio engine, shapely>=2),
  pandas, numpy, rasterio, rasterstats, folium, matplotlib, reportlab, requests,
  pyyaml, typer, plus pyarrow (for the GeoParquet cache). Dev: pytest.
- **Working CRS is EPSG:32138 (meters)** for all vector work. Areas/distances are
  computed there and converted to acres and miles for output. `gis_acres` comes
  from geometry, never from `legal_acres`.
- **All constants live in `config.yaml`** — every threshold, weight, cutoff,
  regex, code list, and raw path/glob. No magic numbers in code.
- **Sub-score functions are pure** (numbers in, number out; no I/O) so they test
  offline.
- **Units**: `pct_floodplain` and `tract_growth_pct` are 0–100; `mean_slope_pct`
  is percent; distances are miles.

### Determinism

- Every stage sorts by `prop_id` before writing.
- Ranking: full-precision score **desc**, then `gis_acres` **desc**, then
  `prop_id` **asc** (the last key only so ties are stable).
- CSV sub-scores and total are written to 2 decimals; the six sub-scores sum to
  the total within 0.1.
- `flags` is a sorted list joined with `;`.
- CSV column names are the DATA MODEL field names.

### Files

- Interim (`data/interim/`): `parcels_clean.parquet`, `filtered.parquet`
  (all use+acreage survivors, with `excluded` + `exclusion_reason`),
  `funnel.json`, `enriched.parquet`, `scored.parquet`, `acs_<vintage>.json`.
- `.gitignore` covers `data/` and `out/`. **Owner names and mailing addresses
  must never be committed.**

### Tests

- pytest on small synthetic fixtures in `tests/fixtures/`.
- `tests/conftest.py` has an autouse fixture that monkeypatches `socket.socket`
  to raise, so any network use fails a test. No pytest-socket dependency.

## Guardrails

- Build only what is in scope. **Never build**: comps/valuation beyond % of
  appraised value; owner contact lookup / skip tracing / outreach; tree or land
  cover; multi-county logic; utilities/zoning/school districts/MUD/wetlands/
  pipelines/soils; adjacent same-owner assemblage; true ETJ boundaries;
  Kepler.gl; a web app / hosting / database / auth / scheduling / auto data
  refresh; scripted downloads; PDFs for any parcel other than #1; weight tuning
  or ML.
- **No new dependencies without asking.** pyarrow is the only pre-approved
  addition.
- **No unrelated refactors.** Don't rewrite files a milestone didn't ask for.
  Don't delete or weaken tests to get a pass.
- **Do not change** config thresholds, weights, grade cutoffs, the value floor,
  or the gov-owner regex to make a check pass or to make the top 50 look better.
- **Do not tune timing knobs silently.** If a check fails, report the failure.
- **Never invent a field mapping.** If `profile` shows a field missing or mostly
  null, report it.
- **Treat `data/raw/` as read-only.** Never delete or modify raw files (the M1
  move-and-restore check is the only exception). Never commit anything under
  `data/` or `out/`.
- **No network anywhere except the ACS fetch in `acs.py`.** None in tests, none
  in the PDF.
- **Surface bad data as flags** plus the vintage printed on outputs. Never use
  silent defaults.
- **Do not mark manual checks as passed** (Chrome console errors, PDF
  legibility, the top-10 satellite review). Those are Stan's.
- Time budget 6–8 h total. If trending over, stop and propose cuts in the SPEC's
  order (1: flood/road map toggle layers; 2: PDF sub-score bars; 3: ACS API,
  swapped for a hand-downloaded table). Never cut on your own.

## Open decisions (`[NEEDS DECISION]`) — resolve with Stan, never self-answer

- **D1** linter/formatter — is ruff (dev-only) approved? (not added yet)
- **D2** Census API key — keyless calls, or a key from an env var?
- **D3** which state land-use codes count as "exempt" for `gov_owner`?
- **D4** duplicate polygons with different attribute rows — which record survives?
- **D5** `hold_years` reference date — run date, a config `as_of`, or Jan 1 of `tax_year`?
- **D6** distances from parcel boundary or representative point? `inside_city` =
  rep-point-within or any-intersection?
- **D7** null `mail_state` — treat as "not TX" (6 pts), or 0 pts + a flag?
- **D8** tract base-year population 0/null — growth scored 0 with a flag, or other?
- **D9** null/zero `mkt_value` — treated as `value_suspect`, or its own flag?
- **D10** map "self-contained" — inline Leaflet (offline), or CDN assets + online tiles?
- **D11** flag names beyond `no_acq_date` and `value_suspect` — propose in the M2 report.
- **D12** does `run` always recompute from `data/raw`, or reuse interim parquet when present?
