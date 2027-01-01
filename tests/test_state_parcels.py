"""Offline tests for statewide parcel downloads (D41): the download itself, the
normalizer and its audit, per-source config overrides, and a whole synthetic Wisconsin
county. A fake ArcGIS server stands in for the network. All names are made up."""

from __future__ import annotations

import copy
import json
import re

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import box, mapping

from parcels import enrich as enrich_mod
from parcels import (
    export_csv,
    fetch,
    filters,
    outreach,
    parcel_normalize,
    scoring,
    summary,
    ui_model,
)
from parcels.config import resolve_county
from test_byo_county import _fixtures, _sq

UTM = 26914


class _Resp:
    def __init__(self, body, status=200):
        self.status_code, self._body = status, body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise fetch.requests.HTTPError(str(self.status_code))

    def json(self):
        return self._body


class _Layer:
    """A small ArcGIS layer: count queries, id paging, and a page-size limit."""

    def __init__(self, rows, max_page=1000, claim=None, error=None, hide=0):
        self.hide = hide      # ids the id list leaves out
        self.rows, self.max_page, self.claim, self.error = rows, max_page, claim, error
        self.wheres = []

    def get(self, url, params=None, timeout=None):
        self.wheres.append(params["where"])
        if self.error:
            return _Resp({"error": self.error})
        if params.get("returnCountOnly"):
            return _Resp({"count": len(self.rows) if self.claim is None else self.claim})
        if params.get("returnIdsOnly"):
            return _Resp({"objectIds": [p["OBJECTID"] for p, _ in reversed(self.rows)][self.hide:]})
        n = params["resultRecordCount"]
        if n > self.max_page:
            return _Resp({"error": {"code": 500, "message": "too large"}})
        m = re.search(r"OBJECTID > (\d+)", params["where"])
        rest = [r for r in self.rows if r[0]["OBJECTID"] > (int(m.group(1)) if m else -1)]
        return _Resp({"features": [
            {"type": "Feature", "properties": p, "geometry": mapping(g)} for p, g in rest[:n]]})


def _rows(n):
    return [({"OBJECTID": i * 3, "A": str(i)}, box(i, 0, i + 1, 1)) for i in range(1, n + 1)]


def _get(layer, chunk=1000):
    return fetch.arcgis_fetch_where(layer, "http://x", "C = '049'", ["A"], "OBJECTID", chunk, 5)


def test_download_pages_by_id_and_shrinks_pages():
    layer = _Layer(_rows(7), max_page=2)
    out = _get(layer, chunk=8)
    assert list(out["A"]) == [str(i) for i in range(1, 8)] and out.crs.to_epsg() == 4326
    assert layer.wheres[-1] == "(C = '049') AND OBJECTID > 18"


def test_download_can_bound_each_page_by_id():
    """Florida's largest counties time out when a page has no first and last id (D56)."""
    def get(layer):
        return fetch.arcgis_fetch_where(layer, "http://x", "C = 1", ["A"], "OBJECTID", 3, 5, ids_first=True)

    layer = _Layer(_rows(7), max_page=3)
    assert list(get(layer)["A"]) == [str(i) for i in range(1, 8)]
    assert layer.wheres[2:] == ["((C = 1) AND OBJECTID > 2) AND OBJECTID <= 9",
                                "((C = 1) AND OBJECTID > 9) AND OBJECTID <= 18",
                                "((C = 1) AND OBJECTID > 18) AND OBJECTID <= 21"]
    with pytest.raises(RuntimeError, match="incomplete id list: got 6 of 7"):
        get(_Layer(_rows(7), hide=1))


@pytest.mark.parametrize("layer, message", [
    (_Layer(_rows(3), claim=5), "incomplete download: got 3 of 5"),
    (_Layer([]), "no parcels match"),
    (_Layer(_rows(1), error={"code": 400, "message": "bad where"}), "bad where"),
    (_Layer(_rows(1), max_page=0), "keeps failing"),
])
def test_download_never_passes_a_failure_off_as_data(layer, message):
    with pytest.raises(RuntimeError, match=message):
        _get(layer)


def _wi_row(i, pid, cls, aux=None, owner="EXAMPLE OWNER", mail="1 MAIN ST, MADISON, WI 53703",
            total="4000", land="4000", imp=None, market=None):
    return {"OBJECTID": i, "STATEID": f"049{pid}" if pid else None, "PARCELID": pid,
            "TAXPARCELID": None, "TAXROLLYEAR": "2025", "OWNERNME1": owner, "PSTLADRESS": mail,
            "SITEADRESS": None, "CNTASSDVALUE": total, "LNDVALUE": land, "IMPVALUE": imp,
            "ESTFMKVALUE": market, "PROPCLASS": cls, "AUXCLASS": aux, "ASSDACRES": "40"}


def test_normalize_wisconsin_rows_and_audit(scoring_cfg):
    rows = [
        _wi_row(1, "A", "4"),
        _wi_row(2, "B", "4,5M", "W6", mail="9 OAK AVE CHICAGO IL 60601-1234"),
        _wi_row(3, "C", "1", total="150000", land="50000", market="n/a", mail="PO BOX 5"),
        _wi_row(4, "row", None),
        _wi_row(5, "", None),
        _wi_row(6, "D", " ", "X2", total=None, land=None),
    ]
    raw = gpd.GeoDataFrame(rows, geometry=[box(i, 0, i + 1, 1) for i in range(6)], crs=4326)
    out, audit = parcel_normalize.normalize(raw, scoring_cfg["fetch"]["parcels_wi"]["normalize"])
    assert list(out["PARCELID"]) == ["A", "B", "C", "D"]
    assert list(out["LAND_CLASS"]) == ["4", "4,5M,W6", "1", "X2"]
    assert list(out["IMPVALUE"][:3]) == [0, 0, 100000] and pd.isna(out["IMPVALUE"][3])
    assert list(out["MAIL_ST"]) == ["WI", "IL", None, "WI"]
    assert out["MAIL_ZIP"][1] == "60601-1234"
    assert audit["dropped_non_parcels"] == 2 and audit["rows_out"] == 4
    assert audit["unreadable_numbers"] == {"ESTFMKVALUE": 1}
    assert audit["filled_by_difference"] == {"IMPVALUE": 3}
    assert audit["null_counts"]["ESTFMKVALUE"] == 4
    assert raw["IMPVALUE"].isna().all()      # input untouched


def test_normalize_rejects_unknown_step():
    g = gpd.GeoDataFrame({"A": [1]}, geometry=[box(0, 0, 1, 1)], crs=4326)
    with pytest.raises(ValueError, match="unknown normalize steps"):
        parcel_normalize.normalize(g, {"guess": {}})


def test_overrides_touch_only_their_own_state(scoring_cfg):
    before = copy.deepcopy(scoring_cfg)
    wi, _ = resolve_county(scoring_cfg, "55049", root=None)
    assert wi["filters"]["use_codes"] == ["1", "4", "5", "5M", "6"]
    assert wi["field_map"]["wisconsin"]["tax_year"]["value"] == wi["fetch"]["parcels_wi"]["vintage"]
    for fips in ("48257", "48467", "40109"):          # Kaufman, Van Zandt, Oklahoma (own file)
        other, _ = resolve_county(scoring_cfg, fips, root=None)
        for key in ("filters", "exclusions", "staleness", "scoring"):
            assert json.dumps(other[key]) == json.dumps(before[key])
        assert other["ui"]["flag_glossary"] == before["ui"]["flag_glossary"]
    assert scoring_cfg == before


def test_missing_market_value_rule_is_opt_in(scoring_cfg):
    df = pd.DataFrame({"stat_land_use": ["4", "4", "4"], "mkt_value": [None, None, 100000.0],
                       "imp_value": [0.0, 500.0, 5000.0]})
    wi, _ = resolve_county(scoring_cfg, "55049", root=None)
    assert list(filters.use_filter(df, wi)[0]) == [True, False, True]
    df["stat_land_use"] = "D1"
    tx, _ = resolve_county(scoring_cfg, "48257", root=None)
    assert list(filters.use_filter(df, tx)[0]) == [False, False, True]


@pytest.mark.e2e
def test_wisconsin_county_end_to_end(tmp_path, scoring_cfg, monkeypatch):
    """First fetch of a county through export, starting with no parcel file on disk."""
    _fixtures(tmp_path)      # roads, places, tracts, DEM and flood layers around one spot
    for base in ("data/raw", "data/interim"):
        (tmp_path / base / "40109").rename(tmp_path / base / "55049")
    for f in (tmp_path / "data/raw/55049/parcels").iterdir():
        f.unlink()
    cx, cy = gpd.GeoSeries.from_xy([-97.40], [35.55], crs=4326).to_crs(UTM).iloc[0].coords[0]
    shapes = gpd.GeoSeries([_sq(cx + 600 * i, cy) for i in range(5)], crs=UTM).to_crs(4326)
    rows = [
        _wi_row(1, "FARM", "4,5", mail="9 OAK AVE CHICAGO IL 60601"),
        _wi_row(2, "FOREST", "6", total="200000", land="200000", imp="0", market="210000"),
        _wi_row(3, "HOUSE", "1", total="300000", land="50000", imp="250000", market="310000"),
        _wi_row(4, "STATELAND", "4", "X2"),
        _wi_row(5, "MANAGED", None, "W6", total=None, land=None),
    ]
    layer = _Layer(list(zip(rows, shapes)))
    monkeypatch.setattr(fetch, "_session", lambda c: layer)
    monkeypatch.setattr(fetch, "_county_name", lambda *a, **k: "Iowa County, WI")
    monkeypatch.setattr(fetch, "_source_steps", lambda *a, **k: {
        n: (lambda b: (1, "fixture")) for n in fetch._FULL_ORDER})

    cfg, fips = resolve_county(scoring_cfg, "55049", root=tmp_path)
    assert str(cfg["crs"]["working"]).startswith("unresolved")
    stats = fetch.run_fetch(cfg, tmp_path, fips)
    assert stats["ok"] == stats["total"], stats["sources"]
    assert layer.wheres[0] == "PARCELFIPS = '049'"
    assert cfg["crs"]["working"] == UTM and cfg["project"]["county_name"] == "Iowa County, WI"

    funnel, _, _ = filters.run_filter(cfg, tmp_path)
    left = {s["stage"]: s["remaining"] for s in funnel}
    assert left == {"total": 5, "use_filter": 3, "acreage": 3, "excl_flood": 3,
                    "excl_frontage": 3, "excl_gov": 2}
    enrich_mod.run_enrich(cfg, tmp_path)
    scoring.run_score(cfg, tmp_path)
    scored = gpd.read_parquet(tmp_path / "data/interim/55049/scored.parquet").set_index("prop_id")
    farm, forest = scored.loc["049FARM"], scored.loc["049FOREST"]
    assert {"value_suspect", "no_comps"} <= set(farm["flags"].split(";"))
    assert pd.isna(farm["mkt_value"]) and pd.isna(farm["offer_low"]) and farm["out_of_state"]
    assert "value_suspect" not in forest["flags"] and forest["offer_low"] == 63000
    path, n = export_csv.run_export_csv(cfg, tmp_path)
    assert n == 2 and "MADISON" not in path.read_text()
    _, s = summary.run_summary(cfg, tmp_path)
    text = " ".join(s["notes"])
    assert "publishes no market value" in text and "StratMap" not in text

    # a second fetch reuses the file; --force downloads again
    calls = len(layer.wheres)
    fetch.run_fetch(cfg, tmp_path, fips)
    assert len(layer.wheres) == calls
    fetch.run_fetch(cfg, tmp_path, fips, force=True)
    assert len(layer.wheres) > calls


def test_county_without_usable_values_is_refused(scoring_cfg):
    """All-zero improvements would make every house look vacant; stop instead."""
    spec = scoring_cfg["fetch"]["parcels_nc"]["normalize"]
    base = {"parno": ["1", "2"], "parval": [50000.0, 90000.0], "landval": [50000.0, 40000.0],
            "gisacres": [20.0, 30.0], "transfdate": [1735689600000, 1777507200000]}
    shapes = [box(i, 0, i + 1, 1) for i in range(2)]
    good = gpd.GeoDataFrame({**base, "improvval": [0.0, 50000.0]}, geometry=shapes, crs=4326)
    out, _ = parcel_normalize.normalize(good, spec)
    assert list(out["DATA_YEAR"]) == [2026, 2026]
    for improvements in ([0.0, 0.0], [None, None]):
        with pytest.raises(ValueError, match="no usable improvval"):
            parcel_normalize.normalize(good.assign(improvval=improvements), spec)


def test_montana_is_asked_for_by_county_name(tmp_path, scoring_cfg, monkeypatch):
    row = {"OBJECTID": 1, "PARCELID": "G1", "AssessmentCode": "1", "OwnerName": "EXAMPLE OWNER",
           "OwnerState": "WY", "AddressLine1": None, "PropType": "Vacant Land", "TotalValue": 9000,
           "TotalLandValue": 9000, "TotalBuildingValue": 0, "TotalAcres": 40.0, "TaxYear": 2026}
    house = {**row, "OBJECTID": 2, "PARCELID": "G2", "PropType": "Improved Property",
             "TotalValue": 500000, "TotalBuildingValue": 400000}
    layer = _Layer([(row, box(-111, 45, -110.99, 45.01)), (house, box(-111.1, 45, -111.09, 45.01))])
    monkeypatch.setattr(fetch, "_county_name", lambda *a, **k: "Lewis and Clark County, MT")
    cfg, fips = resolve_county(scoring_cfg, "30049", root=tmp_path)
    n, _ = fetch._fetch_parcels(layer, cfg, tmp_path, fips, 5, False)
    assert n == 2 and layer.wheres[0] == "CountyName = 'Lewis and Clark'"
    asked = " ".join(cfg["fetch"]["parcels_mt"]["out_fields"])
    assert "OwnerAddress" not in asked and "OwnerZip" not in asked


def test_montana_mailing_list_is_blocked(tmp_path, scoring_cfg):
    mt, _ = resolve_county(scoring_cfg, "30031", root=tmp_path)
    for build in (outreach.run_export_mailing, outreach.mailing_list_bytes):
        with pytest.raises(outreach.OutreachBlocked, match="Montana"):
            build(mt, tmp_path)
    assert not (tmp_path / "out").exists()
    for fips in ("48257", "55049", "37101"):
        assert outreach.blocked_reason(resolve_county(scoring_cfg, fips, root=None)[0]) is None


def test_dashboard_lists_every_county_in_the_new_states(tmp_path, scoring_cfg):
    names = {o.fips: o.name for o in ui_model.list_counties(scoring_cfg, tmp_path)}
    assert len(names) == 254 + 72 + 56 + 100 + 14 + 8 + 14 + 67
    assert names["55049"] == "Iowa County, WI" and names["48257"] == "Kaufman County, TX"
    assert {f[:2] for f in names} == set(scoring_cfg["parcels"]["state_sources"])
