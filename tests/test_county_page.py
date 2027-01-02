"""The real-county demo page must never carry an owner, an address or a parcel number."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pytest

from parcels import pipeline
from parcels.config import load_config, resolve_county

REPO = Path(__file__).resolve().parents[1]


def script(name):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


KEYS = {"id", "acres", "city", "pts", "facts", "flags", "geo", "cap", "built", "photo"}


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8").split("=", 1)[1].rstrip(";\n"))


def test_page_leaves_out_people(tmp_path):
    sample, page = script("build_sample_county"), script("build_county_page")
    sample.build(tmp_path)
    cfg, fips = resolve_county(load_config(tmp_path / "config.yaml"), sample.FIPS, root=tmp_path)
    pipeline.run_pipeline(cfg, tmp_path, fips)
    out = tmp_path / "page"
    page.build(tmp_path, fips, out, "January 1, 2027", "", [], photos=False)
    files = [f for f in out.rglob("*") if f.suffix in {".html", ".js", ".css", ".json"}]
    text = "".join(f.read_text(encoding="utf-8") for f in files)
    g = gpd.read_parquet(tmp_path / cfg["interim"]["scored"])
    for col in ("owner_name", "mail_addr", "mail_line1", "mail_line2", "situs", "prop_id"):
        values = [v for v in g[col].dropna().astype(str).unique() if v.strip()] if col in g else []
        assert not [v for v in values if f'"{v}"' in text or (len(v) > 7 and v in text)], col
    data = read(next(out.glob("*-data.js")))
    assert all(set(p) <= KEYS for p in data["parcels"])
    assert not any("owner" in f["label"].lower() for f in data["factors"])


PUBLISHED = sorted((REPO / "docs" / "demo").glob("*-data.js"))


@pytest.mark.parametrize("path", PUBLISHED, ids=lambda p: p.name)
def test_committed_pages_hold_only_the_allowed_fields(path):
    data = read(path)
    assert all(set(p) <= KEYS and p["id"].startswith("Parcel ") for p in data["parcels"])
    assert all((path.parent / p["photo"][0]).exists() for p in data["parcels"] if "photo" in p)


def test_grade_totals_match_the_full_tool():
    page = script("build_county_page")
    parcels = [{"pts": [s]} for s in (9.04, 8, 7, 6, 5)] + [{"pts": [9.5], "cap": 1}]
    a, b = page.cutoffs(parcels, {"flat": 10}, pd.Series(list("ABBCCC")))
    assert 80 < a <= 90.4 and 60 < b <= 70


def test_front_page_keeps_the_old_links_working():
    demo = REPO / "docs" / "demo"
    front = (demo / "index.html").read_text(encoding="utf-8")
    assert 'id="video"' in front and 'id="real"' in front and 'href="sample-county.html"' in front
    assert "/*" not in front  # every part was filled in
    assert "noindex" not in front
    assert 'location.replace("./"+location.hash)' in (demo / "kaufman-county-tx.html").read_text(encoding="utf-8")


PAGES = [p for p in (REPO / "docs" / "demo").glob("*.html") if "app/app.js" in p.read_text(encoding="utf-8")]


@pytest.mark.parametrize("path", PAGES, ids=lambda p: p.name)
def test_every_file_a_page_loads_is_in_the_repository(path):
    """A missing file shows as an empty map, not as an error. Only the aerial photos come from outside."""
    wanted = re.findall(r'(?:src|href)="(?!https?:|#|mailto:|data:)([^"#?]+)', path.read_text(encoding="utf-8"))
    css = (path.parent / "app" / "app.css").read_text(encoding="utf-8")
    wanted += [f"app/{u}" for u in re.findall(r"url\([\"']?(?!data:)([^)\"']+)", css)]
    assert wanted and not [w for w in wanted if not (path.parent / w).exists()]
    outside = re.findall(r'<(?:script|link rel="stylesheet")[^>]*(?:src|href)="(https?:[^"]+)',
                         path.read_text(encoding="utf-8"))
    assert not outside


@pytest.mark.parametrize("path", sorted((REPO / "docs" / "demo").glob("*-map.js")), ids=lambda p: p.name)
def test_map_context_holds_only_public_layers(path):
    layers = read(path)
    assert set(layers) <= {"cities", "roads", "flood"}
    assert all(set(c) <= {"n", "c", "k"} for c in layers["cities"])
    shapes = [layers["roads"]]
    if layers["flood"]:
        flood = path.with_name(path.name.replace("-map.js", "-flood.json"))
        shapes.append(json.loads(flood.read_text(encoding="utf-8")))
    assert all(set(g) == {"type", "coordinates"} for g in shapes)  # shapes only, no attributes


@pytest.mark.parametrize("name", ["app.css", "engine.js", "app.js"])
def test_demo_runs_the_same_code_as_the_dashboard(name):
    """docs/demo/app/ is a copy. Edit src/parcels/webapp/, then rebuild the page."""
    ours = (REPO / "src/parcels/webapp" / name).read_text(encoding="utf-8")
    assert (REPO / "docs/demo/app" / name).read_text(encoding="utf-8") == ours
