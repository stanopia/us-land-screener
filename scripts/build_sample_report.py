"""Build docs/sample/ (PDF and top-50 CSV) and docs/demo/ (web page), from MADE-UP parcels.

    uv run python scripts/build_sample_report.py

The parcels, owners and roads are invented (analysis/make_sample.py). The scoring, the
PDF and the CSV come from the screener's own code, so the files look like a real run.
The demo page needs no server, no install and no network.
The PNG preview needs `pdftoppm` (Poppler).
"""

from __future__ import annotations

import json
import math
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

FACTOR_LABELS = {
    "flat": "Flat land", "road": "Road access", "city": "Close to a city",
    "growth": "Population growth", "shape": "Compact shape", "owner": "Out-of-state owner",
    "wetlands": "Little wetland", "soils": "Buildable soil", "canopy": "Few trees to clear",
    "value": "Low value for area",
}
WARNINGS = {
    "imp_zero_fallback": "No land-use code, so vacancy is inferred. Look at a recent aerial photo.",
    "value_suspect": "The appraised value is missing or very low.",
    "no_comps": "Value scored half points, because it couldn't be compared.",
    "no_soil_data": "No soil data, so soil scored half points.",
    "wetland_grade_cap": "More than half wetland, so it can't grade above C.",
}
# invented city centers on the demo map: (x, y, radius), in map units of 100 m
CITY_SPOTS = [(130, 140, 26), (355, 120, 20), (375, 350, 24), (140, 365, 20)]
MAP_SIZE = 480
DRAWN_LARGER = 1.9  # true-size parcels would be specks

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


def demo_layout(g: gpd.GeoDataFrame) -> tuple[list[dict], dict[str, str]]:
    """Scatter the parcels around their nearest city at their own distance and size."""
    rng = np.random.default_rng(make_sample.SEED)
    names = make_sample.COUNTIES[FIPS]["cities"]
    cities = [{"name": n, "x": x, "y": y, "r": r} for n, (x, y, r) in zip(names, CITY_SPOTS)]
    placed, points = [], {}
    for _, p in g.sort_values("gis_acres", ascending=False).iterrows():
        home = cities[names.index(p["nearest_city"])]
        w = math.sqrt(p["gis_acres"] * filters.SQM_PER_ACRE * 1.4) / 100
        h = p["gis_acres"] * filters.SQM_PER_ACRE / 1e4 / w * DRAWN_LARGER
        w *= DRAWN_LARGER
        gap = p["dist_city_mi"] * export_pdf.M_PER_MILE / 100
        for tries in range(4000):
            # after many misses, let a parcel drift outward: the positions are invented
            r = home["r"] * (rng.random() if p["inside_city"] else 1) + gap + w / 2 + tries / 40
            a = rng.uniform(0, 2 * math.pi)
            x, y = home["x"] + r * math.cos(a), home["y"] + r * math.sin(a)
            shape = rotate(box(x - w / 2, y - h / 2, x + w / 2, y + h / 2), 12)
            inside_map = min(shape.bounds) > 2 and max(shape.bounds) < MAP_SIZE - 2
            if inside_map and not any(shape.intersects(q) for q in placed):
                break
        else:
            raise RuntimeError(f"no room on the demo map for {p['prop_id']}")
        placed.append(shape)
        points[p["prop_id"]] = " ".join(f"{a:.1f},{b:.1f}" for a, b in shape.exterior.coords[:-1])
    return cities, points


def demo_page(g: gpd.GeoDataFrame, cfg: dict) -> str:
    weights = cfg["scoring"]["weights"]
    cities, points = demo_layout(g)
    parcels = []
    for _, p in g.sort_values("rank").iterrows():
        flags = p["flags"].split(";")
        ratio = p["value_ratio"]
        parcels.append({
            "id": p["prop_id"].replace(f"SAMPLE-{FIPS}-", "Sample "), "rank": int(p["rank"]),
            "xy": points[p["prop_id"]], "acres": round(p["gis_acres"], 1), "city": p["nearest_city"],
            "cap": "wetland_grade_cap" in flags,
            "pts": [float(p[f"s_{f}"]) for f in weights],
            "flags": [text for f, text in WARNINGS.items() if f in flags],
            "facts": [
                ["Size", f"{p['gis_acres']:.0f} acres"],
                ["City", "inside " + p["nearest_city"] if p["inside_city"]
                 else f"{p['dist_city_mi']:.1f} miles from {p['nearest_city']}"],
                ["Major road", f"{p['dist_major_road_mi']:.1f} miles"],
                ["Local growth", f"{p['tract_growth_pct']:.0f}% in 3 years"],
                ["Appraised", f"${p['value_per_acre']:,.0f} an acre" + (
                    "" if np.isnan(ratio) else f", {ratio:.0%} of similar land nearby")],
            ],
        })
    data = {"size": MAP_SIZE, "a_min": cfg["grades"]["a_min"], "b_min": cfg["grades"]["b_min"],
            "factors": [{"label": FACTOR_LABELS[f], "max": m} for f, m in weights.items()],
            "cities": cities, "parcels": parcels}
    template = (ROOT / "scripts" / "demo_template.html").read_text(encoding="utf-8")
    return template.replace("/*DATA*/", json.dumps(data, separators=(",", ":")))


def build(docs: Path) -> None:
    cfg = sample_config()
    g = sample_parcels(cfg)
    demo = docs / "demo" / "index.html"
    demo.parent.mkdir(parents=True, exist_ok=True)
    demo.write_text(demo_page(g, cfg), encoding="utf-8", newline="\n")

    out = docs / "sample"
    out.mkdir(parents=True, exist_ok=True)

    table = export_csv.build_top50(g, cfg).drop(columns=LOCATION_COLUMNS)
    table.to_csv(out / "sample-top50.csv", index=False, lineterminator="\n")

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
    build(ROOT / "docs")
