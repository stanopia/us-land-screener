# What the Kaufman County results say

Source: the screener's run for Kaufman County, Texas (tax year 2025, 2,836 scored
parcels). Scores are screening leads, not appraisals. This page has totals only,
with no individual parcels. Each answer comes from the query of the same number in
[`queries/`](queries/), and the pivots in the workbook repeat the main ones. To try the
workbook, download the [sample version](README.md#download-the-sample-workbook), which
holds made-up parcels.

## Main points

1. **Screening removes 97% of the county.** Of 94,636 parcels, 2,836 are left to
   score, and 481 of those (17.0%) earn an A.

   ![Bar chart of parcel records left after each filter, from 94,636 down to 2,836](../docs/images/kaufman-funnel.png)

2. **Growth and location separate the grades.** A parcels average 78% of the
   growth points and 92% of the city-distance points. C parcels average 3% and 19%.
   Grades are built from these factors, so this shows what drives them, not whether they
   are right.

   ![Dot plot of the share of each factor's points earned by A and C parcels. The widest gaps are population growth, 78% against 3%, and distance to a city, 92% against 19%](images/factor-points-by-grade.png)

3. **The top of the list depends on two factors.** Take out either population
   growth or the value comparison, and only 4 of the top 20 stay in the top 20.
   A steadier shortlist is the 23 parcels that stay in the top 200 whichever single
   factor is removed. Four of them never leave the top 50.

   ![Bar chart of how many top 20 parcels stay when one factor is taken out: 4 without value or growth, 13 without city distance or shape, and 15 to 20 without the others](images/top-20-without-a-factor.png)

4. **Soil barely helps rank land here.** Parcels average 0.2% of the 8 soil points,
   so almost every parcel loses them. Without the soil factor, the top 20 is the same.
5. **The missing land-use codes were mostly harmless.** The state data has no code for
   2,008 parcels. The county's own roll confirms 95.4% of those as vacant or farm land.

## Does the score hold up outside its own data?

Three checks looked beyond the screener's own numbers. One passed in Kaufman, with a catch.

- **What got developed:** of Kaufman's vacant land in 2019, 15% of A parcels had been split
  into lots by 2026, against 5% of B and under 1% of C. Distance to a city alone did as
  well, and the score failed the same [test](outcome_check/RESULTS.md) in one of two other counties.
- **Sale prices:** in a [test on 265 land sales](sales_check/RESULTS.md) in two North
  Carolina counties, the full score had no link with price per acre. Texas doesn't publish
  sale prices, so the test can't be run in Kaufman.
- **Satellite photos:** of Kaufman's top 10, 6 were open land with road access, 3 had
  been built on and 1 was unclear ([case study](../docs/case-study.md)).

## The 15 questions

| # | Question | Answer |
|---|---|---|
| 1 | How many of each grade? | A 481 (17.0%), B 2,072 (73.1%), C 283 (10.0%) |
| 2 | Where are the top 10? | Near seven different cities, all within 0.75 miles. Scores run from 81.39 to 85.53 |
| 3 | How many are 20 to 50 acres, outside city limits and within 2 miles of a city? | 463 |
| 4 | Which screening step removes the most? | The acreage rule removes 79.5% of the parcels that reach it, land use 73.1%, flood 26.4%, road frontage 24.4%, government ownership 2.6% |
| 5 | Average appraised value per acre by grade? | A $17,780, B $18,245, C $16,150, leaving out 107 parcels with suspicious values |
| 6 | Most common data warning? | 70.8% of parcels have no state land-use code, so the screener used "no building value" instead |
| 7 | Best city, with at least 80 parcels nearby? | Seven Points, where 44.5% earn an A, then Forney (43.7%) and Scurry (42.5%). Oak Ridge is lowest at 1.8% |
| 8 | Do bigger parcels score better? | Barely. Averages run from 61.6 (10 to 25 acres) to 63.2 (100 to 200 acres) |
| 9 | Which factors cost the most points? | Population growth (8.42 of 12), soils (7.99 of 8), value comparison (7.69 of 10) |
| 10 | Top 3 near each city? | 76 parcels near 26 cities. Run the query for the list |
| 11 | What holds back B parcels within 5 points of an A? | 516 parcels qualify. Soil is a weakest factor for 95.0% and the owner signal for 94.6%, then value (36.2%) and growth (28.7%). Ties count under each factor |
| 12 | How much does the top 20 depend on one factor? | Without value 4 stay, without growth 4, without shape or city distance 13, without soils or wetlands all 20 |
| 13 | Which parcels rank well whichever factor is removed? | 23 stay in the top 200. Four of those have a suspicious value, so check them first |
| 14 | What does the county say about parcels with no state land-use code? | 1,915 confirmed as vacant or farm, 56 need a review, 37 are not in the roll |
| 15 | How long since the last deed? | Of the parcels with a deed before the tax date, over 20 years for 11.1% of A, 13.1% of B and 15.7% of C parcels |

## Limits

- Appraised value is not a sale price. Texas doesn't publish sale prices, so the
  value comparison is noisy.
- "Nearest city" is the closest city limit. The parcel may not be in that city, and
  some of those cities are in neighboring counties.
- Population growth covers 2021 to 2024 by census tract, so every parcel in a tract
  gets the same figure.
- Questions 14 and 15 use the Kaufman Central Appraisal District's 2025 roll. These
  checks never change a score or grade. The roll is newer than the state data, so a
  "review" may be a recent change. A deed is not always a sale: 377 parcels have no
  deed date, and 167 have one after the tax date.
