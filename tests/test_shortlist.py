"""Checked shortlist (D46): made-up parcels and check files; no network."""

from __future__ import annotations

import copy
import json

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import box
from typer.testing import CliRunner

from parcels import cli, io, shortlist, ui_model
from parcels.config import resolve_county

FIPS = "48257"
IDS = ["10", "20", "30", "40", "50", "60"]


@pytest.fixture
def cfg(scoring_cfg, tmp_path):
    c = resolve_county(copy.deepcopy(scoring_cfg), FIPS, root=tmp_path)[0]
    c["shortlist"]["top_n"] = 2
    return c


def _write(cfg, root, built, roll=None, ids=IDS):
    """Scored parcels ranked 1..6 (stored out of order), plus the check files."""
    n = len(ids)
    g = gpd.GeoDataFrame({
        "rank": range(1, n + 1), "prop_id": ids, "grade": "A", "score": [90.126 - i for i in range(n)],
        "gis_acres": 20.0, "nearest_city": "Terrell", "dist_city_mi": 0.5, "offer_low": [None] + [1000.0] * (n - 1),
        "offer_high": [None] + [2000.0] * (n - 1), "flags": "", "owner_name": "SECRET OWNER",
    }, geometry=[box(i, 0, i + 1, 1) for i in range(n)], crs=32138)
    path = io.resolve_path(root, cfg["interim"]["scored"])
    path.parent.mkdir(parents=True, exist_ok=True)
    g.iloc[::-1].to_parquet(path)
    base = pd.DataFrame({"rank": g["rank"], "prop_id": g["prop_id"], "score": g["score"].round(2)})
    b = base.assign(built_check=built, maps_url="https://maps.example/x",
                    built_reason=["building_outline" if v == "looks_built" else
                                  "no_usable_satellite_images" if v == "not_checked" else "" for v in built])
    out = io.resolve_path(root, cfg["built_check"]["out"])
    out.parent.mkdir(parents=True, exist_ok=True)
    b.to_csv(out, index=False)
    if roll:
        base.assign(land_use_check=roll, review_reason=["county_lists_buildings" if v == "review" else "" for v in roll]
                    ).to_csv(io.resolve_path(root, cfg["county_rolls"]["out"]), index=False)


def _review(cfg, root, text):
    p = io.resolve_path(root, cfg["shortlist"]["reviews"])
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


CLEAR = ["no_sign"] * 6


def test_passes_over_flagged_parcels_and_keeps_original_ranks(cfg, tmp_path):
    _write(cfg, tmp_path, ["looks_built", "no_sign", "not_checked", "no_sign", "looks_built", "no_sign"])
    _, _, keep, aside, notes = shortlist.run_shortlist(cfg, tmp_path)
    assert keep["rank"].tolist() == [2, 4] and keep["score"].tolist() == [89.13, 87.13]
    assert aside["rank"].tolist() == [1, 3]  # rank 5 is below the last lead, so it was never passed over
    assert aside["reason"].tolist() == ["building_outline", "no_usable_satellite_images"]
    assert any("tax roll not used" in n for n in notes)


def test_county_roll_sets_aside_but_a_missing_roll_row_does_not(cfg, tmp_path):
    _write(cfg, tmp_path, CLEAR, roll=["review", "not_in_roll", "confirmed"] + ["confirmed"] * 3)
    _, _, keep, aside, _ = shortlist.run_shortlist(cfg, tmp_path)
    assert keep["checked_by"].tolist() == ["built_check", "built_check;county_roll"]
    assert aside["reason"].tolist() == ["county_lists_buildings"]


def test_a_persons_verdict_beats_every_check(cfg, tmp_path):
    _write(cfg, tmp_path, ["looks_built"] + ["no_sign"] * 5, roll=["review"] + ["confirmed"] * 5)
    _review(cfg, tmp_path, "prop_id,verdict,note\n10,Open,old shed\n20,built,\n")
    _, _, keep, aside, _ = shortlist.run_shortlist(cfg, tmp_path)
    assert keep["prop_id"].tolist() == ["10", "30"] and keep["checked_by"].iloc[0] == "your_review"
    assert keep["offer_low"].tolist() == ["n/a", 1000]
    assert aside[["prop_id", "reason"]].to_numpy().tolist() == [["20", "your_review"]]


def test_a_verdict_on_a_repeated_or_unknown_id_is_reported_not_used(cfg, tmp_path):
    _write(cfg, tmp_path, ["looks_built", "looks_built"] + ["no_sign"] * 4, ids=["10", "10", "30", "40", "50", "60"])
    _review(cfg, tmp_path, "prop_id,verdict\n10,open\n999,built\n")
    _, _, keep, _, notes = shortlist.run_shortlist(cfg, tmp_path)
    assert keep["prop_id"].tolist() == ["30", "40"]
    assert any("2 review(s) not used" in n and "10, 999" in n for n in notes)


@pytest.mark.parametrize("text,msg", [
    ("prop_id,verdict\n10,open\n20,maybe\n", "line 3"), ("prop_id\n10\n", "missing column"),
    ("prop_id,verdict\n10,open\n10,built\n", "listed twice"),
])
def test_bad_review_files_are_refused(cfg, tmp_path, text, msg):
    _write(cfg, tmp_path, CLEAR)
    _review(cfg, tmp_path, text)
    with pytest.raises(ValueError, match=msg):
        shortlist.run_shortlist(cfg, tmp_path)


def test_unseen_land_is_never_passed(cfg, tmp_path):
    _write(cfg, tmp_path, ["not_checked"] * 6)
    _, _, keep, aside, notes = shortlist.run_shortlist(cfg, tmp_path)
    assert len(keep) == 0 and len(aside) == 6 and any("only 0 parcels passed" in n for n in notes)


def test_checks_from_another_run_are_refused(cfg, tmp_path):
    _write(cfg, tmp_path, CLEAR)
    p = io.resolve_path(tmp_path, cfg["built_check"]["out"])
    t = pd.read_csv(p)
    t.loc[3, "score"] += 1
    t.to_csv(p, index=False)
    with pytest.raises(ValueError, match="different run"):
        shortlist.run_shortlist(cfg, tmp_path)


def test_cli_writes_only_its_two_files_and_no_owner_data(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "_load", lambda county: (cfg, tmp_path, FIPS))
    run = lambda: CliRunner().invoke(cli.app, ["shortlist"])  # noqa: E731
    assert run().exit_code == 2  # no run yet
    _write(cfg, tmp_path, CLEAR)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    res = run()
    assert res.exit_code == 0, res.output
    after = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert {p.name for p in after.keys() - before.keys()} == {"shortlist.csv", "set_aside.csv"}
    assert all(after[p] == v for p, v in before.items())
    assert not any(b"SECRET" in after[p] for p in after.keys() - before.keys())
    io.resolve_path(tmp_path, cfg["built_check"]["out"]).unlink()
    res = run()
    assert res.exit_code == 1 and "check-built" in res.output


def test_dashboard_hides_a_list_from_an_older_run(cfg, tmp_path):
    _write(cfg, tmp_path, CLEAR)
    top = pd.DataFrame({"rank": [1, 2, 3], "prop_id": ["10", "20", "30"], "score": [90.13, 89.13, 88.13]})
    assert ui_model.shortlist.load(cfg, tmp_path, top) is None
    shortlist.run_shortlist(cfg, tmp_path)
    paths = ui_model.output_paths(cfg, tmp_path)
    top.to_csv(paths["csv"], index=False)
    paths["run_summary"].write_text(json.dumps({"scored": 3}), encoding="utf-8")
    dash = ui_model.load_dashboard(cfg, tmp_path)
    assert dash.shortlist["prop_id"].tolist() == ["10", "20"] and dash.shortlist["offer_low"].isna().tolist() == [True, False]
    assert ui_model.shortlist.load(cfg, tmp_path, top)["rank"].tolist() == [1, 2]
    assert ui_model.shortlist.load(cfg, tmp_path, top.assign(score=1.0)) is None
