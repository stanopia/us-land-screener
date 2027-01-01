# Does high-scoring land get developed more often? The plan

This plan was written before any score was compared with any outcome. Only row counts,
field meanings and file dates had been looked at. The result is in
[RESULTS.md](RESULTS.md), whichever way it went.

## Why this test

The [sales test](../sales_check/RESULTS.md) found no reliable link between the scores and
sale prices. But the score was built to find land that could be turned into lots, not land
that is expensive. So this test asks the question the score was made for: take an old parcel
map, score its vacant land, and see which parcels have since been split into lots or built on.

## The two counties

| | Johnston County, NC | Buncombe County, NC |
|---|---|---|
| Why | Fast-growing edge of Raleigh | Asheville and mountains, very different land |
| Old parcels | County file, 2023 copy | County file, 2019 copy |
| Parcels today | NC OneMap statewide file | NC OneMap statewide file |
| Time between | About 3 years | About 7 years |

These are the same two old files the sales test used, so the counties were not picked for
their results. Kaufman County, Texas, should be added the same way if the state's 2019
parcel file can be downloaded.

## Keeping the future out of the score

A road built for a new subdivision would make that land look well placed. So each source that
changes over time is moved back to the starting point or earlier:

| Source | Johnston | Buncombe |
|---|---|---|
| Census roads and city limits | 2022 | 2019 |
| Population growth | 2016 to 2019 | 2016 to 2019 |
| Tree cover | 2021 | 2019 |
| County values | 2023 file | 2019 file |

Terrain, soil, wetland and flood maps are today's. They change little, though grading for a
new subdivision could show up in a newer terrain map. The weights and thresholds are the
published ones. Nothing is tuned.

## What counts as developed

Every parcel the screener ranks at the starting point is followed, sold or not.

- **Turned into lots (main outcome):** at least 5 more parcels of 5 acres or less sit inside
  the old boundary today than sat inside it then. A parcel sits inside when a point within it does.
- **Built on (second outcome):** parcels inside the old boundary today carry $100,000 or more
  of building value. The old parcel had none, because that is how the screener picks vacant
  land in North Carolina.

## Tests, fixed in advance

The measure is the chance that a developed parcel outscored an undeveloped one, picking one
of each at random. 50% is a coin flip and 100% is perfect.

1. **Main test.** The full 100-point score against "turned into lots". A county passes if its
   whole 95% range is above 50%. The claim holds only if both counties pass.
   Strength: under 60% weak, 60% to 70% moderate, above 70% strong.
2. **Is the score better than one simple rule?** The same measure for closeness to a city
   alone. The score earns its complexity only if it beats that by a margin whose 95% range is
   above zero.
3. **Are these weights better than any others?** The published weights against 10,000 random
   sets of weights. Near the middle means the weights add nothing beyond the choice of factors.
4. **In plain numbers.** The share turned into lots among A, B and C grades, the top 50, and
   the top 10% against everything else.
5. **Other measures, for comparison.** The land score (the eight factors on the land and its
   location), equal weights, growth alone, acreage alone, and each factor alone. Exploratory:
   these can suggest a proposal, never a change.

**Repeat checks of the main test:** comparing only parcels of similar size (five equal
groups), at least 10 new lots instead of 5, only land outside city limits, and the second
outcome, "built on".

Ranges come from resampling 5 km map squares, since neighbors develop together (2,000 draws,
fixed seed).

## How much do rankings move when the weights change?

The weights are judgment calls, so the second part measures how much they matter. It uses
Kaufman County's published results and both test counties, with 10,000 draws of each kind:

- **Small changes:** every weight moved at random by up to 25%, then rescaled to add to 100.
- **Large changes:** the same, up to 50%.
- **No opinion:** any set of weights at all, each equally likely.

Reported: how many of the top 50 stay in the top 50, and how many parcels stay there in at
least 90% of the draws. Typically keeping 40 or more of 50 is called steady, 25 to 39 mixed,
and under 25 fragile.

Earlier work had already shown that removing growth or value changes most of Kaufman's top 20.

## Known limits

- Some owners may have been planning to build before the starting point. The test can't tell
  a good forecast from a project already under way.
- Land can be excellent and not develop, because its owner won't sell.
- Being developed is not the same as being a good buy.
- The old and new maps come from different files. Small boundary shifts are tolerated by
  counting points inside, not by matching shapes.
- Two North Carolina counties say nothing certain about Texas.
