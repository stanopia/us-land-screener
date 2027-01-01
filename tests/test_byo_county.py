"""End-to-end offline proof that a non-TX county runs on bring-your-own parcels.
A fabricated Oklahoma County (40109): auto-UTM CRS (26914), TIGER roads,
BYO parcel file mapped by field_map.file, home state OK. No network (socket block;
ACS from a fixture cache). This is the first synthetic full-pipeline test."""

from __future__ import annotations

import copy
import json

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import box

from parcels import enrich as enrich_mod
from parcels import export_csv, export_map, export_pdf, filters, scoring, summary
from parcels.config import resolve_county

UTM = 26914  # NAD83 / UTM 14N (Oklahoma City)


def _sq(cx, cy, side=402.336):  # a `side`-metre square (402.336 m ~= 40 acres) in UTM
    return box(cx, cy, cx + side, cy + side)


def _to4326(gdf):
    return gdf.to_crs(4326)


def _fixtures(tmp_path):
    def _w(gdf, rel):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        _to4326(gdf).to_file(p)

    # center near Oklahoma City, in UTM metres
    cx, cy = gpd.GeoSeries.from_xy([-97.40], [35.55], crs=4326).to_crs(UTM).iloc[0].coords[0]

    # 3 parcels, 40 ac each, offset so they don't touch; one is a government owner
    parcels = gpd.GeoDataFrame(
        {"PIN": ["1", "2", "3"],
         "OWNER": ["SMITH FAMILY TRUST", "JONES LLC", "OKLAHOMA COUNTY"],
         "MAILST": ["TX", "OK", "OK"], "MAILCITY": ["Dallas", "Tulsa", "Oklahoma City"],
         "MKT": [200000.0, 200000.0, 200000.0], "IMP": [0.0, 0.0, 0.0]},
        geometry=[_sq(cx, cy), _sq(cx + 600, cy), _sq(cx + 1200, cy)], crs=UTM)
    _w(parcels, "data/raw/40109/parcels/parcels.shp")

    # NFHL SFHA polygon far away -> 0% flood
    _w(gpd.GeoDataFrame({"SFHA_TF": ["T"]}, geometry=[_sq(cx + 50000, cy + 50000)], crs=UTM),
       "data/raw/40109/nfhl/nfhl.shp")

    # roads: an S1400 local road 10 m south of the parcels (frontage), an S1100 "I-40" 2 km north (major)
    roads = gpd.GeoDataFrame(
        {"LINEARID": ["a", "b"], "FULLNAME": ["Rural Rd", "I-40"], "RTTYP": ["M", "I"],
         "MTFCC": ["S1400", "S1100"]},
        geometry=[box(cx - 100, cy - 10, cx + 2000, cy - 9),
                  box(cx - 100, cy + 2000, cx + 2000, cy + 2001)], crs=UTM)
    _w(roads, "data/raw/40109/roads/roads.shp")

    _w(gpd.GeoDataFrame({"NAME": ["Oklahoma City"], "LSAD": ["25"]},
                        geometry=[_sq(cx + 3000, cy + 3000, 1000)], crs=UTM),
       "data/raw/40109/tiger_places/places.shp")

    _w(gpd.GeoDataFrame({"GEOID": ["40109100100"]},
                        geometry=[box(cx - 5000, cy - 5000, cx + 5000, cy + 5000)], crs=UTM),
       "data/raw/40109/tiger_tracts/tracts.shp")

    # flat DEM (zeros -> slope 0) covering the parcels' lon/lat
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    dem = tmp_path / "data/raw/40109/dem/dem.tif"
    dem.parent.mkdir(parents=True, exist_ok=True)
    # fine grid (~100 m cells) so the parcels span many cells (np.gradient needs >=2/axis)
    with rasterio.open(dem, "w", driver="GTiff", height=120, width=120, count=1, dtype="float32",
                       crs="EPSG:4326", transform=from_origin(-97.46, 35.61, 0.001, 0.001),
                       nodata=-9999.0) as ds:
        ds.write(np.zeros((120, 120), "float32"), 1)

    # ACS cache: 25% growth 2021->2024 for the one tract (schema matches the real cache)
    ai = tmp_path / "data/interim/40109"
    ai.mkdir(parents=True, exist_ok=True)
    (ai / "acs_2021.json").write_text(json.dumps({"vintage": 2021, "source": "test",
                                                  "pop": {"40109100100": 1000}}))
    (ai / "acs_2024.json").write_text(json.dumps({"vintage": 2024, "source": "test",
                                                  "pop": {"40109100100": 1250}}))


def _cfg(scoring_cfg):
    cfg = copy.deepcopy(scoring_cfg)
    cfg["field_map"]["file"] = {
        "prop_id": "PIN", "owner_name": "OWNER", "mail_state": "MAILST", "mail_city": "MAILCITY",
        "mkt_value": "MKT", "imp_value": "IMP", "tax_year": {"value": 2024},
        "geo_id": None, "mail_addr": None, "mail_line1": None, "mail_line2": None, "mail_zip": None,
        "situs": None, "stat_land_use": None, "land_value": None, "legal_acres": None,
        "date_acq": None,
    }
    return cfg


@pytest.mark.e2e
def test_byo_oklahoma_county_end_to_end(tmp_path, scoring_cfg):
    _fixtures(tmp_path)
    cfg, fips = resolve_county(_cfg(scoring_cfg), "40109", root=tmp_path)

    # de-TX config resolved correctly
    assert cfg["crs"]["working"] == UTM and cfg["crs"]["working_basis"].startswith("utm_auto")
    assert cfg["project"]["state_abbr"] == "OK"

    funnel, stats, _ = filters.run_filter(cfg, tmp_path)
    clean = gpd.read_parquet(tmp_path / "data/interim/40109/parcels_clean.parquet")
    assert clean.crs.to_epsg() == UTM
    assert abs(clean["gis_acres"].iloc[0] - 40.0) < 0.1           # 402.336 m square in UTM
    assert stats["survivors"] == 2                                 # OKLAHOMA COUNTY excluded (gov)
    assert next(s for s in funnel if s["stage"] == "excl_gov")["removed"] == 1

    enrich_mod.run_enrich(cfg, tmp_path)
    enr = gpd.read_parquet(tmp_path / "data/interim/40109/enriched.parquet").set_index("prop_id")
    assert bool(enr.loc["1", "out_of_state"]) and not bool(enr.loc["2", "out_of_state"])  # TX vs OK
    assert enr["mean_slope_pct"].max() == 0.0
    assert abs(enr["tract_growth_pct"].iloc[0] - 25.0) < 0.5
    assert set(enr["nearest_major_road"]) == {"I-40"}             # S1400 local is not "major"

    scoring.run_score(cfg, tmp_path)
    scored = gpd.read_parquet(tmp_path / "data/interim/40109/scored.parquet")
    flags = ";".join(scored["flags"])
    for f in ("imp_zero_fallback", "no_acq_date", "no_wetland_data", "no_canopy_data",
              "no_soil_data", "no_comps"):
        assert f in flags

    path, n = export_csv.run_export_csv(cfg, tmp_path)
    assert n == 2 and "tax_year" not in pd.read_csv(path).columns
    _, s = summary.run_summary(cfg, tmp_path)
    assert s["tax_year"] == 2024
    notes = " ".join(s["notes"])
    assert "projection: EPSG:26914" in notes and "Parcels: these come from your own file" in notes
    assert "Texas" not in notes
    assert "Roads: from the 2024 Census road map" in notes
    assert "count as vacant only because" in notes  # D43
    assert isinstance(s["staleness"], dict)

    export_map.run_export_map(cfg, tmp_path)
    export_pdf.run_export_pdf(cfg, tmp_path)
    assert (tmp_path / "out/40109/map.html").exists()
    assert (tmp_path / "out/40109/parcel_01.pdf").exists()
