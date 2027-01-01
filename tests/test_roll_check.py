"""County roll checks (D42): made-up fixed-width roll, no network, no owner fields."""

from __future__ import annotations

import copy
import zipfile

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import box
from typer.testing import CliRunner

from parcels import cli, fetch, io, roll_check
from parcels.config import resolve_county

FIPS = "48257"
MAP = {"D1": "D1", "E5": "E", "E4": "E", "C2": "C1", "A2": "A", "F1": "F1"}


def _line(cols: dict, values: dict) -> str:
    buf = [" "] * max(e for _, e in cols.values())
    for k, v in values.items():
        s, e = cols[k]
        buf[s:s + len(v)] = v
        assert len(v) <= e - s
    return "".join(buf)


def _roll_zip(path, cfg, rows):
    lay = cfg["county_rolls"]["layouts"]["pacs"]
    lines = [_line(lay["property_columns"], r) for r in rows]
    # an owner name sits in an unmapped gap; it must never surface
    lines = [ln[:700] + "JANE EXAMPLE" + ln[712:] for ln in lines]
    codes = [_line(lay["code_columns"], {"code": k, "state_code": v}) for k, v in MAP.items()]
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("2026_01_APPRAISAL_INFO.TXT", "\n".join(lines))
        z.writestr("2026_01_APPRAISAL_STATE_CODE.TXT", "\n".join(codes))
    return path


def _row(pid, land="D1", imp="", hstd="0", non="0", deed="03142016", year="02025", sup="0"):
    return {"prop_id": pid.zfill(12), "year": year, "sup_num": sup.zfill(12), "deed_date": deed,
            "imp_code": imp, "land_code": land, "imp_hstd": hstd.zfill(15), "imp_non_hstd": non.zfill(15)}


@pytest.fixture
def cfg(scoring_cfg, tmp_path):
    return resolve_county(copy.deepcopy(scoring_cfg), FIPS, root=tmp_path)[0]


@pytest.fixture
def scored():
    return gpd.GeoDataFrame({
        "rank": [2, 1, 3, 4], "prop_id": ["20", "10", "30", "40"], "grade": list("AABC"),
        "score": [80.126, 90.0, 60.0, 40.0], "stat_land_use": [" ", None, "E4", ""],
        "mkt_value": [100000.0] * 4, "tax_year": [2025] * 4, "owner_name": ["SECRET OWNER"] * 4,
        "mail_addr": ["1 SECRET ST"] * 4,
    }, geometry=[box(0, 0, 1, 1)] * 4, crs=32138)


@pytest.mark.parametrize("codes,imp,mkt,found,want", [
    ("D1", 0, 1e5, True, ("confirmed", "")),
    ("E4,E5", 10000, 1e5, True, ("confirmed", "")),               # exactly 10% passes
    ("E4,D1", 10001, 1e5, True, ("review", "county_lists_buildings")),
    ("C2", 0, 1e5, True, ("confirmed", "")),                       # maps to C1 (vacant lot)
    ("F1,D1", 0, 1e5, True, ("review", "county_code_not_vacant")),
    ("ZZ", 0, 1e5, True, ("review", "county_code_not_vacant")),    # unknown code is never assumed vacant
    ("", 0, 1e5, True, ("review", "no_county_code")),
    ("D1", float("nan"), 1e5, True, ("review", "no_county_improvement_value")),
    ("D1", 5, float("nan"), True, ("review", "county_lists_buildings")),
    (float("nan"), float("nan"), 1e5, False, ("not_in_roll", "")),
])
def test_classify(codes, imp, mkt, found, want):
    assert roll_check.classify(codes, imp, mkt, found, MAP, {"C1", "D1", "D2", "E"}, 0.10) == want


def test_read_roll_latest_supplement_year_and_bad_date(cfg, tmp_path):
    z = _roll_zip(tmp_path / "r.zip", cfg, [
        _row("10", land="D1", sup="0"), _row("10", land="E5", sup="7", deed=""),
        _row("20", year="02024"), _row("30", hstd="5", non="7", deed="99999999")])
    roll, codes = roll_check.read_roll(z, cfg["county_rolls"]["layouts"]["pacs"], 2025)
    r = roll.set_index("prop_id")
    assert list(r.index) == ["10", "30"]
    assert r.loc["10", "county_land_use"] == "E5"
    assert r.loc["30", "county_improvement_value"] == 12
    assert r["last_deed_date"].isna().all()
    assert codes == MAP


def test_run_check_end_to_end_no_owner_fields(cfg, scored, tmp_path):
    p = io.resolve_path(tmp_path, cfg["interim"]["scored"])
    p.parent.mkdir(parents=True)
    scored.to_parquet(p)
    before = p.read_bytes()
    z = _roll_zip(tmp_path / "r.zip", cfg, [_row("10"), _row("20", land="A2"), _row("30", imp="E4", non="50000")])
    path, table = roll_check.run_check(cfg, tmp_path, FIPS, z)
    assert table["rank"].tolist() == [1, 2, 3, 4]
    assert table["land_use_check"].tolist() == ["confirmed", "review", "review", "not_in_roll"]
    assert table["last_deed_date"].tolist()[0] == "2016-03-14"
    text = path.read_text()
    assert "SECRET" not in text and "JANE" not in text
    assert list(pd.read_csv(path).columns) == roll_check.COLUMNS
    assert p.read_bytes() == before                                # scores untouched
    assert "confirmed 1, review 1, not_in_roll 1" in roll_check.format_report(table, cfg, FIPS)[2]


def test_tax_year_mismatch_is_refused(cfg, scored, tmp_path):
    p = io.resolve_path(tmp_path, cfg["interim"]["scored"])
    p.parent.mkdir(parents=True)
    scored.assign(tax_year=2024).to_parquet(p)
    with pytest.raises(ValueError, match="does not match the 2025"):
        roll_check.run_check(cfg, tmp_path, FIPS, tmp_path / "unused.zip")


def test_fetch_county_roll_uses_config_url(cfg, tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(fetch, "_download", lambda s, url, dest, t, force: seen.update(url=url, dest=dest, force=force))
    dest = fetch.fetch_county_roll(cfg, tmp_path, FIPS, force=True)
    assert seen == {"url": cfg["county_rolls"]["counties"][FIPS]["url"], "dest": dest, "force": True}
    assert dest.parent == tmp_path / "data/raw/48257/county_roll"


def test_cli_unconfigured_county_exits_2(tmp_path):
    r = CliRunner().invoke(cli.app, ["--root", str(tmp_path), "check-roll", "--county", "48467"])
    assert r.exit_code == 2 and "no county roll is configured" in r.output


def test_cli_writes_the_report_and_changes_no_score(cfg, scored, tmp_path, monkeypatch):
    p = io.resolve_path(tmp_path, cfg["interim"]["scored"])
    cmd = ["--root", str(tmp_path), "check-roll", "--county", FIPS]
    early = CliRunner().invoke(cli.app, cmd)
    assert early.exit_code == 2 and "first" in early.output
    p.parent.mkdir(parents=True)
    scored.to_parquet(p)
    before = p.read_bytes()
    z = _roll_zip(tmp_path / "r.zip", cfg, [_row("10"), _row("20", land="A2")])
    monkeypatch.setattr(fetch, "fetch_county_roll", lambda *a, **k: z)
    r = CliRunner().invoke(cli.app, cmd)
    assert r.exit_code == 0 and "scores unchanged" in r.output, r.output
    assert "SECRET" not in r.output and p.read_bytes() == before
