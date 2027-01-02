"""Offline test: the Folium map builder renders grade colours, a legend, and
the sub-scores in popups. Building a map is offline (tiles are URL refs, not
fetched), so this runs under the socket block.
"""

from __future__ import annotations

import geopandas as gpd
import pandas as pd
from shapely.geometry import box

from parcels import export_map, summary


def _mini_scored() -> gpd.GeoDataFrame:
    rows = []
    for i, grade in enumerate(["A", "B", "C"]):
        rows.append(
            {
                "prop_id": str(i), "gis_acres": 40.0, "owner_name": "SMITH FAMILY TRUST",
                "score": 80.0 - 15 * i, "grade": grade,
                "s_flat": 20.0, "s_road": 20.0, "s_city": 20.0, "s_growth": 10.0,
                "s_shape": 8.0, "s_owner": 2.0,
                "s_wetlands": 8.0, "s_soils": 0.0, "s_canopy": 4.0, "s_value": 5.0,
                "pct_floodplain": 1.0, "value_ratio": 0.75,
                "flags": "no_acq_date", "rank": i + 1,
            }
        )
    df = pd.DataFrame(rows)
    geom = [box(780000 + 500 * i, 2100000, 780400 + 500 * i, 2100400) for i in range(len(df))]
    return gpd.GeoDataFrame(df, geometry=geom, crs=32138)


def test_build_map_grades_legend_and_subscore_popups(scoring_cfg):
    m = export_map.build_map(_mini_scored(), None, None, None, scoring_cfg)
    html = m.get_root().render()
    # three grade colours present (legend + fills)
    for color in export_map.GRADE_COLORS.values():
        assert color in html
    # popups carry the sub-scores by their CSV names
    for k in ["s_flat", "s_road", "s_city", "s_growth", "s_shape", "s_owner",
              "s_wetlands", "s_soils", "s_canopy", "s_value"]:
        assert k in html
    # legend and keyless basemap
    assert "Grade" in html
    assert "basemap.nationalmap.gov" in html and "USGS National Map" in html  # shareable photos, with credit (D66)
    assert "arcgisonline" in html.lower()  # keyless Esri tiles (street + satellite)
    # no CartoDB / api-key / OSM basemap slipped back in
    assert "apikey" not in html.lower() and "cartodb" not in html.lower()


def test_build_map_top50_outline_layer(scoring_cfg):
    # top_n=1 -> only rank 1 is outlined; both parcel and top layers carry popups
    cfg = {**scoring_cfg, "ranking": {"top_n": 1}}
    m = export_map.build_map(_mini_scored(), None, None, None, cfg)
    html = m.get_root().render()
    assert "Top 50 (outlined)" in html
    assert html.count("bindPopup") == 2  # parcels-by-grade + top-50 both clickable


def test_a_missing_land_layer_is_called_provisional(scoring_cfg):
    ok, gone = {"status": "ok", "n_missing": 3}, {"status": "missing: no files", "n_missing": 9}
    assert summary.provisional_note(scoring_cfg, {}) is None
    assert summary.provisional_note(scoring_cfg, {"env": {"wetlands": ok, "soils": ok}}) is None
    note = summary.provisional_note(scoring_cfg, {"env": {"wetlands": gone, "soils": ok, "canopy": gone}})
    assert "Provisional" in note and "Wetlands and Tree cover" in note and "Run this county again" in note
    html = export_map.build_map(_mini_scored(), None, None, None, scoring_cfg, note).get_root().render()
    assert note in html
    assert "Provisional" not in export_map.build_map(_mini_scored(), None, None, None, scoring_cfg).get_root().render()
    s = {"county": "X", "tax_year": 1, "funnel": [], "grades": dict.fromkeys("ABC", 0), "scored": 0,
         "value_suspect": 0, "acs_growth_window": None}
    assert "PROVISIONAL" in summary.format_summary({**s, "provisional": True})
    assert "PROVISIONAL" not in summary.format_summary({**s, "provisional": False})
