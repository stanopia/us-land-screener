"""Offline tests for io discovery/selection/inspection."""

from __future__ import annotations

from pathlib import Path

import pytest

from parcels import io


def test_discover_missing_dir_returns_empty():
    assert io.discover(Path("/nonexistent/xyz"), ["*.shp"]) == []


def test_discover_finds_shp_and_gdb(tmp_path, tiny_gdf, helpers):
    helpers["write_shp"](tiny_gdf, tmp_path / "a.shp")
    helpers["write_gdb"](tiny_gdf, tmp_path / "b.gdb", ["only"])
    found = io.discover(tmp_path, ["*.shp", "*.gdb"])
    names = sorted(p.name for p in found)
    assert names == ["a.shp", "b.gdb"]


def test_inspect_vector_crs_present(tmp_path, tiny_gdf, helpers):
    p = helpers["write_shp"](tiny_gdf, tmp_path / "p.shp")
    info = io.inspect_vector("parcels", io.VectorRef(p, "p"))
    assert info.crs == "EPSG:4326"
    assert info.features == 4
    assert "PROP_ID" in info.fields


def test_inspect_vector_crs_absent(tmp_path, tiny_gdf, helpers):
    p = helpers["write_shp"](tiny_gdf, tmp_path / "noprj.shp", crs=False)
    info = io.inspect_vector("parcels", io.VectorRef(p, "noprj"))
    assert info.crs is None


def test_select_vector_gdb_layer_case_insensitive(tmp_path, tiny_gdf, helpers):
    gdb = helpers["write_gdb"](tiny_gdf, tmp_path / "nfhl.gdb", ["S_Fld_Haz_Ar", "S_BFE"])
    ref, _ = io.select_vector("nfhl", [gdb], "s_fld_haz_ar")
    assert ref.layer == "S_Fld_Haz_Ar"


def test_select_vector_layer_none_ambiguous(tmp_path, tiny_gdf, helpers):
    gdb = helpers["write_gdb"](tiny_gdf, tmp_path / "two.gdb", ["L1", "L2"])
    with pytest.raises(io.DataError) as e:
        io.select_vector("x", [gdb], None)
    assert "L1" in str(e.value) and "L2" in str(e.value)


def test_select_vector_shp_stem_match(tmp_path, tiny_gdf, helpers):
    helpers["write_shp"](tiny_gdf, tmp_path / "S_FLD_HAZ_AR.shp")
    helpers["write_shp"](tiny_gdf, tmp_path / "S_BFE.shp")
    cands = io.discover(tmp_path, "*.shp")
    ref, _ = io.select_vector("nfhl", cands, "S_Fld_Haz_Ar")
    assert ref.path.stem == "S_FLD_HAZ_AR"


def test_select_vector_no_candidates_raises():
    with pytest.raises(io.DataError):
        io.select_vector("parcels", [], None)


def test_inspect_raster_crs(tmp_path, helpers):
    p = helpers["write_tif"](tmp_path / "t.tif", 4269, -97.0, 33.0)
    ri = io.inspect_raster("dem", p)
    assert ri.crs == "EPSG:4269"
    assert ri.is_geographic is True


def test_crs_label():
    assert io.crs_label("EPSG:2277") == "EPSG:2277"
    assert io.crs_label(None) is None
