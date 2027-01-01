"""Faster and resumable downloads (D57, D58): clipped elevation, parallel pages that equal
serial ones, tiles kept across an interruption, and raw folders that are all or nothing."""

from __future__ import annotations

import json

import geopandas as gpd
import numpy as np
import pytest
import rasterio
import requests
from rasterio.transform import from_origin
from shapely.geometry import box

from parcels import enrich, fetch, io, pipeline

BBOX = (0.0, 0.0, 0.25, 0.15)  # 6 tiles of 0.1 degree


def _write_tile(path, left, seed):
    """A one-degree elevation tile in blocks, like 3DEP's."""
    n = 1080
    data = np.random.default_rng(seed).random((n, n), dtype="float32") * 100
    with rasterio.open(path, "w", driver="GTiff", width=n, height=n, count=1, dtype="float32", crs=4269,
                       nodata=-999999.0, transform=from_origin(left, 33, 1 / n, 1 / n), tiled=True,
                       blockxsize=128, blockysize=128, compress="lzw") as w:
        w.write(data, 1)


@pytest.fixture
def dem_cfg(tmp_path, monkeypatch):
    remote = tmp_path / "remote"
    remote.mkdir()
    _write_tile(remote / "USGS_13_n33w097.tif", -97, 1)
    _write_tile(remote / "USGS_13_n33w096.tif", -96, 2)
    opened = rasterio.open  # stand in for the network: /vsicurl/<path> reads the local file
    monkeypatch.setattr(fetch.rasterio, "open",
                        lambda p, *a, **k: opened(str(p).removeprefix("/vsicurl/"), *a, **k))
    return {"fetch": {"workers": 2, "retries": 0, "retry_wait_s": 0, "dem": {
                "cache_dir": "cache", "url_template": str(remote / "USGS_13_n{n:02d}w{w:03d}.tif")}},
            "raw": {"dem": {"dir": "raw/dem"}},
            "clip": {"dem_bbox_wgs": (-96.4, 32.4, -96.2, 32.6)}}


WIDE = (-96.5, 32.3, -95.9, 32.7)  # reaches the second tile, the parcels don't


def test_clipped_elevation_gives_exactly_the_same_slopes(tmp_path, dem_cfg):
    n, where = fetch._fetch_dem(None, dem_cfg, tmp_path, "48257", WIDE, 5, False)
    clips = sorted((tmp_path / "raw/dem").iterdir())
    full = sorted((tmp_path / "remote").iterdir())
    assert n == 2 and [c.name for c in clips] == [f.name for f in full]
    with rasterio.open(clips[1]) as c, rasterio.open(full[1]) as f:
        assert c.width < f.width / 2 and c.res == f.res
        off = f.index(*c.xy(0, 0))
        np.testing.assert_array_equal(
            c.read(1), f.read(1)[off[0]:off[0] + c.height, off[1]:off[1] + c.width])
    land = gpd.GeoDataFrame(geometry=[box(-96.38, 32.42, -96.3, 32.5), box(-96.3, 32.5, -96.22, 32.58)],
                            crs=4326).to_crs(32138)
    a, b = (enrich.compute_slope_pct(land, p, 32138) for p in (clips, full))
    assert a.notna().all() and list(a) == list(b)


def test_elevation_uses_a_full_tile_it_has_and_falls_back_to_one(tmp_path, dem_cfg, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "USGS_13_n33w096.tif").write_bytes(b"full tile from an earlier county")

    def broken(*a):
        raise rasterio.errors.RasterioIOError("connection reset")

    asked = []
    monkeypatch.setattr(fetch, "_read_dem_clip", broken)
    monkeypatch.setattr(fetch, "_download", lambda s, url, dest, *a: asked.append(url) or dest.write_bytes(b"whole"))
    fetch._fetch_dem(None, dem_cfg, tmp_path, "48257", WIDE, 5, False)
    assert len(asked) == 1 and asked[0].endswith("n33w097.tif")
    got = {p.name: p.read_bytes() for p in (tmp_path / "raw/dem").iterdir()}
    assert got == {"USGS_13_n33w096.tif": b"full tile from an earlier county", "USGS_13_n33w097.tif": b"whole"}


class _Resp:
    status_code = 200

    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self.body


class _Layer:
    """An ArcGIS layer of `n` points. `count` is what the server says it holds."""

    def __init__(self, n, count=None):
        self.n, self.count, self.wheres = n, n if count is None else count, set()

    def get(self, url, params=None, timeout=None):
        self.wheres.add(params.get("where"))
        if params.get("returnCountOnly"):
            return _Resp({"count": self.count})
        size, off = params["resultRecordCount"], params["resultOffset"]
        if size > 4:
            return _Resp({"error": {"code": 500, "message": "too large"}})
        ids = range(off, min(off + size, self.n))
        return _Resp({"features": [{"type": "Feature", "properties": {"A": i},
                                    "geometry": {"type": "Point", "coordinates": [i, i]}} for i in ids],
                      "exceededTransferLimit": off + size < self.n})


@pytest.mark.parametrize("n", [0, 3, 4, 8, 23])
def test_parallel_pages_equal_serial_pages(n):
    layer = _Layer(n)
    one, many = (fetch.arcgis_fetch(layer, "http://x", BBOX, ["A"], 8, 5, where="A > 0", workers=w) for w in (1, 4))
    assert list(one["A"]) == list(many["A"]) == list(range(n))
    assert layer.wheres == {"A > 0"}


def test_parallel_pages_refuse_a_short_download():
    with pytest.raises(RuntimeError, match="incomplete download: got 20 of 23"):
        fetch.arcgis_fetch(_Layer(20, count=23), "http://x", BBOX, ["A"], 4, 5, workers=4)


def test_finished_tiles_survive_a_failure(tmp_path):
    asked, broken = [], {"on": True}

    def get(tb):
        asked.append(tb)
        if broken["on"] and len(asked) == 4:
            raise requests.ConnectionError("dropped")
        return gpd.GeoDataFrame({"K": ["7"]}, geometry=[box(*tb)], crs=4326)

    with pytest.raises(requests.ConnectionError):
        fetch._each_tile(BBOX, 0.1, get, 1, tmp_path / "t")
    kept = len(list((tmp_path / "t").iterdir()))
    assert kept >= 3
    broken["on"] = False
    asked.clear()
    got = fetch._each_tile(BBOX, 0.1, get, 2, tmp_path / "t")
    assert len(asked) == 6 - kept  # tiles finished before the failure are not asked for again
    assert [g.geometry.iloc[0].bounds for g in got] == [box(*t).bounds for t in fetch.tiles(BBOX, 0.1)]


def _tile(tb):
    return gpd.GeoDataFrame({"K": ["7"]}, geometry=[box(*tb)], crs=4326)


def test_a_failed_tile_is_asked_for_again_and_the_others_carry_on(monkeypatch):
    waits, asked = [], []
    monkeypatch.setattr(fetch, "_pause", waits.append)

    def get(tb):
        asked.append(tb)
        if tb == first and asked.count(first) < 3:
            raise requests.ConnectionError("dropped")
        return _tile(tb)

    first = fetch.tiles(BBOX, 0.1)[0]
    got = fetch._each_tile(BBOX, 0.1, get, 1, None, stall_s=60, wait_s=5)
    assert len(got) == 6 and len(asked) == 8  # only the failed tile is repeated
    assert waits == [5, 10]


def test_tiles_give_up_when_nothing_finishes(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(fetch.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(fetch, "_pause", lambda s: clock.__setitem__(0, clock[0] + s))

    def get(tb):
        clock[0] += 20
        raise requests.ConnectionError("down")

    with pytest.raises(requests.ConnectionError):
        fetch._each_tile(BBOX, 0.1, get, 1, None, stall_s=60, wait_s=5)
    assert clock[0] <= 80  # not 20 s for every tile, over and over


def test_no_stall_time_means_no_second_try_even_if_the_clock_stands_still(monkeypatch):
    monkeypatch.setattr(fetch.time, "monotonic", lambda: 0.0)
    asked = []

    def get(tb):
        asked.append(tb)
        if len(asked) == 4:
            raise requests.ConnectionError("dropped")
        return _tile(tb)

    with pytest.raises(requests.ConnectionError):
        fetch._each_tile(BBOX, 0.1, get, 1, None)
    assert len(asked) == 4


def test_a_failure_that_waiting_cannot_fix_is_raised_at_once(monkeypatch):
    monkeypatch.setattr(fetch, "_pause", lambda s: pytest.fail("waited"))
    asked = []

    def get(tb):
        asked.append(tb)
        raise RuntimeError("no such column")

    with pytest.raises(RuntimeError, match="no such column"):
        fetch._each_tile(BBOX, 0.1, get, 1, None, stall_s=60)
    assert len(asked) == 1


class _GiantLayer:
    """Ten small shapes and one (id 99) that the server can only send alone and rounded."""

    def __init__(self, giant=True):
        self.giant, self.asked = giant, []

    def get(self, url, params=None, timeout=None):
        where = params["where"]
        self.asked.append(where)
        if params.get("returnIdsOnly"):
            assert where == "LEN > 300"
            return _Resp({"objectIds": [99] if self.giant else None})
        if where == "ID = 99":
            if params["resultOffset"] == 0 and "geometryPrecision" not in params:
                return _Resp({"error": {"code": 500, "message": "too large"}})
            ids = [99]
        else:
            assert where == "LEN <= 300 OR LEN IS NULL"
            ids = range(10)
        ids = ids[params["resultOffset"]:][:params["resultRecordCount"]]
        return _Resp({"features": [{"type": "Feature", "properties": {"ID": i},
                                    "geometry": {"type": "Point", "coordinates": [i, i]}} for i in ids]})


@pytest.mark.parametrize("giant", [True, False])
def test_giant_shapes_are_fetched_once_by_themselves(tmp_path, giant):
    layer = _GiantLayer(giant)
    got = fetch.arcgis_fetch_tiled(layer, "http://x", BBOX, ["ID"], 8, 5, 0.1, "ID", keep_dir=tmp_path / "t",
                                   big={"field": "LEN", "over": 300}, precision=6)
    assert list(got["ID"]) == [*range(10), *([99] if giant else [])]
    assert layer.asked.count("ID = 99") == (3 if giant else 0)  # in full, rounded, "any more?"; not per tile


def test_an_error_is_not_read_as_no_giant_shapes():
    class Broken:
        def get(self, *a, **k):
            return _Resp({"error": {"code": 400, "message": "no such field"}})

    with pytest.raises(RuntimeError, match="no such field"):
        fetch.arcgis_fetch_tiled(Broken(), "http://x", BBOX, ["ID"], 8, 5, 0.1, "ID",
                                 big={"field": "LEN", "over": 300})


@pytest.fixture
def run(tmp_path, monkeypatch):
    """run_fetch with two made-up sources whose downloads the test controls."""
    cfg = {"fetch": {"timeout_s": 5, "source_workers": 2, "resume_days": 7},
           "raw": {n: {"dir": f"raw/{n}"} for n in ("parcels", "dem", "soils")},
           "interim": {"manifest": "raw/manifest.json"}}
    (tmp_path / "raw/parcels").mkdir(parents=True)
    (tmp_path / "raw/parcels/p.shp").write_text("x")
    calls: list[str] = []
    fail: dict[str, BaseException] = {}

    def steps(sess, c, root, *a):
        def one(name):
            def go(bbox):
                calls.append(name)
                d = io.resolve_path(root, c["raw"][name]["dir"])
                d.mkdir(parents=True, exist_ok=True)
                (d / "part1").write_text("1")
                if name in fail:
                    raise fail[name]
                (d / "part2").write_text("2")
                return 2, str(d)
            return go
        return {n: one(n) for n in ("dem", "soils")}

    monkeypatch.setattr(fetch, "_session", lambda c: None)
    monkeypatch.setattr(fetch, "_county_name", lambda *a: "Test County, TX")
    monkeypatch.setattr(fetch, "_bbox_from_parcels", lambda c, r: (BBOX, 1))
    monkeypatch.setattr(fetch, "_source_steps", steps)
    monkeypatch.setattr(fetch, "_fetch_parcels", lambda *a: pytest.fail("parcels are already there"))
    monkeypatch.setattr(fetch, "_FULL_ORDER", ("dem", "soils"))

    def go(**k):
        calls.clear()
        return fetch.run_fetch(cfg, tmp_path, "48467", **k)
    return cfg, tmp_path, go, calls, fail


def test_a_half_downloaded_source_never_looks_finished(run):
    cfg, root, go, calls, fail = run
    fail["dem"] = requests.ConnectionError("dropped")
    lines = []
    stats = go(only=["dem", "soils"], progress=lines.append)
    assert {s["name"]: s["status"] for s in stats["sources"]} == {"dem": "FAILED", "soils": "ok"}
    assert fetch.missing_sources(cfg, root) == ["dem"]
    assert not (root / "raw/dem").exists() and (root / "raw/.partial/dem/part1").exists()
    assert len(lines) == 2 and any("2 of 2" in x for x in lines)

    fail.clear()
    stats = go()  # a plain fetch keeps what is there and only gets the rest
    assert calls == ["dem"] and stats["ok"] == 3
    assert sorted(p.name for p in (root / "raw/dem").iterdir()) == ["part1", "part2"]
    assert not (root / "raw/.partial").exists()
    by = {s["name"]: s for s in json.loads((root / "raw/manifest.json").read_text())["sources"]}
    assert by["dem"]["detail"] == str(root / "raw/dem")  # the real folder, not the temporary one
    assert by["soils"]["detail"] == "already downloaded" and by["soils"]["count"] == 2


def test_elevation_missing_a_tile_is_completed(run, monkeypatch):
    """An older version could stop between tiles and leave a folder that looked finished."""
    _, root, go, calls, _ = run
    (root / "raw/dem").mkdir()
    monkeypatch.setattr(fetch, "dem_tiles", lambda *b: [(33, 96), (33, 97)])
    (root / "raw/dem/USGS_13_n33w096.tif").write_text("x")
    go()
    assert "dem" in calls
    (root / "raw/dem/USGS_13_n33w097.tif").write_text("x")
    go()
    assert calls == []


def test_force_downloads_everything_again(run):
    _, root, go, calls, _ = run
    go(only=["dem", "soils"])
    (root / "raw/soils/mine.txt").write_text("the user's own note")
    go(only=["dem", "soils"], force=True)
    assert sorted(calls) == ["dem", "soils"]
    assert (root / "raw/soils/mine.txt").exists()  # only files of the same name are replaced


def test_stopping_keeps_finished_sources_and_their_record(run):
    cfg, root, go, _, _ = run

    def stop(line):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        go(only=["dem", "soils"], progress=stop)
    manifest = json.loads((root / "raw/manifest.json").read_text())
    assert manifest["county_name"] == "Test County, TX" and len(manifest["sources"]) == 1
    assert not fetch._stop.is_set()  # a later run in the same process starts clean
    assert go()["ok"] == 3


def test_ctrl_c_says_how_to_carry_on(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from parcels import cli

    def stop(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_load", lambda county=None: ({"run": {}}, tmp_path, "48467"))
    monkeypatch.setattr(cli.pipeline, "run_pipeline", stop)
    r = CliRunner().invoke(cli.app, ["run"])
    assert r.exit_code == 130 and "Run the same command again to carry on" in r.output


def test_download_tries_again_after_a_drop(tmp_path):
    class Dropping:
        n = 0

        def get(self, url, **k):
            self.n += 1
            if self.n == 1:
                raise requests.ConnectionError("dropped")
            return self

        __enter__ = lambda self: self  # noqa: E731
        __exit__ = lambda self, *a: None  # noqa: E731
        raise_for_status = lambda self: None  # noqa: E731
        iter_content = lambda self, chunk_size: [b"ab", b"c"]  # noqa: E731

    assert fetch._download(Dropping(), "http://x", tmp_path / "f", 5, False, retries=1) == 3
    with pytest.raises(requests.ConnectionError):
        fetch._download(Dropping(), "http://x", tmp_path / "g", 5, False)


def test_a_source_that_arrives_late_is_scored(tmp_path, monkeypatch):
    """Saved steps were worked out without the new layer, so they must not be reused."""
    cfg = {"run": {"reuse_interim": True},
           "raw": {"parcels": {"dir": "raw/parcels"}, "soils": {"dir": "raw/soils", "optional": True}},
           "interim": {k: f"interim/{k}" for k in ("filtered", "funnel", "enriched", "enrich_meta", "scored")}}
    for f in ("raw/parcels/p.shp", *cfg["interim"].values()):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("x")
    status = {"now": "FAILED"}
    monkeypatch.setattr(pipeline.fetch_mod, "run_fetch", lambda *a, **k: {
        "county_name": "T", "ok": 0, "total": 1,
        "sources": [{"name": "soils", "status": status["now"], "detail": "d"}]})
    for stage, (mod, fn) in pipeline._STAGE_FNS.items():
        def fake(c, r, s=stage):
            for k in ("filtered", "funnel") if s == "filter" else ("enriched" if s == "enrich" else "scored",):
                (r / c["interim"][k]).write_text("x")
        monkeypatch.setattr(mod, fn, fake)
    monkeypatch.setattr(pipeline, "export_all", lambda *a, **k: {})
    assert set(pipeline.run_pipeline(cfg, tmp_path, "48467")["stages"].values()) == {"reused"}
    status["now"] = "ok"
    assert set(pipeline.run_pipeline(cfg, tmp_path, "48467")["stages"].values()) == {"computed"}
