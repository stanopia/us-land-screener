"""enrich (survivors only): mean slope, distance to nearest major road and city,
inside_city, tract growth (ACS), Polsby-Popper, owner signal, value_per_acre.

All vector work is in the working CRS (EPSG:32138). Slope is computed on the DEM
in its native geographic CRS with pixel spacing converted to meters (the SPEC's
"otherwise handle the units correctly" option), then sampled per parcel. The only
network access is acs.get_growth (cached); after the cache exists there is none.
See M3.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

from . import acs, filters, io, parcel_source, valuation
from . import roads as roads_mod

M_PER_MILE = 1609.344
M_PER_DEG = 111320.0  # meters per degree of latitude (spherical approximation)


# --- slope ------------------------------------------------------------------


def compute_slope_pct(survivors: gpd.GeoDataFrame, dem_paths: list[Path], working_crs) -> pd.Series:
    """Mean slope percent per parcel.

    Crops the DEM tile(s) to the parcels' bbox, computes slope in the DEM's native
    geographic CRS using pixel spacings converted to meters (dx scaled by cos(lat)),
    then takes the mean over each parcel via zonal stats. Handles 1..n tiles.
    """
    import rasterio
    from rasterio.merge import merge as rio_merge
    from rasterstats import zonal_stats
    from shapely.geometry import box as shp_box

    minx, miny, maxx, maxy = survivors.total_bounds
    buf = 1000.0  # meters
    bbox = shp_box(minx - buf, miny - buf, maxx + buf, maxy + buf)

    datasets = [rasterio.open(p) for p in dem_paths]
    dem_crs = datasets[0].crs
    dem_nodata = datasets[0].nodata
    bbox_dem = gpd.GeoSeries([bbox], crs=working_crs).to_crs(dem_crs).total_bounds
    mosaic, transform = rio_merge(datasets, bounds=tuple(bbox_dem))
    for d in datasets:
        d.close()

    elev = mosaic[0].astype("float32")
    if dem_nodata is not None:
        elev[elev == dem_nodata] = np.nan

    lat_mid = (bbox_dem[1] + bbox_dem[3]) / 2.0
    dy = abs(transform.e) * M_PER_DEG
    dx = abs(transform.a) * M_PER_DEG * np.cos(np.radians(lat_mid))
    gy, gx = np.gradient(elev, dy, dx)  # axis0 = rows (N-S), axis1 = cols (E-W)
    slope_pct = np.sqrt(gx**2 + gy**2) * 100.0
    slope_pct = np.where(np.isfinite(slope_pct), slope_pct, -9999.0).astype("float32")

    surv_dem = survivors.to_crs(dem_crs)
    zs = zonal_stats(surv_dem, slope_pct, affine=transform, stats=["mean"], nodata=-9999.0)
    vals = [z["mean"] if z["mean"] is not None else np.nan for z in zs]
    return pd.Series(vals, index=survivors.index, dtype="float64")


# --- distances --------------------------------------------------------------


def nearest_distance_and_name(
    survivors: gpd.GeoDataFrame, targets: gpd.GeoDataFrame, name_field: str | None
) -> tuple[pd.Series, pd.Series | None]:
    """Distance (miles) from each parcel to the nearest target, plus its name."""
    geom = survivors.geometry.name
    if len(targets) == 0:
        na = pd.Series(np.nan, index=survivors.index)
        return na, (pd.Series(None, index=survivors.index) if name_field else None)
    cols = [targets.geometry.name] + ([name_field] if name_field else [])
    joined = gpd.sjoin_nearest(survivors[[geom]], targets[cols], how="left", distance_col="_dist")
    joined = joined[~joined.index.duplicated(keep="first")]
    dist_mi = (joined["_dist"] / M_PER_MILE).reindex(survivors.index)
    name = joined[name_field].reindex(survivors.index) if name_field else None
    return dist_mi, name


def inside_city_mask(survivors: gpd.GeoDataFrame, places: gpd.GeoDataFrame) -> pd.Series:
    """True where the parcel's representative point falls within a place (D6)."""
    if len(places) == 0:
        return pd.Series(False, index=survivors.index)
    rp = gpd.GeoDataFrame(geometry=survivors.geometry.representative_point(), crs=survivors.crs)
    inside = gpd.sjoin(rp, places[[places.geometry.name]], how="inner", predicate="within")
    return pd.Series(survivors.index.isin(inside.index.unique()), index=survivors.index)


# --- shape ------------------------------------------------------------------


def polsby_popper(survivors: gpd.GeoDataFrame) -> pd.Series:
    """4*pi*Area / Perimeter^2 (1 = perfect circle, ~0 = sliver)."""
    area = survivors.geometry.area
    perim = survivors.geometry.length
    pp = (4.0 * np.pi * area) / (perim**2)
    return pp.replace([np.inf, -np.inf], np.nan)


# --- environmental factors (Phase 2) ---------------------------------------


def _load_env_vector(name: str, cfg: dict, root: Path, working):
    """Load an optional env vector source; return (gdf|None, status). A missing
    source is not fatal (D24): the caller scores it half points + a flag."""
    try:
        gdf = io.load_vector(name, cfg["raw"][name], root, to_crs=working)
        return gdf, "ok"
    except io.DataError as e:
        return None, f"missing: {e.message}"


def wetland_pct(survivors: gpd.GeoDataFrame, wetlands, cfg: dict) -> pd.Series:
    """Percent of each parcel inside vegetated NWI wetlands (Section 404 risk).

    None source or an empty raw layer (a fetch failure) -> NaN (missing, half
    points later). A layer that is present but has no vegetated types after the
    include filter -> genuinely 0% (full points)."""
    wc = cfg["enrich"]["wetlands"]
    if wetlands is None:
        return pd.Series(np.nan, index=survivors.index)
    if len(wetlands) == 0:  # empty raw layer = fetch failure, not "no wetlands here"
        fill = np.nan if wc.get("empty_layer_is_missing") else 0.0
        return pd.Series(fill, index=survivors.index)
    w = wetlands
    inc = wc.get("include_types")
    if inc:
        w = w[w[wc["type_field"]].isin(inc)]
    if len(w) == 0:  # no vegetated wetlands in this county -> 0% (good land)
        return pd.Series(0.0, index=survivors.index)
    w = io.repair_geometries(w)
    return filters.pct_area_within(survivors, w)


def compute_canopy_pct(survivors, tif_paths, working_crs, nodata_values) -> pd.Series:
    """Mean tree-canopy percent per parcel (zonal), mirroring compute_slope_pct.

    Masks only the configured no-data classes (254/255) — NOT 0, which is a valid
    0% canopy that MRLC's GeoServer mislabels with a nodata=0 tag."""
    import rasterio
    from rasterio.merge import merge as rio_merge
    from rasterstats import zonal_stats
    from shapely.geometry import box as shp_box

    minx, miny, maxx, maxy = survivors.total_bounds
    buf = 1000.0  # meters
    bbox = shp_box(minx - buf, miny - buf, maxx + buf, maxy + buf)
    datasets = [rasterio.open(p) for p in tif_paths]
    ras_crs = datasets[0].crs
    bbox_ras = gpd.GeoSeries([bbox], crs=working_crs).to_crs(ras_crs).total_bounds
    mosaic, transform = rio_merge(datasets, bounds=tuple(bbox_ras))
    for d in datasets:
        d.close()
    band = mosaic[0]
    arr = band.astype("float32")
    arr[np.isin(band, nodata_values)] = -9999.0  # mask 254/255 only, never the valid 0
    surv_ras = survivors.to_crs(ras_crs)
    zs = zonal_stats(surv_ras, arr, affine=transform, stats=["mean"], nodata=-9999.0)
    vals = [z["mean"] if z["mean"] is not None else np.nan for z in zs]
    return pd.Series(vals, index=survivors.index, dtype="float64")


def aggregate_mu_ratings(rows: pd.DataFrame, rules: dict, min_rated_comppct) -> pd.DataFrame:
    """Per mukey: comppct-weighted septic & dwelling interp ratings over the RATED
    components (null interphr = 'Not rated' -> dropped and renormalized). A map unit
    with < min_rated_comppct of its components rated -> NaN. SDA numbers arrive as
    strings, hence the casts. Returns [mukey, septic, dwelling, rated_comppct]."""
    df = rows.copy()
    df["comppct_r"] = pd.to_numeric(df["comppct_r"], errors="coerce")
    df["interphr"] = pd.to_numeric(df["interphr"], errors="coerce")
    df["mukey"] = df["mukey"].astype(str)
    out = []
    for mukey, g in df.groupby("mukey"):
        rec = {"mukey": mukey}
        rated_pcts = []
        for key, rule in (("septic", rules["septic"]), ("dwelling", rules["dwelling"])):
            rated = g[(g["mrulename"] == rule) & g["interphr"].notna()]
            tot = float(rated["comppct_r"].sum())
            rec[key] = (float((rated["interphr"] * rated["comppct_r"]).sum() / tot)
                        if tot > 0 else float("nan"))
            rated_pcts.append(tot)
        rec["rated_comppct"] = max(rated_pcts) if rated_pcts else 0.0
        if rec["rated_comppct"] < min_rated_comppct:
            rec["septic"] = rec["dwelling"] = float("nan")
        out.append(rec)
    return pd.DataFrame(out, columns=["mukey", "septic", "dwelling", "rated_comppct"])


def soil_parcel_ratings(survivors, mupoly, mu_ratings, mukey_field, min_rated_share):
    """Area-weight the per-mukey septic/dwelling ratings to each parcel. Returns
    (septic, dwelling, rated_share); a parcel with < min_rated_share of its area over
    a rated map unit -> NaN ratings (a data gap, not good/bad land)."""
    idx = survivors.index
    nan = pd.Series(np.nan, index=idx)
    if mupoly is None or len(mupoly) == 0 or mu_ratings is None or len(mu_ratings) == 0:
        return nan.copy(), nan.copy(), pd.Series(0.0, index=idx)
    mup = mupoly.to_crs(survivors.crs).copy()
    mup[mukey_field] = mup[mukey_field].astype(str)
    r = mu_ratings.copy()
    r["mukey"] = r["mukey"].astype(str)
    mup = mup.merge(r[["mukey", "septic", "dwelling"]], left_on=mukey_field, right_on="mukey", how="left")
    geom = survivors.geometry.name
    surv = survivors[[geom]].copy()
    surv["_pid"] = idx
    inter = gpd.overlay(surv, mup[[mukey_field, "septic", "dwelling", mup.geometry.name]],
                        how="intersection", keep_geom_type=True)
    if len(inter) == 0:
        return nan.copy(), nan.copy(), pd.Series(0.0, index=idx)
    inter["_a"] = inter.geometry.area

    def _wmean(col):
        rated = inter[inter[col].notna()]
        if len(rated) == 0:
            return nan.copy()
        num = (rated[col] * rated["_a"]).groupby(rated["_pid"]).sum()
        den = rated["_a"].groupby(rated["_pid"]).sum()
        return (num / den).reindex(idx)

    rated_mask = inter["septic"].notna() | inter["dwelling"].notna()
    rated_area = inter[rated_mask].groupby("_pid")["_a"].sum().reindex(idx).fillna(0.0)
    rated_share = (rated_area / survivors.geometry.area).reindex(idx).fillna(0.0)
    ungated = rated_share < min_rated_share
    return _wmean("septic").mask(ungated), _wmean("dwelling").mask(ungated), rated_share


# --- tract growth -----------------------------------------------------------


def assign_tract(
    survivors: gpd.GeoDataFrame, tracts: gpd.GeoDataFrame, geoid_field: str
) -> pd.Series:
    rp = gpd.GeoDataFrame(geometry=survivors.geometry.representative_point(), crs=survivors.crs)
    tj = gpd.sjoin(rp, tracts[[geoid_field, tracts.geometry.name]], how="left", predicate="within")
    tj = tj[~tj.index.duplicated(keep="first")]
    return tj[geoid_field].reindex(survivors.index)


def growth_series(tract_geoid: pd.Series, base: dict, current: dict) -> tuple[pd.Series, pd.Series]:
    """Return (tract_growth_pct, tract_no_base_mask). D8: 0/null base -> 0 + flag."""
    pct = []
    no_base = []
    for g in tract_geoid:
        b = base.get(g)
        c = current.get(g)
        if b is None or b == 0 or c is None:
            pct.append(0.0)
            no_base.append(True)
        else:
            pct.append((c - b) / b * 100.0)
            no_base.append(False)
    idx = tract_geoid.index
    return pd.Series(pct, index=idx), pd.Series(no_base, index=idx)


# --- owner signal -----------------------------------------------------------


def owner_signal(
    df: gpd.GeoDataFrame, cfg: dict
) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series]:
    """Return (out_of_state, hold_years, no_mail_state_mask, no_acq_date_mask).

    "Out of state" is relative to the county's home state (project.state_abbr, set by
    resolve_county from the FIPS — "TX" for Texas), not a hardcode (P5-M2a/D37)."""
    home = cfg.get("project", {}).get("state_abbr")
    if not home:
        raise ValueError("project.state_abbr is unset (resolve_county sets it from the county "
                         "FIPS); the out-of-state owner test needs the county's home state")
    mail = df["mail_state"].astype("string").str.strip().str.upper()
    mail_blank = (mail.isna() | mail.eq("")).fillna(True)
    out_of_state = (~mail_blank) & (mail != str(home).strip().upper())

    if not cfg["owner"]["date_acq_usable"]:  # D13
        hold_years = pd.Series(0, index=df.index, dtype="int64")
        no_acq = pd.Series(True, index=df.index)
    else:  # kept for structure; not used while date_acq_usable is false
        hold_years = pd.Series(0, index=df.index, dtype="int64")
        no_acq = pd.Series(False, index=df.index)
    return out_of_state, hold_years, mail_blank, no_acq


# --- flags ------------------------------------------------------------------


def merge_flags(existing: pd.Series, additions: list[tuple[pd.Series, str]]) -> list[str]:
    sets = [set(x for x in s.split(";") if x) for s in existing.fillna("")]
    for mask, name in additions:
        m = mask.reindex(existing.index).fillna(False).to_numpy()
        for i, add in enumerate(m):
            if add:
                sets[i].add(name)
    return [";".join(sorted(s)) for s in sets]


# --- orchestration ----------------------------------------------------------


def run_enrich(cfg: dict, root: Path) -> tuple[dict, float]:
    t0 = time.perf_counter()
    working = cfg["crs"]["working"]
    psp = parcel_source.spec(cfg)
    filt = io.read_geoparquet(io.resolve_path(root, cfg["interim"]["filtered"]))
    surv = filt[~filt["excluded"]].copy()

    # slope
    dem_dir = io.resolve_path(root, cfg["raw"]["dem"]["dir"])
    dem_paths = io.discover(dem_dir, cfg["raw"]["dem"]["glob"])
    surv["mean_slope_pct"] = compute_slope_pct(surv, dem_paths, working)

    # major road distance + name
    rs = roads_mod.spec(cfg)
    roads = roads_mod.load_roads(cfg, root, working)
    major = roads_mod.major_subset(roads, rs)
    d_mi, road_name = nearest_distance_and_name(surv, major, rs["name_field"])
    surv["dist_major_road_mi"] = d_mi
    surv["nearest_major_road"] = road_name

    # city distance + name + inside_city
    places = io.load_vector("tiger_places", cfg["raw"]["tiger_places"], root, to_crs=working)
    pc = cfg["enrich"]["places"]
    if pc.get("exclude_cdp"):
        places = places[places["LSAD"] != pc["cdp_lsad"]]
    dc_mi, city_name = nearest_distance_and_name(surv, places, pc["name_field"])
    surv["dist_city_mi"] = dc_mi
    surv["nearest_city"] = city_name
    surv["inside_city"] = inside_city_mask(surv, places)

    # tract + growth (the only network call, cached)
    tracts = io.load_vector("tiger_tracts", cfg["raw"]["tiger_tracts"], root, to_crs=working)
    geoid_field = cfg["enrich"]["tracts"]["geoid_field"]
    surv["tract_geoid"] = assign_tract(surv, tracts, geoid_field)
    base, current, base_v, cur_v = acs.get_growth(cfg, root)
    surv["tract_growth_pct"], tract_no_base = growth_series(surv["tract_geoid"], base, current)

    # shape
    surv["polsby_popper"] = polsby_popper(surv)

    # owner signal
    out_of_state, hold_years, no_mail, no_acq = owner_signal(surv, cfg)
    surv["out_of_state"] = out_of_state
    surv["hold_years"] = hold_years

    # value per acre
    surv["value_per_acre"] = surv["mkt_value"] / surv["gis_acres"]

    # environmental factors (Phase 2). A missing/empty source -> NaN here; scoring
    # turns NaN into half points + a flag (D24). Not yet used by the score (M4).
    wet_gdf, wet_status = _load_env_vector("wetlands", cfg, root, working)
    surv["pct_wetland"] = wetland_pct(surv, wet_gdf, cfg)
    env_meta = {"wetlands": {"status": wet_status, "n_missing": int(surv["pct_wetland"].isna().sum())}}

    can_paths = io.discover(io.resolve_path(root, cfg["raw"]["canopy"]["dir"]), cfg["raw"]["canopy"]["glob"])
    if can_paths:
        surv["pct_canopy"] = compute_canopy_pct(
            surv, can_paths, working, cfg["enrich"]["canopy"]["nodata_values"]
        )
        can_status = "ok"
    else:
        surv["pct_canopy"] = pd.Series(np.nan, index=surv.index)
        can_status = "missing: no raster"
    env_meta["canopy"] = {"status": can_status, "n_missing": int(surv["pct_canopy"].isna().sum())}

    # soils (SSURGO): worse-of-two limitation rating, area-weighted to the parcel
    sc = cfg["enrich"]["soils"]
    soil_shps = io.discover(io.resolve_path(root, cfg["raw"]["soils"]["dir"]), cfg["raw"]["soils"]["glob"])
    ratings_csv = io.resolve_path(root, sc["ratings_csv"])
    if soil_shps and ratings_csv.exists():
        mupoly = io.load_vector("soils", cfg["raw"]["soils"], root, to_crs=working)
        agg = aggregate_mu_ratings(pd.read_csv(ratings_csv), cfg["fetch"]["soils"]["rules"],
                                   sc["min_rated_comppct"])
        septic, dwelling, rated_share = soil_parcel_ratings(
            surv, mupoly, agg, sc["mukey_field"], sc["min_rated_share"])
        soil_status = "ok"
    else:
        septic = pd.Series(np.nan, index=surv.index)
        dwelling = pd.Series(np.nan, index=surv.index)
        rated_share = pd.Series(0.0, index=surv.index)
        soil_status = "missing: no soils data"
    surv["soil_septic_rating"] = septic
    surv["soil_dwelling_rating"] = dwelling
    surv["soil_rated_share"] = rated_share
    surv["soil_rating"] = np.fmax(septic, dwelling)  # worse of the two (NaN only if both NaN)
    env_meta["soils"] = {"status": soil_status, "n_missing": int(surv["soil_rating"].isna().sum())}

    # valuation (Phase 3): appraisal-peer value ratio (offline; reads parcels_clean)
    val, val_meta = valuation.compute_value_ratio(surv, cfg, root)
    surv["comp_n"] = val["comp_n"]
    surv["comp_median_vpa"] = val["comp_median_vpa"]
    surv["value_ratio"] = val["value_ratio"]

    # flags (append to imp_zero_fallback set in M2)
    surv["flags"] = merge_flags(
        surv["flags"],
        [(no_acq, "no_acq_date"), (no_mail, "no_mail_state"), (tract_no_base, "tract_no_base")],
    )

    surv = surv.sort_values("prop_id", kind="stable").reset_index(drop=True)
    io.write_geoparquet(surv, io.resolve_path(root, cfg["interim"]["enriched"]))

    # Record the ACS vintages actually used, so `summary` reports the real growth
    # window instead of guessing from cached filenames (M5 limitation, fixed).
    meta = {
        "acs_base": base_v,
        "acs_current": cur_v,
        "n": len(surv),
        "tract_no_base": int(tract_no_base.sum()),
        "env": env_meta,
        "valuation": val_meta,
        "roads": {"source": rs["name"], "label": rs["label"], "n_roads": int(len(roads)),
                  "n_major": int(len(major)), "note": rs.get("note")},
        "crs": {"working": working, "basis": cfg["crs"].get("working_basis")},
        "parcels": {"source": psp["name"], "label": psp["label"], "note": psp.get("note"),
                    "acq_note": psp.get("acq_note")},
    }
    meta_path = io.resolve_path(root, cfg["interim"]["enrich_meta"])
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps(meta), encoding="utf-8")

    stats = {
        "n": len(surv),
        "acs_base_vintage": base_v,
        "acs_current_vintage": cur_v,
        "tract_no_base": int(tract_no_base.sum()),
    }
    return stats, time.perf_counter() - t0
