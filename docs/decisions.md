# Decision log

Why the screener works the way it does. Each decision has a number, such as D24, that
code and config comments refer to. Numbers are in the order the choices were made, so a
few sections skip around.

This is a history. A later decision can replace an earlier one, and figures were right on
the date shown. Stan, the maintainer, makes the calls on scoring. For the rules that apply
today, see [CLAUDE.md](../CLAUDE.md).

## First version: one Texas county (September 17 to 18, 2026)

- **D1. Ruff checks the code style.** It is a development tool only.
- **D2. Census data needs no account.** Using a Census key was planned but isn't built.
- **D3. Tax-exempt land-use codes can mark government land.** The list starts empty and is
  filled only with codes seen in real data.
- **D4. When two rows share the same shape, one is kept:** the row with the fewest blanks,
  then the higher appraised value, then the lowest parcel ID.
- **D5. Years of ownership count to January 1 of the tax year,** so results don't change with
  the day you run it. Not in use, because of D13.
- **D6. Distances start at the parcel's edge.** A parcel is inside a city when a point within
  it is.
- **D7. A blank owner state earns no points** and is flagged `no_mail_state`. It is not
  treated as out of state.
- **D8. A census tract with no starting population scores 0 for growth** and is flagged
  `tract_no_base`.
- **D9. A missing or zero appraised value is flagged `value_suspect`.** The parcel stays in
  the ranking, and its offer columns show `n/a`.
- **D10. The map is one HTML file with the data inside.** The background map and map code
  load from the internet.
- **D11. Every fallback gets its own flag,** such as `imp_zero_fallback` for D14.
- **D12. A second run reuses finished steps.** `run --fresh` starts over. Checks that the
  output is unchanged always start over.
- **D13. Purchase dates are not used.** The Texas file gives every parcel the same date, so
  no parcel earns points for long ownership and all carry `no_acq_date`.
- **D14. Land-use codes match by family.** `E` also matches `E1` and `E2`, but `D1` matches
  only `D1`. When the code is blank, a parcel counts as vacant if its building value is 0,
  and it is flagged `imp_zero_fallback`.
- **D15. Population growth covers three years, 2021 to 2024.** The Census files that need no
  account have no 2020 table. The points scale was set for four years and was left alone, so
  growth points run a little low. The outputs say so.

## Any Texas county (September 19, 2026)

- **D16. Every source downloads by county code.** Parcels come from the state's StratMap
  program, flood zones from FEMA, roads from the Texas Department of Transportation,
  elevation from the U.S. Geological Survey, and cities and tracts from the Census. Kaufman
  County is the fixed reference: a test checks that its top 50 stays the same, byte for byte.
- **D16a. Downloads identify themselves like a web browser,** because the Texas parcel site
  refuses other requests.
- **D17. Column names are the same across Texas, but how much is filled in is not.** Some
  counties leave land use blank, so D14's fallback applies and is flagged. Run
  `parcels profile` on each new county.
- **D18. Each run records which Census years it used.** The summary reads them from there.

## Dashboard (September 20, 2026)

- **D19. The dashboard runs on your own computer, with no hosting or accounts.** It calls the
  same code as the command line, so both give the same results.
- **D20. Redoing a step first deletes the steps that depend on it.** An interrupted run can't
  mix new and old results.

## Wetlands, soils and trees (September 23, 2026)

- **D21. Three land factors joined the original six.** Weights were reset to add up to 100,
  and the program refuses to start if they don't. In Kaufman, A grades rose from 846 to 974
  and C grades fell from 316 to 136. Stan reviewed the change and kept the cutoffs at 70 and 50.
- **D22. Wetland counts marsh and wooded wetland, not open water.** Full points at 0% of the
  parcel, none at 50% or more. Above 50%, the grade can't be better than C
  (`wetland_grade_cap`).
- **D23. Soil uses the worse of two federal ratings:** septic systems, and houses without
  basements. Heavy clay counties score near zero almost everywhere, which is expected.
- **D24. Missing land data scores half points and is flagged.** A gap in the data should not
  look like bad land. A missing optional layer doesn't stop a run.

## Value compared with similar land (September 23, 2026)

- **D25. Value became the tenth factor, worth 10 points.** A parcel earns full points when it
  is appraised at half the median of similar land or less, and none at the median or above.
  The other weights were lowered to fit. Kaufman's A grades fell from 966 to 477, and 4 of the
  top 20 stayed. Stan reviewed the change and kept the cutoffs.
- **D26. Similar land means nearby vacant or farm parcels of similar size and use.** Texas
  doesn't publish sale prices, so this compares tax appraisals. It finds leads. It doesn't
  value land.
- **D27. Another source of comparisons can be plugged in,** such as paid sales data. None is
  included.
- **D28. `no_comps` covers two cases:** too few similar parcels, or a parcel whose own value
  can't be used. Both score half points, so a data problem never earns a bonus.

## Everyday use (September 23 to 24, 2026)

- **D29. Mailing addresses don't affect which duplicate row is kept** under D4.
- **D30. `parcels outreach` writes a mailing list from the public tax roll only.** It looks up
  nothing else about owners. Street addresses appear in that file and nowhere else, and it is
  never committed.
- **D31. Old data causes a warning, never a score change.** The tool checks how old the data
  is and how long ago it was downloaded. A date it can't work out is shown as unknown, not
  assumed to be recent.
- **D32. Limits for those warnings:** 180 days since download, and 18 months to 11 years of
  age, depending on how often a source is updated. They are in `config.yaml`. Elevation is
  exempt, because it rarely changes.
- **D33. `run --refetch` downloads everything again and starts over.** It refuses Kaufman
  unless you add `--allow-rebaseline`, because new data would change the reference results.
- **D34. `parcels schedule` writes the files for a weekly refresh but installs nothing.**
  Changing your system is left to you.
- **D35. The tool can be installed and run from any folder.** `parcels init` sets up a folder
  with its own settings. `--config` picks the settings file, and `--root` only says where data
  and results go. Results match exactly only with the library versions in `uv.lock`.

## Beyond Texas (September 24, 2026 to December 31, 2026)

- **D36. Roads come from the Census outside Texas.** Texas keeps its state road data, so its
  results don't change. The Census has no class for farm-to-market roads, so some rural
  highways don't count as major. Its county files also stop at the county line.
- **D37. Each county gets a map projection that measures it accurately.** Texas uses one
  statewide projection. Elsewhere the tool picks the UTM zone from the parcels' location. An
  owner is out of state when the mailing state differs from the county's own.
- **D38. Anyone can bring their own parcel file.** A settings block says which column is which.
  The tool checks data types but never converts them quietly. A few columns are required:
  parcel ID, owner, appraised value, building value and tax year.
- **D41. Wisconsin, Montana and North Carolina download automatically.** A download fails
  unless every record the server counted arrives. Each state has its own gaps, and the tool
  shows them instead of filling them:
  - **Wisconsin** publishes no market value for farmland.
  - **Montana** values farmland on what it produces. It also limits using state owner lists
    for mailings, so no mailing list is built there.
  - **North Carolina** gives no tax year, and its land-use codes differ by county. Building
    value decides what is vacant, and a county without usable values is refused.

Dashboard changes from September 25, 2026: notes moved into one section that opens on
request, the table shows fewer columns, and each parcel ID links to the county's record. The
CSV still has every column.

## Public release (December 31, 2026)

- **D39. `parcels export-public` leaves out owners and addresses.** It keeps only columns on
  an approved list. A test fails until any new column is marked public or private.
- **D40. The PDF uses a fixed style,** so fonts set on one computer can't break the layout.
  GitHub runs the tests on every change, except the Kaufman check, whose data is never
  committed.
- **D42. `parcels check-roll` compares results with the county's own tax roll.** It covers land
  use, building value and last deed date, for Kaufman only so far. It is a check and never
  changes a score. Stan chose that over feeding it into the scores. A 2020 starting year for
  growth was also tried and not adopted: A grades would have gone from 481 to 840, with 24 of
  the top 50 kept.
- **D43. The outputs warn when a parcel only looks vacant on paper.** Satellite photos showed
  that 3 of Kaufman's top 10 were already built on. All three had `imp_zero_fallback`.
- **D44. Windows is supported.** Files read and write the same way on every system, and the
  tests run on Windows too. No one has confirmed a full run on a Windows PC, and the docs say
  so until someone does.
- **D45. `parcels check-built` flags parcels that already look built on.** It uses building
  outlines and a year of satellite images. It is a check and never changes a score. The
  satellite half turns itself off where most land never turns green.
- **D46. `parcels shortlist` lists the best-ranked parcels the checks didn't question.** About
  half the flags are false alarms, so they still don't change a score. Skipping a good parcel
  costs little, because the next one takes its place. In Kaufman, using aerial photos read
  with Claude's help, 1 of the first 50 is built on instead of 15, and the average score is 78.9 instead of
  80.0. In ranks 51 to 100, judged without seeing the flags, none of the 21 parcels that passed
  were built on, against 11 of all 50. Land no check could see is set aside. Your own verdict
  beats the checks.
- **D47. The PDF and dashboard no longer lead with 30% to 40% of appraised value,** which reads
  as a low offer. They show the tax appraisal beside similar land, and what to check next.
  `offer.show: true` brings the range back. The CSV is unchanged.

## After launch (January 1, 2027)

- **D48. People see plain words, and files keep the codes.** The PDF, map and dashboard say "No
  purchase date" where the CSV says `no_acq_date`. The words are in `config.yaml`. Scores,
  ranks, flags and the CSV are unchanged.
- **D49. A failed download stops the run with a short message.** It names the source and the
  site that failed. A missing optional layer gives a warning, and so does a refresh that falls
  back on the copy you already have.
- **D50. The score is tested on what land became, and the weights stay as they are.** Vacant
  land on old maps was scored with the data of the time, then checked for new lots today. Higher
  scores went with more lots in Kaufman and Buncombe counties but not in Johnston, and distance
  to a city alone did as well or better in all three. The method was fixed before the results.
  Changing weights to fit three counties would fit their quirks, so nothing changed. See the
  [full test](../analysis/outcome_check/RESULTS.md).
- **D53. Vermont parcels download automatically, by town.** The state lists parcels by town, so
  a committed table says which towns make up each county. The value used is the town's full
  listed value. Some towns report zero for both land and buildings. That means "not split",
  so the building value is treated as unknown, not as zero, and those parcels aren't screened.
  Reading the zeros as real would have let houses through as vacant land. The value floor is
  unchanged, and 387 of Windham County's 800 parcels fall below it.
- **D53a. Town, village and borough land is left out in Vermont and Connecticut.** There, towns
  are the local government, as cities and counties are elsewhere. This removed 27 parcels in
  Windham County, Vermont, and 10 in New London County, Connecticut, 3 of them in a top 50. The
  words are set for those two states only, so no other state changes. Stan approved this on
  January 1, 2027.
- **D54. Massachusetts parcels download one town file at a time.** One missing town stops the
  run, so part of a county can't pass for all of it. When several tax records share one shape,
  their values are added up. Land in the Chapter 61 programs is assessed on its use, so its
  value is left blank instead of passing for a market value. The first real run also showed
  that FEMA has no digital flood map for Franklin County, which had read as "no flood risk".
  Every run now warns when 5% or more of the parcels have no flood map, going by FEMA's own
  outline of the area it has mapped.
- **D55. Connecticut is screened by its eight old counties.** The Census switched to planning
  regions in 2022, so population is matched by tract number, and roads come from 2021, the last
  year published by county. Towns word land use their own way, so a short list of word rules
  sorts it into vacant, farm or forest, and other. A parcel drawn in several pieces with one
  identical record is joined into one. Towns without appraised values are named, not
  filled in from assessed values. A few values that look far too high are left as published.
- **D56. Florida's building value is worked out, because the state doesn't publish one.** It is
  market value less the land's market value, with farmland moved from its tax value to its market
  value first. On about 95,000 records from six counties, no parcel without a listed building or
  other improvement came out above $1, except 88 records in Alachua and Marion counties. Those 88
  are left out, not wrongly called vacant. The other way, 52 records with a listed building came
  out at zero, so a few could still look vacant. Two download fixes came with it: pages are
  asked for by exact ID range, because the largest counties timed out, and a FEMA flood shape too
  big to send is asked for again with coordinates rounded to about 4 inches.
  The $3,000 value floor is unchanged, though it rejects 1,473 of Madison County's 1,680 values.
- **D56a. Four states get their own value floor, by one rule.** A value below the floor is treated
  as unusable. In Kaufman County the $3,000 floor is 23% of the typical (median) value of vacant
  and farm land of 10 to 200 acres, $12,945 an acre. The same 23% of each state's own typical value,
  rounded to $100, gives Vermont $500, Massachusetts $1,000, Connecticut $1,500 and Florida $1,400.
  The typical values came from every such parcel in each state's download, about 160,000 in all. The
  floors reject 3% to 9% of those statewide, against 3% in Kaufman. Average scores fell in all four
  test counties, because parcels lost the half points given for a missing value. Texas, Wisconsin,
  Montana and North Carolina keep $3,000. Stan approved this on January 1, 2027.
- **D57. A first run downloads only the data it uses.** Elevation was most of the download,
  because whole one-degree tiles were saved for every county. Now only the part within a mile
  of the parcels is read, pixel for pixel, and FEMA's low-risk zones are left out because no
  step used them. Full tiles you already have are still used. If the partial read fails, the
  whole tile is downloaded. In Kaufman and Gallatin, MT, every value of every scored parcel is
  the same as before.
- **D58. Sources download at the same time, and a stopped run carries on.** After the parcels,
  each source comes from its own site, with at most 4 requests at once to each. A source
  moves into `data/raw/` only when it is complete. Before, a run stopped halfway through the
  elevation or soil download looked finished, and the next run scored with the gap. When a
  missing source arrives later, every step is worked out again, so scores never keep the
  half points they had without it. Elevation and satellite images are read by
  threads that stay open until the program closes. On Windows the program could freeze when
  such a thread ended, because GDAL closes its web connections at that moment.
- **D59. Sharing results without owner names takes one step.** `parcels share`, or **Make a copy
  to share** in the dashboard, makes a ZIP of the map, top 50 and PDF. The owner columns are
  removed before those files are drawn, so a name can't slip in. Parcel IDs and locations stay,
  because the results are useless without them. The everyday files still show owners, since they
  are for your own use. Every result also says what wasn't checked: sale prices, zoning, title,
  utilities, legal road access and whether the owner would sell. Scores, ranks and the CSV are
  unchanged.
- **D60. An automated check does a whole first use on Windows.** It downloads the ZIP, starts the
  launcher, lets it install everything, and runs two real counties, one in Montana and one in
  Wisconsin, in the dashboard with Microsoft Edge. The Texas parcel site refuses GitHub's
  machines, so Kaufman can't be used. It runs when its own files change or when someone starts
  it, not on every change, because it downloads hundreds of megabytes from public sites. It uses
  Windows Server and can't see the warning Windows shows about downloaded files, so it doesn't
  replace a person trying it on their own PC.
- **D61. Four more failures give a short message instead of a crash:** a damaged parcel file, an
  empty one, a county where no parcel passes the filters, and steps run out of order. Results
  are unchanged.
- **D62. A made-up county tests the whole tool, and coverage has a floor.** Its expected scores
  are worked out by hand, so the test doesn't only repeat what the tool says. The Linux check
  fails below 90% coverage. That is a safety net, not a target. Coverage tools are added only for
  that run, so the project has no new dependency.
- **D63. The public demo is a light page plus a video, not a hosted dashboard.** The page opens at
  once, never sleeps and holds no owner details. The dashboard is built for one person on
  their own computer, and its files hold owner names. `scripts/build_sample_county.py` builds a
  made-up county, so anyone can try the real dashboard with no download.
- **D64. The demo can show a real county, scanned ahead of time.** `scripts/build_county_page.py`
  turns a finished run into a page that filters and re-ranks in the browser, over public-domain
  USGS aerial photos. It uses Kaufman County because Texas releases that parcel data as CC0. Owner
  names, mailing and site addresses, parcel numbers and the out-of-state-owner points are left
  out, so its scores use the other nine factors, and its grade cutoffs are set to match the
  tool's totals for each grade. A true live scan of a whole county is not
  practical in a browser: the downloads are 0.4 to 1.4 GB.
- **D65. Giant wetland shapes are downloaded once, and a missing layer makes results provisional.**
  In Iowa County, WI, one river system is a single shape with a 7,400-mile outline (about 33 MB). The
  wetlands site sent it again with every map tile it touches, and ran out of time. Shapes more
  than 300 km around are now left out of the tiles and fetched one by one. A failed tile no longer
  cancels the rest: it is asked for again until nothing has finished for 3 minutes. If a land
  layer is still missing, D24's half points stay, but the run summary, dashboard, map, PDF and
  shared copy call the results provisional and say to run the county again. Scores made with
  all the data don't change.
- **D66. A learned score may sit beside the current one, but never replaces it unseen.** The first
  outcome test (D50) found that distance to a city alone did as well as the ten-factor score, or
  better. So the next test learns weights from land that became lots in some Texas counties, and is
  judged on counties it has never seen. The method is written down before any result is looked at,
  and the result is published either way. The published weights and Kaufman County's results stay
  as they are. Stan approved this on January 1, 2027, lifting the earlier rule against learned
  weights.
- **D70. The demo opens on a real county, and the map offers USGS aerial photos.** The made-up
  county's drawn shapes made the results look less useful than they are. The video uses a copy of
  the Kaufman scan with owner details, parcel numbers and the out-of-state-owner points removed
  first, so its scores match the public county page (D64). `map.html` gains an "Aerial photos
  (USGS)" background, because those photos are public domain and can be shared with credit.
  Streets is still the default. The demo site now opens on that county, and the made-up one
  moved to `sample-county.html`. Scores, ranks and the CSV are unchanged.
- **D71. The demo and the dashboard share one full-screen map page.** The old demo was a long
  scroll with a small map, which hid what the tool does. Now the aerial map fills the screen, with
  the ranked list, one parcel's reasons and the weights around it. A Table view holds the charts
  and every parcel, and About holds the limits. The dashboard shows the same page for any county
  you run, with a short list of controls beside it. The code is in `src/parcels/webapp/`, and
  `docs/demo/` holds a copy. The dashboard's page has all ten factors, the tool's own cutoffs and
  the owner details from the tax roll, so it is built in memory and never saved. The demo's leaves
  owners out (D64). The map library is MapLibre GL (BSD license) instead of Leaflet, because it
  redraws every parcel while a weight slides. It and the fonts (Open Font License) come with the
  project, so only the USGS photos load from elsewhere. Flood shapes on the page are simplified for
  viewing, and the real screening uses the full ones. Scores, ranks, the CSV, `map.html` and the
  PDF are unchanged.
