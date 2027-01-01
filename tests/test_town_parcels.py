"""Offline tests for Vermont (D53), Massachusetts (D54), Connecticut (D55) and Florida (D56)
parcel downloads, and the note for land FEMA hasn't mapped (D54). All names and parcels are made up."""

from __future__ import annotations

import json
import zipfile

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import box

from parcels import acs, fetch, filters, parcel_normalize, parcel_source, summary
from parcels.config import resolve_county
from test_state_parcels import _Layer

ROLL = ["LOC_ID", "PROP_ID", "BLDG_VAL", "LAND_VAL", "OTHER_VAL", "TOTAL_VAL", "FY", "USE_CODE",
        "SITE_ADDR", "OWNER1", "OWN_ADDR", "OWN_CITY", "OWN_STATE", "OWN_ZIP"]


def _rec(loc, pid, use, land, bldg=0, other=0, owner="EXAMPLE OWNER", fy=2026):
    return dict(zip(ROLL, [loc, pid, bldg, land, other, land + bldg + other, fy, use, None, owner,
                           "1 MAIN ST", "ALBANY", "NY", "12207"]))


def test_every_town_is_listed_once():
    towns = fetch.town_counties()
    for state, n_counties, n_towns in (("25", 14, 351), ("09", 8, 169), ("50", 14, 256)):
        lists = [v for f, v in towns.items() if f[:2] == state]
        names = [t for v in lists for t in v]
        assert len(lists) == n_counties and len(names) == len(set(names)) == n_towns


def _ma_zip(path, town, rows, shapes):
    d = path / town
    d.mkdir(parents=True)
    polys = gpd.GeoDataFrame(shapes, columns=["LOC_ID", "POLY_TYPE", "geometry"], crs=26986)
    polys.to_file(d / "T1TaxPar_CY26.shp")
    gpd.GeoDataFrame(pd.DataFrame(rows), geometry=[box(0, 0, 1, 1)] * len(rows), crs=26986).to_file(
        d / "T1Assess_CY26.shp")          # leaves the .dbf the real zip has
    for ext in ("shp", "shx", "prj"):
        (d / f"T1Assess_CY26.{ext}").unlink()
    with zipfile.ZipFile(path / f"{town}.zip", "w") as z:
        for f in d.iterdir():
            z.write(f, f"{town}/{f.name}")
    return path / f"{town}.zip"


def _sq(i):
    return box(100000 + 900 * i, 900000, 100400 + 900 * i, 900400)


def test_massachusetts_county_from_town_zips(tmp_path, scoring_cfg, monkeypatch):
    src = tmp_path / "src"
    zips = {
        "M001_A": _ma_zip(src, "M001_A", [
            _rec("F1", "1", "130", 90000),
            _rec("F2", "2", "601B", 900),                                     # forest at use value
            _rec("F3", "3", "1300", 50000), _rec("F3", "4", "101", 60000, 200000),  # two records
            _rec("F9", "9", "130", 1),                                        # no shape
        ], [("F1", "FEE", _sq(0)), ("F2", "TAX", _sq(1)), ("F3", "FEE", _sq(2)),
            ("F4", "FEE", _sq(3)), ("R", "ROW", _sq(4))]),
        "M002_B": _ma_zip(src, "M002_B", [
            _rec("F5", "1", "717", 5000, 0, 800, fy=2025), _rec("F6", "2", "930", 70000)],
            [("F5", "FEE", _sq(5)), ("F6", "FEE", _sq(6))]),
    }
    monkeypatch.setattr(fetch, "town_counties", lambda: {"25011": list(zips)})
    monkeypatch.setattr(fetch, "_download", lambda sess, url, dest, timeout, force: (
        dest.parent.mkdir(parents=True, exist_ok=True),
        dest.write_bytes(zips[url.split("L3_SHP_")[1][:-4]].read_bytes())))
    cfg, fips = resolve_county(scoring_cfg, "25011", root=tmp_path)
    n, _ = fetch._fetch_parcels(None, cfg, tmp_path, fips, 5, False)
    assert n == 6
    assert not (tmp_path / "data/interim/25011/_dl_towns").exists()
    audit = summary.parcel_audit(cfg, tmp_path)
    assert audit["towns"] == 2 and audit["shapes_without_a_record"] == 1
    assert audit["records_without_a_shape"] == 1 and audit["shapes_with_several_records"] == 1
    assert audit["blanked"] == {"MKT_VALUE": 2}

    df = parcel_source.load_parcels(cfg, tmp_path, 26919).set_index("prop_id")
    assert df.loc["F1", "mkt_value"] == 90000 and df.loc["F1", "mail_state"] == "NY"
    assert pd.isna(df.loc["F2", "mkt_value"]) and df.loc["F2", "land_value"] == 900
    assert df.loc["F3", "stat_land_use"] == "101,130" and df.loc["F3", "imp_value"] == 200000
    assert df.loc["F3", "geo_id"] == "4"                 # the record with the highest value
    keep = filters.use_filter(df, cfg)[0]
    # F4 has no record, F5 has a farm building, F6 is exempt
    assert list(keep[keep].index) == ["F1", "F2"]


def test_a_missing_town_stops_the_county(tmp_path, scoring_cfg, monkeypatch):
    def gone(*a, **k):
        raise fetch.requests.HTTPError("404")
    monkeypatch.setattr(fetch, "_download", gone)
    cfg, fips = resolve_county(scoring_cfg, "25007", root=tmp_path)
    with pytest.raises(fetch.requests.HTTPError):
        fetch._fetch_parcels(None, cfg, tmp_path, fips, 5, False)
    assert not (tmp_path / "data/raw/25007/parcels").exists()


def _ct_row(i, town, use, desc, land=80000.0, bldg=0.0, out=0.0):
    return {"OBJECTID": i, "Town_Name": town, "CAMA_Link": f"1-{i}", "Parcel_ID": None, "Location": None,
            "Owner": "Current Owner", "Mailing_Address": None, "Mailing_City": None,
            "Mailing_State": "CT", "Mailing_Zip": None, "Appraised_Land": land,
            "Appraised_Building": bldg, "Appraised_Outbuilding": out, "Valuation_Year": 2023.0,
            "Land_Acres": 20.0, "State_Use": use, "State_Use_Description": desc}


def test_connecticut_land_classes_and_towns_without_values(tmp_path, scoring_cfg):
    rows = [
        _ct_row(1, "Lyme", "500", "Vacant Land", out=5000.0),
        _ct_row(2, "Lyme", "600", "Use Assessment", out=None),
        _ct_row(3, "Lyme", "903V", "Vacant"),                 # 9xx is exempt whatever it says
        _ct_row(4, "Lyme", "620E", "Forest - Exempt"),
        _ct_row(5, "Lyme", "4100", "SAND&GRAVL"),
        _ct_row(6, "Lyme", "100", "Residential", bldg=200000.0),
        _ct_row(7, "Lyme", "100", "Residential"),
        _ct_row(8, "Bozrah", "500", "Vacant Land", land=None, bldg=None, out=None),
    ]
    layer = _Layer([(r, box(-72 + i / 100, 41.4, -71.995 + i / 100, 41.405)) for i, r in enumerate(rows)])
    cfg, fips = resolve_county(scoring_cfg, "09011", root=tmp_path)
    fetch._fetch_parcels(layer, cfg, tmp_path, fips, 5, False)
    assert layer.wheres[0].startswith("Town_Name IN ('Bozrah', ") and "'Lyme'" in layer.wheres[0]
    audit = summary.parcel_audit(cfg, tmp_path)
    assert audit["groups_without_values"] == ["Bozrah"]
    assert audit["optional_part_blank"]["Appraised_Outbuilding"] == 1
    df = parcel_source.load_parcels(cfg, tmp_path, 26918)
    assert list(df["stat_land_use"].astype(object).where(df["stat_land_use"].notna(), None)) == ["Vacant land", "Farm or forest", "Exempt", "Exempt",
                                         "Other use", None, None, "Vacant land"]
    assert list(df["mkt_value"][:2]) == [85000, 80000] and pd.isna(df["mkt_value"][7])
    keep, fallback = filters.use_filter(df, cfg)
    assert list(df["prop_id"][keep]) == ["1-1", "1-2", "1-7"]
    assert list(df["prop_id"][fallback]) == ["1-7"]


def test_join_roll_keeps_one_whole_record():
    """Attributes come from one record, never mixed: a blank owner stays blank."""
    polys = gpd.GeoDataFrame({"K": ["a"]}, geometry=[box(0, 0, 1, 1)], crs=4326)
    roll = pd.DataFrame({"K": ["a", "a"], "ID": ["1", "2"], "V": [10, 90], "OWN": ["EXAMPLE", None],
                         "C": ["130", "1300"]})
    out, _ = parcel_normalize.join_roll(polys, roll, {
        "key": "K", "id": "ID", "first_by": "V", "sum": ["V"],
        "codes": {"U": {"from": "C", "regex": r"^(\d{3})"}}})
    assert pd.isna(out["OWN"][0]) and out["V"][0] == 100 and out["U"][0] == "130"


def test_connecticut_growth_matches_renumbered_tracts(tmp_path, scoring_cfg, monkeypatch):
    """From 2022 the Census lists Connecticut tracts under new county codes."""
    files = {2021: ["1400000US09011690100|100|1", "1400000US09001010100|7|1"],
             2024: ["1400000US09180690100|130|1", "1400000US09190010100|9|1", "1400000US25001010100|5|1"]}

    class R:
        encoding = "utf-8"

        def __init__(self, lines):
            self.lines = lines

        def raise_for_status(self):
            pass

        def iter_lines(self, decode_unicode):
            return iter(self.lines)

    monkeypatch.setattr(acs.requests, "get", lambda url, **k: R(files[int(url.split("/table")[0][-4:])]))
    cfg, _ = resolve_county(scoring_cfg, "09011", root=tmp_path)
    base, cur, *_ = acs.get_growth(cfg, tmp_path)
    assert base == {"09011690100": 100} and cur["09011690100"] == 130
    assert cfg["fetch"]["tiger_roads"]["url_template"].count("2021") == 2
    tx, _ = resolve_county(scoring_cfg, "48257", root=None)
    assert "match_by_tract_number_from" not in tx["acs"]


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


def test_florida_building_value_is_worked_out(tmp_path, scoring_cfg):
    def row(i, uc, jv, lnd, jvc=0, avc=0, pid=None):
        return {"OBJECTID": i, "PARCEL_ID": pid or str(i), "STATE_PAR_": None, "ASMNT_YR": 2026.0,
                "DOR_UC": uc, "JV": jv, "JV_CLASS_U": jvc, "AV_CLASS_U": avc, "LND_VAL": lnd,
                "OWN_NAME": "EXAMPLE OWNER", "OWN_ADDR1": None, "OWN_ADDR2": None, "OWN_CITY": None,
                "OWN_STATE": "GA", "OWN_ZIPCD": 31601.0, "PHY_ADDR1": None}
    rows = [row(1, "055", 133000.0, 13000.0, 133000.0, 13000.0),   # all farmland, no buildings
            row(2, "055", 71000.0, 11700.0, 58000.0, 8800.0),      # farm + 2,900 of land + 10,100 built
            row(3, "000", 50000.0, 50000.0), row(4, "001", 250000.0, 50000.0),
            row(5, "000", 90000.0, 90000.0, pid="P"), row(6, "000", 90000.0, 90000.0, pid="P")]
    layer = _Layer([(r, box(-83.5 + i / 100, 30.4, -83.495 + i / 100, 30.405)) for i, r in enumerate(rows)])
    cfg, fips = resolve_county(scoring_cfg, "12079", root=tmp_path)
    fetch._fetch_parcels(layer, cfg, tmp_path, fips, 5, False)
    assert layer.wheres[0] == "CO_NO = 50"
    assert summary.parcel_audit(cfg, tmp_path)["pieces_merged"] == 1   # one record drawn in two pieces
    df = parcel_source.load_parcels(cfg, tmp_path, 26917).set_index("prop_id")
    assert df["imp_value"].to_dict() == {"1": 0, "2": 10100, "3": 0, "4": 200000, "P": 0}
    assert list(df.index[filters.use_filter(df, cfg)[0]]) == ["1", "3", "P"]


def test_florida_counties_all_have_a_state_number(scoring_cfg):
    numbers = scoring_cfg["fetch"]["parcels_fl"]["county_numbers"]
    assert len(numbers) == 67 and sorted(numbers.values()) == list(range(11, 78))


def test_mapped_area_needs_more_than_flood_zones(tmp_path):
    # `fetch` keeps only the high-risk zones (D57). Alone, they must not make dry land look unmapped.
    cfg = {"raw": {"nfhl": {"dir": "nfhl", "coverage_file": "mapped_area.parquet"}}}
    zones = gpd.GeoDataFrame({"SFHA_TF": ["T"]}, geometry=[_sq(0)], crs=26986)
    assert filters.mapped_area(cfg, tmp_path, zones, zones["SFHA_TF"] == "T") is None
    every_zone = gpd.GeoDataFrame({"SFHA_TF": ["T", "F"]}, geometry=[_sq(0), _sq(1)], crs=26986)
    assert len(filters.mapped_area(cfg, tmp_path, every_zone, every_zone["SFHA_TF"] == "T")) == 2
    (tmp_path / "nfhl").mkdir()
    gpd.GeoDataFrame({"STUDY_ID": ["X"]}, geometry=[_sq(0).buffer(50)], crs=26986).to_crs(4326).to_parquet(
        tmp_path / "nfhl" / "mapped_area.parquet")
    saved = filters.mapped_area(cfg, tmp_path, zones, zones["SFHA_TF"] == "T")
    assert saved.crs == zones.crs
    parcels = gpd.GeoDataFrame(geometry=[_sq(0), _sq(1)], crs=26986)
    assert filters.flood_coverage(parcels, saved) == {"n": 2, "unmapped": 1}


def test_land_without_a_flood_map_is_noted(tmp_path, scoring_cfg):
    parcels = gpd.GeoDataFrame(geometry=[_sq(0), _sq(1), _sq(2)], crs=26986)
    zones = gpd.GeoDataFrame({"SFHA_TF": ["F"]}, geometry=[_sq(0).buffer(50)], crs=26986)
    cov = filters.flood_coverage(parcels, zones)
    assert cov == {"n": 3, "unmapped": 2}
    cfg, _ = resolve_county(scoring_cfg, "25011", root=None)
    path = tmp_path / cfg["interim"]["flood_coverage"]
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(cov), encoding="utf-8")
    assert "doesn't cover 2 of the 3" in summary.flood_note(cfg, tmp_path)
    path.write_text(json.dumps({"n": 100, "unmapped": 1}), encoding="utf-8")
    assert summary.flood_note(cfg, tmp_path) is None


def test_town_land_is_excluded_only_where_towns_are_the_local_government(scoring_cfg):
    owners = gpd.GeoDataFrame({"owner_name": ["Town of Example", "EXAMPLE VILLAGE LLC", "BOROUGH OF EXAMPLE"],
                               "stat_land_use": ["M"] * 3}, geometry=[_sq(0), _sq(1), _sq(2)], crs=26986)
    for fips, want in (("50025", [True, False, True]), ("09011", [True, False, True]), ("48257", [False] * 3)):
        cfg, _ = resolve_county(scoring_cfg, fips, root=None)
        assert list(filters.gov_owner_mask(owners, cfg)) == want


def test_value_floor_is_set_by_state(scoring_cfg):
    """23% of each state's typical vacant land value, as $3,000 is in Kaufman County (D56a)."""
    want = {"48257": 3000, "55049": 3000, "50025": 500, "25011": 1000, "09011": 1500, "12079": 1400}
    for fips, floor in want.items():
        cfg, _ = resolve_county(scoring_cfg, fips, root=None)
        assert cfg["value"]["floor_per_acre"] == floor
