# Finding land leads in Kaufman County

Kaufman County, Texas, has 94,636 parcel records on its 2025 tax roll. This screener uses
free public data to narrow them to 2,836, then ranks those to pick 50 to research first.

![Bar chart of parcel records left after each filter, from 94,636 down to 2,836](images/kaufman-funnel.png)

Ten factors, led by road access and distance to a city, score each survivor from 0 to 100:
481 graded A, 2,072 B and 283 C. **A score is a lead to research, not an appraisal.**

| Median parcel | Top 50 | All 2,836 |
|---|---|---|
| Population growth in its census tract, 2021 to 2024 | 27.6% | 2.0% |
| Appraised value per acre, as a share of similar nearby land | 52% | 100% |

The score rewards both, so some gap is expected. Soils barely sort: the average parcel
earns 0.01 of 8 points, as nearly all rate very limited for septic systems or foundations.

**SQL finding:** the order is a starting point. Without population growth, or without the
value comparison, only 4 of the top 20 parcels stay in the top 20.

**Excel finding:** growth and location separate the grades. A parcels average 78% of growth
points and 92% of city-distance points. C parcels average 3% and 19%.

The [analysis folder](../analysis/FINDINGS.md) has the queries and the full results.

## What the data cannot say

- Vacancy is inferred for 71% of parcels, which have no land-use code or building value. In
  satellite photos of the top 10, 6 were open land with road access, 3 had been built on and
  1 was unclear.
- Value uses tax appraisals, not sale prices. 130 parcels had no comparison.
- Higher scores did not mean higher prices in a [test on 265 North Carolina sales](../analysis/sales_check/RESULTS.md).
- Not screened: zoning, utilities, title, years owned.

SQL, Excel and photo review: AI-assisted. Data: StratMap and public federal and state maps.
