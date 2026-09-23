"""check-data: verify each configured raw source exists, loads, and has a CRS.

Exits non-zero and names the bad source(s). DEM-covers-parcels is a WARN, not a
failure (the exit contract is present + loads + has-CRS). See M1.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import io


@dataclass
class SourceResult:
    source: str
    kind: str
    ok: bool
    summary: str
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    optional: bool = False  # a missing optional source is a WARN, not a failure (D24)


def _relpath(p, root) -> str:
    try:
        return str(Path(p).resolve().relative_to(Path(root).resolve()))
    except Exception:
        return str(p)


def check_vector(source, spec, root):
    directory = io.resolve_path(root, spec["dir"])
    try:
        cands = io.discover(directory, spec.get("glob", "*"))
        ref, notes = io.select_vector(source, cands, spec.get("layer"))
        info = io.inspect_vector(source, ref)
    except io.DataError as e:
        return SourceResult(
            source, "vector", False, f"{_relpath(directory, root)}  ({e.message})", [e.message]
        ), None
    problems = ["no CRS"] if info.crs is None else []
    feats = "unknown" if info.features < 0 else str(info.features)
    summary = (
        f"{_relpath(info.path, root)} [{info.layer}]  crs={info.crs or 'NONE'}  features={feats}"
    )
    return SourceResult(source, "vector", not problems, summary, problems, list(notes)), info


def check_raster(source, spec, root):
    directory = io.resolve_path(root, spec["dir"])
    cands = io.discover(directory, spec.get("glob", "*.tif"))
    if not cands:
        return SourceResult(
            source,
            "raster",
            False,
            f"{_relpath(directory, root)}  (no raster found)",
            ["no raster found"],
        ), []
    infos, problems, notes = [], [], []
    for p in cands:
        try:
            ri = io.inspect_raster(source, p)
        except io.DataError as e:
            problems.append(e.message)
            continue
        infos.append(ri)
        if ri.crs is None:
            problems.append(f"{p.name}: no CRS")
        notes.append(
            f"{_relpath(p, root)}  crs={ri.crs or 'NONE'}  res={ri.res}  dtype={ri.dtype}  nodata={ri.nodata}"
        )
    crss = sorted({ri.crs or "NONE" for ri in infos})
    geo = "yes" if infos and all(ri.is_geographic for ri in infos) else ("no" if infos else "?")
    summary = f"{len(infos)} tile(s)  crs={'/'.join(crss)}  geographic={geo}"
    if len(crss) > 1:
        notes.append(f"tiles have differing CRS labels: {crss}")
    ok = bool(infos) and not problems
    return SourceResult(source, "raster", ok, summary, problems, notes), infos


def bbox_union_contains(tile_bounds, target_bounds) -> bool:
    """Pure: does the union of the tile boxes contain the target box?"""
    from shapely.geometry import box
    from shapely.ops import unary_union

    union = unary_union([box(*b) for b in tile_bounds])
    return bool(union.contains(box(*target_bounds)))


def dem_coverage(dem_infos, target_info, cover_src) -> str:
    if not dem_infos:
        return "coverage: skipped (no DEM tiles)"
    if target_info is None or target_info.crs is None or target_info.total_bounds is None:
        return f"coverage: skipped ({cover_src} bbox unavailable)"
    crss = {ri.crs for ri in dem_infos}
    if len(crss) != 1:
        return "coverage: skipped (DEM tiles have differing CRS)"
    dem_crs = next(iter(crss))
    try:
        tgt = io.bounds_to_crs(target_info.total_bounds, target_info.crs, dem_crs)
        covered = bbox_union_contains([ri.bounds for ri in dem_infos], tgt)
    except Exception as e:
        return f"coverage: skipped ({e})"
    verdict = "yes" if covered else "NO (WARN)"
    return f"coverage: {cover_src} bbox in {dem_crs} -> fully covered: {verdict}"


def check_all(cfg: dict, root: Path) -> list[SourceResult]:
    results: list[SourceResult] = []
    vinfos: dict = {}
    raster_infos: dict = {}  # per source, so a second raster (canopy) doesn't clobber the DEM
    for source, spec in cfg["raw"].items():
        kind = spec.get("kind")
        if kind == "vector":
            res, info = check_vector(source, spec, root)
            if info is not None:
                vinfos[source] = info
        elif kind == "raster":
            res, infos = check_raster(source, spec, root)
            raster_infos[source] = infos
        else:
            res = SourceResult(
                source, str(kind), False, f"unknown kind '{kind}'", [f"unknown kind '{kind}'"]
            )
        res.optional = bool(spec.get("optional"))
        results.append(res)
    # The coverage check is about the elevation raster ("dem") covering the parcels.
    if raster_infos.get("dem"):
        cover_src = cfg.get("check_data", {}).get("dem_must_cover")
        note = dem_coverage(raster_infos["dem"], vinfos.get(cover_src), cover_src)
        for r in results:
            if r.source == "dem":
                r.notes.append(note)
    return results


def format_report(results: list[SourceResult], root: Path, cfg_path=None) -> str:
    lines: list[str] = []
    if cfg_path:
        lines.append(f"check-data  (config: {cfg_path})")
    for r in results:
        status = "OK  " if r.ok else ("WARN" if r.optional else "FAIL")
        lines.append(f"{status}  {r.source:13s} {r.summary}")
        for n in r.notes:
            lines.append(f"          - {n}")
        for p in r.problems:
            lines.append(f"          ! {p}")
    n_bad = sum(1 for r in results if not r.ok and not r.optional)
    optional_missing = [r.source for r in results if not r.ok and r.optional]
    total = len(results)
    if n_bad == 0:
        n_ok = sum(1 for r in results if r.ok)
        line = f"check-data: OK - {n_ok}/{total} sources present, load, and have a CRS"
        if optional_missing:
            line += f" ({len(optional_missing)} optional missing: {', '.join(optional_missing)})"
        lines.append(line)
    else:
        bad = ", ".join(r.source for r in results if not r.ok and not r.optional)
        lines.append(f"check-data: FAILED - {n_bad} of {total} bad: {bad}")
    return "\n".join(lines)
