"""map_app: the map-first page (map, ranked list, one parcel's reasons, weights, table) for one county.

Shared by the public demo (scripts/build_county_page.py) and the local dashboard. The page's look and
behavior are in webapp/, which holds no county data. The demo leaves out owners, addresses, parcel
numbers and the out-of-state-owner points. `local_page` keeps them, because the dashboard runs only on
the user's computer: it returns the page as text and saves nothing.
"""

from __future__ import annotations

import base64
import html
import json
import re
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from . import export_pdf, io
from . import roads as roads_mod

WEBAPP = Path(__file__).with_name("webapp")
TILES = "https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/tile/{z}/{y}/{x}"
SIMPLIFY_M = 6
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


def explain(cfg: dict, years: int | None) -> dict[str, list[str]]:
    """What each factor measures and how it earns points, from the tool's own settings."""
    c = cfg["scoring"]
    span = f"over {years} years" if years else "between the last two census surveys used"
    return {
        "flat": ["Average slope across the parcel.",
                 f"Full points at {c['flat']['slope_full_pct']}% or less, none at {c['flat']['slope_zero_pct']}%."],
        "road": ["Distance to the nearest major road.",
                 f"Full points within {c['road']['dist_full_mi']} miles, none at {c['road']['dist_zero_mi']}."],
        "city": ["Distance to the nearest city limits.",
                 f"Full points outside a city but within {c['city']['dist_full_mi']} mile, "
                 f"{c['city']['inside_factor']:.0%} inside one, none at {c['city']['dist_zero_mi']} miles."],
        "growth": [f"Population growth {span} in the census tract around it.",
                   f"Full points at {c['growth']['pct_full']}% growth, none if it isn't growing."],
        "shape": ["How compact the outline is. Long strips and odd corners are harder to use.", "A square gets full points."],
        "wetlands": ["Share of the parcel in mapped wetland with plants.",
                     f"Full points at {c['wetlands']['pct_full']}%, none at {c['wetlands']['pct_zero']}% or more."],
        "soils": ["The worse of two USDA ratings: for septic systems and for house foundations.",
                  "Full points with no limits, none when very limited."],
        "canopy": ["Share of the parcel under tree cover.",
                   f"Full points up to {c['canopy']['pct_full']}%, none at {c['canopy']['pct_zero']}%."],
        "value": ["Tax value an acre, compared with the median of similar land nearby.",
                  f"Full points at {c['value']['ratio_full']:.0%} of it or less, none at {c['value']['ratio_zero']:.0%} or more."],
        "owner": ["Whether the tax bill goes to another state. Some distant owners may be more open to selling.",
                  "Full points if it does, none if it doesn't or the state is missing."],
    }


def factors(cfg: dict, years: int | None, keys) -> list[dict]:
    why, labels = explain(cfg, years), {key: label for label, _, key in export_pdf.FACTORS}
    return [{"key": f, "label": labels[f], "max": cfg["scoring"]["weights"][f], "why": why[f]} for f in keys]


def parcel(p, i: int, keys, shape, digits: int = 2) -> dict:
    """What the page needs about one parcel. Nothing here says who owns it."""
    flags = p["flags"].split(";")
    row = {"id": f"Parcel {i + 1}", "acres": round(float(p["gis_acres"]), 1), "city": p["nearest_city"],
           "pts": [round(float(p[f"s_{f}"]), digits) for f in keys], "facts": facts(p),
           "flags": [t for f, t in WARNINGS.items() if f in flags], "geo": encode(shape)}
    if "wetland_grade_cap" in flags:
        row["cap"] = 1
    return row


def growth_years(run: dict) -> int | None:
    window = run.get("acs_growth_window")
    return window and window["current"] - window["base"]


def funnel(cfg: dict, run: dict) -> list[list]:
    steps = cfg["ui"]["funnel_labels"]
    return [[steps.get(f["stage"], f["stage"]), f["remaining"]] for f in run["funnel"]]


def coords(geom, nd: int = 4) -> list:
    return json.loads(shapely.to_geojson(shapely.transform(geom, lambda a: np.round(a, nd))))["coordinates"]


def context(cfg: dict, root: Path, g: gpd.GeoDataFrame) -> tuple[dict, dict | None]:
    """City names, major roads and flood zones to draw under the parcels. Public layers only."""
    work, raw = cfg["crs"]["working"], cfg["raw"]
    x0, y0, x1, y1 = g.to_crs(work).total_bounds
    view = shapely.box(x0 - 8000, y0 - 8000, x1 + 8000, y1 + 8000)
    lonlat = lambda geom: gpd.GeoSeries([geom], crs=work).to_crs(4326).iloc[0]  # noqa: E731
    counts = g["nearest_city"].value_counts()
    field = cfg["enrich"]["places"]["name_field"]
    places = io.load_vector("tiger_places", raw["tiger_places"], root, to_crs=work)
    places = places[places[field].isin(counts.index) & places.intersects(view)]
    cities = [{"n": n, "c": coords(lonlat(geom.representative_point())), "k": int(counts[n])}
              for n, geom in zip(places[field], places.geometry)]
    cities.sort(key=lambda c: (-c["k"], c["n"]))
    major = roads_mod.major_subset(roads_mod.load_roads(cfg, root, work), roads_mod.spec(cfg))
    major = shapely.union_all(major.clip(view).geometry.values)
    lines = lonlat(shapely.line_merge(major).simplify(15)) if not major.is_empty else shapely.MultiLineString()
    lines = lines if lines.geom_type == "MultiLineString" else shapely.MultiLineString([lines])
    fld = cfg["exclusions"]["flood"]
    flood = io.load_vector("nfhl", raw["nfhl"], root, to_crs=work)
    flood = flood[(flood[fld["sfha_field"]] == fld["sfha_true_value"]) & flood.intersects(view)]
    zones = None
    if len(flood):
        # small specks and holes go, so the file stays light; this layer is for looking, not measuring
        u = shapely.union_all(shapely.make_valid(flood.simplify(20).clip(view).values)).buffer(-8).buffer(8).simplify(25)
        parts = [shapely.Polygon(p.exterior, [h for h in p.interiors if shapely.Polygon(h).area > 20000])
                 for p in getattr(u, "geoms", [u]) if p.area > 20000]
        if parts:
            zones = {"type": "MultiPolygon", "coordinates": coords(lonlat(shapely.MultiPolygon(parts)))}
    return {"cities": cities, "roads": {"type": "MultiLineString", "coordinates": coords(lines)}}, zones


# --- the local dashboard: the same page as one self-contained text, with owners -------------------

def _text(v) -> str:
    return "" if v is None or pd.isna(v) else str(v).strip()


def owner_details(p) -> dict[str, str]:
    """Tax-roll details for the local page only. Blank ones are named, not hidden. A copy of the
    results made without owners has no such columns, so it shows only the parcel ID."""
    out = {"Parcel ID": _text(p["prop_id"])}
    if "owner_name" in p:
        lines = [_text(p.get(c)) for c in ("mail_line1", "mail_line2")]
        town = " ".join(t for t in (_text(p.get("mail_city")), _text(p.get("mail_state")), _text(p.get("mail_zip"))) if t)
        out |= {"Owner": _text(p["owner_name"]) or "not on the tax roll",
                "Site address": _text(p.get("situs")) or "not on the tax roll",
                "Mail goes to": ", ".join(t for t in (*lines, town) if t) or "not on the tax roll"}
    return out


def local_data(cfg: dict, root: Path, cad_url, generated: str) -> tuple[dict, dict]:
    """(COUNTY, LAYERS) for the dashboard: all factors, the tool's own cutoffs, and owner details."""
    g = gpd.read_parquet(io.resolve_path(root, cfg["interim"]["scored"])).sort_values("rank", kind="stable")
    g = g.reset_index(drop=True)
    run = json.loads(io.resolve_path(root, cfg["output"]["run_summary"]).read_text(encoding="utf-8"))
    weights = {f: m for f, m in cfg["scoring"]["weights"].items() if m}
    shape = g.geometry.simplify(SIMPLIFY_M).to_crs(4326)
    built = None
    if "built_check" in cfg and (path := io.resolve_path(root, cfg["built_check"]["out"])).exists():
        b = pd.read_csv(path, dtype={"prop_id": str}, usecols=["rank", "prop_id", "built_check"])
        built = set(b.loc[b["built_check"] == "looks_built", ["rank", "prop_id"]].itertuples(index=False, name=None))
    parcels = []
    for i, p in g.iterrows():
        row = parcel(p, i, weights, shape[i], digits=12)
        if "mail_state" in p:
            state = _text(p["mail_state"])
            row["facts"].append(["Owner's state", f"in {state}" if state else "no mailing state"])
        row |= {"id": _text(p["prop_id"]), "own": owner_details(p), "cad": cad_url(p["prop_id"])}
        if built and (p["rank"], _text(p["prop_id"])) in built:
            row["built"] = 1
        parcels.append(row)
    notes = list(run.get("notes", []))
    try:
        layers, zones = context(cfg, root, g)
    except io.DataError as e:
        layers, zones = {"cities": [], "roads": {"type": "MultiLineString", "coordinates": []}}, None
        notes.insert(0, f"Cities, roads and flood zones couldn't be drawn on this map ({e.source}: {e.message}).")
    data = {"name": cfg["project"]["county_name"], "scanned": generated, "tiles": TILES, "local": True, "owners": "owner_name" in g,
            "a_min": cfg["grades"]["a_min"], "b_min": cfg["grades"]["b_min"],
            "acres": [cfg["filters"]["acres_min"], cfg["filters"]["acres_max"]],
            "factors": factors(cfg, growth_years(run), weights), "funnel": funnel(cfg, run), "notes": notes,
            "checked": built is not None, "parcels": parcels}
    return data, {**layers, "flood": zones}


def _inline(data) -> str:
    """JSON that is safe inside a script tag, whatever the tax roll holds."""
    return json.dumps(data, separators=(",", ":"), default=str).replace("<", "\\u003c")


def in_frame(page: str) -> str:
    """The page wrapped for a frame that gets its text directly (srcdoc), as Streamlit's does. Such a frame
    has no origin of its own, and MapLibre then ignores its helper thread's answers and draws no parcels.
    Loading the same text from a blob address fixes that, and nothing leaves the browser."""
    return ('<!DOCTYPE html><meta charset="utf-8"><style>html{background:#171b13}</style><script>location.replace('
            f'URL.createObjectURL(new Blob([{_inline(page)}],{{type:"text/html;charset=utf-8"}})))</script>')


def local_page(cfg: dict, root: Path, cad_url, generated: str) -> str:
    """The whole page as one text: styles, fonts, code and data inside. Only aerial photos load from outside."""
    read = lambda f: (WEBAPP / f).read_text(encoding="utf-8")  # noqa: E731
    data, layers = local_data(cfg, root, cad_url, generated)
    css = re.sub(r"url\(\.\./(fonts/[^)]+)\)", lambda m: "url(data:font/woff2;base64,"
                 + base64.b64encode((WEBAPP / m[1]).read_bytes()).decode() + ")", read("app.css"))
    parts = {"META": f"<title>{html.escape(data['name'])}</title>", "COUNTY": html.escape(data["name"]), "VIDEO": "",
             "MORE": "", "RUN": "", "SLUG": "", "SOURCES": "see the Data and notes tab.",
             "SCAN": f"Results from {html.escape(generated)}." + (
                 " This page shows owner names and addresses from the tax roll, so keep it to yourself." if data["owners"] else "")}
    page = read("page.html")
    for key, text in parts.items():
        page = page.replace(f"/*{key}*/", text)
    page = page.replace('<link rel="icon" href="favicon.ico">\n', "")
    inside = {'<link rel="stylesheet" href="maplibre/maplibre-gl.css">': f"<style>{read('maplibre/maplibre-gl.css')}</style>",
              '<link rel="stylesheet" href="app/app.css">': f"<style>{css}</style>",
              '<script src="maplibre/maplibre-gl.js"></script>': f"<script>{read('maplibre/maplibre-gl.js')}</script>",
              '<script src="-data.js"></script>': f"<script>const COUNTY={_inline(data)};</script>",
              '<script src="-map.js"></script>': f"<script>const LAYERS={_inline(layers)};</script>",
              '<script src="app/engine.js"></script>': f"<script>{read('engine.js')}</script>",
              '<script src="app/app.js"></script>': f"<script>{read('app.js')}</script>"}
    for tag, text in inside.items():
        if tag not in page:
            raise ValueError(f"webapp/page.html has no {tag}")
        page = page.replace(tag, text)
    return page
