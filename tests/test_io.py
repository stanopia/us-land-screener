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


def _dup_pair():
    import geopandas as gpd
    from shapely.geometry import box
    # identical geometry; the ONLY difference in non-null count is mail_addr.
    return gpd.GeoDataFrame(
        {"prop_id": ["1", "2"], "mkt_value": [100.0, 100.0], "mail_addr": [None, "X"]},
        geometry=[box(0, 0, 1, 1), box(0, 0, 1, 1)], crs=32138,
    )


def test_dedupe_most_non_null_counts_mail_by_default():
    # without an exclude list, the mail-richer row wins the completeness tiebreak.
    out = io.dedupe_polygons(_dup_pair(), ["most_non_null", "mkt_value_desc", "prop_id_asc"])
    assert list(out["prop_id"]) == ["2"]


def test_newest_mtime(tmp_path):
    import os
    assert io.newest_mtime(tmp_path / "nope") is None      # missing dir
    d = tmp_path / "src"
    (d / "sub").mkdir(parents=True)
    older, newer = d / "a.txt", d / "sub" / "b.txt"        # recursive (a .gdb is a dir)
    older.write_text("x")
    newer.write_text("y")
    os.utime(older, (1_600_000_000, 1_600_000_000))
    os.utime(newer, (1_700_000_000, 1_700_000_000))
    assert io.newest_mtime(d) == 1_700_000_000.0


def test_dedupe_non_null_exclude_ignores_mail_fields():
    # D29: excluding mail_addr makes the counts equal, so the tiebreak falls
    # through to mkt_value (tied) then prop_id_asc -> the lowest prop_id survives.
    out = io.dedupe_polygons(
        _dup_pair(), ["most_non_null", "mkt_value_desc", "prop_id_asc"],
        non_null_exclude=["mail_addr"],
    )
    assert list(out["prop_id"]) == ["1"]
