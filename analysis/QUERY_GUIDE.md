# How each query works

What each query does, and the reason behind the choice most likely to raise a question.

**Ideas used throughout**
- `JOIN` matches rows from two tables. Parcels are matched on both `county_fips` and
  `prop_id`, because a property ID can repeat in another county.
- `GROUP BY` makes one row per group. `WHERE` filters rows before grouping and `HAVING`
  filters groups after it.
- `SUM(CASE WHEN ... THEN 1 ELSE 0 END)` counts only the rows that meet a condition.
- `100.0 *` forces decimals. In SQLite, dividing two whole numbers drops the remainder.
- `WITH name AS (...)` names a step (a CTE), so a long query reads top to bottom.
- A window function (`OVER (PARTITION BY ...)`) ranks or totals within a group and
  still keeps every row.

| # | How it works | Common question |
|---|---|---|
| 1 | Counts parcels by county and grade, then divides by the county's parcel count | Why group by county? So a second county doesn't blend into the first |
| 2 | Sorts by score and keeps 10 rows | Why not sort by `rank`? It restarts at 1 in each county |
| 3 | Four conditions in `WHERE` | Is 20 acres included? Yes, `BETWEEN` includes both ends |
| 4 | Divides parcels removed by parcels that entered the step | Why not divide by the county total? Later steps would look weak only because few parcels reach them |
| 5 | `EXISTS` marks parcels with a suspicious value, then the average skips them | Why not join to the flags? A parcel with two matching rows would count twice |
| 6 | Counts each flag and joins its meaning | Why leave out `no_acq_date`? It is on every Texas parcel, so it says nothing |
| 7 | Share of A grades per city, with `HAVING` for the 80-parcel minimum | Why a minimum? In a city with 3 parcels, one A is 33% |
| 8 | `CASE` sorts parcels into size bands | Does size cause a higher score? The query shows a small difference, not a cause |
| 9 | Averages points earned and lost for each factor | Why show a percentage too? Factors have different maximums, from 4 to 16 points |
| 10 | `ROW_NUMBER` ranks parcels within each city, and the outer query keeps 3 | Why the outer query? A window function can't be used in `WHERE` |
| 11 | Picks B parcels scoring 65 or more, then finds each one's weakest factor | Why `RANK`? It keeps ties, so the percentages add up to more than 100 |
| 12 | Takes away one factor at a time, ranks again and counts who stays in the top 20 | What is this called? A sensitivity test |
| 13 | Uses the same re-rankings, but keeps each parcel's worst place | Why the worst place? A parcel is only steady if no single factor holds it up |
| 14 | Looks only at parcels with no state code, then groups by the county's answer | Did this change any grade? No, it is a check beside the score |
| 15 | Uses `julianday` to turn two dates into years, then counts by grade | Why leave parcels without dates out of the percentage? A missing date doesn't mean a recent deed |

## The question behind all of them

*How far can you trust the ranking?* Use it to decide what to research first. It is
built from appraised values and map data, not sale prices or site visits, and
question 12 shows that the exact order depends on the factor weights.
