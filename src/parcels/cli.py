"""Typer command-line interface for the parcels screener.

Seven commands mirror the pipeline stages. In M0 they are stubs that print a
message and exit non-zero (2), so a stub is never mistaken for a completed
stage. Each command is filled in during its milestone.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from parcels import checkdata, export_csv, export_map, export_pdf, filters, io, scoring, summary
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


def _export_all(cfg: dict, root: Path) -> None:
    """Top-50 CSV + Folium map + one-page PDF + run summary. Shared by export/run."""
    csv_path, n = export_csv.run_export_csv(cfg, root)
    typer.echo(f"wrote {csv_path} ({n} rows)")
    map_path, size, tol = export_map.run_export_map(cfg, root)
    limit = cfg["map"]["max_bytes"]
    warn = "  OVER LIMIT" if size > limit else ""
    typer.echo(
        f"wrote {map_path} ({size / 1_048_576:.1f} MB, simplify {tol} m, "
        f"limit {limit // 1_048_576} MB){warn}"
    )
    pdf_path, content = export_pdf.run_export_pdf(cfg, root)
    typer.echo(
        f"wrote {pdf_path} | parcel {content['prop_id']} "
        f"mkt_value={content['mkt_value']:.0f} "
        f"offer_low={content['offer_low']} offer_high={content['offer_high']}"
    )
    sum_path, s = summary.run_summary(cfg, root)
    typer.echo(summary.format_summary(s))
    typer.echo(f"wrote {sum_path}")


@app.command("export")
def export() -> None:
    """Write the top-50 CSV, Folium map, one-page PDF, and run summary. (M5-M7)"""
    cfg, root = _load()
    scored_path = io.resolve_path(root, cfg["interim"]["scored"])
    if not scored_path.exists():
        typer.echo(f"no scored data at {scored_path}; run `parcels score` first", err=True)
        raise typer.Exit(code=2)
    _export_all(cfg, root)


@app.command("run")
def run(
    fresh: Annotated[
        bool, typer.Option("--fresh", help="ignore interim cache and recompute every stage")
    ] = False,
) -> None:
    """Execute every stage in order, reusing interim parquet unless --fresh. (M5)"""
    cfg, root = _load()
    reuse = cfg["run"]["reuse_interim"] and not fresh

    def have(*keys: str) -> bool:
        return all(io.resolve_path(root, cfg["interim"][k]).exists() for k in keys)

    # Once any stage recomputes, every downstream stage must too, or it would
    # reuse an interim built from now-stale upstream output (a silent default).
    recompute = not reuse
    if recompute or not have("filtered", "funnel"):
        filters.run_filter(cfg, root)
        recompute = True
        typer.echo("filter: computed")
    else:
        typer.echo("filter: reused interim")

    if recompute or not have("enriched"):
        enrich_mod.run_enrich(cfg, root)
        recompute = True
        typer.echo("enrich: computed")
    else:
        typer.echo("enrich: reused interim")

    if recompute or not have("scored"):
        scoring.run_score(cfg, root)
        recompute = True
        typer.echo("score: computed")
    else:
        typer.echo("score: reused interim")

    _export_all(cfg, root)


if __name__ == "__main__":
    app()
