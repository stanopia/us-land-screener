"""End to end: the real commands and the real dashboard on a whole made-up county.

What goes in and what should come out are in tests/fixtures/sample_county/, written down by
hand and by plain arithmetic, not copied from the tool's output.
"""

from __future__ import annotations

import json
import re
import shutil
import socket
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import Polygon
from streamlit.testing.v1 import AppTest
from typer.testing import CliRunner

import sample_county
from parcels import cli, map_app, pipeline
from parcels.config import load_config, resolve_county
from sample_county import FIPS

pytestmark = pytest.mark.e2e
UI_APP = str(Path(cli.__file__).with_name("ui_app.py"))


def parcels_cmd(root: Path, *args: str):
    return CliRunner().invoke(cli.app, ["--root", str(root), "--config", str(root / "config.yaml"), *args])


@pytest.fixture(scope="module")
def blank(tmp_path_factory) -> Path:
    """The made-up county's input files, before any run."""
    return sample_county.build(tmp_path_factory.mktemp("county") / "inputs")


@pytest.fixture(scope="module")
def finished(blank, tmp_path_factory) -> Path:
    """The same county after one `parcels run`, with the network off."""
    root = tmp_path_factory.mktemp("county") / "finished"
    shutil.copytree(blank, root)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(socket, "socket", lambda *a, **k: pytest.fail("the run used the network"))
        result = parcels_cmd(root, "run", "--county", FIPS)
    assert result.exit_code == 0, result.output
    return root


@pytest.fixture
def county(blank, tmp_path) -> Path:
    """A copy of the inputs that a test may damage."""
    return Path(shutil.copytree(blank, tmp_path / "county"))


def top50(root: Path) -> pd.DataFrame:
    return pd.read_csv(root / f"out/{FIPS}/top50.csv")


# --- sample input against expected output ------------------------------------


def test_each_parcel_ends_where_its_rule_says(finished):
    table = sample_county.input_table().set_index("PIN")["expected"]
    kept = gpd.read_parquet(finished / f"data/interim/{FIPS}/filtered.parquet").set_index("prop_id")
    clean = gpd.read_parquet(finished / f"data/interim/{FIPS}/parcels_clean.parquet").set_index("prop_id")
    got = {}
    for pin in table.index:
        if pin not in clean.index:
            got[pin] = "duplicate"
        elif pin in kept.index:
            got[pin] = kept.loc[pin, "exclusion_reason"] if kept.loc[pin, "excluded"] else "ranked"
        else:
            got[pin] = "acreage" if not 10 <= clean.loc[pin, "gis_acres"] <= 200 else "use_filter"
    assert got == table.to_dict()

    summary = json.loads((finished / f"out/{FIPS}/run_summary.json").read_text(encoding="utf-8"))
    assert [(s["stage"], s["remaining"]) for s in summary["funnel"]] == [
        ("total", 18), ("use_filter", 15), ("acreage", 13),
        ("excl_flood", 12), ("excl_frontage", 11), ("excl_gov", 10)]


def test_scores_match_the_hand_calculation(finished):
    want = pd.read_csv(sample_county.FIXTURES / "expected_top50.csv")
    got = top50(finished)[list(want.columns)]
    words = ["rank", "prop_id", "grade", "flags"]
    pd.testing.assert_frame_equal(got[words], want[words])
    points = [c for c in want.columns if c not in words]
    np.testing.assert_allclose(got[points], want[points], atol=0.011)   # both are rounded to 0.01


def test_outputs_hold_together(finished, scoring_cfg):
    t, weights = top50(finished), scoring_cfg["scoring"]["weights"]
    assert t["rank"].tolist() == list(range(1, len(t) + 1)) and t["score"].is_monotonic_decreasing
    assert t["prop_id"].is_unique
    for factor, most in weights.items():
        assert t[f"s_{factor}"].between(0, most).all(), factor
    assert (t[[f"s_{f}" for f in weights]].sum(axis=1) - t["score"]).abs().max() < 0.1
    out = finished / f"out/{FIPS}"
    assert (out / "parcel_01.pdf").read_bytes().startswith(b"%PDF")
    assert "S05" in (out / "map.html").read_text(encoding="utf-8")


def test_a_second_run_gives_the_same_file(finished, blank, tmp_path):
    root = Path(shutil.copytree(finished, tmp_path / "again"))
    first = (root / f"out/{FIPS}/top50.csv").read_bytes()
    reused = parcels_cmd(root, "run", "--county", FIPS)
    assert reused.exit_code == 0 and "filter: reused interim" in reused.output
    assert (root / f"out/{FIPS}/top50.csv").read_bytes() == first
    fresh = parcels_cmd(root, "run", "--county", FIPS, "--fresh")
    assert fresh.exit_code == 0 and "filter: computed" in fresh.output
    assert (root / f"out/{FIPS}/top50.csv").read_bytes() == first


def test_one_step_at_a_time_matches_a_single_run(finished, county):
    for step in ("check-data", "profile", "filter", "enrich", "score", "export", "export-public", "outreach"):
        result = parcels_cmd(county, step, "--county", FIPS)
        assert result.exit_code == 0, f"{step}: {result.output}"
    assert (county / f"out/{FIPS}/top50.csv").read_bytes() == (finished / f"out/{FIPS}/top50.csv").read_bytes()
    shared = (county / f"out/{FIPS}/parcels_public.csv").read_text(encoding="utf-8")
    assert "MADE-UP OWNER" not in shared and "Sample Street" not in shared


def test_profile_reports_blank_fields_in_the_file(blank):
    shown = parcels_cmd(blank, "profile", "--county", FIPS, "--schema").output
    assert "parcel count: 19  (distinct prop_id: 19)" in shown and "constant: 2025" in shown
    roads = parcels_cmd(blank, "profile", "--county", FIPS, "--source", "roads").output
    assert "MTFCC: present -> S1400 (1) ; S1200 (1)" in roads


# --- bad data ----------------------------------------------------------------


def _text_values(g):
    return g.assign(MKT=g["MKT"].astype(str))


@pytest.mark.parametrize("damage, message", [
    (lambda g: g.drop(columns="MKT"), "mapped columns absent from the parcel file: mkt_value->MKT"),
    (_text_values, "mkt_value is not numeric"),
    (lambda g: g.iloc[:0], "parcels.gpkg has no rows"),
    (lambda g: g[g["PIN"] == "S18"], "none passed the filters"),
], ids=["missing column", "numbers stored as text", "empty file", "nothing left"])
def test_a_bad_parcel_file_stops_with_a_plain_message(county, damage, message):
    sample_county.write_parcels(county, damage(sample_county.parcels()))
    result = parcels_cmd(county, "run", "--county", FIPS)
    assert result.exit_code == 1 and isinstance(result.exception, SystemExit)
    assert message in result.output and "Traceback" not in result.output
    assert not (county / f"out/{FIPS}/top50.csv").exists()


def test_a_damaged_file_stops_with_a_plain_message(county):
    (county / f"data/raw/{FIPS}/parcels/parcels.gpkg").write_bytes(b"half a download")
    for command in ("run", "check-data", "profile"):
        result = parcels_cmd(county, command, "--county", FIPS)
        assert result.exit_code == 1 and isinstance(result.exception, SystemExit), command
        assert "cannot read parcels.gpkg" in result.output, command


def test_bad_rows_are_dropped_or_repaired_without_stopping_the_run(county):
    g = sample_county.parcels().astype({"IMP": float, "MKT": float})
    g.loc[g["PIN"] == "S01", "IMP"] = np.nan         # can't tell whether it has a building
    g.loc[g["PIN"] == "S03", "MKT"] = -5             # a value that can't be right
    g.loc[g["PIN"] == "S04", "geometry"] = None      # no shape, so no acreage
    x0, y0, x1, y1 = g.loc[g["PIN"] == "S02", "geometry"].iloc[0].bounds
    g.loc[g["PIN"] == "S02", "geometry"] = Polygon([(x0, y0), (x1, y1), (x1, y0), (x0, y1)])  # crosses itself
    g = g[g["PIN"] != "S19"]
    sample_county.write_parcels(county, g)
    result = parcels_cmd(county, "run", "--county", FIPS)
    assert result.exit_code == 0, result.output
    ranked = set(top50(county)["prop_id"])
    assert ranked == {"S02", "S05", "S06", "S07", "S08", "S09", "S10"}


def test_missing_optional_layers_score_half_and_are_flagged(county, monkeypatch):
    for layer in ("wetlands", "soils", "canopy"):
        shutil.rmtree(county / f"data/raw/{FIPS}/{layer}")
    # the run tries to download them; the network is off, so each one fails
    monkeypatch.setattr("parcels.fetch.time.sleep", lambda s: None)
    result = parcels_cmd(county, "run", "--county", FIPS)
    assert result.exit_code == 0, result.output
    t = top50(county)
    assert set(t["s_wetlands"]) == {4.0} and set(t["s_soils"]) == {4.0} and set(t["s_canopy"]) == {2.0}
    for flag in ("no_wetland_data", "no_soil_data", "no_canopy_data"):
        assert t["flags"].str.contains(flag).all(), flag


@pytest.mark.parametrize("command, first", [("enrich", "filter"), ("score", "enrich"), ("export", "score")])
def test_steps_out_of_order_say_what_to_run_first(blank, command, first):
    result = parcels_cmd(blank, command, "--county", FIPS)
    assert result.exit_code == 2 and f"run `parcels {first}` first" in result.output


# --- the dashboard -----------------------------------------------------------


class LoopbackOnly(socket.socket):
    """Streamlit's event loop needs a local socket pair. Anything further away is refused."""

    def connect(self, address):
        if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1"):
            raise OSError(f"network access is disabled during tests: {address[0]}")
        return super().connect(address)


@pytest.fixture
def dashboard(monkeypatch):
    """Open the real dashboard page on a workspace, without a browser."""
    monkeypatch.setattr(socket, "socket", LoopbackOnly)

    def open_on(root: Path) -> AppTest:
        monkeypatch.setenv("PARCELS_ROOT", str(root))
        monkeypatch.setenv("PARCELS_CONFIG", str(root / "config.yaml"))
        monkeypatch.setattr("sys.path", list(sys.path))   # the page edits it
        return AppTest.from_file(UI_APP, default_timeout=60).run()
    return open_on


def _words(page: AppTest) -> str:
    return " ".join(str(e.value) for kind in (page.caption, page.warning, page.info, page.success, page.error)
                    for e in kind)


def test_dashboard_runs_a_county_from_the_button(county, dashboard):
    page = dashboard(county)
    assert not page.exception and page.title[0].value == "Sample County, OK"
    assert "No results yet" in _words(page)
    page.sidebar.button[0].click().run()
    assert not page.exception and not page.error
    assert "Done" in _words(page)
    assert {m.label: m.value for m in page.metric} == {
        "Scored": "10", "Grade A": "5", "Grade B": "4", "Grade C": "1", "Unusable value": "1"}


def _page_data(text: str, name: str):
    return json.loads(re.search(rf"<script>const {name}=(.*?);</script>", text)[1])


def test_dashboard_map_page_matches_the_tool(finished):
    """The map page inside the dashboard: same parcels, order, points and cutoffs as the run."""
    cfg, _ = resolve_county(load_config(finished / "config.yaml"), FIPS, root=finished)
    text = map_app.local_page(cfg, finished, lambda pid: f"https://example.com/?q={pid}", "January 1, 2027")
    data, g = _page_data(text, "COUNTY"), gpd.read_parquet(finished / cfg["interim"]["scored"]).sort_values("rank")
    assert [p["id"] for p in data["parcels"]] == list(g["prop_id"])
    assert [sum(p["pts"]) for p in data["parcels"]] == pytest.approx(list(g["score"]))
    assert (data["a_min"], data["b_min"]) == (cfg["grades"]["a_min"], cfg["grades"]["b_min"])
    assert [f["key"] for f in data["factors"]] == list(cfg["scoring"]["weights"])
    assert data["parcels"][0]["own"]["Owner"].startswith("MADE-UP OWNER") and "keep it to yourself" in text
    assert _page_data(text, "LAYERS")["cities"]
    assert not re.search(r'(?:src|href)="(?!https?:|data:|#)[^"]+"', text.split("</head>")[0])  # all of it is inside


def test_map_page_survives_hostile_text_in_the_tax_roll(finished, tmp_path):
    """Tax-roll text can't close the script it travels in, and the page is saved nowhere."""
    finished = Path(shutil.copytree(finished, tmp_path / "copy"))
    cfg, _ = resolve_county(load_config(finished / "config.yaml"), FIPS, root=finished)
    path = finished / cfg["interim"]["scored"]
    g = gpd.read_parquet(path)
    g["owner_name"] = "</script><script>alert(1)</script>"
    g.to_parquet(path)
    before = {f for f in finished.rglob("*")}
    framed = map_app.in_frame(map_app.local_page(cfg, finished, lambda pid: None, "today"))
    assert "<script>alert(1)" not in framed and framed.count("</script>") == 1
    assert {f for f in finished.rglob("*")} == before


def test_dashboard_filters_the_table(finished, dashboard):
    page = dashboard(finished)
    assert not page.exception and "10 of 10 parcels" in _words(page)
    page.multiselect[0].set_value(["C"]).run()
    assert "1 of 10 parcels" in _words(page)
    page.multiselect[0].set_value(["A", "B", "C"])
    page.text_input[0].set_value("made-up owner 02").run()
    assert not page.exception and "1 of 10 parcels" in _words(page)


def test_dashboard_explains_a_failed_run(county, dashboard):
    (county / f"data/raw/{FIPS}/parcels/parcels.gpkg").write_bytes(b"half a download")
    page = dashboard(county)
    page.sidebar.button[0].click().run()
    assert not page.exception
    assert "Problem with the parcels data: cannot read parcels.gpkg" in page.error[0].value


def test_dashboard_survives_an_unexpected_error(county, dashboard, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("made-up failure")
    monkeypatch.setattr(pipeline, "run_pipeline", boom)
    page = dashboard(county)
    page.sidebar.button[0].click().run()
    assert page.error[0].value == "Run failed: made-up failure"
