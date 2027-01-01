# US Land Screener

**A county can have 90,000 parcels. This finds the ones to look at first, and shows its reasons.**

[![Tests](https://github.com/stanopia/us-land-screener/actions/workflows/tests.yml/badge.svg)](https://github.com/stanopia/us-land-screener/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)

Pick a U.S. county. The screener keeps the vacant and farm tracts of 10 to 200 acres, drops the
ones that flood, lack a road or belong to a government, and ranks the rest from 0 to 100. It
runs on your own computer and uses free public data.

**[Try the demo in your browser](https://us-land-screener.pages.dev/)** ·
[Install it](docs/setup.md) · [See a sample report](docs/sample/README.md) ·
[Build on it](docs/build-on-it.md) · [Who made this](#who-made-this)

![Map of Kaufman County, Texas, with 2,836 parcels shaded by grade and the top 50 leads circled](docs/images/kaufman-map.png)

*Real results for Kaufman County, Texas: 94,636 parcels in, 2,836 ranked, 50 circled.*

## Start here

| If you | Go to |
|---|---|
| Buy, sell or research land | The [demo](https://us-land-screener.pages.dev/), then the [one-page case study](docs/case-study.md) |
| Work with data | [What the results say](analysis/FINDINGS.md), the [test against real sales](analysis/sales_check/RESULTS.md), 15 [SQL queries](analysis/queries) and a [sample Excel workbook](analysis/sample/land_sample.xlsx) built from made-up parcels |
| Write code | [How to build on it](docs/build-on-it.md) and the [decision log](docs/decisions.md) |

[![The demo page: a map of invented parcels, the reasons behind one parcel's score, and sliders to change the weights](docs/images/demo.png)](https://us-land-screener.pages.dev/)

*The parcels you can click are invented. Move the sliders and the ranking changes. The demo also
shows real Kaufman County totals and the map, with no single parcels.*

## Quick start

**No commands to type:** choose **Code**, then **Download ZIP**, and unzip it. Double-click
`Launch Parcels Screener.command` on a Mac or `Launch Parcels Screener.bat` on Windows, and
agree when it offers to install [uv](https://docs.astral.sh/uv/), a free tool that installs
Python for you.

> **On a Mac, the first try is blocked.** The warning only offers **Done** and **Move to Trash**.
> Click **Done**, open **System Settings**, then **Privacy & Security**, scroll down and click
> **Open Anyway**. Confirm if it asks again. You only need to do this once.

The [setup guide](docs/setup.md#the-easy-way-no-commands-to-type) has every step, including the
Windows warning. This route has worked on a real Mac that already had uv. No one has confirmed
the uv install step or a Windows PC yet.

**Prefer a terminal?**

**Mac or Linux**, in Terminal:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
# open a new Terminal window, then:
git clone https://github.com/stanopia/us-land-screener.git
cd us-land-screener
uv run parcels ui
```

**Windows**, in PowerShell:

```powershell
winget install --id=astral-sh.uv -e
# open a new PowerShell window, then:
git clone https://github.com/stanopia/us-land-screener.git
cd us-land-screener
uv run parcels ui
```

A dashboard opens in your browser. Pick a county and click **Run screener**. The first run of
a county downloads 1 to 2 GB and can take 10 to 30 minutes. Later runs reuse those files.

New to this, or don't have git? The [setup guide](docs/setup.md) goes step by step. The tests
pass on Mac, Windows and Linux, but no one has confirmed a full run on a Windows PC yet.

### What you get

| File | What it's for |
|---|---|
| `map.html` | An interactive map of every scored parcel |
| `top50.csv` | The best 50, with scores, warnings and map links |
| `parcel_01.pdf` | A one-page brief on the best parcel ([sample](docs/sample/sample-report.pdf)) |
| `run_summary.json` | Counts at each step, data dates and notes |

They're saved in `out/<county code>/`. Everything also works from the
[command line](docs/guide.md): `uv run parcels run --county 48257`.

## Does it work? One real county

Kaufman County is just east of Dallas. On its 2025 tax roll:

| Step | Parcels left |
|---|---:|
| All parcels, duplicates removed | 94,636 |
| Vacant or farm use | 25,476 |
| 10 to 200 acres | 5,227 |
| No more than 25% in a FEMA high-risk flood zone | 3,848 |
| Within 30 meters of a public road centerline | 2,911 |
| Not owned by a government or similar body | **2,836** |

481 earned an A, 2,072 a B and 283 a C. The median parcel in the top 50 is 22 acres, 0.3 miles
from a city and 0.1 miles from a major road.

**Then we checked the top 10 against satellite photos,** with AI help:

- 6 were open land with road access
- **3 had already been built on**
- 1 was unclear

The tax roll showed no building value for those three, so the screener treated them as vacant.
That's the biggest weakness we know of, so there is now a second check.

`uv run parcels check-built` flags parcels that already look built on, using free building
outlines and a year of satellite images. On Kaufman's top 50, compared with aerial photos that
Claude reviewed, it caught 14 of the 15 parcels with buildings or site work. That includes 2 of the
3 in the top 10. It can miss a single new home. It also raises false alarms, and it flags nearly
half of all 2,836 parcels. It never changes a score, so look at a recent aerial photo before
acting on any lead. The [guide](docs/guide.md#already-built-check) has the details.

`uv run parcels shortlist` then lists the best-ranked parcels the checks found no problem with.
On Kaufman, by Claude's photo review, 1 of those 50 leads was already built on, compared with 15
of the original top 50. The check's settings were chosen using some of these same parcels, so
expect weaker results elsewhere. Scores and ranks don't change, and the parcels it passed over
are saved [with the reason](docs/guide.md#checked-shortlist).

> **Scores are leads, not appraisals.** A high score means "look at this one first". It says
> nothing certain about price, title, zoning, utilities or whether the owner would sell.

## How the score works

Ten factors add up to 100 points. A is 70 or more, B is 50 to under 70, and C is below 50. A
parcel that is more than half vegetated wetland can't grade above C.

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

### Do higher scores mean higher prices? Not in our test

We tested the scores against 265 real land sales in two North Carolina counties, because Texas
doesn't disclose sale prices. **The full score had no link with price per acre in either
county.** Part of that is by design, because the value factor gives points to land the county
values low. Counting only the eight land and location factors, the link was not proven in
Johnston County and weak in Buncombe County.

So use the scores to sort a long list and see the reasons, not to judge what land is worth.
[The full test](analysis/sales_check/RESULTS.md) has the method, the numbers and what it can't show.

The weights are judgment calls, and they matter. Without the growth factor, or without the
value factor, only 4 of Kaufman's top 20 stay in the [top 20](analysis/FINDINGS.md).

## Make it your own

Every weight, cutoff and filter is in one file, [`config.yaml`](config.yaml). Change them
without writing code: look for 40-acre farms, ignore growth, or lean toward flat, open ground.

With some Python, you can add a factor, a state or real sale prices.
[Build on this project](docs/build-on-it.md) shows how, starting with the easiest changes.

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

**Next:** Vermont, Massachusetts, Connecticut and Florida are on the [roadmap](ROADMAP.md). The
[state coverage table](docs/state-coverage.md) shows what every state publishes.

<!-- Move a state to automatic only after a real county has run end to end. -->

## Known data gaps

The tool flags gaps on each parcel instead of hiding them. The main ones:

- **"Vacant" is often inferred.** 2,008 of Kaufman's 2,836 scored parcels have no
  land-use code in the state data, so the tool treats no improvement value as vacant.
  `parcels check-roll` compares them with the county's own 2025 tax roll: 1,915 (95%)
  are listed there as vacant or farm land, 56 need a closer look, and 37 aren't in the
  roll. Only Kaufman is set up for this check so far. It compares records, not the
  ground: all three of the built-on parcels above passed it.
- **Some parcel IDs repeat.** Kaufman's 2,836 scored rows have 2,816 different IDs, because 18 IDs
  appear on more than one mapped shape. Each shape is scored on its own, so count IDs rather
  than rows if you need the number of tax accounts.
- **Farmland often has no market value outside Texas.** Wisconsin publishes none, and
  Montana values farmland on what it produces. Those parcels are still ranked, but
  flagged and shown without an offer. See [Where it works](#where-it-works).
- **Values are tax appraisals, not sale prices.** Texas doesn't require sale prices to
  be disclosed. Land valued below its
  neighbors is often just cheaper land. In the [sales test](analysis/sales_check/RESULTS.md) it
  also sold for less.
- **Offer figures are arithmetic.** The CSV has 30% and 40% of appraised value as arithmetic,
  not a suggested price. The PDF compares the appraisal with similar land instead.
- **No ownership length in the score.** The Texas data has no real purchase dates. The
  Kaufman roll check lists the last deed date where there is one, but a deed isn't
  always a sale.
- **Growth covers 2021 to 2024**, using Census five-year estimates.
- **Missing wetland, soil, tree or comparison data earns half points** and a flag, so a
  gap doesn't read as bad land.

The [user guide](docs/guide.md#data-caveats)
has the full list.

## Privacy

County tax rolls are public, but this repository contains no owner names or mailing
addresses. **The files you generate do.** The map, CSV, PDF and dashboard show owner
names, and the optional mailing list adds full addresses. They are written to `out/`,
which git ignores. Don't publish them or post screenshots of them.

`uv run parcels export-public --county <fips>` writes `parcels_public.csv`, a copy
without names or addresses. It still contains parcel IDs and exact locations, which
anyone can look up on the county's website, so think before sharing it.

## Who made this

I'm Stan Dubernard. Questions or corrections? Message me on
[LinkedIn](https://www.linkedin.com/in/stan-dubernard) or [open an issue](https://github.com/stanopia/us-land-screener/issues).

### How AI was used

I built this with Claude, Anthropic's AI model. Claude wrote most of the code, tests,
queries and documentation, and most of the early commits credit it. I set the goal and made the calls
that shape the results, including:

- approving the ten factor weights and keeping the grade cutoffs when factors were added
- rating soil by the worse of its septic and foundation limits
- counting only vegetated wetlands
- keeping the county roll check as a warning, so it can't change a score
- keeping owner names and addresses out of the repository

The [decision log](docs/decisions.md) records these choices and when they were made.

## Contributing

Adding a county or state is the most useful way to help, and so is telling us how a run went on
Windows. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License and data

The code is released under the [MIT License](LICENSE). The license doesn't cover the
data: it belongs to its publishers and keeps its own terms. Sources are TxGIO StratMap,
the Wisconsin Statewide Parcel Map, the Montana State Library, NC OneMap,
FEMA, TxDOT, USGS, the U.S. Census Bureau, the U.S. Fish and Wildlife Service, USDA
and MRLC. Map backgrounds in `map.html` come from Esri.
