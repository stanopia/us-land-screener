"""Offline tests for the load-time scoring validation (D21): weights sum to 100
and the owner components equal weights.owner."""

from __future__ import annotations

import pytest

from parcels.config import (
    find_config,
    load_config,
    validate_parcels,
    validate_roads,
    validate_scoring,
)


def test_validate_skips_without_scoring():
    validate_scoring({"project": {}})  # no scoring block -> no-op (minimal test configs)


def test_validate_accepts_sum_100():
    validate_scoring({"scoring": {"weights": {"a": 60, "b": 40}}})  # no owner -> sum check only


def test_validate_rejects_bad_sum():
    with pytest.raises(ValueError, match="sum to 100"):
        validate_scoring({"scoring": {"weights": {"a": 60, "b": 30}}})


def test_validate_rejects_owner_mismatch():
    cfg = {"scoring": {"weights": {"owner": 6, "rest": 94},
                       "owner": {"out_of_state_pts": 6, "hold_pts": 4}}}  # 10 != 6
    with pytest.raises(ValueError, match="weights.owner"):
        validate_scoring(cfg)


def _roads_block():
    return {"source": "auto", "state_sources": {"48": "txdot"}, "default_source": "tiger",
            "sources": {
                "txdot": {"label": "T", "fetch_kind": "arcgis", "fetch_key": "roads",
                          "frontage_field": None, "frontage_values": [],
                          "major_field": "HSYS", "major_values": ["IH"], "name_field": "HWY"},
                "tiger": {"label": "G", "fetch_kind": "tiger", "fetch_key": "tiger_roads",
                          "frontage_field": "MTFCC", "frontage_values": ["S1100"],
                          "major_field": "MTFCC", "major_values": ["S1100"], "name_field": "FULLNAME"}}}


def test_validate_roads_skips_without_block():
    validate_roads({"project": {}})  # no roads block -> no-op


def test_validate_roads_rejects_retired_major_road_key():
    with pytest.raises(ValueError, match="enrich.major_road is retired"):
        validate_roads({"roads": _roads_block(), "enrich": {"major_road": {"prefix_field": "HSYS"}}})


def test_validate_roads_rejects_bad_default_and_frontage():
    bad = _roads_block()
    bad["default_source"] = "nope"
    with pytest.raises(ValueError, match="default_source"):
        validate_roads({"roads": bad})
    bad2 = _roads_block()
    bad2["sources"]["tiger"]["frontage_values"] = []   # frontage_field set but no values
    with pytest.raises(ValueError, match="frontage_values"):
        validate_roads({"roads": bad2})


def _parcels_cfg():
    fields = ["prop_id", "owner_name", "mkt_value", "imp_value", "tax_year"]
    return {
        "parcels": {"source": "auto", "state_sources": {"48": "stratmap"}, "default_source": "file",
                    "fields": fields, "required_fields": ["prop_id"], "numeric_fields": ["mkt_value"],
                    "sources": {
                        "stratmap": {"label": "S", "fetch": "parcels", "field_map": "stratmap"},
                        "file": {"label": "F", "fetch": None, "field_map": "file"}}},
        "field_map": {"stratmap": {f: f.upper() for f in fields},
                      "file": {f: None for f in fields}},
        "fetch": {"parcels": {}},
    }


def test_validate_parcels_skips_without_block():
    validate_parcels({"project": {}})


def test_validate_parcels_rejects_retired_and_malformed():
    cfg = _parcels_cfg()
    cfg["field_map"]["parcels"] = {}   # retired key
    with pytest.raises(ValueError, match="field_map.parcels is retired"):
        validate_parcels(cfg)
    bad = _parcels_cfg()
    bad["parcels"]["default_source"] = "nope"
    with pytest.raises(ValueError, match="default_source"):
        validate_parcels(bad)
    bad2 = _parcels_cfg()
    bad2["field_map"]["file"] = {"prop_id": None}   # keys != parcels.fields
    with pytest.raises(ValueError, match="keys must equal"):
        validate_parcels(bad2)


def test_shipped_config_passes_validation():
    # the real config.yaml must load without raising (weights sum 100, owner 6 == 6)
    load_config(find_config())
