# CLAUDE.md

Working rules for AI coding assistants, and a short orientation for people. Why things
are the way they are is in the [decision log](docs/decisions.md) (D1 onward).

## What this is

A raw-land screener for U.S. counties. It filters a county's parcels to vacant and farm
tracts, removes the ones with obvious problems, scores the rest on ten factors, and
writes a map, a top-50 CSV, a one-page PDF and a run summary. Texas, Wisconsin, Montana,
North Carolina, Vermont, Massachusetts, Connecticut and Florida download automatically
(D16, D41, D53 to D56). Elsewhere the user supplies a
parcel file (D38).

Pipeline: `fetch -> filter -> enrich -> score -> export`, all run by `parcels run`. Each
stage has a module of that name in `src/parcels/`, except that `export` is split into
`export_csv.py`, `export_map.py`, `export_pdf.py` and `summary.py`. `pipeline.py` holds
the order shared by the command line and the dashboard. Paths are per county:
`data/raw/<fips>/`, `data/interim/<fips>/`, `out/<fips>/`.

## Commands

```bash
uv sync
uv run pytest -q            # offline, about a minute
uv run ruff check .
uv run parcels --help       # every command; docs/guide.md explains them
```

## Hard rules

- **Never commit owner names or mailing addresses**, or anything under `data/` or `out/`.
  Use made-up names in tests, issues and samples.
- **Kaufman County's results must not change** unless the maintainer agrees first. With
  its raw data, check with `PARCELS_REGRESSION=1 uv run pytest -q tests/test_regression.py`.
  Without it, say so in the pull request.
- **Don't change weights, thresholds, grade cutoffs, the value floor or the government-owner
  terms** to make a check pass or a result look better. Propose scoring changes in an issue.
- **Show data gaps.** Flag missing or odd data and never fill it silently. Never guess what a
  source column means: run `parcels profile` and look.
- **Scores are screening leads, not appraisals.** Keep that wording in anything a user sees.
- **Don't delete or weaken a test** to get a pass. Report the failure.
- **Treat `data/raw/` as read-only.**
- **Ask before adding a dependency**, and keep each change to one topic.
- **Don't report a manual check as done** (map in a browser, PDF legibility, satellite photos)
  unless a person did it or you say how it was done.

Out of scope for now: finding owners' contact details beyond the public tax roll, hosting
the app, user accounts, and machine-learned weights in the current score. A learned score may
sit beside it once it has been tested on counties it has never seen (D66).

## Conventions

- Python 3.12 with `uv`. Runtime dependencies are listed in `pyproject.toml`.
- Every threshold, weight, regex, code list and path lives in `config.yaml`, not in code.
- Sub-score functions are pure: numbers in, a number out.
- Name `encoding="utf-8"` when reading or writing text, and use LF in CSVs (D44).
- Only `fetch.py` and `acs.py` use the network. Tests block it. `ui_model.py` never imports
  Streamlit.
- The working projection is chosen per county, in meters. Texas is EPSG:32138 (D37).
  `gis_acres` comes from geometry, never from `legal_acres`.
- `pct_floodplain` and `tract_growth_pct` are 0 to 100, slope is in percent, distances are
  in miles.
- State-only settings go in that source's `overrides`, so other states don't change (D41).

## Determinism

- Every stage sorts by `prop_id` before writing.
- Rank by full-precision score (high first), then `gis_acres` (high first), then `prop_id`.
- The CSV shows two decimals. The ten sub-scores add up to the total within 0.1.
- `flags` is a sorted list joined with `;`. Read it as `df['flags']`, because `df.flags` is a
  pandas attribute.

## Sample and demo

`docs/sample/` and `docs/demo/sample-county.html` are built from invented parcels by
`scripts/build_sample_report.py`. Rebuild them after changing the score or the outputs, and
never put real parcels in them. The one exception is the demo's front page, Kaufman County, built by
`scripts/build_county_page.py --front` (D64, D70). It shows real parcels, but never owners, addresses or
parcel numbers. Its look and behavior are in `src/parcels/webapp/`, which the dashboard uses too. After changing
them, run the script with `--page-only kaufman-county-tx --front`, which needs no raw data (D71).

## Adding a decision

Record a choice that someone could later question as the next D number in
`docs/decisions.md`: what was chosen, why, and what it changes.
