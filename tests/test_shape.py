"""M4 criterion 7: shape sub-score extremes.

A compact square scores full shape points; a long thin strip scores zero. The
Polsby-Popper values come from real geometry via enrich.polsby_popper so the
shape pipeline is exercised end to end.
"""

from __future__ import annotations

import geopandas as gpd
from shapely.geometry import box

from parcels import enrich, scoring


def test_square_scores_full_shape(scoring_cfg):
    # 400 m square: PP = pi/4 ~= 0.785 >= pp_full (0.70) -> full 10
    g = gpd.GeoDataFrame(geometry=[box(0, 0, 400, 400)], crs=32138)
    pp = enrich.polsby_popper(g).iloc[0]
    assert pp >= scoring_cfg["scoring"]["shape"]["pp_full"]
    assert scoring.s_shape(pp, scoring_cfg) == scoring_cfg["scoring"]["weights"]["shape"]


def test_strip_scores_zero_shape(scoring_cfg):
    # 100 x 1600 m strip: PP = 4*pi*160000 / 3400^2 ~= 0.174 <= pp_zero (0.20) -> 0
    g = gpd.GeoDataFrame(geometry=[box(0, 0, 100, 1600)], crs=32138)
    pp = enrich.polsby_popper(g).iloc[0]
    assert pp <= scoring_cfg["scoring"]["shape"]["pp_zero"]
    assert scoring.s_shape(pp, scoring_cfg) == 0.0
