# Business questions, easy to hard

Write each query yourself and save it as `queries/01.sql`, `queries/02.sql` and
so on. The hints name the tools to use, not the answer. The checks are for the
**made-up sample data** only, so you can tell whether a query is right.

To open the database on a Mac: `sqlite3 -header -column out/analysis/land.db`.
Type `.tables` to list the tables, `.schema parcels` to see the columns and
`.quit` to leave. To run a saved query:
`sqlite3 -header -column out/analysis/land.db < analysis/queries/01.sql`.

## Easy: one table

**1. How many A, B and C parcels does each county have?**
Why it matters: it shows how much there is to work with.
- Hint: `COUNT(*)` with `GROUP BY` on two columns.
- Check: 6 rows that add up to 600.

**2. Which 10 parcels score highest, and where are they?**
Why it matters: this is the first call list.
- Hint: `ORDER BY ... DESC` and `LIMIT`. Can you use `rank` here, or does it restart in each county?
- Check: the top score is 81.84, and two of the ten are in County B.

**3. Which parcels are 20 to 50 acres, outside city limits and within 2 miles of a city?**
Why it matters: it matches a typical small-subdivision brief.
- Hint: combine conditions in `WHERE`. `inside_city` is 1 or 0.
- Check: 96 parcels.

**4. What share of parcels does each screening step remove?**
Why it matters: it shows which rule does most of the work.
- Hint: divide by the parcels that *entered* the step, which you can get from `remaining` and `removed`. If you get only zeros, look up integer division.
- Check: the flood step removes 15.7% in County A.

## Medium: joins and grouping

**5. What is the average appraised value per acre by grade, leaving out suspicious values?**
Why it matters: bad values can distort an average.
- Hint: suspicious parcels have the `value_suspect` flag. Look up `NOT EXISTS`. Then run it without the filter and compare.
- Check: 46 parcels are left out. The A average rises from about $8,599 to $8,921.

**6. Which data warnings are most common, and what do they mean?**
Why it matters: a reader should know how far to trust the results.
- Hint: join `parcel_flags` to `flag_meanings`. One flag is on every parcel by design, so decide how to treat it.
- Check: after that one, `no_comps` is the most common, on 14.5% of parcels.

**7. Among cities with at least 80 parcels, which has the highest share of A grades?**
Why it matters: it tells a buyer where to focus.
- Hint: `HAVING` filters groups, while `WHERE` filters rows. `SUM(CASE WHEN ... THEN 1 ELSE 0 END)` counts only some rows.
- Check: 5 cities qualify, and the best has 14.3%.

**8. Do bigger parcels score better?**
Why it matters: it tests a common assumption.
- Hint: make size bands with `CASE`, then group by them. Show the count in each band as well, and be careful with a band that has few parcels.
- Check: 4 bands (under 25, 25 to 50, 50 to 100, 100 and over). All four averages are within 2 points of each other.

## Hard: subqueries and window functions

**9. Which factors cost parcels the most points?**
Why it matters: it explains why good land misses an A.
- Hint: join `factor_scores` to `factors` and compare points with `max_points`. Should you rank by points lost or by share of the maximum? They give different answers.
- Check: population growth loses the most points on average, 7.72.

**10. What are the top 3 parcels near each city?**
Why it matters: it gives a balanced list instead of one crowded area.
- Hint: `ROW_NUMBER() OVER (PARTITION BY ... ORDER BY ...)` in a CTE (`WITH`), then filter outside it. Decide what breaks a tie.
- Check: 21 rows, 3 for each of 7 cities.

**11. Which B parcels are within 5 points of an A, and what is each one's weakest factor?**
Why it matters: some weaknesses can be fixed or negotiated, and others can't.
- Hint: build it in steps with two CTEs. Measure weakness as a share of `max_points`. Two factors can tie for weakest, so think about `RANK` or `ROW_NUMBER`.
- Check: 95 parcels qualify.

**12. How much would the top 20 in each county change without the value factor?**
Why it matters: appraised values are noisy, so a careful analyst tests how much the ranking depends on them.
- Hint: subtract the value points from the score, rank again within each county, and count parcels in the top 20 both times. Break ties by larger acreage, then by `prop_id`.
- Check: 11 stay in County A and 12 in County B.

## Excel pivots

Start with a cell inside the named table, then Insert > PivotTable.

**A. Grades by county** (Parcels). Show counts, then switch to percent of row. Hint: "Show Values As".

**B. Size and score** (Parcels). Group `gis_acres` into bands and show the average score. Hint: right-click a row value, then Group. Compare it with your answer to question 8. Excel's bands are all the same width, so they won't match exactly.

**C. Factor strengths by grade** (Factor scores). Average `share_of_max` with factors down and grades across, then add a color scale. Hint: the field shows Sum at first.

**D. Data warnings by county** (Flags). County A has more parcels than County B. Is a raw count a fair comparison?

**E. Screening funnel** (Funnel). Chart `remaining` by step for one county, with a slicer to switch county. Hint: the step number keeps the order right.

## Get a review

Paste a query or describe a pivot in the project thread. Say what you expected
and what you got. The review will point to the problem before giving any fix.
