"""staleness: advisory data-freshness assessment for a county's raw sources (P4-M2).

Two notions of "old", both compared against a reference date (default today):
  * DOWNLOAD RECENCY — days since the raw files were fetched. Source: the manifest's
    per-source `acquired_at` (stamped by `fetch`), else the newest file mtime under
    the source dir (approximate — hand-extracted archives keep publisher dates),
    else unknown.
  * DATA VINTAGE — what the source represents: a config year (aged from Jan 1) or a
    real date (SSURGO `saverest`). Unknown/unparseable -> "unknown".

This module is ADVISORY: it reads only local files + config (no network — it must
be importable/callable under the test socket block) and **never raises** — every
read/parse failure becomes `status: "unknown"` with the error text surfaced. It
sits inside `summary.build_summary`, which the PDF export also calls, so a raised
exception here would abort a whole `run`. `assess` is pure (inputs in, dict out)
so the thresholds test offline against a fixed `today`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from . import io

# status lattice: a source's status is the worst of its two checks.
_RANK = {"stale": 3, "unknown": 2, "fresh": 1, "n/a": 0}


@dataclass(frozen=True)
class SourceInput:
    """Raw facts collected for one source (no thresholds applied yet)."""

    source: str
    vintage: date | None
    vintage_label: str
    vintage_basis: str
    vintage_error: str | None
    acquired: date | None
    acquired_basis: str
    acquired_error: str | None


# --- pure helpers -----------------------------------------------------------


def months_between(start: date, end: date) -> int:
    """Whole months from start to end (negative if end precedes start)."""
    months = (end.year - start.year) * 12 + (end.month - start.month)
    if end.day < start.day:
        months -= 1
    return months


def parse_date(text: Any, formats: list[str]) -> date | None:
    """First format that parses `text` wins; None if falsy or nothing matches."""
    if not text or not isinstance(text, str):
        return None
    for fmt in formats:
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            continue
    return None


def config_get(cfg: dict, dotted: str) -> tuple[Any, str | None]:
    """Walk a dotted config path; return (value, None) or (None, error)."""
    node: Any = cfg
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return None, f"config {dotted} missing"
        node = node[part]
    return node, None


# --- I/O collection (never raises) ------------------------------------------


def _read_json(path: Path) -> tuple[Any, str | None]:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, f"{Path(path).name} not found"
    except (OSError, ValueError) as e:
        return None, f"{Path(path).name} unreadable: {str(e)[:80]}"


def _acquired(source: str, cfg: dict, root: Path, manifest: dict | None) -> tuple[date | None, str, str | None]:
    """Download date for a source: manifest per-source stamp, else newest file mtime,
    else unknown."""
    entries = (manifest or {}).get("sources") or []
    entry = next((s for s in entries if s.get("name") == source), None)
    if entry and entry.get("status") == "ok" and entry.get("acquired_at"):
        try:
            return datetime.fromisoformat(entry["acquired_at"]).date(), "manifest acquired_at", None
        except ValueError:
            pass  # fall through to mtime
    raw = cfg.get("raw", {}).get(source)
    if raw:
        m = io.newest_mtime(io.resolve_path(root, raw["dir"]))
        if m is not None:
            return (datetime.fromtimestamp(m).date(),
                    "file mtime (approximate; re-fetch records an exact time)", None)
        return None, "unknown", f"no files under {raw['dir']} and no manifest stamp"
    return None, "unknown", "no raw dir and no manifest stamp"


def _vintage(source: str, spec: dict, cfg: dict, root: Path) -> tuple[date | None, str, str, str | None]:
    """Return (vintage_date, label, basis, error). basis 'n/a' = source not vintage-checked."""
    if "vintage_key" in spec:
        y, err = config_get(cfg, spec["vintage_key"])
        if err or not isinstance(y, int):
            return None, "unknown", f"config {spec['vintage_key']}", err or "vintage not an int"
        url_key = spec.get("url_key")
        if url_key:
            tmpl, uerr = config_get(cfg, url_key)
            if isinstance(tmpl, str) and str(y) not in tmpl and str(y)[2:] not in tmpl:
                return (None, str(y), f"config {spec['vintage_key']}",
                        f"{spec['vintage_key']}={y} not reflected in {url_key}")
        return date(y, 1, 1), str(y), f"config {spec['vintage_key']}", None

    src = spec.get("vintage_from")
    if src == "enrich_meta":
        meta, _ = _read_json(io.resolve_path(root, cfg["interim"]["enrich_meta"]))
        if isinstance(meta, dict) and isinstance(meta.get("acs_current"), int):
            y = meta["acs_current"]
            return date(y, 1, 1), str(y), "enrich_meta.json acs_current", None
        y, err = config_get(cfg, "acs.vintage_current")
        if isinstance(y, int):
            return date(y, 1, 1), str(y), "config acs.vintage_current (no run yet)", None
        return None, "unknown", "acs vintage", err or "no acs vintage"
    if src == "survey_json":
        return _soils_vintage(cfg, root)
    return None, "n/a", "n/a", None


def _soils_vintage(cfg: dict, root: Path) -> tuple[date | None, str, str, str | None]:
    path, err = config_get(cfg, "enrich.soils.survey_json")
    if err:
        return None, "unknown", "soils survey", err
    data, rerr = _read_json(io.resolve_path(root, path))
    if rerr or not isinstance(data, list) or not data:
        return None, "unknown", "soils survey", rerr or "survey_areas.json empty"
    fmts = cfg["staleness"].get("soils_date_formats", ["%Y-%m-%d"])
    oldest: date | None = None
    oldest_area = ""
    bad: list[str] = []
    for area in data:
        raw = area.get("saverest") if isinstance(area, dict) else None
        d = parse_date(raw, fmts)
        if d is None:
            bad.append(str(raw))
        elif oldest is None or d < oldest:
            oldest, oldest_area = d, f"{area.get('areasymbol', '?')} {area.get('areaname', '')}".strip()
    if bad:
        return (None, "unknown", "soils survey saverest",
                f"unparseable saverest: {', '.join(bad[:3])}")
    label = f"{oldest.isoformat()} ({oldest_area}; oldest of {len(data)} survey areas)"
    return oldest, label, "soils survey saverest (oldest)", None


def collect(cfg: dict, root: Path) -> list[SourceInput]:
    """Read every configured source's vintage + download facts (I/O; never raises)."""
    specs = cfg["staleness"]["sources"]
    manifest, _ = _read_json(io.resolve_path(root, cfg["interim"]["manifest"]))
    out: list[SourceInput] = []
    for source, spec in specs.items():
        spec = spec or {}
        vdate, vlabel, vbasis, verr = _vintage(source, spec, cfg, root)
        adate, abasis, aerr = _acquired(source, cfg, root, manifest if isinstance(manifest, dict) else None)
        out.append(SourceInput(source, vdate, vlabel, vbasis, verr, adate, abasis, aerr))
    return out


# --- pure assessment --------------------------------------------------------


def refetch_hint(source: str, fips: str) -> str:
    """The download-recency fix for a source (its fetch quirks, D31)."""
    if source == "parcels":
        return f"run `parcels fetch --county {fips} --force` (full re-fetch; parcels define the bbox)"
    if source == "acs":
        return f"bump `acs.vintage_current`, then `parcels run --county {fips} --fresh`"
    return f"run `parcels fetch --county {fips} --force --only {source}`"


def _vintage_fix(source: str, fips: str, vintage_key: str | None = None) -> str:
    """How to advance a source's data vintage (names the config keys to bump)."""
    if source == "parcels" and vintage_key not in (None, "fetch.parcels.vintage"):
        return f"check the state for a newer release, update `{vintage_key}`, then `parcels fetch --county {fips} --force`"
    if source == "parcels":
        return f"update `fetch.parcels.vintage` + `url_template`, then `parcels fetch --county {fips} --force`"
    if source == "canopy":
        return (f"update `fetch.canopy.coverage_id/year/out_name`, then "
                f"`parcels fetch --county {fips} --force --only canopy`")
    if source in ("tiger_places", "tiger_tracts"):
        return f"update `fetch.{source}.vintage` + `url_template`, then `parcels fetch --county {fips} --force --only {source}`"
    if source == "acs":
        return f"bump `acs.vintage_current`, then `parcels run --county {fips} --fresh`"
    return refetch_hint(source, fips)  # e.g. soils vintage advances by re-fetching


def assess(inputs: list[SourceInput], policy: dict, today: date, fips: str,
           tax_year: int | None = None) -> dict:
    """Apply thresholds to collected inputs (PURE). Returns the staleness block."""
    specs = policy["sources"]
    default_days = policy.get("download_max_age_days")
    rows: list[dict] = []
    warnings: list[str] = []

    for inp in inputs:
        spec = specs.get(inp.source) or {}
        max_v = spec.get("max_vintage_age_months")

        # vintage check
        v_age: int | None = None
        if max_v is None:
            v_status = "n/a"
        elif inp.vintage is None:
            v_status = "unknown"
        elif inp.vintage > today:
            v_status = "unknown"
        else:
            v_age = months_between(inp.vintage, today)
            v_status = "stale" if v_age > max_v else "fresh"

        # download check
        lim = spec["download_max_age_days"] if "download_max_age_days" in spec else default_days
        d_age: int | None = None
        if lim is None:
            d_status = "n/a"
        elif inp.acquired is None:
            d_status = "unknown"
        else:
            d_age = (today - inp.acquired).days
            d_status = "unknown" if d_age < 0 else ("stale" if d_age > lim else "fresh")

        status = max((v_status, d_status), key=lambda s: _RANK[s])
        message = ""
        if v_status == "stale":
            message = f"{inp.source}: vintage {inp.vintage_label} is {v_age} months old (limit {max_v}) — {_vintage_fix(inp.source, fips, spec.get('vintage_key'))}"
        elif d_status == "stale":
            message = f"{inp.source}: downloaded {d_age} days ago (limit {lim}) — {refetch_hint(inp.source, fips)}"
        elif status == "unknown":
            why = inp.vintage_error or inp.acquired_error or "vintage/download date unknown"
            message = f"{inp.source}: {why}"
        if message:
            warnings.append(message)

        rows.append({
            "source": inp.source, "status": status, "message": message,
            "vintage": inp.vintage_label, "vintage_basis": inp.vintage_basis,
            "vintage_age_months": v_age, "max_vintage_age_months": max_v,
            "vintage_status": v_status,
            "acquired_at": inp.acquired.isoformat() if inp.acquired else None,
            "acquired_basis": inp.acquired_basis, "download_age_days": d_age,
            "download_max_age_days": lim, "download_status": d_status,
        })

    # tax-year cross-check: configured parcels vintage vs the data's actual tax_year
    if tax_year is not None:
        prow = next((r for r in rows if r["source"] == "parcels"), None)
        if prow and prow["vintage"] not in ("unknown", "n/a", str(tax_year)):
            prow["tax_year_mismatch"] = True
            warnings.append(
                f"parcels: data tax_year {tax_year} differs from configured vintage "
                f"{prow['vintage']} — update `fetch.parcels.vintage` + `url_template`"
            )

    counts = {k: sum(1 for r in rows if r["status"] == k) for k in ("stale", "unknown", "fresh", "n/a")}
    return {"as_of": today.isoformat(), "policy": {"download_max_age_days": default_days},
            "sources": rows, "counts": counts, "warnings": warnings}


def report(cfg: dict, root: Path, today: date | None = None,
           tax_year: int | None = None) -> dict | None:
    """Collect + assess for the active county. None when cfg has no `staleness` block
    — or when the block/cfg shape is malformed (missing `sources`, `interim.manifest`,
    etc.): this is advisory and runs in the PDF/run path, so a config typo disables
    freshness rather than aborting the run (D31's never-raises invariant)."""
    policy = cfg.get("staleness")
    if not policy:
        return None
    try:
        today = today or date.today()
        fips = cfg.get("project", {}).get("county_fips", "")
        return assess(collect(cfg, root), policy, today, fips, tax_year=tax_year)
    except Exception:  # noqa: BLE001 — advisory only; never abort a run over a config-shape typo
        return None


# --- formatting -------------------------------------------------------------


def format_warnings(block: dict) -> list[str]:
    """Header + one `  ! message` per warning (for the run/export printout)."""
    c = block["counts"]
    head = (f"data freshness (as of {block['as_of']}): "
            f"{c['stale']} stale, {c['unknown']} unknown, {c['fresh']} fresh, {c['n/a']} n/a")
    return [head] + [f"  ! {w}" for w in block["warnings"]]


def format_table(block: dict, county: str, fips: str) -> list[str]:
    """Full per-source table for `parcels freshness`."""
    lines = [f"data freshness for {county} ({fips}) — as of {block['as_of']}", ""]
    lines.append(f"  {'source':13s} {'status':8s} {'vintage':10s} {'age(mo)':>7s} {'downloaded':>11s}")
    for r in block["sources"]:
        age = "-" if r["vintage_age_months"] is None else str(r["vintage_age_months"])
        dl = r["acquired_at"] or "unknown"
        vintage = "-" if r["vintage"] in (None, "n/a") else str(r["vintage"])[:10]
        lines.append(f"  {r['source']:13s} {r['status'].upper():8s} {vintage:10s} {age:>7s} {dl:>11s}")
    c = block["counts"]
    lines += ["", f"{c['stale']} stale, {c['unknown']} unknown, {c['fresh']} fresh, {c['n/a']} n/a"]
    if block["warnings"]:
        lines.append("")
        lines += [f"  ! {w}" for w in block["warnings"]]
    return lines
