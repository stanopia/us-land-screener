"""Build docs/sample/: the screener's PDF and top-50 CSV, from MADE-UP parcels.

    uv run python scripts/build_sample_report.py

The parcels, owners and roads are invented (analysis/make_sample.py). The scoring, the
PDF and the CSV come from the screener's own code, so the files look like a real run.
The PNG preview needs `pdftoppm` (Poppler).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
from shapely.affinity import rotate
from shapely.geometry import LineString, box

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
os.environ.setdefault("SOURCE_DATE_EPOCH", "1767139200")  # same file on every build

import make_sample  # noqa: E402

from parcels import config, export_csv, export_pdf, filters, summary  # noqa: E402

FIPS = "99001"
SPACING_M = 1500
# The invented parcels sit nowhere real, so the columns that say where are left out.
LOCATION_COLUMNS = ["lat", "lon", "maps_url"]


def sample_config() -> dict:
    cfg = config.load_config(ROOT / "config.yaml")
    cfg["project"]["county_name"] = make_sample.COUNTIES[FIPS]["name"]
    cfg["parcels"]["source"] = "file"  # not StratMap data, so the PDF must not say so
    return cfg


def sample_parcels(cfg: dict) -> gpd.GeoDataFrame:
    """The made-up county as scored parcels: rectangles with the right acreage on a grid."""
    rng = np.random.default_rng([make_sample.SEED, int(FIPS)])
    df = make_sample.make_county(FIPS, make_sample.COUNTIES[FIPS], cfg, rng).reset_index(drop=True)
    n = len(df)
    side = int(np.ceil(np.sqrt(n)))
    shapes = []
    for i, acres in enumerate(df["gis_acres"]):
        w = np.sqrt(acres * filters.SQM_PER_ACRE * 1.6)
        h = acres * filters.SQM_PER_ACRE / w
        x, y = (i % side) * SPACING_M, (i // side) * SPACING_M
        shapes.append(rotate(box(x, y, x + w, y + h), 12))
    df = df.assign(
        geo_id=None, situs=None, date_acq=None, tax_year=2025, mail_city="Sampleville",
        owner_name=[f"MADE-UP OWNER {i:03d}" for i in range(1, n + 1)],
        mail_state=np.where(df["out_of_state"], "ZZ", "XX"),
        stat_land_use=df["stat_land_use"].fillna(""),
    )
    return gpd.GeoDataFrame(df, geometry=shapes, crs=cfg["crs"]["state_working"]["48"])


def build(out: Path) -> None:
    cfg = sample_config()
    g = sample_parcels(cfg)
    out.mkdir(parents=True, exist_ok=True)

    table = export_csv.build_top50(g, cfg).drop(columns=LOCATION_COLUMNS)
    table.to_csv(out / "sample-top50.csv", index=False)

    row = export_pdf.select_pdf_parcel(g, cfg)
    x0, y0, x1, y1 = row.geometry.bounds
    road_y = y0 - float(row["dist_major_road_mi"]) * export_pdf.M_PER_MILE
    roads = gpd.GeoDataFrame(geometry=[LineString([(x0 - 9e3, road_y), (x1 + 9e3, road_y)])], crs=g.crs)
    city_x = x1 + float(row["dist_city_mi"]) * export_pdf.M_PER_MILE
    places = gpd.GeoDataFrame(geometry=[box(city_x, y0 - 4e3, city_x + 6e3, y1 + 1e3)], crs=g.crs)
    flood = gpd.GeoDataFrame(geometry=[box(x0 - 1500, y1 + 500, x1 + 300, y1 + 900)], crs=g.crs)
    notes = ["MADE-UP SAMPLE: every parcel, owner, road and city on this page is invented.",
             summary.vacancy_note(g["flags"], len(g))]
    pdf = out / "sample-report.pdf"
    export_pdf.render_pdf(g.loc[[row.name]], row, roads, flood, places,
                          export_pdf.pdf_content(row, cfg), notes, cfg, pdf)
    subprocess.run(["pdftoppm", "-png", "-r", "130", "-singlefile", str(pdf),
                    str(out / "sample-report")], check=True)


if __name__ == "__main__":
    build(ROOT / "docs" / "sample")
