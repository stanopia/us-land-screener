"""export_csv: write out/top50.csv with the DATA MODEL header in SPEC order.

Columns and their order are fixed by the SPEC (criterion 9). Sub-scores and the
total are written to config csv_decimals (2); a few other floats are rounded for
readability only (this never affects the sub-score-sum or ranking checks).
value_suspect rows show ``n/a`` in both offer columns (D9). lat/lon are the
parcel centroid in WGS84 and maps_url is a Google Maps link to that point. See M5.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pandas as pd

from . import io

CSV_COLUMNS = [
    "rank", "prop_id", "geo_id", "owner_name", "mail_city", "mail_state", "situs",
    "gis_acres", "stat_land_use", "mkt_value", "value_per_acre", "date_acq", "hold_years",
    "pct_floodplain", "mean_slope_pct", "dist_major_road_mi", "nearest_major_road",
    "dist_city_mi", "nearest_city", "inside_city", "tract_geoid", "tract_growth_pct",
    "polsby_popper", "pct_wetland", "pct_canopy", "soil_septic_rating",
    "soil_dwelling_rating", "soil_rating", "comp_n", "comp_median_vpa", "value_ratio",
    "s_flat", "s_road", "s_city", "s_growth", "s_shape", "s_owner",
    "s_wetlands", "s_soils", "s_canopy", "s_value",
    "score", "grade", "offer_low", "offer_high", "flags", "lat", "lon", "maps_url",
]

_SCORE_COLS = ["s_flat", "s_road", "s_city", "s_growth", "s_shape", "s_owner",
               "s_wetlands", "s_soils", "s_canopy", "s_value", "score"]

# readability-only rounding (sub-scores/total use csv_decimals; these do not feed
# any acceptance check).
_ROUND = {
    "gis_acres": 2, "value_per_acre": 2, "pct_floodplain": 2, "mean_slope_pct": 2,
    "dist_major_road_mi": 3, "dist_city_mi": 3, "tract_growth_pct": 1, "polsby_popper": 3,
    "pct_wetland": 2, "pct_canopy": 1, "soil_septic_rating": 3, "soil_dwelling_rating": 3,
    "soil_rating": 3, "comp_median_vpa": 2, "value_ratio": 3, "lat": 6, "lon": 6,
}


def _maps_url(lat: float, lon: float) -> str:
    return f"https://www.google.com/maps/search/?api=1&query={lat:.6f},{lon:.6f}"


def build_top50(scored: gpd.GeoDataFrame, cfg: dict) -> pd.DataFrame:
    """Return the top-N rows (by rank) as a plain DataFrame in CSV column order."""
    top_n = cfg["ranking"]["top_n"]
    g = scored.sort_values("rank", kind="stable").head(top_n).copy()

    cent = g.geometry.centroid.to_crs(cfg["crs"]["wgs84"])
    g["lat"] = cent.y.to_numpy().round(6)
    g["lon"] = cent.x.to_numpy().round(6)
    g["maps_url"] = [_maps_url(la, lo) for la, lo in zip(g["lat"], g["lon"])]

    dec = cfg["output"]["csv_decimals"]
    for c in _SCORE_COLS:
        g[c] = g[c].round(dec)
    for c, n in _ROUND.items():
        g[c] = g[c].round(n)

    # offers: n/a where value_suspect left them null (D9)
    g["offer_low"] = g["offer_low"].map(lambda v: "n/a" if pd.isna(v) else int(v))
    g["offer_high"] = g["offer_high"].map(lambda v: "n/a" if pd.isna(v) else int(v))

    return g[CSV_COLUMNS].reset_index(drop=True)


def run_export_csv(cfg: dict, root: Path) -> tuple[Path, int]:
    scored = io.read_geoparquet(io.resolve_path(root, cfg["interim"]["scored"]))
    table = build_top50(scored, cfg)
    path = io.resolve_path(root, cfg["output"]["csv"])
    path.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(path, index=False, lineterminator="\n")
    return path, len(table)
