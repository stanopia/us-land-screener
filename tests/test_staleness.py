"""Offline tests for the data-staleness assessment (P4-M2).

`assess` is pure and tested against a fixed `today`; `collect` is tested on a
tmp_path with synthetic manifest / survey / enrich_meta files. A shipped-config
test guarantees the real policy covers every source. No network (socket blocked).
"""

from __future__ import annotations

import json
import os
from datetime import date

from parcels import staleness
from parcels.config import find_config, load_config

TODAY = date(2026, 9, 23)


def _si(source, vintage=None, vlabel="n/a", vbasis="n/a", verr=None,
        acquired=None, abasis="unknown", aerr=None):
    return staleness.SourceInput(source, vintage, vlabel, vbasis, verr, acquired, abasis, aerr)


def _policy(**sources):
    return {"download_max_age_days": 180, "sources": sources}


# --- pure helpers -----------------------------------------------------------


def test_months_between():
    assert staleness.months_between(date(2025, 1, 1), TODAY) == 20
    assert staleness.months_between(date(2025, 9, 4), TODAY) == 12
    assert staleness.months_between(date(2025, 9, 24), TODAY) == 11   # day before anniversary
    assert staleness.months_between(TODAY, date(2025, 1, 1)) < 0      # reversed -> negative


def test_parse_date_multi_format():
    fmts = ["%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y", "%Y-%m-%d"]
    assert staleness.parse_date("9/5/2025 12:00:07 PM", fmts) == date(2025, 9, 5)
    assert staleness.parse_date("2025-09-04", fmts) == date(2025, 9, 4)
    assert staleness.parse_date("soon", fmts) is None
    assert staleness.parse_date(None, fmts) is None


def test_config_get_dotted():
    cfg = {"fetch": {"parcels": {"vintage": 2025}}}
    assert staleness.config_get(cfg, "fetch.parcels.vintage") == (2025, None)
    val, err = staleness.config_get(cfg, "fetch.parcels.missing")
    assert val is None and "missing" in err


# --- assess (pure) ----------------------------------------------------------


def test_assess_vintage_stale_download_fresh():
    inp = _si("parcels", date(2025, 1, 1), "2025", "config", acquired=date(2026, 9, 1))
    block = staleness.assess([inp], _policy(parcels={"max_vintage_age_months": 18}),
                             TODAY, "48257")
    row = block["sources"][0]
    assert row["status"] == "stale" and row["vintage_status"] == "stale"
    assert row["download_status"] == "fresh" and row["vintage_age_months"] == 20
    assert "vintage 2025 is 20 months old" in block["warnings"][0]


def test_assess_download_stale_vintage_fresh():
    inp = _si("tiger_places", date(2024, 1, 1), "2024", "config", acquired=date(2025, 1, 1))
    block = staleness.assess([inp], _policy(tiger_places={"max_vintage_age_months": 36}),
                             TODAY, "48257")
    row = block["sources"][0]
    assert row["vintage_status"] == "fresh" and row["download_status"] == "stale"
    assert row["status"] == "stale" and "downloaded" in block["warnings"][0]


def test_assess_unknown_and_future_and_na():
    inps = [
        _si("canopy", None, "unknown", "config", verr="bad"),          # vintage unknown
        _si("parcels", date(2027, 1, 1), "2027", "config", acquired=TODAY),  # future -> unknown
        _si("dem", acquired=date(2020, 1, 1)),                          # download null -> n/a
    ]
    policy = _policy(canopy={"max_vintage_age_months": 48},
                     parcels={"max_vintage_age_months": 18},
                     dem={"download_max_age_days": None})
    block = staleness.assess(inps, policy, TODAY, "48257")
    by = {r["source"]: r for r in block["sources"]}
    assert by["canopy"]["status"] == "unknown"
    assert by["parcels"]["vintage_status"] == "unknown"       # future vintage
    assert by["dem"]["status"] == "n/a"                        # both checks off
    assert not any("dem" in w for w in block["warnings"])      # n/a never warns


def test_assess_counts_and_warning_order_match_source_order():
    inps = [_si("parcels", date(2025, 1, 1), "2025", acquired=TODAY),
            _si("canopy", date(2021, 1, 1), "2021", acquired=TODAY)]
    policy = _policy(parcels={"max_vintage_age_months": 18},
                     canopy={"max_vintage_age_months": 48})
    block = staleness.assess(inps, policy, TODAY, "48257")
    assert block["counts"]["stale"] == 2
    assert block["warnings"][0].startswith("parcels") and block["warnings"][1].startswith("canopy")
    # deterministic
    assert staleness.assess(inps, policy, TODAY, "48257") == block


def test_assess_tax_year_mismatch_adds_one_warning():
    inp = _si("parcels", date(2025, 1, 1), "2025", "config", acquired=TODAY)
    block = staleness.assess([inp], _policy(parcels={"max_vintage_age_months": 60}),
                             TODAY, "48257", tax_year=2024)
    assert block["sources"][0].get("tax_year_mismatch") is True
    assert any("tax_year 2024 differs" in w for w in block["warnings"])


def test_refetch_and_vintage_hints():
    assert "--only" not in staleness.refetch_hint("parcels", "48257")
    assert "acs.vintage_current" in staleness.refetch_hint("acs", "48257")
    assert "--force --only wetlands" in staleness.refetch_hint("wetlands", "48257")
    assert "fetch.canopy.coverage_id" in staleness._vintage_fix("canopy", "48257")


# --- collect (I/O on tmp_path) ---------------------------------------------


def _collect_cfg(tmp_path):
    return {
        "project": {"county_fips": "48257"},
        "interim": {"manifest": "manifest.json", "enrich_meta": "enrich_meta.json"},
        "enrich": {"soils": {"survey_json": "survey.json"}},
        "fetch": {"parcels": {"vintage": 2025,
                              "url_template": "…stratmap25-landparcels_{fips}_lp.zip"}},
        "raw": {"parcels": {"dir": "raw/parcels"}, "soils": {"dir": "raw/soils"}},
        "staleness": {
            "download_max_age_days": 180,
            "soils_date_formats": ["%m/%d/%Y %I:%M:%S %p", "%Y-%m-%d"],
            "sources": {
                "parcels": {"vintage_key": "fetch.parcels.vintage",
                            "url_key": "fetch.parcels.url_template", "max_vintage_age_months": 18},
                "soils": {"vintage_from": "survey_json", "max_vintage_age_months": 18},
            },
        },
    }


def test_collect_manifest_stamp_beats_mtime(tmp_path):
    cfg = _collect_cfg(tmp_path)
    (tmp_path / "manifest.json").write_text(json.dumps({"sources": [
        {"name": "parcels", "status": "ok", "acquired_at": "2026-06-01T09:00:00"}]}))
    (tmp_path / "survey.json").write_text(json.dumps([{"areasymbol": "TX", "areaname": "X",
                                                       "saverest": "2025-09-04"}]))
    got = {si.source: si for si in staleness.collect(cfg, tmp_path)}
    assert got["parcels"].acquired == date(2026, 6, 1)
    assert got["parcels"].acquired_basis == "manifest acquired_at"


def test_collect_mtime_fallback_labelled_approximate(tmp_path):
    cfg = _collect_cfg(tmp_path)
    (tmp_path / "manifest.json").write_text(json.dumps({"sources": []}))  # no parcels entry
    d = tmp_path / "raw/parcels"
    d.mkdir(parents=True)
    f = d / "p.gdb"
    f.write_text("x")
    os.utime(f, (1_700_000_000, 1_700_000_000))  # 2023-11-14
    got = {si.source: si for si in staleness.collect(cfg, tmp_path)}
    assert got["parcels"].acquired == date(2023, 11, 14)
    assert "approximate" in got["parcels"].acquired_basis


def test_collect_soils_oldest_saverest_and_bad(tmp_path):
    cfg = _collect_cfg(tmp_path)
    (tmp_path / "manifest.json").write_text(json.dumps({"sources": []}))
    (tmp_path / "survey.json").write_text(json.dumps([
        {"areasymbol": "TX612", "areaname": "Kaufman", "saverest": "9/5/2025 12:00:07 PM"},
        {"areasymbol": "TX139", "areaname": "Ellis", "saverest": "9/4/2025 12:00:00 PM"}]))
    got = {si.source: si for si in staleness.collect(cfg, tmp_path)}
    assert got["soils"].vintage == date(2025, 9, 4)          # oldest of the two
    assert "TX139" in got["soils"].vintage_label

    # a bad saverest -> unknown with the raw string surfaced
    (tmp_path / "survey.json").write_text(json.dumps([{"areasymbol": "TX", "saverest": "soon"}]))
    got = {si.source: si for si in staleness.collect(cfg, tmp_path)}
    assert got["soils"].vintage is None and "soon" in got["soils"].vintage_error


def test_collect_url_key_mismatch_is_unknown(tmp_path):
    cfg = _collect_cfg(tmp_path)
    cfg["fetch"]["parcels"]["vintage"] = 2026          # url_template still says stratmap25
    (tmp_path / "manifest.json").write_text(json.dumps({"sources": []}))
    (tmp_path / "survey.json").write_text(json.dumps([{"saverest": "2025-09-04"}]))
    got = {si.source: si for si in staleness.collect(cfg, tmp_path)}
    assert got["parcels"].vintage is None and "not reflected" in got["parcels"].vintage_error


def test_report_none_without_block(tmp_path):
    assert staleness.report({"project": {}}, tmp_path) is None


def test_report_never_raises_on_malformed_config(tmp_path):
    # a staleness block missing `sources`, or a cfg missing interim.manifest, must not
    # raise (it runs in the PDF/run path) — the feature just degrades to None (D31).
    assert staleness.report({"staleness": {"download_max_age_days": 180}}, tmp_path) is None
    assert staleness.report({"staleness": {"sources": None}}, tmp_path) is None
    assert staleness.report(
        {"staleness": {"sources": {"parcels": {}}}, "project": {}}, tmp_path) is None  # no interim.manifest


# --- shipped config ---------------------------------------------------------


def test_shipped_policy_covers_every_source():
    cfg = load_config(find_config())
    specs = cfg["staleness"]["sources"]
    assert set(specs) >= set(cfg["raw"]) | {"acs"}
    for name, spec in specs.items():
        spec = spec or {}
        mv = spec.get("max_vintage_age_months")
        assert mv is None or isinstance(mv, int), name
        if "vintage_key" in spec:
            val, err = staleness.config_get(cfg, spec["vintage_key"])
            assert err is None and isinstance(val, int), name


# --- CLI --------------------------------------------------------------------


def test_cli_freshness_stale_exits_1(monkeypatch, tmp_path):
    from typer.testing import CliRunner

    from parcels import cli
    cfg = _collect_cfg(tmp_path)
    cfg["project"]["county_name"] = "Test County"
    cfg["output"] = {"run_summary": "run_summary.json"}
    (tmp_path / "manifest.json").write_text(json.dumps({"sources": []}))
    (tmp_path / "survey.json").write_text(json.dumps([{"saverest": "2025-09-04"}]))
    monkeypatch.setattr(cli, "_load", lambda county=None: (cfg, tmp_path, "48257"))
    r = CliRunner().invoke(cli.app, ["freshness", "--as-of", "2026-09-23"])
    assert r.exit_code == 1
    assert "STALE" in r.output


def test_cli_freshness_bad_as_of_exits_2(monkeypatch, tmp_path):
    from typer.testing import CliRunner

    from parcels import cli
    monkeypatch.setattr(cli, "_load", lambda county=None: (_collect_cfg(tmp_path), tmp_path, "48257"))
    r = CliRunner().invoke(cli.app, ["freshness", "--as-of", "nope"])
    assert r.exit_code == 2
