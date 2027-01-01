"""Offline tests for ui_model: county discovery, funnel/flags/caveats, top-50
filtering, and dashboard assembly from a county's outputs. No Streamlit, no
network — a purity test asserts ui_model never imports streamlit.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import unquote

import pandas as pd
import pytest

from parcels import staleness, ui_model
from parcels.config import find_config, load_config
from parcels.export_csv import CSV_COLUMNS

# --- purity -----------------------------------------------------------------


def test_ui_model_has_no_streamlit_dependency():
    src = Path(ui_model.__file__).read_text()
    assert "import streamlit" not in src and "from streamlit" not in src


# --- county discovery -------------------------------------------------------


def _cfg_raw():
    return {
        "raw": {"parcels": {"dir": "data/raw/{fips}/parcels"}},
        "output": {"run_summary": "out/{fips}/run_summary.json"},
    }


def test_list_counties_covers_all_tx_and_marks_disk_state(tmp_path):
    # Kaufman: outputs on disk; Van Zandt: raw on disk; a non-TX 5-digit dir; noise
    (tmp_path / "out/48257").mkdir(parents=True)
    (tmp_path / "out/48257/run_summary.json").write_text("{}")
    (tmp_path / "data/raw/48467/parcels").mkdir(parents=True)
    (tmp_path / "data/raw/48467/parcels/x.shp").write_text("x")
    (tmp_path / "out/06037").mkdir(parents=True)  # not a TX county, but on disk
    (tmp_path / "out/06037/run_summary.json").write_text("{}")
    (tmp_path / "out/notafips").mkdir(parents=True)  # ignored (not 5 digits)

    opts = ui_model.list_counties(_cfg_raw(), tmp_path)
    by_fips = {o.fips: o for o in opts}

    assert len(opts) == 255  # 254 TX + the on-disk non-TX 06037
    assert [o.name for o in opts] == sorted(o.name for o in opts)  # sorted by name
    assert by_fips["48257"].name == "Kaufman County, TX"
    assert by_fips["48257"].has_outputs and by_fips["48257"].last_run is not None
    assert not by_fips["48257"].has_raw
    assert by_fips["48467"].has_raw and not by_fips["48467"].has_outputs
    assert by_fips["06037"].name == "County 06037"  # fallback name for a non-TX fips
    assert not by_fips["48001"].has_raw and not by_fips["48001"].has_outputs  # untouched county
    assert "notafips" not in by_fips


def test_list_counties_names_non_tx_from_manifest(tmp_path):
    # a non-TX county on disk is named from its fetch manifest, not "County <fips>" (P5)
    (tmp_path / "data/raw/40109/parcels").mkdir(parents=True)
    (tmp_path / "data/raw/40109/parcels/p.shp").write_text("x")
    (tmp_path / "data/raw/40109/manifest.json").write_text(
        json.dumps({"county_name": "Oklahoma County, OK"}))
    by_fips = {o.fips: o for o in ui_model.list_counties(_cfg_raw(), tmp_path)}
    assert by_fips["40109"].name == "Oklahoma County, OK"
    assert by_fips["40109"].has_raw


def test_list_counties_fips_order_stable_when_a_run_completes(tmp_path):
    # The selectbox uses this FIPS sequence as its options; it must NOT change when
    # an existing TX county gains results, or Streamlit resets the picker mid-use.
    cfg = _cfg_raw()
    before = [o.fips for o in ui_model.list_counties(cfg, tmp_path)]
    (tmp_path / "out/48467").mkdir(parents=True)
    (tmp_path / "out/48467/run_summary.json").write_text("{}")  # a run just finished
    after = [o.fips for o in ui_model.list_counties(cfg, tmp_path)]
    assert before == after


# --- funnel / flags / caveats ----------------------------------------------


def test_funnel_table_labels_carry_thresholds():
    cfg = load_config(find_config())  # real config (has the ui: block + thresholds)
    funnel = [
        {"stage": "total", "remaining": 1000, "removed": 0},
        {"stage": "use_filter", "remaining": 400, "removed": 600},
        {"stage": "acreage", "remaining": 200, "removed": 200},
        {"stage": "excl_flood", "remaining": 150, "removed": 50},
        {"stage": "excl_frontage", "remaining": 120, "removed": 30},
        {"stage": "excl_gov", "remaining": 110, "removed": 10},
    ]
    df = ui_model.funnel_table(funnel, cfg)
    labels = dict(zip(df["stage"], df["label"]))
    assert "10 to 200 acres" in labels["acreage"]
    assert "25% of the parcel at most" in labels["excl_flood"]
    assert "within 30 m" in labels["excl_frontage"]
    assert df.loc[df["stage"] == "total", "share_pct"].iloc[0] == 100.0
    assert df.loc[df["stage"] == "use_filter", "share_pct"].iloc[0] == 40.0


def test_flag_counts_sorted_by_count_then_name():
    s = pd.Series(["a;b", "a", "", "c;a"])
    assert ui_model.flag_counts(s) == {"a": 3, "b": 1, "c": 1}


def test_caveats_use_glossary_and_placeholder_for_unknown():
    counts = {"no_acq_date": 5, "mystery": 1}
    glossary = {"no_acq_date": "explained"}
    cav = {c.flag: c for c in ui_model.caveats(counts, glossary, total=50)}
    assert cav["no_acq_date"].text == "explained" and cav["no_acq_date"].count == 5
    assert "no description configured" in cav["mystery"].text
    assert cav["no_acq_date"].total == 50


# --- top-50 filtering -------------------------------------------------------


def _small_df():
    return pd.DataFrame({
        "grade": ["A", "B", "C"],
        "gis_acres": [10.0, 50.0, 150.0],
        "flags": ["no_acq_date", "no_acq_date;value_suspect", "imp_zero_fallback"],
        "owner_name": ["ALPHA LLC", "BETA TRUST", "GAMMA"],
        "prop_id": ["1", "2", "3"],
    })


def test_filter_top50_each_control():
    df = _small_df()
    assert list(ui_model.filter_top50(df, grades=["A"])["prop_id"]) == ["1"]
    assert list(ui_model.filter_top50(df, acres=(40, 200))["prop_id"]) == ["2", "3"]
    assert list(ui_model.filter_top50(df, flags_any=["value_suspect"])["prop_id"]) == ["2"]
    got = ui_model.filter_top50(df, query="beta", search_columns=["owner_name", "prop_id"])
    assert list(got["prop_id"]) == ["2"]  # case-insensitive


def test_table_view_reports_missing_columns():
    df = _small_df()
    view, missing = ui_model.table_view(df, ["grade", "nope", "gis_acres"])
    assert list(view.columns) == ["grade", "gis_acres"]
    assert missing == ["nope"]


# --- full dashboard ---------------------------------------------------------


def _write_outputs(tmp_path, fips="48257", with_manifest=False):
    rows = []
    presets = [
        ("A", "n/a", "n/a", "no_acq_date;value_suspect"),
        ("B", 30, 40, "no_acq_date;imp_zero_fallback"),
        ("C", 300, 400, "no_acq_date;imp_zero_fallback;no_mail_state"),
    ]
    for i, (grade, lo, hi, flags) in enumerate(presets, start=1):
        row = {c: "" for c in CSV_COLUMNS}
        row.update(rank=i, prop_id=str(i), grade=grade, gis_acres=10.0 * i,
                   mkt_value=1000 * i, offer_low=lo, offer_high=hi, flags=flags)
        rows.append(row)
    csv_p = tmp_path / f"out/{fips}/top50.csv"
    csv_p.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=CSV_COLUMNS).to_csv(csv_p, index=False)

    summary = {
        "county": "Kaufman County, TX", "tax_year": 2025,
        "funnel": [
            {"stage": "total", "remaining": 100, "removed": 0},
            {"stage": "use_filter", "remaining": 60, "removed": 40},
            {"stage": "acreage", "remaining": 30, "removed": 30},
            {"stage": "excl_flood", "remaining": 20, "removed": 10},
            {"stage": "excl_frontage", "remaining": 15, "removed": 5},
            {"stage": "excl_gov", "remaining": 3, "removed": 12},
        ],
        "scored": 3, "grades": {"A": 1, "B": 1, "C": 1}, "value_suspect": 1,
        "acs_growth_window": {"base": 2021, "current": 2024},
        "notes": ["a uniform-flag note", "a 3-year window note"],
    }
    (tmp_path / f"out/{fips}/run_summary.json").write_text(json.dumps(summary))
    if with_manifest:
        man_p = tmp_path / f"data/raw/{fips}/manifest.json"
        man_p.parent.mkdir(parents=True, exist_ok=True)
        man_p.write_text(json.dumps({"acquired_at": "2026-09-19T10:00:00",
                                     "sources": [{"name": "parcels", "status": "ok"}]}))


def _cfg_resolved(fips="48257"):
    return {
        "project": {"county_name": "Kaufman County, TX", "county_fips": fips},
        "output": {
            "csv": f"out/{fips}/top50.csv", "map": f"out/{fips}/map.html",
            "pdf": f"out/{fips}/parcel_01.pdf", "run_summary": f"out/{fips}/run_summary.json",
        },
        "interim": {"manifest": f"data/raw/{fips}/manifest.json"},
        "ui": {"flag_glossary": {"no_acq_date": "hold note", "value_suspect": "value note",
                                 "imp_zero_fallback": "imp note"}},
    }


def test_load_dashboard_none_without_results(tmp_path):
    assert ui_model.load_dashboard(_cfg_resolved(), tmp_path) is None


def test_load_dashboard_assembles_everything(tmp_path):
    _write_outputs(tmp_path)
    dash = ui_model.load_dashboard(_cfg_resolved(), tmp_path)
    assert dash is not None
    assert dash.county == "Kaufman County, TX" and dash.tax_year == 2025
    assert dash.grades == {"A": 1, "B": 1, "C": 1} and dash.scored == 3
    assert dash.acs_window == {"base": 2021, "current": 2024}
    assert len(dash.funnel) == 6 and dash.notes[0].startswith("a uniform")
    # offers are Int64 with the "n/a" row as NA (sorts numerically, renders blank)
    assert str(dash.top50["offer_low"].dtype) == "Int64"
    assert dash.top50["offer_low"].isna().sum() == 1
    assert dash.flag_counts == {"no_acq_date": 3, "imp_zero_fallback": 2,
                                "value_suspect": 1, "no_mail_state": 1}
    texts = {c.flag: c.text for c in dash.caveats}
    assert texts["no_acq_date"] == "hold note"
    assert "no description configured" in texts["no_mail_state"]  # not in glossary
    assert dash.acquired_at is None and dash.sources is None  # no manifest
    assert dash.staleness is None  # cfg has no staleness block


def test_load_dashboard_lifts_the_provisional_note_out_of_the_notes(tmp_path):
    _write_outputs(tmp_path)
    assert ui_model.load_dashboard(_cfg_resolved(), tmp_path).provisional is None
    path = tmp_path / "out/48257/run_summary.json"
    s = json.loads(path.read_text(encoding="utf-8"))
    s.update(provisional=True, notes=["Provisional results: ...", *s["notes"]])
    path.write_text(json.dumps(s), encoding="utf-8")
    dash = ui_model.load_dashboard(_cfg_resolved(), tmp_path)
    assert dash.provisional == "Provisional results: ..." and dash.notes[0].startswith("a uniform")


def test_load_dashboard_reads_manifest_when_present(tmp_path):
    _write_outputs(tmp_path, with_manifest=True)
    dash = ui_model.load_dashboard(_cfg_resolved(), tmp_path)
    assert dash.acquired_at == "2026-09-19T10:00:00"
    assert dash.sources == [{"name": "parcels", "status": "ok"}]


def test_load_dashboard_live_staleness(tmp_path):
    from datetime import date
    _write_outputs(tmp_path, with_manifest=True)
    cfg = _cfg_resolved()
    cfg["fetch"] = {"parcels": {"vintage": 2025, "url_template": "stratmap25_{fips}.zip"}}
    cfg["staleness"] = {"download_max_age_days": 180, "soils_date_formats": ["%Y-%m-%d"],
                        "sources": {"parcels": {"vintage_key": "fetch.parcels.vintage",
                                                "url_key": "fetch.parcels.url_template",
                                                "max_vintage_age_months": 18}}}
    dash = ui_model.load_dashboard(cfg, tmp_path, today=date(2026, 9, 23))
    assert dash.staleness["as_of"] == "2026-09-23"
    assert dash.staleness["counts"]["stale"] == 1  # parcels vintage 20mo > 18


# --- freshness banner / CAD links (P5-UI2) ---------------------------------


def test_clean_freshness_warnings_drops_cli_hints():
    block = {"warnings": [
        "parcels: vintage 2025 is 20 months old (limit 18) — update `fetch.parcels.vintage`, "
        "then `parcels fetch --county 48257 --force`",
        "canopy: config fetch.canopy.year missing",  # 'unknown' warning: no separator
        "parcels: data tax_year 2025 differs from configured vintage 2024 — update `fetch...`",
    ]}
    got = ui_model.clean_freshness_warnings(block)
    assert got == [
        "parcels: vintage 2025 is 20 months old (limit 18)",
        "canopy: config fetch.canopy.year missing",
        "parcels: data tax_year 2025 differs from configured vintage 2024",
    ]
    assert ui_model.clean_freshness_warnings(block, {"parcels": "County parcels"})[0] == (
        "County parcels: data from 2025 is 20 months old (limit 18)")
    assert ui_model.clean_freshness_warnings({"warnings": []}) == []
    assert ui_model.clean_freshness_warnings({}) == []
    assert not any("`" in w or "parcels fetch" in w for w in got)


def test_clean_freshness_warnings_matches_real_assess_format():
    # ties the helper to staleness.assess's actual "<human> — <hint>" separator
    block = staleness.assess(
        [staleness.SourceInput("parcels", date(2025, 1, 1), "2025", "config", None,
                               date(2026, 9, 1), "manifest", None)],
        {"download_max_age_days": 180, "sources": {"parcels": {"max_vintage_age_months": 18}}},
        date(2026, 9, 23), "48257")
    raw = block["warnings"]
    assert len(raw) == 1 and " — " in raw[0] and "parcels fetch" in raw[0]
    assert ui_model.clean_freshness_warnings(block) == [
        "parcels: vintage 2025 is 20 months old (limit 18)"]


_CAD_TEMPLATES = {"48257": "https://esearch.kaufman-cad.org/Property/View/{prop_id}"}
_CAD_FALLBACK = "https://www.google.com/search?q={county}+appraisal+district+property+{prop_id}"


def test_cad_url_template_then_fallback_and_display_regex():
    kauf = ui_model.cad_url("1000000002", "48257", "Kaufman County, TX", _CAD_TEMPLATES, _CAD_FALLBACK)
    assert kauf == "https://esearch.kaufman-cad.org/Property/View/1000000002#1000000002"
    assert re.search(ui_model.CAD_LINK_DISPLAY_TEXT, kauf).group(1) == "1000000002"

    # a county with no template uses the fallback, county URL-encoded
    ok = ui_model.cad_url("R12", "40109", "Oklahoma County, OK", _CAD_TEMPLATES, _CAD_FALLBACK)
    assert "Oklahoma+County%2C+OK" in ok and ok.endswith("property+R12#R12")

    # an id with a space and a '+' round-trips through the fragment like the frontend
    weird = ui_model.cad_url("AB 12+3", "48257", "", _CAD_TEMPLATES, _CAD_FALLBACK)
    grp = re.search(ui_model.CAD_LINK_DISPLAY_TEXT, weird).group(1)
    assert "AB%2012%2B3" in weird and grp == "AB%2012%2B3"
    assert unquote(grp) == "AB 12+3"

    for blank in (None, "", float("nan")):
        assert ui_model.cad_url(blank, "48257", "X", _CAD_TEMPLATES, _CAD_FALLBACK) is None
    assert ui_model.cad_url("9", "48257", "X", None, _CAD_FALLBACK).endswith("property+9#9")


def test_cad_url_pins_tax_year():
    tmpl = {"48257": "https://esearch.kaufman-cad.org/Property/View/{prop_id}?year={tax_year}"}
    url = ui_model.cad_url("1000000002", "48257", "K", tmpl, None, tax_year=2025)
    assert url == "https://esearch.kaufman-cad.org/Property/View/1000000002?year=2025#1000000002"
    assert re.search(ui_model.CAD_LINK_DISPLAY_TEXT, url).group(1) == "1000000002"
    # unknown tax_year -> empty query value (the CAD ignores it); URL + fragment stay valid
    assert ui_model.cad_url("1000000002", "48257", "K", tmpl, None, tax_year=None) == \
        "https://esearch.kaufman-cad.org/Property/View/1000000002?year=#1000000002"
    # a template WITHOUT {tax_year} ignores the arg (an extra .format kwarg is harmless)
    assert ui_model.cad_url("1000000002", "48257", "K", _CAD_TEMPLATES, None, tax_year=2025) == \
        "https://esearch.kaufman-cad.org/Property/View/1000000002#1000000002"


def test_cad_url_rejects_bad_templates():
    with pytest.raises(ValueError):
        ui_model.cad_url("9", "48257", "X", {"48257": "https://cad/View"}, None)  # no {prop_id}
    with pytest.raises(ValueError):
        ui_model.cad_url("9", "48257", "X", {"48257": "https://cad/View/{prop_id}#x"}, None)  # '#'
    with pytest.raises(ValueError):
        ui_model.cad_url("9", "48257", "X", {"48257": "https://cad/{fips}/{prop_id}"}, None)  # bad key
    with pytest.raises(ValueError):
        ui_model.cad_url("9", "99999", "X", None, None)  # no template AND no fallback


def test_with_cad_links_only_touches_prop_id():
    df = _small_df()
    out = ui_model.with_cad_links(df, "48257", "Kaufman County, TX", _CAD_TEMPLATES, _CAD_FALLBACK)
    pd.testing.assert_frame_equal(out.drop(columns="prop_id"), df.drop(columns="prop_id"))
    assert list(out["prop_id"]) == [
        "https://esearch.kaufman-cad.org/Property/View/1#1",
        "https://esearch.kaufman-cad.org/Property/View/2#2",
        "https://esearch.kaufman-cad.org/Property/View/3#3"]
    assert list(df["prop_id"]) == ["1", "2", "3"]  # input untouched
    no_pid = df.drop(columns="prop_id")
    pd.testing.assert_frame_equal(
        ui_model.with_cad_links(no_pid, "48257", "X", _CAD_TEMPLATES, _CAD_FALLBACK), no_pid)


def test_shipped_ui_config_links_glossary_and_columns():
    ui = load_config(find_config())["ui"]
    for k, v in ui["cad_url_templates"].items():
        assert isinstance(k, str) and k.isdigit() and len(k) == 5  # unquoted-int tripwire
        assert "{prop_id}" in v and "#" not in v
    assert "{prop_id}" in ui["cad_url_fallback"] and "{county}" in ui["cad_url_fallback"]
    assert "no_comps" in ui["flag_glossary"]
    # table/search columns are real CSV columns, no dups (don't pin the exact set — a tunable)
    for key in ("table_columns", "search_columns"):
        cols = ui[key]
        assert len(cols) == len(set(cols))
        assert set(cols) <= set(CSV_COLUMNS), f"{key} not a subset of CSV_COLUMNS"


def test_dashboard_shows_plain_words_for_every_column_source_and_flag():
    cfg = load_config(find_config())
    ui = cfg["ui"]
    assert set(ui["table_columns"]) | set(ui["freshness_columns"]) <= set(ui["column_labels"])
    assert set(cfg["source_labels"]) == {*cfg["raw"], "acs"}
    df = pd.DataFrame({"flags": ["no_comps;no_acq_date", "", None]})
    shown = ui_model.plain_flags(df, cfg)["flags"].tolist()
    assert shown == ["Value could not be compared with similar land; No purchase date", "", ""]
    assert df["flags"][0] == "no_comps;no_acq_date"  # the source table is not changed


def test_vacancy_warning_only_when_vacancy_is_inferred():
    msg = ui_model.vacancy_warning({"no_acq_date": 50, "imp_zero_fallback": 43}, 50)
    assert "43 of the top 50" in msg and "aerial photo" in msg
    assert ui_model.vacancy_warning({"no_acq_date": 50}, 50) is None


def test_county_label_never_changes_once_shown():
    """The picker went back to the default county when a run changed the chosen label."""
    shown = ui_model.keep_labels({}, {"40999": "Sample • data ready"})
    shown = ui_model.keep_labels(shown, {"40999": "Sample ✓ results", "48257": "Kaufman"})
    assert shown == {"40999": "Sample • data ready", "48257": "Kaufman"}
