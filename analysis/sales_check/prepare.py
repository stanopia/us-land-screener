"""Download the two test counties' parcels and sales, and set up a workspace for each.

Everything lands in data/sales_check/ (gitignored): the parcel files hold owner names.
The workspace config is the repo's own config.yaml with only the parcel source changed,
so the weights and thresholds under test are the published ones.

    uv run python analysis/sales_check/prepare.py
"""

from __future__ import annotations

import copy
from pathlib import Path

import pandas as pd
import yaml

from parcels import config, fetch

REPO = Path(__file__).resolve().parents[2]
WORK = REPO / "data" / "sales_check"
STAMP_TO_PRICE = 500  # NC excise tax is $2 per $1,000 of price

COUNTIES = {
    "37101": {
        "url": "https://services.arcgis.com/rD2ylXRs80UroD90/arcgis/rest/services/"
               "Johnston_County_NC_Parcels_2020/FeatureServer/0/query",
        "fields": ["TAG", "NAME1", "STATE", "DEEDBOOK", "DEEDPAGE", "CALC_ACRG", "MARKET_VAL",
                   "LAND_VALUE", "BUILD_VALU", "OTHR_VALU", "SALES_PRIC", "SALES_DATE", "QUALIFIED"],
        "tax_year": 2023,
    },
    "37021": {
        "url": "https://services.arcgis.com/zTM0LZtJeE1HzO09/arcgis/rest/services/"
               "Buncombe_County_Parcel_Snapshot_from_2019/FeatureServer/0/query",
        "fields": ["PIN", "Owner", "State", "DeedBook", "DeedPage", "Acreage", "TotalMarke",
                   "LandValue", "BuildingVa", "Stamps", "DeedDate", "Instrument", "Reason"],
        "tax_year": 2019,
    },
}


def johnston(g):
    """Common columns for Johnston: published price, date and qualification code."""
    return g.assign(
        prop_id=g["TAG"].str.strip(), owner_name=g["NAME1"], mail_state=g["STATE"].str.strip(),
        mkt_value=g["MARKET_VAL"], land_value=g["LAND_VALUE"],
        imp_value=g["BUILD_VALU"] + g["OTHR_VALU"], legal_acres=g["CALC_ACRG"],
        price=g["SALES_PRIC"].astype(float),
        sale_date=pd.to_datetime(g["SALES_DATE"], unit="ms", errors="coerce"),
        deed=g["DEEDBOOK"].str.strip() + "/" + g["DEEDPAGE"].str.strip(),
        usable=g["QUALIFIED"].str.strip().eq("Q"), multi=g["QUALIFIED"].str.strip().eq("A"))


def buncombe(g):
    """Common columns for Buncombe: price from excise stamps, warranty deeds only."""
    ok = g["Instrument"].str.strip().isin(["WDT", "SWD"]) & g["Reason"].fillna("").str.strip().eq("")
    return g.assign(
        prop_id=g["PIN"].str.strip(), owner_name=g["Owner"], mail_state=g["State"].str.strip(),
        mkt_value=g["TotalMarke"], land_value=g["LandValue"], imp_value=g["BuildingVa"],
        legal_acres=g["Acreage"], price=g["Stamps"].astype(float) * STAMP_TO_PRICE,
        sale_date=pd.to_datetime(g["DeedDate"], format="%Y%m%d", errors="coerce"),
        deed=g["DeedBook"].str.strip() + "/" + g["DeedPage"].str.strip(), usable=ok, multi=False)


SHAPE = {"37101": johnston, "37021": buncombe}
PARCEL_COLS = ["prop_id", "owner_name", "mail_state", "mkt_value", "land_value", "imp_value",
               "legal_acres"]
SALE_COLS = ["prop_id", "price", "sale_date", "deed", "usable", "multi", "legal_acres"]


def workspace_config(tax_year: int) -> dict:
    cfg = copy.deepcopy(yaml.safe_load((REPO / "config.yaml").read_text(encoding="utf-8")))
    cfg["parcels"]["source"] = "file"
    fm = cfg["field_map"]["file"]
    fm.update({c: c for c in PARCEL_COLS})
    fm["tax_year"] = {"value": tax_year}
    return cfg


def main() -> None:
    base = config.load_config(REPO / "config.yaml")
    sess = fetch._session(base)
    for fips, c in COUNTIES.items():
        root = WORK / fips
        g = fetch.arcgis_fetch_where(sess, c["url"], "1=1", c["fields"], "FID", 2000, 120, 3, 3)
        g = SHAPE[fips](g)
        g = g[g["prop_id"].ne("") & g.geometry.notna()]
        dest = root / "data" / "raw" / fips / "parcels"
        dest.mkdir(parents=True, exist_ok=True)
        g[[*PARCEL_COLS, "geometry"]].to_file(dest / "parcels.gpkg", driver="GPKG")
        g[SALE_COLS].to_parquet(root / "sales.parquet")
        (root / "config.yaml").write_text(yaml.safe_dump(workspace_config(c["tax_year"]), sort_keys=False), encoding="utf-8")
        print(f"{fips}: {len(g):,} parcels")
        print(f"  next: uv run parcels --root {root} --config {root / 'config.yaml'} run --county {fips}")


if __name__ == "__main__":
    main()
