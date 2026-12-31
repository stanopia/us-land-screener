"""M5 offline tests: the top-50 CSV builder (criterion 9) and the run summary
reconcile (criterion 4). No I/O to the real dataset; small synthetic inputs.
"""

from __future__ import annotations

import json

import geopandas as gpd
import pandas as pd
from shapely.geometry import box

from parcels import export_csv, io, summary


def _scored_gdf() -> gpd.GeoDataFrame:
    # three ranked parcels; row 3 is value_suspect (null offers)
    rows = [
        # rank, sub-scores summing to score, offers, suspect
        (1, 20, 20, 20, 20, 10, 0, 90.0, "A", 45000, 60000),
        (2, 20, 20, 20, 10, 10, 0, 80.0, "A", 30000, 40000),
        (3, 20, 20, 20, 0, 10, 0, 70.0, "A", None, None),  # suspect -> n/a
    ]
    recs = []
    for i, (rank, sf, sr, sc, sg, ss, so, score, grade, lo, hi) in enumerate(rows):
        recs.append(
            {
                "rank": rank, "prop_id": f"{100 + i}", "geo_id": f"G{i}",
                "owner_name": "SMITH FAMILY TRUST", "mail_city": "DALLAS",
                "mail_state": "CA", "situs": f"{i} RANCH RD",
                "gis_acres": 40.0 + i, "stat_land_use": "D1", "mkt_value": 150000.0,
                "value_per_acre": 3750.0, "date_acq": 20250101, "hold_years": 0,
                "tax_year": 2025,
                "pct_floodplain": 1.0, "mean_slope_pct": 1.5,
                "dist_major_road_mi": 0.5, "nearest_major_road": "US0175",
                "dist_city_mi": 2.0, "nearest_city": "TERRELL", "inside_city": False,
                "tract_geoid": "48257050100", "tract_growth_pct": 12.3,
                "polsby_popper": 0.55, "s_flat": sf, "s_road": sr, "s_city": sc,
                "s_growth": sg, "s_shape": ss, "s_owner": so,
                "pct_wetland": 0.0, "pct_canopy": 5.0, "soil_septic_rating": 1.0,
                "soil_dwelling_rating": 1.0, "soil_rating": 1.0,
                "comp_n": 5, "comp_median_vpa": 3750.0, "value_ratio": 1.0,
                "s_wetlands": 0.0, "s_soils": 0.0, "s_canopy": 0.0, "s_value": 0.0, "score": score,
                "grade": grade, "value_suspect": lo is None,
                "offer_low": lo, "offer_high": hi, "flags": "no_acq_date",
            }
        )
    df = pd.DataFrame(recs)
    df["offer_low"] = df["offer_low"].astype("Int64")
    df["offer_high"] = df["offer_high"].astype("Int64")
    geom = [box(700000 + 500 * i, 2100000, 700400 + 500 * i, 2100400) for i in range(len(df))]
    return gpd.GeoDataFrame(df, geometry=geom, crs=32138)


def test_build_top50_shape_offers_and_maps(scoring_cfg):
    out = export_csv.build_top50(_scored_gdf(), scoring_cfg)
    # exact columns, in order
    assert list(out.columns) == export_csv.CSV_COLUMNS
    # rank 1..n, score non-increasing (criterion 9)
    assert list(out["rank"]) == [1, 2, 3]
    assert out["score"].is_monotonic_decreasing
    # ten sub-scores sum to total within 0.1 on every row
    subs = ["s_flat", "s_road", "s_city", "s_growth", "s_shape", "s_owner",
            "s_wetlands", "s_soils", "s_canopy", "s_value"]
    assert ((out[subs].sum(axis=1) - out["score"]).abs() <= 0.1).all()
    # offers: healthy rows are ints, the value_suspect row shows n/a in both columns
    assert out.loc[0, "offer_low"] == 45000 and out.loc[0, "offer_high"] == 60000
    assert out.loc[2, "offer_low"] == "n/a" and out.loc[2, "offer_high"] == "n/a"
    # centroid + maps link
    assert out["lat"].between(-90, 90).all() and out["lon"].between(-180, 180).all()
    assert out["maps_url"].str.startswith("https://www.google.com/maps/search/?api=1&query=").all()


def test_build_top50_caps_at_top_n(scoring_cfg):
    cfg = {**scoring_cfg, "ranking": {"top_n": 2}}
    out = export_csv.build_top50(_scored_gdf(), cfg)
    assert len(out) == 2 and list(out["rank"]) == [1, 2]


def test_summary_reconciles(tmp_path, scoring_cfg):
    # write a tiny funnel + scored parquet, point a cfg at them
    funnel = [
        {"stage": "total", "remaining": 100, "removed": 0},
        {"stage": "use_filter", "remaining": 60, "removed": 40},
        {"stage": "acreage", "remaining": 25, "removed": 35},
    ]
    (tmp_path / "funnel.json").write_text(json.dumps(funnel))
    io.write_geoparquet(_scored_gdf(), tmp_path / "scored.parquet")
    cfg = {
        "project": {"county_name": "Test County"},
        "acs": {"cache_dir": "."},
        "interim": {"funnel": "funnel.json", "scored": "scored.parquet"},
        "output": {"run_summary": "run_summary.json"},
    }
    path, s = summary.run_summary(cfg, tmp_path)
    assert path.exists()
    # criterion 4: funnel reconciles, grades sum to scored
    f = s["funnel"]
    assert all(b["remaining"] == a["remaining"] - b["removed"] for a, b in zip(f, f[1:]))
    assert sum(s["grades"].values()) == s["scored"] == 3
    assert s["tax_year"] is None or isinstance(s["tax_year"], int)
    assert s["staleness"] is None  # cfg has no staleness block -> feature degrades to None


def test_summary_includes_staleness_block(tmp_path, scoring_cfg):
    from datetime import date

    (tmp_path / "funnel.json").write_text(json.dumps([{"stage": "total", "remaining": 3, "removed": 0}]))
    io.write_geoparquet(_scored_gdf(), tmp_path / "scored.parquet")
    (tmp_path / "manifest.json").write_text(json.dumps({"sources": [
        {"name": "parcels", "status": "ok", "acquired_at": "2026-09-01T00:00:00"}]}))
    cfg = {
        "project": {"county_name": "Test County", "county_fips": "48257"},
        "acs": {"cache_dir": "."},
        "interim": {"funnel": "funnel.json", "scored": "scored.parquet",
                    "manifest": "manifest.json", "enrich_meta": "enrich_meta.json"},
        "output": {"run_summary": "run_summary.json"},
        "fetch": {"parcels": {"vintage": 2025, "url_template": "stratmap25_{fips}.zip"}},
        "staleness": {"download_max_age_days": 180, "soils_date_formats": ["%Y-%m-%d"],
                      "sources": {"parcels": {"vintage_key": "fetch.parcels.vintage",
                                              "url_key": "fetch.parcels.url_template",
                                              "max_vintage_age_months": 18}}},
    }
    _, s = summary.run_summary(cfg, tmp_path, today=date(2026, 9, 23))
    assert s["staleness"]["as_of"] == "2026-09-23"
    assert s["staleness"]["counts"]["stale"] == 1              # parcels vintage 20mo > 18
    assert "data freshness" in summary.format_summary(s)


def test_summary_crs_note_only_for_derived_crs(tmp_path, scoring_cfg):
    (tmp_path / "funnel.json").write_text(json.dumps([{"stage": "total", "remaining": 3, "removed": 0}]))
    io.write_geoparquet(_scored_gdf(), tmp_path / "scored.parquet")
    cfg = {"project": {"county_name": "OK County"}, "acs": {"cache_dir": "."},
           "interim": {"funnel": "funnel.json", "scored": "scored.parquet",
                       "enrich_meta": "enrich_meta.json"},
           "output": {"run_summary": "run_summary.json"}}
    # an auto-UTM (derived) CRS -> a note
    (tmp_path / "enrich_meta.json").write_text(json.dumps(
        {"crs": {"working": 26914, "basis": "utm_auto: NAD83 / UTM zone 14N from the parcel extent"}}))
    _, s = summary.run_summary(cfg, tmp_path)
    assert any("working CRS: EPSG:26914" in n for n in s["notes"])
    # a state_working (TX) CRS -> silent (Kaufman unchanged)
    (tmp_path / "enrich_meta.json").write_text(json.dumps(
        {"crs": {"working": 32138, "basis": "crs.state_working"}}))
    _, s2 = summary.run_summary(cfg, tmp_path)
    assert not any("working CRS" in n for n in s2["notes"])


def test_vacancy_note_counts_only_the_fallback_flag():
    flags = ["imp_zero_fallback;no_acq_date", "no_acq_date", "", "no_acq_date;imp_zero_fallback"]
    note = summary.vacancy_note(flags, 4)
    assert note.startswith("vacancy inferred for 2 of 4 parcels (50%)")
    assert "aerial photo" in note
    assert summary.vacancy_note(["no_acq_date", ""], 2) is None
    assert summary.vacancy_note([], 0) is None
