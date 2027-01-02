"""The published sample must hold only invented parcels and match the current CSV layout."""

import json
from pathlib import Path

import pandas as pd

from parcels.config import load_config
from parcels.export_csv import CSV_COLUMNS

REPO = Path(__file__).parents[1]
SAMPLE = REPO / "docs" / "sample"


def test_sample_csv_is_made_up_and_current():
    t = pd.read_csv(SAMPLE / "sample-top50.csv")
    assert t["prop_id"].str.startswith("SAMPLE-").all()
    assert t["owner_name"].str.startswith("MADE-UP OWNER").all()
    assert set(t["mail_state"]) <= {"XX", "ZZ"} and set(t["mail_city"]) == {"Sampleville"}
    assert t["situs"].isna().all()
    # a new top-50 column means the sample needs rebuilding
    assert list(t.columns) == [c for c in CSV_COLUMNS if c not in ("lat", "lon", "maps_url")]


def test_demo_page_holds_only_invented_parcels_and_loads_nothing():
    page = (SAMPLE.parent / "demo" / "sample-county.html").read_text(encoding="utf-8")
    data = json.loads(page.split("const D=", 1)[1].split(";\nconst $", 1)[0])
    assert len(data["parcels"]) == 340
    assert all(p["id"].startswith("Sample ") for p in data["parcels"])
    # points must match the published weights, and no parcel can beat a factor's maximum
    weights = load_config(REPO / "config.yaml")["scoring"]["weights"]
    assert [f["max"] for f in data["factors"]] == list(weights.values())
    assert all(v <= f["max"] for p in data["parcels"] for v, f in zip(p["pts"], data["factors"]))
    assert "<script src" not in page and "<link" not in page and "fetch(" not in page
