"""Build a demo page for a REAL county from a finished run. Never includes an owner.

    uv run python scripts/build_county_page.py --root <workspace> --county 48257 --scanned "..."

Reads scored.parquet and run_summary.json. Writes <slug>.html, <slug>-data.js and, for the
best 50, aerial photos from the USGS National Map (public domain) with the date each was taken.
Left out: owner name, mailing and site address, parcel numbers, and the out-of-state-owner
factor, because that one says where the owner lives.
"""

from __future__ import annotations

import argparse
import io as stdio
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import requests
from PIL import Image, ImageDraw

from parcels import config, export_pdf

REPO = Path(__file__).resolve().parents[1]
TILES = "https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/tile/{z}/{y}/{x}"
PHOTOS = "https://imagery.nationalmap.gov/arcgis/rest/services/USGSNAIPPlus/ImageServer"
SITE = "https://us-land-screener.pages.dev/"
MOVED = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>US Land Screener</title>
<meta name="robots" content="noindex"><link rel="canonical" href="./">
<script>location.replace("./"+location.hash)</script><meta http-equiv="refresh" content="0;url=./"></head>
<body><p>This page moved to the <a href="./">front page</a>.</p></body></html>
"""
SIMPLIFY_M = 6
TOP = 50
SHOT = (960, 720)
WARNINGS = {
    "imp_zero_fallback": "No land-use code, so it counts as vacant only because the tax roll shows no building value.",
    "value_suspect": "The tax value is missing or very low.",
    "no_comps": "Value scored half points, because it couldn't be compared.",
    "no_soil_data": "No soil data, so soil scored half points.",
    "no_wetland_data": "No wetland data, so wetland scored half points.",
    "no_canopy_data": "No tree-cover data, so trees scored half points.",
    "wetland_grade_cap": "More than half wetland, so it can't grade above C.",
    "tract_no_base": "Population growth couldn't be measured, so it scored 0.",
}


def encode(geom) -> list:
    """Polygon(s) -> rings of whole-number steps (degrees x 100,000)."""
    out = []
    for poly in getattr(geom, "geoms", [geom]):
        rings = []
        for ring in [poly.exterior, *poly.interiors]:
            xy = np.round(np.asarray(ring.coords)[:-1, :2] * 1e5).astype(int)
            rings.append(np.diff(xy, axis=0, prepend=0).ravel().tolist())
        out.append(rings)
    return out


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


def miles(d: float) -> str:
    return "under 0.1 miles" if d < .05 else f"{d:.1f} miles"


def facts(p) -> list[list[str]]:
    ratio = p["value_ratio"]
    value = "not published" if not p["mkt_value"] or pd.isna(p["mkt_value"]) else (
        f"${p['value_per_acre']:,.0f} an acre" + ("" if pd.isna(ratio) else f", {ratio:.0%} of similar land nearby"))
    return [["Size", f"{p['gis_acres']:.0f} acres"],
            ["City", f"inside {p['nearest_city']}" if p["inside_city"] else f"{miles(p['dist_city_mi'])} from {p['nearest_city']}"],
            ["Major road", miles(p["dist_major_road_mi"])],
            ["Flood zone", f"{p['pct_floodplain']:.0f}% of the parcel"],
            ["Wetland", "no data" if pd.isna(p["pct_wetland"]) else f"{p['pct_wetland']:.0f}% of the parcel"],
            ["Tree cover", "no data" if pd.isna(p["pct_canopy"]) else f"{p['pct_canopy']:.0f}%"],
            ["Average slope", f"{p['mean_slope_pct']:.1f}%"],
            ["Tax value", value]]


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
        "HOME": "<strong>US Land Screener</strong>", "HEADING": "Which land is worth a closer look?",
        "LEAD": f"This is real land in {name}. ", "VIDEO": video + "\n\n", "MORE": totals + "\n\n" + found + "\n\n",
        "RUN": run + '\n<p class="small soft" style="margin-top:16px">Want to practice first? Try the '
               '<a href="sample-county.html">made-up county</a>. <a href="https://github.com/stanopia/us-land-screener">'
               "Code and known limits on GitHub</a>.</p>\n"}


def build(root: Path, fips: str, out: Path, scanned: str, sources: str, notes: list[str], photos: bool,
          built: Path | None = None, front: bool = False) -> None:
    cfg, _ = config.resolve_county(config.load_config(root / "config.yaml"), fips, root=root)
    weights = {f: m for f, m in cfg["scoring"]["weights"].items() if f != "owner"}
    labels = {key: label for label, _, key in export_pdf.FACTORS}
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
    shape = g.geometry.simplify(SIMPLIFY_M).to_crs(4326)

    shots: dict[int, list[str]] = {}
    if photos:
        folder = out / f"{slug}-photos"
        folder.mkdir(parents=True, exist_ok=True)
        with ThreadPoolExecutor(10) as pool:
            got = pool.map(lambda i: photo(merc[i], folder, f"{i + 1:02d}"), range(min(TOP, len(g))))
            shots = {i: s for i, s in enumerate(got) if s}
    elif (old := out / f"{slug}-data.js").exists():  # keep the photos an earlier build saved
        kept = json.loads(old.read_text(encoding="utf-8").split("=", 1)[1].rstrip(";\n"))["parcels"]
        shots = {i: p["photo"] for i, p in enumerate(kept) if "photo" in p}
    print(f"{len(shots)} dated photos")

    parcels = []
    for i, p in g.iterrows():
        flags = p["flags"].split(";")
        row = {"id": f"Parcel {i + 1}", "acres": round(float(p["gis_acres"]), 1), "city": p["nearest_city"],
               "pts": [round(float(p[f"s_{f}"]), 2) for f in weights], "facts": facts(p),
               "flags": [t for f, t in WARNINGS.items() if f in flags], "geo": encode(shape[i])}
        if "wetland_grade_cap" in flags:
            row["cap"] = 1
        if p["_built"]:
            row["built"] = 1
        if i in shots:
            row["photo"] = shots[i]
        parcels.append(row)
    s = json.loads((root / cfg["output"]["run_summary"]).read_text(encoding="utf-8"))
    steps = cfg["ui"]["funnel_labels"]
    a_min, b_min = cutoffs(parcels, weights, g["grade"])
    data = {"scanned": scanned, "tiles": TILES, "a_min": a_min, "b_min": b_min,
            "factors": [{"label": labels[f], "max": m} for f, m in weights.items()],
            "funnel": [[steps[f["stage"]], f["remaining"]] for f in s["funnel"]], "notes": notes, "checked": bool(built), "parcels": parcels}
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{slug}-data.js").write_text("const COUNTY=" + json.dumps(data, separators=(",", ":")) + ";\n",
                                         encoding="utf-8", newline="\n")
    css = re.search(r"<style>(.*?)</style>", (REPO / "scripts/demo_template.html").read_text(encoding="utf-8"), re.S)[1]
    page = (REPO / "scripts/county_template.html").read_text(encoding="utf-8")
    parts = front_parts(name) if front else {
        "META": f'<meta name="robots" content="noindex">\n<title>{name}: a real scan by US Land Screener</title>',
        "HOME": '<a href="./">US Land Screener demo</a>', "HEADING": f"A real county: {name}",
        "LEAD": "", "VIDEO": "", "MORE": "", "RUN": ""}
    for key, text in {**parts, "CSS": css, "COUNTY": name, "DATAFILE": f"{slug}-data.js", "SOURCES": sources}.items():
        page = page.replace(f"/*{key}*/", text)
    (out / ("index.html" if front else f"{slug}.html")).write_text(page, encoding="utf-8", newline="\n")
    if front:  # the county's own address came first, so keep it working
        (out / f"{slug}.html").write_text(MOVED, encoding="utf-8", newline="\n")
    print(f"wrote {out / slug}.html, {len(parcels)} parcels")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, required=True, help="workspace of a finished run")
    ap.add_argument("--county", required=True, help="5-digit county code")
    ap.add_argument("--out", type=Path, default=REPO / "docs" / "demo")
    ap.add_argument("--scanned", required=True, help='date of the scan, e.g. "January 1, 2027"')
    ap.add_argument("--sources", default="", help="credit line for the parcel data")
    ap.add_argument("--note", action="append", default=[], help="a limit to print on the page; repeat for more")
    ap.add_argument("--built", type=Path, help="built_check.csv from `parcels check-built`")
    ap.add_argument("--no-photos", action="store_true", help="don't download close-up photos; keep any from the last build")
    ap.add_argument("--front", action="store_true", help="make this county the site's front page (index.html)")
    a = ap.parse_args()
    build(a.root, a.county, a.out, a.scanned, a.sources, a.note, not a.no_photos, a.built, a.front)
