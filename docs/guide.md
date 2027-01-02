# User guide

Commands, settings and data notes for the land screener. New here? Start with the
[README](../README.md), then [set it up on Mac, Windows or Linux](setup.md). To adapt it, see
[build on this project](build-on-it.md). Labels such as
D26 point to numbered design decisions in the [decision log](decisions.md).

## Install as a tool (run from any directory)

```bash
uv tool install --python 3.12 .            # `parcels` on your PATH; update later with `uv tool upgrade parcels`
# reproducible install pinned to uv.lock (identical output files are only expected this way, and on the same operating system):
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
#   run --refetch              # re-download every raw source, then recompute
uv run parcels schedule       # generate a launchd/cron auto-refresh schedule (installs nothing)
uv run parcels init <dir>     # scaffold a workspace (config.yaml + .streamlit) outside the repo
uv run parcels outreach       # owner mailing-list CSV for the top owners (names and addresses, so keep it private)
#   outreach --top N           # export the top N owners instead of the configured default
uv run parcels share          # a ZIP of the map, top 50 and PDF without owner names, for sharing
uv run parcels export-public  # every scored parcel, without owner names or addresses
uv run parcels check-roll     # compare scored parcels with the county's own roll (Kaufman and Bastrop)
uv run parcels check-built    # flag scored parcels that already look built on (any county)
uv run parcels shortlist      # the best-ranked parcels the checks above found no problem with (offline)
uv run parcels freshness      # per-source data vintage + download-age warnings (advisory, offline)
#   freshness --as-of DATE     # assess as of YYYY-MM-DD instead of today
uv run parcels ui             # launch the local dashboard (Streamlit)
```

`run` reuses interim parquet when present; `--fresh` forces a full recompute.

## Dashboard (no terminal needed)

`parcels ui` opens a local **Streamlit** dashboard in your browser: pick a
county from the dropdown (every county in the [states that download automatically](state-coverage.md)), click **Run screener** (it fetches the data
first if that county isn't downloaded yet, then runs the pipeline with per-stage
progress), and read the results: how the list was narrowed, grade counts, the interactive map,
and a top-50 table you can sort and filter, whose **Parcel ID links to the
county appraisal district record** (Kaufman → esearch.kaufman-cad.org; other counties
fall back to a web search until a template is added under `ui.cad_url_templates`),
data gaps in plain words (the CSV keeps the flag codes and every column), and **Download** buttons for the CSV and PDF. It runs the same
pipeline as the command line, so the results are the same (D19).

**Double-click launch.** On Windows, double-click `Launch Parcels Screener.bat`. On a Mac,
double-click `Launch Parcels Screener.command`.
A small **Terminal window opens and stays open — that window is the server**;
leave it open while you use the app and close it (or press Ctrl-C) to quit. Your
browser opens automatically at `http://localhost:8501`.

- If uv isn't installed, the launcher offers to install it first.
- A copy from `git clone` opens straight away. A copy from the ZIP needs your OK once. The
  [setup guide](setup.md#the-easy-way-no-commands-to-type) shows where to click.
- If Finder says the file can't be executed, run `chmod +x "Launch Parcels Screener.command"` once.
- Only one instance at a time (it uses port 8501 — close the other window first).
- **Don't click while a run is in progress**, because that stops it. Click **Run screener**
  again and it carries on from the downloads it already has.
- The **first run of a new county downloads its data**: 0.4 GB for Kaufman, TX and 1.4 GB for
  Gallatin, MT. Both took under 2 minutes on a fast connection ([timings](#first-run-times)).
  Counties you already have finish in well under a minute.
- Prefer a real app icon with no terminal window? Make an Automator **Application**
  ("Run Shell Script": `cd "/path/to/us-land-screener" && uv run parcels ui`) and
  keep it in your Dock. (Not committed — an Automator bundle is an opaque binary.)

## Try the dashboard without a download

This builds a small made-up county and opens the real dashboard on it. Every parcel, owner, road
and city is invented.

```bash
uv run python scripts/build_sample_county.py sample-workspace
uv run parcels --root sample-workspace --config sample-workspace/config.yaml ui
```

Pick **Sample County (made up)** and click **Run screener**. It takes a few seconds. The county
sits in the open sea, so the street map behind it is empty.

## Screen any Texas county

```bash
uv run parcels run --county 48467      # Van Zandt: fetch (if needed) -> outputs in out/48467/
```

`fetch` acquires every source for a county into `data/raw/<fips>/`, clipped to the
parcels' bounding box + 6 mi: parcels from TxGIO StratMap (all 254 counties), FEMA
NFHL via ArcGIS REST, roads (TxDOT in Texas, national Census TIGER/Line per-county
elsewhere — chosen by `roads.source`, D36), USGS 3DEP DEM tiles (only the part
around the parcels, D57), TIGER places/tracts, and three environmental layers —
**wetlands** (USFWS NWI, tiled ArcGIS REST), **tree canopy** (MRLC NLCD via WCS,
a raster clip), and **soils** (USDA SSURGO via Soil Data Access, POST/SQL). A
`data/raw/<fips>/manifest.json` records the county name and per-source status; the
environmental sources are `optional` (a missing one WARNs, never fails a run, and
its factor scores half points with a flag). `fetch --only wetlands,canopy,soils`
re-fetches just those.

### If a download stops

A map tile that fails is asked for again a few times while the others carry on (D65). If a
source still fails, run the same command again. Every source that finished is kept, and wetlands, soils and
elevation also keep the map tiles they had finished (D58). `fetch` skips sources you already
have, and `fetch --force` downloads them again. Unfinished pieces wait in
`data/raw/<fips>/.partial/` and are dropped after 7 days (`fetch.resume_days`).

### First-run times

Measured on January 1, 2027, on a fast cloud connection. Yours will differ.

| County | Before D57 and D58 | After |
|---|---|---|
| Kaufman, TX, downloads except the parcel file | 1.25 GB, 3.7 minutes | 0.39 GB, 32 to 41 seconds |
| Gallatin, MT, all downloads | 3.4 GB, 7 to 11.5 minutes | 1.4 GB, about 85 seconds |

> **Data varies by county.** StratMap field *names* are consistent statewide, but
> some counties leave the land-use field (`STAT_LAND_`) blank (e.g. Van Zandt); the
> use filter then falls back to `imp_value == 0` and flags each row `imp_zero_fallback`.
> Run `profile --county <fips>` on a new county to see its null rates before trusting
> the funnel. A few counties may be absent from TxGIO — fall back to the county CAD
> or a commercial parcel source (Regrid).

Only `fetch.py` and `acs.py` use the network. Census population data is cached under
`data/interim/<fips>/acs_<vintage>.json`; once everything is cached, `run` is fully offline. A full
`run` from cached raw data finishes in well under a minute.

## Screen a county in another automatic state

```bash
uv run parcels run --county 37101      # Johnston County, NC
```

These work like Texas: parcels come from each state's own statewide data (D41), and roads
come from Census TIGER/Line. One real county per state has been run from start to finish.

| State | County run | Scored | No usable value |
|---|---|---:|---:|
| Wisconsin | Iowa (55049) | 4,576 | 4,477 |
| Montana | Gallatin (30031) | 2,130 | 1,832 |
| North Carolina | Johnston (37101) | 2,748 | 76 |
| Vermont | Windham (50025) | 773 | 2 |
| Massachusetts | Franklin (25011) | 1,902 | 1,072 |
| Connecticut | New London (09011) | 1,395 | 62 |
| Florida | Madison (12079) | 1,680 | 32 |

Parcels with no usable value stay in the ranking. They carry `value_suspect` and
`no_comps`, score half points on value, and show no offer.

- **Wisconsin** publishes no market value for any parcel with farm, undeveloped or farm
  forest land. The tool never uses the assessed value in its place. Kenosha County hides
  all owner names and some others hide a few, so there government land is found only by
  its property class.
- **Montana** values farm, grazing and forest land on what it can produce. `parcels
  outreach` is turned off, because the data's own description says state law restricts
  using agency lists of people as mailing lists. Owner street addresses are not downloaded.
- **North Carolina** publishes no tax year, so the year shown is when the state last
  refreshed the county. Land-use codes differ by county, so "vacant" means no improvement
  value. Values can be market, assessed or appraised, depending on the county.
- **13 North Carolina counties stop with a message**, because they published no usable
  values on December 31, 2026: Alleghany, Camden, Chowan, Craven, Halifax, Hoke, Martin,
  Northampton, Perquimans, Sampson, Swain, Union and Yancey.
- **Vermont** values are each town's own, set at its last reappraisal, so don't compare them
  between towns. Some towns don't list building values separately. The tool can't tell which parcels
  there are vacant, so it leaves them out and the run summary names the towns.
- **The lowest value the tool trusts differs by state** (D56a): $500 an acre in Vermont, $1,000 in
  Massachusetts, $1,400 in Florida and $1,500 in Connecticut. Everywhere else it is $3,000.
- **Town-owned land in Vermont and Connecticut** is left out like city and county land. The
  owner name has to contain TOWN OF, VILLAGE OF or BOROUGH OF.
- **Massachusetts** downloads one file per town. Land in the state's forest, farm and
  recreation tax programs (Chapter 61, 61A and 61B) is assessed on its use, so its value is
  left blank. Towns can be on different tax years, and the run summary says so.
- **Land with no digital flood map** can't be checked for flooding. FEMA has none for
  Franklin County, Massachusetts. The run summary warns when at least 5% of the parcels are
  affected, in any state.
- **Connecticut** replaced its counties with planning regions in 2022. The tool still uses the
  eight old counties and matches the newer Census figures to them. Avon, Bozrah, Redding,
  Sherman and Woodbridge publish no appraised values, so nothing there is screened. Some towns
  hide every owner's name. A few land values in Marlborough and Colebrook look about 100 times
  too high, and the tool shows them as published.
- **Florida** publishes no building value, so the tool works it out as market value less land
  value (D56). Farmland is shown at market value, not its lower tax value. Large counties such as Miami-Dade have
  more than 500,000 parcels and take much longer to download.

## Screen a county in any other state (bring your own parcels)

Several other states publish free parcel data ([state coverage](state-coverage.md)), but
the tool can't download it yet, so you supply the parcel file; everything else (roads via national TIGER, NFHL, DEM, TIGER places/tracts,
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

`parcels.source` is `auto` (the state's data where it downloads automatically, elsewhere → your file).
To use your own file in an automatic state, set it to `file`. `field_map.file`
values are a source column, `null` (blank in outputs), or `{value: X}` (a constant).
Required: `prop_id, owner_name, mkt_value, imp_value, tax_year`. Owner details in
your file stay on your computer: git ignores `out/` and `data/`.

## Outputs (`out/<fips>/`, git-ignored)

| File | What |
|------|------|
| `out/<fips>/top50.csv` | Ranked top 50 with all sub-scores, flags, 30% and 40% of appraised value (`offer_low`, `offer_high`), lat/lon, and a Google Maps link per parcel. |
| `out/<fips>/map.html` | Self-contained Folium map: all parcels by grade, top 50 outlined + rank-labelled, popups with the ten sub-scores, toggle layers (flood, city, roads). |
| `out/<fips>/parcel_01.pdf` | One-page report on the best parcel with a usable value: score and grade, a small map, points for each factor, the facts behind them, data gaps in plain words, appraised value beside similar land, and what to check next. |
| `out/<fips>/run_summary.json` | Funnel stages, scored + per-grade counts, tax year, ACS window, and notes. |
| `out/<fips>/share_<fips>.zip` | *(only after `parcels share`, or **Make a copy to share** in the dashboard)* The map, top 50 and PDF without owner names, mailing addresses or site addresses. Parcel IDs and locations are still in it, and the county's website may show the owners. |
| `out/<fips>/parcels_public.csv` | *(only after `parcels export-public`)* Every scored parcel without owner names or addresses. Parcel IDs and locations are still in it. |
| `out/<fips>/parcel_checks.csv` | *(only after `parcels check-roll`)* Land-use check, building value and last deed date from the county roll. No owner names or addresses. |
| `out/<fips>/built_check.csv` | *(only after `parcels check-built`)* Which scored parcels already look built on, why, and a map link. No owner names or addresses. |
| `out/<fips>/shortlist.csv` | *(only after `parcels shortlist`)* The best-ranked parcels the checks found no problem with, with their original ranks and scores. No owner names or addresses. |
| `out/<fips>/set_aside.csv` | *(only after `parcels shortlist`)* The better-ranked parcels it passed over, and why. |
| `out/<fips>/owner_mailing_list.csv` | *(only after `parcels outreach`)* Mail-merge list of the top owners from the **public appraisal roll** — full mailing address plus `review_reason`/`dup_of_rank` aids. No skip tracing. |

**About `offer_low` and `offer_high`.** They are 30% and 40% of the appraised value: arithmetic,
not a suggested price. The PDF and dashboard leave them out unless you set `offer.show: true` in
`config.yaml` (D47). Base any price on recent local sales.

**`out/` and `data/` are git-ignored.** Owner names and mailing addresses appear
in `top50.csv`, `map.html`, the PDF, and `owner_mailing_list.csv`; those are
deliverables for local review and are never committed. The mailing list adds the
full street address (the other outputs carry only owner + city/state), so treat
that file as the most sensitive and keep it off shared drives. To send results to someone,
use `parcels share` instead of these files.

## Already-built check

`parcels check-built --county 48257` flags parcels that already look built on and writes
`out/<fips>/built_check.csv`. Once it has run, the dashboard's top-50 table shows the
result too. It never changes scores, grades, flags or any other output.

It uses two free national sources, with no account or key:

- **Building outlines** from [Overture Maps](https://docs.overturemaps.org/guides/buildings),
  which combines OpenStreetMap and Microsoft data. Good at older houses and barns, but
  often years behind on new ones.
- **Satellite images** from Sentinel-2, using eight clear images from the last 12 months.
  Ground that never turned green is usually a roof, pavement, gravel or graded dirt.

| Result | Meaning |
|---|---|
| `looks_built` | Check a photo before spending time on it. `built_reason` says whether an outline (`building_outline`), the images (`ground_never_green`), or both raised it. |
| `no_sign` | Neither source found anything. One small new home can still be missed. |
| `not_checked` | No outline, and no usable satellite images |

**How well it works.** We compared it with aerial photos of Kaufman's top 50. Of the 15
parcels with buildings or site work, it caught 14. It missed one newly placed home, which is smaller
than the images can show. It also flagged 3 parcels where the photos showed no clear building.
Lower down the list it is less precise: in two samples of 12 flagged parcels, only about half
clearly had something built. The rest were mostly bare soil, new ponds, or outlines with nothing visible.
The settings were chosen using some of these same parcels and one county, so expect different
results elsewhere.

In dry country most open land never turns green, so the satellite half switches itself off
and says so. Run `parcels run` first: the check uses the wetlands layer to ignore ponds.
The first run downloads about 1 GB. Add `--force` to download newer images later.

Credits: © OpenStreetMap contributors and Microsoft, via the Overture Maps Foundation (ODbL).
Contains modified Copernicus Sentinel data.

## Checked shortlist

The top 50 can include parcels that are already built on. `parcels shortlist` gives you a list
with fewer of them. It walks down the ranking, passes over each parcel the checks question, and
stops at 50 leads. Scores, ranks and the top 50 stay as they are.

```bash
uv run parcels check-built --county 48257
uv run parcels check-roll --county 48257    # where a county roll is available
uv run parcels shortlist --county 48257
```

| File | What's in it |
|---|---|
| `shortlist.csv` | The leads to look at first. `checked_by` says which checks cleared each one. |
| `set_aside.csv` | Better-ranked parcels it passed over. `reason` says why. Some are false alarms. |

**Overrule it after looking at a photo.** List your verdicts in `data/reviews/<fips>.csv`, then run
`parcels shortlist` again. Your verdict beats every check.

```csv
prop_id,verdict
12345,open
67890,built
```

**How well it works.** Kaufman parcels were compared with aerial photos, using Claude as a tool to
read them. No person has rechecked the calls, and the photos are from several dates.

| | Already built on or being built |
|---|---|
| Original top 10 | 3, plus 1 unclear |
| Shortlist, first 10 | 1, plus 1 unclear |
| Original top 50 | 15 |
| Shortlist of 50 | 1 |

The check's settings were chosen while looking at some of the top 50. So we also looked at ranks 51
to 100, without knowing which were flagged. There, 11 of 50 had a house, a solar farm, construction
or similar. The building check caught 10 and the county roll caught the last one. Of the 21
parcels that passed both checks, none had any of these, though 3 had a shed or similar.

The cost is that it also passes over some open land: 9 of those 50 were flagged with nothing
clearly built, and 9 more had only a barn, a shed or a driveway. That's why they go to
`set_aside.csv` instead of being dropped. Results in other counties may differ. Where the
satellite check can't be used, parcels are set aside as `no_usable_satellite_images`, never passed.

## County roll checks

`parcels check-roll --county 48257` downloads the county appraisal district's own roll once
and writes `out/<fips>/parcel_checks.csv`. It never changes scores, grades, flags or any other
output. Two Texas counties are set up:

| County | `--county` | Download |
|---|---|---:|
| Kaufman | 48257 | about 66 MB |
| Bastrop | 48021 | about 52 MB |

Of Bastrop's 2,846 scored parcels, 2,686 (94%) were confirmed, 100 need a review and 60 aren't in
the roll.

| Result | Meaning |
|---|---|
| `confirmed` | Every county code is a vacant or farm code, and the county's building value is 10% of market value or less |
| `review` | The county lists buildings, or a code that isn't vacant or farm. `review_reason` says which. |
| `not_in_roll` | The parcel ID isn't in the county file, so nothing was checked |

**Why are 60 Bastrop parcels not in the roll?** Four have the placeholder ID 0. The other 56
have normal-looking IDs that the roll doesn't contain. Many also lack an owner, a value or a
land-use code in the state data. They may be old or unlinked map shapes, but nothing in either
file says so. Look these up with the appraisal district before relying on them.

The roll and the state data are from different dates, so a `review` can be a recent
change. `last_deed_date` is the latest deed on record, which isn't always a sale. The
downloaded file contains owner details, so it stays zipped in `data/`, which git ignores.

Each appraisal district publishes its own file. To add a county that uses the same
export format (True Automation PACS), add its link and year under
`county_rolls.counties` in `config.yaml`. Check the column positions against that
district's published layout first.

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
changing them never affects scoring, the funnel, or `top50.csv`. Adjust them
to how often you refresh.

## Keeping data fresh (refetch + schedule)

`parcels run --refetch` re-downloads every raw source and recomputes the whole
pipeline on it (a plain `run` only fetches what's missing). Refetching the
byte-identical baseline county (48257) is refused unless you pass
`--allow-rebaseline`, since it would change the committed fixture.

On Mac and Linux, `parcels schedule --county <fips>` writes an auto-refresh schedule into
`out/<fips>/schedule/` (gitignored): a wrapper that runs `freshness` and, **only
when it reports stale data**, `run --refetch`, plus a launchd plist and a cron
line. It **installs nothing** — `INSTALL.md` beside the files shows the one
`launchctl load` / `crontab` step to enable it yourself. Cadence lives in
`config.yaml` under `schedule:` (default weekly).

## Data caveats

- **No acquisition dates.** StratMap's `DATE_ACQ` is a constant snapshot
  (`20250101`) on every parcel, so the owner-hold sub-score is 0 for all and
  every row carries `no_acq_date` — uniform by design (D13), not a per-parcel
  anomaly. A real acquisition-date source would re-enable that component.
- **3-year growth window.** The keyless ACS Summary File has no 2020 5-year
  table, so tract growth is measured **2021→2024** (3 years) against the
  unchanged 25% "full" threshold (D15) — growth is intentionally a bit harder
  here. A true 2020 base needs the keyed Census API, which the tool doesn't use yet.
- **`value_suspect`.** Parcels with null/zero market value, or value/acre below
  the state's floor (`$3,000` in Texas), are flagged and shown `n/a` for offers but stay ranked (D9).
- **Blank land-use codes.** When a parcel's state land-use code is blank, the
  vacant/ag test falls back to "no improvement value" and flags the row
  `imp_zero_fallback`. In Kaufman this applies to 2,008 of the 2,836 scored parcels
  and 43 of the top 50, so check a recent aerial photo before acting on a lead: the roll can
  miss recent construction. The run summary, PDF and dashboard all say so (D43). See
  [county roll checks](#county-roll-checks).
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
  flagged `no_*_data` (D24) — a data gap must not read as bad land. When a whole layer is
  missing, the run summary, dashboard, map and PDF all say the results are provisional (D65).
  Run the county again and only the missing layer is downloaded, then everything is rescored.
- **Value factor is a noisy lead-finder, not a valuation.** TX is non-disclosure,
  so there are no free sale comps; the value factor compares a parcel's appraised
  $/acre to the median of nearby comparable vacant parcels (D25–D28). A low ratio
  means land valued below its neighbors, which isn't the same as a bargain: in a
  [test against real sales](../analysis/sales_check/RESULTS.md), such land also sold for less.
  Fewer than 5 comparables (or an unusable own value) → half points + `no_comps`.
  A paid sales-comp source can be plugged into `valuation.SOURCES` later (D27).
