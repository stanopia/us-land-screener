"""I/O helpers: discovery, inspection, and attribute reads for raw sources.

M1 implements read-only discovery/inspection used by check-data and profile.
M2 adds load/reproject/repair/dedupe and GeoParquet read/write.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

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
    if path.suffix.lower() == ".gdb" or path.is_dir():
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
        for lyr in _candidate_layers(p):
            options.append((p, lyr))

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
    import geopandas as gpd
    from shapely.geometry import box

    gs = gpd.GeoSeries([box(*bounds)], crs=src_crs).to_crs(dst_crs)
    return tuple(float(x) for x in gs.total_bounds)
