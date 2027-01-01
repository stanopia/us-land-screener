# Does high-scoring land get developed more often? The result

**Yes in Kaufman County, where the tool was built. Not everywhere.** Land that scored
higher in 2019 was more often split into lots by 2026 in Kaufman County, Texas, and in
Buncombe County, North Carolina. In Johnston County, North Carolina, the score did no better
than a coin flip. And in all three, one simple rule, how close the land is to a city, did at
least as well as the whole score. The plan, written before the results were seen, is in
[METHOD.md](METHOD.md). Scores are screening leads, not appraisals.

![How well each measure picked land that became lots](outcomes.png)

## Main points

1. **Kaufman passed the main test.** A parcel later turned into lots had outscored one that
   wasn't 72% of the time (95% range 62% to 78%; 50% is a coin flip), which the
   plan calls strong. Of the land graded A,
   15% became lots, against 5% of B and under 1% of C.
2. **The claim doesn't hold in general.** Buncombe passed at 64% (57% to 71%), a moderate link, but Johnston
   failed at 47% (40% to 55%). The plan said all three had to pass.
3. **Ten factors did not beat one.** Ranking land by distance to a city alone gave 77% in
   Kaufman, 63% in Johnston and 71% in Buncombe. That is a clear win over the score in
   Johnston and Buncombe, and a tie in Kaufman.
4. **The weights are not special.** The published weights beat 76% of random weights in
   Kaufman, 70% in Buncombe and 31% in Johnston. Better than the middle in two counties, but
   well inside what chance choices give.
5. **The value factor pointed the wrong way in all three.** Land valued below its neighbors
   was less likely to become lots. The [sales test](../sales_check/RESULTS.md) agrees: such
   land is usually just cheaper.
6. **Rankings are steady under small changes to the weights, not under large ones.** See below.

## The numbers

Each cell is the chance that a parcel later turned into lots had outscored one that wasn't,
with its 95% range. 50% is a coin flip.

| Measure | Kaufman, 2019 to 2026 | Johnston, 2023 to 2026 | Buncombe, 2019 to 2026 |
|---|---|---|---|
| Vacant parcels scored | 2,350 | 2,812 | 1,958 |
| Turned into lots | 114 (4.9%) | 103 (3.7%) | 64 (3.3%) |
| **Full 100-point score (main test)** | **72% (62 to 78)** | **47% (40 to 55)** | **64% (57 to 71)** |
| Closeness to a city alone | 77% (71 to 82) | 63% (55 to 71) | 71% (62 to 79) |
| Score minus closeness, in points | -5 (-13 to 1) | -16 (-26 to -7) | -7 (-13 to -1) |
| Land score (without owner and value) | 75% (65 to 82) | 50% (43 to 58) | 68% (60 to 75) |
| Every factor weighted equally | 68% (60 to 75) | 50% (42 to 57) | 62% (56 to 69) |
| Random weights, middle result | 64% | 50% | 60% |
| Acreage alone | 62% (57 to 67) | 58% (53 to 63) | 59% (53 to 65) |

### Share turned into lots

| Group | Kaufman | Johnston | Buncombe |
|---|---|---|---|
| A | 27 of 180 (15.0%) | 1 of 65 (1.5%) | 0 of 1 |
| B | 85 of 1,848 (4.6%) | 75 of 2,037 (3.7%) | 13 of 293 (4.4%) |
| C | 2 of 322 (0.6%) | 27 of 710 (3.8%) | 51 of 1,664 (3.1%) |
| Top 50 | 9 (18.0%) | 1 (2.0%) | 2 (4.0%) |
| Top tenth against the rest | 3.8 times (1.7 to 7.0) | 1.3 times (0.7 to 2.1) | 0.9 times (0.4 to 2.1) |

Buncombe's score separated better from worse land overall, but its very best scores were no
more likely to become lots.

### Each factor alone (exploratory)

| Factor | Points | Kaufman | Johnston | Buncombe |
|---|---|---|---|---|
| Slope | 14 | 56% | **37%** | 50% |
| Road | 16 | **58%** | 50% | **64%** |
| City | 16 | **60%** | 52% | **64%** |
| Growth | 12 | **72%** | 51% | 56% |
| Shape | 6 | 46% | **55%** | **35%** |
| Owner | 6 | 50% | **55%** | 48% |
| Wetlands | 8 | 49% | 52% | 51% |
| Soils | 8 | 50% | **62%** | **55%** |
| Canopy | 4 | **52%** | 49% | **69%** |
| Value | 10 | **42%** | **32%** | **42%** |

Bold means the 95% range excludes 50%. With 30 checks, one or two would do so by luck. The
city factor does worse than plain distance.

### Land inside city limits (checked after seeing the results)

The city factor gives full points to land within a mile of a city and only 70% of them to land
inside one. What happened was the reverse:

| Share turned into lots | Kaufman | Johnston | Buncombe |
|---|---|---|---|
| Inside city limits | 47 of 282 (17%) | 24 of 129 (19%) | 14 of 116 (12%) |
| Outside, within a mile | 48 of 758 (6%) | 28 of 864 (3%) | 19 of 366 (5%) |

This look was not in the plan, so treat it as a lead to test, not a finding.

### Repeat checks of the main test

| Check | Kaufman | Johnston | Buncombe |
|---|---|---|---|
| Only parcels of similar size | 71% (62 to 78) | 47% (40 to 55) | 65% (57 to 72) |
| 10 or more new lots | 75% (66 to 82) | 47% (39 to 55) | 65% (54 to 74) |
| Only outside city limits | 77% (66 to 85) | 48% (40 to 58) | 66% (58 to 74) |
| Built on, split or not | 52% (47 to 58) | 47% (42 to 52) | 58% (55 to 62) |

None changes a county's answer about lots. In Kaufman the score says nothing about which land
gets a building of any kind. Most of those are not subdivisions: 427 parcels were built on
and 114 became lots.

## How much rankings move when the weights change

How many of the top 50 stay in the top 50 (the middle draw, and the range covering 95% of draws):

| Change to the weights | Kaufman, published | Kaufman, 2019 | Johnston | Buncombe |
|---|---|---|---|---|
| Each moved by up to 25% | 46 (41 to 49) | 45 (39 to 49) | 45 (41 to 48) | 45 (41 to 48) |
| Each moved by up to 50% | 41 (29 to 47) | 39 (29 to 47) | 39 (31 to 46) | 40 (34 to 46) |
| Any weights at all | 18 (6 to 38) | 19 (7 to 36) | 17 (7 to 33) | 24 (14 to 34) |

By the plan's labels, Kaufman's published list is steady for changes up to 50% and fragile if
someone disagrees with the weights entirely. 34 of its top 50 stay there in at least 90% of
the small changes, and 22 in the large ones. Parcels in those groups don't depend on fine
choices of weight. Removing a factor completely is a bigger change, and
[FINDINGS.md](../FINDINGS.md) shows that it can replace most of the top 20.

## What this does and doesn't mean

- **In Kaufman, the grade carries real information about what gets subdivided.** It is still
  a small chance: 85% of A land had not become lots seven years later.
- **Don't assume it works in a new county.** It failed in one of three.
- **It is not proof the score beats common sense.** "Close to a city" did as well or better.
  What the other factors add, such as flagging wetland or steep slopes, is a reason to check a
  parcel, not a better prediction.
- **Some projects were already planned.** The test can't separate a good forecast from a
  subdivision that was under way when the old map was drawn.
- **The score here is the published recipe on old data.** Kaufman's 2019 grades are not its
  published 2025 grades, and the 2019 file has no land-use codes.
- **Three counties are a small sample**, and all three were growing.

## What should change

Nothing was changed. The results suggest proposals for the maintainer to decide, each of
which would need its own test on counties not used here:

1. Stop treating land inside city limits as worth less than land just outside.
2. Lower the value factor's weight, or show value beside the score instead of inside it.
3. Show the distance to a city next to the score, as the simplest check on it.

Refitting the weights to these three counties would only fit their quirks.

## Run it again

```bash
uv run python analysis/outcome_check/setup_data.py 48257   # also 37101 and 37021; prints the next command
uv run python analysis/outcome_check/outcomes.py           # about two minutes; writes results.json
uv run python analysis/outcome_check/weight_test.py out/48257/parcels_public.csv
uv run python analysis/outcome_check/chart.py
```

Parcels stay in `data/`, which is never committed. Only totals are published.

Sources: [Texas land parcels, 2019 and 2026](https://geographic.texas.gov/stratmap/land-parcels.html),
[NC OneMap parcels](https://services.nconemap.gov/secure/rest/services/NC1Map_Parcels/FeatureServer),
the two old North Carolina files listed in the [sales test](../sales_check/RESULTS.md),
[Census population, 2016](https://www2.census.gov/programs-surveys/acs/summary_file/2016/) and
[2019](https://www2.census.gov/programs-surveys/acs/summary_file/2019/),
[Census maps, 2019](https://www2.census.gov/geo/tiger/TIGER2019/) and
[2022](https://www2.census.gov/geo/tiger/TIGER2022/).
