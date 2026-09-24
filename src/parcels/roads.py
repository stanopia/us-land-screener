"""roads: the road-source seam (P5-M1, D36).

Which road network feeds the frontage exclusion (filters) and the major-road
distance/name (enrich, map, PDF) is chosen per county from config `roads`: Texas
counties use TxDOT (unchanged, byte-identical), every other state uses national
Census TIGER/Line roads. Both are served by one generic rule — a segment is
"major" when its `major_field` value is in `major_values`; it counts for frontage
when its `frontage_field` value is in `frontage_values` (a null `frontage_field`
means every centerline, the TxDOT behavior).

Pure helpers (columns/subsets in and out) plus one I/O loader; no network. Nothing
is cached or mutated, so the frontage load (filters) and the major load (enrich)
are independent reads of the same source.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd

from . import io


def resolve_source(cfg: dict) -> str:
    """The active road source: explicit `roads.source`, else auto by project.state_fips
    (`state_sources[state]` or `default_source`)."""
    rd = cfg["roads"]
    src = rd.get("source", "auto")
    if src == "auto":
        state = cfg.get("project", {}).get("state_fips")
        if not state:
            raise ValueError("roads.source is auto but project.state_fips is unset; resolve_county first")
        src = (rd.get("state_sources") or {}).get(state, rd["default_source"])
    if src not in rd["sources"]:
        raise ValueError(f"roads source {src!r} is not defined in roads.sources")
    return src


def spec(cfg: dict) -> dict:
    """The active profile dict, plus its `name`."""
    src = resolve_source(cfg)
    return {"name": src, **cfg["roads"]["sources"][src]}


def required_fields(sp: dict) -> list[str]:
    """Columns the active profile needs present (order-stable, deduped)."""
    fields = [sp["major_field"], sp["name_field"]]
    if sp.get("frontage_field"):
        fields.append(sp["frontage_field"])
    return list(dict.fromkeys(fields))


def missing_fields(columns, sp: dict) -> list[str]:
    cols = set(columns)
    return [f for f in required_fields(sp) if f not in cols]


def frontage_subset(roads: gpd.GeoDataFrame, sp: dict) -> gpd.GeoDataFrame:
    """Segments that count for the frontage exclusion. A null frontage_field means
    every centerline (TxDOT is public roads only) — return the frame unchanged."""
    field = sp.get("frontage_field")
    if not field:
        return roads
    return roads[roads[field].isin(sp["frontage_values"])]


def major_subset(roads: gpd.GeoDataFrame, sp: dict) -> gpd.GeoDataFrame:
    """Major roads for the distance/name. This exact `isin` expression is the
    byte-identical contract with the retired `enrich.major_road` filter."""
    return roads[roads[sp["major_field"]].isin(sp["major_values"])]


def load_roads(cfg: dict, root: Path, to_crs) -> gpd.GeoDataFrame:
    """Load the road layer for the active source, reprojected, verifying the profile's
    columns are present (a mismatched source is surfaced, never silently defaulted)."""
    sp = spec(cfg)
    roads = io.load_vector("roads", cfg["raw"]["roads"], root, to_crs=to_crs)
    missing = missing_fields(roads.columns, sp)
    if missing:
        raise io.DataError(
            "roads",
            f"road source '{sp['name']}' ({sp['label']}) expects columns {missing}; the layer has "
            f"{list(roads.columns)} — set roads.source or re-fetch with "
            "`parcels fetch --county <fips> --only roads --force`",
        )
    return roads
