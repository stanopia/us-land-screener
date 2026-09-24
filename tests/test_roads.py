"""Offline tests for the road-source seam (P5-M1, D36): source selection, the
per-source frontage/major subsets (TxDOT's is the byte-identical legacy `isin`),
and load_roads raising on a source/schema mismatch. No network."""

from __future__ import annotations

import geopandas as gpd
import pytest
from shapely.geometry import LineString

from parcels import io, roads
from parcels.config import resolve_county


def _roads_cfg(source="auto", state="48"):
    return {
        "project": {"state_fips": state},
        "raw": {"roads": {"dir": "data/raw/{}/roads".format(state), "glob": ["*.shp"]}},
        "roads": {
            "source": source, "state_sources": {"48": "txdot"}, "default_source": "tiger",
            "sources": {
                "txdot": {"label": "TxDOT", "fetch_kind": "arcgis", "fetch_key": "roads",
                          "frontage_field": None, "frontage_values": [],
                          "major_field": "HSYS", "major_values": ["IH", "US", "SH", "FM"],
                          "name_field": "HWY"},
                "tiger": {"label": "TIGER 2024", "fetch_kind": "tiger", "fetch_key": "tiger_roads",
                          "frontage_field": "MTFCC",
                          "frontage_values": ["S1100", "S1200", "S1400", "S1630", "S1640"],
                          "major_field": "MTFCC", "major_values": ["S1100", "S1200"],
                          "name_field": "FULLNAME"},
            },
        },
    }


def _lines(values, field):
    return gpd.GeoDataFrame(
        {field: values, "name": [f"r{i}" for i in range(len(values))]},
        geometry=[LineString([(i, 0), (i, 1)]) for i in range(len(values))], crs=32138,
    )


def test_resolve_source_auto_by_state_and_overrides():
    assert roads.resolve_source(_roads_cfg(state="48")) == "txdot"
    assert roads.resolve_source(_roads_cfg(state="40")) == "tiger"      # non-TX default
    assert roads.resolve_source(_roads_cfg(source="tiger", state="48")) == "tiger"  # explicit
    with pytest.raises(ValueError, match="not defined"):
        roads.resolve_source(_roads_cfg(source="bogus"))
    cfg = _roads_cfg()
    cfg["project"] = {}
    with pytest.raises(ValueError, match="state_fips"):
        roads.resolve_source(cfg)


def test_shipped_config_kaufman_txdot_legacy(scoring_cfg):
    tx, _ = resolve_county(scoring_cfg, "48257", root=None)
    sp = roads.spec(tx)
    assert sp["name"] == "txdot"
    assert sp["major_field"] == "HSYS" and sp["major_values"] == ["IH", "US", "SH", "FM"]
    assert sp["name_field"] == "HWY" and sp["frontage_field"] is None
    ok, _ = resolve_county(scoring_cfg, "40109", root=None)   # Oklahoma County -> TIGER
    assert roads.spec(ok)["name"] == "tiger"


def test_major_subset_matches_legacy_isin_and_frontage_passthrough():
    df = _lines(["IH", "LS", "FM", "CR", "US"], "HSYS")
    sp = roads.spec(_roads_cfg(source="txdot"))
    assert roads.major_subset(df, sp).equals(df[df["HSYS"].isin(["IH", "US", "SH", "FM"])])
    assert roads.frontage_subset(df, sp) is df           # null frontage_field -> every centerline


def test_tiger_subsets_drop_nonvehicular():
    df = _lines(["S1100", "S1200", "S1400", "S1710", "S1820"], "MTFCC")
    sp = roads.spec(_roads_cfg(source="tiger", state="40"))
    assert len(roads.major_subset(df, sp)) == 2           # primary + secondary
    assert len(roads.frontage_subset(df, sp)) == 3        # walkway + bike path excluded


def test_required_and_missing_fields():
    tiger = roads.spec(_roads_cfg(source="tiger", state="40"))
    assert roads.required_fields(tiger) == ["MTFCC", "FULLNAME"]   # major_field dedups with frontage
    assert roads.missing_fields(["HSYS", "HWY"], tiger) == ["MTFCC", "FULLNAME"]


def test_load_roads_source_mismatch_raises(tmp_path, helpers):
    # a TxDOT-schema layer with roads.source=tiger -> DataError naming the missing cols
    d = tmp_path / "data/raw/40/roads"
    helpers["write_shp"](_lines(["IH", "US"], "HSYS").rename(columns={"name": "HWY"}), d / "roads.shp")
    cfg = _roads_cfg(source="tiger", state="40")
    with pytest.raises(io.DataError, match="MTFCC"):
        roads.load_roads(cfg, tmp_path, 32138)
    # matching schema loads and reprojects
    helpers["write_shp"](_lines(["S1100", "S1400"], "MTFCC").rename(columns={"name": "FULLNAME"}),
                         d / "roads.shp")
    got = roads.load_roads(cfg, tmp_path, 4326)
    assert "MTFCC" in got.columns and str(got.crs).endswith("4326")
