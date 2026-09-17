"""Typer command-line interface for the parcels screener.

Seven commands mirror the pipeline stages. In M0 they are stubs that print a
message and exit non-zero (2), so a stub is never mistaken for a completed
stage. Each command is filled in during its milestone.
"""

from __future__ import annotations

import typer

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


@app.command("check-data")
def check_data() -> None:
    """Verify every configured raw source exists, loads, and has a CRS. (M1)"""
    _stub("check-data", "M1")


@app.command("profile")
def profile() -> None:
    """Report parcel count, dataset vintage, and per-field null rates. (M1)"""
    _stub("profile", "M1")


@app.command("filter")
def filter_cmd() -> None:
    """Clean, use/acreage filter, hard exclusions, and funnel. (M2)"""
    _stub("filter", "M2")


@app.command("enrich")
def enrich() -> None:
    """Slope, distances, tract growth, shape, owner signal (survivors). (M3)"""
    _stub("enrich", "M3")


@app.command("score")
def score() -> None:
    """Six sub-scores, total, grade, rank, offers, and flags. (M4)"""
    _stub("score", "M4")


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
