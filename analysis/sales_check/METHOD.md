# Do higher scores go with higher sale prices? The plan

This plan was written and committed before any score was compared with any sale
price. Only row counts, field meanings and price ranges had been looked at. The
result is in [RESULTS.md](RESULTS.md), whichever way it went.

## Why not Kaufman

Texas does not make buyers disclose sale prices, so the county this project was
built on can't be tested for free. North Carolina charges an excise tax on deeds,
so prices are public there, and some counties publish them with their parcels.

| Supported state | Sale prices | Used here |
|---|---|---|
| North Carolina | The statewide layer has a sale date but no price. Some counties publish price, date and a sale code | Yes |
| Wisconsin | The state collects prices on transfer returns. Its download site could not be reached by script, and the parcel layer has no price | No |
| Montana | The state collects prices for appraisal work; its parcel layer has none | No |
| Texas | No disclosure | No |

## The two test counties

| | Johnston County | Buncombe County |
|---|---|---|
| Why | Fast-growing edge of Raleigh, close to Kaufman's situation. The main test | Asheville and mountains, very different land. A second check |
| Parcel file | County parcels, 2023 copy, sales to February 2023 | County parcels, 2019 copy |
| Values set | January 1, 2019 | January 1, 2017 |
| Price | Published sale price | Excise tax x 500 ($2 per $1,000) |
| A usable sale | Code Q, the county's own mark for a market sale | Warranty deed, no exception reason recorded |
| Sale dates | 2019 onward | 2014 onward (value test: 2017 onward) |

In both, the deed must cover exactly one parcel in the county file, so the price
belongs to that parcel alone. The parcel must pass every normal screening step
(vacant, 10 to 200 acres, flood, road frontage, owner type). The price must be at
least $500 an acre, to drop token prices.

The screener runs with its published weights and settings. Nothing is tuned.

## What a good score should predict

The score mixes two ideas, so they are tested apart.

- **Land score**: the eight factors that describe the land and its location (slope,
  road, city, growth, shape, wetlands, soils, canopy; 84 points). If the weights are
  sensible, buyers should pay **more** per acre for land that scores higher.
- **Value factor** (10 points): rewards land the county values below its neighbours.
  A real bargain should sell for about what its neighbours are worth. If it sells
  for less, the low county value was simply right.
- **Owner factor** (6 points): says who may sell, not what land is worth. Not tested.

## Avoiding a circular result

- The land score uses no price or county value.
- The value factor uses county values, so it is left out of the main test. In its own
  test, only sales made after the county set those values count, so those sales could
  not have shaped them.
- Sale price is never compared as a ratio to the county value, because an error in the
  county value would then create a link by itself.

## Tests, fixed in advance

1. **Main test.** Rank correlation between land score and price per acre in Johnston,
   after removing the effect of acreage and sale year. Small tracts cost more per
   acre and prices rose, so both must be removed.
   - Passes if the whole 95% range is above zero.
   - Strength: under 0.1 none, 0.1 to 0.3 weak, 0.3 to 0.5 moderate, above 0.5 strong.
2. **Same test in Buncombe.** The claim holds generally only if both pass.
3. **Size in dollars.** Price per acre in the top third of land scores against the
   bottom third, adjusted for acreage and year.
4. **Value factor.** Regress log price per acre on the log of the neighbours' median
   county value and the log of the parcel's ratio to it, with acreage and year. A
   ratio effect near 0 means low-valued land sells like its neighbours (a bargain).
   Near 1 means it sells for proportionally less (no bargain).
5. **Simple rivals.** The full 100-point score, distance to a city alone, equal
   weights, and the county's own value per acre, all judged the same way.
6. **Each factor alone**, and weights fitted to the sales and judged on sales they
   were not fitted to. Exploratory: these can suggest a proposal, never a change.

Ranges come from resampling 5 km map squares rather than single sales, since
neighbouring sales are alike (4,000 draws, fixed seed).

**Repeat checks for the main test:** sales from 2021 on; the priciest and cheapest 5%
removed; comparing only sales near the same city; multi-parcel deeds
(code A) added with their price spread over all the acres on the deed.

## Known limits

- The parcel files show land as it was after the sale. Land bought and built on or
  split since then is no longer vacant, so it drops out. Those are likely some of the
  best sites, which should make the score look weaker than it is.
- Growth is measured 2021 to 2024, partly after the sales.
- About 180 Johnston sales qualify before screening. That can detect a moderate link,
  but not a weak one, and can't fix ten weights precisely.
- Price per acre is not the same as being easy to develop or to get approved.
- Two North Carolina counties say nothing certain about Texas.
