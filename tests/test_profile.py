"""Offline tests for profile null-rate + field-map logic."""

from __future__ import annotations

import pandas as pd

from parcels import profile


def test_is_null_text_and_numeric():
    s = pd.Series(["A", None, "", "   "])
    assert profile.is_null(s).tolist() == [False, True, True, True]
    f = pd.Series([100.0, None, 0.0, 5.0])
    # 0.0 is a real value, not null
    assert profile.is_null(f).tolist() == [False, True, False, False]


def test_null_rate_table_counts():
    df = pd.DataFrame({"LU": ["A1", "", "D2", None], "MKT": [10.0, 0.0, None, 5.0]})
    fm = {"stat_land_use": "LU", "mkt_value": "MKT"}
    tbl = profile.null_rate_table(df, fm, ["stat_land_use", "mkt_value"]).set_index("field")
    assert tbl.loc["stat_land_use", "nulls"] == 2  # "" and None
    assert tbl.loc["mkt_value", "nulls"] == 1
    assert tbl.loc["mkt_value", "zeros"] == 1
    assert tbl.loc["mkt_value", "usable"] == 2


def _parcels(fmkey="pm"):
    # a minimal parcels-source block so parcel_source.spec/field_map resolve (P5-M2b)
    return {"source": "s", "default_source": "s",
            "sources": {"s": {"label": "Src", "fetch": None, "field_map": fmkey}}}


def test_unmapped_fields():
    cfg = {
        "profile": {
            "id_field": "prop_id",
            "vintage_field": "tax_year",
            "null_rate_fields": ["owner_name"],
        },
        "parcels": _parcels("pm"),
        "field_map": {"pm": {}},
    }
    assert set(profile.unmapped_fields(cfg)) == {"prop_id", "tax_year", "owner_name"}
    cfg["field_map"]["pm"] = {"prop_id": "P", "tax_year": "T", "owner_name": "O"}
    assert profile.unmapped_fields(cfg) == []
    cfg["field_map"]["pm"] = {"prop_id": "P", "tax_year": {"value": 2024}, "owner_name": "O"}
    assert profile.unmapped_fields(cfg) == []   # a constant counts as mapped


def test_missing_source_columns():
    fm = {"prop_id": "P", "owner_name": "NOPE"}
    assert profile.missing_source_columns(fm, ["P", "X"]) == [("owner_name", "NOPE")]


def test_token_counts_splits_and_counts_blank():
    s = pd.Series(["A1,A4", "A1", "", "E1,E4", None])
    vc = profile.token_counts(s)
    assert vc["A1"] == 2
    assert vc["A4"] == 1
    assert vc["(blank)"] == 2  # "" and None


def _cfg():
    return {
        "profile": {
            "source": "parcels",
            "id_field": "prop_id",
            "vintage_field": "tax_year",
            "null_rate_fields": ["owner_name", "mkt_value"],
            "schema_dump": {"sample_values": 3, "top_values": 5},
        },
        "parcels": _parcels("stratmap"),
        "field_map": {"stratmap": {}},
        "raw": {
            "parcels": {"kind": "vector", "dir": "data/raw/parcels", "glob": "*.shp", "layer": None}
        },
        "exclusions": {"flood": {"sfha_field": "SFHA_TF"}},
    }


def test_run_profile_bootstrap_then_complete(tmp_path, tiny_gdf, helpers):
    helpers["write_shp"](tiny_gdf, tmp_path / "data/raw/parcels/p.shp")
    cfg = _cfg()
    # empty map -> bootstrap, exit 1
    code, text = profile.run_profile(cfg, tmp_path, source=None, rows=None, schema=False)
    assert code == 1
    assert "incomplete" in text and "OWNER" in text  # schema dump shows the raw column
    assert "parcel source: s" in text                # the added source line (P5-M2b)
    # complete map -> exit 0 with table
    cfg["field_map"]["stratmap"] = {
        "prop_id": "PROP_ID",
        "tax_year": "TAX_YEAR",
        "owner_name": "OWNER",
        "mkt_value": "MKT_VAL",
    }
    code, text = profile.run_profile(cfg, tmp_path, source=None, rows=None, schema=False)
    assert code == 0
    assert "parcel count: 4" in text
    assert "owner_name" in text and "mkt_value" in text
