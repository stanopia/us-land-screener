"""Offline tests: county resolution/templating, DEM tile math, and the
ArcGIS paging that halves on HTTP 500. No sockets: a fake session
stands in for requests, so this runs under the conftest network block.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pyogrio
import pytest
import requests

from parcels import fetch
from parcels.config import resolve_county

# --- county resolution + {fips} templating ---------------------------------


def _cfg():
    return {
        "project": {"default_fips": "48257", "county_names": {"48257": "Kaufman County, TX"}},
        "raw": {"parcels": {"dir": "data/raw/{fips}/parcels"}},
        "interim": {"scored": "data/interim/{fips}/scored.parquet"},
        "output": {"csv": "out/{fips}/top50.csv"},
    }


def test_resolve_county_expands_paths_and_codes():
    out, fips = resolve_county(_cfg(), "48467")
    assert fips == "48467"
    assert out["raw"]["parcels"]["dir"] == "data/raw/48467/parcels"
    assert out["interim"]["scored"] == "data/interim/48467/scored.parquet"
    assert out["output"]["csv"] == "out/48467/top50.csv"
    assert out["project"]["state_fips"] == "48"
    assert out["project"]["county_fips_3"] == "467"
    assert out["project"]["county_name"] == "County 48467"  # unknown -> fallback
    assert out["project"]["state_abbr"] == "TX"  # (this _cfg has no crs block -> CRS skipped)


def test_resolve_county_defaults_and_name_map():
    out, fips = resolve_county(_cfg())
    assert fips == "48257"
    assert out["project"]["county_name"] == "Kaufman County, TX"  # from county_names map


@pytest.mark.parametrize("bad", ["999", "4825", "48o57", "482577"])
def test_resolve_county_rejects_bad_fips(bad):
    with pytest.raises(ValueError):
        resolve_county(_cfg(), bad)


# --- DEM tile math ----------------------------------------------------------


def test_dem_tiles_kaufman_bbox():
    # Kaufman bbox + buffer spans lon [-96.6,-96.0], lat [32.26,32.93]
    tiles = set(fetch.dem_tiles(-96.6, 32.26, -96.0, 32.93))
    assert tiles == {(33, 96), (33, 97)}  # USGS_13_n33w096 / n33w097


def test_dem_tiles_multi_degree():
    tiles = set(fetch.dem_tiles(-97.4, 32.2, -96.1, 33.1))
    # lat cells [32,33] -> north 33,34 ; lon cells [-98,-97] -> west 98,97
    assert tiles == {(33, 98), (33, 97), (34, 98), (34, 97)}


# --- ArcGIS paging that halves on HTTP 500 ----------------------------------


def _feat(i):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [i, i]},
            "properties": {"SFHA_TF": "T"}}


class _Resp:
    def __init__(self, status, payload):
        self.status_code, self._payload = status, payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return self._payload


class _Session:
    """Returns 500 while the requested page size exceeds `fail_above`, else pages."""

    def __init__(self, features, fail_above):
        self.features, self.fail_above, self.calls = features, fail_above, []

    def get(self, url, params=None, timeout=None):
        params = params or {}
        cur = int(params["resultRecordCount"])
        off = int(params["resultOffset"])
        self.calls.append(cur)
        if cur > self.fail_above:
            return _Resp(500, {})
        page = self.features[off : off + cur]
        return _Resp(200, {"features": page, "exceededTransferLimit": off + cur < len(self.features)})


def test_arcgis_fetch_halves_on_500_and_collects_all():
    sess = _Session([_feat(i) for i in range(5)], fail_above=2)
    gdf = fetch.arcgis_fetch(sess, "http://x/query", (0, 0, 1, 1), ["SFHA_TF"], chunk=8, timeout=5)
    assert len(gdf) == 5  # all features gathered across pages
    assert list(gdf.columns) == ["SFHA_TF", "geometry"]
    assert str(gdf.crs).upper().endswith("4326")
    assert sess.calls[:3] == [8, 4, 2]  # 8 -> 500 -> 4 -> 500 -> 2 (works), then stays 2


class _ErrBody200:
    """ArcGIS failure mode: HTTP 200 whose body is an error object."""

    def __init__(self, code, ok_at_or_below=0):
        self.code, self.ok, self.sizes = code, ok_at_or_below, []

    def get(self, url, params=None, timeout=None):
        n = params["resultRecordCount"]
        self.sizes.append(n)
        if n <= self.ok:
            return _Resp(200, {"features": []})
        return _Resp(200, {"error": {"code": self.code, "message": "Failed to execute query."}})


def test_arcgis_fetch_raises_on_200_error_body():
    # a renamed column once came back this way and was saved as "no wetlands"
    with pytest.raises(RuntimeError, match="Failed to execute query"):
        fetch.arcgis_fetch(_ErrBody200(400), "http://x/query", (0, 0, 1, 1), ["A"], chunk=8, timeout=1)


def test_arcgis_fetch_halves_on_200_body_with_500_code():
    sess = _ErrBody200(500, ok_at_or_below=2)
    assert len(fetch.arcgis_fetch(sess, "http://x/query", (0, 0, 1, 1), ["A"], chunk=8, timeout=1)) == 0
    assert sess.sizes == [8, 4, 2]


def test_arcgis_fetch_rounds_one_shape_the_server_cannot_send():
    """FEMA can't send one huge flood shape in Madison County, FL at full detail (D56)."""
    class Big(_Session):
        def get(self, url, params=None, timeout=None):
            off, n = params["resultOffset"], params["resultRecordCount"]
            self.log.append((off, n, params.get("geometryPrecision")))
            if off <= 2 < off + n and "geometryPrecision" not in params:
                return _Resp(500, {})
            return super().get(url, params, timeout)

    sess = Big([_feat(i) for i in range(9)], fail_above=100)
    sess.log = []
    gdf = fetch.arcgis_fetch(sess, "http://x/query", (0, 0, 1, 1), ["SFHA_TF"], chunk=4, timeout=5, precision=6)
    assert len(gdf) == 9
    assert sess.log == [(0, 4, None), (0, 2, None), (2, 2, None), (2, 1, None), (2, 1, 6),
                        (3, 4, None), (7, 4, None)]
    sess.log = []
    with pytest.raises(requests.HTTPError):   # without the setting it still stops
        fetch.arcgis_fetch(sess, "http://x/query", (0, 0, 1, 1), ["SFHA_TF"], chunk=4, timeout=5)


def test_arcgis_fetch_empty_result():
    sess = _Session([], fail_above=1000)
    gdf = fetch.arcgis_fetch(sess, "http://x/query", (0, 0, 1, 1), ["SFHA_TF"], chunk=8, timeout=5)
    assert len(gdf) == 0 and "SFHA_TF" in gdf.columns


def test_fetch_arcgis_writes_valid_empty_layer(tmp_path):
    """A county with no features in bbox (e.g. no SFHA polygons in a dry county)
    must still write a readable, zero-row shapefile of the configured geometry
    type — pyogrio cannot infer a type from an empty frame, so this would crash
    without the geometry_type fallback, breaking the whole fetch."""
    cfg = {
        "fetch": {
            "arcgis_chunk": 8,
            "nfhl": {
                "query_url": "http://x/query",
                "out_fields": ["SFHA_TF"],
                "out_name": "S_Fld_Haz_Ar",
                "geometry_type": "Polygon",
            },
        },
        "raw": {"nfhl": {"dir": "data/raw/48257/nfhl"}},
    }
    sess = _Session([], fail_above=1000)
    count, path = fetch._fetch_arcgis(sess, cfg, tmp_path, "48257", "nfhl", (0, 0, 1, 1), timeout=5)
    assert count == 0
    assert Path(path).exists()
    assert len(gpd.read_file(path)) == 0  # reads back as a valid empty layer
    assert pyogrio.read_info(path)["geometry_type"] == "Polygon"


# --- tiling, retry, field-rename, and --only -----------------------


def test_tiles_covers_bbox():
    t = fetch.tiles((0.0, 0.0, 0.25, 0.15), 0.1)
    assert len(t) == 6  # 3 cols x 2 rows
    assert t[0] == (0.0, 0.0, 0.1, 0.1)
    assert t[-1] == (0.2, 0.1, 0.25, 0.15)  # clamped to the bbox edges


class _TileSession:
    """Returns, per envelope, one feature unique to the tile plus a shared border
    feature (id 999) so the dedupe can be exercised."""

    def __init__(self, id_field):
        self.id_field, self.calls = id_field, []

    def get(self, url, params=None, timeout=None):
        xmin = float(params["geometry"].split(",")[0])
        self.calls.append(params["geometry"])
        feats = [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [xmin, 0]},
             "properties": {self.id_field: int(round(xmin * 1000))}},
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [0, 0]},
             "properties": {self.id_field: 999}},  # shared across tiles
        ]
        return _Resp(200, {"features": feats, "exceededTransferLimit": False})


def test_arcgis_fetch_tiled_dedupes_border_features():
    sess = _TileSession("OID")
    gdf = fetch.arcgis_fetch_tiled(
        sess, "http://x/query", (0.0, 0.0, 0.15, 0.05), ["OID"], chunk=8, timeout=5,
        tile_deg=0.1, id_field="OID",
    )
    assert len(sess.calls) == 2  # two tiles
    assert sorted(gdf["OID"].tolist()) == [0, 100, 999]  # 999 returned twice, kept once


def test_fetch_arcgis_applies_field_rename(tmp_path):
    cfg = {
        "fetch": {"arcgis_chunk": 8, "retries": 0, "retry_wait_s": 0, "wetlands": {
            "query_url": "http://x/query", "out_fields": ["Wetlands.OBJECTID"],
            "id_field": "Wetlands.OBJECTID", "tile_deg": 0.1,
            "field_rename": {"Wetlands.OBJECTID": "NWI_OID"},
            "out_name": "wetlands", "geometry_type": "Polygon",
        }},
        "raw": {"wetlands": {"dir": "data/raw/48257/wetlands"}},
    }
    sess = _TileSession("Wetlands.OBJECTID")
    count, path = fetch._fetch_arcgis(sess, cfg, tmp_path, "48257", "wetlands", (0, 0, 0.05, 0.05), 5)
    # exercises the rename (not the geometry type — the non-empty write path infers
    # the type from the data, so this writes a Point shp; geometry_type only shapes
    # the empty-layer fallback).
    back = gpd.read_file(path)
    assert "NWI_OID" in back.columns and count == len(back) > 0


def test_get_retry_retries_on_connection_error(monkeypatch):
    monkeypatch.setattr(fetch.time, "sleep", lambda s: None)
    n = {"c": 0}

    class S:
        def get(self, url, params=None, timeout=None):
            n["c"] += 1
            if n["c"] == 1:
                raise requests.ConnectionError("dropped")
            return _Resp(200, {"features": []})

    r = fetch._get_retry(S(), "http://x", {}, 5, retries=2, wait=0)
    assert n["c"] == 2 and r.status_code == 200


def test_run_fetch_only_merges_manifest(tmp_path, monkeypatch):
    import json as _json
    import os
    from datetime import datetime
    cfg = {
        "fetch": {"timeout_s": 5},
        "raw": {"parcels": {"dir": "data/raw/48257/parcels"},
                "wetlands": {"dir": "data/raw/48257/wetlands"}},
        "interim": {"manifest": "data/raw/48257/manifest.json"},
    }
    man = tmp_path / "data/raw/48257/manifest.json"
    man.parent.mkdir(parents=True, exist_ok=True)
    man.write_text(_json.dumps({"fips": "48257", "county_name": "Kaufman County, TX",
                                "acquired_at": "old",
                                "sources": [{"name": "parcels", "status": "ok"},
                                            {"name": "nfhl", "status": "ok"}]}))
    # a downloaded wetlands file on disk with a known mtime -> per-source stamp
    wdir = tmp_path / "data/raw/48257/wetlands"
    wdir.mkdir(parents=True, exist_ok=True)
    (wdir / "wetlands.shp").write_text("x")
    os.utime(wdir / "wetlands.shp", (1_700_000_000, 1_700_000_000))
    monkeypatch.setattr(fetch, "_session", lambda c: object())
    monkeypatch.setattr(fetch, "_bbox_from_parcels", lambda c, r: ((0, 0, 1, 1), 100))
    monkeypatch.setattr(fetch, "_fetch_arcgis", lambda *a, **k: (7, "wetlands.shp"))
    stats = fetch.run_fetch(cfg, tmp_path, "48257", only=["wetlands"])
    assert stats["ok"] == 1
    merged = _json.loads(man.read_text())
    by = {s["name"]: s for s in merged["sources"]}
    assert set(by) == {"parcels", "nfhl", "wetlands"}
    assert merged["county_name"] == "Kaufman County, TX"  # reused from manifest, no network
    # the re-fetched source is stamped from the newest file mtime; untouched ones are not
    assert by["wetlands"]["acquired_at"] == datetime.fromtimestamp(1_700_000_000).strftime("%Y-%m-%dT%H:%M:%S")
    assert "acquired_at" not in by["parcels"] and "acquired_at" not in by["nfhl"]


def test_cli_fetch_only_validates_and_passes(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    import parcels.cli as cli
    (tmp_path / "config.yaml").write_text(
        'project:\n  default_fips: "48257"\nraw:\n  parcels: {dir: p}\n  wetlands: {dir: w}\n'
    )
    monkeypatch.chdir(tmp_path)
    captured = {}
    monkeypatch.setattr(cli.fetch_mod, "run_fetch",
                        lambda cfg, root, fips, force=False, only=None, progress=None: captured.update(only=only)
                        or {"sources": [], "ok": 0, "total": 0, "county_name": "X", "raw_dir": "r"})
    r = CliRunner()
    ok = r.invoke(cli.app, ["fetch", "--only", "wetlands"])
    assert ok.exit_code == 0 and captured["only"] == ["wetlands"]
    bad = r.invoke(cli.app, ["fetch", "--only", "bogus"])
    assert bad.exit_code == 2


def _roads_cfg_block():
    return {"source": "auto", "state_sources": {"48": "txdot"}, "default_source": "tiger",
            "sources": {
                "txdot": {"label": "T", "fetch_kind": "arcgis", "fetch_key": "roads",
                          "frontage_field": None, "frontage_values": [],
                          "major_field": "HSYS", "major_values": ["IH"], "name_field": "HWY"},
                "tiger": {"label": "G", "fetch_kind": "tiger", "fetch_key": "tiger_roads",
                          "frontage_field": "MTFCC", "frontage_values": ["S1100"],
                          "major_field": "MTFCC", "major_values": ["S1100"], "name_field": "FULLNAME"}}}


def test_source_steps_roads_dispatch(tmp_path, monkeypatch):
    # roads step dispatches by the active source: TX -> TxDOT arcgis (key roads);
    # elsewhere -> TIGER per-county (key tiger_roads, written into raw.roads).
    rec = {}
    monkeypatch.setattr(fetch, "_fetch_arcgis",
                        lambda *a, **k: rec.update(kind="arcgis", key=a[4]) or (1, "x"))
    monkeypatch.setattr(fetch, "_fetch_tiger",
                        lambda *a, **k: rec.update(kind="tiger", key=a[4], raw_key=k.get("raw_key")) or (1, "x"))
    base = {"fetch": {"roads": {}, "tiger_roads": {}}, "raw": {"roads": {"dir": "r"}},
            "roads": _roads_cfg_block()}

    tx = {**base, "project": {"state_fips": "48"}}
    fetch._source_steps(None, tx, tmp_path, "48257", 5, False)["roads"]((0, 0, 1, 1))
    assert rec == {"kind": "arcgis", "key": "roads"}

    rec.clear()
    ok = {**base, "project": {"state_fips": "40"}}
    fetch._source_steps(None, ok, tmp_path, "40109", 5, False)["roads"]((0, 0, 1, 1))
    assert rec == {"kind": "tiger", "key": "tiger_roads", "raw_key": "roads"}


def _byo_cfg():
    return {"parcels": {"source": "file", "default_source": "file",
                        "sources": {"file": {"label": "BYO file", "fetch": None, "field_map": "file"}}},
            "raw": {"parcels": {"dir": "data/raw/40109/parcels", "glob": ["*.shp"]}}}


def test_fetch_parcels_byo_file_no_network(tmp_path, monkeypatch):
    from shapely.geometry import box
    monkeypatch.setattr(fetch, "_download",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("network")))
    d = tmp_path / "data/raw/40109/parcels"
    d.mkdir(parents=True)
    gpd.GeoDataFrame({"PIN": ["1"]}, geometry=[box(0, 0, 1, 1)], crs=4326).to_file(d / "p.shp")
    n, detail = fetch._fetch_parcels(None, _byo_cfg(), tmp_path, "40109", 5, False)
    assert n == 1 and "user-supplied" in detail


def test_fetch_parcels_byo_missing_file_raises(tmp_path):
    (tmp_path / "data/raw/40109/parcels").mkdir(parents=True)
    with pytest.raises(RuntimeError, match="drop"):
        fetch._fetch_parcels(None, _byo_cfg(), tmp_path, "40109", 5, False)


def test_run_fetch_byo_parcels_does_not_skip_cascade(tmp_path, monkeypatch):
    from shapely.geometry import box
    monkeypatch.setattr(fetch, "_session", lambda c: object())
    monkeypatch.setattr(fetch, "_county_name", lambda *a, **k: "Test County, OK")
    monkeypatch.setattr(fetch, "_bbox_from_parcels", lambda c, r: ((0, 0, 1, 1), 100))
    called: list = []
    monkeypatch.setattr(fetch, "_source_steps",
                        lambda *a, **k: {n: (lambda b, n=n: called.append(n) or (1, n))
                                         for n in fetch._FULL_ORDER})
    cfg = {**_byo_cfg(), "fetch": {"timeout_s": 5},
           "interim": {"manifest": "data/raw/40109/manifest.json", "dir": "data/interim/40109"}}
    d = tmp_path / "data/raw/40109/parcels"
    d.mkdir(parents=True)
    gpd.GeoDataFrame({"PIN": ["1"]}, geometry=[box(0, 0, 1, 1)], crs=4326).to_file(d / "p.shp")
    stats = fetch.run_fetch(cfg, tmp_path, "40109")
    assert any(s["name"] == "parcels" and s["status"] == "ok" for s in stats["sources"])
    assert set(called) == set(fetch._FULL_ORDER)   # cascade proceeded from the file's bbox


def test_fetch_tiger_roads_per_county_zip(tmp_path, monkeypatch):
    import shutil
    import zipfile

    from shapely.geometry import LineString
    src = gpd.GeoDataFrame(
        {"LINEARID": ["1", "2"], "FULLNAME": ["US Hwy 175", "County Rd 1"],
         "RTTYP": ["U", "C"], "MTFCC": ["S1100", "S1400"], "EXTRA": ["a", "b"]},
        geometry=[LineString([(-96.31, 32.61), (-96.30, 32.62)]),
                  LineString([(-96.33, 32.63), (-96.32, 32.64)])], crs=4269)
    shp_dir = tmp_path / "src"
    shp_dir.mkdir()
    src.to_file(shp_dir / "tl_2024_40109_roads.shp")
    zpath = tmp_path / "roads.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        for f in shp_dir.iterdir():
            z.write(f, f.name)

    rec = {}

    def fake_dl(sess, url, dest, timeout, force, *retry):
        rec["url"] = url
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(zpath, dest)

    monkeypatch.setattr(fetch, "_download", fake_dl)
    cfg = {"fetch": {"tiger_roads": {
                "url_template": "https://x/TIGER2024/ROADS/tl_2024_{fips}_roads.zip",
                "keep_fields": ["LINEARID", "FULLNAME", "RTTYP", "MTFCC"], "out_name": "roads"}},
           "raw": {"roads": {"dir": "data/raw/40109/roads"}},
           "interim": {"dir": "data/interim/40109"}}
    n, out = fetch._fetch_tiger(None, cfg, tmp_path, "40109", "tiger_roads",
                                (-97, 32, -96, 33), 5, False, raw_key="roads")
    assert "tl_2024_40109_roads.zip" in rec["url"] and n == 2
    got = gpd.read_file(tmp_path / "data/raw/40109/roads/roads.shp")
    assert set(got.columns) == {"LINEARID", "FULLNAME", "RTTYP", "MTFCC", "geometry"}


class _CanopyResp:
    def __init__(self, status, content=b"", ctype="image/tiff", text=""):
        self.status_code, self.content, self.text = status, content, text
        self.headers = {"Content-Type": ctype}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def _canopy_cfg():
    return {
        "fetch": {"retries": 0, "retry_wait_s": 0, "canopy": {
            "wcs_url": "http://x/wcs", "coverage_id": "cov", "subsetting_crs": "c",
            "output_crs": "o", "format": "image/tiff", "out_name": "nlcd_tcc_2021"}},
        "raw": {"canopy": {"dir": "data/raw/48257/canopy"}},
    }


def test_fetch_canopy_writes_tiff(tmp_path):
    class S:
        def get(self, url, params=None, timeout=None):
            return _CanopyResp(200, content=b"II*\x00fake-geotiff", ctype="image/tiff")

    count, path = fetch._fetch_canopy(S(), _canopy_cfg(), tmp_path, "48257", (0, 0, 1, 1), 5, False)
    assert count == 1 and Path(path).read_bytes().startswith(b"II*")


def test_fetch_canopy_raises_on_xml_error(tmp_path):
    class S:
        def get(self, url, params=None, timeout=None):
            return _CanopyResp(200, content=b"<x/>", ctype="application/xml",
                               text="<ServiceExceptionReport>bad coverage</ServiceExceptionReport>")

    with pytest.raises(RuntimeError, match="canopy WCS returned"):
        fetch._fetch_canopy(S(), _canopy_cfg(), tmp_path, "48257", (0, 0, 1, 1), 5, False)


# --- soils (SDA POST/SQL) ------------------------------------------


class _PostResp:
    def __init__(self, status=200, payload=None, text="ok"):
        self.status_code, self._payload, self.text = status, payload, text

    def json(self):
        return self._payload


def test_sda_query_parses_table_and_empty():
    class S:
        def __init__(self, payload):
            self.payload = payload

        def post(self, url, json=None, headers=None, timeout=None):
            return _PostResp(200, self.payload)

    # plain JSON returns rows as-is; JSON+COLUMNNAME puts the header in row 0 (dropped)
    assert fetch._sda_query(S({"Table": [["a", "b"]]}), "u", "sql", "JSON", 5) == [["a", "b"]]
    hdr = fetch._sda_query(S({"Table": [["c1", "c2"], ["a", "b"]]}), "u", "sql", "JSON+COLUMNNAME", 5)
    assert hdr == [["a", "b"]]
    assert fetch._sda_query(S({}), "u", "sql", "JSON+COLUMNNAME", 5) == []  # {} = zero rows


def test_sda_query_raises_on_xml_error():
    class S:
        def post(self, url, json=None, headers=None, timeout=None):
            return _PostResp(400, None, "<ServiceExceptionReport>boom</ServiceExceptionReport>")

    with pytest.raises(RuntimeError, match="SDA query failed"):
        fetch._sda_query(S(), "u", "sql", "JSON", 5)


class _SoilSession:
    """Routes SDA queries by SQL fragment: polygons (repeated across tiles for the
    dedupe), one septic rating row, one survey area."""

    _WKT = "POLYGON((0 0,0 0.01,0.01 0.01,0.01 0,0 0))"

    def post(self, url, json=None, headers=None, timeout=None):
        sql = json["query"]  # JSON+COLUMNNAME -> first Table row is the header
        if "FROM mupolygon" in sql and "STAsText" in sql:
            return _PostResp(200, {"Table": [["mupolygonkey", "mukey", "wkt"],
                                             ["1", "100", self._WKT], ["2", "100", self._WKT]]})
        if "FROM component" in sql:
            return _PostResp(200, {"Table": [
                ["mukey", "cokey", "compname", "comppct_r", "majcompflag", "mrulename",
                 "interphr", "interphrc"],
                ["100", "c1", "Crockett", "100", "Yes",
                 "ENG - Septic Tank Absorption Fields", "1.0", "Very limited"]]})
        if "FROM sacatalog" in sql:
            return _PostResp(200, {"Table": [["areasymbol", "areaname", "saverest"],
                                             ["TX612", "Kaufman and Rockwall Counties", "2025-09-04"]]})
        return _PostResp(200, {})


def _soils_cfg():
    return {
        "fetch": {"retries": 0, "retry_wait_s": 0, "soils": {
            "post_url": "http://x/sda", "format": "JSON+COLUMNNAME", "tile_deg": 0.1,
            "rules": {"septic": "ENG - Septic Tank Absorption Fields",
                      "dwelling": "ENG - Dwellings W/O Basements"},
            "out_name": "mupolygon", "out_ratings": "mu_ratings.csv",
            "out_survey": "survey_areas.json", "geometry_type": "Polygon"}},
        "raw": {"soils": {"dir": "data/raw/48257/soils"}},
    }


def test_fetch_soils_writes_polys_ratings_survey(tmp_path):
    import json as _json

    n, path = fetch._fetch_soils(_SoilSession(), _soils_cfg(), tmp_path, "48257", (0, 0, 0.15, 0.05), 5, False)
    assert n == 2  # POLYKEY 1 & 2, deduped across the two tiles
    d = tmp_path / "data/raw/48257/soils"
    assert (d / "mupolygon.shp").exists()
    r = gpd.read_file(d / "mupolygon.shp")
    assert set(r["MUKEY"].astype(str)) == {"100"} and len(r) == 2
    ratings = __import__("pandas").read_csv(d / "mu_ratings.csv")
    assert "ENG - Septic Tank Absorption Fields" in set(ratings["mrulename"])
    survey = _json.loads((d / "survey_areas.json").read_text())
    assert survey[0]["areasymbol"] == "TX612"
