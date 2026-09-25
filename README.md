# Texas raw-land screener (`parcels`)

A batch-run land screener. For a Texas county it filters every vacant/ag parcel of
10–200 acres, applies three hard exclusions, scores survivors 0–100 on **ten
factors** (slope, road access, city proximity, tract growth, shape, owner signal,
wetlands, soils, tree canopy, plus a **value** factor — how under-appraised the
parcel is vs comparable nearby vacant land), grades them A/B/C, and produces a Folium
map, a top-50 CSV, a one-page PDF on the best parcel (with an illustrative offer at
30–40% of appraised value), and a funnel summary.

> **Status: any Texas county, ten-factor score (Phase 3).** Built as a Kaufman
> demo (M0–M8), generalized to any TX county (Phase 1), extended with three
> environmental factors (Phase 2) and an appraisal-peer value factor (Phase 3):
> `parcels fetch --county <fips>` downloads every source, and all commands take
> `--county` (default `48257`, Kaufman). Outputs are namespaced under `out/<fips>/`.
> See `CLAUDE.md` for conventions and decisions (D1–D28 — the value factor is
> D25–D28), **Screen any Texas county** below, **Data caveats** for what the outputs
> flag, and **Manual checks before the demo** for the review steps that are yours.

## Install / run

```bash
uv sync                       # create the venv and install deps (Python 3.12)
uv run parcels --help         # list the commands
uv run parcels ui             # local dashboard in your browser (no terminal use after)
uv run pytest -q              # run the test suite (networking blocked, no side effects)
PARCELS_REGRESSION=1 uv run pytest -q tests/test_regression.py   # Kaufman byte-identical gate*
```

\* The regression test recomputes and overwrites `data/interim/48257/` and
`out/48257/top50.csv`, so it is opt-in behind `PARCELS_REGRESSION=1`; the default
`pytest` run leaves your outputs untouched.

## Install as a tool (run from any directory)

```bash
uv tool install --python 3.12 .            # `parcels` on your PATH; update later with `uv tool upgrade parcels`
# reproducible install pinned to uv.lock (byte-identical outputs are only guaranteed this way):
uv export --frozen --no-dev --no-emit-project --no-hashes -o /tmp/parcels-constraints.txt
uv tool install --python 3.12 -c /tmp/parcels-constraints.txt .
# pipx alternative (not lock-pinned): pipx install --python python3.12 .

parcels init ~/land-screener               # copy config.yaml + .streamlit/config.toml there to edit
cd ~/land-screener && parcels run --county 48467    # data/ and out/ are written here
parcels --root ~/land-screener freshness --county 48467   # or export PARCELS_ROOT=…
```

**Where config and outputs come from** (global options `--root`/`--config`/`--version` go **before** the command):

| | precedence |
|---|---|
| **config.yaml** | `--config` > `PARCELS_CONFIG` > walk up from cwd > the copy packaged with `parcels` |
| **workspace root** (`data/`, `out/`) | `--root` > `PARCELS_ROOT` > the found config's directory > cwd |

`--root` only chooses where data/outputs land — it never changes where config is
found. With no config anywhere, `parcels` uses its packaged default and prints a
one-line notice on stderr; `parcels init <dir>` copies an editable config there.
The pinned versions in `uv.lock` (geopandas/rasterio/pyogrio/shapely) install from
binary wheels that bundle GDAL/GEOS — no system libraries needed — but the
environment is ~600 MB; a bare `uv tool install .` resolves fresh versions, so use
the `-c` constraints recipe above for a reproducible env. Each workspace keeps its
own `data/cache/dem`.

Pipeline commands (each takes `--county <fips>`; default `48257`):

```bash
uv run parcels fetch          # download every raw source for a county (network)
uv run parcels check-data     # verify raw sources exist, load, and have a CRS
uv run parcels profile        # parcel count, vintage, per-field null rates
#   profile --source nfhl|roads   # schema + SFHA_TF / HSYS presence checks
#   profile --rows N --schema     # partial read; always dump the raw schema
uv run parcels filter         # clean, use/acreage filter, exclusions, funnel
uv run parcels enrich         # slope, distances, tract growth, shape, owner
uv run parcels score          # sub-scores, total, grade, rank, offers, flags
uv run parcels export         # top-50 CSV, run summary, map, one-page PDF
uv run parcels run            # all stages in order (fetches first if raw is missing)
#   run --fresh                # ignore interim cache; recompute every stage
#   run --refetch              # re-download every raw source, then recompute (P4-M3)
uv run parcels schedule       # generate a launchd/cron auto-refresh schedule (installs nothing)
uv run parcels init <dir>     # scaffold a workspace (config.yaml + .streamlit) outside the repo
uv run parcels outreach       # owner mailing-list CSV for the top owners (PII; public roll only)
#   outreach --top N           # export the top N owners instead of the configured default
uv run parcels freshness      # per-source data vintage + download-age warnings (advisory, offline)
#   freshness --as-of DATE     # assess as of YYYY-MM-DD instead of today
uv run parcels ui             # launch the local dashboard (Streamlit)
```

`run` reuses interim parquet when present; `--fresh` forces a full recompute.

## Dashboard (no terminal needed)

`parcels ui` opens a local **Streamlit** dashboard in your browser: pick a Texas
county from the dropdown (all 254), click **Run screener** (it fetches the data
first if that county isn't downloaded yet, then runs the pipeline with per-stage
progress), and read the results — funnel with grade counts, the interactive map,
a sortable/filterable decision-focused top-50 table whose **`prop_id` links to the
county appraisal district record** (Kaufman → esearch.kaufman-cad.org; other counties
fall back to a web search until a template is added under `ui.cad_url_templates`),
data caveats in a collapsible panel (the same flags the CSV carries; the CSV keeps the
full column set), and **Download** buttons for the CSV and PDF. It's a thin shell over the same
pipeline the CLI runs (D19), so Kaufman stays byte-identical and no scoring changes.

**Double-click launch (macOS).** Double-click `Launch Parcels Screener.command`.
A small **Terminal window opens and stays open — that window is the server**;
leave it open while you use the app and close it (or press Ctrl-C) to quit. Your
browser opens automatically at `http://localhost:8501`.

- The launcher lives in the repo, so macOS won't quarantine it. (Only if you ever
  receive it from a zip/download would Gatekeeper prompt — then right-click →
  **Open** once. If Finder says it can't be executed, run
  `chmod +x "Launch Parcels Screener.command"` once.)
- Only one instance at a time (it uses port 8501 — close the other window first).
- **Don't click while a run is in progress** — a run is interrupted between stages.
- The **first run of a new county downloads ~1–2 GB** (DEM tiles) and can take
  10–30 minutes; already-fetched counties finish in well under a minute.
- Prefer a real app icon with no terminal window? Make an Automator **Application**
  ("Run Shell Script": `cd "/path/to/Kaufman Screener" && uv run parcels ui`) and
  keep it in your Dock. (Not committed — an Automator bundle is an opaque binary.)

## Screen any Texas county

```bash
uv run parcels run --county 48467      # Van Zandt: fetch (if needed) -> outputs in out/48467/
```

`fetch` acquires every source for a county into `data/raw/<fips>/`, clipped to the
parcels' bounding box + 6 mi: parcels from TxGIO StratMap (all 254 counties), FEMA
NFHL via ArcGIS REST, roads (TxDOT in Texas, national Census TIGER/Line per-county
elsewhere — chosen by `roads.source`, D36), USGS 3DEP DEM tiles (shared cache, hard-linked
per county), TIGER places/tracts, and the three Phase 2 environmental layers —
**wetlands** (USFWS NWI, tiled ArcGIS REST), **tree canopy** (MRLC NLCD via WCS,
a raster clip), and **soils** (USDA SSURGO via Soil Data Access, POST/SQL). A
`data/raw/<fips>/manifest.json` records the county name and per-source status; the
environmental sources are `optional` (a missing one WARNs, never fails a run, and
its factor scores half points with a flag). `fetch --only wetlands,canopy,soils`
re-fetches just those. Nothing but `acs.py` and `fetch.py` touches the network.

> **Data varies by county.** StratMap field *names* are consistent statewide, but
> some counties leave the land-use field (`STAT_LAND_`) blank (e.g. Van Zandt); the
> use filter then falls back to `imp_value == 0` and flags each row `imp_zero_fallback`.
> Run `profile --county <fips>` on a new county to see its null rates before trusting
> the funnel. A few counties may be absent from TxGIO — fall back to the county CAD
> or a commercial parcel source (Regrid).
The only network access anywhere is the ACS fetch in `acs.py`, cached under
`data/interim/acs_<vintage>.json`; once cached, `run` is fully offline. A full
`run` from cached raw data finishes in well under a minute.

## Screen a county outside Texas (bring your own parcels)

There is no free statewide parcel source outside Texas, so you supply the parcel
file; everything else (roads via national TIGER, NFHL, DEM, TIGER places/tracts,
ACS) is fetched automatically, and the working CRS is chosen per county (an NAD83
UTM zone from the parcels' extent).

```bash
parcels init ~/land            # scaffold a workspace (config.yaml)
# drop your county's parcel file into data/raw/<fips>/parcels/ (.gdb/.shp/.gpkg/.geojson)
parcels profile --county <fips>            # dumps the raw schema + name-match hints
# in config.yaml, fill field_map.file from that schema (a constant works, e.g. tax_year: {value: 2024});
# if the file uses its own land-use codes, edit filters.use_codes too
parcels run --county <fips>     # data/ + out/ land in the workspace
```

`parcels.source` is `auto` (TX → StratMap, elsewhere → your file). `field_map.file`
values are a source column, `null` (blank in outputs), or `{value: X}` (a constant).
Required: `prop_id, owner_name, mkt_value, imp_value, tax_year`. Owner PII in your
file is never committed (`out/` and `data/` are git-ignored).

## Outputs (`out/`, git-ignored)

| File | What |
|------|------|
| `out/top50.csv` | Ranked top 50 with all sub-scores, offers, flags, lat/lon, and a Google Maps link per parcel. |
| `out/map.html` | Self-contained Folium map: all parcels by grade, top 50 outlined + rank-labelled, popups with the ten sub-scores, toggle layers (flood, city, roads). |
| `out/parcel_01.pdf` | One-page brief for the best offer-able parcel: locator plot, stats, sub-score bars, illustrative offer with $/acre, vintage, disclaimer. |
| `out/run_summary.json` | Funnel stages, scored + per-grade counts, tax year, ACS window, and notes. |
| `out/owner_mailing_list.csv` | *(only after `parcels outreach`)* Mail-merge list of the top owners from the **public appraisal roll** — full mailing address plus `review_reason`/`dup_of_rank` aids. No skip tracing. |

**`out/` and `data/` are git-ignored.** Owner names and mailing addresses appear
in `top50.csv`, `map.html`, the PDF, and `owner_mailing_list.csv`; those are
deliverables for local review and are never committed. The mailing list adds the
full street address (the other outputs carry only owner + city/state), so treat
that file as the most sensitive and keep it off shared drives.

## Data freshness (advisory)

`parcels freshness` reports, per source, whether the data is old in two senses:
**download recency** (days since the raw files were fetched — from the fetch
manifest, else the newest file mtime, labelled approximate) and **data vintage**
(what the source represents: a config year or the SSURGO survey date). Anything it
can't date is reported as `unknown`, never silently assumed fresh. It reads only
local files + config (no network) and exits `0` when every source is within policy,
`1` when any source is stale/unknown, `2` on a usage error — so it can gate a
refresh script. The same summary appears in `run_summary.json` (`staleness`), the
`run`/`export` printout, and the dashboard banner.

Thresholds live in `config.yaml` under `staleness:` (per-source
`max_vintage_age_months` and a `download_max_age_days`) and are **advisory only** —
changing them never affects scoring, the funnel, or `top50.csv`. They are proposed
defaults; adjust them to your refresh cadence.

## Keeping data fresh (refetch + schedule)

`parcels run --refetch` re-downloads every raw source and recomputes the whole
pipeline on it (a plain `run` only fetches what's missing). Refetching the
byte-identical baseline county (48257) is refused unless you pass
`--allow-rebaseline`, since it would change the committed fixture.

`parcels schedule --county <fips>` writes an auto-refresh schedule into
`out/<fips>/schedule/` (gitignored): a wrapper that runs `freshness` and, **only
when it reports stale data**, `run --refetch`, plus a launchd plist and a cron
line. It **installs nothing** — `INSTALL.md` beside the files shows the one
`launchctl load` / `crontab` step to enable it yourself. Cadence lives in
`config.yaml` under `schedule:` (default weekly).

## Manual checks before the demo (Stan)

These are **not** automated and are **not** marked passed by the tooling.

### Top-10 satellite review (criterion 15)
1. Open `out/top50.csv`. For each of the **top 10** rows, open its `maps_url`
   (Google Maps) and switch to **satellite** view.
2. Record whether the parcel is (a) visibly **undeveloped raw land** and (b) has
   **road access** (fronts or adjoins a public road).
3. **At least 8 of 10** must be undeveloped raw land with road access.
4. Write a one-line note explaining **every miss** (e.g. "has a house",
   "landlocked", "already cleared/graded") **before** the demo is shown.

### Map (criterion 10)
Open `out/map.html` in Chrome with the DevTools console open. Confirm: no console
errors; the basemap loads (Esri street tiles; switch to Satellite via the
top-right control); the three-grade legend; clicking a top-50 parcel shows a
popup with all ten sub-scores; the flood/city/roads toggles work.

### PDF (criterion 11)
Open `out/parcel_01.pdf`. Confirm it is **one page** and the locator plot, stats
table, sub-score bars, offer range with $/acre, vintage, and illustrative-offer
line all fit **legibly**.

## Data caveats (surfaced as flags/notes, never silently defaulted)

- **No acquisition dates.** StratMap's `DATE_ACQ` is a constant snapshot
  (`20250101`) on every parcel, so the owner-hold sub-score is 0 for all and
  every row carries `no_acq_date` — uniform by design (D13), not a per-parcel
  anomaly. A real acquisition-date source would re-enable that component.
- **3-year growth window.** The keyless ACS Summary File has no 2020 5-year
  table, so tract growth is measured **2021→2024** (3 years) against the
  unchanged 25% "full" threshold (D15) — growth is intentionally a bit harder
  here. Set `CENSUS_API_KEY` and switch to the keyed API for the true 2020 base.
- **`value_suspect`.** Parcels with null/zero market value, or value/acre below
  the `$3,000` floor, are flagged and shown `n/a` for offers but stay ranked (D9).
- **Blank owner / parcel-id** on a few source rows are carried through as-is
  (visible in map popups); none are in the top 50.
- **Soils read near-"Very limited" in Blackland-clay counties.** Soils = the worse
  of the SSURGO septic and dwelling-foundation ratings (D23); in Kaufman ~97% of
  parcels are "Very limited" (≈0 soil points), so soils mostly rewards the sandy
  east and acts as a near-uniform drag elsewhere. A sandier county will spread more.
- **Wetlands counts vegetated types only.** Only NWI Emergent + Forested/Shrub
  (the §404 constraint) count — open-water ponds/riverine/lakes are excluded (D22);
  a parcel >50% vegetated wetland is grade-capped at C (`wetland_grade_cap`).
- **Missing environmental layer → half points.** If a county lacks a fetched
  wetlands/canopy/soils layer, that factor scores half (not 0) and the row is
  flagged `no_*_data` (D24) — a data gap must not read as bad land.
- **Value factor is a noisy lead-finder, not a valuation.** TX is non-disclosure,
  so there are no free sale comps; the value factor compares a parcel's appraised
  $/acre to the median of nearby comparable vacant parcels (D25–D28). A low ratio
  can mean a genuine bargain *or* land the appraiser marked down for real reasons.
  Fewer than 5 comparables (or an unusable own value) → half points + `no_comps`.
  On Kaufman the current leaders are appraised *above* their peers, so this factor
  reshuffles the ranking toward under-appraised land (the A count drops). A paid
  sales-comp source can be plugged into `valuation.SOURCES` later (D27).

## Data download checklist

> **All six sources are already in `data/raw/`** (fetched 2026-09-17). See
> `data/raw/PROVENANCE.md` for the exact URL/service, layer, bbox, and record
> count of each. The table below is the reference for re-fetching. Everything
> under `data/raw/` is **git-ignored** and never committed.

Three sources were direct downloads; the other three (parcels, NFHL, roads) were
pulled from REST services (the portals have no stable per-county file link):
- **parcels** via the TxGIO/TNRIS DataHub API (found the Kaufman resource, then
  downloaded the zip);
- **NFHL** and **roads** via their ArcGIS REST services, clipped to the county
  bbox + ~6 mi and (for roads) a trimmed field list.

Direct links marked **[confirmed]** return 200; portal links marked **[verify]**
are landing/search pages.

| # | Source | Folder | Link |
|---|--------|--------|------|
| 1 | StratMap Land Parcels (Kaufman) | `data/raw/parcels/` | TxGIO data hub — **[verify]** |
| 2 | FEMA NFHL county file | `data/raw/nfhl/` | FEMA MSC — **[verify]** |
| 3 | USGS 3DEP 1/3 arc-second DEM tile(s) | `data/raw/dem/` | **[confirmed]** (two tiles) |
| 4 | TxDOT Roadway Inventory | `data/raw/roads/` | TxDOT Open Data — **[verify]** |
| 5 | Census TIGER places | `data/raw/tiger_places/` | **[confirmed]** |
| 6 | Census TIGER tracts (2020) | `data/raw/tiger_tracts/` | **[confirmed]** |

### 1. StratMap Land Parcels — Kaufman — `data/raw/parcels/`  [verify]
- Portal: <https://data.geographic.texas.gov/> (TxGIO, formerly TNRIS).
  Search "Land Parcels", select **Kaufman County**, download the shapefile.
- Unzip so the `.shp` (and its `.dbf/.shx/.prj`) land directly in
  `data/raw/parcels/`.
- This is the source of appraisal attributes (owner, values, land-use, acreage).
  M1 `profile` maps its actual field names to the DATA MODEL names in
  `config.yaml`.

### 2. FEMA NFHL county file — `data/raw/nfhl/`  [verify]
- Portal: <https://msc.fema.gov/portal/advanceSearch> → **Search All Products**
  → State: Texas, County: **Kaufman** → **NFHL Data - County** (effective).
- Unzip and place the flood-hazard-area layer (`S_Fld_Haz_Ar`, with `SFHA_TF`)
  into `data/raw/nfhl/`. M1 confirms the `SFHA_TF` field is present.

### 3. USGS 3DEP 1/3 arc-second DEM — `data/raw/dem/`  [confirmed]
- The county bbox spans two 1°×1° tiles; download **both** GeoTIFFs into
  `data/raw/dem/`:
  - <https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/13/TIFF/current/n33w097/USGS_13_n33w097.tif>
  - <https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/13/TIFF/current/n33w096/USGS_13_n33w096.tif>
- Browse/verify at <https://apps.nationalmap.gov/downloader/> (product:
  "1/3 arc-second DEM"). M1 `check-data` confirms the tiles fully cover the
  county bbox and reports their native CRS (geographic degrees).

### 4. TxDOT Roadway Inventory — `data/raw/roads/`  [verify]
- Portal: <https://gis-txdot.opendata.arcgis.com/> → search **"Roadway
  Inventory"** → download the shapefile into `data/raw/roads/`.
- M1 reports whether a usable route-prefix field exists to tell IH/US/SH/FM from
  other public roads. If the TxDOT file is unworkable, OSM is the SPEC's named
  swap-in (Stan's call).

### 5. Census TIGER places — `data/raw/tiger_places/`  [confirmed]
- Statewide places (incorporated + CDPs; enrichment excludes CDPs):
  <https://www2.census.gov/geo/tiger/TIGER2024/PLACE/tl_2024_48_place.zip>
- Unzip so the `.shp` lands in `data/raw/tiger_places/`.

### 6. Census TIGER tracts (2020) — `data/raw/tiger_tracts/`  [confirmed]
- Statewide 2020 tracts (tract growth is joined by representative point):
  <https://www2.census.gov/geo/tiger/TIGER2020/TRACT/tl_2020_48_tract.zip>
- Unzip so the `.shp` lands in `data/raw/tiger_tracts/`.

> Census TIGER files are statewide; the pipeline clips roads/places to the county
> bbox plus a buffer, so statewide inputs are fine.

## NEXT STEPS

Done since the demo: any-TX-county + programmatic fetch (Phase 1), a local
dashboard (UI), environmental factors — wetlands/soils/tree canopy (Phase 2), a
free appraisal-peer **value** factor (Phase 3), and the **owner mailing-list
export** (`parcels outreach`, Phase 4 M1). Remaining roadmap:

- **Paid sales comps** — real comparable *sales* (ATTOM / CoreLogic / Regrid) via a
  drop-in `valuation.SOURCES` adapter, replacing the appraisal-peer proxy where sale
  data is available (needs an API key + budget).
- **Phase 4 (operational) is done** — the owner mailing-list export, data-staleness
  warnings, `run --refetch` + a generated auto-refresh schedule (keyed off `parcels
  freshness`), and `uv tool`/pipx packaging. Owner outreach beyond the public-roll
  mailing list (e.g. skip tracing) is intentionally **out of scope**.
- **Beyond TX (Phase 5, in progress)** — M1 (national TIGER roads), M2a (per-county working
  CRS + home-state owner signal), M2b (bring-your-own parcels + per-source `field_map`), and a
  UI slice (de-TX'd title; non-TX counties on disk are named from their fetch manifest) done;
  a non-TX county runs end-to-end from a supplied parcel file, TX byte-identical. Next: M3 a
  commercial parcel auto-fetch adapter (Regrid/ATTOM) — paid, needs an API key.
