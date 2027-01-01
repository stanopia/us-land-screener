"""Set up the development test: old parcels to score, and today's parcels to compare them with.

Everything lands in data/outcome_check/ (gitignored): the parcel files hold owner names.
Scores are built only from data dated at or before each county's starting point, so the
score can't see what it is being tested on. Weights and thresholds are the published ones.

    uv run python analysis/outcome_check/setup_data.py 48257   # or 37101 or 37021; all by default

North Carolina's server can take an hour per county.
"""

from __future__ import annotations

import csv
import io as stdio
import json
import sys
import zipfile
from pathlib import Path

import pandas as pd
import requests
import yaml

from parcels import config, fetch, io

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "analysis" / "sales_check"))
import prepare as sales_prepare  # noqa: E402  (the same two old parcel files)

WORK = REPO / "data" / "outcome_check"
TIGER = "https://www2.census.gov/geo/tiger/TIGER{y}"
ACS = "https://www2.census.gov/programs-surveys/acs/summary_file/{y}/data/5_year_seq_by_state/{st}/Tracts_Block_Groups_Only/"
ACS_SEQ = {2016: 3, 2019: 2}   # which file of each release holds total population (B01003)
ACS_COLUMN = 129               # its position there, from the Census lookup table
ACS_SPAN = (2016, 2019)        # a 3-year window like the published one, ended before both starts

TXGIO = "https://data.geographic.texas.gov/{id}/resources/stratmap{yy}-landparcels_{{fips}}_lp.zip"
TEXAS = {"old": TXGIO.format(id="2679b514-bb7b-409f-97f3-ee3879f34448", yy=19),
         "now": TXGIO.format(id="1d33dafb-6e9c-40ac-887d-f4577909ed9b", yy=26), "tax_year": 2019}
NC_POINTS = "https://services.nconemap.gov/secure/rest/services/NC1Map_Parcels/FeatureServer/0/query"
SQM_PER_ACRE = 4046.8564224
STATE_FILES = {"37": ("NorthCarolina", "nc"), "48": ("Texas", "tx")}

COUNTIES = {  # map_year: newest Census road and city maps not newer than the old parcel file
    "48257": {"map_year": 2019, "canopy_year": 2019},
    "37101": {"map_year": 2022, "canopy_year": 2021},
    "37021": {"map_year": 2019, "canopy_year": 2019},
}


def old_data_config(fips: str) -> dict:
    """The published config with each dated source moved back to the starting point."""
    c = COUNTIES[fips]
    cfg = sales_prepare.workspace_config(sales_prepare.COUNTIES.get(fips, TEXAS)["tax_year"])
    f, y = cfg["fetch"], c["map_year"]
    base = TIGER.format(y=y)
    f["tiger_roads"].update(url_template=f"{base}/ROADS/tl_{y}_{{fips}}_roads.zip", vintage=y)
    f["tiger_places"].update(url_template=f"{base}/PLACE/tl_{y}_{{state}}_place.zip", vintage=y)
    f["tiger_tracts"].update(  # 2010 tract lines, which both population releases use
        url_template=f"{TIGER.format(y=2019)}/TRACT/tl_2019_{{state}}_tract.zip", vintage=2019)
    cy = c["canopy_year"]
    f["canopy"].update(coverage_id=f"mrlc_download__nlcd_tcc_conus_{cy}_v2021-4", year=cy,
                       out_name=f"nlcd_tcc_{cy}")
    cfg["acs"].update(vintage_base=ACS_SPAN[0], vintage_current=ACS_SPAN[1])
    return cfg


def tract_population(year: int, fips: str) -> dict:
    """{tract: people} from the older Census file layout, which the screener can't read."""
    state, st = STATE_FILES[fips[:2]]
    url = ACS.format(y=year, st=state)
    geo = requests.get(f"{url}g{year}5{st}.csv", timeout=300)
    geo.raise_for_status()
    want = f"14000US{fips}"
    rows = csv.reader(stdio.StringIO(geo.content.decode("latin-1")))
    tract = {r[4]: r[48].split("US")[1] for r in rows if r[48].startswith(want)}
    seq = f"{ACS_SEQ[year]:04d}"
    z = requests.get(f"{url}{year}5{st}{seq}000.zip", timeout=300)
    z.raise_for_status()
    with zipfile.ZipFile(stdio.BytesIO(z.content)) as zf:
        text = zf.read(f"e{year}5{st}{seq}000.txt").decode("latin-1")
    pop = {tract[r[5]]: float(r[ACS_COLUMN]) for r in csv.reader(stdio.StringIO(text)) if r[5] in tract}
    if len(pop) != len(tract) or not pop:
        raise ValueError(f"{year}: {len(pop)} of {len(tract)} tracts have a population")
    return pop


def texas_parcels(sess, base, fips, which, folder):
    """One year of the state's parcel map for a county."""
    import geopandas as gpd

    z = folder / f"{which}.zip"
    fetch._download(sess, TEXAS[which].format(fips=fips), z, base["fetch"]["timeout_s"], False)
    fetch._unzip(z, folder / which)
    return gpd.read_file(next((folder / which).rglob("*.gdb")))


def texas_old(g):
    """Common columns. The 2019 file reuses some IDs (such as 0), so repeats get a suffix."""
    pid = g["PROP_ID"].astype(str)
    nth = pid.groupby(pid).cumcount()
    return g.assign(
        prop_id=pid.where(nth == 0, pid + "-" + nth.astype(str)), owner_name=g["OWNER_NAME"],
        mail_state=g["MAIL_STAT"].str.strip(), mkt_value=g["MKT_VALUE"], land_value=g["LAND_VALUE"],
        imp_value=g["IMP_VALUE"], legal_acres=g["LEGAL_AREA"])


def texas_roads(sess, cfg, root, fips, bbox) -> None:
    """Today's state highways (the published source, and highways rarely move) with the 2019
    Census streets, so a street built for a later subdivision can't count as road frontage."""
    import geopandas as gpd

    folder = io.resolve_path(root, cfg["raw"]["roads"]["dir"])
    fetch._fetch_roads(sess, cfg, root, fips, bbox, cfg["fetch"]["timeout_s"], True)
    shp = folder / "roads.shp"
    rd = gpd.read_file(shp)
    rd = rd[rd["HSYS"].isin(cfg["roads"]["sources"]["txdot"]["major_values"])]
    fetch._fetch_tiger(sess, cfg, root, fips, "tiger_roads", bbox, cfg["fetch"]["timeout_s"], True,
                       raw_key="roads")
    st = gpd.read_file(shp).to_crs(rd.crs)
    st = st[st["MTFCC"].isin(cfg["roads"]["sources"]["tiger"]["frontage_values"])]
    st = st.assign(HSYS="STREET", HWY=None)
    both = pd.concat([rd[["HSYS", "HWY", "geometry"]], st[["HSYS", "HWY", "geometry"]]], ignore_index=True)
    both.to_file(shp)
    print(f"{fips}: {len(rd):,} highway and {len(st):,} 2019 street segments", flush=True)


def current_lots(sess, base, fips, root):
    """Today's parcels as one point each, with acres and building value."""
    import geopandas as gpd

    if fips.startswith("48"):
        g = texas_parcels(sess, base, fips, "now", root / "download").to_crs(32138)
        g = g[g.geometry.notna() & ~g.geometry.is_empty]
        shape = g.geometry.make_valid()
        g = gpd.GeoDataFrame({"acres": shape.area / SQM_PER_ACRE, "building": g["IMP_VALUE"]},
                             geometry=shape.representative_point(), crs=g.crs)
    else:  # the state's point copy of the same parcels: its outlines time out
        nc = base["fetch"]["parcels_nc"]
        g = fetch.arcgis_fetch_where(sess, NC_POINTS, f"stcntyfips = '{fips}'", ["gisacres", "improvval"],
                                     nc["id_field"], nc["page_size"], 120, 5, 5)
        g = g[g.geometry.notna()].rename(columns={"gisacres": "acres", "improvval": "building"})
    g["building"] = g["building"].astype(float).fillna(0)
    g = g.sort_values("building", ascending=False, kind="stable")
    return g[~g.geometry.to_wkb().duplicated()][["acres", "building", "geometry"]]  # stacked = one lot


def prepare(fips: str) -> None:
    base = config.load_config(REPO / "config.yaml")
    sess = fetch._session(base)
    root = WORK / fips
    interim = root / "data" / "interim" / fips
    dest = root / "data" / "raw" / fips / "parcels"
    for d in (interim, dest):
        d.mkdir(parents=True, exist_ok=True)
    (root / "config.yaml").write_text(yaml.safe_dump(old_data_config(fips), sort_keys=False), encoding="utf-8")
    for y in ACS_SPAN:
        pop = tract_population(y, fips)
        (interim / f"acs_{y}.json").write_text(json.dumps({"vintage": y, "pop": pop}), encoding="utf-8")
        print(f"{fips}: {y} population for {len(pop)} tracts, {sum(pop.values()):,.0f} people", flush=True)

    texas = fips.startswith("48")
    if texas:
        g = texas_old(texas_parcels(sess, base, fips, "old", root / "download"))
    else:
        s = sales_prepare.COUNTIES[fips]
        g = fetch.arcgis_fetch_where(sess, s["url"], "1=1", s["fields"], "FID", 2000, 120, 3, 3)
        g = sales_prepare.SHAPE[fips](g)
    g = g[g["prop_id"].ne("") & g.geometry.notna()]
    g[[*sales_prepare.PARCEL_COLS, "geometry"]].to_file(dest / "parcels.gpkg", driver="GPKG")
    print(f"{fips}: {len(g):,} old parcels", flush=True)

    if texas:
        cfg, _ = config.resolve_county(config.load_config(root / "config.yaml"), fips, root)
        texas_roads(sess, cfg, root, fips, fetch._bbox_from_parcels(cfg, root)[0])
    now = current_lots(sess, base, fips, root)
    now.to_parquet(root / "now.parquet")
    print(f"{fips}: {len(now):,} current parcels\n"
          f"  next: uv run parcels --root {root} --config {root / 'config.yaml'} run --county {fips}")


if __name__ == "__main__":
    for f in sys.argv[1:] or COUNTIES:
        prepare(f)
