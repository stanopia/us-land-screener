"""parcel_source: the parcel-source seam (P5-M2b, D38).

Which parcel dataset the pipeline reads is chosen per county from config `parcels`,
mirroring the D36 roads seam: TxGIO StratMap in TX, a user-supplied file elsewhere.
Each source names a `field_map.<source>` that maps DATA MODEL names to a source
column (str), `null` (the file lacks it -> a blank column; only for non-required
fields), or `{value: X}` (a constant, e.g. `tax_year: {value: 2024}`).

Pure helpers + one I/O loader. For StratMap the loader sends the identical `columns=`
list (in field_map order) and adds nothing, so Kaufman's frame — hence top50.csv — is
byte-identical. Dtypes are checked, never coerced (coercion would be a silent hazard).
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

from . import io


def resolve_source(cfg: dict) -> str:
    pc = cfg["parcels"]
    src = pc.get("source", "auto")
    if src == "auto":
        state = cfg.get("project", {}).get("state_fips")
        if not state:
            raise ValueError("parcels.source is auto but project.state_fips is unset; resolve_county first")
        src = (pc.get("state_sources") or {}).get(state, pc["default_source"])
    if src not in pc["sources"]:
        raise ValueError(f"parcels source {src!r} is not defined in parcels.sources")
    return src


def spec(cfg: dict) -> dict:
    src = resolve_source(cfg)
    return {"name": src, **cfg["parcels"]["sources"][src]}


def field_map(cfg: dict) -> dict:
    key = spec(cfg)["field_map"]
    fm = cfg.get("field_map", {}).get(key)
    if fm is None:
        raise ValueError(f"field_map.{key} is not defined (parcels.source needs it)")
    return fm


def is_const(v) -> bool:
    return isinstance(v, dict) and "value" in v


def mapped_columns(fm: dict) -> list[str]:
    """The source columns to read, in field_map order — the byte-identical read contract
    (StratMap sends exactly today's list(fm.values()))."""
    return [v for v in fm.values() if isinstance(v, str)]


def apply_field_map(gdf: gpd.GeoDataFrame, fm: dict, required, numeric) -> gpd.GeoDataFrame:
    """Rename str-mapped columns to DATA MODEL names, add null (blank) and constant
    columns, and check numeric dtypes. Pure; raises ValueError on a bad mapping. For
    StratMap (all str, none null/const) this is exactly today's rename — nothing added."""
    unmapped = [f for f in required if fm.get(f) is None]
    if unmapped:
        raise ValueError(f"required parcel fields are unmapped (null): {unmapped} — "
                         "map a column or a constant {value: ...}")
    absent = [f"{dm}->{col}" for dm, col in fm.items()
              if isinstance(col, str) and col not in gdf.columns]
    if absent:
        raise ValueError(f"mapped columns absent from the parcel file: {', '.join(absent)}")

    out = gdf.rename(columns={col: dm for dm, col in fm.items() if isinstance(col, str)})
    for dm, v in fm.items():
        if v is None:
            out[dm] = np.nan if dm in numeric else None
        elif is_const(v):
            out[dm] = v["value"]
    for dm in numeric:
        if dm in out.columns and not pd.api.types.is_numeric_dtype(out[dm]):
            raise ValueError(f"parcel field {dm} is not numeric (dtype {out[dm].dtype}); "
                             "convert it in the source file — values are never coerced")
    return out


def load_parcels(cfg: dict, root: Path, to_crs) -> gpd.GeoDataFrame:
    """Load + map the parcels for the active source. Wraps a bad mapping as a DataError
    naming the source (never silently defaults)."""
    sp = spec(cfg)
    fm = field_map(cfg)
    gdf = io.load_vector("parcels", cfg["raw"]["parcels"], root, to_crs=to_crs,
                         columns=mapped_columns(fm))
    try:
        return apply_field_map(gdf, fm, cfg["parcels"]["required_fields"],
                               cfg["parcels"]["numeric_fields"])
    except ValueError as e:
        raise io.DataError("parcels", f"{e} (parcels.source '{sp['name']}', field_map.{sp['field_map']})")
