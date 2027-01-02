"""Build a demo page for a REAL county from a finished run. Never includes an owner.

    uv run python scripts/build_county_page.py --root <workspace> --county 48257 --scanned "..."

Reads scored.parquet, run_summary.json and the public map layers. Writes the page, <slug>-data.js,
<slug>-map.js and <slug>-flood.json (city names, major roads and flood zones to draw) and, for the best
50, aerial photos from the USGS National Map (public domain) with the date each was taken. The page's
own code is src/parcels/webapp/, copied here, and shared with the dashboard. To rebuild only the page after editing a template, use --page-only.
Left out: owner name, mailing and site address, parcel numbers, and the out-of-state-owner
factor, because that one says where the owner lives.
"""

from __future__ import annotations

import argparse
import io as stdio
import json
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import requests
from PIL import Image, ImageDraw

from parcels import config, map_app

REPO = Path(__file__).resolve().parents[1]
PHOTOS = "https://imagery.nationalmap.gov/arcgis/rest/services/USGSNAIPPlus/ImageServer"
DEMO = REPO / "docs" / "demo"
SITE = "https://us-land-screener.pages.dev/"
APP_FILES = ("app.css", "engine.js", "app.js")
SCAN = ("<strong>Scanned ahead of time, on <span id=\"scan\"></span>.</strong> This is a saved copy, not a live scan, so "
        "it won't show later changes. Filters and weights run live in your browser. Owners, addresses and parcel "
        "numbers are left out.")
MOVED = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>US Land Screener</title>
<meta name="robots" content="noindex"><link rel="canonical" href="./">
<script>location.replace("./"+location.hash)</script><meta http-equiv="refresh" content="0;url=./"></head>
<body><p>This page moved to the <a href="./">front page</a>.</p></body></html>
"""
TOP = 50
SHOT = (960, 720)


def rows(g: gpd.GeoDataFrame, weights: dict) -> gpd.GeoDataFrame:
    """Re-rank without the owner factor, scaled back to 100."""
    total = sum(weights.values())
    score = sum(g[f"s_{f}"] for f in weights) * 100 / total
    return g.assign(_s=score).sort_values(["_s", "gis_acres", "prop_id"], ascending=[False, False, True],
                                          kind="stable").reset_index(drop=True)


def ask(url: str, params: dict, read):
    """GET with a few tries, because this government server is slow. None if it keeps failing."""
    for _ in range(5):
        try:
            return read(requests.get(url, params=params, timeout=120))
        except (requests.RequestException, KeyError, ValueError, OSError):
            continue
    return None


def photo(geom, out: Path, name: str) -> list[str] | None:
    """Save one dated aerial photo with the parcel outlined. None when no dated photo covers it."""
    x0, y0, x1, y1 = geom.bounds
    half = max((x1 - x0) * .75, (y1 - y0) * 1.0, 220)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    box_ = (cx - half, cy - half * .75, cx + half, cy + half * .75)
    x0, y0, x1, y1 = box_
    q = {"geometry": json.dumps({"xmin": x0, "ymin": y0, "xmax": x1, "ymax": y1, "spatialReference": {"wkid": 3857}}),
         "geometryType": "esriGeometryEnvelope", "spatialRel": "esriSpatialRelIntersects", "where": "Category=1",
         "outFields": "OBJECTID,acquisition_date", "returnGeometry": "false", "f": "json"}
    by_date: dict[int, list[int]] = {}
    for a in ask(f"{PHOTOS}/query", q, lambda r: r.json()["features"]) or []:
        if a["attributes"]["acquisition_date"]:
            by_date.setdefault(a["attributes"]["acquisition_date"], []).append(a["attributes"]["OBJECTID"])
    for taken in sorted(by_date, reverse=True):  # the newest single-day set that covers the whole view
        img = ask(f"{PHOTOS}/exportImage", {
            "bbox": f"{x0},{y0},{x1},{y1}", "bboxSR": 3857, "imageSR": 3857, "size": f"{SHOT[0]},{SHOT[1]}",
            "format": "jpg", "f": "image",
            "mosaicRule": json.dumps({"mosaicMethod": "esriMosaicLockRaster", "lockRasterIds": sorted(by_date[taken])})},
            lambda r: Image.open(stdio.BytesIO(r.content)).convert("RGB"))
        if img and np.mean(np.asarray(img).max(axis=2) < 4) < .01:
            break
    else:
        return None
    draw = ImageDraw.Draw(img)
    for poly in getattr(geom, "geoms", [geom]):
        pts = [((x - box_[0]) / (2 * half) * SHOT[0], (box_[3] - y) / (1.5 * half) * SHOT[1]) for x, y, *_ in poly.exterior.coords]
        draw.line(pts, fill=(255, 106, 43), width=5, joint="curve")
    img.save(out / f"{name}.webp", quality=70, method=6)
    day = datetime.fromtimestamp(taken / 1000, UTC)
    return [f"{out.name}/{name}.webp", f"{day:%B} {day.day}, {day.year}"]


def cutoffs(parcels: list[dict], weights: dict, grades: pd.Series) -> tuple[float, float]:
    """Lowest A and B score on this page, set so each grade holds as many parcels as in the full tool.

    Uses only the tool's totals: showing a parcel's own tool grade could hint at where its owner lives.
    """
    total = sum(weights.values())
    s = sorted((sum(p["pts"]) * 100 / total for p in parcels if not p.get("cap")), reverse=True)
    n_a, n_b = (grades == "A").sum(), (grades == "B").sum()

    def between(n: int) -> float:
        hi, lo = s[n - 1], s[n]
        return next((round(hi, d) for d in (1, 2, 3) if lo < round(hi, d) <= hi), hi)
    return between(n_a), between(n_a + n_b)


def read_data(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8").split("=", 1)[1].rstrip(";\n"))


def write_js(path: Path, name: str, data: dict) -> None:
    path.write_text(f"const {name}=" + json.dumps(data, separators=(",", ":")) + ";\n", encoding="utf-8", newline="\n")


def front_parts(name: str) -> dict[str, str]:
    """What the site's front page adds: link preview, video, city totals, checks and setup steps."""
    video, totals, found, run = re.findall(
        r"<section.*?</section>", (REPO / "scripts/front_sections.html").read_text(encoding="utf-8"), re.S)
    about = f"Real land in {name} on aerial photos: see why each parcel scored the way it did, and change what matters to you."
    title = "US Land Screener: which land is worth a closer look?"
    return {
        "META": f"""<title>{title}</title>
<meta name="description" content="{about}">
<meta property="og:type" content="website">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{about}">
<meta property="og:url" content="{SITE}">
<meta property="og:image" content="{SITE}preview.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="Aerial photo of {name}, with land parcels shaded by grade">
<meta name="twitter:card" content="summary_large_image">""",
        "VIDEO": video, "MORE": totals + "\n" + found, "RUN": run}


def write_page(out: Path, slug: str, data: dict, front: bool) -> None:
    """The page around the data. Its styles and code come from src/parcels/webapp/."""
    name = data["name"]
    page = (map_app.WEBAPP / "page.html").read_text(encoding="utf-8")
    parts = front_parts(name) if front else {
        "META": f'<meta name="robots" content="noindex">\n<title>{name}: a real scan by US Land Screener</title>',
        "VIDEO": "", "MORE": "", "RUN": ""}
    for key, text in {**parts, "COUNTY": name, "SLUG": slug, "SOURCES": data["sources"], "SCAN": SCAN}.items():
        page = page.replace(f"/*{key}*/", text)
    (out / ("index.html" if front else f"{slug}.html")).write_text(page, encoding="utf-8", newline="\n")
    if front:  # the county's own address came first, so keep it working
        (out / f"{slug}.html").write_text(MOVED, encoding="utf-8", newline="\n")
    for folder in ("maplibre", "fonts"):
        shutil.copytree(map_app.WEBAPP / folder, out / folder, dirs_exist_ok=True)
    (out / "app").mkdir(exist_ok=True)
    for name in APP_FILES:
        shutil.copyfile(map_app.WEBAPP / name, out / "app" / name)


def build(root: Path, fips: str, out: Path, scanned: str, sources: str, notes: list[str], photos: bool,
          built: Path | None = None, front: bool = False) -> None:
    cfg, _ = config.resolve_county(config.load_config(root / "config.yaml"), fips, root=root)
    weights = {f: m for f, m in cfg["scoring"]["weights"].items() if f != "owner"}
    g = gpd.read_parquet(root / cfg["interim"]["scored"])
    g["_built"] = False
    if built:  # the advisory `parcels check-built` results, matched by rank and parcel id
        b = pd.read_csv(built, dtype={"prop_id": str})
        b = b.assign(_built=b["built_check"] == "looks_built")[["rank", "prop_id", "_built"]]
        g = g.drop(columns="_built").astype({"prop_id": str}).merge(b, on=["rank", "prop_id"], validate="1:1")
    g = rows(g, weights)
    name = cfg["project"]["county_name"]
    slug = re.sub(r"[^a-z]+", "-", name.lower()).strip("-")
    merc = g.to_crs(3857).geometry
    shape = g.geometry.simplify(map_app.SIMPLIFY_M).to_crs(4326)

    shots: dict[int, list[str]] = {}
    if photos:
        folder = out / f"{slug}-photos"
        folder.mkdir(parents=True, exist_ok=True)
        with ThreadPoolExecutor(10) as pool:
            got = pool.map(lambda i: photo(merc[i], folder, f"{i + 1:02d}"), range(min(TOP, len(g))))
            shots = {i: s for i, s in enumerate(got) if s}
    elif (old := out / f"{slug}-data.js").exists():  # keep the photos an earlier build saved
        kept = read_data(old)["parcels"]
        shots = {i: p["photo"] for i, p in enumerate(kept) if "photo" in p}
    print(f"{len(shots)} dated photos")

    parcels = []
    for i, p in g.iterrows():
        row = map_app.parcel(p, i, weights, shape[i])
        if p["_built"]:
            row["built"] = 1
        if i in shots:
            row["photo"] = shots[i]
        parcels.append(row)
    s = json.loads((root / cfg["output"]["run_summary"]).read_text(encoding="utf-8"))
    a_min, b_min = cutoffs(parcels, weights, g["grade"])
    data = {"name": name, "scanned": scanned, "sources": sources, "tiles": map_app.TILES, "a_min": a_min, "b_min": b_min,
            "factors": map_app.factors(cfg, map_app.growth_years(s), weights),
            "funnel": map_app.funnel(cfg, s), "notes": notes, "checked": bool(built), "parcels": parcels}
    out.mkdir(parents=True, exist_ok=True)
    write_js(out / f"{slug}-data.js", "COUNTY", data)
    layers, zones = map_app.context(cfg, root, g)
    write_js(out / f"{slug}-map.js", "LAYERS", {**layers, "flood": bool(zones)})
    if zones:
        (out / f"{slug}-flood.json").write_text(json.dumps(zones, separators=(",", ":")), encoding="utf-8", newline="\n")
    write_page(out, slug, data, front)
    print(f"wrote {out / slug}.html, {len(parcels)} parcels")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, help="workspace of a finished run")
    ap.add_argument("--county", help="5-digit county code")
    ap.add_argument("--out", type=Path, default=DEMO)
    ap.add_argument("--page-only", metavar="SLUG", help="rebuild only the page, from the data saved here before, "
                                                        "such as kaufman-county-tx")
    ap.add_argument("--scanned", help='date of the scan, e.g. "January 1, 2027"')
    ap.add_argument("--sources", default="", help="credit line for the parcel data")
    ap.add_argument("--note", action="append", default=[], help="a limit to print on the page; repeat for more")
    ap.add_argument("--built", type=Path, help="built_check.csv from `parcels check-built`")
    ap.add_argument("--no-photos", action="store_true", help="don't download close-up photos; keep any from the last build")
    ap.add_argument("--front", action="store_true", help="make this county the site's front page (index.html)")
    a = ap.parse_args()
    if a.page_only:
        write_page(a.out, a.page_only, read_data(a.out / f"{a.page_only}-data.js"), a.front)
        raise SystemExit
    if not (a.root and a.county and a.scanned):
        ap.error("--root, --county and --scanned are needed, unless you use --page-only")
    build(a.root, a.county, a.out, a.scanned, a.sources, a.note, not a.no_photos, a.built, a.front)
