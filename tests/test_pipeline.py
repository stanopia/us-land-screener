"""Offline tests for pipeline.py: the pure stage plan, the reuse cascade, the D20
downstream invalidation, and that the reporter's `detail` strings still match the
CLI lines. Stage functions are faked (they touch the interim files they own), so
no real data or network is needed — the conftest socket block stays satisfied.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import requests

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

    def fake_fetch(c, r, fips, force=False, only=None, progress=None):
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


def test_old_scores_do_not_survive_a_run_that_stops_partway(monkeypatch, tmp_path, cfg):
    """If a fresh run fails after filtering, the next run must not reuse the old scores."""
    _install(monkeypatch, [])
    d = pipeline.io.resolve_path(tmp_path, cfg["raw"]["parcels"]["dir"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "parcels.shp").write_text("x")
    for k in ("filtered", "funnel", "enriched", "enrich_meta", "scored"):
        _touch(tmp_path, cfg, k)

    def stops(c, r):
        left = {k for k in ("enriched", "enrich_meta", "scored")
                if pipeline.io.resolve_path(r, c["interim"][k]).exists()}
        assert not left, f"old files still there when filtering began: {left}"
        raise RuntimeError("stopped")
    monkeypatch.setattr(pipeline.filters, "run_filter", stops)
    with pytest.raises(RuntimeError, match="stopped"):
        pipeline.run_pipeline(cfg, tmp_path, "48257", fresh=True)


def test_stale_filtered_recomputes_from_filter(monkeypatch, tmp_path, cfg):
    # D30: an older filtered.parquet lacks the mailing columns -> filtered_current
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


def test_refetch_forces_fetch_and_full_recompute(monkeypatch, tmp_path, cfg):
    # --refetch force-downloads all raw and recomputes everything, even with
    # every interim present (which would otherwise be reused), and skips the top-up path.
    calls, events = [], []
    _install(monkeypatch, calls)
    ms_calls: list = []
    monkeypatch.setattr(pipeline.fetch_mod, "missing_sources",
                        lambda c, r: ms_calls.append(1) or [])
    d = pipeline.io.resolve_path(tmp_path, cfg["raw"]["parcels"]["dir"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "parcels.shp").write_text("x")
    for k in ("filtered", "funnel", "enriched", "scored"):
        _touch(tmp_path, cfg, k)

    res = pipeline.run_pipeline(cfg, tmp_path, "48257", refetch=True, report=events.append)
    assert calls[0] == ("fetch", "48257", True, None)   # forced full refetch (force=True, only=None)
    assert res["stages"] == {"filter": "computed", "enrich": "computed", "score": "computed"}
    assert ms_calls == []   # the missing-sources top-up path was skipped


def test_cli_run_refetch_baseline_guard(monkeypatch, tmp_path):
    from typer.testing import CliRunner

    from parcels import cli
    called: list = []
    guard_cfg = {"run": {"baseline_fips": "48257"}}
    monkeypatch.setattr(cli.pipeline, "run_pipeline",
                        lambda *a, **k: called.append((a, k)))

    def load(fips):
        return lambda county=None: (guard_cfg, tmp_path, fips)

    # baseline county + --refetch, no opt-in -> refused, run_pipeline never called
    monkeypatch.setattr(cli, "_load", load("48257"))
    r = CliRunner().invoke(cli.app, ["run", "--refetch", "--county", "48257"])
    assert r.exit_code == 2 and "baseline" in r.output and not called

    # with --allow-rebaseline it proceeds
    r = CliRunner().invoke(cli.app, ["run", "--refetch", "--county", "48257", "--allow-rebaseline"])
    assert r.exit_code == 0 and len(called) == 1

    # a non-baseline county is never guarded
    called.clear()
    monkeypatch.setattr(cli, "_load", load("48467"))
    r = CliRunner().invoke(cli.app, ["run", "--refetch", "--county", "48467"])
    assert r.exit_code == 0 and len(called) == 1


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
    assert done["csv"] == f"wrote {Path('/out/top50.csv')} (50 rows)"
    assert done["map"] == f"wrote {Path('/out/map.html')} (4.8 MB, simplify 10 m, limit 30 MB)"
    assert "OVER LIMIT" not in done["map"]
    assert done["pdf"] == (f"wrote {Path('/out/parcel_01.pdf')} | parcel 1000000001 mkt_value=1000000 "
                           "offer_low=300000 offer_high=400000")
    assert done["summary"] == f"SUMMARY-TEXT\nwrote {Path('/out/run_summary.json')}"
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


# --- failed downloads -------------------------------------------------------


def _error(kind, url="https://example.gov/layer?x=1", status=None):
    req = requests.Request("GET", url).prepare()
    resp = None
    if status:
        resp = requests.Response()
        resp.status_code, resp.request, resp.url = status, req, url
    return kind("raw (Caused by ...) internals", request=req, response=resp)


@pytest.mark.parametrize("err, text", [
    (_error(requests.HTTPError, status=503), "example.gov answered with error 503"),
    (_error(requests.ConnectTimeout), "example.gov took too long to answer"),
    (_error(requests.exceptions.ProxyError), "a proxy or firewall blocked the connection to example.gov"),
    (_error(requests.ConnectionError), "could not connect to example.gov"),
    (requests.ConnectionError("x"), "could not connect to the download site"),
    (_error(requests.exceptions.ChunkedEncodingError), "the download from example.gov failed (ChunkedEncodingError)"),
    (ValueError("its own message"), "its own message"),
])
def test_plain_error(err, text):
    assert pipeline.fetch_mod.plain_error(err) == text


def _failing_fetch(name, detail="example.gov answered with error 503"):
    def fake(c, r, fips, force=False, only=None, progress=None):
        return {"county_name": "Test County, TX", "ok": 0, "total": 1, "raw_dir": "",
                "sources": [{"name": name, "status": "FAILED", "detail": detail}]}
    return fake


def test_failed_required_download_stops_with_a_plain_message(monkeypatch, tmp_path, cfg):
    from typer.testing import CliRunner

    from parcels import cli
    calls = []
    _install(monkeypatch, calls)
    cfg["source_labels"] = {"parcels": "County parcels"}
    monkeypatch.setattr(pipeline.fetch_mod, "run_fetch", _failing_fetch("parcels"))
    monkeypatch.setattr(cli, "_load", lambda county=None: (cfg, tmp_path, "48467"))
    r = CliRunner().invoke(cli.app, ["run"])
    assert r.exit_code == 1 and isinstance(r.exception, SystemExit)  # a message, not a traceback
    assert "Could not get all the data for Test County, TX, so nothing was scored." in r.output
    assert "County parcels (parcels): example.gov answered with error 503" in r.output
    assert "run the same command again" in r.output
    assert calls == []


def test_failed_optional_or_refreshed_download_warns_and_continues(monkeypatch, tmp_path, cfg):
    cfg["raw"]["wetlands"] = {"dir": "raw/wetlands", "optional": True}
    d = pipeline.io.resolve_path(tmp_path, cfg["raw"]["parcels"]["dir"])
    d.mkdir(parents=True)
    (d / "parcels.shp").write_text("x")
    check = pipeline.fetch_mod.check_fetched
    fail = {n: _failing_fetch(n)(cfg, tmp_path, "48467") for n in ("wetlands", "parcels")}
    assert "half points" in check(cfg, tmp_path, "48467", fail["wetlands"])[0]
    assert "already on this computer" in check(cfg, tmp_path, "48467", fail["parcels"])[0]

    events = []
    _install(monkeypatch, [])
    monkeypatch.setattr(pipeline.fetch_mod, "run_fetch", _failing_fetch("wetlands"))
    res = pipeline.run_pipeline(cfg, tmp_path, "48467", report=events.append)
    assert res["stages"]["score"] == "computed"
    done = next(e for e in events if e.stage == "fetch" and e.status == "done")
    assert done.detail.startswith("warning: wetlands was not downloaded")


def test_network_failure_in_a_later_step_is_a_plain_message(monkeypatch, tmp_path, cfg):
    from typer.testing import CliRunner

    from parcels import cli

    def boom(*a, **k):
        raise _error(requests.ConnectionError)

    monkeypatch.setattr(cli.pipeline, "run_pipeline", boom)
    monkeypatch.setattr(cli, "_load", lambda county=None: (cfg, tmp_path, "48467"))
    r = CliRunner().invoke(cli.app, ["run"])
    assert r.exit_code == 1 and isinstance(r.exception, SystemExit)
    assert "Download failed: could not connect to example.gov" in r.output
