"""M3 offline tests for the pure enrich helpers (D7/D8/D13, shape)."""

from __future__ import annotations

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import LineString, box

from parcels import enrich
from parcels import roads as roads_mod


def test_growth_series_zero_and_null_base_flagged():
    tg = pd.Series(["A", "B", "C", "D"])
    base = {"A": 100.0, "B": 0.0, "C": None, "D": 200.0}
    current = {"A": 125.0, "B": 50.0, "C": 60.0, "D": None}
    pct, no_base = enrich.growth_series(tg, base, current)
    # A: +25%; B: zero base -> 0 + flag; C: null base -> 0 + flag; D: null current -> 0 + flag
    assert pct.tolist() == [25.0, 0.0, 0.0, 0.0]
    assert no_base.tolist() == [False, True, True, True]


def test_owner_signal_d7_d13():
    cfg = {"owner": {"date_acq_usable": False}, "project": {"state_abbr": "TX"}}
    df = pd.DataFrame({"mail_state": ["TX", "CA", None, "  "]})
    out_of_state, hold_years, no_mail, no_acq = enrich.owner_signal(df, cfg)
    assert out_of_state.tolist() == [False, True, False, False]  # null/blank not out-of-state
    assert no_mail.tolist() == [False, False, True, True]  # null/blank -> no_mail_state (D7)
    assert bool((hold_years == 0).all()) and bool(no_acq.all())  # D13: hold 0 + no_acq_date all
    # home state is the county's (P5-M2a), not a hardcode: for OK, a TX address is out-of-state
    ok = enrich.owner_signal(df, {**cfg, "project": {"state_abbr": "OK"}})[0]
    assert ok.tolist() == [True, True, False, False]
    with pytest.raises(ValueError, match="state_abbr"):
        enrich.owner_signal(df, {"owner": {"date_acq_usable": False}, "project": {}})


def test_polsby_popper_square():
    g = gpd.GeoDataFrame(geometry=[box(0, 0, 100, 100)], crs=32138)
    pp = enrich.polsby_popper(g)
    assert abs(pp.iloc[0] - 3.14159265 / 4) < 0.01  # square -> pi/4 ~= 0.785


def test_merge_flags_sorted_and_deduped():
    existing = pd.Series(["imp_zero_fallback", "", "no_acq_date"])
    mask = pd.Series([True, True, False])
    out = enrich.merge_flags(existing, [(mask, "no_acq_date")])
    assert out == ["imp_zero_fallback;no_acq_date", "no_acq_date", "no_acq_date"]


# --- Phase 2: wetlands overlay (vegetated-only include filter) ---------------


def _wet_cfg(include=None, empty_missing=True):
    return {"enrich": {"wetlands": {
        "type_field": "WTYPE", "include_types": include, "empty_layer_is_missing": empty_missing,
    }}}


def _parcel():  # a 10x10 m parcel (area 100)
    return gpd.GeoDataFrame({"prop_id": ["1"]}, geometry=[box(0, 0, 10, 10)], crs=32138)


_TXDOT_SP = {"major_field": "HSYS", "major_values": ["IH", "US", "SH", "FM"], "name_field": "HWY"}
_TIGER_SP = {"major_field": "MTFCC", "major_values": ["S1100", "S1200"], "name_field": "FULLNAME"}


def test_nearest_major_road_source_agnostic():
    # a major highway far (y=1000) and a non-major local road near (y=20); the major
    # subset drops the local road so the nearest MAJOR is the highway — identically for
    # the TIGER and TxDOT schemas (same geometry -> same distance).
    parcel = _parcel()
    tiger = gpd.GeoDataFrame(
        {"MTFCC": ["S1200", "S1400"], "FULLNAME": ["US Hwy 175", "County Rd 1"]},
        geometry=[LineString([(0, 1000), (10, 1000)]), LineString([(0, 20), (10, 20)])], crs=32138)
    txdot = gpd.GeoDataFrame(
        {"HSYS": ["US", "CR"], "HWY": ["US0175", "CR100"]},
        geometry=[LineString([(0, 1000), (10, 1000)]), LineString([(0, 20), (10, 20)])], crs=32138)
    dt, nt = enrich.nearest_distance_and_name(
        parcel, roads_mod.major_subset(tiger, _TIGER_SP), _TIGER_SP["name_field"])
    dx, nx = enrich.nearest_distance_and_name(
        parcel, roads_mod.major_subset(txdot, _TXDOT_SP), _TXDOT_SP["name_field"])
    assert nt.iloc[0] == "US Hwy 175" and nx.iloc[0] == "US0175"   # local road excluded
    assert abs(dt.iloc[0] - dx.iloc[0]) < 1e-9                     # source-agnostic distance


def test_wetland_pct_overlap_share():
    surv = _parcel()
    wet = gpd.GeoDataFrame(
        {"WTYPE": ["Freshwater Emergent Wetland"]}, geometry=[box(0, 0, 3, 10)], crs=32138
    )  # covers 30% of the parcel
    s = enrich.wetland_pct(surv, wet, _wet_cfg(include=["Freshwater Emergent Wetland"]))
    assert abs(s.iloc[0] - 30.0) < 1e-6


def test_wetland_pct_include_filter_excludes_open_water():
    surv = _parcel()
    wet = gpd.GeoDataFrame({"WTYPE": ["Lake"]}, geometry=[box(0, 0, 5, 10)], crs=32138)
    s = enrich.wetland_pct(surv, wet, _wet_cfg(include=["Freshwater Emergent Wetland"]))
    assert s.iloc[0] == 0.0  # Lake excluded -> 0% vegetated wetland


def test_wetland_pct_missing_source_is_nan():
    s = enrich.wetland_pct(_parcel(), None, _wet_cfg())
    assert s.isna().all()


def test_wetland_pct_empty_layer_missing_vs_zero():
    surv = _parcel()
    empty = gpd.GeoDataFrame({"WTYPE": []}, geometry=[], crs=32138)
    assert enrich.wetland_pct(surv, empty, _wet_cfg(empty_missing=True)).isna().all()
    assert (enrich.wetland_pct(surv, empty, _wet_cfg(empty_missing=False)) == 0.0).all()


# --- Phase 2: canopy zonal mean (masks 254/255 only, 0 is valid) ------------


def _write_u8_tif(path, rows, crs="EPSG:32138", west=0.0, north=100.0, res=10.0):
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    arr = np.array(rows, dtype="uint8")
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        path, "w", driver="GTiff", height=arr.shape[0], width=arr.shape[1],
        count=1, dtype="uint8", crs=crs, transform=from_origin(west, north, res, res),
    ) as ds:
        ds.write(arr, 1)


def _canopy_parcel(crs="EPSG:32138"):
    return gpd.GeoDataFrame({"prop_id": ["1"]}, geometry=[box(1, 81, 19, 99)], crs=crs)


def test_compute_canopy_pct_mean(tmp_path):
    _write_u8_tif(tmp_path / "c.tif", [[20, 60], [60, 20]])  # mean 40 over the parcel
    s = enrich.compute_canopy_pct(_canopy_parcel(), [tmp_path / "c.tif"], "EPSG:32138", [254, 255])
    assert abs(s.iloc[0] - 40.0) < 1e-6


def test_compute_canopy_pct_zero_is_valid_not_nodata(tmp_path):
    _write_u8_tif(tmp_path / "z.tif", [[0, 0], [0, 0]])  # 0% canopy is valid data
    s = enrich.compute_canopy_pct(_canopy_parcel(), [tmp_path / "z.tif"], "EPSG:32138", [254, 255])
    assert s.iloc[0] == 0.0


def test_compute_canopy_pct_all_nodata_is_nan(tmp_path):
    _write_u8_tif(tmp_path / "n.tif", [[255, 255], [255, 255]])  # non-processing class
    s = enrich.compute_canopy_pct(_canopy_parcel(), [tmp_path / "n.tif"], "EPSG:32138", [254, 255])
    assert s.isna().all()


# --- Phase 2: soils (SSURGO aggregation + parcel overlay) --------------------


def test_aggregate_mu_ratings_weights_drops_notrated_and_gates():
    rules = {"septic": "SEP", "dwelling": "DWL"}
    rows = pd.DataFrame([
        {"mukey": "1", "comppct_r": "60", "mrulename": "SEP", "interphr": "1.0"},
        {"mukey": "1", "comppct_r": "40", "mrulename": "SEP", "interphr": "0.0"},
        {"mukey": "1", "comppct_r": "60", "mrulename": "DWL", "interphr": "1.0"},
        {"mukey": "1", "comppct_r": "40", "mrulename": "DWL", "interphr": None},   # Not rated -> dropped
        {"mukey": "2", "comppct_r": "100", "mrulename": "SEP", "interphr": None},  # all unrated -> NaN
    ])
    out = enrich.aggregate_mu_ratings(rows, rules, min_rated_comppct=50).set_index("mukey")
    assert abs(out.loc["1", "septic"] - 0.6) < 1e-9    # (1*60 + 0*40)/100
    assert abs(out.loc["1", "dwelling"] - 1.0) < 1e-9  # only the rated 60-comp counts
    assert pd.isna(out.loc["2", "septic"]) and pd.isna(out.loc["2", "dwelling"])


def test_soil_parcel_ratings_area_weight():
    surv = gpd.GeoDataFrame({"prop_id": ["1"]}, geometry=[box(0, 0, 10, 10)], crs=32138)
    mupoly = gpd.GeoDataFrame({"MUKEY": ["A", "B"]},
                              geometry=[box(0, 0, 5, 10), box(5, 0, 10, 10)], crs=32138)
    agg = pd.DataFrame({"mukey": ["A", "B"], "septic": [1.0, 0.0], "dwelling": [1.0, 0.0]})
    septic, dwelling, share = enrich.soil_parcel_ratings(surv, mupoly, agg, "MUKEY", 0.5)
    assert abs(septic.iloc[0] - 0.5) < 1e-9 and abs(share.iloc[0] - 1.0) < 1e-9


def test_soil_parcel_ratings_gate_below_min_share_is_nan():
    surv = gpd.GeoDataFrame({"prop_id": ["1"]}, geometry=[box(0, 0, 10, 10)], crs=32138)
    mupoly = gpd.GeoDataFrame({"MUKEY": ["A", "B"]},
                              geometry=[box(0, 0, 7, 10), box(7, 0, 10, 10)], crs=32138)
    agg = pd.DataFrame({"mukey": ["A", "B"], "septic": [float("nan"), 0.0],
                        "dwelling": [float("nan"), 0.0]})  # only MU B (30%) rated
    septic, _dwelling, share = enrich.soil_parcel_ratings(surv, mupoly, agg, "MUKEY", 0.5)
    assert pd.isna(septic.iloc[0]) and abs(share.iloc[0] - 0.3) < 1e-9
