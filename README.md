# Raw-land screener

**Find the parcels worth a closer look, out of every parcel in a county.**

Pick a county in Texas, Wisconsin, Montana or North Carolina, or bring parcel data for a
county elsewhere in the U.S. The tool narrows it to vacant and farm tracts of 10 to 200 acres, removes the ones with obvious problems, and scores the rest from 0
to 100. You get a map, a ranked list and a one-page brief to start from.

![Map of Kaufman County, Texas, with 2,836 parcels shaded by grade and the top 50 leads circled](docs/images/kaufman-map.png)

## Example: Kaufman County, Texas

The county, just east of Dallas, has 94,636 parcels on the 2025 tax roll. The
screener cut that to 2,836 and ranked them.

| Step | Parcels left |
|---|---:|
| All parcels, duplicates removed | 94,636 |
| Vacant or farm use | 25,476 |
| 10 to 200 acres | 5,227 |
| No more than 25% in a FEMA high-risk flood zone | 3,848 |
| Within 30 meters of a public road centerline | 2,911 |
| Not owned by a government or similar body | **2,836** |

**How good are the leads?** We checked satellite photos of the top 10, with AI help. Six
were open land with road access, **three had already been built on**, and one was unclear.
The tax data showed no building value for those three, so the screener treated them as
vacant. Ten parcels is a small sample, but check a recent photo before acting on any lead.

Of the 2,836, 481 earned an A, 2,072 a B and 283 a C. Among the top 50, the
median parcel is 22 acres, 0.3 miles from a city and 0.1 miles from a major road.

**See the output first:** a [sample report](docs/sample/README.md) made from invented
parcels, with nothing to install.

> **Scores are screening leads, not appraisals.** A high score means "look at this
> one first". It says nothing certain about price, title, zoning, utilities or
> whether the owner would sell.

## How the score works

Ten factors add up to 100 points. The weights are judgment calls. They haven't been tested
against real sales, and the [analysis](analysis/FINDINGS.md) shows how much the order
depends on them. A is 70 or more, B is 50 to under 70, and C is
below 50.

| Factor | Points | Full points for |
|---|---:|---|
| Road access | 16 | A major road within a quarter mile |
| Distance to a city | 16 | Just outside a city, within 1 mile |
| Slope | 14 | Average slope of 2% or less |
| Population growth | 12 | Census tract growth of 25% or more |
| Value compared with nearby land | 10 | Appraised at half, or less, of similar parcels' median per acre |
| Wetlands | 8 | No mapped vegetated wetland |
| Soils | 8 | No septic or foundation limits |
| Parcel shape | 6 | Compact rather than long and thin |
| Owner signal | 6 | Owner's mailing address is out of state |
| Tree canopy | 4 | 40% cover or less |

A parcel that is more than half vegetated wetland can't grade above C. Every weight
and cutoff is in [`config.yaml`](config.yaml), so you can change them without
touching code.

## Known data gaps

The tool flags gaps on each parcel instead of hiding them. The main ones:

- **"Vacant" is often inferred.** 2,008 of Kaufman's 2,836 scored parcels have no
  land-use code in the state data, so the tool treats no improvement value as vacant.
  `parcels check-roll` compares them with the county's own 2025 tax roll: 1,915 (95%)
  are listed there as vacant or farm land, 56 need a closer look, and 37 aren't in the
  roll. Only Kaufman is set up for this check so far. It compares records, not the
  ground: the three built-on parcels above all passed it.
- **Farmland often has no market value outside Texas.** Wisconsin publishes none, and
  Montana values farmland on what it produces. Those parcels are still ranked, but
  flagged and shown without an offer. See [Where it works](#where-it-works).
- **Values are tax appraisals, not sale prices.** Texas doesn't require sale prices to
  be disclosed. A low value can mean a bargain or a real problem with the land.
- **Offer figures are arithmetic.** The CSV and PDF show 30% to 40% of appraised value
  as an illustration, not a recommended price.
- **No ownership length in the score.** The Texas data has no real purchase dates. The
  Kaufman roll check lists the last deed date where there is one, but a deed isn't
  always a sale.
- **Growth covers 2021 to 2024**, using Census five-year estimates.
- **Missing wetland, soil, tree or comparison data earns half points** and a flag, so a
  gap doesn't read as bad land.

The [user guide](docs/guide.md#data-caveats)
has the full list.

## Where it works

Parcels download automatically in four states. Each has been run from start to finish
on at least one real county, not on every county.

| State | Real county run | Parcels scored | With a usable value | Know before you use it |
|---|---|---:|---:|---|
| Texas | Kaufman, Van Zandt | 2,836 (Kaufman) | 96% | Coverage and blank fields vary by county |
| North Carolina | Johnston | 2,748 | 97% | 13 of 100 counties publish no usable values, so the tool stops there with a message. No tax year is published |
| Montana | Gallatin | 2,130 | 14% | Farm and grazing land is valued on what it produces. The mailing list is turned off |
| Wisconsin | Iowa | 4,576 | 2% | No market value is published for farmland |

A parcel without a usable value is still ranked, but it is flagged, gets half points
for value and shows no offer.

In any other state, you supply a parcel file and match its columns. That path is tested
with made-up data for one Oklahoma county and has not yet been run on a real one.

Roads, flood zones, elevation, Census data, wetlands and soils download
automatically in any state. Tree canopy covers the lower 48 only.

### Which states could come next

We checked what the other 46 states publish:

| What we found | States |
|---|---|
| Most or all required fields | Connecticut, Florida, Massachusetts, Vermont |
| One issue to solve first | Maryland, West Virginia |
| Some counties only | Arkansas, Idaho, Minnesota, New York, Tennessee |
| Published, but key fields are missing or unconfirmed | 20 states |
| No usable public source found | 15 states |

This comes from published pages and field lists, not downloaded data, so a listed
field may still be empty in some counties. The
[state coverage table](docs/state-coverage.md) has links, terms and gaps for each state.

<!-- Move a state to automatic only after a real county has run end to end. -->

## Try it

You need [uv](https://docs.astral.sh/uv/), which installs the right Python for you.

```bash
git clone https://github.com/stanopia/us-land-screener.git
cd us-land-screener
uv sync
uv run parcels ui
```

The last command opens a dashboard in your browser. Pick a county and click **Run
screener**. To skip the dashboard:

```bash
uv run parcels run --county 48257
```

The number is the county's five-digit FIPS code. The first run of a county downloads
roughly 1 to 2 GB and can take 10 to 30 minutes. Later runs reuse those files.
Results go to `out/<fips>/`:

| File | Contents |
|---|---|
| `map.html` | Interactive map of every scored parcel |
| `top50.csv` | Top 50 with scores, flags and map links |
| `parcel_01.pdf` | One-page brief on the best parcel |
| `run_summary.json` | Counts at each step, data dates and notes |
| `parcel_checks.csv` | County roll check, after `parcels check-roll` (Kaufman only) |

For a county in any other state, follow
[bring your own parcels](docs/guide.md#screen-a-county-in-any-other-state-bring-your-own-parcels).

## Privacy

County tax rolls are public, but this repository contains no owner names or mailing
addresses. **The files you generate do.** The map, CSV, PDF and dashboard show owner
names, and the optional mailing list adds full addresses. They are written to `out/`,
which git ignores. Don't publish them or post screenshots of them.

`uv run parcels export-public --county <fips>` writes `parcels_public.csv`, a copy
without names or addresses. It still contains parcel IDs and exact locations, which
anyone can look up on the county's website, so think before sharing it.

## Look closer

- **The code:** a Python pipeline using GeoPandas, Rasterio and Streamlit, in
  [`src/parcels/`](src/parcels).
- **The tests:** an offline suite in [`tests/`](tests), plus a check that Kaufman's
  top 50 stays identical, byte for byte. That check needs the original Kaufman data,
  which is not in the repository.
- **The decisions:** what was chosen and why, in the [decision log](docs/decisions.md).
- **The details:** every command, setting and data source, in the
  [user guide](docs/guide.md).

- **The analysis:** [what the Kaufman results say](analysis/FINDINGS.md), with the
  [SQL queries](analysis/queries) behind each answer and the scripts that build the
  database and Excel workbook, in [`analysis/`](analysis/README.md).

- **The case study:** [finding land leads in Kaufman County](docs/case-study.md), on one page.

**What's next:** more states and better checks. The [roadmap](ROADMAP.md) has the plan.

## How AI was used

I built this with Claude, Anthropic's AI model. Claude wrote most of the code, tests,
queries and documentation, and most commits credit it. I set the goal and made the calls
that shape the results, including:

- approving the ten factor weights and keeping the grade cutoffs when factors were added
- rating soil by the worse of its septic and foundation limits
- counting only vegetated wetlands
- keeping the county roll check as a warning, so it can't change a score
- keeping owner names and addresses out of the repository

The [decision log](docs/decisions.md) records these choices and when they were made.

## Contributing

Adding a county or state is the most useful way to help. See
[CONTRIBUTING.md](CONTRIBUTING.md).

## License and data

The code is released under the [MIT License](LICENSE). The license doesn't cover the
data: it belongs to its publishers and keeps its own terms. Sources are TxGIO StratMap,
the Wisconsin Statewide Parcel Map, the Montana State Library, NC OneMap,
FEMA, TxDOT, USGS, the U.S. Census Bureau, the U.S. Fish and Wildlife Service, USDA
and MRLC. Map backgrounds in `map.html` come from Esri.
