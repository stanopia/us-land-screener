"""summary: write out/run_summary.json and echo it.

The summary carries the funnel stages (so they can be checked
against the JSON), the scored count, the count per grade (which sums to scored),
the dataset tax_year, and the ACS growth window used.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from . import io, staleness
from .parcel_normalize import AUDIT_NAME

# What no output here can tell. Shown with every result: run summary, map, PDF wording, dashboard (D59).
LIMITS = (
    "These are leads to check, not appraisals. Values come from tax rolls, not sale prices. "
    "Not checked: zoning, title, utilities, legal road access, or whether the owner would sell. "
    "Some parcels may already be built on."
)


def vacancy_note(flags, scored_n: int) -> str | None:
    """Say how many parcels passed the vacant-land test only because the roll shows no
    building value (imp_zero_fallback, D14/D17), or None if there are none (D43)."""
    n = sum("imp_zero_fallback" in str(cell).split(";") for cell in flags)
    if not n:
        return None
    return (
        f"Vacant land: {n:,} of {scored_n:,} parcels ({n / scored_n:.0%}) have no usable land-use "
        "code. They count as vacant only because the tax roll shows no building value, so check "
        "a recent aerial photo."
    )


def flag_labels(cell, cfg: dict) -> list[str]:
    """A row's flags in plain words (config flags.labels); a flag without one keeps its code."""
    labels = cfg.get("flags", {}).get("labels") or {}
    return [labels.get(f, f) for f in str(cell or "").split(";") if f]


def flood_note(cfg: dict, root: Path) -> str | None:
    """Say so when FEMA has no digital flood map for a good part of the land (D54): with no
    map, "0% in a flood zone" means not checked. None when the county is mapped."""
    try:
        cov = json.loads(io.resolve_path(root, cfg["interim"]["flood_coverage"]).read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError):
        return None
    n, unmapped = cov["n"], cov["unmapped"]
    if not n or unmapped / n < cfg["exclusions"]["flood"]["unmapped_note_share"]:
        return None
    return (f"Flood zones: FEMA's digital map doesn't cover {unmapped:,} of the {n:,} parcels checked, "
            "so a 0% flood share there means unknown. Check the town's paper flood map.")


def provisional_note(cfg: dict, meta: dict) -> str | None:
    """Say that the grades aren't final when a whole land-data layer is missing (D65)."""
    missing = [n for n, info in (meta.get("env") or {}).items() if info.get("status") != "ok"]
    if not missing:
        return None
    labels = cfg.get("source_labels") or {}
    names = " and ".join(labels.get(n, n) for n in missing)
    return (f"Provisional results: this county was scored without its data for {names}, so every parcel "
            "got half points there and grades may change. Run this county again to fill it in. If that "
            "keeps failing, the source may be down or may not cover this county.")


def read_enrich_meta(cfg: dict, root: Path) -> dict:
    """What the enrich step recorded, or {} (missing file, bad JSON, or no path for it)."""
    try:
        return json.loads(io.resolve_path(root, cfg["interim"]["enrich_meta"]).read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError):
        return {}


def parcel_audit(cfg: dict, root: Path) -> dict:
    """What the parcel download changed or couldn't find (fetch writes it), or {}."""
    d = (cfg.get("raw", {}).get("parcels") or {}).get("dir")
    try:
        return json.loads((io.resolve_path(root, d) / AUDIT_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}


def build_summary(cfg: dict, root: Path, today: date | None = None) -> dict:
    funnel = json.loads(io.resolve_path(root, cfg["interim"]["funnel"]).read_text(encoding="utf-8"))
    scored = io.read_geoparquet(io.resolve_path(root, cfg["interim"]["scored"]))
    counts = scored["grade"].value_counts().to_dict()
    grades = {k: int(counts.get(k, 0)) for k in ("A", "B", "C")}
    # one year everywhere but in town-by-town states, where the most common one is shown
    years = scored["tax_year"].dropna().astype(int)
    tax_year = int(years.mode().iloc[0]) if len(years) else None

    # Prefer the vintages enrich actually used (enrich_meta.json); fall back to
    # inferring from cached filenames only if that manifest is missing.
    meta = read_enrich_meta(cfg, root)
    acs_window = None
    if "acs_base" in meta and "acs_current" in meta:
        acs_window = {"base": int(meta["acs_base"]), "current": int(meta["acs_current"])}
    else:
        base = io.resolve_path(root, cfg["acs"]["cache_dir"])
        vintages = sorted(int(p.stem.split("_")[1]) for p in base.glob("acs_*.json"))
        if vintages:
            acs_window = {"base": vintages[0], "current": vintages[-1]}

    # notes travel to outputs (this JSON and the PDF footer) so uniform
    # flags and the shortened ACS window are explained rather than read as anomalies.
    notes = [
        (meta.get("parcels") or {}).get("acq_note") or
        "Purchase dates: the Texas parcel data has no real ones, so no parcel earns points "
        "for long ownership."
    ]
    vacancy = vacancy_note(scored["flags"], len(scored))
    if vacancy:
        notes.append(vacancy)
    flood = flood_note(cfg, root)
    if flood:
        notes.append(flood)
    if acs_window and acs_window["base"] != 2020:
        span = acs_window["current"] - acs_window["base"]
        notes.append(
            f"Population growth covers {span} years ({acs_window['base']} to "
            f"{acs_window['current']}), but the points scale was set for 4, so growth points run "
            "a little low."
        )

    # environmental factors: a missing layer makes the results provisional (above the
    # other notes); single parcels without data get a note. Both scored half (D24)
    provisional = provisional_note(cfg, meta)
    if provisional:
        notes.insert(0, provisional)
    env = meta.get("env", {})
    for name, info in env.items():
        if info.get("status") == "ok" and info.get("n_missing"):
            notes.append(f"{name.capitalize()}: {info['n_missing']} parcels had no data, so they "
                         "scored half points on it.")

    val = meta.get("valuation")
    if val:
        p = val.get("params", {})
        notes.append(
            "Value: compares each tax appraisal per acre with the median of similar vacant or farm "
            f"parcels (within {p.get('radius_mi')} miles, size within "
            f"{int(p.get('acreage_band', 0) * 100)}%, at least {p.get('min_peers')} of them). "
            "It finds leads, not market value. "
            f"{val.get('n_few_peers', 0)} parcels had too few to compare with and "
            f"{val.get('n_unusable_value', 0)} no usable value, so they scored half points."
        )

    # road source: only the non-default (TIGER) source carries a note, so
    # Kaufman/TxDOT stdout + PDF footer are unchanged.
    ps = meta.get("parcels") or {}
    if ps.get("note"):
        notes.append(f"Parcels: {ps['note']}")

    audit = parcel_audit(cfg, root)
    if audit.get("groups_without_values"):
        notes.append(f"Missing values: no {audit['missing_there']} for any parcel in "
                     f"{', '.join(audit['groups_without_values'])}, so nothing there was screened.")
    if audit.get("groups_mostly_without"):
        notes.append(f"Missing values: no {audit['missing_there']} for most parcels in "
                     f"{', '.join(audit['groups_mostly_without'])}, so those parcels weren't screened.")
    if years.nunique() > 1:
        notes.append(f"Tax years differ by town, from {years.min()} to {years.max()}.")

    rd = meta.get("roads") or {}
    if rd.get("note"):
        notes.append(f"Roads: {rd['note']}")

    # working CRS: note only a per-county-derived CRS (auto UTM or a county
    # override); TX/state_working and an explicit int print nothing (Kaufman unchanged).
    cm = meta.get("crs") or {}
    basis = cm.get("basis") or ""
    if basis.startswith("utm_auto") or basis == "crs.county_working":
        notes.append(f"Map projection: EPSG:{cm['working']} ({basis}). Acres and distances are "
                     "measured in it.")

    # data-staleness: advisory only; None if cfg has no `staleness` block.
    # staleness.report never raises (this runs in the PDF path too).
    freshness = staleness.report(cfg, root, today=today, tax_year=tax_year)

    return {
        "county": cfg["project"]["county_name"],
        "tax_year": tax_year,
        "funnel": funnel,
        "scored": int(len(scored)),
        "grades": grades,
        "value_suspect": int(scored["value_suspect"].sum()),
        "acs_growth_window": acs_window,
        "env": env,
        "valuation": val,
        "limits": LIMITS,
        "provisional": bool(provisional),
        "notes": notes,
        "staleness": freshness,
    }


def format_summary(s: dict) -> str:
    lines = [
        f"run summary — {s['county']} (tax year {s['tax_year']})",
        "funnel:",
    ]
    for st in s["funnel"]:
        lines.append(f"  {st['stage']:14s} remaining={st['remaining']:>7}  removed={st['removed']:>7}")
    g = s["grades"]
    lines.append(f"scored={s['scored']}  A={g['A']} B={g['B']} C={g['C']}{'  (PROVISIONAL)' if s.get('provisional') else ''}  value_suspect={s['value_suspect']}")
    if s["acs_growth_window"]:
        w = s["acs_growth_window"]
        lines.append(f"ACS growth window: {w['base']} -> {w['current']} (5-year)")
    for note in s.get("notes", []):
        lines.append(f"note: {note}")
    if s.get("limits"):
        lines.append(f"limits: {s['limits']}")
    if s.get("staleness"):
        lines += staleness.format_warnings(s["staleness"])
    return "\n".join(lines)


def run_summary(cfg: dict, root: Path, today: date | None = None) -> tuple[Path, dict]:
    s = build_summary(cfg, root, today=today)
    path = io.resolve_path(root, cfg["output"]["run_summary"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(s, indent=2), encoding="utf-8")
    return path, s
