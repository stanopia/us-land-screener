# Land screener analysis

**Start with [FINDINGS.md](FINDINGS.md)**, which answers 12 business questions
about Kaufman County. The SQL behind each answer is in [`queries/`](queries/).

SQL and Excel analysis of the screener's results. Scores are screening leads,
not appraisals. Owner names, mailing details and site addresses are never copied
into the database or workbook.

## Build the files

From the repository folder:

```bash
uv run python analysis/make_sample.py              # made-up sample data
uv run python analysis/build_db.py 99001 99003     # out/analysis/land.db
uv run --with openpyxl python analysis/build_workbook.py   # out/analysis/land.xlsx
```

For a real county, run the screener, then `uv run parcels export-public --county
<fips>`, then pass the FIPS code to `build_db.py`. It reads
`out/<fips>/parcels_public.csv`; use `--csv-name` for another file. The top-50 CSV also loads, but the script warns you, because
averages over the top 50 say nothing about the whole county. Each build replaces
the previous database and workbook, so save your own pivots under another name.

## Tables

| Table | One row is | Joins on |
|---|---|---|
| `counties` | a county | `county_fips` |
| `parcels` | a scored parcel | `county_fips`, `prop_id` |
| `factors` | a score factor and its maximum points | `factor` |
| `factor_scores` | a parcel's points on one factor | `county_fips`, `prop_id`, `factor` |
| `parcel_flags` | a data warning on a parcel | `county_fips`, `prop_id`, `flag` |
| `flag_meanings` | what a warning means | `flag` |
| `funnel` | a screening step in a county | `county_fips`, `step` |

A property ID is only unique inside its county, so always join on both
`county_fips` and `prop_id`. `NULL` means the data is missing, not zero.

To run a query: `sqlite3 -header -column out/analysis/land.db < analysis/queries/01_grades_by_county.sql`

## Add the pivot tables

This step needs LibreOffice, because no Python package used here can write real
pivot tables:

```bash
soffice --headless --accept="socket,host=localhost,port=2002;urp;" &
python3 analysis/add_pivots.py out/analysis/land.xlsx out/analysis/land_pivots.xlsx
```

Use a Python that has LibreOffice's `uno` module. The output has six pivots:
grades by city (share and count), score by size, factor strength by grade, data
warnings, and the screening funnel.
