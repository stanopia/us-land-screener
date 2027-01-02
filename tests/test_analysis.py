"""analysis/: the database and workbook load cleanly and can never hold owner details."""

import json
import re
import sqlite3
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from parcels import config, roll_check

ANALYSIS = Path(__file__).resolve().parent.parent / "analysis"
sys.path.insert(0, str(ANALYSIS))

import build_db  # noqa: E402
import make_sample  # noqa: E402

PII = {"owner_name": "ZZOWNER", "mail_city": "ZZMAILCITY", "mail_state": "ZZSTATE",
       "mail_addr": "ZZADDR", "mail_line1": "ZZLINE", "mail_line2": "ZZLINE", "mail_zip": "ZZZIP",
       "situs": "ZZSITUS", "some_new_column": "ZZNEW"}
FIPS = "99001"


def _write(tmp_path, n):
    rng = np.random.default_rng(1)
    spec = {**make_sample.COUNTIES[FIPS], "n": n}
    df = make_sample.make_county(FIPS, spec, config.load_config(), rng).assign(**PII)
    d = tmp_path / FIPS
    d.mkdir()
    df.to_csv(d / "parcels_public.csv", index=False)
    (d / "run_summary.json").write_text(json.dumps({
        "county": "Sample", "tax_year": 2025, "scored": n, "sample": True,
        "funnel": make_sample.make_funnel(n, rng)}))
    make_sample.make_checks(df, rng).assign(**PII).to_csv(d / "parcel_checks.csv", index=False)
    return tmp_path


@pytest.fixture
def out(tmp_path):
    return _write(tmp_path, 60)


def _build(out, name="parcels_public.csv"):
    db = out / "land.db"
    build_db.build([FIPS], out, name, db)
    return db


def test_database_holds_no_owner_details(out):
    assert b"ZZ" in (out / FIPS / "parcels_public.csv").read_bytes()
    assert b"ZZ" not in _build(out).read_bytes()
    assert not set(PII) & set(build_db.PARCEL_COLUMNS)


def test_workbook_holds_no_owner_details_and_no_pivots(out):
    openpyxl = pytest.importorskip("openpyxl")
    import build_workbook

    xlsx = out / "land.xlsx"
    build_workbook.build(_build(out), xlsx)
    with zipfile.ZipFile(xlsx) as z:
        assert not any(b"ZZ" in z.read(n) for n in z.namelist())
        assert not any("pivot" in n.lower() for n in z.namelist())
    wb = openpyxl.load_workbook(xlsx)
    assert wb["Parcels"].max_row == 61 and wb["Factor scores"].max_row == 601


def test_rows_reconcile_and_blanks_stay_null(out):
    con = sqlite3.connect(_build(out))
    src = pd.read_csv(out / FIPS / "parcels_public.csv")
    assert con.execute("SELECT COUNT(*) FROM parcels").fetchone()[0] == 60
    assert con.execute("SELECT COUNT(*) FROM parcels WHERE soil_rating IS NULL").fetchone()[0] \
        == src["soil_rating"].isna().sum()
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    worst = con.execute("SELECT MAX(ABS(p.score - t.s)) FROM parcels p JOIN (SELECT prop_id, SUM(points) s "
                        "FROM factor_scores GROUP BY prop_id) t USING (prop_id)").fetchone()[0]
    assert worst <= 0.1
    con.close()


def test_space_only_text_is_null(out):
    p = out / FIPS / "parcels_public.csv"
    pd.read_csv(p).assign(stat_land_use=" ").to_csv(p, index=False)
    con = sqlite3.connect(_build(out))
    assert con.execute("SELECT COUNT(stat_land_use) FROM parcels").fetchone()[0] == 0
    con.close()


def test_checks_reach_the_right_parcel_and_mismatches_stop(out):
    con = sqlite3.connect(_build(out))
    k = pd.read_csv(out / FIPS / "parcel_checks.csv").set_index("rank")["land_use_check"].to_dict()
    assert dict(con.execute("SELECT rank, land_use_check FROM parcels JOIN parcel_checks "
                            "USING (county_fips, prop_id)")) == k
    con.close()
    p = out / FIPS / "parcel_checks.csv"
    pd.read_csv(p).iloc[1:].to_csv(p, index=False)
    with pytest.raises(build_db.BadInput, match="ranks"):
        _build(out)


def test_the_file_check_roll_writes_loads(out):
    """The made-up sample has a state_code_blank column. The tool's own file doesn't."""
    path = out / FIPS / "parcel_checks.csv"
    checks = pd.read_csv(path)
    codes = pd.read_csv(out / FIPS / "parcels_public.csv").set_index("rank")["stat_land_use"]
    real = checks.assign(state_land_use=checks["rank"].map(codes)).reindex(columns=roll_check.COLUMNS)
    assert "state_code_blank" not in real
    real.to_csv(path, index=False)
    got = pd.read_sql("SELECT p.stat_land_use, k.state_code_blank FROM parcel_checks k "
                      "JOIN parcels p USING (county_fips, prop_id)", sqlite3.connect(_build(out)))
    assert len(got) == 60 and got["state_code_blank"].nunique() == 2
    assert (got["stat_land_use"].isna() == got["state_code_blank"].eq(1)).all()


def test_repeated_ids_keep_every_shape(out, capsys):
    """Real Texas counties map one tax account as several shapes, and reuse placeholders such as 0."""
    p = out / FIPS / "parcels_public.csv"
    df = pd.read_csv(p).sort_values("rank").reset_index(drop=True)
    df["prop_id"] = [f"{i + 100}" for i in range(len(df))]
    df.loc[[3, 7, 11], "prop_id"] = "0"
    df.sample(frac=1, random_state=1).to_csv(p, index=False)  # file order must not matter
    con = sqlite3.connect(_build(out))
    got = con.execute("SELECT rank, prop_id, score, account_id FROM parcels WHERE account_id = '0' ORDER BY rank").fetchall()
    assert got == [(r, i, df.loc[r - 1, "score"], "0") for r, i in ((4, "0"), (8, "0-2"), (12, "0-3"))]
    for rank, pid, score, _ in got:  # points and roll checks stay with the right shape
        points = con.execute("SELECT SUM(points) FROM factor_scores WHERE prop_id = ?", (pid,)).fetchone()[0]
        assert points == pytest.approx(score, abs=0.1)
        check = con.execute("SELECT land_use_check FROM parcel_checks WHERE prop_id = ?", (pid,)).fetchone()[0]
        checks = pd.read_csv(out / FIPS / "parcel_checks.csv").set_index("rank")
        assert check == checks.loc[rank, "land_use_check"]
    assert con.execute("SELECT COUNT(*), COUNT(DISTINCT account_id) FROM parcels").fetchone() == (60, 58)
    con.close()
    assert "2 share a property ID" in capsys.readouterr().out


def test_an_id_that_looks_like_a_repeat_stops(out):
    p = out / FIPS / "parcels_public.csv"
    df = pd.read_csv(p).sort_values("rank").reset_index(drop=True)
    df["prop_id"] = [f"{i + 100}" for i in range(len(df))]
    df.loc[[0, 1, 2], "prop_id"] = ["5", "5", "5-2"]
    df.to_csv(p, index=False)
    with pytest.raises(build_db.BadInput, match="told apart"):
        _build(out)


def test_partial_file_warns(out, capsys):
    p = out / FIPS / "parcels_public.csv"
    pd.read_csv(p).head(50).to_csv(p.with_name("top50.csv"), index=False)
    (out / FIPS / "parcel_checks.csv").unlink()  # checks are optional
    _build(out, "top50.csv")
    assert "WARNING" in capsys.readouterr().out


def test_bad_input_keeps_the_old_database(out):
    db = _build(out)
    before = db.read_bytes()
    p = out / FIPS / "parcels_public.csv"
    pd.read_csv(p).drop(columns="score").to_csv(p, index=False)
    with pytest.raises(build_db.BadInput, match="score"):
        _build(out)
    assert db.read_bytes() == before


@pytest.mark.parametrize("sql", sorted((ANALYSIS / "queries").glob("*.sql")), ids=lambda p: p.stem)
def test_query_returns_rows(tmp_path, sql):
    con = sqlite3.connect(_build(_write(tmp_path, 500)))  # enough parcels per city for query 7
    assert con.execute(sql.read_text()).fetchall()
    con.close()


def test_committed_workbook_is_made_up_data_only():
    """The workbook people download must never be built from a real county."""
    with zipfile.ZipFile(ANALYSIS / "sample" / "land_sample.xlsx") as z:
        parts = {n: z.read(n).decode("utf-8") for n in z.namelist() if n.endswith(".xml")}
    shared = re.findall(r"<t(?: [^>]*)?>([^<]*)</t>", parts["xl/sharedStrings.xml"])
    warning = "MADE-UP SAMPLE DATA. For practice only. Do not quote these numbers."
    assert warning in shared
    assert set(build_db.PARCEL_COLUMNS) & set(shared)  # the headers were read
    assert not set(PII) & set(shared)
    # every parcel ID, in the sheets and in the copies that the pivots keep
    sheet = re.search(r'<sheet name="Parcels" sheetId="(\d+)"', parts["xl/workbook.xml"])[1]
    body = parts[f"xl/worksheets/sheet{sheet}.xml"]
    col = next(m[1] for m in re.finditer(r'<c r="([A-Z]+)1"[^>]*><v>(\d+)</v>', body) if shared[int(m[2])] == "prop_id")
    cells = re.findall(rf'<c r="{col}\d+"([^>]*)><v>([^<]*)</v>', body)[1:]
    ids = [shared[int(v)] if 't="s"' in attrs else v for attrs, v in cells]
    assert len(ids) == 600 and all(i.startswith("SAMPLE-") for i in ids)
    caches = [re.search(r'<cacheField name="prop_id".*?</cacheField>', t, re.S)
              for n, t in parts.items() if "pivotCacheDefinition" in n]
    cached = [v for c in caches if c for v in re.findall(r'<[sn] v="([^"]*)"', c[0])]
    assert cached and all(v.startswith("SAMPLE-") for v in cached)
    assert not any("Kaufman" in t for t in parts.values())


def test_findings_quote_the_charted_totals():
    totals = json.loads((ANALYSIS / "images" / "kaufman_totals.json").read_text(encoding="utf-8"))
    text = " ".join((ANALYSIS / "FINDINGS.md").read_text(encoding="utf-8").split())
    share, kept = totals["pct_of_max_points_by_grade"], totals["still_in_top_20_without"]
    growth, city = share["Population growth"], share["Close to a city"]
    assert f"A parcels average {growth['A']:.0f}% of the growth points and {city['A']:.0f}% of the city" in text
    assert f"C parcels average {growth['C']:.0f}% and {city['C']:.0f}%" in text
    assert kept["Population growth"] == kept["Appraised below its peers"] == min(kept.values()) == 4
    assert f"{totals['parcels']:,} scored parcels" in text


def test_findings_charts_refuse_made_up_data(out):
    import findings_charts

    with pytest.raises(SystemExit, match="real county"):
        findings_charts.count(_build(out))
