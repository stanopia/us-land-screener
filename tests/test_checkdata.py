"""Offline tests for check-data logic and CLI exit codes."""

from __future__ import annotations

import shutil

import yaml
from typer.testing import CliRunner

from parcels import checkdata
from parcels.cli import app

runner = CliRunner()


def test_bbox_union_contains():
    # two tiles side by side covering a straddling target
    tiles = [(-97, 32, -96, 33), (-96, 32, -95, 33)]
    assert checkdata.bbox_union_contains(tiles, (-96.5, 32.4, -95.5, 32.6)) is True
    assert checkdata.bbox_union_contains(tiles, (-96.5, 32.4, -94.5, 32.6)) is False


def _mini_cfg():
    return {
        "project": {"default_fips": "48257"},
        "raw": {
            "parcels": {
                "kind": "vector",
                "dir": "data/raw/parcels",
                "glob": ["*.gdb", "*.shp"],
                "layer": None,
            },
            "dem": {"kind": "raster", "dir": "data/raw/dem", "glob": "*.tif"},
        },
        "check_data": {"dem_must_cover": "parcels"},
    }


def _build_tree(tmp_path, tiny_gdf, helpers):
    helpers["write_shp"](tiny_gdf, tmp_path / "data/raw/parcels/p.shp")
    # DEM tile (EPSG:4326) that fully covers the tiny_gdf points
    helpers["write_tif"](tmp_path / "data/raw/dem/t.tif", 4326, -96.6, 32.9, n=60, res=0.02)


def test_check_all_ok_then_missing(tmp_path, tiny_gdf, helpers):
    _build_tree(tmp_path, tiny_gdf, helpers)
    cfg = _mini_cfg()
    results = {r.source: r for r in checkdata.check_all(cfg, tmp_path)}
    assert results["parcels"].ok
    assert results["dem"].ok
    assert any("fully covered: yes" in n for n in results["dem"].notes)

    shutil.rmtree(tmp_path / "data/raw/parcels")
    results = {r.source: r for r in checkdata.check_all(cfg, tmp_path)}
    assert results["parcels"].ok is False
    assert results["dem"].ok is True


def test_cli_check_data_exit_codes(tmp_path, tiny_gdf, helpers, monkeypatch):
    _build_tree(tmp_path, tiny_gdf, helpers)
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(_mini_cfg()))
    monkeypatch.chdir(tmp_path)

    res = runner.invoke(app, ["check-data"])
    assert res.exit_code == 0, res.output
    assert "OK - 2/2" in res.output

    shutil.rmtree(tmp_path / "data/raw/parcels")
    res = runner.invoke(app, ["check-data"])
    assert res.exit_code == 1
    assert "parcels" in res.output and "FAILED" in res.output


def _cfg_with_optional():
    cfg = _mini_cfg()
    cfg["raw"]["wetlands"] = {
        "kind": "vector", "dir": "data/raw/wetlands", "glob": ["*.shp"],
        "layer": None, "optional": True,
    }
    return cfg


def test_optional_source_missing_warns_not_fails(tmp_path, tiny_gdf, helpers):
    _build_tree(tmp_path, tiny_gdf, helpers)  # parcels + dem present; wetlands absent
    results = checkdata.check_all(_cfg_with_optional(), tmp_path)
    by = {r.source: r for r in results}
    assert by["wetlands"].ok is False and by["wetlands"].optional is True
    assert all(r.ok or r.optional for r in results)  # exit contract: no failure
    report = checkdata.format_report(results, tmp_path)
    assert "WARN" in report and "optional missing: wetlands" in report


def test_cli_check_data_optional_missing_exit_0(tmp_path, tiny_gdf, helpers, monkeypatch):
    _build_tree(tmp_path, tiny_gdf, helpers)
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(_cfg_with_optional()))
    monkeypatch.chdir(tmp_path)
    res = runner.invoke(app, ["check-data"])
    assert res.exit_code == 0, res.output
    assert "WARN" in res.output and "wetlands" in res.output


def test_two_rasters_coverage_note_only_on_dem(tmp_path, tiny_gdf, helpers):
    _build_tree(tmp_path, tiny_gdf, helpers)  # parcels + dem
    helpers["write_tif"](tmp_path / "data/raw/canopy/c.tif", 4326, -96.6, 32.9, n=60, res=0.02)
    cfg = _mini_cfg()
    cfg["raw"]["canopy"] = {"kind": "raster", "dir": "data/raw/canopy",
                            "glob": "*.tif", "optional": True}
    by = {r.source: r for r in checkdata.check_all(cfg, tmp_path)}
    assert by["dem"].ok and by["canopy"].ok  # both rasters checked (no overwrite)
    assert any("coverage:" in n for n in by["dem"].notes)       # coverage note on dem
    assert not any("coverage:" in n for n in by["canopy"].notes)  # not on canopy
