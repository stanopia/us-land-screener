"""Offline tests for pipeline.py: the pure stage plan, the reuse cascade, the D20
downstream invalidation, and that the reporter's `detail` strings still match the
CLI lines. Stage functions are faked (they touch the interim files they own), so
no real data or network is needed — the conftest socket block stays satisfied.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from parcels import pipeline

# --- plan_stages (pure) -----------------------------------------------------


@pytest.mark.parametrize(
    "present,reuse,expected",
    [
        # everything cached + reuse -> reuse all
        ({"filtered": True, "funnel": True, "enriched": True, "scored": True}, True,
         {"filter": "reuse", "enrich": "reuse", "score": "reuse"}),
        # only scored missing -> reuse, reuse, compute
        ({"filtered": True, "funnel": True, "enriched": True, "scored": False}, True,
         {"filter": "reuse", "enrich": "reuse", "score": "compute"}),
        # enriched missing (scored present) -> enrich AND score recompute
        ({"filtered": True, "funnel": True, "enriched": False, "scored": True}, True,
         {"filter": "reuse", "enrich": "compute", "score": "compute"}),
        # funnel missing -> everything recomputes
        ({"filtered": True, "funnel": False, "enriched": True, "scored": True}, True,
         {"filter": "compute", "enrich": "compute", "score": "compute"}),
        # fresh (reuse False) -> everything recomputes regardless of presence
        ({"filtered": True, "funnel": True, "enriched": True, "scored": True}, False,
         {"filter": "compute", "enrich": "compute", "score": "compute"}),
    ],
)
def test_plan_stages(present, reuse, expected):
    assert pipeline.plan_stages(present, reuse) == expected


# --- fakes + fixtures -------------------------------------------------------


@pytest.fixture
def cfg():
    return {
        "run": {"reuse_interim": True},
        "raw": {"parcels": {"dir": "raw/parcels"}},
        "interim": {
            "filtered": "interim/filtered.parquet",
            "funnel": "interim/funnel.json",
            "enriched": "interim/enriched.parquet",
            "enrich_meta": "interim/enrich_meta.json",
            "scored": "interim/scored.parquet",
        },
        "map": {"max_bytes": 30 * 1024 * 1024},
    }


def _touch(root, cfg, key):
    p = pipeline.io.resolve_path(root, cfg["interim"][key])
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x")


def _install(monkeypatch, calls):
    def fake_filter(c, r):
        calls.append("filter")
        _touch(r, c, "filtered")
        _touch(r, c, "funnel")
        return ("funnel", {"survivors": 1}, 0.1)

    def fake_enrich(c, r):
        calls.append("enrich")
        # D20: scored must be invalidated before enrich recomputes
        assert not pipeline.io.resolve_path(r, c["interim"]["scored"]).exists()
        _touch(r, c, "enriched")
        _touch(r, c, "enrich_meta")
        return ({"n": 1}, 0.1)

    def fake_score(c, r):
        calls.append("score")
        _touch(r, c, "scored")
        return ({"n": 1, "grades": {"A": 1, "B": 0, "C": 0}, "value_suspect": 0}, 0.1)

    def fake_fetch(c, r, fips, force=False, only=None):
        calls.append(("fetch", fips, force, only))
        d = pipeline.io.resolve_path(r, c["raw"]["parcels"]["dir"])
        d.mkdir(parents=True, exist_ok=True)
        (d / "parcels.shp").write_text("x")
        return {"county_name": "Test County, TX", "ok": 7, "total": 7,
                "sources": [], "raw_dir": str(d)}

    def fake_csv(c, r):
        calls.append("csv")
        return (Path("/out/top50.csv"), 50)

    def fake_map(c, r):
        calls.append("map")
        return (Path("/out/map.html"), 5_000_000, 10)

    def fake_pdf(c, r):
        calls.append("pdf")
        return (Path("/out/parcel_01.pdf"),
                {"prop_id": "1000000001", "mkt_value": 1000000.0, "offer_low": 300000, "offer_high": 400000})

    def fake_summary(c, r):
        calls.append("summary")
        return (Path("/out/run_summary.json"), {"county": "Test"})

    monkeypatch.setattr(pipeline.filters, "run_filter", fake_filter)
    monkeypatch.setattr(pipeline.enrich_mod, "run_enrich", fake_enrich)
    monkeypatch.setattr(pipeline.scoring, "run_score", fake_score)
    monkeypatch.setattr(pipeline.fetch_mod, "run_fetch", fake_fetch)
    monkeypatch.setattr(pipeline.export_csv, "run_export_csv", fake_csv)
    monkeypatch.setattr(pipeline.export_map, "run_export_map", fake_map)
    monkeypatch.setattr(pipeline.export_pdf, "run_export_pdf", fake_pdf)
    monkeypatch.setattr(pipeline.summary, "run_summary", fake_summary)
    monkeypatch.setattr(pipeline.summary, "format_summary", lambda s: "SUMMARY-TEXT")


def _seq(events):
    return [(e.stage, e.status) for e in events]


# --- run_pipeline behaviour -------------------------------------------------


def test_cold_start_fetches_then_computes_all(monkeypatch, tmp_path, cfg):
    calls, events = [], []
    _install(monkeypatch, calls)
    res = pipeline.run_pipeline(cfg, tmp_path, "48257", report=events.append)

    assert ("fetch", "48257", False, None) in calls  # cold start = full fetch (only=None)
    assert [c for c in calls if c in ("filter", "enrich", "score")] == ["filter", "enrich", "score"]
    assert res["stages"] == {"filter": "computed", "enrich": "computed", "score": "computed"}
    assert res["fetch"]["ok"] == 7
    assert _seq(events) == [
        ("fetch", "start"), ("fetch", "done"),
        ("filter", "start"), ("filter", "done"),
        ("enrich", "start"), ("enrich", "done"),
        ("score", "start"), ("score", "done"),
        ("csv", "start"), ("csv", "done"),
        ("map", "start"), ("map", "done"),
        ("pdf", "start"), ("pdf", "done"),
        ("summary", "start"), ("summary", "done"),
    ]
    # fetch start carries the exact CLI line; fetch done prints nothing
    fetch_start = next(e for e in events if e.stage == "fetch" and e.status == "start")
    assert fetch_start.detail == "no raw data for 48257; fetching first..."
    assert next(e for e in events if e.stage == "fetch" and e.status == "done").detail == ""


def test_all_present_reuses_and_skips_fetch(monkeypatch, tmp_path, cfg):
    calls, events = [], []
    _install(monkeypatch, calls)
    # raw present + every interim present
    d = pipeline.io.resolve_path(tmp_path, cfg["raw"]["parcels"]["dir"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "parcels.shp").write_text("x")
    for k in ("filtered", "funnel", "enriched", "scored"):
        _touch(tmp_path, cfg, k)

    res = pipeline.run_pipeline(cfg, tmp_path, "48257", report=events.append)

    assert calls == ["csv", "map", "pdf", "summary"]  # no fetch/filter/enrich/score
    assert res["stages"] == {"filter": "reused", "enrich": "reused", "score": "reused"}
    reused = {e.stage: e.detail for e in events if e.status == "reused"}
    assert reused == {"filter": "filter: reused interim",
                      "enrich": "enrich: reused interim",
                      "score": "score: reused interim"}


def test_scored_missing_only_recomputes_score(monkeypatch, tmp_path, cfg):
    calls, events = [], []
    _install(monkeypatch, calls)
    d = pipeline.io.resolve_path(tmp_path, cfg["raw"]["parcels"]["dir"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "parcels.shp").write_text("x")
    for k in ("filtered", "funnel", "enriched"):  # scored absent
        _touch(tmp_path, cfg, k)

    res = pipeline.run_pipeline(cfg, tmp_path, "48257", report=events.append)
    assert res["stages"] == {"filter": "reused", "enrich": "reused", "score": "computed"}
    assert "score" in calls and "filter" not in calls and "enrich" not in calls


def test_enriched_missing_invalidates_scored_before_enrich(monkeypatch, tmp_path, cfg):
    # scored present but enriched missing: enrich must recompute, and D20 must
    # delete scored before enrich runs (the fake asserts this) — else a stale
    # scored built on old enrichment would survive.
    calls, events = [], []
    _install(monkeypatch, calls)
    d = pipeline.io.resolve_path(tmp_path, cfg["raw"]["parcels"]["dir"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "parcels.shp").write_text("x")
    for k in ("filtered", "funnel", "scored"):  # enriched absent, scored present
        _touch(tmp_path, cfg, k)

    res = pipeline.run_pipeline(cfg, tmp_path, "48257", report=events.append)
    assert res["stages"] == {"filter": "reused", "enrich": "computed", "score": "computed"}
    assert calls == ["enrich", "score", "csv", "map", "pdf", "summary"]


def test_stale_filtered_recomputes_from_filter(monkeypatch, tmp_path, cfg):
    # D30: a pre-P4-M1 filtered.parquet lacks the mailing columns -> filtered_current
    # is False -> filter recomputes, cascading to enrich + score.
    import pandas as pd
    calls, events = [], []
    _install(monkeypatch, calls)
    cfg = {**cfg, "interim": {**cfg["interim"], "filtered_required_columns": ["mail_addr"]}}
    d = pipeline.io.resolve_path(tmp_path, cfg["raw"]["parcels"]["dir"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "parcels.shp").write_text("x")
    # a REAL parquet WITHOUT mail_addr at the filtered path; the rest present
    fp = pipeline.io.resolve_path(tmp_path, cfg["interim"]["filtered"])
    fp.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"prop_id": [1]}).to_parquet(fp)
    for k in ("funnel", "enriched", "scored"):
        _touch(tmp_path, cfg, k)

    res = pipeline.run_pipeline(cfg, tmp_path, "48257", report=events.append)
    assert res["stages"] == {"filter": "computed", "enrich": "computed", "score": "computed"}
    assert calls[:3] == ["filter", "enrich", "score"]


def test_fresh_recomputes_all_without_fetch(monkeypatch, tmp_path, cfg):
    calls, events = [], []
    _install(monkeypatch, calls)
    d = pipeline.io.resolve_path(tmp_path, cfg["raw"]["parcels"]["dir"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "parcels.shp").write_text("x")
    for k in ("filtered", "funnel", "enriched", "scored"):
        _touch(tmp_path, cfg, k)

    res = pipeline.run_pipeline(cfg, tmp_path, "48257", fresh=True, report=events.append)
    assert res["stages"] == {"filter": "computed", "enrich": "computed", "score": "computed"}
    assert not any(isinstance(c, tuple) and c[0] == "fetch" for c in calls)  # raw present


def test_export_all_details_match_cli(monkeypatch, tmp_path, cfg):
    calls, events = [], []
    _install(monkeypatch, calls)
    out = pipeline.export_all(cfg, tmp_path, report=events.append)

    done = {e.stage: e.detail for e in events if e.status == "done"}
    assert done["csv"] == "wrote /out/top50.csv (50 rows)"
    assert done["map"] == "wrote /out/map.html (4.8 MB, simplify 10 m, limit 30 MB)"
    assert "OVER LIMIT" not in done["map"]
    assert done["pdf"] == ("wrote /out/parcel_01.pdf | parcel 1000000001 mkt_value=1000000 "
                           "offer_low=300000 offer_high=400000")
    assert done["summary"] == "SUMMARY-TEXT\nwrote /out/run_summary.json"
    assert out["csv"] == (Path("/out/top50.csv"), 50)


def test_export_all_flags_over_limit(monkeypatch, tmp_path, cfg):
    calls, events = [], []
    _install(monkeypatch, calls)
    cfg["map"]["max_bytes"] = 1  # any real map exceeds this
    pipeline.export_all(cfg, tmp_path, report=events.append)
    map_done = next(e for e in events if e.stage == "map" and e.status == "done")
    assert map_done.detail.endswith("OVER LIMIT")


def test_run_tops_up_missing_env_source(monkeypatch, tmp_path, cfg):
    # parcels + all interim present, but a configured env source dir is absent:
    # run_pipeline should top up just that source (only=[...]), not a full fetch.
    calls, events = [], []
    _install(monkeypatch, calls)
    cfg["raw"]["wetlands"] = {"dir": "raw/wetlands"}  # configured, absent on disk
    d = pipeline.io.resolve_path(tmp_path, cfg["raw"]["parcels"]["dir"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "parcels.shp").write_text("x")
    for k in ("filtered", "funnel", "enriched", "scored"):
        _touch(tmp_path, cfg, k)

    pipeline.run_pipeline(cfg, tmp_path, "48257", report=events.append)

    fetch_calls = [c for c in calls if c[0] == "fetch"]
    assert fetch_calls == [("fetch", "48257", False, ["wetlands"])]
    start = next(e for e in events if e.stage == "fetch" and e.status == "start")
    assert "missing raw sources" in start.detail and "wetlands" in start.detail
