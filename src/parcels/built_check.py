"""built_check: flag scored parcels that look built on already (D45).

The tax roll and the parcel file can miss new buildings, so this optional check asks two
free national sources instead:

- **Building outlines** (Overture Maps: OpenStreetMap + Microsoft). Good at older houses
  and barns; often years behind on new ones.
- **Sentinel-2 satellite images** from the last 12 months (10 m pixels). Ground that never
  turned green in any image is a roof, pavement, gravel or graded dirt. Good at new
  subdivisions and construction; too coarse for one small home.

Either source can raise `looks_built`. It is a prompt to look at a photo, not proof, and
`no_sign` is not proof of open land. It writes its own file and NEVER feeds scoring, flags,
the funnel or any other output. No network here (fetch.fetch_built_layers downloads).
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import shapely
from rasterio import features

from . import export_csv, io

LOOKS_BUILT, NO_SIGN, NOT_CHECKED = "looks_built", "no_sign", "not_checked"
COLUMNS = ["rank", "prop_id", "grade", "score", "built_check", "built_reason", "buildings",
           "building_m2", "bare_m2", "images_from", "images_to", "maps_url"]


# --- Sentinel-2 tiles (MGRS 100 km squares) ----------------------------------


def mgrs_tile(lon: float, lat: float) -> str:
    """The Sentinel-2 tile id (e.g. 14SQB) of the MGRS square holding a WGS84 point.
    Norway/Svalbard zone exceptions are ignored: this is a US tool."""
    zone = int((lon + 180) // 6) + 1
    band = "CDEFGHJKLMNPQRSTUVWX"[min(int((lat + 80) // 8), 19)]
    epsg = (32600 if lat >= 0 else 32700) + zone
    pt = gpd.GeoSeries.from_xy([lon], [lat], crs=4326).to_crs(epsg).iloc[0]
    col = ("STUVWXYZ", "ABCDEFGH", "JKLMNPQR")[zone % 3][int(pt.x // 100_000) - 1]
    row = "ABCDEFGHJKLMNPQRSTUV"[(int(pt.y // 100_000) + (5 if zone % 2 == 0 else 0)) % 20]
    return f"{zone:02d}{band}{col}{row}"


def tiles_for(parcels: gpd.GeoDataFrame) -> list[str]:
    """Every tile id holding a parcel's center or a corner of its extent."""
    g = parcels.geometry.to_crs(4326)
    b, c = g.bounds, g.representative_point()
    pts = set(zip(c.x, c.y))
    for x in ("minx", "maxx"):
        for y in ("miny", "maxy"):
            pts |= set(zip(b[x], b[y]))
    # nearby parcels share a square, so test one point per 0.01 degree cell
    cells = {(round(x, 2), round(y, 2)) for x, y in pts}
    return sorted({mgrs_tile(x, y) for x, y in cells})


def pick_scenes(scenes: list[dict], start: date, end: date, groups: int, max_cloud: float) -> list[dict]:
    """The clearest, most complete image in each of `groups` equal slices of the period, so
    the set spans the seasons. A slice whose images are all cloudy adds none."""
    span = (end - start).days / groups
    best: dict[int, dict] = {}
    for s in sorted(scenes, key=lambda s: s["id"]):
        if not start <= s["date"] <= end or s["cloud"] is None or s["cloud"] > max_cloud:
            continue
        slot = min(int((s["date"] - start).days / span), groups - 1)
        cost = s["cloud"] + (s["nodata"] or 0)
        if slot not in best or cost < best[slot]["cloud"] + (best[slot]["nodata"] or 0):
            best[slot] = s
    return [best[k] for k in sorted(best)]


class Composite:
    """Running per-pixel summary of several images: the greenest value seen (NDVI), how
    often the pixel read as water (NDWI > 0), and how many usable looks it had."""

    def __init__(self, shape):
        self.greenest = np.full(shape, -1.0, "float32")
        self.wet = np.zeros(shape, "uint8")
        self.looks = np.zeros(shape, "uint8")

    def add(self, red, green, nir) -> None:
        red, green, nir = (np.asarray(a, "float32") for a in (red, green, nir))
        ok = (red > 0) & (green > 0) & (nir > 0)  # 0 = no data
        with np.errstate(divide="ignore", invalid="ignore"):
            ndvi = np.where(ok, (nir - red) / (nir + red), -1.0)
            ndwi = np.where(ok, (green - nir) / (green + nir), -1.0)
        self.greenest = np.maximum(self.greenest, ndvi.astype("float32"))
        self.wet += (ndwi > 0).astype("uint8")
        self.looks += ok.astype("uint8")


# --- per-parcel measurements -------------------------------------------------


def grow(mask: np.ndarray) -> np.ndarray:
    """Widen a mask by one pixel on every side (pond edges are mixed pixels)."""
    p = np.pad(mask, 1)
    h, w = p.shape
    return np.logical_or.reduce([p[1 + i:h - 1 + i, 1 + j:w - 1 + j]
                                 for i in (-1, 0, 1) for j in (-1, 0, 1)])


def measure_bare(parcels: gpd.GeoDataFrame, tif_paths: list[Path], water: gpd.GeoDataFrame | None,
                 sc: dict) -> pd.DataFrame:
    """Per parcel (index-aligned): bare_m2, seen_share (pixels with enough looks) and typical
    greenness. A parcel in several tiles keeps the tile that sees the most of it."""
    out = pd.DataFrame({"bare_m2": np.nan, "seen_share": 0.0, "typical_ndvi": np.nan},
                       index=parcels.index)
    for path in tif_paths:
        with rasterio.open(path) as r:
            greenest, wet, looks = r.read()
            tr, crs, px = r.transform, r.crs, abs(r.transform.a * r.transform.e)
        shape = greenest.shape
        geom = parcels.geometry.to_crs(crs).buffer(-sc["edge_buffer_m"])  # skip roads on the line
        burn = [(g, i + 1) for i, g in enumerate(geom) if g is not None and not g.is_empty]
        if not burn:
            continue
        label = features.rasterize(burn, out_shape=shape, transform=tr, dtype="int32")
        n = len(parcels) + 1
        seen = looks >= sc["min_looks"]
        dry = ~grow(wet >= sc["water_looks"])
        if water is not None and len(water):
            pond = water.geometry.to_crs(crs).buffer(sc["water_buffer_m"])
            dry &= features.rasterize(((g, 1) for g in pond if not g.is_empty), out_shape=shape,
                                      transform=tr, dtype="uint8") == 0
        bare = seen & dry & (greenest < sc["bare_ndvi_max"])
        size = np.array([0.0] + [g.area if g is not None else 0.0 for g in geom]) / px
        n_seen = np.bincount(label[seen], minlength=n)
        share = np.divide(n_seen, size, out=np.zeros(n), where=size > 0).clip(0, 1)[1:]
        bare_m2 = np.bincount(label[bare], minlength=n)[1:] * px
        typical = (pd.Series(greenest[seen & (label > 0)]).groupby(label[seen & (label > 0)]).median()
                   .reindex(range(1, n)).to_numpy())
        better = share > out["seen_share"].to_numpy()
        for col, val in (("bare_m2", bare_m2), ("typical_ndvi", typical), ("seen_share", share)):
            out.loc[better, col] = val[better]
    return out


def measure_buildings(parcels: gpd.GeoDataFrame, buildings: gpd.GeoDataFrame, bc: dict) -> pd.DataFrame:
    """Per parcel: count and floor area of outlines that sit mostly inside it. An outline
    straddling the line belongs to the parcel holding more than `min_inside_share` of it."""
    b = buildings[buildings.geometry.notna()].to_crs(parcels.crs)
    b = b[b.area >= bc["min_area_m2"]]
    i, j = parcels.sindex.query(b.geometry.values, predicate="intersects")
    bg, pg = b.geometry.values[i], parcels.geometry.values[j]
    inside = shapely.area(shapely.intersection(bg, pg))
    keep = inside / shapely.area(bg) > bc["min_inside_share"]
    hits = pd.DataFrame({"j": j[keep], "m2": inside[keep]}).groupby("j")["m2"].agg(["size", "sum"])
    hits = hits.reindex(range(len(parcels)), fill_value=0)
    return pd.DataFrame({"buildings": hits["size"].to_numpy("int64"),
                         "building_m2": hits["sum"].to_numpy(float)}, index=parcels.index)


def classify(buildings: int, bare_m2, seen_share: float, sat_usable: bool, sc: dict) -> tuple[str, str]:
    """(built_check, built_reason). `no_sign` needs the satellite to have seen the parcel:
    building outlines alone are too old to say a parcel is still open."""
    reasons = []
    seen = sat_usable and seen_share >= sc["min_seen_share"]
    if buildings > 0:
        reasons.append("building_outline")
    if seen and bare_m2 >= sc["min_bare_m2"]:
        reasons.append("ground_never_green")
    if reasons:
        return LOOKS_BUILT, ";".join(reasons)
    return (NO_SIGN, "") if seen else (NOT_CHECKED, "no_usable_satellite_images")


def build_table(scored: gpd.GeoDataFrame, buildings: gpd.GeoDataFrame, tif_paths: list[Path],
                water: gpd.GeoDataFrame | None, images: tuple[str, str], cfg: dict) -> tuple[pd.DataFrame, bool]:
    """(one row per scored parcel by rank, whether the satellite test could be used)."""
    bc = cfg["built_check"]
    sc = bc["satellite"]
    g = scored.sort_values("rank", kind="stable").reset_index(drop=True)
    g = g.join(measure_buildings(g, buildings, bc["buildings"])).join(measure_bare(g, tif_paths, water, sc))
    # In dry country most open land never greens up, so "never green" says nothing there.
    typical = g["typical_ndvi"].median()
    usable = bool(pd.notna(typical) and typical >= sc["min_typical_ndvi"])
    res = [classify(b, m, s, usable, sc) for b, m, s in zip(g["buildings"], g["bare_m2"], g["seen_share"])]
    g["built_check"], g["built_reason"] = [r[0] for r in res], [r[1] for r in res]
    unseen = (g["seen_share"] < sc["min_seen_share"]) | (not usable)
    g["bare_m2"] = g["bare_m2"].mask(unseen).round().astype("Int64")
    g["building_m2"] = g["building_m2"].round().astype("int64")
    g["images_from"], g["images_to"] = images
    g["prop_id"] = g["prop_id"].astype(str)
    g["score"] = g["score"].round(cfg["output"]["csv_decimals"])
    c = g.geometry.representative_point().to_crs(4326)  # a point surely inside the parcel
    g["maps_url"] = [export_csv._maps_url(y, x) for x, y in zip(c.x, c.y)]
    return pd.DataFrame(g[COLUMNS]), usable


def _open_water(cfg: dict, root: Path) -> gpd.GeoDataFrame | None:
    """Mapped ponds and lakes from the wetlands layer the pipeline already has, if any."""
    spec = cfg["raw"]["wetlands"]
    if not io.discover(io.resolve_path(root, spec["dir"]), spec["glob"]):
        return None
    field = cfg["enrich"]["wetlands"]["type_field"]
    w = io.load_vector("wetlands", spec, root, columns=[field])
    return w[w[field].isin(cfg["built_check"]["satellite"]["water_types"])]


def run_check(cfg: dict, root: Path, layers: Path) -> tuple[Path, pd.DataFrame, dict]:
    """Read the layers fetch.fetch_built_layers saved in `layers`, write built_check.csv."""
    meta = json.loads((layers / "meta.json").read_text(encoding="utf-8"))
    scored = io.read_geoparquet(io.resolve_path(root, cfg["interim"]["scored"]))
    buildings = gpd.read_parquet(layers / "buildings.parquet")
    water = _open_water(cfg, root)
    dates = [d for t in meta["tiles"].values() for d in t["dates"]]
    images = (min(dates), max(dates)) if dates else ("", "")
    table, usable = build_table(scored, buildings, [layers / f"{t}.tif" for t in meta["tiles"]],
                                water, images, cfg)
    meta |= {"satellite_usable": usable, "ponds_masked": water is not None, "images": images}
    path = io.resolve_path(root, cfg["built_check"]["out"])
    path.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(path, index=False, lineterminator="\n")
    return path, table, meta


def format_report(table: pd.DataFrame, meta: dict, cfg: dict) -> list[str]:
    def counts(t):
        c = t["built_check"].value_counts()
        return ", ".join(f"{k} {int(c.get(k, 0))}" for k in (LOOKS_BUILT, NO_SIGN, NOT_CHECKED))
    top_n = cfg["ranking"]["top_n"]
    lines = [
        f"building outlines: Overture {meta['overture_release']}; "
        f"satellite images: {meta['images'][0] or 'none'} to {meta['images'][1] or 'none'}",
        f"  all scored parcels:  {counts(table)}",
        f"  top {top_n}:              {counts(table[table['rank'] <= top_n])}",
        "  looks_built means check a photo first. no_sign can still miss one small new home.",
    ]
    if not meta["satellite_usable"]:
        lines.append("  WARNING: satellite test not used. Most land here never turns green, or no clear images were found.")
    if not meta["ponds_masked"]:
        lines.append("  WARNING: no wetlands layer on disk, so ponds may be flagged by mistake.")
    return lines


def add_to_view(top50: pd.DataFrame, path: Path) -> pd.DataFrame:
    """Dashboard only: `built_check` joined onto the top-50 table when the check has been run.
    Matches on rank AND prop_id, so a check older than the latest run shows blank, not wrong."""
    if not path.exists():
        return top50
    keys = ["rank", "prop_id"]
    checks = pd.read_csv(path, dtype={"prop_id": str}, usecols=[*keys, "built_check"])
    out = top50.merge(checks, on=keys, how="left", validate="one_to_one")
    out["built_check"] = out["built_check"].fillna("")
    return out
