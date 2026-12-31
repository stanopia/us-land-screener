"""summary: write out/run_summary.json and echo it.

The summary carries the M2 funnel stages (so criterion 4's reconcile check runs
against the JSON), the scored count, the count per grade (which sums to scored),
the dataset tax_year, and the ACS growth window used. See M5.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from . import io, staleness


def vacancy_note(flags, scored_n: int) -> str | None:
    """Say how many parcels passed the vacant-land test only because the roll shows no
    building value (imp_zero_fallback, D14/D17), or None if there are none (D43)."""
    n = sum("imp_zero_fallback" in str(cell).split(";") for cell in flags)
    if not n:
        return None
    return (
        f"vacancy inferred for {n:,} of {scored_n:,} parcels ({n / scored_n:.0%}): no usable "
        "land-use code, only no building value on the tax roll (imp_zero_fallback). Check a "
        "recent aerial photo (D43)."
    )


def build_summary(cfg: dict, root: Path, today: date | None = None) -> dict:
    funnel = json.loads(io.resolve_path(root, cfg["interim"]["funnel"]).read_text(encoding="utf-8"))
    scored = io.read_geoparquet(io.resolve_path(root, cfg["interim"]["scored"]))
    counts = scored["grade"].value_counts().to_dict()
    grades = {k: int(counts.get(k, 0)) for k in ("A", "B", "C")}
    tax_year = int(scored["tax_year"].iloc[0]) if len(scored) else None

    # Prefer the vintages enrich actually used (enrich_meta.json); fall back to
    # inferring from cached filenames only if that manifest is missing.
    meta: dict = {}
    try:
        meta = json.loads(io.resolve_path(root, cfg["interim"]["enrich_meta"]).read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError):  # missing file, bad JSON, or no enrich_meta path
        meta = {}
    acs_window = None
    if "acs_base" in meta and "acs_current" in meta:
        acs_window = {"base": int(meta["acs_base"]), "current": int(meta["acs_current"])}
    else:
        base = io.resolve_path(root, cfg["acs"]["cache_dir"])
        vintages = sorted(int(p.stem.split("_")[1]) for p in base.glob("acs_*.json"))
        if vintages:
            acs_window = {"base": vintages[0], "current": vintages[-1]}

    # notes travel to outputs (this JSON now, the M7 PDF footer later) so uniform
    # flags and the shortened ACS window are explained rather than read as anomalies.
    notes = [
        (meta.get("parcels") or {}).get("acq_note") or
        "no_acq_date flags every parcel by design: the StratMap source carries a "
        "constant snapshot acquisition date (D13), so the hold component is 0 for all."
    ]
    vacancy = vacancy_note(scored["flags"], len(scored))
    if vacancy:
        notes.append(vacancy)
    if acs_window and acs_window["base"] != 2020:
        span = acs_window["current"] - acs_window["base"]
        notes.append(
            f"tract_growth_pct spans a {span}-year ACS window "
            f"({acs_window['base']}->{acs_window['current']}), not the SPEC's 4-year; "
            "the growth threshold is unchanged (D15)."
        )

    # environmental factors (Phase 2): status per source; missing ones scored half (D24)
    env = meta.get("env", {})
    for name, info in env.items():
        if info.get("status") != "ok":
            notes.append(f"{name}: no data for this county, so it scored half points and each "
                         "parcel is flagged (D24).")
        elif info.get("n_missing"):
            notes.append(f"{name}: {info['n_missing']} parcels had no data (half points, flagged).")

    val = meta.get("valuation")
    if val:
        p = val.get("params", {})
        notes.append(
            "value factor: appraised $/acre vs the median of comparable vacant/ag parcels "
            f"({val.get('source')}: within {p.get('radius_mi')} mi, "
            f"+/-{int(p.get('acreage_band', 0) * 100)}% acreage, >={p.get('min_peers')} peers) "
            "-- a noisy lead-finder, not a valuation; "
            f"{val.get('n_few_peers', 0)} parcels had too few peers and "
            f"{val.get('n_unusable_value', 0)} no usable value (half points, flagged no_comps)."
        )

    # road source (P5-M1): only the non-default (TIGER) source carries a note, so
    # Kaufman/TxDOT stdout + PDF footer are unchanged.
    ps = meta.get("parcels") or {}
    if ps.get("note"):
        notes.append(f"parcels: {ps['note']}")

    rd = meta.get("roads") or {}
    if rd.get("note"):
        notes.append(f"roads: {rd['note']}")

    # working CRS (P5-M2a): note only a per-county-derived CRS (auto UTM or a county
    # override); TX/state_working and an explicit int print nothing (Kaufman unchanged).
    cm = meta.get("crs") or {}
    basis = cm.get("basis") or ""
    if basis.startswith("utm_auto") or basis == "crs.county_working":
        notes.append(f"working CRS: EPSG:{cm['working']} ({basis}); acres/distances are "
                     "computed in this projection (D37).")

    # data-staleness (P4-M2): advisory only; None if cfg has no `staleness` block.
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
    lines.append(f"scored={s['scored']}  A={g['A']} B={g['B']} C={g['C']}  value_suspect={s['value_suspect']}")
    if s["acs_growth_window"]:
        w = s["acs_growth_window"]
        lines.append(f"ACS growth window: {w['base']} -> {w['current']} (5-year)")
    for note in s.get("notes", []):
        lines.append(f"note: {note}")
    if s.get("staleness"):
        lines += staleness.format_warnings(s["staleness"])
    return "\n".join(lines)


def run_summary(cfg: dict, root: Path, today: date | None = None) -> tuple[Path, dict]:
    s = build_summary(cfg, root, today=today)
    path = io.resolve_path(root, cfg["output"]["run_summary"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(s, indent=2), encoding="utf-8")
    return path, s
