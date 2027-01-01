"""Test fixtures + a hard network block.

An autouse fixture replaces ``socket.socket`` with a callable that raises, so any
code path that opens a socket fails loudly. requests -> urllib3 ->
socket.create_connection -> socket.socket, so patching socket.socket is enough.
No pytest-socket dependency.

Synthetic geodata fixtures are written to ``tmp_path`` (never ``tests/fixtures``
or ``data/raw``) so the discovery/inspection/profile logic can be tested offline.
"""

from __future__ import annotations

import socket
from pathlib import Path

import geopandas as gpd
import pyogrio
import pytest
from shapely.geometry import Point, box

from parcels.config import load_config


def pytest_collection_modifyitems(items):
    """Sort every test into one kind, so `pytest -m unit` and friends work (docs/testing.md).

    e2e is marked by hand. Any other test that touches files in a temporary folder is an
    integration test, and the rest are unit tests."""
    for item in items:
        if not item.get_closest_marker("e2e"):
            on_disk = {"tmp_path", "tmp_path_factory"} & set(item.fixturenames)
            item.add_marker("integration" if on_disk or item.get_closest_marker("integration") else "unit")


class NetworkBlocked(OSError):
    """Raised when test code tries to open a socket."""


@pytest.fixture(scope="session")
def scoring_cfg() -> dict:
    """The real shipped config, so scoring tests guard the actual thresholds."""
    return load_config(Path(__file__).parents[1] / "config.yaml")


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def _blocked(*args, **kwargs):
        raise NetworkBlocked("network access is disabled during tests")

    monkeypatch.setattr(socket, "socket", _blocked)
    yield


@pytest.fixture(autouse=True)
def _clean_workspace_env(monkeypatch):
    """PARCELS_ROOT/PARCELS_CONFIG steer the CLI; clear them so a
    developer's exported shell env can't silently redirect CLI/locate tests."""
    monkeypatch.delenv("PARCELS_ROOT", raising=False)
    monkeypatch.delenv("PARCELS_CONFIG", raising=False)
    yield


@pytest.fixture
def tiny_gdf() -> gpd.GeoDataFrame:
    """4 points, EPSG:4326, with null/blank variants for null-rate testing."""
    return gpd.GeoDataFrame(
        {
            "PROP_ID": ["1", "2", "3", "4"],
            "TAX_YEAR": [2025, 2025, 2025, 2025],
            "OWNER": ["A", None, "", "   "],
            "MKT_VAL": [100.0, None, 0.0, 5.0],
            "DATE_ACQ": ["2020-01-01", "2019-06-01", "2001-03-03", "2024-12-31"],
        },
        geometry=[
            Point(-96.3, 32.6),
            Point(-96.31, 32.61),
            Point(-96.32, 32.62),
            Point(-96.33, 32.63),
        ],
        crs=4326,
    )


def write_shp(gdf: gpd.GeoDataFrame, path: Path, crs: bool = True) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    g = gdf.copy()
    if not crs:
        g = g.set_crs(None, allow_override=True)
    g.to_file(path, engine="pyogrio")
    return path


def write_gdb(gdf: gpd.GeoDataFrame, path: Path, layers: list[str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    for i, layer in enumerate(layers):
        pyogrio.write_dataframe(gdf, path, driver="OpenFileGDB", layer=layer, append=i > 0)
    return path


def write_tif(path: Path, crs, west: float, north: float, n: int = 10, res: float = 0.1) -> Path:
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    path.parent.mkdir(parents=True, exist_ok=True)
    data = np.zeros((n, n), dtype="float32")
    transform = from_origin(west, north, res, res)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=n,
        width=n,
        count=1,
        dtype="float32",
        crs=crs,
        transform=transform,
        nodata=-9999.0,
    ) as ds:
        ds.write(data, 1)
    return path


@pytest.fixture
def helpers():
    """Expose the writers + a box helper to tests."""
    return {"write_shp": write_shp, "write_gdb": write_gdb, "write_tif": write_tif, "box": box}
