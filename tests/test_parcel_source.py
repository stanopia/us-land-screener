"""Offline tests for the parcel-source seam (P5-M2b, D38): source selection, the
per-source field_map (rename / null / constant / numeric-check), the byte-identical
read contract for StratMap, and load_parcels on a real synthetic file incl. .gpkg."""

from __future__ import annotations

import geopandas as gpd
import pytest
from shapely.geometry import box

from parcels import io, parcel_source
from parcels.config import resolve_county

FIELDS = ["prop_id", "geo_id", "owner_name", "mail_city", "mail_state", "mail_addr", "mail_line1",
          "mail_line2", "mail_zip", "situs", "stat_land_use", "mkt_value", "land_value",
          "imp_value", "legal_acres", "date_acq", "tax_year"]


def _cfg(source="auto", state="48"):
    return {
        "project": {"state_fips": state},
        "raw": {"parcels": {"dir": f"data/raw/{state}/parcels", "glob": ["*.shp", "*.gpkg"]}},
        "parcels": {
            "source": source, "state_sources": {"48": "stratmap"}, "default_source": "file",
            "fields": FIELDS, "required_fields": ["prop_id", "owner_name", "mkt_value", "imp_value",
                                                  "tax_year"],
            "numeric_fields": ["mkt_value", "land_value", "imp_value", "legal_acres", "tax_year"],
            "sources": {
                "stratmap": {"label": "StratMap", "fetch": "parcels", "field_map": "stratmap"},
                "file": {"label": "BYO file", "fetch": None, "field_map": "file"}},
        },
        "field_map": {"stratmap": {f: f.upper() for f in FIELDS},
                      "file": {f: None for f in FIELDS}},
    }


def test_resolve_source_auto_and_overrides():
    assert parcel_source.resolve_source(_cfg(state="48")) == "stratmap"
    assert parcel_source.resolve_source(_cfg(state="40")) == "file"
    assert parcel_source.resolve_source(_cfg(source="file", state="48")) == "file"
    with pytest.raises(ValueError, match="not defined"):
        parcel_source.resolve_source(_cfg(source="bogus"))
    cfg = _cfg()
    cfg["project"] = {}
    with pytest.raises(ValueError, match="state_fips"):
        parcel_source.resolve_source(cfg)


def test_shipped_config_source_per_state(scoring_cfg):
    tx, _ = resolve_county(scoring_cfg, "48257", root=None)
    assert parcel_source.spec(tx)["name"] == "stratmap"
    assert parcel_source.field_map(tx)["prop_id"] == "Prop_ID"
    ok, _ = resolve_county(scoring_cfg, "40109", root=None)
    assert parcel_source.spec(ok)["name"] == "file"


def test_mapped_columns_is_byte_identical_read_contract(scoring_cfg):
    fm = scoring_cfg["field_map"]["stratmap"]
    assert parcel_source.mapped_columns(fm) == list(fm.values())   # StratMap: exactly today's list


def _src(cols):
    return gpd.GeoDataFrame({**cols}, geometry=[box(0, 0, 1, 1)], crs=32138)


def test_apply_field_map_rename_null_const():
    fm = {"prop_id": "PIN", "owner_name": "OWN", "mkt_value": "MKT", "imp_value": "IMP",
          "tax_year": {"value": 2024}, "stat_land_use": None}
    gdf = _src({"PIN": ["1"], "OWN": ["A"], "MKT": [100.0], "IMP": [0.0]})
    out = parcel_source.apply_field_map(gdf, fm, ["prop_id", "owner_name", "mkt_value", "imp_value",
                                                  "tax_year"], ["mkt_value", "imp_value", "tax_year"])
    assert out["prop_id"].iloc[0] == "1" and out["tax_year"].iloc[0] == 2024   # rename + const
    assert out["stat_land_use"].isna().all()                                    # null -> blank


def test_apply_field_map_errors():
    gdf = _src({"PIN": ["1"], "MKT": ["oops"]})
    # required owner_name unmapped
    with pytest.raises(ValueError, match="unmapped"):
        parcel_source.apply_field_map(gdf, {"prop_id": "PIN", "owner_name": None},
                                      ["prop_id", "owner_name"], [])
    # mapped column absent from the file
    with pytest.raises(ValueError, match="absent"):
        parcel_source.apply_field_map(gdf, {"prop_id": "PIN", "owner_name": "NOPE"},
                                      ["prop_id"], [])
    # numeric field is text -> not coerced, raises
    with pytest.raises(ValueError, match="not numeric"):
        parcel_source.apply_field_map(gdf, {"prop_id": "PIN", "mkt_value": "MKT"},
                                      ["prop_id"], ["mkt_value"])


def test_load_parcels_reprojects_and_maps(tmp_path, helpers):
    cfg = _cfg(source="file", state="40")
    cols = {f: f"c{i}" for i, f in enumerate(FIELDS)}   # short names (shp truncates >10 chars)
    cfg["field_map"]["file"] = cols
    data = {cols[f]: (["1"] if f in ("prop_id", "owner_name") else [1.0]) for f in FIELDS}
    g = gpd.GeoDataFrame(data, geometry=[box(-97.4, 35.5, -97.39, 35.51)], crs=4326)
    helpers["write_shp"](g, tmp_path / "data/raw/40/parcels/p.shp")
    out = parcel_source.load_parcels(cfg, tmp_path, to_crs=26914)
    assert "prop_id" in out.columns and str(out.crs).endswith("26914")


def test_load_parcels_source_mismatch_is_dataerror(tmp_path, helpers):
    cfg = _cfg(source="file", state="40")   # field_map.file all null -> required unmapped
    helpers["write_shp"](_src({"X": ["1"]}), tmp_path / "data/raw/40/parcels/p.shp")
    with pytest.raises(io.DataError, match="unmapped"):
        parcel_source.load_parcels(cfg, tmp_path, to_crs=26914)


def test_gpkg_named_layer_selectable(tmp_path):
    # a .gpkg whose layer isn't named like the file used to fail select_vector (D38 fix)
    g = gpd.GeoDataFrame({"PIN": ["1"]}, geometry=[box(0, 0, 1, 1)], crs=4326)
    p = tmp_path / "county.gpkg"
    g.to_file(p, layer="parcels_2025", driver="GPKG")
    layers = io._candidate_layers(p)
    assert "parcels_2025" in layers
    ref, _ = io.select_vector("parcels", [p], "parcels_2025")
    assert ref.layer == "parcels_2025"
