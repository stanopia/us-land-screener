"""Phase 1 offline tests: county resolution/templating, DEM tile math, and the
ArcGIS paging that halves on HTTP 500 (the M1 bug). No sockets: a fake session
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
