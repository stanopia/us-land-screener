"""roll_check: compare scored parcels with the county appraisal district's own roll (D42).

The state parcel file leaves the land-use code blank on many parcels, so the pipeline
infers "vacant" from a zero improvement value (D14). This optional check asks the
county's roll instead: is the land coded vacant/ag, does it list buildings, and when
was the last deed recorded? It writes its own file and NEVER feeds scoring, flags, or
any other output. Only the configured columns are read, so no owner name or address
leaves the zip. No network here (fetch.fetch_county_roll downloads the zip).
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pandas as pd

from . import io

CONFIRMED, REVIEW, NOT_FOUND = "confirmed", "review", "not_in_roll"
COLUMNS = ["rank", "prop_id", "grade", "score", "state_land_use", "county_land_use",
           "land_use_check", "review_reason", "county_improvement_value", "last_deed_date"]


def county_spec(cfg: dict, fips: str) -> dict | None:
    return cfg.get("county_rolls", {}).get("counties", {}).get(fips)


def _read_fixed(z: zipfile.ZipFile, suffix: str, columns: dict, encoding: str) -> pd.DataFrame:
    names = [n for n in z.namelist() if n.upper().endswith("_" + suffix.upper()) or n.upper() == suffix.upper()]
    if len(names) != 1:
        raise ValueError(f"county roll: expected one {suffix} in the zip, found {names}")
    with z.open(names[0]) as fh:
        return pd.read_fwf(fh, colspecs=[tuple(c) for c in columns.values()], names=list(columns),
                           header=None, dtype=str, encoding=encoding, keep_default_na=False)


def read_roll(zip_path: Path, layout: dict, year: int) -> tuple[pd.DataFrame, dict[str, str]]:
    """(one row per prop_id for `year`, {county code: state code}). The latest supplement wins."""
    with zipfile.ZipFile(zip_path) as z:
        props = _read_fixed(z, layout["property_file"], layout["property_columns"], layout["encoding"])
        codes = _read_fixed(z, layout["code_file"], layout["code_columns"], layout["encoding"])
    props = props[pd.to_numeric(props["year"], errors="coerce") == year].copy()
    if props.empty:
        raise ValueError(f"county roll has no {year} rows; check county_rolls year and layout")
    props["prop_id"] = props["prop_id"].str.lstrip("0")
    props["sup_num"] = pd.to_numeric(props["sup_num"], errors="coerce")
    props = props.sort_values(["prop_id", "sup_num"], kind="stable").drop_duplicates("prop_id", keep="last")
    out = pd.DataFrame({
        "prop_id": props["prop_id"],
        "county_land_use": [",".join(c for c in pair if c) for pair in zip(props["imp_code"], props["land_code"])],
        # an unreadable amount stays missing (never a silent 0)
        "county_improvement_value": pd.to_numeric(props["imp_hstd"], errors="coerce")
        + pd.to_numeric(props["imp_non_hstd"], errors="coerce"),
        "last_deed_date": pd.to_datetime(props["deed_date"], format=layout["date_format"],
                                         errors="coerce").dt.strftime("%Y-%m-%d"),
    })
    return out.reset_index(drop=True), dict(zip(codes["code"], codes["state_code"]))


def classify(county_codes, improvement, mkt_value, in_roll: bool, code_map: dict,
             use_codes, max_ratio: float) -> tuple[str, str]:
    """(land_use_check, review_reason). Confirmed = every county code maps to a vacant/ag
    state code AND the county's improvement value is a small share of market value."""
    if not in_roll:
        return NOT_FOUND, ""
    reasons = []
    codes = [c for c in str(county_codes).split(",") if c]
    if not codes:
        reasons.append("no_county_code")
    elif not all(code_map.get(c) in use_codes for c in codes):
        reasons.append("county_code_not_vacant")
    if pd.isna(improvement):
        reasons.append("no_county_improvement_value")
    elif improvement > max_ratio * (0 if pd.isna(mkt_value) else mkt_value):
        reasons.append("county_lists_buildings")
    return (REVIEW, ";".join(reasons)) if reasons else (CONFIRMED, "")


def build_checks(scored: pd.DataFrame, roll: pd.DataFrame, code_map: dict, cfg: dict) -> pd.DataFrame:
    """One row per scored parcel, by rank (pure)."""
    base = scored[["rank", "prop_id", "grade", "score", "stat_land_use", "mkt_value"]].copy()
    base["prop_id"] = base["prop_id"].astype(str)
    g = base.merge(roll, on="prop_id", how="left", validate="many_to_one", indicator="_in")
    ratio, use = cfg["county_rolls"]["max_imp_to_mkt_ratio"], set(cfg["filters"]["use_codes"])
    res = [classify(c, i, m, j == "both", code_map, use, ratio) for c, i, m, j in
           zip(g["county_land_use"], g["county_improvement_value"], g["mkt_value"], g["_in"])]
    g["land_use_check"] = [r[0] for r in res]
    g["review_reason"] = [r[1] for r in res]
    g["state_land_use"] = g["stat_land_use"].fillna("").astype(str).str.strip()
    g["score"] = g["score"].round(cfg["output"]["csv_decimals"])
    return g.sort_values("rank", kind="stable")[COLUMNS].reset_index(drop=True)


def run_check(cfg: dict, root: Path, fips: str, zip_path: Path) -> tuple[Path, pd.DataFrame]:
    sp = county_spec(cfg, fips)
    scored = io.read_geoparquet(io.resolve_path(root, cfg["interim"]["scored"]))
    years = set(scored["tax_year"].dropna().astype(int))
    if years != {sp["year"]}:
        raise ValueError(f"scored tax_year {sorted(years)} does not match the {sp['year']} county roll")
    roll, code_map = read_roll(zip_path, cfg["county_rolls"]["layouts"][sp["layout"]], sp["year"])
    table = build_checks(scored, roll, code_map, cfg)
    path = io.resolve_path(root, cfg["county_rolls"]["out"])
    path.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(path, index=False, lineterminator="\n")
    return path, table


def format_report(table: pd.DataFrame, cfg: dict, fips: str) -> list[str]:
    def counts(t):
        c = t["land_use_check"].value_counts()
        return ", ".join(f"{k} {int(c.get(k, 0))}" for k in (CONFIRMED, REVIEW, NOT_FOUND))
    top_n = cfg["ranking"]["top_n"]
    return [
        f"checked against {county_spec(cfg, fips)['label']}",
        f"  all scored parcels:      {counts(table)}",
        f"  blank state land use:    {counts(table[table['state_land_use'] == ''])}",
        f"  top {top_n}:                  {counts(table[table['rank'] <= top_n])}",
        f"  with a last deed date:   {int(table['last_deed_date'].notna().sum())} (a deed is not always a sale)",
    ]
