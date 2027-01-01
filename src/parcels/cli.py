"""Typer command-line interface for the parcels screener.

Commands mirror the pipeline stages plus `fetch` (programmatic data acquisition).
Every command takes `--county <fips>`; the active county is resolved from that
flag (or config `project.default_fips`) and all raw/interim/output paths are
namespaced under that county, so counties coexist.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shlex
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated

import requests
import typer

from parcels import (
    __version__,
    built_check,
    checkdata,
    export_public,
    filters,
    io,
    outreach,
    pipeline,
    roll_check,
    scoring,
    share,
    shortlist,
    staleness,
    ui_model,
)
from parcels import enrich as enrich_mod
from parcels import fetch as fetch_mod
from parcels import profile as profile_mod
from parcels import schedule as schedule_mod
from parcels.config import (
    CONFIG_ENV,
    ROOT_ENV,
    Locations,
    default_streamlit_path,
    load_config,
    locate,
    resolve_county,
    scaffold_workspace,
)

app = typer.Typer(
    name="parcels",
    help="Config-driven raw-land screening for U.S. counties. Global options "
         "(--root, --config, --version) go BEFORE the command, e.g. "
         "`parcels --root ~/land run --county 48467`.",
    no_args_is_help=True,
    add_completion=False,
)

CountyOpt = Annotated[
    str | None,
    typer.Option("--county", help="5-digit county FIPS (default: config project.default_fips)"),
]


@dataclass
class _Options:
    root: Path | None = None
    config: Path | None = None


_opts = _Options()  # set by the callback; global --root/--config precede the subcommand


def _version_cb(value: bool) -> None:
    if value:
        typer.echo(f"parcels {__version__}")
        raise typer.Exit()


@app.callback()
def _global(
    root: Annotated[
        Path | None, typer.Option(
            "--root", envvar=ROOT_ENV,
            help="writable workspace for data/ and out/ (global: put it BEFORE the command). "
                 "Default: the config.yaml's directory, else cwd")] = None,
    config: Annotated[
        Path | None, typer.Option(
            "--config", envvar=CONFIG_ENV,
            help="config.yaml to use (global: before the command). Default: walk up from "
                 "cwd, else the copy packaged with parcels")] = None,
    version: Annotated[
        bool, typer.Option("--version", callback=_version_cb, is_eager=True,
                           help="print the version and exit")] = False,
) -> None:
    """(callback) stash the global options for _load."""
    _opts.root, _opts.config = root, config


def _locate() -> Locations:
    try:
        return locate(root=_opts.root, config=_opts.config)
    except OSError as e:  # FileNotFoundError / NotADirectoryError
        typer.echo(str(e), err=True)
        raise typer.Exit(code=2)


def _load(county: str | None = None) -> tuple[dict, Path, str]:
    """Load config, resolve the active county, and return (cfg, workspace_root, fips)."""
    loc = _locate()
    if loc.source == "packaged":  # stderr only; never printed inside the repo
        typer.echo(
            f"config: packaged default (no config.yaml found; workspace {loc.root}). "
            f"Run `parcels init {shlex.quote(str(loc.root))}` to copy it there for editing.",
            err=True,
        )
    try:
        cfg, fips = resolve_county(load_config(loc.config), county, root=loc.root)
    except ValueError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(code=2)
    return cfg, loc.root, fips


@contextmanager
def _plain_errors() -> Iterator[None]:
    """Turn the failures a user can act on (a download, or a missing or unreadable source)
    into a message and exit code 1. Bugs still show a traceback. Ctrl-C exits 130."""
    try:
        yield
    except fetch_mod.FetchError as e:
        typer.echo(str(e), err=True)
    except io.DataError as e:
        typer.echo(f"Problem with the {e.source} data: {e.message}.\n"
                   "Run `parcels check-data` for the full list of sources, or "
                   "`parcels fetch` to download what is missing.", err=True)
    except requests.RequestException as e:
        typer.echo(f"Download failed: {fetch_mod.plain_error(e)}. "
                   "Check your connection, then run the same command again.", err=True)
    except KeyboardInterrupt:
        typer.echo("\nStopped. Finished downloads are kept. Run the same command again to carry on "
                   "from here.", err=True)
        raise typer.Exit(code=130)
    else:
        return
    raise typer.Exit(code=1)


def _need(cfg: dict, root: Path, key: str, command: str) -> None:
    """Stop with exit code 2 when the step before this one hasn't been run."""
    path = io.resolve_path(root, cfg["interim"][key])
    if not path.exists():
        typer.echo(f"no data at {path}; run `parcels {command}` first", err=True)
        raise typer.Exit(code=2)


def _echo(event: pipeline.StageEvent) -> None:
    """Reporter for `run`/`export`: print the CLI-parity line for each stage."""
    if event.detail:
        typer.echo(event.detail)


@app.command("fetch")
def fetch_cmd(
    county: CountyOpt = None,
    force: Annotated[
        bool, typer.Option("--force", help="re-download even if raw files already exist")
    ] = False,
    only: Annotated[
        str | None,
        typer.Option("--only", help="comma-separated raw sources to fetch (default: all)"),
    ] = None,
) -> None:
    """Download raw sources for a county into data/raw/<fips>/. (network)

    With --only, fetch just those sources (parcels must already exist) and merge
    them into the manifest — e.g. `--only wetlands` to add the wetlands layer.
    """
    cfg, root, fips = _load(county)
    only_list: list[str] | None = None
    if only:
        only_list = [s.strip() for s in only.split(",") if s.strip()]
        bad = [s for s in only_list if s not in cfg["raw"]]
        if bad:
            typer.echo(
                f"unknown source(s): {', '.join(bad)}; valid: {', '.join(cfg['raw'])}", err=True
            )
            raise typer.Exit(code=2)
    with _plain_errors():
        stats = fetch_mod.run_fetch(cfg, root, fips, force=force, only=only_list, progress=typer.echo)
    for s in stats["sources"]:
        typer.echo(f"  {s['name']:14s} {s['status']:9s} {s.get('detail', '')}")
    typer.echo(
        f"fetch {fips} ({stats['county_name']}): {stats['ok']}/{stats['total']} sources "
        f"-> {stats['raw_dir']}"
    )
    raise typer.Exit(code=0 if stats["ok"] == stats["total"] else 1)


@app.command("check-data")
def check_data(county: CountyOpt = None) -> None:
    """Verify every configured raw source exists, loads, and has a CRS."""
    cfg, root, _ = _load(county)
    results = checkdata.check_all(cfg, root)
    typer.echo(checkdata.format_report(results, root, cfg_path=_locate().config))
    raise typer.Exit(code=0 if all(r.ok or r.optional for r in results) else 1)


@app.command("profile")
def profile(
    county: CountyOpt = None,
    source: Annotated[
        str | None, typer.Option("--source", help="raw vector source (default: profile.source)")
    ] = None,
    rows: Annotated[
        int | None, typer.Option("--rows", min=1, help="read only the first N rows")
    ] = None,
    schema: Annotated[
        bool, typer.Option("--schema", help="always print the raw schema dump")
    ] = False,
) -> None:
    """Report parcel count, dataset vintage, and per-field null rates."""
    cfg, root, _ = _load(county)
    code, text = profile_mod.run_profile(cfg, root, source=source, rows=rows, schema=schema)
    typer.echo(text)
    raise typer.Exit(code=code)


@app.command("filter")
def filter_cmd(county: CountyOpt = None) -> None:
    """Clean, use/acreage filter, hard exclusions, and funnel."""
    cfg, root, _ = _load(county)
    with _plain_errors():
        funnel, stats, dt = filters.run_filter(cfg, root)
    typer.echo(
        f"clean: {stats['n_clean']} parcels "
        f"(raw {stats['n_raw']}, exact-duplicate polygons dropped {stats['n_raw'] - stats['n_clean']})"
    )
    typer.echo("funnel:")
    for s in funnel:
        typer.echo(f"  {s['stage']:14s} remaining={s['remaining']:>7}  removed={s['removed']:>7}")
    typer.echo(f"survivors (not excluded): {stats['survivors']}")
    typer.echo(f"filter: {dt:.1f}s")


@app.command("enrich")
def enrich(county: CountyOpt = None) -> None:
    """Slope, distances, tract growth, shape, owner signal (survivors)."""
    cfg, root, _ = _load(county)
    _need(cfg, root, "filtered", "filter")
    with _plain_errors():
        stats, dt = enrich_mod.run_enrich(cfg, root)
    typer.echo(
        f"enriched {stats['n']} survivors | ACS 5-yr {stats['acs_base_vintage']}->"
        f"{stats['acs_current_vintage']} | tract_no_base={stats['tract_no_base']}"
    )
    typer.echo(f"enrich: {dt:.1f}s")


@app.command("score")
def score(county: CountyOpt = None) -> None:
    """Ten sub-scores, total, grade, rank, offers, and flags."""
    cfg, root, _ = _load(county)
    _need(cfg, root, "enriched", "enrich")
    stats, dt = scoring.run_score(cfg, root)
    g = stats["grades"]
    typer.echo(
        f"scored {stats['n']} parcels | A={g['A']} B={g['B']} C={g['C']} "
        f"| value_suspect={stats['value_suspect']}"
    )
    typer.echo(f"score: {dt:.1f}s")


@app.command("export")
def export(county: CountyOpt = None) -> None:
    """Write the top-50 CSV, Folium map, one-page PDF, and run summary."""
    cfg, root, _ = _load(county)
    scored_path = io.resolve_path(root, cfg["interim"]["scored"])
    if not scored_path.exists():
        typer.echo(f"no scored data at {scored_path}; run `parcels score` first", err=True)
        raise typer.Exit(code=2)
    with _plain_errors():
        pipeline.export_all(cfg, root, report=_echo)


@app.command("export-public")
def export_public_cmd(county: CountyOpt = None) -> None:
    """Write every scored parcel, without owner or address fields, to out/<fips>/."""
    cfg, root, fips = _load(county)
    scored_path = io.resolve_path(root, cfg["interim"]["scored"])
    if not scored_path.exists():
        typer.echo(f"no scored data at {scored_path}; run `parcels run --county {fips}` first", err=True)
        raise typer.Exit(code=2)
    path, n = export_public.run_export_public(cfg, root)
    typer.echo(f"wrote {path} ({n} rows) — no owner names, mailing addresses, or site addresses")


@app.command("share")
def share_cmd(county: CountyOpt = None) -> None:
    """Make a ZIP of the map, top 50 and PDF without owner names or addresses, for sharing."""
    cfg, root, fips = _load(county)
    scored_path = io.resolve_path(root, cfg["interim"]["scored"])
    if not scored_path.exists():
        typer.echo(f"no scored data at {scored_path}; run `parcels run --county {fips}` first", err=True)
        raise typer.Exit(code=2)
    with _plain_errors():
        path = share.run_share(cfg, root)
    typer.echo(f"wrote {path} — no owner names, mailing addresses, or site addresses")
    typer.echo("Parcel IDs and locations are still in it, and the county's website may show the owners.")


@app.command("check-roll")
def check_roll_cmd(
    county: CountyOpt = None,
    force: Annotated[
        bool, typer.Option("--force", help="download the county roll again")
    ] = False,
) -> None:
    """Compare scored parcels with the county's own tax roll: land use, buildings, deed date.

    Advisory: writes out/<fips>/parcel_checks.csv and changes no score or other output.
    Downloads the roll the first time (network).
    """
    cfg, root, fips = _load(county)
    if roll_check.county_spec(cfg, fips) is None:
        typer.echo(f"no county roll is configured for {fips}; add one under county_rolls.counties", err=True)
        raise typer.Exit(code=2)
    scored_path = io.resolve_path(root, cfg["interim"]["scored"])
    if not scored_path.exists():
        typer.echo(f"no scored data at {scored_path}; run `parcels run --county {fips}` first", err=True)
        raise typer.Exit(code=2)
    with _plain_errors():
        zip_path = fetch_mod.fetch_county_roll(cfg, root, fips, force=force)
    try:
        path, table = roll_check.run_check(cfg, root, fips, zip_path)
    except ValueError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(code=1)
    for line in roll_check.format_report(table, cfg, fips):
        typer.echo(line)
    typer.echo(f"wrote {path} ({len(table)} rows) — no owner names or addresses; scores unchanged")


@app.command("check-built")
def check_built_cmd(
    county: CountyOpt = None,
    force: Annotated[
        bool, typer.Option("--force", help="download the building and satellite layers again")
    ] = False,
) -> None:
    """Flag scored parcels that already look built on: building outlines + recent satellite images.

    Advisory: writes out/<fips>/built_check.csv and changes no score or other output.
    Works in any county. Downloads about 1 GB the first time (network), and reuses it after that.
    """
    cfg, root, fips = _load(county)
    if "built_check" not in cfg:
        typer.echo("this config.yaml has no built_check block; copy it from the current default config", err=True)
        raise typer.Exit(code=2)
    scored_path = io.resolve_path(root, cfg["interim"]["scored"])
    if not scored_path.exists():
        typer.echo(f"no scored data at {scored_path}; run `parcels run --county {fips}` first", err=True)
        raise typer.Exit(code=2)
    parcels = io.read_geoparquet(scored_path, columns=["geometry"])
    try:
        layers = fetch_mod.fetch_built_layers(cfg, root, parcels, date.today(), force=force)
    except (requests.RequestException, OSError, ValueError) as e:
        typer.echo(f"could not download the building or satellite layers: {fetch_mod.plain_error(e)}", err=True)
        raise typer.Exit(code=1)
    path, table, meta = built_check.run_check(cfg, root, layers)
    for line in built_check.format_report(table, meta, cfg):
        typer.echo(line)
    typer.echo(f"wrote {path} ({len(table)} rows) — no owner names or addresses; scores unchanged")


@app.command("shortlist")
def shortlist_cmd(county: CountyOpt = None) -> None:
    """List the best-ranked parcels that the checks found no sign of building on.

    Run check-built first (and check-roll where available). Writes out/<fips>/shortlist.csv
    and set_aside.csv. Changes no score, rank or other output. Offline.
    """
    cfg, root, fips = _load(county)
    if missing := [k for k in ("built_check", "county_rolls", "shortlist") if k not in cfg]:
        typer.echo(f"this config.yaml has no {missing[0]} block; copy it from the current default config", err=True)
        raise typer.Exit(code=2)
    scored_path = io.resolve_path(root, cfg["interim"]["scored"])
    if not scored_path.exists():
        typer.echo(f"no scored data at {scored_path}; run `parcels run --county {fips}` first", err=True)
        raise typer.Exit(code=2)
    try:
        path, aside_path, keep, aside, notes = shortlist.run_shortlist(cfg, root)
    except ValueError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(code=1)
    for note in notes:
        typer.echo(note)
    typer.echo(f"wrote {path} ({len(keep)} leads, no owner names or addresses)")
    typer.echo(f"wrote {aside_path} ({len(aside)} better-ranked parcels passed over, and why)")
    typer.echo("Scores and ranks are unchanged. The checks can miss one small new home, so look at a photo first.")


@app.command("freshness")
def freshness_cmd(
    county: CountyOpt = None,
    as_of: Annotated[
        str | None, typer.Option("--as-of", help="assess as of YYYY-MM-DD (default: today)")
    ] = None,
) -> None:
    """Per-source data vintage + download age vs config `staleness` (advisory, offline).

    Exit 0 = every source within policy; 1 = any stale/unknown; 2 = usage error.
    """
    cfg, root, fips = _load(county)
    today = None
    if as_of:
        try:
            today = date.fromisoformat(as_of)
        except ValueError:
            typer.echo(f"bad --as-of {as_of!r}; use YYYY-MM-DD", err=True)
            raise typer.Exit(code=2)
    # tax_year (for the parcels vintage cross-check) from a prior run's summary, if any
    tax_year = None
    try:
        rs = json.loads(io.resolve_path(root, cfg["output"]["run_summary"]).read_text(encoding="utf-8"))
        tax_year = rs.get("tax_year")
    except (OSError, ValueError, KeyError):
        tax_year = None
    block = staleness.report(cfg, root, today=today, tax_year=tax_year)
    if block is None:
        typer.echo("config.yaml has no `staleness` block", err=True)
        raise typer.Exit(code=2)
    county_name = cfg["project"].get("county_name") or fips
    for line in staleness.format_table(block, county_name, fips):
        typer.echo(line)
    stale_or_unknown = block["counts"]["stale"] + block["counts"]["unknown"]
    raise typer.Exit(code=1 if stale_or_unknown else 0)


@app.command("outreach")
def outreach_cmd(
    county: CountyOpt = None,
    top: Annotated[
        int | None, typer.Option("--top", min=1, help="how many ranked owners (default: config outreach.top_n)")
    ] = None,
) -> None:
    """Write the top-N owner mailing list from the public roll to out/<fips>/.

    Contains owner PII (names + mailing addresses); it is written under out/ (which
    is gitignored) and must never be committed. No skip tracing — public roll only.
    """
    cfg, root, fips = _load(county)
    scored_path = io.resolve_path(root, cfg["interim"]["scored"])
    if not scored_path.exists():
        typer.echo(f"no scored data at {scored_path}; run `parcels run --county {fips}` first", err=True)
        raise typer.Exit(code=2)
    try:
        path, n = outreach.run_export_mailing(cfg, root, top_n=top)
    except outreach.OutreachBlocked as e:
        typer.echo(f"no mailing list for {fips}: {e}", err=True)
        raise typer.Exit(code=2)
    except ValueError as e:
        typer.echo(
            f"scored data for {fips} predates the mailing fields; "
            f"run `parcels run --county {fips}` to regenerate it ({e})",
            err=True,
        )
        raise typer.Exit(code=2)
    typer.echo(f"wrote {path} ({n} rows) — contains owner PII: keep under out/, never commit")


@app.command("schedule")
def schedule_cmd(
    county: CountyOpt = None,
    cadence: Annotated[
        str | None, typer.Option("--cadence", help="weekly | daily (default: config schedule.cadence)")
    ] = None,
) -> None:
    """Generate an auto-refresh schedule (wrapper + launchd plist + cron line).

    GENERATE-ONLY: writes the artifacts under out/<fips>/schedule/ and prints install
    instructions — it never installs a launchd/cron job itself.
    """
    cfg, root, fips = _load(county)
    if cadence and cadence not in ("weekly", "daily"):
        typer.echo(f"bad --cadence {cadence!r}; use weekly|daily", err=True)
        raise typer.Exit(code=2)
    if sys.platform == "win32":
        typer.echo(
            "`parcels schedule` writes a macOS/Linux script, so it isn't available on Windows. "
            f"In Task Scheduler, run this from {root} instead:\n"
            f"  {parcels_command(root)} run --county {fips} --refetch", err=True)
        raise typer.Exit(code=2)
    r = schedule_mod.run_schedule(cfg, root, fips, cadence=cadence, cmd=parcels_command(root))
    typer.echo(f"wrote {r['cadence']} auto-refresh schedule for {fips} -> {r['out_dir']}")
    typer.echo(f"  wrapper: {r['wrapper']}")
    typer.echo(f"  launchd: {r['plist']}  (launchctl load ~/Library/LaunchAgents/{r['label']}.plist)")
    typer.echo(f"  cron:    {r['cron']}")
    typer.echo(f"  nothing installed — see {r['readme']}")


@app.command("init")
def init_cmd(
    directory: Annotated[
        Path | None, typer.Argument(help="workspace directory (default: --root / PARCELS_ROOT / cwd)")
    ] = None,
    force: Annotated[
        bool, typer.Option("--force", help="overwrite existing config.yaml / .streamlit/config.toml")
    ] = False,
) -> None:
    """Scaffold a workspace outside the repo: copy the packaged config.yaml and
    .streamlit/config.toml there so `parcels run` uses them and writes data/ + out/
    beside them. Existing files are kept unless --force."""
    target = (directory or _opts.root or Path.cwd()).resolve()
    for path, status in scaffold_workspace(target, force=force):
        note = "  (use --force to overwrite)" if status == "kept" else ""
        typer.echo(f"{status}: {path}{note}")
    typer.echo(f"workspace ready: {target}")
    typer.echo(f"  next: cd {shlex.quote(str(target))} && parcels run --county <fips>")


@app.command("run")
def run(
    county: CountyOpt = None,
    fresh: Annotated[
        bool, typer.Option("--fresh", help="ignore interim cache and recompute every stage")
    ] = False,
    refetch: Annotated[
        bool, typer.Option("--refetch", help="re-download every raw source, then recompute")
    ] = False,
    allow_rebaseline: Annotated[
        bool, typer.Option("--allow-rebaseline",
                           help="permit --refetch on the byte-identical baseline county")
    ] = False,
) -> None:
    """Execute every stage in order, reusing interim parquet unless --fresh.

    --refetch forces a fresh download of all raw sources and a full recompute.
    """
    cfg, root, fips = _load(county)
    # D33 baseline guard: refetching the baseline county re-downloads the raw behind
    # the committed byte-identical fixture and can change top50.csv. Refuse unless the
    # user explicitly opts in (and then must re-capture the hash).
    if refetch and fips == cfg["run"].get("baseline_fips") and not allow_rebaseline:
        typer.echo(
            f"refusing --refetch on baseline county {fips}: this would re-download the raw "
            f"behind tests/fixtures/kaufman_top50_baseline.sha256 and may change out/{fips}/"
            "top50.csv. Re-run with --allow-rebaseline, then re-capture the hash with "
            "`PARCELS_REGRESSION=1 uv run pytest tests/test_regression.py` after reviewing the change.",
            err=True,
        )
        raise typer.Exit(code=2)
    if refetch and fips == cfg["run"].get("baseline_fips"):
        typer.echo(f"WARNING: refetching baseline county {fips}; the byte-identical fixture "
                   "will need re-capturing after review.")
    with _plain_errors():
        pipeline.run_pipeline(cfg, root, fips, fresh=fresh, refetch=refetch, report=_echo)
    typer.echo("The map, top 50 and PDF show owner names. For a copy without them: "
               f"parcels share --county {fips}")


def launch_command(port: int, headless: bool, python: str = sys.executable,
                   extra: list[str] | None = None) -> list[str]:
    """The `streamlit run` command line for the dashboard (no streamlit import here,
    so the CLI stays fast). Built as a list so it is testable without spawning.
    `extra` appends config flags when the workspace has no .streamlit/config.toml."""
    script = Path(__file__).with_name("ui_app.py")
    return [python, "-m", "streamlit", "run", str(script),
            "--server.address", "localhost",  # this computer only: results hold owner names
            "--server.port", str(port), "--server.headless", "true" if headless else "false",
            *(extra or [])]


def parcels_command(root: Path, python: str = sys.executable) -> str:
    """How a generated wrapper invokes the CLI: `uv run parcels` inside the uv project
    (uv.lock beside the workspace), else this interpreter's `-m parcels.cli` (an
    installed uv-tool / pipx venv). Shell-quoted since paths may contain spaces."""
    if (root / "uv.lock").is_file():
        return "uv run parcels"
    return f"{shlex.quote(python)} -m parcels.cli"


@app.command("ui")
def ui(
    county: CountyOpt = None,
    port: Annotated[
        int | None, typer.Option("--port", help="dashboard port (default: config ui.port)")
    ] = None,
    headless: Annotated[
        bool, typer.Option("--headless", help="don't auto-open a browser tab")
    ] = False,
) -> None:
    """Launch the local Streamlit dashboard. No pipeline logic here — it just
    starts the app, which drives pipeline.run_pipeline like `run` does."""
    cfg, root, _ = _load(county)
    loc = _locate()
    if importlib.util.find_spec("streamlit") is None:
        typer.echo("streamlit is not installed; run `uv sync`", err=True)
        raise typer.Exit(code=2)
    port = port or cfg["ui"]["port"]
    typer.echo(
        f"Starting the dashboard at http://localhost:{port} — "
        "close this window or press Ctrl-C to stop."
    )
    # keep telemetry/email-prompt off even in a workspace with no .streamlit/config.toml
    extra = None if (root / ".streamlit" / "config.toml").is_file() else \
        ui_model.streamlit_flags(default_streamlit_path())
    cmd = launch_command(port, headless, extra=extra)
    env = {**os.environ, ROOT_ENV: str(root), CONFIG_ENV: str(loc.config)}
    raise typer.Exit(code=subprocess.call(cmd, cwd=root, env=env))


if __name__ == "__main__":
    app()
