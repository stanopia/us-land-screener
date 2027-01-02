"""export_map: one self-contained Folium map (out/map.html).

D10: a single HTML file with the data embedded, Leaflet/CSS from CDN and online
basemap tiles (needs a connection to view, not to build — no network here).

All scored parcels are filled by grade with a three-colour legend; the top 50 are
outlined and rank-labelled; each parcel's popup carries acres, owner, score,
grade, the points for each of the ten factors,
percent in a flood zone, and data gaps in plain words. Flood zones, city limits, and major roads are
toggle layers, off by default. Geometry is simplified at map.simplify_tolerance_m
and coordinates are rounded, to keep the file well under map.max_bytes.
"""

from __future__ import annotations

from pathlib import Path

import folium
import geopandas as gpd
import numpy as np
import shapely

from . import export_public, io, summary
from . import roads as roads_mod

GRADE_COLORS = {"A": "#1a9850", "B": "#fdae61", "C": "#d73027"}  # green / amber / red

# Keyless online basemaps (D10). Esri's tile services allow anonymous browser use
# and, unlike OSM's tile CDN, do not 403 embedded/webview requests; CartoDB now
# needs an API key. Streets is the default; satellite helps the parcel review.
ESRI_ATTR = "Tiles &copy; Esri"
ESRI_STREET = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}"
ESRI_IMAGERY = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
# USGS aerial photos: public domain, so a screenshot or video of the map can be shared (with credit).
USGS_ATTR = "Aerial photos: USGS National Map"
USGS_IMAGERY = ("https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/"
                "tile/{z}/{y}/{x}")

# slim popup schema: only what the popup needs (keeps the embedded GeoJSON
# small and avoids carrying mailing address / value fields into the HTML).
POPUP_FIELDS = [
    "prop_id", "gis_acres", "owner_name", "score", "grade",
    "s_flat", "s_road", "s_city", "s_growth", "s_shape", "s_owner",
    "s_wetlands", "s_soils", "s_canopy", "s_value",
    "pct_floodplain", "value_ratio", "flags",
]
POPUP_ALIASES = [
    "Parcel ID", "Acres", "Owner", "Score", "Grade",
    "Points: flat land", "Points: road access", "Points: close to a city",
    "Points: population growth", "Points: compact shape", "Points: out-of-state owner",
    "Points: little wetland", "Points: buildable soil", "Points: few trees",
    "Points: low value for area",
    "% in flood zone", "Value vs similar land (1 = same)", "Data gaps and warnings",
]


def _prep(gdf: gpd.GeoDataFrame, tol_m: float, wgs: int, ndigits: int = 5) -> gpd.GeoDataFrame:
    """Simplify in metres, reproject to WGS84, and round coords to shrink the JSON."""
    g = gdf.copy()
    g["geometry"] = g.geometry.simplify(tol_m, preserve_topology=True)
    g = g.to_crs(wgs)
    g["geometry"] = shapely.transform(g.geometry.values, lambda a: np.round(a, ndigits))
    g = g[~g.geometry.is_empty & g.geometry.notna()]
    return g


def _legend_html(counts: dict, provisional: str | None = None) -> str:
    rows = "".join(
        f'<div><span style="background:{GRADE_COLORS[k]};width:12px;height:12px;'
        f'display:inline-block;margin-right:6px;border:1px solid #555"></span>'
        f'{k} (&ge;{lbl}) — {counts.get(k, 0)}</div>'
        for k, lbl in (("A", 70), ("B", 50), ("C", 0))
    )
    warn = (f'<div style="max-width:230px;margin-bottom:6px;color:#a01c1c"><b>{provisional}</b></div>'
            if provisional else "")
    return (
        '<div style="position:fixed;bottom:24px;left:24px;z-index:9999;background:white;'
        'padding:10px 12px;border:1px solid #999;border-radius:4px;font:12px/1.5 sans-serif;'
        'box-shadow:0 1px 4px rgba(0,0,0,.3)">' + warn + '<b>Grade</b>' + rows
        + f'<div style="max-width:230px;margin-top:6px;font-size:11px;line-height:1.35">{summary.LIMITS}</div></div>'
    )


def build_map(
    scored: gpd.GeoDataFrame,
    flood: gpd.GeoDataFrame | None,
    places: gpd.GeoDataFrame | None,
    roads: gpd.GeoDataFrame | None,
    cfg: dict,
    provisional: str | None = None,
) -> folium.Map:
    wgs = cfg["crs"]["wgs84"]
    tol = cfg["map"]["simplify_tolerance_m"]

    # a copy to share (share.py) has no owner column; any other missing field is an error
    popup = [(f, a) for f, a in zip(POPUP_FIELDS, POPUP_ALIASES) if f != "owner_name" or f in scored]
    fields, aliases = [f for f, _ in popup], [a for _, a in popup]
    slim = scored[fields + [scored.geometry.name]].copy()
    for c in ["gis_acres", "score", "s_flat", "s_road", "s_city", "s_growth", "s_shape",
              "s_owner", "s_wetlands", "s_soils", "s_canopy", "s_value", "value_ratio"]:
        slim[c] = slim[c].round(2)
    slim["flags"] = ["; ".join(summary.flag_labels(f, cfg)) for f in slim["flags"]]
    slim["pct_floodplain"] = slim["pct_floodplain"].round(1)
    slim["rank"] = scored["rank"].to_numpy()
    slim = _prep(slim, tol, wgs)

    minx, miny, maxx, maxy = slim.total_bounds
    m = folium.Map(tiles=None, control_scale=True)
    # add the non-default first; folium makes the LAST-added base layer active, so
    # Streets ends up the default (grade fills read best on a light basemap).
    folium.TileLayer(ESRI_IMAGERY, attr=ESRI_ATTR, name="Satellite (Esri)").add_to(m)
    folium.TileLayer(USGS_IMAGERY, attr=USGS_ATTR, name="Aerial photos (USGS)", max_native_zoom=16).add_to(m)
    folium.TileLayer(ESRI_STREET, attr=ESRI_ATTR, name="Streets (Esri)").add_to(m)
    m.fit_bounds([[miny, minx], [maxy, maxx]])

    # all scored parcels, filled by grade
    folium.GeoJson(
        slim.drop(columns=["rank"]),
        name="Parcels by grade",
        style_function=lambda f: {
            "fillColor": GRADE_COLORS.get(f["properties"]["grade"], "#888"),
            "color": "#333", "weight": 0.4, "fillOpacity": 0.55,
        },
        popup=folium.GeoJsonPopup(fields=fields, aliases=aliases, localize=True),
    ).add_to(m)

    # top 50: outline + rank label. It sits above "Parcels by grade", so it needs
    # its own popup or a click on a top-50 parcel would hit a popup-less layer.
    top = slim[slim["rank"] <= cfg["ranking"]["top_n"]]
    folium.GeoJson(
        top[fields + ["geometry"]],
        name="Top 50 (outlined)",
        style_function=lambda f: {"fillOpacity": 0, "color": "#1f3b8b", "weight": 2.2},
        popup=folium.GeoJsonPopup(fields=fields, aliases=aliases, localize=True),
    ).add_to(m)
    labels = folium.FeatureGroup(name="Top 50 rank labels")
    for _, r in top.iterrows():
        pt = r.geometry.representative_point()
        folium.map.Marker(
            [pt.y, pt.x],
            icon=folium.DivIcon(
                html=f'<div style="font:bold 11px sans-serif;color:#1f3b8b;'
                f'text-shadow:0 0 2px #fff,0 0 2px #fff">{int(r["rank"])}</div>'
            ),
        ).add_to(labels)
    labels.add_to(m)

    # toggle overlays (off by default)
    if flood is not None and len(flood):
        folium.GeoJson(
            _prep(flood[[flood.geometry.name]], tol, wgs),
            name="Flood zones (FEMA)", show=False,
            style_function=lambda f: {"fillColor": "#3182bd", "color": "#3182bd",
                                      "weight": 0.3, "fillOpacity": 0.3},
        ).add_to(m)
    if places is not None and len(places):
        folium.GeoJson(
            _prep(places[[places.geometry.name]], tol, wgs),
            name="City limits", show=False,
            style_function=lambda f: {"fillOpacity": 0, "color": "#756bb1", "weight": 1.5},
        ).add_to(m)
    if roads is not None and len(roads):
        folium.GeoJson(
            _prep(roads[[roads.geometry.name]], tol, wgs),
            name="Major roads", show=False,
            style_function=lambda f: {"color": "#e6550d", "weight": 1.5},
        ).add_to(m)

    folium.LayerControl(collapsed=False).add_to(m)
    counts = scored["grade"].value_counts().to_dict()
    m.get_root().html.add_child(folium.Element(_legend_html(counts, provisional)))
    return m


def run_export_map(cfg: dict, root: Path, *, shared_to: Path | None = None) -> tuple[Path, int, float]:
    """Build out/map.html; return (path, size_bytes, simplify_tolerance_m).
    With `shared_to`, write a copy there without owner details (D59)."""
    working = cfg["crs"]["working"]
    scored = io.read_geoparquet(io.resolve_path(root, cfg["interim"]["scored"]))
    if shared_to:
        scored = export_public.drop_private(scored)

    flood = io.load_vector("nfhl", cfg["raw"]["nfhl"], root, to_crs=working)
    fld = cfg["exclusions"]["flood"]
    if fld["sfha_field"] in flood.columns:
        flood = flood[flood[fld["sfha_field"]] == fld["sfha_true_value"]]

    places = io.load_vector("tiger_places", cfg["raw"]["tiger_places"], root, to_crs=working)
    pc = cfg["enrich"]["places"]
    if pc.get("exclude_cdp"):
        places = places[places["LSAD"] != pc["cdp_lsad"]]

    roads = roads_mod.major_subset(roads_mod.load_roads(cfg, root, working), roads_mod.spec(cfg))

    m = build_map(scored, flood, places, roads, cfg,
                  summary.provisional_note(cfg, summary.read_enrich_meta(cfg, root)))
    path = shared_to or io.resolve_path(root, cfg["output"]["map"])
    path.parent.mkdir(parents=True, exist_ok=True)
    m.save(str(path))
    return path, path.stat().st_size, cfg["map"]["simplify_tolerance_m"]
