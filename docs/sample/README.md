# Sample report

**Everything here is made up:** the parcels, owners, roads, cities and values. It shows
what the screener produces, without any real person's details. The scoring and layout come
from the screener's own code.

![One-page report for an invented parcel: score and grade, small map, points for ten factors, facts and appraised value](sample-report.png)

| File | What it is |
|---|---|
| [sample-report.pdf](sample-report.pdf) | The one-page brief a run writes for its best parcel |
| [sample-top50.csv](sample-top50.csv) | The ranked top 50. A real one also has latitude, longitude and a map link |

**Prefer to click around?** The [made-up county page](https://us-land-screener.pages.dev/sample-county.html) lets
you explore this made-up county and change the weights in your browser.

A real run also writes an interactive map. The [Kaufman County picture](../images/kaufman-map.png)
shows real results without owner details, and the [case study](../case-study.md) explains them.

Scores are screening leads, not appraisals. In the CSV, `offer_low` and `offer_high` are 30%
and 40% of the appraised value. They are arithmetic, not a recommended price.

To rebuild these files: `uv run python scripts/build_sample_report.py`
