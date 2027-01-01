"""The made-up county (scripts/build_sample_county.py) runs through the real pipeline,
offline, and holds no real owner or place."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import geopandas as gpd
import pytest

from parcels import pipeline
from parcels.config import load_config, resolve_county

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_sample_county", REPO / "scripts" / "build_sample_county.py")
sample = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sample)


@pytest.fixture(scope="module")
def workspace(tmp_path_factory):
    ws = tmp_path_factory.mktemp("sample")
    sample.build(ws)
    return ws


def test_runs_with_no_download_and_no_real_names(workspace):
    cfg, fips = resolve_county(load_config(workspace / "config.yaml"), sample.FIPS, root=workspace)
    assert cfg["project"]["county_name"] == sample.NAME
    result = pipeline.run_pipeline(cfg, workspace, fips)
    assert result["fetch"] is None
    scored = gpd.read_parquet(workspace / f"data/interim/{fips}/scored.parquet")
    assert len(scored) > 1000 and set(scored["grade"]) == {"A", "B", "C"}
    assert scored["owner_name"].str.startswith("MADE-UP OWNER").all()
    for name in ("top50.csv", "map.html", "parcel_01.pdf", "run_summary.json"):
        assert (workspace / "out" / fips / name).exists()
