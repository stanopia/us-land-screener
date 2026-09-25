"""Offline tests for the per-county working-CRS rule + home-state abbr (P5-M2a, D37).

TX is pinned to 32138 via crs.state_working and must never read the filesystem for
its CRS (the byte-identical invariant); non-TX auto-resolves a NAD83 UTM zone from
the parcel extent, or returns a loud "unresolved" sentinel (never None) when it
can't. Runs under the socket block (estimate_utm_crs is offline)."""

from __future__ import annotations

import copy

import geopandas as gpd
import pytest
from shapely.geometry import Point, box

from parcels import config, io
from parcels.config import load_state_abbrs, resolve_county


def _ok_parcels(helpers, tmp_path, fips="40109", crs=4326):
    # a small polygon near Oklahoma City (-97.40, 35.55) -> NAD83 UTM 14N = EPSG:26914
    g = gpd.GeoDataFrame({"Prop_ID": ["1"]}, geometry=[box(-97.41, 35.54, -97.39, 35.56)], crs=4326)
    if crs != 4326:
        g = g.to_crs(crs) if crs else g.set_crs(None, allow_override=True)
    helpers["write_shp"](g, tmp_path / f"data/raw/{fips}/parcels/p.shp", crs=(crs is not False))
    return g


def test_tx_pinned_to_state_working_without_disk(scoring_cfg, tmp_path, monkeypatch):
    # TX resolves 32138 from crs.state_working before ANY filesystem read -> even if the
    # parcels dir read would explode, TX is unaffected (byte-identical invariant).
    monkeypatch.setattr(io, "discover", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    r, _ = resolve_county(scoring_cfg, "48257", root=tmp_path)
    assert r["crs"]["working"] == 32138 and r["crs"]["working_basis"] == "crs.state_working"
    r2, _ = resolve_county(scoring_cfg, "48467", root=tmp_path)   # every TX county, not just Kaufman
    assert r2["crs"]["working"] == 32138


def test_auto_utm_from_parcel_extent(scoring_cfg, tmp_path, helpers):
    _ok_parcels(helpers, tmp_path)
    r, _ = resolve_county(scoring_cfg, "40109", root=tmp_path)
    assert r["crs"]["working"] == 26914 and r["crs"]["working_basis"].startswith("utm_auto")
    assert r["project"]["state_abbr"] == "OK"


def test_county_working_beats_auto(scoring_cfg, tmp_path, helpers):
    _ok_parcels(helpers, tmp_path)
    cfg = copy.deepcopy(scoring_cfg)
    cfg["crs"]["county_working"] = {"40109": 32614}
    r, _ = resolve_county(cfg, "40109", root=tmp_path)
    assert r["crs"]["working"] == 32614 and r["crs"]["working_basis"] == "crs.county_working"


def test_explicit_int_working_applies_to_all(scoring_cfg, tmp_path):
    cfg = copy.deepcopy(scoring_cfg)
    cfg["crs"]["working"] = 26915
    r, _ = resolve_county(cfg, "40109", root=tmp_path)
    assert r["crs"]["working"] == 26915 and r["crs"]["working_basis"] == "config crs.working"


def test_unresolved_is_loud_sentinel_not_none(scoring_cfg, tmp_path, helpers):
    r, _ = resolve_county(scoring_cfg, "06037", root=None)   # no workspace root
    assert isinstance(r["crs"]["working"], str) and r["crs"]["working"].startswith("unresolved")
    with pytest.raises(Exception):   # downstream to_crs rejects the sentinel (never a silent no-op)
        gpd.GeoSeries([Point(0, 0)], crs=r["crs"]["working"])
    _ok_parcels(helpers, tmp_path, fips="06037", crs=False)   # parcels present but no CRS
    r2, _ = resolve_county(scoring_cfg, "06037", root=tmp_path)
    assert "no CRS" in r2["crs"]["working"]


def test_state_abbr_map():
    m = load_state_abbrs()
    assert len(m) == 56 and all(len(v) == 2 and v.isupper() for v in m.values())
    for fips, abbr in [("48257", "TX"), ("40109", "OK"), ("06037", "CA"), ("11001", "DC")]:
        assert m[fips[:2]] == abbr


def test_validate_crs_accepts_and_rejects():
    config.validate_crs({"crs": {"working": "auto", "state_working": {"48": 32138}, "utm_datum": "NAD83"}})
    config.validate_crs({"crs": {"working": 26914}})
    config.validate_crs({"project": {}})   # no crs block -> no-op
    with pytest.raises(ValueError, match="crs.working"):
        config.validate_crs({"crs": {"working": "utm"}})
    with pytest.raises(ValueError, match="utm_datum"):
        config.validate_crs({"crs": {"working": "auto"}})
    with pytest.raises(ValueError, match="state_working"):
        config.validate_crs({"crs": {"working": "auto", "utm_datum": "NAD83",
                                     "state_working": {"48": "32138"}}})
