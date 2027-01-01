# What building this taught me

Six things the early versions took for granted, and one habit that helped: what the evidence
showed, what changed, and what is still open. The figures come from the tests and runs linked in each part. The
[decision log](decisions.md) has the choices by number, such as D43.

**What surprised me most:** all the factors that come into play. The first version scored six. It
now scores ten, and zoning, utilities, title and legal road access still have to be checked by hand.

**What I'd do differently:** get paid data sources. Many of the gaps below come from free records:
Texas sale prices aren't public, the state file has no real purchase dates, and tax rolls miss new
buildings. The tool already has a slot where paid sales data can be plugged in (D27).

| # | Taken for granted | What the evidence showed |
|---|---|---|
| 1 | [No building value means vacant land](#1-two-records-can-agree-and-both-be-wrong) | 3 of the top 10 were already built on |
| 2 | [Ten factors beat one simple rule](#2-a-careful-score-still-has-to-beat-a-simple-one) | Distance to a city did as well or better in all three counties tested |
| 3 | [Land valued below its neighbors is a bargain](#3-the-bargain-factor-found-cheap-land) | It was mostly just cheaper land |
| 4 | [A download either works or fails](#4-missing-data-looks-like-good-news) | Failures were saved as "no wetlands" and "no flood risk" |
| 5 | [A column means the same thing everywhere](#5-the-same-word-means-different-things-in-different-states) | "Zero" and "market value" change meaning between states |
| 6 | [Passing tests mean it works](#6-a-test-only-protects-what-it-looks-at) | They protected old results, right or wrong |
| 7 | The habit: [decide what counts as success before looking](#7-decide-what-counts-as-success-before-looking) | Both score tests gave mixed results that could have been reported as wins |

## 1. Two records can agree and both be wrong

**Assumed.** In Kaufman County, 2,008 of the 2,836 ranked parcels have no land-use code. The tool
treated "no building value" as vacant instead, and flagged it (D14).

**What the evidence showed.** The county's own tax roll seemed to settle it: it lists 95% of those
parcels as vacant or farm land. Then the top 10 were compared with satellite photos. Three were
already built on, and all three had passed the tax roll check too. Both records came from tax data,
so they shared the same blind spot. Only a photo was independent.

**What changed.** First a plain warning on every result (D43). Then a check that uses building
outlines and a year of satellite images (D45), and a shortlist that passes over the parcels it
questions (D46). In the top 50, built-on parcels went from 15 to 1.

**Still open.** About half the check's flags are false alarms, so it advises and never changes a
score. It can miss a single new home. The photos were read with Claude's help, and no person has
rechecked those calls. The photo check also came more than three months after the first ranking, when all
ten factors were already in place.

## 2. A careful score still has to beat a simple one

**Assumed.** Ten weighted factors should pick better land than any one of them.

**What the evidence showed.** Two tests, each planned in writing before the results were seen:

| Test | Result |
|---|---|
| [265 land sales](../analysis/sales_check/RESULTS.md) in two North Carolina counties | No link between the full score and price per acre |
| [Land turned into lots](../analysis/outcome_check/RESULTS.md) in three counties | Passed in Kaufman (72%, where 50% is a coin flip) and Buncombe (64%). Failed in Johnston (47%) |

In Kaufman, 15% of land graded A became lots within seven years, against 5% of B and under 1% of C.
That is a real signal. But ranking by distance to a city alone scored 77%, 71% and 63% in the
three counties. It clearly beat the full score in two and tied in Kaufman.

**What changed.** What the project claims. Scores are described as leads, the failed results are
published beside the good ones, and the weights were left alone. Fitting them to three counties
would only copy those counties' quirks.

**Still open.** The score's clearest use is explaining why a parcel deserves a look, such as a
steep slope or a wetland. Whether the weights should change needs a test on counties not used here.

## 3. The bargain factor found cheap land

**Assumed.** If a parcel is appraised well below similar land nearby, it may be underpriced. That
became the tenth factor, worth 10 points (D25).

**What the evidence showed.** Adding it, and trimming the other weights to fit, reshuffled the list. A grades
fell from 966 to 477, and only 4 of the top 20 stayed. Later, the tests pointed the other way. Land
valued 10% below its neighbors also sold for about 6% to 10% less, and it was less likely to
become lots in all three counties. The low appraisal was mostly right.

**What changed.** The wording. The tool now says "valued below its neighbors", not "bargain", and
the PDF shows the appraisal beside similar land instead of a suggested offer (D47).

**Still open.** Whether the factor should lose weight or be shown beside the score instead of
inside it.

## 4. Missing data looks like good news

**Assumed.** A broken download would announce itself.

**What the evidence showed.** Three times, it didn't:

- A wetlands service renamed a column and answered with an error inside a normal reply. It was
  saved as "no wetlands", which earns full points.
- FEMA has no digital flood map for Franklin County, Massachusetts. That read as "no flood risk".
- A run stopped halfway through the soil or elevation download looked finished, so the next run
  scored with the gap.

**What changed.** An error in a reply now stops that step. State parcel downloads must match the
server's own count (D41). Files move into place only when they are complete (D58). A run warns when
5% or more of its parcels have no flood map (D54). Missing wetland, soil or tree data scores half
points with a flag, so it reads as neither good nor bad (D24).

**Still open.** These rules exist because a real run exposed each gap. The next data source could
have one nobody has seen.

## 5. The same word means different things in different states

**Assumed.** Once each state's columns were matched up, the rest of the tool would just work.

**What the evidence showed.** The names matched, but the meanings didn't:

- In Vermont, some towns report zero for both land and buildings. It means "not split", not "no
  building". Read as a real zero, houses would have passed as vacant land (D53).
- Wisconsin publishes no market value for farmland. Montana values it on what it produces (D41).
- Florida publishes no building value at all, so the tool works it out and checks the result
  against six counties (D56).
- The $3,000 an acre floor for believable values was set in Texas. It rejected 88% of the values
  in Madison County, Florida.

**What changed.** Each state has its own rules, kept apart so they can't affect Texas. A county
with no usable values is refused with a message. A missing market value is left blank, never filled
from a different kind of value. The four newest states each got their own value floor, by one rule (D56a).

**Still open.** Wisconsin, Montana and North Carolina still use the floor set for Texas.

## 6. A test only protects what it looks at

**Assumed.** Kaufman's top 50 has to match byte for byte after every change (D16), so a passing
test looked like proof that the tool was right.

**What the evidence showed.** That test is good at one job: stopping accidental changes. It passed
the whole time 3 of the top 10 were built on, because it compares results with earlier results, not
with the ground. It also couldn't see that every other county's PDF had "Kaufman County" in the
title. And the first test run on Windows failed, on line endings and file paths that
had caused no trouble elsewhere.

**What changed.** A made-up county now has its expected scores worked out by hand, not copied from
the tool (D62). To check that test, the code was broken in nine ways, and it failed all nine times.
The tests also run on Mac, Windows and Linux.

**Still open.** Tests use made-up files and never go online. They can't tell whether a government
site has changed, whether a map looks right, or whether a lead is any good.

## 7. Decide what counts as success before looking

**The risk.** It is easy to find a friendly reading of a result afterwards.

**What the evidence showed.** The sales test passed in one county of two, and the lots test in two
of three. Either could have been reported as "it works".

**What helped.** Both plans were [written](../analysis/sales_check/METHOD.md)
[first](../analysis/outcome_check/METHOD.md), with the pass mark, and said every county had to
pass. So both are reported as not proven in general. Anything noticed later is labeled as a lead
to test, not a finding.

**Still open.** One of those leads: land inside city limits became lots more often than land just
outside, but the score gives it fewer points. It needs a test on new counties first.

## Using AI along the way

Claude was a tool that helped throughout, and its work needed the same proof as anything else. The
checks that mattered most didn't depend on it: a server's own record count, scores worked out by
hand, real sale prices, and maps of what was later built.
