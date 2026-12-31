# Build on this project

The screener is one idea: **filter every parcel in a county, score what's left, and show your
reasons.** The code is MIT licensed, so you can copy it, change it and use it at work. Start at
the level that fits you.

| You want to | You'll change | Code needed |
|---|---|---|
| [Rank for a different goal](#1-rank-for-a-different-goal) | `config.yaml` | No |
| [Look for different land](#2-look-for-different-land) | `config.yaml` | No |
| [Use a county elsewhere](#3-use-a-county-elsewhere) | `config.yaml` | No |
| [Add a state for everyone](#4-add-a-state) | `config.yaml`, tests | Sometimes |
| [Add your own factor](#5-add-a-factor) | Python | Yes |
| [Use real sale prices](#6-use-real-sale-prices) | Python | Yes |

## Before you start

1. **Fork the repository** on GitHub, or work in your own copy. Then you can change anything
   without affecting anyone else.
2. **Save a copy of your last results.** Each run replaces `out/<county>/`, so copy the folder
   if you want to compare.
3. **After any change, recompute.** Plain `run` reuses earlier steps, so add `--fresh`:

   ```bash
   uv run parcels run --county 48467 --fresh
   ```

If you change the score, one more thing: the grades (A at 70, B at 50) were chosen for the
original weights. With new weights, trust the order more than the letters.

## 1. Rank for a different goal

The weights are in `config.yaml` under `scoring:`. They must add up to 100, and the tool stops
with a message if they don't. This made-up example leans toward open, flat ground, as someone
scouting solar sites might:

```yaml
scoring:
  weights:
    flat: 24
    road: 14
    city: 4
    growth: 2
    shape: 10
    owner: 6
    wetlands: 12
    soils: 4
    canopy: 14
    value: 10
```

It's a starting point to argue with, not a tested recipe. The tool doesn't know where power
lines or substations are, which matters a lot for solar.

If you change `owner`, set `scoring.owner.out_of_state_pts` to the same number.

Below the weights, each factor has its own limits. For example, `slope_zero_pct: 10` means a
10% slope earns nothing.

You can feel the effect first with the sliders on the
[demo page](https://stanopia.github.io/us-land-screener/demo/).

## 2. Look for different land

These settings decide which parcels are scored at all:

| Setting | Now | What it does |
|---|---|---|
| `filters.acres_min`, `filters.acres_max` | 10, 200 | Parcel size |
| `filters.use_codes` | Vacant and farm codes | Land-use codes to keep. Codes differ by state |
| `filters.imp_to_mkt_ratio_max` | 0.10 | Most building value allowed, as a share of market value |
| `exclusions.flood.max_pct_area` | 25 | Most flood-zone area allowed, in percent |
| `exclusions.frontage.max_dist_m` | 30 | Farthest a road can be, in meters |

A state's own settings win over these. Look for `overrides` under `parcels.sources`.

## 3. Use a county elsewhere

Roads, flood zones, elevation, wetlands, soils and Census data download for any state. You
supply the parcel file and say which column is which. The guide has the
[steps](guide.md#screen-a-county-in-any-other-state-bring-your-own-parcels), and the
[state coverage table](state-coverage.md) lists where to look for parcel files.

## 4. Add a state

If a state has one free statewide source, you can make its counties download automatically for
everyone. [CONTRIBUTING.md](../CONTRIBUTING.md#add-a-state) has the steps.

## 5. Add a factor

Say you want distance to a hospital, or to a power line. The path through the code:

1. **Get the data.** Add a download to `src/parcels/fetch.py` and its settings to `config.yaml`.
2. **Measure it.** Add one column per parcel in `src/parcels/enrich.py`. Leave it blank when the
   data is missing. List it in `interim.enriched_required_columns`, so old results recompute.
3. **Score it.** Add an `s_yourfactor` function in `src/parcels/scoring.py`: a number in, points
   out. Call it in `score_all`, and give missing data half points and a flag.
4. **Give it a weight** in `config.yaml`, and take the points from other factors.
5. **Show it.** Add it to `export_csv.py`, `export_map.py` and `export_pdf.py`. Then put each new
   column on the public or private list in `export_public.py`. A test fails until you do.
6. **Test it** with made-up numbers. `tests/test_scoring.py` has short examples.

## 6. Use real sale prices

The value factor compares tax appraisals, because Texas doesn't publish sale prices. If you have
sales data you're allowed to use, `src/parcels/valuation.py` has a slot for it: write one
function that returns `comp_n`, `comp_median_vpa` and `value_ratio` for each parcel, add it to
`SOURCES`, and name it in `valuation.source`. Nothing else has to change.

## Use only part of it

- **The spreadsheet route:** `uv run parcels export-public --county <fips>` writes every scored
  parcel without owner names. Open it in Excel, or use the [SQL and Excel kit](../analysis/README.md).
- **Your own script:** `data/interim/<fips>/scored.parquet` has every parcel, its shape and its
  scores. GeoPandas and QGIS can read it. It contains owner names, so keep it private.

## Rules worth keeping

- Never publish owner names or addresses.
- Flag missing data instead of guessing.
- Call scores leads, not appraisals. Look at a recent aerial photo before acting on one.
- Check each state's rules before mailing owners. Montana, for example, restricts it.

Made something useful? [Share it back](../CONTRIBUTING.md), or open an issue to say what you built.
