"""Build a MADE-UP county that the real dashboard can run, with no download.

    uv run python scripts/build_sample_county.py sample-workspace
    uv run parcels --root sample-workspace --config sample-workspace/config.yaml ui

Then pick "Sample County (made up)" and click Run screener. Every parcel, owner, road,
city and value is invented, and the county sits in the open sea (Gulf of Mexico), so
nothing can be taken for real land. All raw layers are written in the formats the
screener downloads, so filtering, measuring, scoring and the outputs all run for real.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import shapely
import yaml
from rasterio.transform import from_bounds
from shapely.geometry import LineString, Point, box

REPO = Path(__file__).resolve().parents[1]
FIPS = "40999"  # no real county has this code
NAME = "Sample County (made up)"
CRS = 26915
ORIGIN = (600_000, 2_960_000)  # open sea
SEED = 11
SECTION = 1600.0
NX, NY = 20, 15
W, H = NX * SECTION, NY * SECTION
# name, x, y, radius in sections
CITIES = [("Maple Fork", 6.1, 9.6, 1.9), ("Dunmore", 14.2, 11.1, 1.5),
          ("Eastlake", 16.0, 4.0, 1.7), ("Pine Hollow", 4.3, 3.2, 1.3)]
SQM_PER_ACRE = 4046.8564224


def warp(geoms):
    """Bend the straight grid so the county looks surveyed, not printed."""
    def f(c):
        x, y = c[:, 0], c[:, 1]
        dx = 260 * np.sin(y / 5200) + 120 * np.sin(x / 3100 + y / 4300)
        dy = 300 * np.sin(x / 6100 + 1) + 110 * np.sin(y / 2700 - x / 5000)
        a = np.radians(4)
        u, v = x + dx, y + dy
        return np.column_stack([ORIGIN[0] + u * np.cos(a) - v * np.sin(a),
                                ORIGIN[1] + u * np.sin(a) + v * np.cos(a)])
    return shapely.transform(shapely.segmentize(np.asarray(geoms, dtype=object), 200), f)


def split(b, target, rng):
    """Cut a rectangle in two until the pieces are about `target` square meters."""
    x0, y0, x1, y1 = b
    w, h = x1 - x0, y1 - y0
    if w * h <= target() or min(w, h) < 24:
        return [b]
    t = rng.uniform(.38, .62)
    if w > h * rng.uniform(.8, 1.25):
        c = x0 + w * t
        parts = [(x0, y0, c, y1), (c, y0, x1, y1)]
    else:
        c = y0 + h * t
        parts = [(x0, y0, x1, c), (x0, c, x1, y1)]
    return [q for p in parts for q in split(p, target, rng)]


def town_distance(x, y):
    return min((np.hypot(x / SECTION - cx, y / SECTION - cy) - r, n) for n, cx, cy, r in CITIES)


def river():
    x = np.linspace(-1500, W + 1500, 200)
    return LineString(np.column_stack([x, H * .47 + 1900 * np.sin(x / 4700) + 700 * np.sin(x / 1700)]))


def parcels(rng) -> gpd.GeoDataFrame:
    rects, towns = [], []
    for i in range(NX):
        for j in range(NY):
            x, y = i * SECTION, j * SECTION
            d, name = town_distance(x + SECTION / 2, y + SECTION / 2)
            in_town = d < -.25
            median = .9 if in_town else (20 if d < 1.2 else 60)
            spread = .5 if in_town else .9
            def target(m=median, s=spread):
                return float(np.clip(m * rng.lognormal(0, s), .25, 320)) * SQM_PER_ACRE * 1.35
            got = split((x + 12, y + 12, x + SECTION - 12, y + SECTION - 12), target, rng)
            rects += got
            towns += [(d, name, in_town)] * len(got)
    g = gpd.GeoDataFrame({"town_d": [t[0] for t in towns], "town": [t[1] for t in towns],
                          "in_town": [t[2] for t in towns]},
                         geometry=warp([box(*r) for r in rects]), crs=CRS)
    n, acres = len(g), g.area / SQM_PER_ACRE
    d = g["town_d"].clip(lower=0)
    small = acres < 10
    built = rng.random(n) < np.where(small, .86, .42)
    farm = rng.choice(["D1", "E", "D1,E1", "C1", "D2"], n, p=[.56, .16, .14, .08, .06])
    code = np.where(built, np.where(small, "A1", "E1,A1"), np.where(small, "C1", farm))
    code = np.where(rng.random(n) < .03, "", code)
    vpa = 26000 * np.exp(-d / 6) * rng.lognormal(0, .38, n) * np.where(small, 3, 1)
    vpa = np.where(rng.random(n) < .02, 900, vpa)
    land = (vpa * acres).round(-1)
    imp = np.where(built, rng.lognormal(12.2, .5, n).round(-1), 0.0)
    owner = np.array([f"MADE-UP OWNER {i:04d}" for i in rng.permutation(n) + 1], dtype=object)
    gov = rng.random(n) < .03
    owner[gov] = "SAMPLE COUNTY"
    muni = rng.random(n) < .012
    owner[muni] = ("CITY OF " + g["town"].str.upper())[muni]
    state = rng.choice(["OK", "TX", "KS", "CA", "CO", ""], n, p=[.83, .06, .04, .03, .02, .02])
    return g.assign(
        PIN=[f"S-{i:05d}" for i in range(1, n + 1)], OWNER=owner, LANDUSE=code,
        MAILCITY="Sampleville", MAILST=state, MAILADDR="1 EXAMPLE ST", MAILZIP="00000",
        SITUS=[f"{i} SAMPLE RD" for i in range(100, 100 + n)], MKT=land + imp, LANDV=land, IMPV=imp,
    ).drop(columns=["town_d", "town", "in_town"])


def noise(rng, shape, sigma):
    """Smooth random hills: white noise blurred by `sigma` pixels."""
    fy, fx = np.fft.fftfreq(shape[0])[:, None], np.fft.fftfreq(shape[1])[None, :]
    blur = np.exp(-2 * (np.pi * sigma) ** 2 * (fx**2 + fy**2))
    a = np.fft.ifft2(np.fft.fft2(rng.standard_normal(shape)) * blur).real
    return (a - a.mean()) / a.std()


def build(ws: Path) -> None:
    rng = np.random.default_rng(SEED)
    raw = ws / "data" / "raw" / FIPS

    def shp(gdf, folder, name):
        d = raw / folder
        d.mkdir(parents=True, exist_ok=True)
        gdf.to_crs(4269).to_file(d / f"{name}.shp")

    shp(parcels(rng), "parcels", "sample_parcels")

    # roads: a local road on most section lines, two highways and an interstate
    lines, names, kinds = [], [], []
    for i in range(NX + 1):
        for a, b in ((0, H * .36), (H * .36, H)):
            if rng.random() < .86:
                lines.append(LineString([(i * SECTION, a), (i * SECTION, b)]))
                names.append(f"Sample Rd {i + 1}")
                kinds.append("S1400")
    for j in range(NY + 1):
        for a, b in ((0, W * .45), (W * .45, W)):
            if rng.random() < .86:
                lines.append(LineString([(a, j * SECTION), (b, j * SECTION)]))
                names.append(f"Example Ln {j + 1}")
                kinds.append("S1400")
    for name, kind, pts in [
        ("Sample Interstate", "S1100", [(-1500, H * .74), (W * .3, H * .66), (W * .7, H * .76), (W + 1500, H * .7)]),
        ("Sample Highway 1", "S1200", [(W * .215, -1500), (W * .22, H * .4), (W * .3, H * .66), (W * .33, H + 1500)]),
        ("Sample Highway 2", "S1200", [(W * .22, H * .22), (W * .55, H * .3), (W * .8, H * .27), (W + 1500, H * .3)]),
        ("Sample Highway 3", "S1200", [(W * .8, H * .27), (W * .74, H * .5), (W * .7, H * .76)]),
    ]:
        lines.append(LineString(pts))
        names.append(name)
        kinds.append(kind)
    shp(gpd.GeoDataFrame({"LINEARID": [str(i) for i in range(len(lines))], "FULLNAME": names, "MTFCC": kinds},
                         geometry=warp(lines), crs=CRS), "roads", "roads")

    circles = [Point(x * SECTION, y * SECTION).buffer(r * SECTION) for _, x, y, r in CITIES]
    shp(gpd.GeoDataFrame({"NAME": [c[0] for c in CITIES], "LSAD": "25"}, geometry=warp(circles), crs=CRS),
        "tiger_places", "places")

    creek = river()
    flood = creek.buffer(420).union(LineString([(W * .6, H * .5), (W * .52, H * .8), (W * .55, H)]).buffer(190))
    shp(gpd.GeoDataFrame({"SFHA_TF": ["T"]}, geometry=warp([flood]), crs=CRS), "nfhl", "s_fld_haz_ar")

    wet = [creek.interpolate(t, normalized=True).buffer(rng.uniform(150, 480)) for t in rng.random(26)]
    wet += [Point(rng.uniform(0, W), rng.uniform(0, H)).buffer(rng.uniform(60, 260)) for _ in range(70)]
    shp(gpd.GeoDataFrame({"NWI_OID": range(len(wet)), "WTYPE": rng.choice(
        ["Freshwater Emergent Wetland", "Freshwater Forested/Shrub Wetland", "Freshwater Pond"], len(wet))},
        geometry=warp(wet), crs=CRS), "wetlands", "wetlands")

    tx, ty = W / 5, H / 4
    boxes = [box(i * tx, j * ty, (i + 1) * tx, (j + 1) * ty) for i in range(5) for j in range(4)]
    geoid = [f"{FIPS}{k + 1:04d}00" for k in range(len(boxes))]
    shp(gpd.GeoDataFrame({"GEOID": geoid}, geometry=warp(boxes), crs=CRS), "tiger_tracts", "tracts")
    growth = [max(-4, 17 - 4.5 * max(0, town_distance(b.centroid.x, b.centroid.y)[0]) + rng.normal(0, 5)) for b in boxes]
    interim = ws / "data" / "interim" / FIPS
    interim.mkdir(parents=True, exist_ok=True)
    for year, pop in ((2021, [4000] * len(boxes)), (2024, [round(4000 * (1 + g / 100)) for g in growth])):
        (interim / f"acs_{year}.json").write_text(
            json.dumps({"vintage": year, "source": "made up", "pop": dict(zip(geoid, pop))}), encoding="utf-8")

    # soils: patches with a septic and a dwelling limit from 0 (none) to 1 (severe)
    cells = [box(i * 1000, j * 1000, (i + 1) * 1000, (j + 1) * 1000) for i in range(int(W // 1000) + 1)
             for j in range(int(H // 1000) + 1)]
    shp(gpd.GeoDataFrame({"MUKEY": [str(k) for k in rng.integers(1, 15, len(cells))]}, geometry=warp(cells), crs=CRS),
        "soils", "mupolygon")
    rules = yaml.safe_load((REPO / "config.yaml").read_text(encoding="utf-8"))["fetch"]["soils"]["rules"]
    pd.DataFrame([{"mukey": k, "cokey": k, "comppct_r": 90, "mrulename": rule,
                   "interphr": round(float(rng.beta(2.2, 1.1)), 2)} for k in range(1, 15) for rule in rules.values()]
                 ).to_csv(raw / "soils" / "mu_ratings.csv", index=False)
    (raw / "soils" / "survey_areas.json").write_text("[]", encoding="utf-8")

    bounds = gpd.GeoSeries(warp([box(-2500, -2500, W + 2500, H + 2500)]), crs=CRS).to_crs(4269).total_bounds
    shape = (600, 760)
    hills = 150 + 24 * noise(rng, shape, 26) + 3.6 * noise(rng, shape, 7)
    trees = np.clip(30 + 30 * noise(rng, shape, 9), 0, 95)
    for folder, name, arr, dtype in (("dem", "dem", hills, "float32"), ("canopy", "canopy", trees, "uint8")):
        (raw / folder).mkdir(parents=True, exist_ok=True)
        with rasterio.open(raw / folder / f"{name}.tif", "w", driver="GTiff", height=shape[0], width=shape[1],
                           count=1, dtype=dtype, crs="EPSG:4269", transform=from_bounds(*bounds, shape[1], shape[0])) as ds:
            ds.write(arr.astype(dtype), 1)

    cfg = yaml.safe_load((REPO / "config.yaml").read_text(encoding="utf-8"))
    cfg["field_map"]["file"].update(
        prop_id="PIN", owner_name="OWNER", mail_city="MAILCITY", mail_state="MAILST", mail_addr="MAILADDR",
        mail_line2="MAILADDR", mail_zip="MAILZIP", situs="SITUS", stat_land_use="LANDUSE", mkt_value="MKT",
        land_value="LANDV", imp_value="IMPV", tax_year={"value": 2025})
    cfg["parcels"]["sources"]["file"].update(label="Made-up sample data", note="every parcel, owner, road and city here is invented.")
    cfg["roads"]["sources"]["tiger"].update(label="Made-up roads", note="invented, like the rest of this county.")
    for src in cfg["staleness"]["sources"]:  # invented layers have no real date to age from
        cfg["staleness"]["sources"][src] = {}
    (ws / "config.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    now = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    (raw / "manifest.json").write_text(json.dumps({
        "fips": FIPS, "county_name": NAME, "acquired_at": now,
        "sources": [{"name": s, "status": "ok", "acquired_at": now} for s in cfg["staleness"]["sources"]]}), encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("workspace", type=Path, help="a new folder to build the sample in")
    ws = ap.parse_args().workspace
    if (ws / "config.yaml").exists() and FIPS not in {p.name for p in (ws / "data" / "raw").glob("*")}:
        raise SystemExit(f"{ws} already holds something else. Name a new folder.")
    build(ws)
    print(f"Built {NAME} in {ws}. Next:\n  uv run parcels --root {ws} --config {ws / 'config.yaml'} ui")
