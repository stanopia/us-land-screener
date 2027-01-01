"""fetch: programmatic acquisition of every raw source for a county. (network)

`run_fetch` downloads each source for a 5-digit county FIPS into data/raw/<fips>/,
clipped to the parcels' bounding box + buffer, and writes a manifest. The manifest
records a top-level `acquired_at` plus, per ok source, an `acquired_at` stamp taken
from the newest file mtime under that source's dir (used by the freshness check).
It is the backbone that turns the screener into an any-(TX)-county tool.

Sources (all free/keyless): parcels = TxGIO StratMap per-county zip in TX, a statewide
ArcGIS layer filtered to the county where a state publishes one (D41), else a
user-supplied file already on disk (D38, never downloaded); NFHL = ArcGIS
REST (bbox envelope, OBJECTID/offset paging that halves on HTTP 500); roads = TxDOT
ArcGIS in TX, else national Census TIGER/Line per-county zip (D36, chosen by
roads.source); DEM = USGS 3DEP 1x1-degree tiles (shared cache, hard-linked per
county); TIGER places/tracts = per-state shapefiles clipped to the bbox. ACS is pre-warmed
via acs.get_growth. Network lives only here and in acs.py; tests use a fake
requests.get and never open a socket.
"""

from __future__ import annotations

import io as stdio
import json
import math
import os
import re
import shutil
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit

import geopandas as gpd
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pyogrio
import rasterio
import requests
from rasterio.windows import from_bounds
from shapely.geometry import box

from . import acs, built_check, io, parcel_normalize, parcel_source
from . import roads as roads_mod
from .config import resolve_working_crs

M_PER_MILE = 1609.344


class FetchError(Exception):
    """A download the run can't continue without has failed. The message is plain
    language and complete, so the CLI and dashboard show it as it is."""


def plain_error(e: BaseException) -> str:
    """One plain sentence for a failure: which site, and what it did. Anything that isn't
    a network failure keeps its own message."""
    if not isinstance(e, requests.RequestException):
        return str(e) or type(e).__name__
    req = e.request if e.request is not None else getattr(e.response, "request", None)
    url = getattr(req, "url", None) or getattr(e.response, "url", None)
    host = urlsplit(url).hostname if isinstance(url, str) else None
    site = host or "the download site"
    if isinstance(e, requests.HTTPError) and e.response is not None:
        return f"{site} answered with error {e.response.status_code}"
    if isinstance(e, requests.Timeout):
        return f"{site} took too long to answer"
    if isinstance(e, requests.exceptions.ProxyError):
        return f"a proxy or firewall blocked the connection to {site}"
    if isinstance(e, requests.ConnectionError):
        return f"could not connect to {site}"
    return f"the download from {site} failed ({type(e).__name__})"


def check_fetched(cfg: dict, root: Path, fips: str, stats: dict) -> list[str]:
    """After a fetch: raise FetchError if a source the run needs is not on disk, else return
    a warning line per failed download (an optional layer, or a refresh that kept the old file)."""
    labels = cfg.get("source_labels") or {}

    def name(s: dict) -> str:
        return f"{labels[s['name']]} ({s['name']})" if s["name"] in labels else s["name"]

    failed = [s for s in stats.get("sources", []) if s["status"] == "FAILED"]
    if not failed:
        return []
    absent = set(missing_sources(cfg, root))
    needed = [s for s in failed if s["name"] in absent and not cfg["raw"][s["name"]].get("optional")]
    if needed:
        raise FetchError("\n".join([
            f"Could not get all the data for {stats.get('county_name') or fips}, so nothing was scored.",
            *(f"  {name(s)}: {s['detail']}" for s in needed),
            "If a site was down or your connection dropped, run the same command again. "
            "Downloads that finished are kept."]))
    return [
        f"warning: {name(s)} was not downloaded ({s['detail']}); "
        + ("parcels score half points on it and are flagged" if s["name"] in absent
           else "using the copy already on this computer")
        for s in failed if s["name"] in cfg["raw"]]


# --- low-level helpers ------------------------------------------------------


def _session(cfg: dict) -> requests.Session:
    """A session with browser-like headers (TxGIO's CloudFront WAF 403s otherwise)."""
    s = requests.Session()
    s.headers.update(
        {
            "User-Agent": cfg["fetch"]["user_agent"],
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "same-origin",
            "Upgrade-Insecure-Requests": "1",
        }
    )
    return s


def _download(sess: requests.Session, url: str, dest: Path, timeout: int, force: bool) -> int:
    """Stream a URL to dest (skip if present unless force). Return bytes written."""
    if dest.exists() and not force and dest.stat().st_size > 0:
        return dest.stat().st_size
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with sess.get(url, timeout=timeout, stream=True) as r:
        r.raise_for_status()
        with open(tmp, "wb") as fh:
            for chunk in r.iter_content(chunk_size=1 << 20):
                fh.write(chunk)
    tmp.replace(dest)
    return dest.stat().st_size


def _unzip(zip_path: Path, dest_dir: Path) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(dest_dir)


def _get_retry(sess, url, params, timeout, retries: int = 0, wait: float = 0):
    """sess.get with retries on a dropped connection / 502-504. A 500 is returned
    as-is (arcgis_fetch halves the page on it). retries=0 is a single attempt, so
    existing callers and tests behave exactly as before."""
    last = None
    for attempt in range(retries + 1):
        try:
            r = sess.get(url, params=params, timeout=timeout)
        except (requests.ConnectionError, requests.Timeout) as e:
            last = e
            if attempt < retries:
                time.sleep(wait)
                continue
            raise
        if r.status_code in (502, 503, 504) and attempt < retries:
            time.sleep(wait)
            continue
        return r
    raise last  # pragma: no cover - loop always returns or raises above


def tiles(bbox_wgs, tile_deg: float) -> list[tuple[float, float, float, float]]:
    """Split a WGS84 bbox into <= tile_deg squares (row-major, deterministic). Some
    layers (NWI) hang/drop on a whole-county page, so fetch tile-by-tile and dedupe;
    an envelope query returns boundary features on both sides, hence the later dedupe."""
    xmin, ymin, xmax, ymax = bbox_wgs
    out: list[tuple[float, float, float, float]] = []
    y = ymin
    while y < ymax:
        y2 = min(y + tile_deg, ymax)
        x = xmin
        while x < xmax:
            x2 = min(x + tile_deg, xmax)
            out.append((x, y, x2, y2))
            x = x2
        y = y2
    return out


def arcgis_fetch(
    sess: requests.Session, url: str, bbox_wgs, out_fields: list[str], chunk: int, timeout: int,
    retries: int = 0, retry_wait: float = 0,
) -> gpd.GeoDataFrame:
    """Fetch all features intersecting bbox_wgs from an ArcGIS REST layer as a
    GeoDataFrame (EPSG:4326), paging by resultOffset and halving the page size on
    HTTP 500 (large-geometry transfer limit). Raises if a single record 500s.
    """
    xmin, ymin, xmax, ymax = bbox_wgs
    base = {
        "geometry": f"{xmin},{ymin},{xmax},{ymax}",
        "geometryType": "esriGeometryEnvelope",
        "inSR": "4326",
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": ",".join(out_fields),
        "outSR": "4326",
        "returnGeometry": "true",
        "f": "geojson",
    }
    feats: list[dict] = []
    offset, cur = 0, chunk
    while True:
        params = dict(base, resultOffset=offset, resultRecordCount=cur)
        r = _get_retry(sess, url, params, timeout, retries, retry_wait)
        if r.status_code == 500 and cur > 1:
            cur = max(1, cur // 2)  # transfer limit hit — smaller page, same offset
            continue
        r.raise_for_status()
        gj = r.json()
        err = gj.get("error")
        if err:  # ArcGIS reports failures as HTTP 200 + an error body: never read it as "no features"
            if err.get("code", 0) >= 500 and cur > 1:
                cur = max(1, cur // 2)
                continue
            raise RuntimeError(f"ArcGIS query failed ({err.get('code')}): {err.get('message')} "
                               f"{err.get('details') or ''} [{url}]")
        page = gj.get("features", [])
        feats.extend(page)
        exceeded = gj.get("exceededTransferLimit") or gj.get("properties", {}).get(
            "exceededTransferLimit"
        )
        if not page or (len(page) < cur and not exceeded):
            break
        offset += len(page)
    if not feats:
        return gpd.GeoDataFrame({f: [] for f in out_fields}, geometry=[], crs="EPSG:4326")
    gdf = gpd.GeoDataFrame.from_features(feats, crs="EPSG:4326")
    keep = [c for c in out_fields if c in gdf.columns] + ["geometry"]
    return gdf[keep]


def arcgis_fetch_tiled(
    sess, url, bbox_wgs, out_fields, chunk, timeout, tile_deg, id_field,
    retries: int = 0, retry_wait: float = 0,
) -> gpd.GeoDataFrame:
    """arcgis_fetch per tile, concatenated and deduped on id_field (a feature on a
    tile boundary comes back from both adjoining tiles)."""
    parts = []
    for tb in tiles(bbox_wgs, tile_deg):
        g = arcgis_fetch(sess, url, tb, out_fields, chunk, timeout, retries, retry_wait)
        if len(g):
            parts.append(g)
    if not parts:
        return gpd.GeoDataFrame({f: [] for f in out_fields}, geometry=[], crs="EPSG:4326")
    gdf = pd.concat(parts, ignore_index=True)
    if id_field in gdf.columns:
        gdf = gdf.drop_duplicates(subset=id_field).sort_values(id_field, kind="stable")
    return gpd.GeoDataFrame(gdf, geometry="geometry", crs="EPSG:4326").reset_index(drop=True)


def arcgis_fetch_where(
    sess, url: str, where: str, out_fields: list[str], id_field: str, chunk: int, timeout: int,
    retries: int = 0, retry_wait: float = 0,
) -> gpd.GeoDataFrame:
    """Fetch every feature matching `where` from an ArcGIS REST layer (EPSG:4326).

    Pages by `id_field` (id > last seen) rather than by offset, so a long download can't
    skip or repeat rows. ArcGIS reports failures as HTTP 200 with an `error` body; that
    raises here, and the total is checked against the server's own count, so a partial
    download can never pass for a whole county."""
    def ask(params):
        r = _get_retry(sess, url, params, timeout, retries, retry_wait)
        if r.status_code == 500:
            return None
        r.raise_for_status()
        body = r.json()
        if "error" in body:
            err = body["error"]
            if err.get("code") == 500:
                return None
            raise RuntimeError(f"ArcGIS error {err.get('code')}: {err.get('message')}")
        return body

    counted = ask({"where": where, "returnCountOnly": "true", "f": "json"})
    if counted is None or "count" not in counted:
        raise RuntimeError("ArcGIS layer did not return a feature count")
    expected = int(counted["count"])
    if expected == 0:
        raise RuntimeError(f"no parcels match {where}")

    fields = list(dict.fromkeys([id_field, *out_fields]))
    parts, got, last, cur = [], 0, None, chunk
    while got < expected:
        page_where = where if last is None else f"({where}) AND {id_field} > {last}"
        body = ask({"where": page_where, "outFields": ",".join(fields), "outSR": "4326",
                    "orderByFields": f"{id_field} ASC", "resultRecordCount": cur,
                    "returnGeometry": "true", "f": "geojson"})
        if body is None:                       # transfer limit: same place, smaller page
            if cur == 1:
                raise RuntimeError(f"ArcGIS layer keeps failing after {id_field} {last}")
            cur = max(1, cur // 2)
            continue
        feats = body.get("features", [])
        if not feats:
            break
        page = gpd.GeoDataFrame.from_features(feats, crs="EPSG:4326", columns=["geometry", *fields])
        parts.append(page)
        got += len(page)
        last = int(page[id_field].max())
    if got != expected:
        raise RuntimeError(f"incomplete download: got {got} of {expected} parcels")
    return gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), geometry="geometry", crs="EPSG:4326")


def dem_tiles(minx: float, miny: float, maxx: float, maxy: float) -> list[tuple[int, int]]:
    """1x1-degree 3DEP tiles covering a WGS84 bbox, as (north_lat, west_lon_pos).

    A tile n{N}w{W} covers latitudes [N-1, N] and longitudes [-W, -W+1].
    """
    tiles = []
    for lat in range(math.floor(miny), math.floor(maxy) + 1):
        for lon in range(math.floor(minx), math.floor(maxx) + 1):
            tiles.append((lat + 1, -lon))  # north corner, west corner (positive)
    return tiles


def _county_name(sess: requests.Session, cfg: dict, fips: str, timeout: int) -> str:
    """'<County> County, <ST>' from the Census national county reference file."""
    ref = sess.get(cfg["fetch"]["county_ref_url"], timeout=timeout)
    ref.raise_for_status()
    ref.encoding = ref.encoding or "utf-8"
    st, cofp = fips[:2], fips[2:]
    for line in ref.text.splitlines():
        parts = line.split("|")
        if len(parts) >= 5 and parts[1] == st and parts[2] == cofp:
            return f"{parts[4]}, {parts[0]}"
    return f"County {fips}"


# --- per-source acquisition -------------------------------------------------


def _bbox_from_parcels(cfg: dict, root: Path):
    """Parcels' total bounds + buffer, returned in both working and WGS84 CRS."""
    working = cfg["crs"]["working"]
    parcels = io.load_vector("parcels", cfg["raw"]["parcels"], root, to_crs=working)
    minx, miny, maxx, maxy = parcels.total_bounds
    buf = cfg["clip"]["bbox_buffer_mi"] * M_PER_MILE
    bbox_m = box(minx - buf, miny - buf, maxx + buf, maxy + buf)
    bbox_wgs = gpd.GeoSeries([bbox_m], crs=working).to_crs(cfg["crs"]["wgs84"]).total_bounds
    return tuple(bbox_wgs), len(parcels)


def _fetch_tiger(
    sess, cfg, root, fips, source_key, bbox_wgs, timeout, force, raw_key=None
) -> tuple[int, str]:
    """Download a TIGER zip (per-state via {state}, or per-county via {fips}), clip to
    bbox, keep a few fields, write a shp. `raw_key` is the raw.* dir to write into when
    it differs from the fetch key (e.g. tiger_roads -> raw.roads)."""
    fc = cfg["fetch"][source_key]
    url = fc["url_template"].format(state=fips[:2], fips=fips)
    tmp_zip = io.resolve_path(root, cfg["interim"]["dir"]) / f"_dl_{source_key}.zip"
    _download(sess, url, tmp_zip, timeout, force)
    tmp_dir = tmp_zip.with_suffix("")
    _unzip(tmp_zip, tmp_dir)
    shp = next(tmp_dir.rglob("*.shp"))
    gdf = gpd.read_file(shp)
    xmin, ymin, xmax, ymax = bbox_wgs
    clipped = gdf.cx[xmin:xmax, ymin:ymax]
    keep = [c for c in fc["keep_fields"] if c in clipped.columns] + [clipped.geometry.name]
    out_dir = io.resolve_path(root, cfg["raw"][raw_key or source_key]["dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    out_shp = out_dir / f"{fc['out_name']}.shp"
    clipped[keep].to_file(out_shp)
    tmp_zip.unlink(missing_ok=True)
    shutil.rmtree(tmp_dir, ignore_errors=True)
    return len(clipped), str(out_shp)


def _fetch_roads(sess, cfg, root, fips, bbox_wgs, timeout, force) -> tuple[int, str]:
    """Fetch the road layer for the active road source (D36): TxDOT ArcGIS in TX,
    else the per-county TIGER roads zip. Both write to raw.roads."""
    sp = roads_mod.spec(cfg)
    kind, key = sp["fetch_kind"], sp["fetch_key"]
    if kind == "arcgis":
        return _fetch_arcgis(sess, cfg, root, fips, key, bbox_wgs, timeout)
    if kind == "tiger":
        return _fetch_tiger(sess, cfg, root, fips, key, bbox_wgs, timeout, force, raw_key="roads")
    raise ValueError(f"unknown roads fetch_kind: {kind!r}")


def _fetch_canopy(sess, cfg, root, fips, bbox_wgs, timeout, force) -> tuple[int, str]:
    """Download the NLCD Tree Canopy Cover clip for the bbox via MRLC's WCS."""
    fc = cfg["fetch"]["canopy"]
    out_dir = io.resolve_path(root, cfg["raw"]["canopy"]["dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    out_tif = out_dir / f"{fc['out_name']}.tif"
    if out_tif.exists() and not force and out_tif.stat().st_size > 0:
        return 1, str(out_tif)
    xmin, ymin, xmax, ymax = bbox_wgs
    params = [  # `subset` repeats (Long + Lat), so pass a list of pairs
        ("service", "WCS"), ("version", "2.0.1"), ("request", "GetCoverage"),
        ("coverageId", fc["coverage_id"]),
        ("subset", f"Long({xmin},{xmax})"), ("subset", f"Lat({ymin},{ymax})"),
        ("subsettingCrs", fc["subsetting_crs"]), ("outputCrs", fc["output_crs"]),
        ("format", fc["format"]),
    ]
    r = _get_retry(sess, fc["wcs_url"], params, timeout,
                   cfg["fetch"].get("retries", 0), cfg["fetch"].get("retry_wait_s", 0))
    r.raise_for_status()
    ctype = r.headers.get("Content-Type", "")
    if "image/tiff" not in ctype:  # GeoServer returns an XML ServiceException on error
        raise RuntimeError(f"canopy WCS returned '{ctype or 'no content-type'}': {r.text[:300]}")
    tmp = out_tif.with_suffix(".tif.part")
    tmp.write_bytes(r.content)
    tmp.replace(out_tif)
    return 1, str(out_tif)


def _sda_query(sess, url, sql, fmt, timeout, retries: int = 0, wait: float = 0) -> list[list]:
    """POST a query to USDA Soil Data Access; return the Table rows ([] if none).
    SDA returns {} for zero rows and an XML ServiceExceptionReport (not JSON) on
    error — the latter is raised."""
    payload = {"query": sql, "format": fmt}
    last = None
    r = None
    for attempt in range(retries + 1):
        try:
            r = sess.post(url, json=payload, headers={"Accept": "application/json"}, timeout=timeout)
        except (requests.ConnectionError, requests.Timeout) as e:
            last = e
            if attempt < retries:
                time.sleep(wait)
                continue
            raise
        if r.status_code in (502, 503, 504) and attempt < retries:
            time.sleep(wait)
            continue
        break
    if r is None:
        raise last  # pragma: no cover
    if r.status_code >= 400 or r.text.lstrip()[:1] == "<":
        raise RuntimeError(f"SDA query failed ({r.status_code}): {r.text[:300]}")
    data = r.json()
    rows = data.get("Table", []) if isinstance(data, dict) else []
    if rows and "COLUMNNAME" in fmt.upper():
        rows = rows[1:]  # JSON+COLUMNNAME returns the column names as the first row
    return rows


def _tile_wkt(xmin, ymin, xmax, ymax) -> str:
    return f"POLYGON(({xmin} {ymin},{xmax} {ymin},{xmax} {ymax},{xmin} {ymax},{xmin} {ymin}))"


def _fetch_soils(sess, cfg, root, fips, bbox_wgs, timeout, force) -> tuple[int, str]:
    """SSURGO via Soil Data Access: map-unit polygons (per tile, deduped), the
    septic + dwelling interpretation ratings (one bbox query -> mu_ratings.csv), and
    the soil-survey vintages (survey_areas.json)."""
    from shapely import from_wkt

    fc = cfg["fetch"]["soils"]
    fmt = fc["format"]
    retries = cfg["fetch"].get("retries", 0)
    wait = cfg["fetch"].get("retry_wait_s", 0)
    out_dir = io.resolve_path(root, cfg["raw"]["soils"]["dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    out_shp = out_dir / f"{fc['out_name']}.shp"

    # 1. map-unit polygons, per tile (a whole-bbox spatial query is large/slow)
    frames = []
    for (xmin, ymin, xmax, ymax) in tiles(bbox_wgs, fc["tile_deg"]):
        sql = ("SELECT mupolygonkey, mukey, mupolygongeo.STAsText() AS wkt FROM mupolygon "
               "WHERE mupolygongeo.STIntersects("
               f"geometry::STGeomFromText('{_tile_wkt(xmin, ymin, xmax, ymax)}', 4326)) = 1")
        rows = _sda_query(sess, fc["post_url"], sql, fmt, timeout, retries, wait)
        if rows:
            df = pd.DataFrame(rows, columns=["POLYKEY", "MUKEY", "wkt"])
            df["geometry"] = from_wkt(df["wkt"])
            frames.append(gpd.GeoDataFrame(df.drop(columns="wkt"), geometry="geometry", crs="EPSG:4326"))
    if frames:
        mupoly = pd.concat(frames, ignore_index=True).drop_duplicates("POLYKEY").sort_values("POLYKEY")
        mupoly = gpd.GeoDataFrame(mupoly, geometry="geometry", crs="EPSG:4326").reset_index(drop=True)
        mupoly[["POLYKEY", "MUKEY", "geometry"]].to_file(out_shp)
        n = len(mupoly)
    else:
        empty = gpd.GeoDataFrame({"POLYKEY": [], "MUKEY": []},
                                 geometry=gpd.GeoSeries([], crs="EPSG:4326"))
        pyogrio.write_dataframe(empty, out_shp, geometry_type=fc["geometry_type"])
        n = 0

    # 2. ratings over the whole bbox (one spatial subquery) -> raw component rows
    bbwkt = _tile_wkt(*bbox_wgs)
    rule_in = ",".join("'" + r.replace("'", "''") + "'" for r in fc["rules"].values())
    subq = ("SELECT DISTINCT mukey FROM mupolygon WHERE mupolygongeo.STIntersects("
            f"geometry::STGeomFromText('{bbwkt}', 4326)) = 1")
    rating_sql = (
        "SELECT c.mukey, c.cokey, c.compname, c.comppct_r, c.majcompflag, "
        "ci.mrulename, ci.interphr, ci.interphrc "
        "FROM component c JOIN cointerp ci ON ci.cokey = c.cokey "
        f"WHERE ci.ruledepth = 0 AND ci.mrulename IN ({rule_in}) AND c.mukey IN ({subq})"
    )
    rrows = _sda_query(sess, fc["post_url"], rating_sql, fmt, timeout, retries, wait)
    cols = ["mukey", "cokey", "compname", "comppct_r", "majcompflag", "mrulename", "interphr", "interphrc"]
    pd.DataFrame(rrows, columns=cols).to_csv(out_dir / fc["out_ratings"], index=False,
                                             lineterminator="\n")

    # 3. soil-survey areas + vintage (saverest)
    survey_sql = (
        "SELECT DISTINCT sac.areasymbol, sac.areaname, sac.saverest FROM sacatalog sac "
        "JOIN legend l ON l.areasymbol = sac.areasymbol JOIN mapunit mu ON mu.lkey = l.lkey "
        f"WHERE mu.mukey IN ({subq})"
    )
    srows = _sda_query(sess, fc["post_url"], survey_sql, fmt, timeout, retries, wait)
    survey = [{"areasymbol": r[0], "areaname": r[1], "saverest": r[2]} for r in srows]
    (out_dir / fc["out_survey"]).write_text(json.dumps(survey, indent=2), encoding="utf-8")

    return n, str(out_shp)


def _fetch_arcgis(sess, cfg, root, fips, source_key, bbox_wgs, timeout) -> tuple[int, str]:
    """Fetch an ArcGIS REST layer to a shapefile in the source's raw dir. Uses the
    tiled path when the source configures `tile_deg`, and applies `field_rename`
    (a joined layer's prefixed names collide when truncated to shapefile 10-char)."""
    fc = cfg["fetch"][source_key]
    chunk = cfg["fetch"]["arcgis_chunk"]
    retries = cfg["fetch"].get("retries", 0)
    wait = cfg["fetch"].get("retry_wait_s", 0)
    if fc.get("tile_deg"):
        gdf = arcgis_fetch_tiled(
            sess, fc["query_url"], bbox_wgs, fc["out_fields"], chunk, timeout,
            fc["tile_deg"], fc["id_field"], retries, wait,
        )
    else:
        gdf = arcgis_fetch(sess, fc["query_url"], bbox_wgs, fc["out_fields"], chunk, timeout, retries, wait)
    rename = fc.get("field_rename", {})
    if rename:
        gdf = gdf.rename(columns=rename)
    out_dir = io.resolve_path(root, cfg["raw"][source_key]["dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    out_shp = out_dir / f"{fc['out_name']}.shp"
    if len(gdf) == 0:
        # A zero-feature GeoDataFrame has no inferable geometry type, so gdf.to_file
        # raises. Write a valid empty layer with the configured type (e.g. a dry
        # county with no SFHA polygons) so downstream stages see "no features".
        cols = [rename.get(c, c) for c in fc["out_fields"]]
        empty = gpd.GeoDataFrame(
            {c: [] for c in cols},
            geometry=gpd.GeoSeries([], crs="EPSG:4326"),
        )
        pyogrio.write_dataframe(empty, out_shp, geometry_type=fc["geometry_type"])
    else:
        gdf.to_file(out_shp)
    return len(gdf), str(out_shp)


def _fetch_dem(sess, cfg, root, fips, bbox_wgs, timeout, force) -> tuple[int, str]:
    """Download the 3DEP tiles covering the bbox into a shared cache, hard-linked
    into the county's dem dir."""
    fc = cfg["fetch"]["dem"]
    cache = io.resolve_path(root, fc["cache_dir"])
    cache.mkdir(parents=True, exist_ok=True)
    out_dir = io.resolve_path(root, cfg["raw"]["dem"]["dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    tiles = dem_tiles(*bbox_wgs)
    for n, w in tiles:
        name = f"USGS_13_n{n:02d}w{w:03d}.tif"
        cached = cache / name
        if not (cached.exists() and cached.stat().st_size > 0):
            _download(sess, fc["url_template"].format(n=n, w=w), cached, timeout, force)
        link = out_dir / name
        if not link.exists():
            try:
                os.link(cached, link)  # hard link — no extra disk
            except OSError:
                shutil.copy2(cached, link)
    return len(tiles), str(out_dir)


def _user_parcels(cfg, root, sp) -> tuple[int, str]:
    """BYO parcel source (D38): the file is already on disk — locate it, don't download.
    The bbox for every other source then comes from it (via _bbox_from_parcels)."""
    d = io.resolve_path(root, cfg["raw"]["parcels"]["dir"])
    cands = io.discover(d, cfg["raw"]["parcels"].get("glob", "*"))
    if not cands:
        raise RuntimeError(
            f"{sp['label']}: no parcel file under {d}; drop a .gdb/.shp/.gpkg/.geojson there "
            f"and map its columns in field_map.{sp['field_map']} (see `parcels profile`)")
    ref, _ = io.select_vector("parcels", cands, cfg["raw"]["parcels"].get("layer"))
    info = io.inspect_vector("parcels", ref)
    n = info.features if info.features >= 0 else 0
    return n, f"user-supplied {ref.path.name} [{ref.layer}] {n} features crs={info.crs}"


def _fetch_state_parcels(sess, cfg, root, fips, fc, timeout, force) -> tuple[int, str]:
    """One county out of a statewide ArcGIS parcel layer (D41): download, normalize per
    `fetch.<key>.normalize`, write a GeoPackage. The normalize audit is the detail text."""
    out_dir = io.resolve_path(root, cfg["raw"]["parcels"]["dir"])
    out = out_dir / f"{fc['out_name']}_{fips}.gpkg"
    if out.exists() and not force:
        return pyogrio.read_info(out)["features"], f"already downloaded: {out.name}"
    name = ""
    if "{county_name}" in fc["where"]:    # a layer keyed by plain county name
        name = _county_name(sess, cfg, fips, timeout).split(" County, ")[0].replace("'", "''")
    where = fc["where"].format(county=fips[2:], fips=fips, county_name=name)
    gdf = arcgis_fetch_where(
        sess, fc["query_url"], where, fc["out_fields"], fc["id_field"], fc["page_size"], timeout,
        cfg["fetch"].get("retries", 0), cfg["fetch"].get("retry_wait_s", 0))
    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty]
    gdf, audit = parcel_normalize.normalize(gdf, fc.get("normalize"))
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / f"_part_{out.stem}.tmp"
    tmp.unlink(missing_ok=True)
    pyogrio.write_dataframe(gdf, tmp, driver="GPKG", layer=out.stem)
    tmp.replace(out)
    return len(gdf), f"{out.name}: {json.dumps(audit)}"


def _fetch_parcels(sess, cfg, root, fips, timeout, force) -> tuple[int, str]:
    sp = parcel_source.spec(cfg)
    if not sp.get("fetch"):            # BYO: nothing to download (D38)
        return _user_parcels(cfg, root, sp)
    fc = cfg["fetch"][sp["fetch"]]
    if fc.get("kind") == "arcgis_state":
        return _fetch_state_parcels(sess, cfg, root, fips, fc, timeout, force)
    url = fc["url_template"].format(collection_id=fc["collection_id"], fips=fips)
    out_dir = io.resolve_path(root, cfg["raw"]["parcels"]["dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = io.resolve_path(root, cfg["interim"]["dir"]) / f"parcels_{fips}.zip"
    try:
        _download(sess, url, zip_path, timeout, force)
    except requests.HTTPError as e:
        raise RuntimeError(
            f"{plain_error(e)}. If it stays that way, get a parcel file from the county appraisal "
            f"district, set parcels.source: file and put it in {out_dir} (see field_map.file)"
        ) from e
    extract = zip_path.with_suffix("")
    shutil.rmtree(extract, ignore_errors=True)
    _unzip(zip_path, extract)
    # discover is non-recursive, so flatten the dataset into out_dir
    gdbs = list(extract.rglob("*.gdb"))
    shps = list(extract.rglob("*.shp"))
    if gdbs:
        for g in gdbs:
            dest = out_dir / g.name
            shutil.rmtree(dest, ignore_errors=True)
            shutil.move(str(g), str(dest))
    elif shps:
        for s in shps:
            for sib in s.parent.glob(s.stem + ".*"):
                shutil.move(str(sib), str(out_dir / sib.name))
    else:
        raise RuntimeError(f"parcels zip for {fips} contained no .shp or .gdb")
    shutil.rmtree(extract, ignore_errors=True)
    zip_path.unlink(missing_ok=True)
    return len(gdbs) or len(shps), str(out_dir)


def fetch_county_roll(cfg: dict, root: Path, fips: str, force: bool = False) -> Path:
    """Download the county's own roll for `check-roll` (D42). Kept zipped: it holds
    owner PII, and roll_check reads only the configured columns from inside it."""
    cr = cfg["county_rolls"]
    url = cr["counties"][fips]["url"]
    dest = io.resolve_path(root, cr["dir"]) / url.rsplit("/", 1)[-1]
    _download(_session(cfg), url, dest, cfg["fetch"]["timeout_s"], force)
    return dest


# --- already-built check layers (D45) ----------------------------------------


class _RangeFile(stdio.RawIOBase):
    """A remote file read in pieces (HTTP Range), so parquet reads only what it needs."""

    def __init__(self, sess, url: str, size: int, timeout: int):
        self.sess, self.url, self.size, self.timeout, self.pos = sess, url, size, timeout, 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = offset + {0: 0, 1: self.pos, 2: self.size}[whence]
        return self.pos

    def read(self, n=-1):
        n = self.size - self.pos if n is None or n < 0 else min(n, self.size - self.pos)
        if n <= 0:
            return b""
        r = self.sess.get(self.url, timeout=self.timeout,
                          headers={"Range": f"bytes={self.pos}-{self.pos + n - 1}"})
        r.raise_for_status()
        if len(r.content) != n:
            raise ValueError(f"{self.url}: asked for {n} bytes, got {len(r.content)}")
        self.pos += n
        return r.content

    def readinto(self, b):
        data = self.read(len(b))
        b[:len(data)] = data
        return len(data)


def _s3_list(sess, bucket_url: str, prefix: str, timeout: int, folders: bool) -> list:
    """Public-bucket listing: folder names, or (key, size) pairs. Follows every page."""
    params, out = {"list-type": 2, "prefix": prefix}, []
    if folders:
        params["delimiter"] = "/"
    while True:
        r = _get_retry(sess, bucket_url, params, timeout, 3, 1)
        r.raise_for_status()
        if folders:
            out += re.findall(r"<CommonPrefixes><Prefix>([^<]+)</Prefix>", r.text)
        else:
            out += [(k, int(s)) for k, s in
                    re.findall(r"<Key>([^<]+)</Key>.*?<Size>(\d+)</Size>", r.text, re.S)]
        nxt = re.search(r"<NextContinuationToken>([^<]+)<", r.text)
        if not nxt:
            return out
        params["continuation-token"] = nxt.group(1)


def _box_stats(meta) -> list[tuple]:
    """(west, south, east, north) of each row group, from the parquet footer."""
    ix = {meta.schema.column(i).path: i for i in range(meta.num_columns)}
    out = []
    for g in range(meta.num_row_groups):
        st = {k: meta.row_group(g).column(ix[f"bbox.{k}"]).statistics for k in ("xmin", "ymin", "xmax", "ymax")}
        out.append((st["xmin"].min, st["ymin"].min, st["xmax"].max, st["ymax"].max))
    return out


def _overlaps(a, b) -> bool:
    return a[0] <= b[2] and a[2] >= b[0] and a[1] <= b[3] and a[3] >= b[1]


def _fetch_buildings(sess, cfg, root, bbox_wgs, timeout) -> tuple[gpd.GeoDataFrame, str]:
    """(building outlines touching the bbox, release name) from the newest Overture release.
    The first run reads every file's footer (about 0.5 GB) and caches which area each covers."""
    bc, workers = cfg["built_check"]["buildings"], cfg["built_check"]["workers"]
    releases = _s3_list(sess, bc["bucket_url"], "release/", timeout, folders=True)
    if not releases:
        raise ValueError("no Overture release found")
    release = max(releases).split("/")[1]

    def footer(f):
        return pq.ParquetFile(pa.PythonFile(_RangeFile(sess, f"{bc['bucket_url']}/{f[0]}", f[1], timeout), mode="r"))

    index_path = io.resolve_path(root, bc["index_cache"]) / f"{release}.json"
    if index_path.exists():
        index = json.loads(index_path.read_text(encoding="utf-8"))
    else:
        files = [f for f in _s3_list(sess, bc["bucket_url"], f"release/{release}/{bc['theme']}", timeout, folders=False)
                 if f[0].endswith(".parquet")]

        def extent(f):
            b = _box_stats(footer(f).metadata)
            return [*f, [min(x[0] for x in b), min(x[1] for x in b), max(x[2] for x in b), max(x[3] for x in b)]]

        with ThreadPoolExecutor(workers) as pool:
            index = list(pool.map(extent, files))
        index_path.parent.mkdir(parents=True, exist_ok=True)
        index_path.write_text(json.dumps(index), encoding="utf-8")
    parts = []
    for key, size, ext in index:
        if not _overlaps(ext, bbox_wgs):
            continue
        f = footer((key, size))
        groups = [i for i, b in enumerate(_box_stats(f.metadata)) if _overlaps(b, bbox_wgs)]
        if groups:
            parts.append(f.read_row_groups(groups, columns=["id", "geometry"]).to_pandas())
    if not parts:
        return gpd.GeoDataFrame({"id": []}, geometry=[], crs=4326), release
    df = pd.concat(parts, ignore_index=True)
    g = gpd.GeoDataFrame(df[["id"]], geometry=gpd.GeoSeries.from_wkb(df["geometry"]), crs=4326)
    return g[g.intersects(box(*bbox_wgs))].sort_values("id").reset_index(drop=True), release


def _tile_scenes(sess, sc: dict, tile: str, start: date, end: date, workers: int, timeout: int) -> list[dict]:
    """Every image of a tile in the months touched by the period, with its cloud share."""
    base = f"{sc['prefix']}/{int(tile[:2])}/{tile[2]}/{tile[3:]}"
    months = pd.period_range(start, end, freq="M")
    folders = [p for m in months
               for p in _s3_list(sess, sc["bucket_url"], f"{base}/{m.year}/{m.month}/", timeout, folders=True)]

    def info(folder):
        sid = folder.rstrip("/").split("/")[-1]
        r = _get_retry(sess, f"{sc['bucket_url']}/{folder}{sid}.json", None, timeout, 3, 1)
        if r.status_code in (403, 404):  # an image still being processed has no record yet
            return None
        r.raise_for_status()
        p = r.json()["properties"]
        return {"id": sid, "folder": folder, "date": date.fromisoformat(p["datetime"][:10]),
                "cloud": p.get("eo:cloud_cover"), "nodata": p.get("s2:nodata_pixel_percentage")}

    with ThreadPoolExecutor(workers) as pool:
        return [s for s in pool.map(info, folders) if s]


def _read_band(url: str, bounds) -> tuple:
    """(pixels, transform, crs) of one remote band, clipped to `bounds` (WGS84)."""
    env = {"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "GDAL_HTTP_MAX_RETRY": "3", "GDAL_HTTP_RETRY_DELAY": "1"}
    with rasterio.Env(**env), rasterio.open(f"/vsicurl/{url}") as r:
        x0, y0, x1, y1 = io.bounds_to_crs(bounds, 4326, r.crs)
        b, res = r.bounds, r.res[0]
        x0, x1 = (max(b.left, x0) // res * res, -(-min(b.right, x1) // res) * res)
        y0, y1 = (max(b.bottom, y0) // res * res, -(-min(b.top, y1) // res) * res)
        if x0 >= x1 or y0 >= y1:
            return None, None, None
        win = from_bounds(x0, y0, x1, y1, r.transform)
        return r.read(1, window=win), r.window_transform(win), r.crs


def _fetch_tile(sess, cfg, tile: str, bbox_wgs, end: date, dest: Path, timeout: int) -> dict:
    """Summarize a year of clear images of one tile into a 3-band GeoTIFF."""
    sc, workers = cfg["built_check"]["satellite"], cfg["built_check"]["workers"]
    start = (pd.Timestamp(end) - pd.DateOffset(months=sc["months"])).date()
    scenes = _tile_scenes(sess, sc, tile, start, end, workers, timeout)
    chosen = built_check.pick_scenes(scenes, start, end, sc["images"], sc["max_cloud_pct"])
    comp = tr = crs = None
    used = []
    with ThreadPoolExecutor(len(sc["bands"])) as pool:
        for s in chosen:
            urls = [f"{sc['bucket_url']}/{s['folder']}{sc['bands'][k]}.tif" for k in ("red", "green", "nir")]
            got = list(pool.map(lambda u: _read_band(u, bbox_wgs), urls))
            if got[0][0] is None:
                break  # the tile does not reach this county's parcels
            comp = comp or built_check.Composite(got[0][0].shape)
            comp.add(*(g[0] for g in got))
            tr, crs = got[0][1], got[0][2]
            used.append(s["date"].isoformat())
    if comp is None:
        return {}
    with rasterio.open(dest, "w", driver="GTiff", count=3, dtype="float32", compress="deflate", crs=crs,
                       transform=tr, height=comp.looks.shape[0], width=comp.looks.shape[1]) as w:
        for i, a in enumerate((comp.greenest, comp.wet, comp.looks), 1):
            w.write(a.astype("float32"), i)
    return {"dates": used}


def fetch_built_layers(cfg: dict, root: Path, parcels: gpd.GeoDataFrame, end: date, force: bool = False) -> Path:
    """Download the two layers `check-built` needs (D45) and return their folder. Kept until
    `force`. Sends only the county's extent, never a parcel ID or owner detail."""
    out = io.resolve_path(root, cfg["built_check"]["dir"])
    meta_path = out / "meta.json"
    if meta_path.exists() and not force:
        return out
    out.mkdir(parents=True, exist_ok=True)
    meta_path.unlink(missing_ok=True)  # written last: an interrupted download is never reused
    sess, timeout = _session(cfg), cfg["fetch"]["timeout_s"]
    bbox_wgs = tuple(parcels.to_crs(4326).total_bounds)
    buildings, release = _fetch_buildings(sess, cfg, root, bbox_wgs, timeout)
    buildings.to_parquet(out / "buildings.parquet")
    tiles = {t: _fetch_tile(sess, cfg, t, bbox_wgs, end, out / f"{t}.tif", timeout)
             for t in built_check.tiles_for(parcels)}
    meta = {"overture_release": release, "buildings": len(buildings), "fetched": end.isoformat(),
            "tiles": {t: m for t, m in tiles.items() if m}}
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return out


# --- orchestration ----------------------------------------------------------


def missing_sources(cfg: dict, root: Path) -> list[str]:
    """Configured raw.* sources whose dir is absent or empty (in config order)."""
    out = []
    for name, spec in cfg["raw"].items():
        d = io.resolve_path(root, spec["dir"])
        if not (d.is_dir() and any(d.iterdir())):
            out.append(name)
    return out


# Non-parcels sources, each a callable(bbox_wgs) -> (count, detail). Keyed by the
# raw.* name so `run_fetch(only=[...])` can fetch an arbitrary subset.
def _source_steps(sess, cfg, root, fips, timeout, force) -> dict:
    return {
        "nfhl": lambda b: _fetch_arcgis(sess, cfg, root, fips, "nfhl", b, timeout),
        "roads": lambda b: _fetch_roads(sess, cfg, root, fips, b, timeout, force),
        "dem": lambda b: _fetch_dem(sess, cfg, root, fips, b, timeout, force),
        "tiger_places": lambda b: _fetch_tiger(sess, cfg, root, fips, "tiger_places", b, timeout, force),
        "tiger_tracts": lambda b: _fetch_tiger(sess, cfg, root, fips, "tiger_tracts", b, timeout, force),
        "wetlands": lambda b: _fetch_arcgis(sess, cfg, root, fips, "wetlands", b, timeout),
        "canopy": lambda b: _fetch_canopy(sess, cfg, root, fips, b, timeout, force),
        "soils": lambda b: _fetch_soils(sess, cfg, root, fips, b, timeout, force),
        "acs": lambda b: (len(acs.get_growth(cfg, root)[0]), "pre-warmed cache"),
    }


_FULL_ORDER = ("nfhl", "roads", "dem", "tiger_places", "tiger_tracts",
               "wetlands", "canopy", "soils", "acs")


def run_fetch(
    cfg: dict, root: Path, fips: str, force: bool = False, only: list[str] | None = None
) -> dict:
    """Acquire raw sources for a county and write/merge the manifest.

    Full run (`only=None`): parcels first (they define the bbox), then every other
    source. Subset run (`only=[...]`): parcels must already exist; compute the bbox
    from them, fetch just the named sources, and MERGE those entries into any
    existing manifest (so `run` can top up missing env layers on a manual county)."""
    timeout = cfg["fetch"]["timeout_s"]
    sess = _session(cfg)
    sources: list[dict] = []
    steps = _source_steps(sess, cfg, root, fips, timeout, force)

    def step(name, fn):
        try:
            count, detail = fn()
            entry = {"name": name, "status": "ok", "count": count, "detail": detail}
            # stamp per-source download recency from the newest file mtime (not
            # wall-clock — a --force-less skip downloads nothing; acs has no raw dir).
            if name in cfg.get("raw", {}):
                m = io.newest_mtime(io.resolve_path(root, cfg["raw"][name]["dir"]))
                if m is not None:
                    entry["acquired_at"] = datetime.fromtimestamp(m).strftime("%Y-%m-%dT%H:%M:%S")
            sources.append(entry)
        except Exception as e:  # noqa: BLE001 — record and continue so one failure isn't fatal
            sources.append({"name": name, "status": "FAILED", "detail": plain_error(e)[:400]})

    def lookup_name() -> str:
        try:
            return _county_name(sess, cfg, fips, timeout)
        except requests.RequestException:  # only a label: never the reason a run stops
            return cfg.get("project", {}).get("county_name") or f"County {fips}"

    manifest_path = io.resolve_path(root, cfg["interim"]["manifest"])
    existing: dict = {}
    if only is not None and manifest_path.exists():
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            existing = {}

    if only is None:
        # parcels first — they define the county bbox everything else clips to.
        step("parcels", lambda: _fetch_parcels(sess, cfg, root, fips, timeout, force))
        parcels_ok = sources[-1]["status"] == "ok"
        county_name = lookup_name()
        if parcels_ok:
            # A county fetched for the first time had no parcel file when its config was
            # resolved, so its projection was unknown. Fill it in for the rest of this
            # run (TX is pinned and never enters this branch).
            if isinstance(cfg.get("crs", {}).get("working"), str):
                cfg["crs"]["working"], cfg["crs"]["working_basis"] = resolve_working_crs(cfg, fips, root)
            bbox_wgs, _ = _bbox_from_parcels(cfg, root)
            for name in _FULL_ORDER:
                step(name, lambda n=name: steps[n](bbox_wgs))
        else:
            for name in _FULL_ORDER:
                sources.append({"name": name, "status": "skipped", "detail": "no parcels bbox"})
    else:
        # subset: reuse the existing county name (avoid a network call) when merging.
        county_name = existing.get("county_name") or lookup_name()
        bbox_wgs, _ = _bbox_from_parcels(cfg, root)
        for name in only:
            if name in steps:
                step(name, lambda n=name: steps[n](bbox_wgs))
            else:
                sources.append({"name": name, "status": "FAILED", "detail": f"unknown source '{name}'"})

    if cfg.get("project", {}).get("county_name") == f"County {fips}":
        cfg["project"]["county_name"] = county_name   # unknown until now; title this run's outputs

    if only is not None and existing.get("sources"):
        by_name = {s["name"]: s for s in existing["sources"]}
        for s in sources:
            by_name[s["name"]] = s  # replace re-fetched entries, keep the rest
        merged = list(by_name.values())
    else:
        merged = sources

    raw_dir = io.resolve_path(root, cfg["raw"]["parcels"]["dir"]).parent
    manifest = {
        "fips": fips,
        "county_name": county_name,
        "acquired_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "sources": merged,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    ok = sum(1 for s in sources if s["status"] == "ok")
    return {
        "county_name": county_name,
        "raw_dir": str(raw_dir),
        "total": len(sources),
        "ok": ok,
        "sources": sources,
    }
