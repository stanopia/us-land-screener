"""Offline tests for Vermont parcel downloads (D53). All names and parcels are made up."""

from __future__ import annotations

import json

import pandas as pd
from shapely.geometry import box

from parcels import fetch, filters, parcel_normalize, parcel_source, summary
from parcels.config import resolve_county
from test_state_parcels import _Layer


def test_every_town_is_listed_once():
    towns = fetch.town_counties()
    for state, n_counties, n_towns in (("50", 14, 256),):
        lists = [v for f, v in towns.items() if f[:2] == state]
        names = [t for v in lists for t in v]
        assert len(lists) == n_counties and len(names) == len(set(names)) == n_towns


def test_summary_names_towns_without_values(tmp_path):
    d = tmp_path / "p"
    d.mkdir()
    (d / parcel_normalize.AUDIT_NAME).write_text(json.dumps({"groups_without_values": ["Bozrah"]}), encoding="utf-8")
    assert summary.parcel_audit({"raw": {"parcels": {"dir": "p"}}}, tmp_path) == {
        "groups_without_values": ["Bozrah"]}
    assert summary.parcel_audit({}, tmp_path) == {}


def test_vermont_town_that_does_not_split_values(tmp_path, scoring_cfg):
    """Zero land and zero buildings on a valued parcel means no split, not an empty lot."""
    def row(i, town, cat, real, land, imp, ptype="PARCEL", span="x"):
        return {"OBJECTID": i, "SPAN": f"{i}" if span else None, "PARCID": None, "PROPTYPE": ptype,
                "TOWN": town, "GLYEAR": 2025, "OWNER1": "EXAMPLE OWNER", "ADDRGL1": None, "ADDRGL2": None,
                "CITYGL": None, "STGL": "NH", "ZIPGL": None, "E911ADDR": None, "CAT": cat,
                "ACRESGL": 20.0, "REAL_FLV": real, "LAND_LV": land, "IMPRV_LV": imp}
    rows = [row(1, "PUTNEY", "W", 80000, 80000, 0), row(2, "PUTNEY", "M", 90000, 50000, 40000),
            row(3, "GUILFORD", "M", 70000, 0, 0), row(4, "PUTNEY", None, None, None, None, "ROW_ROAD"),
            row(5, "PUTNEY", None, None, None, None, span=None), row(6, "PUTNEY", "R2", 60000, 60000, 0),
            row(7, "DOVER", "M", 50000, 0, 0), row(8, "DOVER", "R1", 50000, 20000, 30000)]
    layer = _Layer([(r, box(-72.5 + i / 100, 43, -72.495 + i / 100, 43.005)) for i, r in enumerate(rows)])
    cfg, fips = resolve_county(scoring_cfg, "50025", root=tmp_path)
    fetch._fetch_parcels(layer, cfg, tmp_path, fips, 5, False)
    audit = summary.parcel_audit(cfg, tmp_path)
    assert audit["dropped_non_parcels"] == 2 and audit["groups_without_values"] == ["Guilford"]
    assert audit["groups_mostly_without"] == ["Dover"]
    df = parcel_source.load_parcels(cfg, tmp_path, 26918)
    assert pd.isna(df["imp_value"][2]) and df["mkt_value"][2] == 70000
    assert list(df["prop_id"][filters.use_filter(df, cfg)[0]]) == ["1"]
