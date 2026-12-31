# CLAUDE.md — Kaufman County raw-land screener

A batch-run land screener for a land-entitlement firm. It filters, excludes,
scores, and grades vacant/ag parcels in a Texas county, then produces a map, a
top-50 CSV, a one-page PDF, and a funnel summary. It began as a Kaufman-only demo
(M0–M8) and is being upgraded into a real tool.

**Product upgrade (Phase 1 done).** The pipeline is now **config-driven for any
Texas county**: `parcels fetch --county <fips>` downloads every source
programmatically, and all commands take `--county` (default `project.default_fips`,
Kaufman `48257`). Paths are namespaced per county — `data/raw/<fips>/`,
`data/interim/<fips>/`, `out/<fips>/`. A **local Streamlit dashboard**
(`parcels ui`, D19) now wraps the pipeline so a non-terminal user can pick a
county, run it, and read the results (map, top-50 table, PDF) in a browser. The
demo guardrails below that forbade multi-county logic, scripted downloads, and a
UI (and, for later phases, comps / environmental layers / owner outreach /
scheduling) are **lifted** per the approved upgrade plan; they remain as a record
of the original demo scope. **Phase 2 (environmental factors — wetlands, soils,
tree canopy) and Phase 3 (a free appraisal-peer "value" factor with a paid-comps
seam) are done**; the score is now **ten factors** (D21–D28). **Phase 4
(operational — owner mailing list, data-staleness warnings, `run --refetch` + a
generated auto-refresh schedule, and `uv tool`/pipx packaging) is done** (D29–D35).
**Phase 5 (beyond TX) in progress**: M1 national TIGER roads adapter done (D36);
next M2 (BYO parcels + per-source `field_map`), then M3 (commercial parcel auto-fetch).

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
  score, export, run, fetch, ui, outreach (P4-M1), freshness (P4-M2),
  schedule (P4-M3), init (P4-M4). `run` also takes `--refetch` (P4-M3); global
  `--root`/`--config`/`--version` precede the subcommand (P4-M4).
- **Runtime deps, exactly these**: geopandas>=1.0 (pyogrio engine, shapely>=2),
  pandas, numpy, rasterio, rasterstats, folium, matplotlib, reportlab, requests,
  pyyaml, typer, pyarrow (GeoParquet cache), and streamlit (the local `ui`
  dashboard, D19). Dev: pytest, ruff.
- **Working CRS is per-county (meters), TX = EPSG:32138** (D37): `resolve_county`
  sets `crs.working` from `crs.state_working`/`county_working` or an auto NAD83 UTM
  zone estimated from the parcel extent; every TX county is pinned to 32138. All
  vector work is in that CRS; areas/distances convert to acres and miles for output.
  `gis_acres` comes from geometry, never from `legal_acres`.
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
- CSV sub-scores and total are written to 2 decimals; the ten sub-scores
  (six base + wetlands/soils/canopy (D21) + value (D25)) sum to the total within 0.1.
- `flags` is a sorted list joined with `;`. Always access the column as
  `df['flags']`, never `df.flags` (that returns pandas' `Flags` object).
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
- **Network is confined to `acs.py` and `fetch.py`.** None in tests (the
  `socket.socket` block stays; `fetch` is tested with a fake `requests`), none in
  the PDF or any other stage. The UI (`ui_app.py`) reaches the network only by
  calling `pipeline.run_pipeline` (which may call `fetch`); `ui_model.py` is pure.
- **Surface bad data as flags** plus the vintage printed on outputs. Never use
  silent defaults.
- **Do not mark manual checks as passed** (Chrome console errors, PDF
  legibility, the top-10 satellite review). Those are Stan's.
- Time budget 6–8 h total. If trending over, stop and propose cuts in the SPEC's
  order (1: flood/road map toggle layers; 2: PDF sub-score bars; 3: ACS API,
  swapped for a hand-downloaded table). Never cut on your own.

## Decisions D1–D12 (resolved 2026-09-17, Stan approved suggested defaults)

Encoded in `config.yaml`. Do not change these to make a check pass.

- **D1** ruff approved, dev-only (lint + import order); `[tool.ruff]` in pyproject.
- **D2** ACS keyless by default; use env var `CENSUS_API_KEY` if set (`acs.api_key_env`).
- **D3** exempt land-use codes: populate from the M1 profile once the real code
  list is known (`exclusions.gov_owner.exempt_land_use_codes`, empty until then).
- **D4** duplicate polygons: keep most-non-null row, then higher `mkt_value`, then
  lowest `prop_id` (`dedupe.tiebreak`).
- **D5** `hold_years` measured to Jan 1 of the dataset `tax_year` (`owner.as_of:
  tax_year_jan1`) — deterministic, tied to vintage.
- **D6** distances from parcel **boundary**; `inside_city` = representative point
  within a place (`enrich.distance_from`, `enrich.inside_city_rule`).
- **D7** null `mail_state` → 0 pts + `no_mail_state` flag (not treated as out-of-state).
- **D8** tract base pop 0/null → growth 0 + `tract_no_base` flag (`acs.zero_base_rule`).
- **D9** null/zero `mkt_value` → `value_suspect` (kept in ranking, n/a offer).
- **D10** map = one self-contained HTML, data embedded, CDN JS/CSS + online tiles
  (`map.self_contained: cdn`).
- **D11** extra flag names finalized in the M2 report once fallbacks fire.
  Candidates: `no_mail_state` (D7), `tract_no_base` (D8), `imp_zero_fallback`.
- **D12** `run` reuses interim parquet when present; `run --fresh` forces full
  recompute (`run.reuse_interim: true`). Timing/byte-identical checks use a full
  recompute.

### Decisions from the M1 data spike (resolved 2026-09-17)

- **D13** `DATE_ACQ` is a constant snapshot date (20250101) on every parcel — no
  real acquisition dates. Score the hold component 0 for all parcels and set
  `no_acq_date` on every row (`owner.date_acq_usable: false`); raw `date_acq` is
  still carried to outputs. D5 is moot.
- **D14** land-use codes are matched by **family token** (`filters.use_code_match:
  family_token`): split `stat_land_use` on comma; a bare-letter code (E) matches
  its sub-categories (E/E1/E2/E4/E10…), a letter+digit code (C1/D1/D2) matches
  exactly. Blank land-use → the `imp_value == 0` fallback. C1 = 0 in Kaufman.

### Decision from M3 (resolved 2026-09-18, Stan chose (a))

- **D15** the keyless ACS Summary File has no 2020 5-year table, so tract growth
  is a **3-year** window (2021→2024), not the SPEC's 4-year. `scoring.growth.pct_full`
  is **left at 25** unchanged — growth is intentionally a bit harder for this demo;
  outputs footnote the actual window (`run_summary.json` `notes`, and the M7 PDF).
  Set `CENSUS_API_KEY` and switch back to the keyed API for the true 2020 base.

### Decisions from the product upgrade — Phase 1 (2026-09-19)

- **D16** any-**TX**-county, config-driven. `fetch.py` acquires per county: parcels
  = TxGIO StratMap collection `0fa04328…` (`fetch.parcels.url_template`, all 254
  counties); NFHL + TxDOT roads = ArcGIS REST (bbox envelope, paging that halves on
  HTTP 500); DEM = 3DEP tiles (shared `data/cache/dem`, hard-linked per county);
  TIGER places/tracts = per-state, clipped. **TxDOT is statewide TX so roads/scoring
  are unchanged and Kaufman stays byte-identical** (regression: `test_regression.py`
  + `tests/fixtures/kaufman_top50_baseline.sha256`). US-beyond-TX is a later phase
  (TIGER national roads + a commercial parcel adapter).
- **D16a** TxGIO's CloudFront WAF 403s non-browser requests → `fetch` sends a
  realistic browser User-Agent + `Accept`/`Sec-Fetch-*` headers (`config fetch.*`).
- **D17** StratMap **field names are consistent statewide** (the `field_map` holds),
  but attribute **population varies by county**: `STAT_LAND_` (land use) is fully
  blank in some counties (e.g. Van Zandt 48467) though populated in Kaufman. D14's
  `imp_value == 0` fallback + `imp_zero_fallback` flag cover this — surfaced, not
  silently defaulted. Verify each new county with `profile --county <fips>`.
- **D18** the ACS vintages actually used are written to
  `data/interim/<fips>/enrich_meta.json` by `run_enrich`; `summary` reads the growth
  window from there instead of globbing cache filenames (fixes the M5 limitation).

### Decisions from the UI phase (2026-09-20, Stan asked for a no-terminal UI)

- **D19** Local **Streamlit dashboard** (`parcels ui` → `src/parcels/ui_app.py`,
  launched by `Launch Parcels Screener.command`), per Stan's explicit choice;
  reverses the demo-era no-UI stance for a **local** app only — still no hosting,
  database, auth, scheduling, or auto-refresh. It is a **thin shell**: `pipeline.py`
  holds the `run` orchestration shared with the CLI (so the CLI stdout is
  byte-identical — guarded by a stdout diff), the UI calls it unchanged, pure
  view-model prep lives in `ui_model.py` (no `streamlit` import; a test asserts it),
  and UI tunables live in `config.yaml` `ui:`. The county picker lists all 254 TX
  counties from the committed `src/parcels/tx_counties.json` (built offline from the
  Census reference; **not** wired into `_county_name`, so outputs are unchanged).
  `streamlit` is a runtime dependency (verified: no change to pandas/numpy/pyarrow
  pins); telemetry + the first-run email prompt are off in `.streamlit/config.toml`.
  Kaufman stays byte-identical.
- **D20** `run`/`run_pipeline` deletes **downstream** interim before recomputing a
  stage (filter → enriched, enrich_meta, scored; enrich → scored) so an interrupted
  run cannot leave a fresh upstream beside a stale downstream for D12 reuse to pick
  up. Outputs are unchanged; the ACS cache is never touched.

### Decisions from Phase 2 — environmental factors (2026-09-23, Stan approved)

- **D21** the score is now **nine factors summing to 100**, reweighted from the
  original six (Stan approved the numbers): flat 16, road 18, city 18, growth 14,
  shape 8, owner 6, **wetlands 8, soils 8, canopy 4**. `owner.hold_pts` set to 0 so
  `out_of_state_pts + hold_pts == weights.owner` (formalizes D13; no score change).
  `config.validate_scoring` asserts the sum is 100 at load. Each env sub-score is a
  pure `s_wetlands/s_soils/s_canopy` in `scoring.py`; `run`/`fetch` acquire the three
  layers (M1 wetlands, M2 canopy, M3 soils). This **changed Kaufman's scores**, so the
  byte-identical baseline was re-captured after Stan reviewed the old-vs-new report
  (`scripts/compare_scoring.py` -> `out/<fips>/phase2_compare.md`). Stan reviewed the
  shift (A 846->974, C 316->136), **approved it and kept the 70/50 grade cutoffs
  unchanged (2026-09-23)**; the `kaufman_top50_baseline.sha256` hash was then
  re-captured (M4b).
- **D22** **wetlands** is scored by vegetated-wetland (NWI Emergent + Forested/Shrub
  only — the §404 constraint) share of the parcel, full at 0% to 0 at ≥50%; a parcel
  **> 50% wetland has its grade capped at C** (`scoring.wetlands.cap_pct/cap_grade`)
  and is flagged `wetland_grade_cap`. Scoring only — the funnel is unchanged.
- **D23** **soils** = the worse of the SSURGO **septic-absorption** and
  **dwellings-without-basements** limitation ratings (Stan's call), comppct-weighted
  per map unit and area-weighted to the parcel (SDA spatial join by bbox; survey area
  ≠ FIPS). In Blackland-clay counties this reads ≈ "Very limited" (rating 1.0 → ~0
  points) for almost every parcel — expected, surfaced in the re-baseline report.
- **D24** a **missing environmental layer scores half** that factor's points (not 0)
  and flags the parcel (`no_wetland_data`/`no_canopy_data`/`no_soil_data`); a missing
  *source* (fetch failed / county lacks it) lets the run continue, and `check-data`
  WARNs (not FAILs) on an `optional: true` source. Data gaps must not read as bad land.

### Decisions from Phase 3 — value factor (2026-09-23, Stan approved)

- **D25** a 10th scoring factor, **value** (weight 10), reweighted from the nine:
  flat 14, road 16, city 16, growth 12, shape 6, owner 6, wetlands 8, soils 8, canopy
  4, **value 10** (Stan-approved). It is `s_value(value_ratio)` where `value_ratio`
  = subject appraised $/acre ÷ the median of comparable vacant/ag parcels; ratio ≤ 0.5
  → full, ≥ 1.0 → 0 (under-appraised = a bargain lead). This **changed Kaufman's
  scores** (A 966→477, top-20 kept only 4/20) — Stan reviewed
  `out/<fips>/phase3_compare.md`, **approved the shift and kept the 70/50 cutoffs
  (2026-09-23)**, and the `kaufman_top50_baseline.sha256` hash was re-captured (M2b).
- **D26** the free **appraisal-peer** model (`valuation.py`, offline, no new data):
  peers = vacant/ag `parcels_clean` rows with a usable $/acre, pruned to the acreage
  window ±band, within `radius_mi` (STRtree dwithin), acreage `±band`, and same D14
  land-use family, ≥ `min_peers` or `no_comps`. Basis = `mkt_value`/acre (land_value
  is 0 on ~84% of some counties' parcels, D17). It is a **noisy lead-finder, not a
  valuation** (TX is non-disclosure — no sale prices). The 30–40% offer is unchanged.
- **D27** the **paid-comps seam**: `valuation.SOURCES = {source: fn}`, selected by
  `valuation.source`; every source returns `comp_n, comp_median_vpa, value_ratio` +
  a meta dict, so a paid sales-comp adapter drops in later with no scoring/output
  change. No paid adapter or network is implemented now.
- **D28** `no_comps` (half points, D24-style) covers **both** too-few-peers and an
  unusable own value (a `value_suspect` parcel's ratio is masked so the value factor
  can't reward a data problem) — so the flag count matches the rows scored at half.

### Decisions from Phase 4 — operational (in progress, 2026-09-23)

- **D29** the D4 `most_non_null` completeness count **excludes** the outreach-only
  mailing fields (`dedupe.non_null_exclude: [mail_addr, mail_line1, mail_line2,
  mail_zip]`), so adding owner mailing columns can never re-order which
  duplicate-polygon row survives. Kept Kaufman byte-identical (diagnostic: 51 dup
  rows / 7 groups, 0 would have flipped even without the exclude — the fix is
  defensive and, more importantly, stops the coupling for **every** county).
- **D30** `parcels outreach` (P4-M1) writes `out/{fips}/owner_mailing_list.csv`, a
  mail-merge list of the top-N ranked owners drawn **only from the public appraisal
  roll** already in the pipeline — **no skip tracing, no third-party lookup**. The
  four street-level mailing fields (`mail_addr/line1/line2/zip`) are added to
  `field_map` and flow clean→filtered→enriched→scored, but are confined to this list:
  they never enter the top-50 CSV, map, PDF, or UI table (a test asserts it), and the
  file is gitignored PII (never committed). `outreach.build_mailing_list` is pure and
  adds `review_reason` (config `review_flags` ∩ the row's flags, plus
  `incomplete_address` when a required mailing field is blank) and `dup_of_rank` (rows
  sharing owner+address point back to the first). A pre-P4-M1 `filtered.parquet` lacks
  the mail columns, so `filtered_current` treats it as stale → `run` recomputes filter
  (mirrors the D18 `enriched_current` guard); the CLI exits 2 with a re-run hint if
  `scored.parquet` is missing or predates the fields.
- **D31** (P4-M2) **data-staleness warnings are ADVISORY** — they never change scoring,
  the funnel, or `top50.csv`. Two notions of "old": DOWNLOAD RECENCY (days since fetch,
  from the manifest's per-source `acquired_at`, stamped by `fetch` from the newest file
  mtime; else the source dir's newest mtime, labelled *approximate*; else unknown) and
  DATA VINTAGE (a config year aged from Jan 1, or the SSURGO oldest `saverest`). Any
  undatable source is `unknown`, surfaced not assumed fresh. `staleness.py` is pure-core
  + never-raises (it runs inside `build_summary`, which the PDF path also calls); it reads
  only local files/config (no network). Surfaced in `run_summary.json` (`staleness`), the
  `run`/`export` printout, `parcels freshness` (exit 0 all-fresh / 1 any stale-or-unknown /
  2 usage; the hook for the future refresh schedule), and a **live** dashboard banner
  (recomputed as of today, not the run-date block). **`check-data` is left untouched** —
  its exit code is an integrity contract, not calendar-dependent. The PDF vintage line's
  hardcoded "(StratMap 2025)" is now parametrized from `fetch.parcels.vintage`, but the
  freshness clause was **cut from the PDF** because the footer already overflows (a
  pre-existing Phase 2/3 note-overflow, flagged separately — not an M2 regression).
- **D32** **APPROVED as-is (Stan, 2026-09-23).** The `staleness` thresholds are the
  accepted defaults: `download_max_age_days: 180`; per-source `max_vintage_age_months`
  parcels 18, tiger_places 36, tiger_tracts 132, canopy 48, soils 18, acs 36; `null`
  recency exemptions for `dem` and `acs` (so `dem` shows status `N/A` = **exempt by
  policy, not unassessable** — it has no vintage check and its recency check is off);
  vintage aged from Jan 1; soils vintage = the oldest survey-area `saverest`. With these, day-one both counties warn on the parcels
  (2025, 20 mo) and canopy (2021, 68 mo) **vintages**, and Kaufman also on the hand-
  downloaded TIGER **download** age (approximate mtime). Adjust to the firm's refresh
  cadence; these change only which advisory warnings fire.

### Decisions from Phase 4 — refetch + schedule (P4-M3, 2026-09-23)

- **D33** **`run --refetch`** force re-downloads **every** raw source (`run_fetch(force=
  True)`, the first of three mutually-exclusive fetch arms) and **implies `--fresh`**
  (`reuse = reuse_interim and not fresh and not refetch`), so the whole pipeline
  recomputes on the new raw via the existing D20 invalidation — no stale interim can
  survive. Default `run`/`run --fresh` on cached raw are unchanged, so Kaufman stays
  byte-identical. **Baseline guard**: `run --refetch` on `run.baseline_fips` (48257 —
  the county behind `kaufman_top50_baseline.sha256`) is **refused (exit 2)** unless
  `--allow-rebaseline`, which then warns the hash must be re-captured after review. The
  guard is CLI-only (the UI never refetches). Refetch scope is **all** sources
  (simple/correct); "keyed off freshness" lives in the schedule gate, not here.
- **D34** **`parcels schedule` is GENERATE-ONLY** — it writes a freshness-gated wrapper
  (`freshness`; only on exit 1 → `run --refetch`, exits with the run's code, logs, and
  does **not** auto-pass `--allow-rebaseline`), a launchd plist, and a printed cron line
  + install steps, all into `out/{fips}/schedule/` (gitignored). It **never installs** a
  launchd/cron job — a standing system change is the user's own action. Generators are
  pure (inputs→text, no clock/host leak) and stdlib-only (`plistlib`). **PROPOSED —
  pending Stan** (like D32 was): the `schedule` defaults — cadence **weekly**, Mon 03:00
  (`weekday 1`, launchd convention 0/7=Sun) — and the refetch-**all** (not stale-only)
  choice. No auto-install is offered.

### Decisions from Phase 4 — packaging (P4-M4, 2026-09-24)

- **D35** `parcels` installs with `uv tool install .` / pipx and runs from any directory.
  **Config discovery is decoupled from the writable workspace** (`config.locate` →
  `Locations(config, root, source)`): config = `--config` > `PARCELS_CONFIG` > walk-up
  from **cwd** > the **packaged default** (`src/parcels/default_config.yaml`, a symlink
  to the repo `config.yaml`; uv_build follows it into the wheel — a drift test asserts
  they load equal, and a broken-symlink checkout is caught with a `parcels init` hint);
  root = `--root` > `PARCELS_ROOT` > the found config's directory > cwd. **`--root` only
  relocates the workspace — it never steers config discovery** (walk-up always starts at
  cwd), and a nonexistent `--root` is exit 2 (only `parcels init` creates dirs). In the
  repo with nothing set this is exactly the old `find_config().parent`, so Kaufman, the
  `run`/`check-data`/`freshness` stdout, and the tests are unchanged (guarded by the
  regression + three stdout diffs + a "no stderr notice in-repo" test). `--root`/
  `--config`/`--version` are **global options BEFORE the subcommand** (keeps `_load(county)`
  and its test fakes intact; `parcels run --root X` is a usage error by design). Falling
  back to the packaged default prints a one-line **stderr** notice. `parcels init [DIR]`
  scaffolds `config.yaml` + `.streamlit/config.toml`; `parcels ui` passes those Streamlit
  settings as flags only when the workspace lacks the file; the schedule wrapper uses
  `uv run parcels` only when `uv.lock` sits beside the workspace, else `<venv python> -m
  parcels.cli`. Version **0.2.0**, `Private :: Do Not Upload`, **MIT license**
  (Stan, 2026-12-31), no new runtime deps. Byte-identical outputs are only
  guaranteed with the lock-pinned tool env (`uv tool install -c <exported constraints>`);
  a bare `uv tool install .` resolves fresh versions. Symlink checkouts on Windows are
  unsupported (noted; this is a macOS/launchd tool).

### Decisions from Phase 5 — beyond TX (P5-M1, 2026-09-24)

- **D36** the road network behind the frontage exclusion and the major-road distance/name
  is chosen per county by a `roads.source` seam. `source: auto` picks by
  `project.state_fips`: `state_sources` (`{"48": txdot}`) else `default_source` (tiger),
  so **Texas stays on TxDOT and Kaufman is byte-identical**; an explicit `roads.source`
  overrides. Each `roads.sources.<name>` profile is `{fetch_kind (arcgis|tiger), fetch_key,
  frontage_field/frontage_values, major_field/major_values, name_field, note?}`. One
  generic rule serves both: a segment is **major** when `major_field ∈ major_values`
  (the exact `isin` that `enrich.major_road` used — the byte-identical contract), and
  counts for **frontage** when `frontage_field ∈ frontage_values` (null field = every
  centerline, TxDOT's behavior). `enrich.major_road` is **retired** into
  `roads.sources.txdot` (a load-time guard rejects the old key). New pure module
  `roads.py` (`resolve_source/spec/required_fields/missing_fields/frontage_subset/
  major_subset/load_roads`) is the single seam used by filters (frontage), enrich (major +
  name), export_map, export_pdf, and profile; `load_roads` raises (never silently defaults)
  when the layer lacks the active profile's columns. `fetch` adds `tiger_roads` (per-COUNTY
  `tl_2024_{fips}_roads.zip`, written into `raw.roads`); `_fetch_roads` dispatches by
  profile; `_fetch_tiger` gained `fips=`/`raw_key`. The TIGER note reaches
  run_summary/PDF/UI only when TIGER is active (Kaufman stdout unchanged); `enrich_meta`
  gains a `roads` block. **APPROVED as-is (Stan, 2026-09-24)** (config-only, no TX effect):
  the TIGER frontage set `[S1100,S1200,S1400,S1630,S1640]` (excludes walkways/bike/bridle/
  private/parking-lot/median), the TIGER major set `[S1100,S1200]` (TIGER has no FM class,
  so FM-equivalent rural roads score non-major — evidenced by the real Van Zandt MTFCC
  distribution: only 53 of 3342 segments are S1100/S1200), and accepting the per-county
  TIGER file's **county-line gap** (TxDOT's bbox pulled roads ~6 mi across the line; TIGER
  per-county does not). Deferred: a TIGER-roads staleness vintage check, neighbor-county roads. A
  real non-TX end-to-end run needs M2 (parcels are TxGIO-only until then). **M2 will also
  need** (found this milestone): `crs.working: 32138` is TX-specific (non-TX needs a
  per-state/UTM projected CRS), `enrich` hardcodes the out-of-state test as `mail != "TX"`,
  the county picker uses `tx_counties.json`, and a failed parcels fetch marks every other
  source "skipped (no parcels bbox)".

### Decisions from Phase 5 — M2a (de-TX config, 2026-09-24)

- **D37** the **working CRS is chosen per county** (was a global `crs.working: 32138`).
  `resolve_county` sets `crs.working` + `crs.working_basis` by: explicit int `crs.working`
  > `crs.county_working[fips]` > `crs.state_working[state]` > a **NAD83 UTM zone estimated
  from the parcel file's extent** (`GeoSeries.estimate_utm_crs`, offline, any US county, no
  lookup table). **Every TX county is pinned to 32138 via `state_working: {"48": 32138}`**
  — not a Kaufman-only `county_working` entry, because Van Zandt would otherwise auto-resolve
  to 26915; this keeps Kaufman byte-identical and Van Zandt unchanged, and TX resolves before
  any filesystem read. NAD83 (EPSG 269xx), not WGS84 UTM, because the inputs (parcels/TIGER/
  NFHL) and 32138 are NAD83. An unresolvable CRS (no parcels yet, no CRS on the file) is a
  **loud `"unresolved: ..."` string, never None** (a None `to_crs` is a silent no-op; the
  string makes downstream `to_crs` raise). The five CRS sites are unchanged (still read
  `cfg["crs"]["working"]`); `enrich_meta` records the CRS + basis; `summary` notes it only
  for an auto/derived CRS (TX/state_working stays silent → Kaufman stdout unchanged). The
  **out-of-state owner signal** now compares against `project.state_abbr` (set by
  `resolve_county` from `src/parcels/us_states.json`, "TX" for 48; `owner_signal` raises if
  unset — no hardcoded "TX"). **APPROVED as-is (Stan, 2026-09-24)**: the auto-UTM default
  and the all-TX-pinned rule. Config-only; no TX-output effect (regression + four
  stdout diffs green). M2a does NOT make a non-TX county runnable — that is M2b (BYO parcel
  source + per-source field_map); a non-TX county still fails at `filter` on missing parcels
  until then. Still TX-specific after M2a (deferred to M2b/UI slice): the UI county picker
  (`tx_counties.json`) + `ui.title`, and the StratMap-specific staleness parcels row.

### Decisions from Phase 5 — M3 (statewide parcel downloads, 2026-12-31)

- **D41** three states download parcels automatically through the D38 seam: **Wisconsin** (55),
  **Montana** (30) and **North Carolina** (37). Each is a statewide ArcGIS layer filtered to one
  county (`fetch.parcels_wi/_mt/_nc`, `kind: arcgis_state`). `arcgis_fetch_where` pages by object id
  and raises unless it receives exactly the server's own row count. `parcel_normalize.py` (pure) then
  applies the steps in `fetch.<key>.normalize` and writes an audit of nulls, drops and unreadable
  numbers into the manifest. A source's `overrides` block is merged onto the config for that source
  only; StratMap and `file` have none, so Texas and own-file counties resolve as before.
  **Value gaps, by state:** Wisconsin publishes no market value for land in classes 4, 5 or 5M.
  Montana values farm and grazing land on productivity. Both surface as `value_suspect` + `no_comps`
  with a blank offer; assessed value is never substituted for market value.
  `filters.null_mkt_value_rule: require_zero_improvements` (Wisconsin only) keeps such a parcel when
  its improvements are exactly 0. **North Carolina** has no tax year (the refresh year is used and
  noted) and no comparable land-use codes (improvement value == 0 is the test). `need_values` refuses
  a county whose value or improvement column is empty or all zero, since every house would otherwise
  look vacant. **Montana's mailing list is off** (`outreach_blocked`): the layer's metadata says state
  law restricts using agency lists of people as mailing lists. Owner street addresses are not
  downloaded there. After a first fetch, `run_fetch` fills in the projection and county name that
  could not be known beforehand.

### Decisions from Phase 5 — M2b (BYO parcels, 2026-09-24)

- **D38** the **parcel source is chosen per county** by a `parcels.source` seam (mirrors
  D36 roads): `auto` = `state_sources[state]` (`{"48": stratmap}`) else `default_source`
  (`file`). StratMap (TX) auto-fetches; **`file` reads a user-supplied parcel file** already
  in `data/raw/<fips>/parcels/` (`.gdb/.shp/.gpkg/.geojson`) — never downloaded. `field_map`
  is **keyed per source** (`field_map.stratmap` = the old values; `field_map.file` = a
  template the user fills). A field_map value is a source column (str), `null` (the file
  lacks it → blank column; only for non-`required_fields`), or `{value: X}` (a constant, e.g.
  `tax_year: {value: 2024}`). `parcels.fields`/`required_fields`/`numeric_fields` live in
  config; **dtypes are checked, never coerced**. New pure `parcel_source.py`
  (`resolve_source/spec/field_map/mapped_columns/apply_field_map/load_parcels`); for StratMap
  `mapped_columns` sends exactly today's `list(fm.values())` and `apply_field_map` adds
  nothing → Kaufman byte-identical. `filters.run_filter` loads via it; `fetch._fetch_parcels`
  dispatches (StratMap zip vs `_user_parcels` locate-don't-download; a BYO county's bbox comes
  from the dropped file so the fetch cascade proceeds); `io._candidate_layers` now enumerates
  `.gpkg` layers (a multi-layer `.gpkg` needs `raw.parcels.layer`); the PDF footer prints the
  source's vintage label (StratMap → "(StratMap 2025)."; a file → tax year only);
  `enrich_meta`/`summary` note a BYO source (gated → Kaufman silent). `validate_parcels` rejects
  the retired `field_map.parcels` key. **APPROVED as-is (Stan, 2026-09-25)**: `default_source:
  file` outside TX, the `required_fields` set (prop_id/owner_name/mkt_value/imp_value/tax_year),
  the `{value}`/null semantics, and widening `raw.parcels.glob` to `.gpkg`/`.geojson`. **A real
  non-TX run needs from Stan**: a county parcel file + its `field_map.file` (authored from
  `parcels profile`), and `filters.use_codes` if the file uses non-PTAD land-use codes.
  **Deferred (follow-ups)**: a source-aware staleness parcels row (its vintage + tax-year
  cross-check assume StratMap); an M3 fetch-first re-resolve of `crs.working` after parcels
  land; NLCD canopy is CONUS-only (AK/HI → D24 half points). Offline-proven end to end on a
  synthetic Oklahoma County (`test_byo_county.py`); TX byte-identical (regression + stdout diffs).
- **UI slice (P5, 2026-09-25)**: `ui.title` de-TX'd to "Raw-land screener";
  `ui_model.list_counties` names a non-TX on-disk county from its fetch manifest (else
  "County <fips>"); the dashboard caption is parcel-source-aware (StratMap shows its vintage
  — Kaufman caption unchanged; a BYO file shows its label). UI-only (no scoring/output change;
  ui_model stays streamlit-free). No national county list yet: a non-TX county appears in the
  picker only once its data is on disk, and by real name only after its first fetch.
- **Dashboard polish (P5-UI2, 2026-09-25)**: five UI-only cleanups, no scoring/output change
  (Kaufman byte-identical; `run`/`check-data`/`freshness` stdout unchanged — regression + two
  stdout diffs green). (1) the ~9 stacked caveat/note banners collapse into one closed
  `st.expander("Caveats & notes (N flags · M notes)")`. (2) `no_comps` added to
  `ui.flag_glossary` (D26/D28), so no flag shows the dev placeholder. (3) the freshness banner
  drops the CLI fix hints via a pure `ui_model.clean_freshness_warnings` (splits off the
  ` — <hint>` tail) — **`staleness.py` is untouched** because its warning strings feed the
  `freshness`/`run` stdout proof. (4) `ui.table_columns` trimmed 38 → 19 decision columns (the
  full set stays in the exported CSV). (5) the top-50 `prop_id` links to the County Appraisal
  District record: config `ui.cad_url_templates` (FIPS → template with `{prop_id}`/`{county}`;
  quote the FIPS key) + `ui.cad_url_fallback` (web search). `ui_model.cad_url`/`with_cad_links`
  build the URL in the display layer only (CSV unchanged) and append a `#<prop_id>` fragment so
  the Streamlit `LinkColumn` (`CAD_LINK_DISPLAY_TEXT = "#([^#]*)$"`, no escapes) shows the id
  while linking to the record; the transform runs after filter/search. Kaufman verified live:
  esearch.kaufman-cad.org/Property/View/<PROP_ID> → HTTP 200, prop_id == CAD Property ID.
  The link pins the scored roll via `?year={tax_year}` (a third template placeholder, from
  the run's tax_year; esearch otherwise defaults to the roll-ahead year — verified ?year=2025
  shows the 2025 value). `{tax_year}` is "" when a summary lacks it, which esearch tolerates.

### Decisions from the public release (2026-12-31)

- **D39** `parcels export-public` writes `out/{fips}/parcels_public.csv`: every scored
  parcel, with the top-50 CSV's names, order and rounding, minus `owner_name`,
  `mail_city`, `mail_state` and `situs` (a site address is often the owner's mailing
  address). `export_public.PUBLIC_COLUMNS` is an allowlist, and a test fails until a new
  top-50 column is classed as public or private. No existing output changes.
- **D40** the PDF is drawn under matplotlib's own default style, not the machine's
  matplotlibrc (a wider local font pushed the footer out of its box). CI
  (`.github/workflows/tests.yml`) runs ruff + pytest; the Kaufman regression skips there
  because its raw data is never committed, so run it locally.
- **D42** (Stan chose "Add as checks, keep scores", 2026-12-31) `parcels check-roll` compares
  scored parcels with the county appraisal district's own roll and writes
  `out/{fips}/parcel_checks.csv` (land-use check, county improvement value, last deed date).
  **Advisory only**: it never feeds scoring, flags, the funnel, or any existing output.
  `config.county_rolls` holds the per-county URL/year and the fixed-width positions; only those
  columns are read, so no owner field leaves the zip (`data/raw/{fips}/county_roll/`, gitignored).
  A scored `tax_year` that differs from the roll year is refused. `roll_check.py` is offline;
  `fetch.fetch_county_roll` downloads. Kaufman only so far. A 2020 growth base (keyless Census
  prototype file) was measured and **not** adopted: A 481->840, 24 of the top 50 kept.
- **D43** (2026-12-31, coordinator's call, Stan to confirm) parcels that passed the vacant test
  only through D14's `imp_value == 0` fallback now carry a plain warning: a count in the run
  summary `notes` (so also the `run` printout and PDF footer) and an always-visible dashboard
  warning. A satellite check found 3 of Kaufman's top 10 already built on, all three with the
  `imp_zero_fallback` flag. **Warning only**: no scoring, rank, flag, funnel or CSV change.
