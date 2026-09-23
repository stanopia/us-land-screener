"""Offline tests for the owner mailing-list export (P4-M1).

`build_mailing_list` is pure, so these use tiny synthetic scored frames with
FICTIONAL owners/addresses (never real PII). A PII guard test asserts the
street-level mailing fields never leak into the committed-config public outputs.
"""

from __future__ import annotations

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import box

from parcels import export_csv, io, outreach
from parcels.config import find_config, load_config


def _cfg() -> dict:
    return {
        "interim": {"scored": "scored.parquet"},
        "outreach": {
            "top_n": 50,
            "csv": "out/owner_mailing_list.csv",
            "columns": ["rank", "prop_id", "grade", "score", "gis_acres", "owner_name",
                        "mail_line1", "mail_line2", "mail_city", "mail_state", "mail_zip",
                        "mail_addr", "situs", "mkt_value", "offer_low", "offer_high",
                        "flags", "review_reason", "dup_of_rank"],
            "review_flags": ["value_suspect", "wetland_grade_cap"],
            "address_required": ["mail_city", "mail_state", "mail_zip"],
            "dedupe_key": ["owner_name", "mail_addr"],
        },
    }


def _scored() -> pd.DataFrame:
    # rank 1 & 3 are the same owner+address (a dup); 2 is value_suspect; 4 has a
    # blank ZIP (incomplete_address) and is wetland_grade_cap.
    rows = [
        (1, "A", 85.0, "ACME LAND LLC", "", "100 MAIN ST", "DALLAS", "TX", "75201",
         "100 MAIN ST, DALLAS, TX 75201", "no_acq_date", 30000, 40000),
        (2, "A", 80.0, "JANE DOE", "", "200 OAK AVE", "PLANO", "TX", "75024",
         "200 OAK AVE, PLANO, TX 75024", "no_acq_date;value_suspect", pd.NA, pd.NA),
        (3, "B", 70.0, "ACME LAND LLC", "", "100 MAIN ST", "DALLAS", "TX", "75201",
         "100 MAIN ST, DALLAS, TX 75201", "no_acq_date", 20000, 27000),
        (4, "C", 60.0, "BOB ROE", "C/O TRUST", "300 ELM", "TERRELL", "TX", "",
         "300 ELM, TERRELL, TX", "no_acq_date;wetland_grade_cap", 15000, 20000),
    ]
    recs = []
    for (rank, grade, score, owner, l1, l2, city, state, zc, addr, flags, lo, hi) in rows:
        recs.append({
            "rank": rank, "prop_id": f"P{rank}", "grade": grade, "score": score,
            "gis_acres": 40.0 + rank, "owner_name": owner, "mail_line1": l1,
            "mail_line2": l2, "mail_city": city, "mail_state": state, "mail_zip": zc,
            "mail_addr": addr, "situs": f"{rank} RANCH RD", "mkt_value": 150000.0,
            "flags": flags, "offer_low": lo, "offer_high": hi,
        })
    df = pd.DataFrame(recs)
    df["offer_low"] = df["offer_low"].astype("Int64")
    df["offer_high"] = df["offer_high"].astype("Int64")
    return df


def test_columns_order_and_row_count():
    out = outreach.build_mailing_list(_scored(), _cfg())
    assert list(out.columns) == _cfg()["outreach"]["columns"]
    assert list(out["rank"]) == [1, 2, 3, 4]


def test_review_reason_flags_and_incomplete_address():
    out = outreach.build_mailing_list(_scored(), _cfg()).set_index("rank")
    assert out.loc[1, "review_reason"] == ""                       # clean
    assert out.loc[2, "review_reason"] == "value_suspect"          # flag only
    assert out.loc[3, "review_reason"] == ""
    # sorted, both a review flag and the blank-ZIP address signal
    assert out.loc[4, "review_reason"] == "incomplete_address;wetland_grade_cap"


def test_dup_of_rank_points_back_to_first():
    out = outreach.build_mailing_list(_scored(), _cfg()).set_index("rank")
    assert out.loc[1, "dup_of_rank"] == ""      # first occurrence
    assert out.loc[2, "dup_of_rank"] == ""      # unique owner/address
    assert out.loc[3, "dup_of_rank"] == 1       # same owner+address as rank 1
    assert out.loc[4, "dup_of_rank"] == ""


def test_offers_na_for_value_suspect():
    out = outreach.build_mailing_list(_scored(), _cfg()).set_index("rank")
    assert out.loc[1, "offer_low"] == 30000 and out.loc[1, "offer_high"] == 40000
    assert out.loc[2, "offer_low"] == "n/a" and out.loc[2, "offer_high"] == "n/a"


def test_top_n_caps_rows():
    out = outreach.build_mailing_list(_scored(), _cfg(), top_n=2)
    assert list(out["rank"]) == [1, 2]


def test_missing_mailing_columns_raises():
    scored = _scored().drop(columns=["mail_addr", "mail_zip"])
    with pytest.raises(ValueError, match="missing mailing columns") as ei:
        outreach.build_mailing_list(scored, _cfg())
    msg = str(ei.value)
    assert "mail_addr" in msg and "mail_zip" in msg


def test_run_export_and_bytes_match(tmp_path):
    scored = _scored()
    gdf = gpd.GeoDataFrame(
        scored, geometry=[box(0, 0, 1, 1) for _ in range(len(scored))], crs=32138
    )
    io.write_geoparquet(gdf, tmp_path / "scored.parquet")
    cfg = _cfg()
    path, n = outreach.run_export_mailing(cfg, tmp_path)
    assert path.exists() and n == 4
    from_disk = path.read_bytes()
    from_mem = outreach.mailing_list_bytes(cfg, tmp_path)
    assert from_disk == from_mem


def test_cli_outreach_missing_scored_exits_2(monkeypatch, tmp_path):
    from typer.testing import CliRunner

    from parcels import cli
    monkeypatch.setattr(cli, "_load", lambda county=None: (_cfg(), tmp_path, "48257"))
    r = CliRunner().invoke(cli.app, ["outreach", "--county", "48257"])
    assert r.exit_code == 2
    assert "no scored data" in r.output


def test_cli_outreach_stale_scored_exits_2(monkeypatch, tmp_path):
    from typer.testing import CliRunner

    from parcels import cli
    (tmp_path / "scored.parquet").write_text("x")  # exists but predates the mail fields
    monkeypatch.setattr(cli, "_load", lambda county=None: (_cfg(), tmp_path, "48257"))
    monkeypatch.setattr(
        cli.outreach, "run_export_mailing",
        lambda *a, **k: (_ for _ in ()).throw(ValueError("missing mailing columns: mail_addr")),
    )
    r = CliRunner().invoke(cli.app, ["outreach", "--county", "48257"])
    assert r.exit_code == 2
    assert "predates the mailing fields" in r.output


def test_street_mailing_fields_never_in_public_outputs():
    """The P4-M1 street-level fields must not appear in the top-50 CSV or UI table."""
    cfg = load_config(find_config())
    leaked_csv = set(outreach.MAIL_ONLY_COLUMNS) & set(export_csv.CSV_COLUMNS)
    leaked_ui = set(outreach.MAIL_ONLY_COLUMNS) & set(cfg["ui"]["table_columns"])
    leaked_search = set(outreach.MAIL_ONLY_COLUMNS) & set(cfg["ui"]["search_columns"])
    assert not leaked_csv, f"mailing PII leaked into top50.csv: {leaked_csv}"
    assert not leaked_ui, f"mailing PII leaked into UI table: {leaked_ui}"
    assert not leaked_search, f"mailing PII leaked into UI search: {leaked_search}"
