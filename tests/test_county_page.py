"""The real-county demo page must never carry an owner, an address or a parcel number."""

from __future__ import annotations

import importlib.util
import json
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
    text = "".join(f.read_text(encoding="utf-8") for f in out.iterdir())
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
    assert "/*" not in front.split("</style>")[1].split("<script")[0]  # every part was filled in
    assert "noindex" not in front
    assert 'location.replace("./"+location.hash)' in (demo / "kaufman-county-tx.html").read_text(encoding="utf-8")
