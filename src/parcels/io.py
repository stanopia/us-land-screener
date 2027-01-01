"""I/O helpers: discovery, inspection, and attribute reads for raw sources.

Read-only discovery and inspection (used by check-data and profile), plus
load/reproject/repair/dedupe and GeoParquet read/write.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio


class DataError(Exception):
    """A raw source is missing, ambiguous, unreadable, or has no CRS.

    ``source`` names the configured source so callers can report which one.
    """

    def __init__(self, source: str, message: str) -> None:
        self.source = source
        self.message = message
        super().__init__(f"{source}: {message}")


@dataclass(frozen=True)
class VectorRef:
    path: Path
    layer: str | None


@dataclass(frozen=True)
class VectorInfo:
    path: Path
    layer: str
    driver: str
    crs: str | None  # normalized label, e.g. "EPSG:4326", or None
    features: int  # -1 when the driver won't report cheaply
    fields: tuple[str, ...]
    dtypes: tuple[str, ...]
    total_bounds: tuple[float, float, float, float] | None


@dataclass(frozen=True)
class RasterInfo:
    path: Path
    crs: str | None
    is_geographic: bool | None
    bounds: tuple[float, float, float, float]
    res: tuple[float, float]
    width: int
    height: int
    count: int
    dtype: str
    nodata: float | None


def resolve_path(root: Path, rel: str | Path) -> Path:
    """Absolute paths pass through; relative paths resolve against ``root``."""
    p = Path(rel)
    return p if p.is_absolute() else (root / p)


def as_globs(glob: str | list[str]) -> list[str]:
    return [glob] if isinstance(glob, str) else list(glob)


def newest_mtime(directory: Path) -> float | None:
    """Newest st_mtime over regular files under ``directory`` (recursive, because a
    parcels source is a ``.gdb`` directory of files), or None if it's missing/empty.
    Used to stamp a source's download time (fetch) and as the staleness recency
    fallback for hand-downloaded data with no manifest entry."""
    directory = Path(directory)
    if not directory.is_dir():
        return None
    mtimes = [p.stat().st_mtime for p in directory.rglob("*") if p.is_file()]
    return max(mtimes) if mtimes else None


def discover(directory: Path, globs: str | list[str]) -> list[Path]:
    """Sorted, de-duplicated matches for the glob(s); [] if the dir is missing."""
    if not directory.is_dir():
        return []
    found: set[Path] = set()
    for g in as_globs(globs):
        found.update(directory.glob(g))
    return sorted(found)


def list_layers(path: Path) -> list[str]:
    return [row[0] for row in pyogrio.list_layers(path)]


def crs_label(crs_like) -> str | None:
    """Normalize any CRS input to 'EPSG:<code>' (or the CRS name), or None."""
    if crs_like is None:
        return None
    from pyproj import CRS

    try:
        crs = CRS.from_user_input(crs_like)
    except Exception:
        return str(crs_like)
    epsg = crs.to_epsg()
    return f"EPSG:{epsg}" if epsg else crs.name


def _candidate_layers(path: Path) -> list[str]:
    # .gpkg (like .gdb) can hold multiple named layers, often not named after the file
    # (user-supplied parcels); enumerate them so select_vector can match by `layer`.
    if path.suffix.lower() in (".gdb", ".gpkg") or path.is_dir():
        return list_layers(path)
    return [path.stem]


def select_vector(
    source: str, candidates: list[Path], layer: str | None
) -> tuple[VectorRef, list[str]]:
    """Pick exactly one (path, layer). Returns (ref, notes); raises DataError."""
    notes: list[str] = []
    if not candidates:
        raise DataError(source, "no dataset found")
    options: list[tuple[Path, str]] = []
    for p in candidates:
        try:
            options += [(p, lyr) for lyr in _candidate_layers(p)]
        except Exception as e:  # a damaged or half-copied .gpkg/.gdb
            raise DataError(source, f"cannot read {p.name}: {e}") from e

    def tag(opts):
        return ", ".join(f"{p.name}:{lyr}" for p, lyr in opts)

    if layer:
        hits = [(p, lyr) for (p, lyr) in options if lyr.lower() == layer.lower()]
        if len(hits) == 1:
            return VectorRef(hits[0][0], hits[0][1]), notes
        if len(hits) > 1:
            raise DataError(source, f"layer '{layer}' is ambiguous across: {tag(hits)}")
        if len(options) == 1:
            p, lyr = options[0]
            notes.append(f"configured layer '{layer}' not found; using the only layer '{lyr}'")
            return VectorRef(p, lyr), notes
        raise DataError(source, f"configured layer '{layer}' not found; available: {tag(options)}")

    if len(options) == 1:
        return VectorRef(options[0][0], options[0][1]), notes
    raise DataError(
        source, f"multiple candidates; set raw.{source}.layer to one of: {tag(options)}"
    )


def inspect_vector(source: str, ref: VectorRef) -> VectorInfo:
    try:
        info = pyogrio.read_info(ref.path, layer=ref.layer)
        # Prove the layer actually decodes (not just that metadata reads).
        pyogrio.read_dataframe(ref.path, layer=ref.layer, max_features=1)
    except Exception as e:
        raise DataError(source, f"cannot read {ref.path.name} [{ref.layer}]: {e}") from e
    tb = info.get("total_bounds")
    fields_arr = info.get("fields")
    dtypes_arr = info.get("dtypes")
    return VectorInfo(
        path=ref.path,
        layer=info.get("layer_name") or ref.layer or "",
        driver=info.get("driver") or "",
        crs=crs_label(info.get("crs")),
        features=int(info.get("features", -1)),
        fields=tuple(fields_arr) if fields_arr is not None else (),
        dtypes=tuple(str(d) for d in dtypes_arr) if dtypes_arr is not None else (),
        total_bounds=tuple(float(x) for x in tb) if tb is not None else None,
    )


def inspect_raster(source: str, path: Path) -> RasterInfo:
    import rasterio

    try:
        with rasterio.open(path) as ds:
            crs = ds.crs
            return RasterInfo(
                path=path,
                crs=crs_label(crs) if crs else None,
                is_geographic=(bool(crs.is_geographic) if crs else None),
                bounds=tuple(float(x) for x in ds.bounds),
                res=tuple(float(x) for x in ds.res),
                width=int(ds.width),
                height=int(ds.height),
                count=int(ds.count),
                dtype=str(ds.dtypes[0]),
                nodata=ds.nodata,
            )
    except Exception as e:
        raise DataError(source, f"cannot read {path.name}: {e}") from e


def read_attributes(
    ref: VectorRef, columns=None, max_rows: int | None = None, encoding: str | None = None
) -> pd.DataFrame:
    """Attribute-only read (no geometry) — the cheap path for profiling."""
    return pyogrio.read_dataframe(
        ref.path,
        layer=ref.layer,
        read_geometry=False,
        columns=columns,
        max_features=max_rows,
        encoding=encoding,
    )


def bounds_to_crs(bounds, src_crs, dst_crs) -> tuple[float, float, float, float]:
    from shapely.geometry import box

    gs = gpd.GeoSeries([box(*bounds)], crs=src_crs).to_crs(dst_crs)
    return tuple(float(x) for x in gs.total_bounds)


# --- load / repair / dedupe / GeoParquet -------------------------------


def load_vector(source: str, spec: dict, root: Path, to_crs=None, columns=None) -> gpd.GeoDataFrame:
    """Discover, select, read (with geometry), and optionally reproject.

    Raises DataError if the source has no CRS (we cannot safely reproject).
    """
    directory = resolve_path(root, spec["dir"])
    cands = discover(directory, spec.get("glob", "*"))
    ref, _ = select_vector(source, cands, spec.get("layer"))
    try:
        gdf = pyogrio.read_dataframe(
            ref.path, layer=ref.layer, columns=columns, encoding=spec.get("encoding")
        )
    except Exception as e:
        raise DataError(source, f"cannot read {ref.path.name} [{ref.layer}]: {e}") from e
    if gdf.crs is None:
        raise DataError(source, "loaded but has no CRS")
    if isinstance(to_crs, str) and to_crs.startswith("unresolved"):  # see config.resolve_working_crs
        raise DataError(source, f"{ref.path.name} has no rows" if gdf.empty else f"map projection {to_crs}")
    if to_crs is not None:
        gdf = gdf.to_crs(to_crs)
    return gdf


def repair_geometries(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """make_valid() any invalid geometries (idempotent on valid ones)."""
    invalid = ~gdf.geometry.is_valid
    if not bool(invalid.any()):
        return gdf
    out = gdf.copy()
    out.loc[invalid, out.geometry.name] = gdf.geometry[invalid].make_valid()
    return out


def dedupe_polygons(
    gdf: gpd.GeoDataFrame,
    tiebreak: list[str],
    id_field: str = "prop_id",
    value_field: str = "mkt_value",
    non_null_exclude: list[str] | None = None,
) -> gpd.GeoDataFrame:
    """Drop exact-duplicate polygons (identical geometry), keeping one per D4.

    Duplicate prop_ids with DIFFERENT geometry are NOT dropped (distinct parcels).

    `non_null_exclude` names columns kept OUT of the `most_non_null` completeness
    count (D29): outreach-only fields (owner mailing address) must not influence
    which duplicate-polygon row survives, or adding them would silently re-order
    cleaning across counties.
    """
    g = gdf.copy()
    g["_wkb"] = g.geometry.to_wkb()
    if not bool(g["_wkb"].duplicated(keep=False).any()):
        return gdf.copy()  # uniform: callers always get a frame they own
    skip = {g.geometry.name, "_wkb", *(non_null_exclude or [])}
    attr_cols = [c for c in g.columns if c not in skip]
    g["_nonnull"] = g[attr_cols].notna().sum(axis=1)
    sort_cols: list[str] = ["_wkb"]
    ascending: list[bool] = [True]
    for tok in tiebreak:
        if tok == "most_non_null":
            sort_cols.append("_nonnull")
            ascending.append(False)
        elif tok == "mkt_value_desc":
            sort_cols.append(value_field)
            ascending.append(False)
        elif tok == "prop_id_asc":
            sort_cols.append(id_field)
            ascending.append(True)
    g = g.sort_values(sort_cols, ascending=ascending, kind="stable")
    g = g.drop_duplicates("_wkb", keep="first").drop(columns=["_wkb", "_nonnull"])
    return g


def write_geoparquet(gdf: gpd.GeoDataFrame, path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")  # a stopped write never leaves half a file under the real name
    gdf.to_parquet(tmp)
    tmp.replace(path)


def read_geoparquet(path, columns=None) -> gpd.GeoDataFrame:
    # columns must include "geometry" when given, or geopandas raises.
    return gpd.read_parquet(path, columns=columns)
