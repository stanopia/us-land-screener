"""valuation: the comparable-value benchmark behind the Phase 3 "value" factor.

Free appraisal-peer model (offline, no new data): a parcel's appraised $/acre vs
the median appraised $/acre of nearby comparable vacant/ag parcels (within a
radius, similar acreage, same land-use family). It yields comp_n, comp_median_vpa,
and value_ratio (subject $/acre / peer median). A ratio well below 1 means the
parcel is appraised below its peers -- a *lead*, NOT a valuation: TX is a
non-disclosure state, so real sale prices aren't public and this is a noisy proxy.

`SOURCES` is the seam: `valuation.source: appraisal_peers` selects the free model;
a paid sales-comp adapter is a drop-in later -- one function returning the same
three columns + a meta dict -- so scoring and every output stay unchanged.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import shapely

from . import filters, io

M_PER_MILE = 1609.344  # local: valuation cannot import enrich (enrich imports valuation)


def usable_value_per_acre(df, value_field: str, floor: float) -> pd.Series:
    """Appraised $/acre where value > 0, acres > 0, and $/acre >= the floor; else NaN.
    A parcel with no usable value can't be a peer and gets no ratio of its own (D9)."""
    val = pd.to_numeric(df[value_field], errors="coerce")
    acres = pd.to_numeric(df["gis_acres"], errors="coerce")
    vpa = val / acres
    return vpa.where((val > 0) & (acres > 0) & (vpa >= floor))


def build_peer_pool(parcels_clean, cfg):
    """The comparable pool: vacant/ag parcels (use-filter passers) with a usable
    $/acre, pruned to the acreage the screener can care about (its window widened by
    the peer band). Carries vpa, land-use family bits, and a WKB self-exclusion key."""
    f = cfg["filters"]
    vc = cfg["valuation"]
    band = vc["appraisal_peers"]["acreage_band"]
    use_pass, _ = filters.use_filter(parcels_clean, cfg)
    pool = parcels_clean.loc[use_pass].copy()
    pool["vpa"] = usable_value_per_acre(pool, vc["value_field"], cfg["value"]["floor_per_acre"])
    pool = pool[pool["vpa"].notna()]
    pool = pool[pool["gis_acres"].between(f["acres_min"] * (1 - band), f["acres_max"] * (1 + band))]
    pool["fam_bits"] = filters.use_family_mask(pool["stat_land_use"], f["use_codes"])
    pool["_wkb"] = pool.geometry.to_wkb()
    return pool.reset_index(drop=True)


def peer_stats(subjects, pool, cfg) -> pd.DataFrame:
    """Per subject: comp_n, comp_median_vpa (NaN if < min_peers), value_ratio
    (subject $/acre / peer median). Peers = pool parcels within the radius, acreage
    band, and (optionally) same use family, excluding the subject itself. Count and
    median are order-independent, so chunking never changes the result."""
    f = cfg["filters"]
    vc = cfg["valuation"]
    ap = vc["appraisal_peers"]
    idx = subjects.index
    n = len(subjects)
    if n == 0 or len(pool) == 0:
        return pd.DataFrame({"comp_n": np.zeros(n, dtype="int64"),
                             "comp_median_vpa": np.full(n, np.nan),
                             "value_ratio": np.full(n, np.nan)}, index=idx)

    subj_vpa = usable_value_per_acre(subjects, vc["value_field"], cfg["value"]["floor_per_acre"]).to_numpy()
    subj_bits = filters.use_family_mask(subjects["stat_land_use"], f["use_codes"]).to_numpy()
    subj_wkb = subjects.geometry.to_wkb().to_numpy()
    subj_acres = pd.to_numeric(subjects["gis_acres"], errors="coerce").to_numpy()
    subj_pts = subjects.geometry.representative_point().to_numpy()

    pool_pts = pool.geometry.representative_point().to_numpy()
    pool_vpa = pool["vpa"].to_numpy()
    pool_acres = pool["gis_acres"].to_numpy()
    pool_bits = pool["fam_bits"].to_numpy()
    pool_wkb = pool["_wkb"].to_numpy()

    tree = shapely.STRtree(pool_pts)
    radius_m = ap["radius_mi"] * M_PER_MILE
    band = ap["acreage_band"]
    match_fam = ap["match_use_family"]
    chunk = ap["chunk_size"]

    comp_n = np.zeros(n, dtype="int64")
    medians = np.full(n, np.nan)
    for a in range(0, n, chunk):
        b = min(a + chunk, n)
        s_local, p = tree.query(subj_pts[a:b], predicate="dwithin", distance=radius_m)
        s = s_local + a
        keep = pool_wkb[p] != subj_wkb[s]  # exclude the subject itself
        keep &= pool_acres[p] >= (1 - band) * subj_acres[s]
        keep &= pool_acres[p] <= (1 + band) * subj_acres[s]
        if match_fam:
            keep &= (pool_bits[p] & subj_bits[s]) != 0
        s, p = s[keep], p[keep]
        if len(s) == 0:
            continue
        order = np.argsort(s, kind="stable")
        s_sorted, vpa_sorted = s[order], pool_vpa[p][order]
        uniq, starts = np.unique(s_sorted, return_index=True)
        for si, vals in zip(uniq, np.split(vpa_sorted, starts[1:])):
            comp_n[si] = len(vals)
            medians[si] = float(np.median(vals))

    comp_median = np.where(comp_n >= ap["min_peers"], medians, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = subj_vpa / comp_median
    return pd.DataFrame({"comp_n": comp_n, "comp_median_vpa": comp_median, "value_ratio": ratio},
                        index=idx)


def appraisal_peer_benchmark(subjects, cfg, root):
    """The free appraisal-peer source: build the pool from parcels_clean, then stats."""
    vc = cfg["valuation"]
    ap = vc["appraisal_peers"]
    path = io.resolve_path(root, cfg["interim"]["parcels_clean"])
    if not Path(path).exists():
        raise FileNotFoundError(f"parcels_clean not found at {path}; run `parcels filter` first")
    # use_filter needs stat_land_use + imp_value + mkt_value; the benchmark needs value_field + acres.
    cols = list(dict.fromkeys(
        ["stat_land_use", "imp_value", "mkt_value", vc["value_field"], "gis_acres", "geometry"]))
    clean = io.read_geoparquet(path, columns=cols)
    if clean.crs != subjects.crs:
        clean = clean.to_crs(subjects.crs)
    pool = build_peer_pool(clean, cfg)
    stats = peer_stats(subjects, pool, cfg)
    floor = cfg["value"]["floor_per_acre"]
    meta = {
        "source": "appraisal_peers",
        "value_field": vc["value_field"],
        "params": {k: ap[k] for k in ("radius_mi", "acreage_band", "min_peers", "match_use_family")},
        "pool_n": int(len(pool)),
        "n_few_peers": int((stats["comp_n"] < ap["min_peers"]).sum()),
        "n_unusable_value": int(usable_value_per_acre(subjects, vc["value_field"], floor).isna().sum()),
        "comp_n_median": int(stats["comp_n"].median()) if len(stats) else 0,
    }
    return stats, meta


# The seam: a paid sales-comp adapter registers here and returns the same frame.
SOURCES = {"appraisal_peers": appraisal_peer_benchmark}


def compute_value_ratio(subjects, cfg, root):
    """Dispatch to the configured valuation source -> (stats DataFrame, meta dict)."""
    src = cfg["valuation"]["source"]
    if src not in SOURCES:
        raise ValueError(f"unknown valuation.source '{src}'; known: {sorted(SOURCES)}")
    return SOURCES[src](subjects, cfg, root)
