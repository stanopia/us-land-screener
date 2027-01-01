"""filter: clean, use/acreage filter, hard exclusions (flood, no_frontage,
gov_owner) in a fixed order, and the funnel.

All vector work is in the working CRS (meters, chosen per county). gis_acres comes from
geometry, never from legal_acres. Exclusions run on the post-acreage survivor set
and record the FIRST failing rule as exclusion_reason.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import geopandas as gpd
import pandas as pd

from . import io, parcel_source
from . import roads as roads_mod

SQM_PER_ACRE = 4046.8564224


# --- land-use matching (D14) -----------------------------------------------


def _family_token_match(value, codes) -> bool:
    """A bare-letter code (E) matches E/E1/E2/E4/E10...; C1/D1/D2 match exactly."""
    if not isinstance(value, str):
        return False
    for tok in value.split(","):
        t = tok.strip()
        if not t:
            continue
        for c in codes:
            if t == c:
                return True
            if len(c) == 1 and c.isalpha() and t.startswith(c) and t[len(c) :].isdigit():
                return True
    return False


def _exact_token_match(value, codes) -> bool:
    if not isinstance(value, str):
        return False
    toks = {t.strip() for t in value.split(",")}
    return any(c in toks for c in codes)


def use_code_mask(series: pd.Series, codes: list[str], rule: str) -> pd.Series:
    if rule == "family_token":
        fn = _family_token_match
    elif rule == "exact_token":
        fn = _exact_token_match
    else:
        raise ValueError(f"unknown filters.use_code_match rule: {rule}")
    return series.apply(lambda v: fn(v, codes))


def family_bits(value, codes) -> int:
    """Bitmask of the land-use families `value` belongs to (D14 rule). Blank /
    non-string / no-match -> the 'blank/other' bit (1 << len(codes)). Two parcels
    are the same family when their bits share a set bit (so blank matches blank).
    Used to match valuation peers of the same use family."""
    blank_bit = 1 << len(codes)
    if not isinstance(value, str):
        return blank_bit
    bits = 0
    for tok in value.split(","):
        t = tok.strip()
        if not t:
            continue
        for i, c in enumerate(codes):
            if t == c or (len(c) == 1 and c.isalpha() and t.startswith(c) and t[len(c):].isdigit()):
                bits |= 1 << i
    return bits or blank_bit


def use_family_mask(series: pd.Series, codes: list[str]) -> pd.Series:
    return series.apply(lambda v: family_bits(v, codes)).astype("int64")


# --- filters ----------------------------------------------------------------


def use_filter(gdf: gpd.GeoDataFrame, cfg: dict) -> tuple[pd.Series, pd.Series]:
    """Return (use_pass_mask, imp_zero_fallback_mask).

    Keep where stat_land_use matches use_codes AND imp_value <= ratio*mkt_value.
    When stat_land_use is blank/null, fall back to requiring imp_value == 0.
    A null mkt_value fails the ratio unless filters.null_mkt_value_rule says otherwise.
    """
    f = cfg["filters"]
    lu = gdf["stat_land_use"].astype("string").str.strip()
    blank = (lu.isna() | lu.eq("")).fillna(True)
    code_ok = use_code_mask(gdf["stat_land_use"], f["use_codes"], f["use_code_match"])
    imp_ratio_ok = gdf["imp_value"] <= f["imp_to_mkt_ratio_max"] * gdf["mkt_value"]
    keep_present = (~blank) & code_ok & imp_ratio_ok
    if f.get("null_mkt_value_rule") == "require_zero_improvements":
        # D41: some states publish no market value for farmland. The ratio can't be
        # computed there, so keep the parcel only if its improvements are exactly 0.
        keep_present |= (~blank) & code_ok & gdf["mkt_value"].isna() & (gdf["imp_value"] == 0)
    keep_blank = blank & (gdf["imp_value"] == 0)
    return (keep_present | keep_blank), keep_blank


def acreage_filter(gdf: gpd.GeoDataFrame, cfg: dict) -> pd.Series:
    f = cfg["filters"]
    return gdf["gis_acres"].between(f["acres_min"], f["acres_max"])


# --- exclusions -------------------------------------------------------------


def pct_area_within(survivors: gpd.GeoDataFrame, polys: gpd.GeoDataFrame) -> pd.Series:
    """Percent (0-100) of each parcel's area inside the given polygons.

    Uses overlay (only overlapping pairs) then dissolves per parcel so overlapping
    polygons aren't double-counted. Much faster than intersecting every parcel
    against one giant unioned geometry. Used for the flood (SFHA) and wetlands
    (NWI) overlays.
    """
    out = pd.Series(0.0, index=survivors.index)
    if len(polys) == 0:
        return out
    geom = survivors.geometry.name
    surv = survivors[[geom]].copy()
    surv["_pid"] = survivors.index
    parea = survivors.geometry.area
    inter = gpd.overlay(
        surv, polys[[polys.geometry.name]], how="intersection", keep_geom_type=True
    )
    if len(inter) == 0:
        return out
    covered = inter.dissolve(by="_pid").geometry.area  # union pieces per parcel
    pct = (covered / parea.loc[covered.index]) * 100.0
    out.loc[covered.index] = pct.to_numpy()
    return out.clip(upper=100.0)


def mapped_area(cfg: dict, root: Path, zones: gpd.GeoDataFrame, is_flood: pd.Series) -> gpd.GeoDataFrame | None:
    """The land FEMA has a digital map for (D54): its own outline when `fetch` saved one. An
    older download holds every zone, low-risk ones too, and those add up to the same area.
    None when there are only flood zones, because those can't tell dry land from unmapped land."""
    spec = cfg["raw"]["nfhl"]
    path = io.resolve_path(root, spec["dir"]) / spec.get("coverage_file", "")
    if path.is_file():
        return gpd.read_parquet(path).to_crs(zones.crs)
    return zones if (~is_flood).any() else None


def flood_coverage(parcels: gpd.GeoDataFrame, zones: gpd.GeoDataFrame) -> dict:
    """How many parcels lie outside the land FEMA has mapped (D54)."""
    pts = gpd.GeoDataFrame(geometry=parcels.representative_point(), crs=parcels.crs)
    mapped = gpd.sjoin(pts, zones[[zones.geometry.name]], predicate="intersects").index
    return {"n": int(len(pts)), "unmapped": int((~pts.index.isin(mapped)).sum())}


# flood exclusion uses the same "share of parcel inside polygons" computation.
flood_pct = pct_area_within


def frontage_mask(
    survivors: gpd.GeoDataFrame, roads: gpd.GeoDataFrame, max_dist_m: float
) -> pd.Series:
    """True where a public road centerline is within max_dist_m of the parcel."""
    if len(roads) == 0:
        return pd.Series(False, index=survivors.index)
    geom = survivors.geometry.name
    near = gpd.sjoin_nearest(
        survivors[[geom]], roads[[roads.geometry.name]], max_distance=max_dist_m, how="inner"
    )
    matched = near.index.unique()
    return pd.Series(survivors.index.isin(matched), index=survivors.index)


def gov_owner_mask(gdf: gpd.GeoDataFrame, cfg: dict) -> pd.Series:
    """Owner name matches a gov regex term (word boundaries) OR exempt land-use."""
    go = cfg["exclusions"]["gov_owner"]
    terms = [*go["regex_terms"], *(go.get("extra_terms") or [])]
    rx = re.compile(r"\b(?:" + "|".join(re.escape(t) for t in terms) + r")\b", re.IGNORECASE)
    owner = gdf["owner_name"].fillna("").astype(str)
    name_hit = owner.str.contains(rx)
    exempt = go.get("exempt_land_use_codes") or []
    if exempt:
        lu_hit = gdf["stat_land_use"].apply(lambda v: _exact_token_match(v, exempt))
    else:
        lu_hit = pd.Series(False, index=gdf.index)
    return name_hit | lu_hit


_STAGE_NAME = {"flood": "excl_flood", "no_frontage": "excl_frontage", "gov_owner": "excl_gov"}


def apply_exclusions(
    filtered: gpd.GeoDataFrame, nfhl_t: gpd.GeoDataFrame, roads: gpd.GeoDataFrame, cfg: dict
) -> tuple[gpd.GeoDataFrame, dict[str, int]]:
    """Compute signals, then assign excluded + first-failing exclusion_reason."""
    exc = cfg["exclusions"]
    pct = flood_pct(filtered, nfhl_t)
    has_frontage = frontage_mask(filtered, roads, exc["frontage"]["max_dist_m"])
    is_gov = gov_owner_mask(filtered, cfg)

    out = filtered.copy()
    out["pct_floodplain"] = pct
    out["has_frontage"] = has_frontage
    out["is_gov_owner"] = is_gov

    fail = {
        "flood": pct > exc["flood"]["max_pct_area"],
        "no_frontage": ~has_frontage,
        "gov_owner": is_gov,
    }
    reason = pd.Series([None] * len(out), index=out.index, dtype="object")
    remaining = pd.Series(True, index=out.index)
    removed: dict[str, int] = {}
    for name in exc["order"]:
        f_i = fail[name] & remaining
        reason = reason.mask(f_i, name)
        removed[name] = int(f_i.sum())
        remaining = remaining & ~f_i
    out["excluded"] = reason.notna()
    out["exclusion_reason"] = reason
    return out, removed


def build_funnel(
    total: int, n_use: int, n_acre: int, removed: dict, order: list[str]
) -> list[dict]:
    stages = [
        {"stage": "total", "remaining": int(total), "removed": 0},
        {"stage": "use_filter", "remaining": int(n_use), "removed": int(total - n_use)},
        {"stage": "acreage", "remaining": int(n_acre), "removed": int(n_use - n_acre)},
    ]
    rem = int(n_acre)
    for name in order:
        r = int(removed[name])
        rem -= r
        stages.append({"stage": _STAGE_NAME[name], "remaining": rem, "removed": r})
    return stages


# --- orchestration ----------------------------------------------------------


def run_filter(cfg: dict, root: Path) -> tuple[list[dict], dict, float]:
    t0 = time.perf_counter()
    working = cfg["crs"]["working"]

    # 1. load (per-source field_map, D38), reproject, repair, dedupe, gis_acres
    gdf = parcel_source.load_parcels(cfg, root, to_crs=working)
    gdf = io.repair_geometries(gdf)
    n_raw = len(gdf)
    gdf = io.dedupe_polygons(
        gdf, cfg["dedupe"]["tiebreak"],
        non_null_exclude=cfg["dedupe"].get("non_null_exclude"),
    )
    n_clean = len(gdf)
    gdf["gis_acres"] = gdf.geometry.area / SQM_PER_ACRE
    gdf = gdf.sort_values("prop_id", kind="stable").reset_index(drop=True)
    io.write_geoparquet(gdf, io.resolve_path(root, cfg["interim"]["parcels_clean"]))

    # 2. use + acreage filter
    use_pass, fallback = use_filter(gdf, cfg)
    n_use = int(use_pass.sum())
    used = gdf.loc[use_pass]
    acre_ok = acreage_filter(used, cfg)
    n_acre = int(acre_ok.sum())
    filtered = used.loc[acre_ok].copy()
    filtered["flags"] = ""
    filtered.loc[fallback.loc[filtered.index], "flags"] = "imp_zero_fallback"

    # 3. exclusions (flood -> no_frontage -> gov_owner)
    nfhl = io.load_vector("nfhl", cfg["raw"]["nfhl"], root, to_crs=working)
    sf = cfg["exclusions"]["flood"]
    is_t = nfhl[sf["sfha_field"]].astype("string").str.upper() == str(sf["sfha_true_value"]).upper()
    is_t = is_t.fillna(False)
    nfhl_t = io.repair_geometries(nfhl[is_t])
    # frontage uses every qualifying centerline for the active road source (D36)
    roads = roads_mod.frontage_subset(roads_mod.load_roads(cfg, root, working), roads_mod.spec(cfg))
    filtered, removed = apply_exclusions(filtered, nfhl_t, roads, cfg)
    if "flood_coverage" in cfg["interim"]:
        cov = io.resolve_path(root, cfg["interim"]["flood_coverage"])
        mapped = mapped_area(cfg, root, nfhl, is_t)
        if mapped is None:
            cov.unlink(missing_ok=True)
        else:
            cov.write_text(json.dumps(flood_coverage(filtered, mapped)), encoding="utf-8")
    filtered = filtered.sort_values("prop_id", kind="stable").reset_index(drop=True)
    io.write_geoparquet(filtered, io.resolve_path(root, cfg["interim"]["filtered"]))

    # 4. funnel
    funnel = build_funnel(n_clean, n_use, n_acre, removed, cfg["exclusions"]["order"])
    funnel_path = io.resolve_path(root, cfg["interim"]["funnel"])
    Path(funnel_path).parent.mkdir(parents=True, exist_ok=True)
    with open(funnel_path, "w", encoding="utf-8") as fh:
        json.dump(funnel, fh, indent=2)

    stats = {
        "n_raw": n_raw,
        "n_clean": n_clean,
        "survivors": int((~filtered["excluded"]).sum()),
    }
    return funnel, stats, time.perf_counter() - t0
