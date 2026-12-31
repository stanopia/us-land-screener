"""Already-built check (D45): made-up parcels, outlines and images; no network."""

from __future__ import annotations

import copy
import json
from datetime import date

import geopandas as gpd
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import Point, box
from typer.testing import CliRunner

from parcels import built_check as bc
from parcels import cli, fetch, io, ui_model
from parcels.config import resolve_county

FIPS = "48257"
X0, Y0 = 750_000, 3_610_000  # UTM 14N, inside Kaufman's extent
UTM = 32614


@pytest.fixture
def cfg(scoring_cfg, tmp_path):
    return resolve_county(copy.deepcopy(scoring_cfg), FIPS, root=tmp_path)[0]


@pytest.fixture
def scored():
    """Four 300 m parcels in a row, ranked right to left so order is really by rank."""
    geoms = [box(X0 + 400 * i, Y0, X0 + 400 * i + 300, Y0 + 300) for i in range(4)]
    g = gpd.GeoDataFrame({"rank": [4, 3, 2, 1], "prop_id": ["40", "30", "20", "10"], "grade": list("CBAA"),
                          "score": [40.0, 60.0, 80.126, 90.0], "tax_year": 2025,
                          "owner_name": "SECRET OWNER", "mail_addr": "1 SECRET ST"}, geometry=geoms, crs=UTM)
    return g.to_crs(32138)


def _tif(path, greenest, wet=None, looks=None):
    h, w = greenest.shape
    wet = np.zeros((h, w)) if wet is None else wet
    looks = np.full((h, w), 8) if looks is None else looks
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(path, "w", driver="GTiff", count=3, dtype="float32", crs=UTM, height=h, width=w,
                       transform=from_origin(X0, Y0 + 300, 10, 10)) as f:
        for i, a in enumerate((greenest, wet, looks), 1):
            f.write(a.astype("float32"), i)
    return path


def _green():
    return np.full((30, 150), 0.8)


def _outlines(*geoms):
    return gpd.GeoDataFrame({"id": [str(i) for i in range(len(geoms))]}, geometry=list(geoms), crs=UTM).to_crs(4326)


NO_OUTLINES = gpd.GeoDataFrame({"id": []}, geometry=[], crs=4326)


@pytest.mark.parametrize("lon,lat,tile", [
    (-96.3, 32.6, "14SQB"), (-73.96, 40.78, "18TWL"), (-89.4, 43.07, "16TCN"), (-0.12, 51.5, "30UXC"),
])
def test_mgrs_tile(lon, lat, tile):
    assert bc.mgrs_tile(lon, lat) == tile


def test_tiles_for_covers_a_parcel_that_spans_two_squares():
    g = gpd.GeoDataFrame(geometry=[box(699_000, 3_610_000, 701_000, 3_611_000)], crs=UTM)
    assert len(bc.tiles_for(g)) == 2


def test_pick_scenes_takes_the_clearest_per_period_and_skips_cloudy_ones():
    def s(i, d, cloud, nodata=0):
        return {"id": i, "date": date.fromisoformat(d), "cloud": cloud, "nodata": nodata}
    scenes = [s("a", "2026-01-10", 5), s("b", "2026-02-10", 1), s("c", "2026-03-01", 0, 70),
              s("d", "2026-08-01", 60), s("old", "2025-06-01", 0), s("e", "2026-12-31", 2), s("n", "2026-09-01", None)]
    got = bc.pick_scenes(scenes, date(2026, 1, 1), date(2026, 12, 31), 2, 10)
    assert [x["id"] for x in got] == ["b", "e"]


def test_composite_keeps_the_greenest_look_and_ignores_no_data():
    c = bc.Composite((1, 3))
    # pixel 0 greens up once, pixel 1 is always bare, pixel 2 is water once then no data
    c.add([[1000, 3000, 500]], [[900, 2500, 800]], [[1100, 3300, 200]])
    c.add([[500, 3000, 0]], [[700, 2500, 0]], [[4500, 3300, 0]])
    assert c.greenest[0, 0] == pytest.approx(0.8) and c.greenest[0, 1] < 0.1
    assert c.wet.tolist() == [[0, 0, 1]] and c.looks.tolist() == [[2, 2, 1]]


def test_bare_ground_counts_only_inside_the_parcel_and_away_from_ponds(cfg, scored, tmp_path):
    sc = cfg["built_check"]["satellite"]
    v, wet = _green(), np.zeros((30, 150))
    v[10:13, 10:13] = 0.1                       # 9 bare pixels in parcel 40
    v[:, 40] = 0.1                              # a road along the edge of parcel 30
    v[10:13, 90:93], wet[10:13, 90:93] = 0.1, 8  # a pond in parcel 20
    v[9, 90] = 0.1                              # its muddy rim
    m = bc.measure_bare(scored, [_tif(tmp_path / "t.tif", v, wet)], None, sc)
    assert m["bare_m2"].tolist() == [900, 0, 0, 0]
    assert (m["seen_share"] > 0.9).all()
    pond = gpd.GeoDataFrame(geometry=[box(X0 + 90, Y0 + 160, X0 + 140, Y0 + 210)], crs=UTM)
    masked = bc.measure_bare(scored, [tmp_path / "t.tif"], pond, sc)
    assert masked["bare_m2"].iloc[0] == 0       # mapped water is not bare ground


def test_buildings_belong_to_the_parcel_holding_most_of_them(cfg, scored):
    out = bc.measure_buildings(scored, _outlines(
        box(X0 + 100, Y0 + 100, X0 + 115, Y0 + 110),      # 150 m2 inside parcel 40
        box(X0 + 397, Y0 + 100, X0 + 407, Y0 + 110),      # 70% inside parcel 30
        box(X0 + 793, Y0 + 100, X0 + 803, Y0 + 110),      # 30% inside parcel 20
        box(X0 + 1250, Y0 + 50, X0 + 1254, Y0 + 54),      # 16 m2 shed in parcel 10
    ), cfg["built_check"]["buildings"])
    assert out["buildings"].tolist() == [1, 1, 0, 0]
    assert out["building_m2"].iloc[0] == pytest.approx(150, rel=0.01)


@pytest.mark.parametrize("n,bare,seen,usable,want", [
    (1, 0, 1.0, True, ("looks_built", "building_outline")),
    (0, 500, 1.0, True, ("looks_built", "ground_never_green")),
    (2, 900, 1.0, True, ("looks_built", "building_outline;ground_never_green")),
    (0, 499, 1.0, True, ("no_sign", "")),
    (0, 900, 0.5, True, ("not_checked", "no_usable_satellite_images")),
    (0, 900, 1.0, False, ("not_checked", "no_usable_satellite_images")),  # dry country
    (1, np.nan, 0.0, True, ("looks_built", "building_outline")),
    (0, np.nan, 0.0, True, ("not_checked", "no_usable_satellite_images")),  # never "no_sign" unseen
])
def test_classify(cfg, n, bare, seen, usable, want):
    assert bc.classify(n, bare, seen, usable, cfg["built_check"]["satellite"]) == want


def test_dry_county_turns_the_satellite_test_off(cfg, scored, tmp_path):
    table, usable = bc.build_table(scored, NO_OUTLINES, [_tif(tmp_path / "t.tif", _green() * 0 + 0.2)],
                                   None, ("a", "b"), cfg)
    assert not usable and set(table["built_check"]) == {"not_checked"} and table["bare_m2"].isna().all()


def _layers(cfg, root, v):
    d = io.resolve_path(root, cfg["built_check"]["dir"])
    _tif(d / "14SQB.tif", v)
    _outlines(box(X0 + 1300, Y0 + 100, X0 + 1315, Y0 + 110)).to_parquet(d / "buildings.parquet")
    (d / "meta.json").write_text(json.dumps({"overture_release": "2026-12-16.0", "tiles": {
        "14SQB": {"dates": ["2026-03-01", "2026-11-16"]}}}), encoding="utf-8")
    return d


def test_cli_writes_its_own_file_only(cfg, scored, tmp_path, monkeypatch):
    path = io.resolve_path(tmp_path, cfg["interim"]["scored"])
    path.parent.mkdir(parents=True)
    scored.to_parquet(path)
    before = path.read_bytes()
    v = _green()
    v[10:13, 10:13] = 0.1
    monkeypatch.setattr(fetch, "fetch_built_layers", lambda c, r, p, end, force: _layers(c, r, v))
    monkeypatch.setattr(cli, "_load", lambda county: (cfg, tmp_path, FIPS))
    res = CliRunner().invoke(cli.app, ["check-built"])
    assert res.exit_code == 0, res.output
    assert "looks_built 2, no_sign 2" in res.output and "ponds may be flagged" in res.output
    out = io.resolve_path(tmp_path, cfg["built_check"]["out"])
    assert "SECRET" not in out.read_text(encoding="utf-8") and list(out.parent.iterdir()) == [out]
    assert path.read_bytes() == before
    t = pd.read_csv(out, dtype={"prop_id": str}, keep_default_na=False)
    assert list(t.columns) == bc.COLUMNS and t["prop_id"].tolist() == ["10", "20", "30", "40"]
    assert t["built_reason"].tolist() == ["building_outline", "", "", "ground_never_green"]


def test_cli_needs_a_run_first(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "_load", lambda county: (cfg, tmp_path, FIPS))
    assert CliRunner().invoke(cli.app, ["check-built"]).exit_code == 2


def test_cli_explains_an_older_config(cfg, tmp_path, monkeypatch):
    del cfg["built_check"]
    monkeypatch.setattr(cli, "_load", lambda county: (cfg, tmp_path, FIPS))
    res = CliRunner().invoke(cli.app, ["check-built"])
    assert res.exit_code == 2 and "built_check block" in res.output


def test_dashboard_shows_the_check_only_for_the_same_run(tmp_path):
    top = pd.DataFrame({"rank": [1, 2], "prop_id": ["10", "20"]})
    path = tmp_path / "built_check.csv"
    assert ui_model.built_check.add_to_view(top, path) is top
    pd.DataFrame({"rank": [1, 2], "prop_id": ["10", "99"], "built_check": ["looks_built", "no_sign"]}).to_csv(path)
    assert ui_model.built_check.add_to_view(top, path)["built_check"].tolist() == ["looks_built", ""]


# --- downloads, against a fake public bucket ---------------------------------


class _Resp:
    def __init__(self, content=b"", status=200, js=None):
        self.content, self.status_code, self._js = content, status, js
        self.text = content.decode("latin-1")

    def json(self):
        return self._js

    def raise_for_status(self):
        assert self.status_code < 400


def _overture_file(path, xs):
    g = gpd.GeoDataFrame({"id": [f"b{x}" for x in xs]}, geometry=[Point(x, 32.6).buffer(1e-4) for x in xs], crs=4326)
    g.to_parquet(path, write_covering_bbox=True, row_group_size=1)
    return path.read_bytes()


def test_buildings_download_reads_only_matching_parts(cfg, tmp_path):
    key = "release/2026-12-16.0/theme=buildings/type=building/part-{}.zstd.parquet"
    files = {key.format(0): _overture_file(tmp_path / "a", [-96.3, -96.2, -80.0]),
             key.format(1): _overture_file(tmp_path / "b", [-70.0])}
    assert pq.ParquetFile(tmp_path / "a").num_row_groups == 3
    calls = []

    class Sess:
        def get(self, url, params=None, timeout=None, headers=None):
            if params:
                if params.get("delimiter"):
                    return _Resp(b"".join(f"<CommonPrefixes><Prefix>release/{r}/</Prefix></CommonPrefixes>".encode()
                                          for r in ("2026-11-18.0", "2026-12-16.0")))
                return _Resp("".join(f"<Key>{k}</Key><Size>{len(v)}</Size>" for k, v in files.items()).encode())
            name = url.split(".com/")[1]
            calls.append(name)
            a, b = headers["Range"][6:].split("-")
            return _Resp(files[name][int(a):int(b) + 1], 206)

    g, release = fetch._fetch_buildings(Sess(), cfg, tmp_path, (-96.5, 32.3, -96.0, 32.9), 5)
    assert release == "2026-12-16.0" and g["id"].tolist() == ["b-96.2", "b-96.3"]
    calls.clear()
    fetch._fetch_buildings(Sess(), cfg, tmp_path, (-96.5, 32.3, -96.0, 32.9), 5)
    assert calls and not any("part-1" in c for c in calls)  # the saved index skips the far file


def test_tile_download_summarizes_images_and_is_reused(cfg, scored, tmp_path, monkeypatch):
    def fake_scenes(sess, sc, tile, start, end, workers, timeout):
        return [{"id": f"s{m}", "folder": f"{m}/", "date": date(2026, m, 5), "cloud": 1, "nodata": 0} for m in range(1, 13)]
    vals = {"B04": 500, "B03": 700, "B08": 4500}
    monkeypatch.setattr(fetch, "_tile_scenes", fake_scenes)
    monkeypatch.setattr(fetch, "_read_band", lambda url, b: (
        np.full((30, 150), vals[url[-7:-4]]), from_origin(X0, Y0 + 300, 10, 10), rasterio.crs.CRS.from_epsg(UTM)))
    monkeypatch.setattr(fetch, "_fetch_buildings", lambda *a: (_outlines(box(X0, Y0, X0 + 9, Y0 + 9)), "r"))
    out = fetch.fetch_built_layers(cfg, tmp_path, scored, date(2026, 12, 31))
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    (tile, info), = meta["tiles"].items()
    assert tile == "14SQB" and len(info["dates"]) == cfg["built_check"]["satellite"]["images"]
    with rasterio.open(out / f"{tile}.tif") as r:
        assert r.read(1).max() == pytest.approx(0.8) and r.read(3).min() == 8
    monkeypatch.setattr(fetch, "_fetch_buildings", lambda *a: pytest.fail("downloaded again"))
    fetch.fetch_built_layers(cfg, tmp_path, scored, date(2027, 1, 1))


def test_scene_list_skips_images_without_a_record(cfg):
    sc = cfg["built_check"]["satellite"]

    class Sess:
        def get(self, url, params=None, timeout=None):
            if params:
                p = params["prefix"]
                assert p.startswith("sentinel-s2-l2a-cogs/14/S/QB/2026/")
                return _Resp("".join(f"<CommonPrefixes><Prefix>{p}{n}/</Prefix></CommonPrefixes>" for n in "xy").encode())
            if "/y/" in url:
                return _Resp(status=404)
            return _Resp(js={"properties": {"datetime": "2026-05-12T17:14:38Z", "eo:cloud_cover": 1.5}})

    got = fetch._tile_scenes(Sess(), sc, "14SQB", date(2026, 5, 1), date(2026, 6, 30), 2, 5)
    assert [s["id"] for s in got] == ["x", "x"] and got[0]["nodata"] is None
