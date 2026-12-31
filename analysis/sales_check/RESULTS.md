# Do higher scores go with higher sale prices? The result

**Not proven.** In Johnston County, North Carolina, the main test, land that scored
higher did not reliably sell for more per acre. In Buncombe County there was a weak
link. The plan, written before the results were seen, is in [METHOD.md](METHOD.md).
Scores are screening leads, not appraisals, and this test supports saying so.

![How closely each measure followed sale prices](chart.png)

## Main points

1. **The land score failed the main test.** Its link with price per acre in Johnston
   was 0.12, with a 95% range of -0.11 to 0.36. That range includes zero, so there may
   be no link at all. (0 is no link, 1 is a perfect one.)
2. **It passed weakly in Buncombe**, at 0.21 (0.03 to 0.39). The top third of land
   scores sold for about 1.5 times as much per acre as the bottom third (1.1 to 2.3
   times). The plan said the claim holds only if both counties pass, so it doesn't hold.
3. **The value factor finds cheap land, not hidden bargains.** Among parcels with the
   same neighbours' value, one the county valued 10% lower sold for about 6% less in
   Johnston and 10% less in Buncombe. A true bargain would have sold for about the same.
   This used the 92 and 83 sales made after the county set its values. Looking only at
   parcels valued below their neighbours, the ones the factor rewards, gives no sign of
   bargains either.
4. **The full 100-point score had no link with price** in either county (-0.01 in both).
   Part of that is by design: ten points reward cheap land, which cancels what the
   land score picks up.
5. **The county's own value was a far better guide to price**, at 0.75 and 0.74. That
   also shows the sales were matched to the right parcels.

## The numbers

Each cell is the rank correlation with price per acre, after removing acreage and
sale year, with its 95% range.

| Measure | Johnston | Buncombe |
|---|---|---|
| Market sales tested | 114 | 151 |
| Median price per acre | $11,769 | $8,649 |
| **Land score (main test)** | **0.12 (-0.11 to 0.36)** | **0.21 (0.03 to 0.39)** |
| Full 100-point score | -0.01 (-0.24 to 0.22) | -0.01 (-0.20 to 0.19) |
| Land score, equal weights | 0.17 (-0.05 to 0.38) | 0.30 (0.11 to 0.47) |
| Weights fitted to other sales | 0.18 (-0.05 to 0.39) | 0.38 (0.22 to 0.52) |
| Closeness to a city alone | 0.28 (0.05 to 0.49) | 0.12 (-0.08 to 0.32) |
| County value per acre | 0.75 (0.65 to 0.82) | 0.74 (0.64 to 0.82) |
| Top third vs bottom third, price per acre | 1.36x (0.85 to 2.05) | 1.51x (1.08 to 2.30) |
| Effect of a parcel's value ratio (0 bargain, 1 none) | 0.60 (0.44 to 0.72) | 1.05 (0.81 to 1.31) |

### Each factor alone (exploratory)

| Factor | Points | Johnston | Buncombe |
|---|---|---|---|
| Slope | 14 | **-0.29** (-0.47 to -0.10) | **0.23** (0.10 to 0.36) |
| Road | 16 | 0.08 (-0.11 to 0.28) | 0.12 (-0.06 to 0.29) |
| City | 16 | 0.10 (-0.12 to 0.33) | 0.08 (-0.13 to 0.28) |
| Growth | 12 | 0.19 (-0.01 to 0.38) | 0.12 (-0.06 to 0.29) |
| Shape | 6 | 0.04 (-0.15 to 0.22) | -0.02 (-0.19 to 0.17) |
| Wetlands | 8 | **0.21** (0.03 to 0.37) | -0.13 (-0.29 to 0.02) |
| Soils | 8 | **0.22** (0.02 to 0.42) | **0.22** (0.05 to 0.37) |
| Canopy | 4 | 0.06 (-0.14 to 0.26) | **0.44** (0.26 to 0.58) |
| Value | 10 | **-0.51** (-0.63 to -0.35) | **-0.57** (-0.69 to -0.43) |

Bold means the range excludes zero. With 18 checks, about one would do so by luck.
Only soils and value clearly point the same way in both counties. Flat land sold for less in
Johnston and more in Buncombe, so one set of weights is unlikely to suit every county.

### Repeat checks of the main test

| Check | Johnston | Buncombe |
|---|---|---|
| Sales from 2021 on | 0.11 (-0.16 to 0.38), 89 sales | No sales that late |
| Middle 90% of prices | 0.10 (-0.13 to 0.32), 102 | 0.18 (-0.01 to 0.37), 135 |
| Only near the same city | 0.13 (-0.14 to 0.37), 86 | 0.14 (-0.07 to 0.33), 138 |
| Multi-parcel deeds added | 0.08 (-0.13 to 0.28), 171 | Not marked in the file |

None changes the Johnston answer. Two of them pull Buncombe's range down to include
zero, so that link is fragile.

## How the sales were chosen

| Step | Johnston | Buncombe |
|---|---|---|
| Scored parcels | 2,815 | 1,997 |
| With a price, since the start date | 352 | 278 |
| Market sale | 122 | 213 |
| Alone on its deed | 114 | 155 |
| At least $500 an acre | 114 | 151 |

## What this does and doesn't mean

- **The score is still a way to sort and explain a long list.** It isn't evidence that a
  high-ranked parcel is worth more, and nobody should price land with it.
- **The test can miss a weak link.** With 114 sales, only a link of about 0.26 or more
  would usually be found.
- **It may understate the score.** Land bought and then built on or split had already
  left the file, and that may include the best sites.
- **Price is not approval.** The score was built to find land that could be entitled.
  Whether high-scoring land is more often subdivided or built on is a different test.
- **It says nothing certain about Kaufman.** Texas doesn't disclose sale prices.

## What should change

Nothing in the weights yet. Weights fitted to these sales did only slightly better than
equal weights when judged on sales they had not seen, and the two counties disagree on slope,
so refitting now would be fitting noise. More useful next steps:

1. Describe the value factor as "valued below its neighbours", not as a bargain.
2. Test more North Carolina counties that publish prices, to get several hundred sales.
3. Test whether high-scoring land was later split or built on.

## Run it again

```bash
uv run python analysis/sales_check/prepare.py    # downloads, then prints the next command
uv run python analysis/sales_check/evaluate.py   # about two minutes; writes results.json
uv run python analysis/sales_check/chart.py
```

Sales and parcels stay in `data/`, which is never committed. Only totals are published.

Sources: [Johnston County parcels](https://services.arcgis.com/rD2ylXRs80UroD90/arcgis/rest/services/Johnston_County_NC_Parcels_2020/FeatureServer/0),
[Buncombe County parcels](https://services.arcgis.com/zTM0LZtJeE1HzO09/arcgis/rest/services/Buncombe_County_Parcel_Snapshot_from_2019/FeatureServer/0),
[North Carolina excise tax on deeds](https://www.ncleg.gov/EnactedLegislation/Statutes/HTML/BySection/Chapter_105/GS_105-228.30.html),
[sale codes, as listed by Cabarrus County](https://www.cabarruscounty.us/files/assets/public/v/2/tax-administration/revaluation/documents/schedule-of-values-chapter2-sales-utilization-fair-market-value.pdf),
[Johnston revaluation dates](https://www.johnstonnc.gov/revaluation).
