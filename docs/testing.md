# How it's tested

[![Tests](https://github.com/stanopia/us-land-screener/actions/workflows/tests.yml/badge.svg)](https://github.com/stanopia/us-land-screener/actions/workflows/tests.yml)

Every change runs the tests on Mac, Windows and Linux. They use made-up parcels and no
internet connection, so anyone can run them in about a minute:

```bash
uv run pytest -q
```

## Results

Measured on January 1, 2027, on Linux:

| | |
|---|---:|
| Tests | More than 500. All pass, except 1 that is skipped |
| Code run by the tests | 93%, counting both outcomes of each decision |
| Least covered file | The dashboard page, 77% |

The skipped test needs the real Kaufman County files, which hold owner names and are never
published. It checks that Kaufman's top 50 stays the same to the last byte, and it is run by
hand on a computer that has the files.

Each [Linux run](https://github.com/stanopia/us-land-screener/actions/workflows/tests.yml) adds a
table of coverage by file to its summary page, and fails if the total drops below 90%. Coverage
shows which code ran, not that it's right. The checks below matter more.

## Three kinds of test

| Kind | Tests | What it covers | Run only these |
|---|---:|---|---|
| Unit | About 285 | One function or module, such as the points for a 6% slope | `uv run pytest -m unit` |
| Integration | About 205 | Parts working together through real files or the command line, with made-up downloads | `uv run pytest -m integration` |
| End to end | 23 | The whole tool: a county goes in, and the map, CSV, PDF and dashboard come out | `uv run pytest -m e2e` |

## Sample in, expected result out

[A made-up county](../tests/fixtures/sample_county/parcels.csv) has 19 parcels, and each one tests
one rule. The expected result was written by hand before the tool ran. A few of them:

| Parcel | What's special | Expected |
|---|---|---|
| S08 | 20% in the flood zone | Ranked, because up to 25% is allowed |
| S16 | 60% in the flood zone | Removed: flood |
| S17 | 500 meters from a road | Removed: no road |
| S12 | Buildings are 30% of the value | Removed: not vacant |
| S19 | Same shape as S01, but no owner name | Dropped as a duplicate |
| S09 | 60% wetland | Ranked, but graded C |

The [expected scores](../tests/fixtures/sample_county/expected_top50.csv) come from plain arithmetic,
not from the tool. For example, S10 has a 6% slope. Full points stop at 2% and zero starts at 10%,
so it gets half of 14, which is 7. The test compares every factor for all ten ranked parcels.

## Do the tests notice mistakes?

We broke the code on purpose in 19 ways, one at a time. For example, we counted overlapping flood
zones twice, took the better soil rating instead of the worse one, and kept old scores after a
failed run. Six of those first got past the tests, so we added a test for each. Now 18 of the 19
are caught.

The one still missed: a parcel inside a city, at distance 0, should score 0.7 of the city points.
If that rule broke, no test would fail.

## Checks on the data

| Problem in the data | What happens |
|---|---|
| A needed column is missing, or its numbers are stored as text | The run stops and names the column |
| The parcel file is damaged or empty | The run stops and names the file |
| Two rows have the same shape | One is kept, by a fixed rule |
| A shape crosses itself | It's repaired |
| A parcel has no shape or no building value | It's left out of the ranking |
| Wetland, soil or tree data is missing | That factor scores half, and the parcel is flagged |
| A census tract has no count | It stays blank and is never read as zero |
| The server sends fewer parcels than it says it has | The download fails instead of saving part of a county |

`uv run parcels check-data` checks your own files before a run.

## When something goes wrong

Errors a user can fix give a short message, not a page of code. These are real ones:

```text
$ parcels run --county 40999        # a half-finished parcel file
Problem with the parcels data: cannot read parcels.gpkg: ...
Run `parcels check-data` for the full list of sources, or `parcels fetch` to download what is missing.

$ parcels run --county 40999        # a file without the value column
Problem with the parcels data: mapped columns absent from the parcel file: mkt_value->MKT (parcels.source 'file', field_map.file).

$ parcels score --county 40999      # steps run out of order
no data at data/interim/40999/enriched.parquet; run `parcels enrich` first
```

The dashboard shows the same messages in a red box and stays open. If a download breaks off
partway, the last good copy stays in place.

## What the tests can't tell you

- **If a lead is any good.** That was checked against [satellite photos](case-study.md) and
  [real sales](../analysis/sales_check/RESULTS.md), with mixed results.
- **If a public website has changed.** The tests never go online, so a renamed column on a
  government server only shows up in a real run.
- **If it looks right.** A person still has to look at the map, the PDF and the dashboard.
- **If a full run works on your own Windows PC.** A separate check installed the tool on a clean
  Windows Server machine and ran two real counties from start to finish (D60). No person has
  confirmed it on their own PC yet.
