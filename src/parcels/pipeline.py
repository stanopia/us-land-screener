"""pipeline: the `parcels run` orchestration, shared by the CLI and the UI.

This holds the fetch-if-missing step, the D12 interim-reuse cascade (once any
stage recomputes, every downstream stage must too), the D20 downstream
invalidation (delete stale downstream interim before recomputing so an
interrupted run can't leave a fresh upstream beside a stale downstream), and the
four exports. **No stage logic lives here** — it only calls the stage functions.

Progress is surfaced through a `report(StageEvent)` callback so the CLI can echo
the same lines it always has (`cli._echo` prints `event.detail` when non-empty)
while the Streamlit UI shows per-stage status. The `detail` strings are the exact
text the CLI printed before this module existed; changing them changes `parcels
run` / `parcels export` output, which the regression + stdout diff guard.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from . import enrich as enrich_mod
from . import export_csv, export_map, export_pdf, filters, io, scoring, summary
from . import fetch as fetch_mod

# stage keys used in events and the plan
_PIPELINE_STAGES = ("filter", "enrich", "score")

# interim files invalidated when a given stage recomputes (D20). Never the ACS
# cache — that is expensive to refetch and unaffected by upstream recompute.
DOWNSTREAM: dict[str, tuple[str, ...]] = {
    "filter": ("enriched", "enrich_meta", "scored"),
    "enrich": ("scored",),
    "score": (),
}


@dataclass(frozen=True)
class StageEvent:
    """One progress event. `detail` is the CLI-parity line (empty = print nothing);
    `status` is start | progress | done | reused; `result` carries the stage's return value."""

    stage: str
    status: str
    detail: str = ""
    seconds: float | None = None
    result: Any = None


Reporter = Callable[[StageEvent], None]


def _emit(report: Reporter | None, event: StageEvent) -> None:
    if report is not None:
        report(event)


def raw_present(cfg: dict, root: Path) -> bool:
    """True if the parcels raw dir for the active county holds at least one file."""
    d = io.resolve_path(root, cfg["raw"]["parcels"]["dir"])
    return d.is_dir() and any(d.iterdir())


def _has_columns(path: Path, required: list[str] | None) -> bool:
    """True if `path` exists and (when `required` is given) its parquet schema has
    every required column. A missing file -> False; an unreadable schema -> True
    (treated as present, the pre-guard behavior, so we never force a recompute on a
    file we simply can't introspect)."""
    if not path.exists():
        return False
    if not required:
        return True
    try:
        import pyarrow.parquet as pq
        names = set(pq.read_schema(path).names)
    except Exception:  # noqa: BLE001 - can't read schema -> don't force a recompute
        return True
    return all(c in names for c in required)


def filtered_current(cfg: dict, root: Path) -> bool:
    """True if filtered.parquet exists AND carries the mailing columns.
    An older interim file lacks them, so it is stale -> recompute filter (D30)."""
    p = io.resolve_path(root, cfg["interim"]["filtered"])
    return _has_columns(p, cfg.get("interim", {}).get("filtered_required_columns"))


def enriched_current(cfg: dict, root: Path) -> bool:
    """True if enriched.parquet exists AND carries the columns the current scoring
    needs. A pre-Phase-2 interim lacks the env columns, so it is stale -> recompute."""
    p = io.resolve_path(root, cfg["interim"]["enriched"])
    return _has_columns(p, cfg.get("interim", {}).get("enriched_required_columns"))


def plan_stages(present: dict[str, bool], reuse: bool) -> dict[str, str]:
    """Decide compute-vs-reuse per stage (pure). `present` has keys filtered,
    funnel, enriched, scored. Mirrors the CLI cascade exactly: once any stage
    computes, all downstream stages compute."""
    plan: dict[str, str] = {}
    recompute = not reuse
    if recompute or not (present["filtered"] and present["funnel"]):
        plan["filter"] = "compute"
        recompute = True
    else:
        plan["filter"] = "reuse"
    if recompute or not present["enriched"]:
        plan["enrich"] = "compute"
        recompute = True
    else:
        plan["enrich"] = "reuse"
    if recompute or not present["scored"]:
        plan["score"] = "compute"
        recompute = True
    else:
        plan["score"] = "reuse"
    return plan


def _invalidate_downstream(cfg: dict, root: Path, stage: str) -> None:
    for key in DOWNSTREAM[stage]:
        io.resolve_path(root, cfg["interim"][key]).unlink(missing_ok=True)


# (module, attribute) looked up at call time — so nothing caches a stale
# reference and tests can monkeypatch the stage functions on their modules.
_STAGE_FNS: dict[str, tuple[Any, str]] = {
    "filter": (filters, "run_filter"),
    "enrich": (enrich_mod, "run_enrich"),
    "score": (scoring, "run_score"),
}


def export_all(cfg: dict, root: Path, report: Reporter | None = None) -> dict[str, Any]:
    """Top-50 CSV + Folium map + one-page PDF + run summary. Shared by export/run.
    Emits start/done per artifact; `done.detail` reproduces the CLI's `wrote ...`
    lines byte-for-byte."""
    out: dict[str, Any] = {}

    _emit(report, StageEvent("csv", "start"))
    csv_path, n = export_csv.run_export_csv(cfg, root)
    _emit(report, StageEvent("csv", "done", detail=f"wrote {csv_path} ({n} rows)",
                             result=(csv_path, n)))
    out["csv"] = (csv_path, n)

    _emit(report, StageEvent("map", "start"))
    map_path, size, tol = export_map.run_export_map(cfg, root)
    limit = cfg["map"]["max_bytes"]
    warn = "  OVER LIMIT" if size > limit else ""
    _emit(report, StageEvent(
        "map", "done",
        detail=f"wrote {map_path} ({size / 1_048_576:.1f} MB, simplify {tol} m, "
               f"limit {limit // 1_048_576} MB){warn}",
        result=(map_path, size, tol),
    ))
    out["map"] = (map_path, size, tol)

    _emit(report, StageEvent("pdf", "start"))
    pdf_path, content = export_pdf.run_export_pdf(cfg, root)
    _emit(report, StageEvent(
        "pdf", "done",
        detail=f"wrote {pdf_path} | parcel {content['prop_id']} "
               f"mkt_value={content['mkt_value']:.0f} "
               f"offer_low={content['offer_low']} offer_high={content['offer_high']}",
        result=(pdf_path, content),
    ))
    out["pdf"] = (pdf_path, content)

    _emit(report, StageEvent("summary", "start"))
    sum_path, s = summary.run_summary(cfg, root)
    _emit(report, StageEvent(
        "summary", "done",
        detail=summary.format_summary(s) + f"\nwrote {sum_path}",
        result=(sum_path, s),
    ))
    out["summary"] = (sum_path, s)
    return out


def _fetched(cfg: dict, root: Path, fips: str, stats: dict, report: Reporter | None) -> None:
    """Close the fetch stage: warn about downloads the run can do without, and stop on the
    rest (FetchError) after the reporter has the per-source results."""
    try:
        warnings = fetch_mod.check_fetched(cfg, root, fips, stats)
    except fetch_mod.FetchError:
        _emit(report, StageEvent("fetch", "done", result=stats))
        raise
    _emit(report, StageEvent("fetch", "done", detail="\n".join(warnings), result=stats))


def run_pipeline(
    cfg: dict, root: Path, fips: str, *, fresh: bool = False, refetch: bool = False,
    report: Reporter | None = None
) -> dict[str, Any]:
    """Fetch(-if-missing), then the reuse cascade, then the four exports. Returns
    {"fetch": stats|None, "stages": {stage: "computed"|"reused"}, "exports": {...}}.
    `refetch` force re-downloads every raw source and implies a full recompute
    on the new raw. Exceptions propagate: the CLI and the UI turn them into messages."""
    result: dict[str, Any] = {"fetch": None, "stages": {}, "exports": {}}
    topped_up = False

    def progress(line: str) -> None:
        _emit(report, StageEvent("fetch", "progress", detail=line))

    # three mutually-exclusive fetch arms.
    if refetch:
        # D33: force a full re-download, then recompute everything on the new raw.
        _emit(report, StageEvent("fetch", "start",
                                 detail=f"refetching every raw source for {fips}..."))
        stats = fetch_mod.run_fetch(cfg, root, fips, force=True, progress=progress)
        result["fetch"] = stats
        _fetched(cfg, root, fips, stats, report)
    elif not raw_present(cfg, root):
        # with no raw data for this county there is nothing to run.
        _emit(report, StageEvent("fetch", "start",
                                 detail=f"no raw data for {fips}; fetching first..."))
        stats = fetch_mod.run_fetch(cfg, root, fips, force=False, progress=progress)
        result["fetch"] = stats
        _fetched(cfg, root, fips, stats, report)
    else:
        # parcels exist but a later source (e.g. an environmental layer) may be absent
        # — top up just those, merging the manifest, without a full re-fetch.
        missing = fetch_mod.missing_sources(cfg, root)
        if missing:
            _emit(report, StageEvent(
                "fetch", "start",
                detail=f"missing raw sources for {fips}: {', '.join(missing)}; fetching first..."))
            stats = fetch_mod.run_fetch(cfg, root, fips, force=False, only=missing, progress=progress)
            result["fetch"] = stats
            _fetched(cfg, root, fips, stats, report)
            # saved steps were worked out without this data, so they can't be reused
            topped_up = any(s["status"] == "ok" for s in stats["sources"])

    # refetch implies fresh: the new raw must recompute every downstream stage.
    reuse = cfg["run"]["reuse_interim"] and not fresh and not refetch and not topped_up
    present = {k: io.resolve_path(root, cfg["interim"][k]).exists()
               for k in ("filtered", "funnel", "enriched", "scored")}
    present["filtered"] = filtered_current(cfg, root)  # stale (older) columns -> recompute
    present["enriched"] = enriched_current(cfg, root)  # stale (pre-Phase-2) columns -> recompute
    plan = plan_stages(present, reuse)

    for stage in _PIPELINE_STAGES:
        if plan[stage] == "reuse":
            _emit(report, StageEvent(stage, "reused", detail=f"{stage}: reused interim"))
            result["stages"][stage] = "reused"
        else:
            _invalidate_downstream(cfg, root, stage)
            _emit(report, StageEvent(stage, "start"))
            t0 = time.perf_counter()
            mod, fn_name = _STAGE_FNS[stage]
            r = getattr(mod, fn_name)(cfg, root)
            _emit(report, StageEvent(stage, "done", detail=f"{stage}: computed",
                                     seconds=time.perf_counter() - t0, result=r))
            result["stages"][stage] = "computed"

    result["exports"] = export_all(cfg, root, report=report)
    return result
