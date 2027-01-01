"""A whole made-up county on disk, for the end-to-end tests.

`tests/fixtures/sample_county/parcels.csv` is the input, one rule per parcel, with the
outcome a person expects in its `expected` and `why` columns. Everything else (roads, flood
zone, slope and so on) is built here with round numbers, so the results can be checked by hand.
County 40999 does not exist, and every owner is invented.
"""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import yaml
from rasterio.transform import from_origin
from shapely.geometry import LineString, box

from parcels.config import load_config

FIPS = "40999"
UTM = 26914
FIXTURES = Path(__file__).parent / "fixtures" / "sample_county"
ORIGIN = gpd.GeoSeries.from_xy([-97.40], [35.55], crs=4326).to_crs(UTM).iloc[0]
X0, Y0 = ORIGIN.x, ORIGIN.y
SLOPE_STARTS_M = 5700   # flat to the west, a steady 6% climb to the east
SLOPE = 0.06
COLUMNS = {"prop_id": "PIN", "owner_name": "OWNER", "mail_state": "MAILST", "mail_city": "MAILCITY",
           "stat_land_use": "USE", "mkt_value": "MKT", "imp_value": "IMP", "land_value": "LAND",
           "mail_addr": "ADDRESS", "mail_line2": "STREET", "mail_zip": "ZIP", "legal_acres": "ACRES",
           "date_acq": "ACQUIRED", "tax_year": {"value": 2025}}


def rect(x: float, y: float, width: float, height: float):
    """A rectangle in meters east and north of the county's south-west corner."""
    return box(X0 + x, Y0 + y, X0 + x + width, Y0 + y + height)


def input_table() -> pd.DataFrame:
    return pd.read_csv(FIXTURES / "parcels.csv", dtype={"PIN": str}, keep_default_na=True)


def parcels() -> gpd.GeoDataFrame:
    t = input_table()
    shapes = [rect(*r) for r in t[["x_m", "y_m", "width_m", "height_m"]].itertuples(index=False)]
    t = t[["PIN", "OWNER", "MAILST", "MAILCITY", "USE", "MKT", "IMP"]].assign(
        LAND=t["MKT"] - t["IMP"], STREET="1 Sample Street", ADDRESS="1 Sample Street, Sampleville",
        ZIP="00000", ACRES=40.0, ACQUIRED=20250101)
    return gpd.GeoDataFrame(t, geometry=shapes, crs=UTM)


def write_parcels(root: Path, gdf: gpd.GeoDataFrame) -> None:
    path = root / f"data/raw/{FIPS}/parcels/parcels.gpkg"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    gdf.to_file(path, driver="GPKG")


def build(root: Path) -> Path:
    """Write config.yaml and every input layer under `root`, and return it."""
    cfg = load_config(Path(__file__).parents[1] / "config.yaml")
    cfg["project"]["default_fips"] = FIPS
    cfg["field_map"]["file"] = {f: COLUMNS.get(f) for f in cfg["parcels"]["fields"]}
    root.mkdir(parents=True, exist_ok=True)
    (root / "config.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")

    raw = root / "data/raw" / FIPS

    def layer(name: str, columns: dict, shapes: list) -> None:
        (raw / name).mkdir(parents=True, exist_ok=True)
        gpd.GeoDataFrame(columns, geometry=shapes, crs=UTM).to_crs(4326).to_file(raw / name / f"{name}.shp")

    write_parcels(root, parcels())
    # the first 80 m (20%) of S08 and 240 m (60%) of S16 flood
    layer("nfhl", {"SFHA_TF": ["T", "T", "F"]},
          [rect(3500, 0, 80, 405), rect(4700, 0, 240, 405), rect(0, 0, 9000, 3000)])
    # a local road 10 m south of the front row, and a highway one mile south
    layer("roads", {"LINEARID": ["a", "b"], "FULLNAME": ["Sample Rd", "Sample Hwy"],
                    "RTTYP": ["M", "S"], "MTFCC": ["S1400", "S1200"]},
          [LineString([(X0 - 500, Y0 - 10), (X0 + 8000, Y0 - 10)]),
           LineString([(X0 - 500, Y0 - 1609.344), (X0 + 8000, Y0 - 1609.344)])])
    layer("tiger_places", {"NAME": ["Sampleville"], "LSAD": ["25"]}, [rect(-2609.344, -500, 1000, 4000)])
    layer("tiger_tracts", {"GEOID": [f"{FIPS}000100"]}, [rect(-9000, -9000, 30000, 30000)])
    layer("wetlands", {"WTYPE": ["Freshwater Emergent Wetland", "Lake"]},
          [rect(4000, 0, 240, 405), rect(0, 0, 400, 405)])   # a lake is not a wetland
    layer("soils", {"MUKEY": ["1"]}, [rect(-1000, -1000, 12000, 6000)])
    rules = cfg["fetch"]["soils"]["rules"]
    pd.DataFrame({"mukey": ["1", "1"], "cokey": ["1", "1"], "comppct_r": [90, 90],
                  "mrulename": [rules["septic"], rules["dwelling"]], "interphr": [0.5, 0.25]},
                 ).to_csv(raw / "soils/mu_ratings.csv", index=False)
    (raw / "soils/survey_areas.json").write_text("[]", encoding="utf-8")

    # elevation: lon/lat cells of about 30 m, climbing 6% east of SLOPE_STARTS_M
    step = 0.0003
    west, north = -97.43, 35.60
    lon = west + (np.arange(450) + 0.5) * step
    meters_east = (lon - -97.40) * 111_320 * np.cos(np.radians(35.55))
    elevation = np.tile(np.maximum(0, meters_east - SLOPE_STARTS_M) * SLOPE, (260, 1)).astype("float32")
    (raw / "dem").mkdir(parents=True)
    with rasterio.open(raw / "dem/dem.tif", "w", driver="GTiff", height=260, width=450, count=1,
                       dtype="float32", crs=4326, transform=from_origin(west, north, step, step),
                       nodata=-9999.0) as ds:
        ds.write(elevation, 1)
    # tree cover: 65% on S03, none elsewhere
    canopy = np.zeros((200, 400), dtype="uint8")
    canopy[:, 65:81] = 65    # x from 950 m to 1,430 m
    (raw / "canopy").mkdir()
    with rasterio.open(raw / "canopy/canopy.tif", "w", driver="GTiff", height=200, width=400, count=1,
                       dtype="uint8", crs=UTM, transform=from_origin(X0 - 1000, Y0 + 4000, 30, 30)) as ds:
        ds.write(canopy, 1)

    interim = root / "data/interim" / FIPS
    interim.mkdir(parents=True)
    for year, people in ((2021, 1000), (2024, 1125)):   # 12.5% growth
        (interim / f"acs_{year}.json").write_text(
            json.dumps({"vintage": year, "source": "made up", "pop": {f"{FIPS}000100": people}}),
            encoding="utf-8")
    (raw / "manifest.json").write_text(
        json.dumps({"fips": FIPS, "county_name": "Sample County, OK"}), encoding="utf-8")
    return root
