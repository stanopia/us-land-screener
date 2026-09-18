"""Typer command-line interface for the parcels screener.

Seven commands mirror the pipeline stages. In M0 they are stubs that print a
message and exit non-zero (2), so a stub is never mistaken for a completed
stage. Each command is filled in during its milestone.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from parcels import checkdata, filters, scoring
from parcels import enrich as enrich_mod
from parcels import profile as profile_mod
from parcels.config import find_config, load_config

app = typer.Typer(
    name="parcels",
    help="Kaufman County, TX raw-land screening demo.",
    no_args_is_help=True,
    add_completion=False,
)


def _stub(cmd: str, milestone: str) -> None:
    """Print a not-implemented notice and exit non-zero."""
    typer.echo(f"{cmd}: not implemented until {milestone}", err=True)
    raise typer.Exit(code=2)


def _load() -> tuple[dict, Path]:
    """Load config and return (cfg, repo_root). Raw paths resolve against root."""
    try:
        cfg_path = find_config()
    except FileNotFoundError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(code=2)
    return load_config(cfg_path), cfg_path.parent


@app.command("check-data")
def check_data() -> None:
    """Verify every configured raw source exists, loads, and has a CRS. (M1)"""
    cfg, root = _load()
    results = checkdata.check_all(cfg, root)
    typer.echo(checkdata.format_report(results, root, cfg_path=find_config()))
    raise typer.Exit(code=0 if all(r.ok for r in results) else 1)


@app.command("profile")
def profile(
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
    """Report parcel count, dataset vintage, and per-field null rates. (M1)"""
    cfg, root = _load()
    code, text = profile_mod.run_profile(cfg, root, source=source, rows=rows, schema=schema)
    typer.echo(text)
    raise typer.Exit(code=code)


@app.command("filter")
def filter_cmd() -> None:
    """Clean, use/acreage filter, hard exclusions, and funnel. (M2)"""
    cfg, root = _load()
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
def enrich() -> None:
    """Slope, distances, tract growth, shape, owner signal (survivors). (M3)"""
    cfg, root = _load()
    stats, dt = enrich_mod.run_enrich(cfg, root)
    typer.echo(
        f"enriched {stats['n']} survivors | ACS 5-yr {stats['acs_base_vintage']}->"
        f"{stats['acs_current_vintage']} | tract_no_base={stats['tract_no_base']}"
    )
    typer.echo(f"enrich: {dt:.1f}s")


@app.command("score")
def score() -> None:
    """Six sub-scores, total, grade, rank, offers, and flags. (M4)"""
    cfg, root = _load()
    stats, dt = scoring.run_score(cfg, root)
    g = stats["grades"]
    typer.echo(
        f"scored {stats['n']} parcels | A={g['A']} B={g['B']} C={g['C']} "
        f"| value_suspect={stats['value_suspect']}"
    )
    typer.echo(f"score: {dt:.1f}s")


@app.command("export")
def export() -> None:
    """Write the top-50 CSV, run summary, map, and one-page PDF. (M5-M7)"""
    _stub("export", "M5-M7")


@app.command("run")
def run() -> None:
    """Execute every stage in order. (M5)"""
    _stub("run", "M5")


if __name__ == "__main__":
    app()
