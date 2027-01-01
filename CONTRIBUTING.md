# Contributing

Thanks for helping. Bug reports, new counties and states, clearer docs and code are
all welcome. For a large change, open an issue first so we can agree on the approach.

## Never share owner details

Parcel files contain people's names and mailing addresses. Please keep them out of
commits, issues, pull requests, screenshots and test data.

- Never commit anything from `data/` or `out/`. Git ignores both, so don't force-add.
- Use made-up names and addresses in tests.
- The map, top-50 CSV, PDF and dashboard show owner names. Don't attach or
  screenshot them.

If you find real owner details in the repository, open an issue that gives only the
file path, not the details.

## Set up

Install [uv](https://docs.astral.sh/uv/), then:

```bash
git clone https://github.com/stanopia/us-land-screener.git
cd us-land-screener
uv sync
uv run pytest -q
uv run ruff check .
```

The tests run offline and use small made-up datasets. One test is skipped by default
because it needs the original Kaufman County data. Another is skipped unless you add
`--with openpyxl` after `uv run`.

[How it's tested](docs/testing.md) explains the three kinds of test. To see which lines your
tests miss:

```bash
uv run --with pytest-cov pytest -q --cov --cov-report=term-missing
```

## Report a county that doesn't work

Open an issue with:

- the state, county and five-digit FIPS code
- the command you ran and the error text
- the lines from `uv run parcels check-data --county <fips>` that failed

`parcels profile` can print sample values from the parcel file, including owner names.
Remove those before you paste its output.

## Add a state

A state qualifies if it publishes parcel data that is free, covers the state (or
nearly all of it), can be downloaded by a script, and allows this use. Start with the
[state coverage table](docs/state-coverage.md).

**1. Check the fields.** The screener can't run without these five:

| Field | Meaning |
|---|---|
| `prop_id` | Parcel ID |
| `owner_name` | Owner, used only to remove government land and in your local outputs |
| `mkt_value` | Appraised market value |
| `imp_value` | Value of buildings and improvements |
| `tax_year` | Tax roll year, as a column or one fixed value |

Land-use code and the owner's mailing state also matter for quality. Check that the
fields are filled in for farmland and vacant land, not only that the columns exist.
Don't use an assessed value as a market value without saying so.

**2. Prove it with one downloaded county.** Follow
[bring your own parcels](docs/guide.md#screen-a-county-in-any-other-state-bring-your-own-parcels)
and run a real county from start to finish. This needs no code changes.

**3. Add the download.** Parcel sources are chosen in the `parcels:` section of
`config.yaml`:

- Add the source under `parcels.sources`, and its column names under `field_map`.
- Point the state's two-digit FIPS code to it in `parcels.state_sources`. Quote the
  code, as in `"48"`.
- Set `filters.use_codes` in `overrides` if the state's land-use codes differ from Texas.
- If the state has one statewide ArcGIS layer, copy the Wisconsin, Montana or North
  Carolina entry under `fetch:` (`kind: arcgis_state`). Its `normalize` steps clean the
  columns, and `need_values` stops the run when a county publishes no usable values.
- If the layer is keyed by town, list each county's towns in `src/parcels/town_counties.json`
  and use `{towns}` in `where`, as Vermont does.
- If the state has one file per town, copy the Massachusetts entry (`kind: town_zips`).
- A source that works another way needs a new function in `src/parcels/fetch.py`.
- Put state-only settings in the source's `overrides`, so other states don't change.
- If the state restricts mailings from its owner data, set `outreach_blocked`.

**4. Add tests** with made-up parcels and a fake download.
`tests/test_state_parcels.py` and `tests/test_fetch.py` are good models.

**5. In the pull request**, give the source link, its license or terms, the county
you ran, the count at each step, and how often each required field is blank.

## Ground rules for code

- **Kaufman County's results must not change.** If you have its data, run
  `PARCELS_REGRESSION=1 uv run pytest -q tests/test_regression.py`. This rewrites your
  local Kaufman results. If you don't have the data, say so in the pull request.
- **Don't change weights, cutoffs or thresholds** to make a result look better.
  Propose scoring changes in an issue first.
- **Flag missing data.** Never fill a gap silently or guess what a column means.
- **Keep settings in `config.yaml`**, not in code.
- **Keep network calls in `fetch.py` and `acs.py`.** Tests block the network.
- **Ask before adding a dependency.**
- **Describe scores as screening leads**, never as appraisals.

[CLAUDE.md](CLAUDE.md) has the same rules in the form AI coding assistants read. The
[decision log](docs/decisions.md) explains why past choices were made.

## Pull requests

Keep each one to a single topic. Say what changed, why, and what you ran to check it.
`uv run pytest -q` and `uv run ruff check .` should both pass.

By contributing, you agree that your work is released under the project's
[MIT License](LICENSE).
