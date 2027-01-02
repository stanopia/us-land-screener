"""Build a SQLite database from the screener's output, without owner details.

    uv run python analysis/build_db.py 99001 99003          # the made-up sample
    uv run python analysis/build_db.py 48257 --csv-name top50.csv

Reads out/<fips>/<csv-name> and out/<fips>/run_summary.json for each county and
writes out/analysis/land.db (out/ is gitignored). Only columns named in
PARCEL_COLUMNS are copied, so owner names, mailing details and site addresses
cannot get in, even if the input file has them. Blank stays NULL: a data gap is
never turned into a zero.

If out/<fips>/parcel_checks.csv exists, it is loaded too. It holds extra checks
from the county's own roll, keyed by rank. They never change a score or grade.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

import pandas as pd
import yaml

REPO = Path(__file__).resolve().parent.parent

# The allowlist: column -> (SQL type, meaning). Add a column here on purpose or not at all.
PARCEL_COLUMNS = {
    "prop_id": ("TEXT NOT NULL", "Appraisal district property ID, with -2, -3 and so on added where several shapes share one"),
    "rank": ("INTEGER NOT NULL", "Rank within the county, 1 = best score"),
    "score": ("REAL NOT NULL", "Total score, 0 to 100 (a screening lead, not an appraisal)"),
    "grade": ("TEXT NOT NULL", "A = 70 or more, B = 50 to 70, C = under 50, or capped at C if mostly wetland"),
    "gis_acres": ("REAL", "Acres measured from the parcel shape"),
    "stat_land_use": ("TEXT", "State land-use code; blank where the county left it empty"),
    "mkt_value": ("REAL", "Appraised market value, dollars"),
    "value_per_acre": ("REAL", "Appraised market value per acre, dollars"),
    "comp_n": ("INTEGER", "Number of similar nearby parcels found"),
    "comp_median_vpa": ("REAL", "Median appraised value per acre of those parcels, dollars"),
    "value_ratio": ("REAL", "value_per_acre / comp_median_vpa; under 1 = appraised below its peers"),
    "offer_low": ("REAL", "30% of appraised value; blank if the value looks wrong"),
    "offer_high": ("REAL", "40% of appraised value; blank if the value looks wrong"),
    "pct_floodplain": ("REAL", "% of the parcel in the flood zone (over 25% was already excluded)"),
    "mean_slope_pct": ("REAL", "Average slope, percent"),
    "dist_major_road_mi": ("REAL", "Miles to the nearest major road"),
    "nearest_major_road": ("TEXT", "Name of that road"),
    "dist_city_mi": ("REAL", "Miles to the nearest city limit"),
    "nearest_city": ("TEXT", "Name of that city"),
    "inside_city": ("INTEGER", "1 = inside city limits, 0 = outside"),
    "tract_geoid": ("TEXT", "Census tract ID"),
    "tract_growth_pct": ("REAL", "Population growth of that tract, percent"),
    "polsby_popper": ("REAL", "Shape compactness, 0 to 1; higher = more regular"),
    "pct_wetland": ("REAL", "% of the parcel in vegetated wetland"),
    "pct_canopy": ("REAL", "Average tree canopy cover, percent"),
    "soil_rating": ("REAL", "Soil limitation, 0 = none, 1 = very limited"),
    "lat": ("REAL", "Latitude of the parcel centre"),
    "lon": ("REAL", "Longitude of the parcel centre"),
}
OPTIONAL = {"lat", "lon"}  # absent from the made-up sample: fake points would land on real places

# Added here, not read from the file: the ID as published, for counting tax accounts.
ACCOUNT_ID = "Property ID exactly as published. Several mapped shapes can share one"

CHECK_COLUMNS = ["land_use_check", "review_reason", "state_code_blank", "last_deed_date"]

FACTOR_LABELS = {
    "flat": "Flat land", "road": "Road access", "city": "Close to a city",
    "growth": "Population growth", "shape": "Parcel shape", "owner": "Out-of-state owner",
    "wetlands": "Little wetland", "soils": "Buildable soils", "canopy": "Little tree clearing",
    "value": "Appraised below its peers",
}
FUNNEL_LABELS = {
    "total": "All parcels", "use_filter": "Vacant or agricultural", "acreage": "10 to 200 acres",
    "excl_flood": "Not flood-prone", "excl_frontage": "Has road frontage",
    "excl_gov": "Not government-owned",
}

SCHEMA = f"""
CREATE TABLE counties (
    county_fips TEXT PRIMARY KEY, county_name TEXT NOT NULL, tax_year INTEGER,
    parcels_loaded INTEGER NOT NULL, parcels_scored INTEGER NOT NULL,
    is_sample INTEGER NOT NULL  -- 1 = made-up data
);
CREATE TABLE funnel (
    county_fips TEXT NOT NULL REFERENCES counties, step INTEGER NOT NULL,
    stage TEXT NOT NULL, stage_label TEXT NOT NULL,
    remaining INTEGER NOT NULL, removed INTEGER NOT NULL,
    PRIMARY KEY (county_fips, step)
);
CREATE TABLE parcels (
    county_fips TEXT NOT NULL REFERENCES counties,
    {", ".join(f"{c} {t}" for c, (t, _) in PARCEL_COLUMNS.items())},
    account_id TEXT NOT NULL,  -- {ACCOUNT_ID}
    PRIMARY KEY (county_fips, prop_id)
);
CREATE TABLE parcel_checks (  -- from the county's own roll; empty if there is no check file
    county_fips TEXT NOT NULL, prop_id TEXT NOT NULL,
    land_use_check TEXT NOT NULL,      -- confirmed, review or not_in_roll
    review_reason TEXT,
    state_code_blank INTEGER NOT NULL, -- 1 = the state data had no land-use code
    last_deed_date TEXT,               -- not always a sale
    PRIMARY KEY (county_fips, prop_id),
    FOREIGN KEY (county_fips, prop_id) REFERENCES parcels
);
CREATE TABLE factors (
    factor TEXT PRIMARY KEY, factor_label TEXT NOT NULL, max_points REAL NOT NULL
);
CREATE TABLE factor_scores (
    county_fips TEXT NOT NULL, prop_id TEXT NOT NULL,
    factor TEXT NOT NULL REFERENCES factors, points REAL NOT NULL,
    PRIMARY KEY (county_fips, prop_id, factor),
    FOREIGN KEY (county_fips, prop_id) REFERENCES parcels
);
CREATE TABLE flag_meanings (flag TEXT PRIMARY KEY, meaning TEXT);
CREATE TABLE parcel_flags (
    county_fips TEXT NOT NULL, prop_id TEXT NOT NULL,
    flag TEXT NOT NULL REFERENCES flag_meanings,
    PRIMARY KEY (county_fips, prop_id, flag),
    FOREIGN KEY (county_fips, prop_id) REFERENCES parcels
);
"""


class BadInput(ValueError):
    """The input can't be loaded safely; nothing is written."""


def row_ids(account: pd.Series, rank: pd.Series) -> pd.Series:
    """One ID per mapped shape: the best-ranked shape keeps the published ID, the next gets -2."""
    nth = rank.groupby(account).rank(method="first").astype(int)
    return account.where(nth == 1, account + "-" + nth.astype(str))


def read_county(fips: str, out_dir: Path, csv_name: str, factors: list[str]) -> dict:
    csv, summary_path = out_dir / fips / csv_name, out_dir / fips / "run_summary.json"
    for p in (csv, summary_path):
        if not p.exists():
            raise BadInput(f"missing {p}")
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    text = {c: str for c, (t, _) in PARCEL_COLUMNS.items() if t.startswith("TEXT")}
    # only "" and "n/a" mean blank, so a road or city called "NA" survives
    raw = pd.read_csv(csv, dtype={**text, "flags": str}, keep_default_na=False, na_values=["", "n/a"])
    for c in text:  # some counties store a missing code as a single space
        if c in raw:
            raw[c] = raw[c].str.strip().replace("", None)

    score_cols = [f"s_{f}" for f in factors]
    needed = [c for c in PARCEL_COLUMNS if c not in OPTIONAL] + score_cols + ["flags"]
    missing = [c for c in needed if c not in raw]
    if missing:
        raise BadInput(f"{csv}: missing columns {missing}")
    if raw["prop_id"].isna().any():
        raise BadInput(f"{csv}: some parcels have no prop_id")
    account = raw["prop_id"]
    raw["prop_id"] = row_ids(account, raw["rank"])
    if raw["prop_id"].duplicated().any():
        raise BadInput(f"{csv}: repeated prop_ids can't be told apart")
    if ((raw[score_cols].sum(axis=1) - raw["score"]).abs() > 0.1).any():
        raise BadInput(f"{csv}: factor points don't add up to the score")

    parcels = raw.reindex(columns=list(PARCEL_COLUMNS)).assign(account_id=account)
    parcels["inside_city"] = parcels["inside_city"].astype("boolean").astype("Int64")
    scores = raw.melt("prop_id", score_cols, "factor", "points")
    scores["factor"] = scores["factor"].str.removeprefix("s_")
    flags = raw[["prop_id"]].assign(flag=raw["flags"].str.split(";")).explode("flag").dropna()
    funnel = pd.DataFrame(summary["funnel"])[["stage", "remaining", "removed"]]
    funnel.insert(0, "step", range(1, len(funnel) + 1))
    funnel.insert(2, "stage_label", [FUNNEL_LABELS.get(s, s) for s in funnel["stage"]])
    county = pd.DataFrame([{
        "county_name": summary["county"], "tax_year": summary["tax_year"],
        "parcels_loaded": len(raw), "parcels_scored": summary["scored"],
        "is_sample": int(bool(summary.get("sample")))}])
    tables = {"counties": county, "funnel": funnel, "parcels": parcels,
              "factor_scores": scores, "parcel_flags": flags}
    checks_path = out_dir / fips / "parcel_checks.csv"
    if checks_path.exists():
        checks = pd.read_csv(checks_path, dtype={"state_land_use": str})
        if "state_code_blank" not in checks and "state_land_use" in checks:  # check-roll's own file
            blank = checks["state_land_use"].fillna("").str.strip() == ""
            checks["state_code_blank"] = blank.astype(int)
        if absent := [c for c in ("rank", *CHECK_COLUMNS) if c not in checks]:
            raise BadInput(f"{checks_path}: missing columns {absent}")
        checks = checks[["rank", *CHECK_COLUMNS]]
        if sorted(checks["rank"]) != sorted(raw["rank"]):
            raise BadInput(f"{checks_path}: ranks don't match {csv}, so the checks could land on the wrong parcels")
        tables["parcel_checks"] = raw[["rank", "prop_id"]].merge(checks, on="rank").drop(columns="rank")
    for t in tables.values():
        t.insert(0, "county_fips", fips)
    left_out = [c for c in raw if c not in needed and c not in OPTIONAL]
    return {"tables": tables, "left_out": left_out}


def build(fips_list: list[str], out_dir: Path, csv_name: str, db: Path) -> None:
    cfg = yaml.safe_load((REPO / "config.yaml").read_text(encoding="utf-8"))
    weights = cfg["scoring"]["weights"]
    # read and check every county before touching the old database
    counties = {f: read_county(f, out_dir, csv_name, list(weights)) for f in fips_list}
    if len({int(c["tables"]["counties"]["is_sample"].iloc[0]) for c in counties.values()}) > 1:
        raise BadInput("don't mix made-up and real counties in one database")

    glossary = {f: re.sub(r"\s*\(D\d+(/D\d+)*\)", "", m)
                for f, m in cfg["ui"]["flag_glossary"].items()}
    seen = {f for c in counties.values() for f in c["tables"]["parcel_flags"]["flag"]}
    shared = {
        "factors": pd.DataFrame([(f, FACTOR_LABELS.get(f, f), w) for f, w in weights.items()],
                                columns=["factor", "factor_label", "max_points"]),
        "flag_meanings": pd.DataFrame([(f, glossary.get(f)) for f in sorted(seen | set(glossary))],
                                      columns=["flag", "meaning"]),
    }
    db.parent.mkdir(parents=True, exist_ok=True)
    db.unlink(missing_ok=True)
    con = sqlite3.connect(db)
    try:
        con.execute("PRAGMA foreign_keys = ON")
        con.executescript(SCHEMA)
        for name, t in shared.items():
            t.to_sql(name, con, if_exists="append", index=False)
        for fips, c in counties.items():
            for name, t in c["tables"].items():
                t.to_sql(name, con, if_exists="append", index=False)
            row = c["tables"]["counties"].iloc[0]
            print(f"{row.county_name}: {row.parcels_loaded} parcels loaded")
            p = c["tables"]["parcels"]
            if extra := int((p["prop_id"] != p["account_id"]).sum()):
                print(f"  {extra} share a property ID with another shape. Each keeps its own row; "
                      "count account_id for tax accounts")
            if row.parcels_loaded != row.parcels_scored:
                print(f"  WARNING: {fips} scored {row.parcels_scored} parcels but this file has "
                      f"{row.parcels_loaded}. Averages and shares describe only the loaded ones.")
            if c["left_out"]:
                print(f"  left out: {', '.join(c['left_out'])}")
        con.commit()
    finally:
        con.close()
    print(f"wrote {db}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("fips", nargs="+", help="county FIPS codes to load")
    ap.add_argument("--out-dir", type=Path, default=Path("out"))
    ap.add_argument("--csv-name", default="parcels_public.csv")
    ap.add_argument("--db", type=Path, default=Path("out/analysis/land.db"))
    a = ap.parse_args()
    try:
        build(a.fips, a.out_dir, a.csv_name, a.db)
    except BadInput as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
