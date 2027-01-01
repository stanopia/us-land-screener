"""export_public: write out/<fips>/parcels_public.csv, an owner-free table of every
scored parcel, for analysis and for sharing.

The columns are an explicit ALLOWLIST: a column added to the top-50 CSV later does
not reach this file until someone adds it here on purpose. Left out: owner_name and
all mailing fields, and `situs`, because an owner's site address is often also their
mailing address. Names, order, rounding, and row order match the top-50 CSV.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pandas as pd

from . import export_csv, io

PUBLIC_COLUMNS = [
    "rank", "prop_id", "geo_id",
    "gis_acres", "stat_land_use", "mkt_value", "value_per_acre", "date_acq", "hold_years",
    "pct_floodplain", "mean_slope_pct", "dist_major_road_mi", "nearest_major_road",
    "dist_city_mi", "nearest_city", "inside_city", "tract_geoid", "tract_growth_pct",
    "polsby_popper", "pct_wetland", "pct_canopy", "soil_septic_rating",
    "soil_dwelling_rating", "soil_rating", "comp_n", "comp_median_vpa", "value_ratio",
    "s_flat", "s_road", "s_city", "s_growth", "s_shape", "s_owner",
    "s_wetlands", "s_soils", "s_canopy", "s_value",
    "score", "grade", "offer_low", "offer_high", "flags", "lat", "lon", "maps_url",
]

# Every standard field that names an owner or says where they live.
PRIVATE_COLUMNS = ("owner_name", "mail_city", "mail_state", "mail_addr", "mail_line1", "mail_line2",
                   "mail_zip", "situs")


def drop_private(scored: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """The scored parcels without owner details, so nothing built from them can show any."""
    return scored.drop(columns=[c for c in PRIVATE_COLUMNS if c in scored])


def build_public(scored: gpd.GeoDataFrame, cfg: dict) -> pd.DataFrame:
    """Every scored parcel, by rank, in PUBLIC_COLUMNS order (pure)."""
    all_rows = {**cfg, "ranking": {**cfg["ranking"], "top_n": len(scored)}}
    return export_csv.build_top50(scored, all_rows)[PUBLIC_COLUMNS]


def run_export_public(cfg: dict, root: Path) -> tuple[Path, int]:
    scored = io.read_geoparquet(io.resolve_path(root, cfg["interim"]["scored"]))
    table = build_public(scored, cfg)
    path = io.resolve_path(root, cfg["output"]["public_csv"])
    path.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(path, index=False, lineterminator="\n")
    return path, len(table)
