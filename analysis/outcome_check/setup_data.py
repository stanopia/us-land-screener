"""Set up the development test: old parcels to score, and today's parcels to compare them with.

Everything lands in data/outcome_check/ (gitignored): the parcel files hold owner names.
Scores are built only from data dated at or before each county's starting point, so the
score can't see what it is being tested on. Weights and thresholds are the published ones.

    uv run python analysis/outcome_check/setup_data.py 37101   # or 37021, or both
"""

from __future__ import annotations

import csv
import io as stdio
import json
import sys
import zipfile
from pathlib import Path

import requests
import yaml

from parcels import config, fetch

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "analysis" / "sales_check"))
import prepare as sales_prepare  # noqa: E402  (the same two old parcel files)

WORK = REPO / "data" / "outcome_check"
TIGER = "https://www2.census.gov/geo/tiger/TIGER{y}"
ACS = "https://www2.census.gov/programs-surveys/acs/summary_file/{y}/data/5_year_seq_by_state/{st}/Tracts_Block_Groups_Only/"
ACS_SEQ = {2016: 3, 2019: 2}   # which file of each release holds total population (B01003)
ACS_COLUMN = 129               # its position there, from the Census lookup table
ACS_SPAN = (2016, 2019)        # a 3-year window like the published one, ended before both starts

COUNTIES = {  # map_year: newest Census road and city maps not newer than the old parcel file
    "37101": {"map_year": 2022, "canopy_year": 2021},
    "37021": {"map_year": 2019, "canopy_year": 2019},
}


def old_data_config(fips: str) -> dict:
    """The published config with each dated source moved back to the starting point."""
    c = COUNTIES[fips]
    cfg = sales_prepare.workspace_config(sales_prepare.COUNTIES[fips]["tax_year"])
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
    url = ACS.format(y=year, st="NorthCarolina")
    geo = requests.get(f"{url}g{year}5nc.csv", timeout=300)
    geo.raise_for_status()
    want = f"14000US{fips}"
    rows = csv.reader(stdio.StringIO(geo.content.decode("latin-1")))
    tract = {r[4]: r[48].split("US")[1] for r in rows if r[48].startswith(want)}
    seq = f"{ACS_SEQ[year]:04d}"
    z = requests.get(f"{url}{year}5nc{seq}000.zip", timeout=300)
    z.raise_for_status()
    with zipfile.ZipFile(stdio.BytesIO(z.content)) as zf:
        text = zf.read(f"e{year}5nc{seq}000.txt").decode("latin-1")
    pop = {tract[r[5]]: float(r[ACS_COLUMN]) for r in csv.reader(stdio.StringIO(text)) if r[5] in tract}
    if len(pop) != len(tract) or not pop:
        raise ValueError(f"{year}: {len(pop)} of {len(tract)} tracts have a population")
    return pop


def prepare(fips: str) -> None:
    base = config.load_config(REPO / "config.yaml")
    sess = fetch._session(base)
    root, s = WORK / fips, sales_prepare.COUNTIES[fips]
    cfg = old_data_config(fips)
    interim = root / "data" / "interim" / fips
    dest = root / "data" / "raw" / fips / "parcels"
    for d in (interim, dest):
        d.mkdir(parents=True, exist_ok=True)
    (root / "config.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    for y in ACS_SPAN:
        pop = tract_population(y, fips)
        (interim / f"acs_{y}.json").write_text(json.dumps({"vintage": y, "pop": pop}), encoding="utf-8")
        print(f"{fips}: {y} population for {len(pop)} tracts, {sum(pop.values()):,.0f} people", flush=True)

    g = fetch.arcgis_fetch_where(sess, s["url"], "1=1", s["fields"], "FID", 2000, 120, 3, 3)
    g = sales_prepare.SHAPE[fips](g)
    g = g[g["prop_id"].ne("") & g.geometry.notna()]
    g[[*sales_prepare.PARCEL_COLS, "geometry"]].to_file(dest / "parcels.gpkg", driver="GPKG")
    print(f"{fips}: {len(g):,} old parcels", flush=True)

    nc = base["fetch"]["parcels_nc"]
    now = fetch.arcgis_fetch_where(
        sess, nc["query_url"], f"stcntyfips = '{fips}'",
        ["parno", "improvval", "landval", "gisacres", "structyear", "transfdate"],
        nc["id_field"], nc["page_size"], 120, 5, 5)
    now.to_parquet(root / "now.parquet")
    print(f"{fips}: {len(now):,} current parcels\n"
          f"  next: uv run parcels --root {root} --config {root / 'config.yaml'} run --county {fips}")


if __name__ == "__main__":
    for f in sys.argv[1:] or COUNTIES:
        prepare(f)
