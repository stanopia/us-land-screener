# Land screener analysis

**Start with [FINDINGS.md](FINDINGS.md)**, which answers 15 business questions
about Kaufman County. The SQL behind each answer is in [`queries/`](queries/),
and [QUERY_GUIDE.md](QUERY_GUIDE.md) explains how each query works.

SQL and Excel analysis of the screener's results. Scores are screening leads,
not appraisals. Owner names, mailing details and site addresses are never copied
into the database or workbook.

**[Do higher scores go with higher sale prices?](sales_check/RESULTS.md)** tests the
scores against 265 real land sales in two North Carolina counties. The full
score had no link with price in either one.

**[Does high-scoring land get developed more often?](outcome_check/RESULTS.md)** scores vacant
land on old maps and checks what became lots. It did in two of three counties, Kaufman
included, but distance to a city alone did as well or better. The same page measures how far
rankings move when the weights change.

## Download the sample workbook

**[Download land_sample.xlsx](https://github.com/stanopia/us-land-screener/raw/main/analysis/sample/land_sample.xlsx)**
(0.5 MB). It has eight pivot tables, two charts, the data behind them and a glossary.
Every parcel in it is made up, so use it to see how the analysis works, not for its numbers.
The real results are in [FINDINGS.md](FINDINGS.md).

## Build the files

From the repository folder:

```bash
uv run python analysis/make_sample.py              # made-up sample data
uv run python analysis/build_db.py 99001 99003     # out/analysis/land.db
uv run --with openpyxl python analysis/build_workbook.py   # out/analysis/land.xlsx
```

For a real county, run the screener, then `uv run parcels export-public --county
<fips>`, then pass the FIPS code to `build_db.py`. It reads
`out/<fips>/parcels_public.csv`; use `--csv-name` for another file. The top-50 CSV also loads, but the script warns
you, because averages over the top 50 say nothing about the whole county. Each build
replaces the previous database and workbook, so save your own pivots under another name.

## Tables

| Table | One row is | Joins on |
|---|---|---|
| `counties` | a county | `county_fips` |
| `parcels` | a scored parcel | `county_fips`, `prop_id` |
| `factors` | a score factor and its maximum points | `factor` |
| `factor_scores` | a parcel's points on one factor | `county_fips`, `prop_id`, `factor` |
| `parcel_flags` | a data warning on a parcel | `county_fips`, `prop_id`, `flag` |
| `flag_meanings` | what a warning means | `flag` |
| `parcel_checks` | a parcel checked against the county's own roll | `county_fips`, `prop_id` |
| `funnel` | a screening step in a county | `county_fips`, `step` |

`parcel_checks` is optional. It is filled only when `out/<fips>/parcel_checks.csv`
exists, and it never changes a score or grade.

A property ID is only unique inside its county, so always join on both
`county_fips` and `prop_id`. Where several mapped shapes share one ID, the best-ranked keeps it and
the others get `-2`, `-3` and so on. `parcels.account_id` is the ID as published, so count that
if you need tax accounts. `NULL` means the data is missing, not zero.

To run a query: `sqlite3 -header -column out/analysis/land.db < analysis/queries/01_grades_by_county.sql`

## Add the pivot tables

This step needs LibreOffice, because no Python package used here can write real
pivot tables:

```bash
soffice --headless --accept="socket,host=localhost,port=2002;urp;" &
python3 analysis/add_pivots.py out/analysis/land.xlsx out/analysis/land_pivots.xlsx
```

Use a Python that has LibreOffice's `uno` module. The pivots cover
grades by city (share and count), score by size, factor strength by grade, data
warnings and the screening funnel. If the county checks are loaded, there are two
more, for land use and last deed.

`sample/land_sample.xlsx` is this step's output for the two made-up counties. Rebuild it
after changing the score or the workbook, and never put real parcels in it.

## Redraw the findings charts

```bash
uv run python analysis/findings_charts.py
```

It reads the county totals in `images/kaufman_totals.json`. Add `--db` to recount them from
a database of one real county.
