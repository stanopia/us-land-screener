# Kaufman County raw-land screener (`parcels`)

A one-county, batch-run demo. It filters every vacant/ag parcel of 10–200 acres
in Kaufman County, TX (FIPS 48257), applies three hard exclusions, scores
survivors 0–100 on six factors, grades them A/B/C, and produces a Folium map, a
top-50 CSV, a one-page PDF on the best parcel (with an illustrative offer at
30–40% of appraised value), and a funnel summary.

> **Status: M0 (setup) complete.** The seven CLI commands are stubbed and will be
> filled milestone by milestone. See `CLAUDE.md` for conventions, guardrails, and
> the list of open decisions.

## Install / run

```bash
uv sync                       # create the venv and install deps (Python 3.12)
uv run parcels --help         # list the seven commands
uv run pytest -q              # run the test suite (networking blocked)
```

Pipeline commands (each filled in during its milestone):

```bash
uv run parcels check-data     # verify raw sources exist, load, and have a CRS
uv run parcels profile        # parcel count, vintage, per-field null rates
uv run parcels filter         # clean, use/acreage filter, exclusions, funnel
uv run parcels enrich         # slope, distances, tract growth, shape, owner
uv run parcels score          # sub-scores, total, grade, rank, offers, flags
uv run parcels export         # top-50 CSV, run summary, map, one-page PDF
uv run parcels run            # all stages in order
```

## Data download checklist (manual — do this before running)

Download each source below into the named folder under `data/raw/`. These files
are **git-ignored** and never committed. Nothing here is scripted; download by
hand. Direct links marked **[confirmed]** were checked and return 200; portal
links marked **[verify]** are landing/search pages — confirm the exact dataset
there.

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

## NEXT STEPS (out of scope for this demo)

- **Comps / resale pricing** — replace the flat 30–40% of appraised value with
  comparable-sales analysis and resale modeling.
- **Owner contact lookup** — skip tracing and outreach for the top parcels.
- **Tree cover / land cover** — screen for clearing cost and usable area.
- **Multi-county** — generalize beyond Kaufman to a configurable county set.
