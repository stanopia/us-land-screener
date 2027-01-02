<div align="center">

<img src="docs/images/logo.svg" width="88" height="88" alt="">

# US Land Screener

**Turns a county's public land records into a ranked list of parcels to look at first, with the reasons.**

[![Tests](https://github.com/stanopia/us-land-screener/actions/workflows/tests.yml/badge.svg)](https://github.com/stanopia/us-land-screener/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Coverage: 90% or more](https://img.shields.io/badge/coverage-90%25_or_more-brightgreen.svg)](docs/testing.md)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)

**[Try the live demo](https://us-land-screener.pages.dev/)** ·
[Install it](#quick-start) ·
[Sample report](docs/sample/README.md) ·
[Case study](docs/case-study.md) ·
[Documentation](docs/README.md)

</div>

[![The demo: Kaufman County parcels colored by grade on a full-screen aerial map, with a ranked list, weight sliders, and a dated photo and score for one parcel](docs/images/demo.png)](https://us-land-screener.pages.dev/)

*Real land in Kaufman County, Texas, from a saved scan, with owner details left out. Click a parcel to see
why it scored the way it did, or move the sliders and watch the ranking change. Aerial photos: USGS
National Map.*

## Results from a real county

Kaufman County, Texas, just east of Dallas, on its 2025 tax roll:

<table>
  <tr>
    <td align="center" width="245"><b>94,636</b><br>parcels screened</td>
    <td align="center" width="245"><b>2,836</b><br>left to rank</td>
    <td align="center" width="245"><b>481</b><br>graded A</td>
    <td align="center" width="245"><b>10</b><br>scoring factors</td>
  </tr>
</table>

![Map of Kaufman County, Texas, with 2,836 parcels shaded by grade and the top 50 leads circled](docs/images/kaufman-map.png)

<details>
<summary><b>How 94,636 parcels became 2,836</b></summary>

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

</details>

**Then we tested it, and it didn't pass everything:**

| Check | What we found |
|---|---|
| Top 10 against satellite photos, with AI help | 6 were open land with road access, **3 were already built on**, 1 was unclear |
| Top 50 after adding a built-on check, photos read with Claude's help | Built-on parcels fell from 15 to 1 in the [checked list](docs/guide.md#checked-shortlist) |
| Kaufman land scored as it stood in 2019, then checked on the 2026 map | **15% of A land had become lots**, against 5% of B and under 1% of C |
| The same test in two North Carolina counties | Passed in one, failed in the other. Distance to a city alone did as well or better in all three ([full test](analysis/outcome_check/RESULTS.md)) |
| Scores against 265 real land sales in North Carolina | **No link between the full score and price per acre** ([full test](analysis/sales_check/RESULTS.md)) |

Both score tests were planned in writing before the results were seen. The built-on check was tuned on some of these same parcels, so expect weaker results elsewhere.

> **Scores are leads, not appraisals.** A high score means "look at this one first". It says
> nothing certain about price, title, zoning, utilities or whether the owner would sell. Look at a recent
> aerial photo before acting on any lead.

## How it works

![Diagram: free public data is downloaded, filtered, measured and scored, then written out as a map, a top 50 list, a PDF and a summary. Separate checks for buildings and tax roll differences never change a score](docs/images/how-it-works.svg)

Everything runs on your own computer with free public data. The [decision log](docs/decisions.md)
explains why each part works the way it does.

### The score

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

The weights are judgment calls, and they matter: without the growth factor, or without the value
factor, only 4 of Kaufman's top 20 [stay in the top 20](analysis/FINDINGS.md). Smaller changes matter
less: moving every weight by up to 25% usually keeps 46 of the top 50. Every weight, cutoff
and filter is in [`config.yaml`](config.yaml), so you can change them without writing code.

## Engineering challenges

| Problem | What we did | Result |
|---|---|---|
| **Every state publishes parcels differently.** Columns, land-use codes and even "value" mean different things. | Each source gets its own column map and rules. Types are checked and never quietly converted. Assessed value never stands in for a missing market value. | Eight states download automatically. A county with no usable values is refused with a message, instead of every house looking like vacant land. |
| **A failed download can look like empty land.** After a column was renamed, the wetlands service sent back an error that was saved as "no wetlands". | Errors now stop that step. State parcel downloads must match the server's own record count. Missing land data scores half points and is flagged. | A gap shows up as a gap, not as good or bad land. |
| **Vacant on paper isn't always vacant.** The tax roll showed no building value on 3 of the top 10, which were already built on. | Added a warning, then a check using building outlines and a year of satellite images. It advises and never changes a score, because about half its flags are false alarms. | It caught 14 of the 15 built-on parcels in the top 50. It can still miss a single new home. |
| **Does the score mean anything?** It ranks land by judgment, not by proof. | Wrote two test plans before seeing results: one against 265 sales, one against what land became in three counties. | No link with price. It picked future lots in two counties of three, but no better than distance to a city. We published that and left the weights alone, because fitting them to three counties would copy their quirks. |
| **New features could quietly change old results.** | Kaufman's top 50 is a fixed reference that must match byte for byte. Each state's rules stay separate. | The tool grew from one county to eight states, and Kaufman's scores changed only when a scoring change was reviewed and approved. |

## How it's tested

More than 500 automated tests run offline on Mac, Windows and Linux for every change:

| Kind | What it checks |
|---|---|
| Unit | One function or module, such as the points for a 6% slope |
| Integration | Parts working together through real files, with made-up downloads |
| End to end | A made-up county goes in, and the map, CSV, PDF and dashboard come out |

One test compares the tool with expected scores worked out by hand for a made-up county of 19
parcels. The checks fail if the tests run less than 90% of the code. The Kaufman check runs only on
a computer that has the county's data, because that data holds owner details.

[How it's tested](docs/testing.md) has the results, the error messages and what the tests can't show.

## Quick start

**No commands to type:** [download the ZIP](https://github.com/stanopia/us-land-screener/archive/refs/heads/main.zip),
unzip it, and double-click `Launch Parcels Screener.command` on a Mac or
`Launch Parcels Screener.bat` on Windows. Agree when it offers to install
[uv](https://docs.astral.sh/uv/), a free tool that installs Python for you. Your computer will
warn you the first time, and the [setup guide](docs/setup.md#the-easy-way-no-commands-to-type)
shows how to get past that.

<details>
<summary><b>Prefer a terminal?</b></summary>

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

Everything also works from the [command line](docs/guide.md):
`uv run parcels run --county 48257`.

</details>

A dashboard opens in your browser. Pick a county, click **Run screener**, and
explore the results on a full-size map. The demo website uses the same map page, on a county that
has already been run:

[![A real county: fly to a parcel, see why it scored that way, change the weights, and filter the table](docs/images/dashboard-demo.gif)](https://us-land-screener.pages.dev/#video)

*Kaufman County, Texas, from a saved scan, with owner details left out. Aerial photos: USGS
National Map. [Watch the 53-second video](https://us-land-screener.pages.dev/#video).*

The first run of a county downloads its data: 0.4 GB for Kaufman, TX and 1.4 GB for Gallatin, MT. Both
took under 2 minutes on a fast connection, and a slow one takes longer. If it stops partway, run it
again and it carries on. Later runs reuse those files.

The launcher has worked on a real Mac that already had uv, but no one has confirmed the uv install
step on a Mac. An automated check on a clean Windows machine downloaded the ZIP, started the
launcher, let it install everything, and ran two real counties in the dashboard from start to
finish, one in Montana and one in Wisconsin. No person has confirmed it on their own Windows PC yet.

| You get, in `out/<county code>/` | What it's for |
|---|---|
| `map.html` | An interactive map of every scored parcel |
| `top50.csv` | The best 50, with scores, warnings and map links |
| `parcel_01.pdf` | A one-page brief on the best parcel ([sample](docs/sample/sample-report.pdf)) |
| `run_summary.json` | Counts at each step, data dates and notes |

## Where it works

Parcels download automatically in eight states. Each has been run from start to finish
on at least one real county, not on every county.

| State | Real county run | Parcels scored | With a usable value | Know before you use it |
|---|---|---:|---:|---|
| Texas | Kaufman, Van Zandt | 2,836 (Kaufman) | 96% | Coverage and blank fields vary by county |
| North Carolina | Johnston | 2,748 | 97% | 13 of 100 counties publish no usable values, so the tool stops there with a message. No tax year is published |
| Montana | Gallatin | 2,130 | 14% | Farm and grazing land is valued on what it produces. The mailing list is turned off |
| Wisconsin | Iowa | 4,576 | 2% | No market value is published for farmland |
| Connecticut | New London | 1,395 | 96% | Five towns publish no appraised values, so nothing there is screened |
| Vermont | Windham | 773 | Over 99% | Some towns don't list building values, so they aren't screened |
| Massachusetts | Franklin | 1,902 | 44% | Farm and forest land in state tax programs has no market value. Some areas have no digital flood map |
| Florida | Madison | 1,680 | 98% | Building value is worked out, not published |

A parcel without a usable value is still ranked, but it is flagged, gets half points
for value and shows no offer.

In any other state, you supply a parcel file and match its columns. That path is tested
with made-up data for one Oklahoma county and has not yet been run on a real one.

Roads, flood zones, elevation, Census data, wetlands and soils download
automatically in any state. Tree canopy covers the lower 48 only.

The [state coverage table](docs/state-coverage.md) shows what every state publishes.

<!-- Move a state to automatic only after a real county has run end to end. -->

## Known data gaps

The tool flags gaps on each parcel instead of hiding them. The main ones:

- **"Vacant" is often inferred.** 2,008 of Kaufman's 2,836 scored parcels have no
  land-use code in the state data, so the tool treats no improvement value as vacant.
  `parcels check-roll` compares them with the county's own 2025 tax roll: 1,915 (95%)
  are listed there as vacant or farm land, 56 need a closer look, and 37 aren't in the
  roll. Only Kaufman is set up for this check so far. It compares records, not the
  ground: all three of the built-on parcels above passed it.
- **Values are tax appraisals, not sale prices.** Texas doesn't require sale prices to
  be disclosed. Land valued below its
  neighbors is often just cheaper land. In the [sales test](analysis/sales_check/RESULTS.md) it
  also sold for less.
- **Growth covers 2021 to 2024**, using Census five-year estimates.

<details>
<summary><b>More data gaps</b></summary>

- **Some parcel IDs repeat.** Kaufman's 2,836 scored rows have 2,816 different IDs, because 18 IDs
  appear on more than one mapped shape. Each shape is scored on its own, so count IDs rather
  than rows if you need the number of tax accounts.
- **Farmland often has no usable market value outside Texas.** Wisconsin publishes none, Montana and
  Massachusetts value it on its use. Those parcels are still ranked, but flagged and shown without an offer.
- **Offer figures are arithmetic.** The CSV has 30% and 40% of appraised value as arithmetic,
  not a suggested price. The PDF compares the appraisal with similar land instead.
- **No ownership length in the score.** The Texas data has no real purchase dates. The
  Kaufman roll check lists the last deed date where there is one, but a deed isn't
  always a sale.
- **Missing wetland, soil, tree or comparison data earns half points** and a flag, so a
  gap doesn't read as bad land.

</details>

The [user guide](docs/guide.md#data-caveats) has the full list.

## Privacy

County tax rolls are public, but this repository contains no owner names or mailing
addresses. **The files you generate do.** The map, CSV, PDF and dashboard show owner
names, and the optional mailing list adds full addresses. They are written to `out/`,
which git ignores. Don't publish them or post screenshots of them.

To send results to someone, click **Make a copy to share** in the dashboard, or run
`uv run parcels share --county <fips>`. You get a ZIP of the map, top 50 and PDF without owner
names or addresses. It still has parcel IDs and locations, which anyone can look up on the county's
website. `uv run parcels export-public --county <fips>` does the same for a table of every scored
parcel.

## Go further

| If you | Go to |
|---|---|
| Buy, sell or research land | The [demo](https://us-land-screener.pages.dev/), then the [one-page case study](docs/case-study.md) |
| Work with data | [What the results say](analysis/FINDINGS.md), the [test against later development](analysis/outcome_check/RESULTS.md), 15 [SQL queries](analysis/queries) and a [sample Excel workbook](analysis/sample/land_sample.xlsx) built from made-up parcels |
| Write code | [How to build on it](docs/build-on-it.md): add a factor, a state or real sale prices |

## What I learned

**What surprised me most:** all the factors that come into play. The score uses ten, from slope to
soils, and it still leaves out zoning, utilities and title.

**What I'd do differently:** get paid data sources. Free records have no Texas sale prices or
purchase dates, and they missed buildings on 3 of the top 10 parcels.

The evidence also overturned some assumptions:

| Assumed | What the evidence showed | What changed |
|---|---|---|
| No building value means vacant land | 3 of the top 10 were built on. The county's own tax roll had cleared all three, because it shared the same blind spot | A photo-based check, and a shortlist that passes over what it questions |
| Ten factors beat one simple rule | Distance to a city alone did as well or better in all three counties tested | The claims, not the weights. Scores are leads, and the failed tests are published |
| Land valued below its neighbors is a bargain | It also sold for less, and was less likely to be developed | The wording. Whether it should count for less is still open |
| A broken download announces itself | One was saved as "no wetlands", and a missing flood map read as "no flood risk" | Counts must match, files must be complete, and gaps are flagged |
| Passing tests mean it works | The strictest test passed the whole time 3 of the top 10 were built on | A made-up county with scores worked out by hand, and checks against the real world |

[The full version](docs/lessons.md) has the numbers, two more lessons and what is still open.

## Who made this

I'm Stan Dubernard. Questions or corrections? Message me on
[LinkedIn](https://www.linkedin.com/in/stan-dubernard) or [open an issue](https://github.com/stanopia/us-land-screener/issues).

### How AI was used

I built this using Claude, Anthropic's AI model, as a tool. It helped with the code, tests,
queries and documentation. I set the goal and made the calls that shape the results, including:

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
the Wisconsin Statewide Parcel Map, the Montana State Library, NC OneMap, MassGIS, Connecticut's
Office of Policy and Management, the Vermont Center for Geographic Information, the Florida
Department of Revenue,
FEMA, TxDOT, USGS, the U.S. Census Bureau, the U.S. Fish and Wildlife Service, USDA
and MRLC. Map backgrounds in `map.html` come from Esri and USGS.
