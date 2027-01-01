"""Offline tests for the appraisal-peer valuation model. Synthetic
parcels in the working CRS (meters); the only I/O is a tmp_path parcels_clean.
"""

from __future__ import annotations

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import box

from parcels import filters, valuation


def _cfg(value_field="mkt_value", radius_mi=1.0, band=0.5, min_peers=5, match_fam=True, chunk=5000):
    return {
        "filters": {"use_codes": ["C1", "D1", "D2", "E"], "use_code_match": "family_token",
                    "imp_to_mkt_ratio_max": 0.10, "acres_min": 10, "acres_max": 200},
        "value": {"floor_per_acre": 3000},
        "valuation": {"source": "appraisal_peers", "value_field": value_field, "appraisal_peers": {
            "radius_mi": radius_mi, "acreage_band": band, "min_peers": min_peers,
            "match_use_family": match_fam, "chunk_size": chunk}},
        "interim": {"parcels_clean": "data/interim/48257/parcels_clean.parquet"},
    }


def _box(x, size=10):
    return box(x, 0, x + size, size)


def _clean(uses, mkts, xs, acres=None, imp=None):
    n = len(uses)
    return gpd.GeoDataFrame({
        "stat_land_use": uses,
        "imp_value": imp if imp is not None else [0] * n,
        "mkt_value": mkts,
        "gis_acres": acres if acres is not None else [10.0] * n,
        "geometry": [_box(x) for x in xs],
    }, crs=32138)


# --- family bits ------------------------------------------------------------


def test_family_bits():
    codes = ["C1", "D1", "D2", "E"]
    blank = 1 << len(codes)
    assert filters.family_bits("E1", codes) == (1 << 3)          # E family
    assert filters.family_bits("D2,E1", codes) == (1 << 2) | (1 << 3)
    assert filters.family_bits("", codes) == blank
    assert filters.family_bits(None, codes) == blank
    assert filters.family_bits(pd.NA, codes) == blank
    # two blanks share the blank bit -> same family; E and D2 don't overlap
    assert filters.family_bits("", codes) & filters.family_bits(None, codes)
    assert not (filters.family_bits("E", codes) & filters.family_bits("D2", codes))


# --- pool construction ------------------------------------------------------


def test_build_peer_pool_filters_use_value_and_acres():
    clean = _clean(
        uses=["E", "E", "A1", "E", "E"],           # row2 A1 is not vacant/ag -> dropped
        mkts=[200_000, 100_000, 200_000, 0, 200_000],  # row3 value 0 -> dropped
        xs=[0, 100, 200, 300, 400],
        acres=[10, 10, 10, 10, 400],               # row4 400 ac > 300 cap -> dropped
    )
    pool = valuation.build_peer_pool(clean, _cfg())
    # only rows 0 and 1 survive (vacant/ag, $/ac >= 3000 floor, acres in [5,300])
    assert len(pool) == 2
    assert set(pool["vpa"]) == {20_000.0, 10_000.0}  # 200k/10 and 100k/10


# --- the peer model ---------------------------------------------------------


def test_peer_stats_ratio_and_self_exclusion():
    # subject $10k/ac; 5 near peers $20k/ac within 1 mi; 1 far peer beyond
    clean = _clean(uses=["E"] * 7, mkts=[100_000] + [200_000] * 6,
                   xs=[0, 100, 200, 300, 400, 500, 3000])
    cfg = _cfg()
    pool = valuation.build_peer_pool(clean, cfg)
    stats = valuation.peer_stats(clean.iloc[[0]], pool, cfg)
    assert stats["comp_n"].iloc[0] == 5           # self + far peer excluded
    assert stats["comp_median_vpa"].iloc[0] == 20_000.0
    assert stats["value_ratio"].iloc[0] == pytest.approx(0.5)


def test_peer_stats_too_few_peers_is_nan():
    clean = _clean(uses=["E"] * 3, mkts=[100_000, 200_000, 200_000], xs=[0, 100, 200])
    cfg = _cfg(min_peers=5)
    pool = valuation.build_peer_pool(clean, cfg)
    stats = valuation.peer_stats(clean.iloc[[0]], pool, cfg)
    assert stats["comp_n"].iloc[0] == 2           # counted, but < min_peers
    assert pd.isna(stats["comp_median_vpa"].iloc[0]) and pd.isna(stats["value_ratio"].iloc[0])


def test_peer_stats_excludes_by_acreage_and_family():
    # 5 peers within radius, but 3 are out-of-band acreage and 1 is a different family
    clean = _clean(
        uses=["E", "E", "E", "E", "D2", "E"],
        mkts=[100_000] + [200_000] * 5,
        xs=[0, 100, 200, 300, 400, 500],
        acres=[10, 10, 100, 100, 10, 10],          # rows 2,3 = 100 ac (outside +/-50% of 10)
    )
    cfg = _cfg(min_peers=1)
    pool = valuation.build_peer_pool(clean, cfg)
    stats = valuation.peer_stats(clean.iloc[[0]], pool, cfg)
    # eligible peers: rows 1 and 5 (10 ac, family E). row4 is D2 (different family).
    assert stats["comp_n"].iloc[0] == 2
    # with family matching off, the D2 peer counts too -> 3
    stats2 = valuation.peer_stats(clean.iloc[[0]], valuation.build_peer_pool(clean, _cfg(min_peers=1, match_fam=False)),
                                  _cfg(min_peers=1, match_fam=False))
    assert stats2["comp_n"].iloc[0] == 3


def test_peer_stats_unusable_own_value_gives_ratio_nan_but_counts_peers():
    clean = _clean(uses=["E"] * 6, mkts=[0] + [200_000] * 5, xs=[0, 100, 200, 300, 400, 500])
    cfg = _cfg()
    pool = valuation.build_peer_pool(clean, cfg)
    stats = valuation.peer_stats(clean.iloc[[0]], pool, cfg)  # subject mkt 0 -> vpa NaN
    assert stats["comp_n"].iloc[0] == 5 and pd.isna(stats["value_ratio"].iloc[0])


def test_peer_stats_chunking_is_deterministic():
    clean = _clean(uses=["E"] * 8, mkts=[100_000] + [200_000] * 7,
                   xs=[0, 50, 100, 150, 200, 250, 300, 350])
    subjects = clean.iloc[[0, 1, 2]]
    pool_a = valuation.build_peer_pool(clean, _cfg(chunk=1))
    pool_b = valuation.build_peer_pool(clean, _cfg(chunk=5000))
    a = valuation.peer_stats(subjects, pool_a, _cfg(min_peers=1, chunk=1))
    b = valuation.peer_stats(subjects, pool_b, _cfg(min_peers=1, chunk=5000))
    assert a["comp_n"].tolist() == b["comp_n"].tolist()
    assert a["value_ratio"].round(6).tolist() == b["value_ratio"].round(6).tolist()


def test_peer_stats_empty_pool_and_no_subjects():
    cfg = _cfg()
    empty_pool = valuation.build_peer_pool(_clean(uses=["A1"], mkts=[1], xs=[0]), cfg)  # A1 -> empty
    subj = _clean(uses=["E"], mkts=[100_000], xs=[0])
    stats = valuation.peer_stats(subj, empty_pool, cfg)
    assert stats["comp_n"].iloc[0] == 0 and pd.isna(stats["value_ratio"].iloc[0])
    assert len(valuation.peer_stats(subj.iloc[:0], empty_pool, cfg)) == 0


# --- dispatch + errors ------------------------------------------------------


def test_compute_value_ratio_unknown_source_raises():
    cfg = _cfg()
    cfg["valuation"]["source"] = "bogus"
    with pytest.raises(ValueError, match="unknown valuation.source"):
        valuation.compute_value_ratio(_clean(uses=["E"], mkts=[1], xs=[0]), cfg, ".")


def test_missing_parcels_clean_raises(tmp_path):
    cfg = _cfg()
    with pytest.raises(FileNotFoundError, match="run `parcels filter`"):
        valuation.compute_value_ratio(_clean(uses=["E"], mkts=[1], xs=[0]), cfg, tmp_path)


def test_one_very_expensive_neighbor_does_not_move_the_middle_price():
    clean = _clean(uses=["E"] * 6, mkts=[100_000] + [200_000] * 4 + [5_000_000],
                   xs=[0, 100, 200, 300, 400, 500])
    cfg = _cfg()
    stats = valuation.peer_stats(clean.iloc[[0]], valuation.build_peer_pool(clean, cfg), cfg)
    assert stats["comp_median_vpa"].iloc[0] == 20_000.0      # the mean would be 116,000


def test_neighbors_must_be_close_in_size_both_ways():
    # the subject has 40 acres, so neighbors of 20 to 60 acres count, both ends included
    acres = [40, 19.9, 20, 60, 60.1]
    clean = _clean(uses=["E"] * 5, mkts=[a * 10_000 for a in acres], xs=[0, 100, 200, 300, 400], acres=acres)
    cfg = _cfg(min_peers=1)
    stats = valuation.peer_stats(clean.iloc[[0]], valuation.build_peer_pool(clean, cfg), cfg)
    assert stats["comp_n"].iloc[0] == 2
