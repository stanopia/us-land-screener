"""Was high-scoring land developed more often? The tests set out in METHOD.md.

Reads each county's old scored parcels and current parcels from data/outcome_check/ and
prints totals only, never a single parcel.

    uv run python analysis/outcome_check/outcomes.py
"""

from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "sales_check"))
from evaluate import LAND, cluster_draws, ranks, with_cells  # noqa: E402

WORK = HERE.parents[1] / "data" / "outcome_check"
COUNTIES = {"48257": "Kaufman", "37101": "Johnston", "37021": "Buncombe"}
FACTORS = [*LAND, "s_owner", "s_value"]
SEED, DRAWS, WEIGHT_DRAWS = 20270101, 2000, 10000
LOT_ACRES, MIN_LOTS, MANY_LOTS, MIN_BUILDING = 5, 5, 10, 100_000
SQM_PER_ACRE = 4046.8564224


# --- pure helpers (tested) ----------------------------------------------------


def auc(x, y):
    """Chance that a developed parcel (y true) outscores an undeveloped one; ties count half."""
    y = np.asarray(y, dtype=bool)
    n1, n0 = y.sum(), (~y).sum()
    if not n1 or not n0:
        return float("nan")
    return float((ranks(x)[y].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def auc_within(x, y, groups):
    """The same chance, comparing only parcels in the same group."""
    x, y, groups = np.asarray(x), np.asarray(y, dtype=bool), np.asarray(groups)
    won = pairs = 0.0
    for g in np.unique(groups):
        m = groups == g
        n = float(y[m].sum() * (~y[m]).sum())
        if n:
            won, pairs = won + n * auc(x[m], y[m]), pairs + n
    return won / pairs if pairs else float("nan")


def interval(stat, d, draws=DRAWS):
    """[estimate, low, high]: a 95% range from resampling map squares."""
    rng = np.random.default_rng(SEED)
    vals = [stat(d.iloc[i]) for i in cluster_draws(d["cell"].to_numpy(), rng, draws)]
    lo, hi = np.nanpercentile(vals, [2.5, 97.5])
    return [round(float(v), 3) for v in (stat(d), lo, hi)]


def random_weights(rng, draws, k):
    """Sets of k weights adding to 100, every set equally likely."""
    return rng.dirichlet(np.ones(k), draws) * 100


def points_inside(old, new):
    """For each old parcel, the lots and building value of `new` parcels with a point inside it."""
    import geopandas as gpd

    pts = gpd.GeoDataFrame({"lot": new.geometry.area.to_numpy() / SQM_PER_ACRE <= LOT_ACRES,
                            "building": new["building"].to_numpy()},
                           geometry=new.geometry.representative_point().to_numpy(), crs=new.crs)
    hit = gpd.sjoin(pts, old[["prop_id", "geometry"]], predicate="within")
    return hit.groupby("prop_id").agg(lots=("lot", "sum"), building=("building", "sum"),
                                      pieces=("lot", "size")).reindex(old["prop_id"]).fillna(0)


# --- data ---------------------------------------------------------------------


def load(fips):
    """Old scored parcels with what stands there today."""
    import geopandas as gpd

    root = WORK / fips
    d = gpd.read_parquet(root / "data" / "interim" / fips / "scored.parquet")
    return with_cells(add_outcomes(d, root, fips))


def add_outcomes(d, root, fips):
    import geopandas as gpd

    now = gpd.read_parquet(root / "now.parquet")
    now = now[now.geometry.notna() & ~now.geometry.is_empty].to_crs(d.crs)
    now["geometry"] = now.geometry.make_valid()
    now["building"] = now["improvval"].astype(float).fillna(0)
    now = now[~now.geometry.normalize().duplicated()]  # stacked copies (condos) are one lot
    then = gpd.read_parquet(root / "data" / "interim" / fips / "parcels_clean.parquet").to_crs(d.crs)
    then["building"] = then["imp_value"].fillna(0)
    a, b = points_inside(d, now), points_inside(d, then)
    d = d.reset_index(drop=True)
    d["new_lots"] = (a["lots"] - b["lots"]).to_numpy()
    d["found"] = (a["pieces"] > 0).to_numpy()
    d["lots"] = d["new_lots"] >= MIN_LOTS
    d["many_lots"] = d["new_lots"] >= MANY_LOTS
    d["built"] = (a["building"] - b["building"]).to_numpy() >= MIN_BUILDING
    return d


def measures(d):
    d = d.copy()
    d["land"] = d[LAND].sum(axis=1)
    top = d[FACTORS].max()
    d["equal"] = (d[FACTORS] / top.where(top > 0, 1)).sum(axis=1)
    d["near_city"] = -d["dist_city_mi"]
    d["size"] = d["gis_acres"]
    d["size_group"] = np.minimum((d["gis_acres"].rank(pct=True) * 5).astype(int), 4)
    return d


def rate_gap(d):
    """Share turned into lots in the top tenth of scores over the share in the rest."""
    top = d["score"].rank(pct=True, method="first") > 0.9
    rest = d.loc[~top, "lots"].mean()
    return d.loc[top, "lots"].mean() / rest if rest else float("nan")


def run(fips):
    from parcels import config

    d = measures(load(fips))
    on = lambda col, y="lots": lambda x: auc(x[col], x[y])  # noqa: E731
    r = {"county": COUNTIES[fips], "scored": len(d), "map_squares": int(d["cell"].nunique()),
         "turned_into_lots": int(d["lots"].sum()), "built_on": int(d["built"].sum()),
         "not_found_today": int((~d["found"]).sum())}
    r["main"] = interval(on("score"), d)
    r["rivals"] = {k: interval(on(k), d) for k in ("near_city", "land", "equal", "size")}
    r["beats_near_city_by"] = interval(
        lambda x: auc(x["score"], x["lots"]) - auc(x["near_city"], x["lots"]), d)
    r["factors"] = {k: interval(on(k), d) for k in FACTORS if d[k].nunique() > 1}

    top = d["rank"] <= 50
    tenth = d["score"].rank(pct=True, method="first") > 0.9
    groups = {**{g: d["grade"] == g for g in "ABC"}, "top 50": top, "top tenth": tenth,
              "the rest": ~tenth, "all": d["rank"] > 0}
    r["shares"] = {k: [int(m.sum()), int(d.loc[m, "lots"].sum()), int(d.loc[m, "built"].sum())]
                   for k, m in groups.items()}
    r["top_tenth_over_rest"] = interval(rate_gap, d)

    w = config.load_config(WORK / fips / "config.yaml")["scoring"]["weights"]
    share = np.column_stack([d[f] / w[f[2:]] for f in FACTORS])
    draws = random_weights(np.random.default_rng(SEED), WEIGHT_DRAWS, len(FACTORS))
    got = np.array([auc(share @ x, d["lots"]) for x in draws])
    r["random_weights"] = {"middle": round(float(np.median(got)), 3),
                           "range": [round(float(v), 3) for v in np.percentile(got, [2.5, 97.5])],
                           "published_beats_pct": round(float((got < r["main"][0]).mean() * 100), 1)}
    outside = d[~d["inside_city"].astype(bool)]
    r["repeat"] = {
        "similar size": [int(d["lots"].sum()), *interval(lambda x: auc_within(x["score"], x["lots"], x["size_group"]), d)],
        "10 or more lots": [int(d["many_lots"].sum()), *interval(on("score", "many_lots"), d)],
        "outside city limits": [int(outside["lots"].sum()), *interval(on("score"), outside)],
        "built on": [int(d["built"].sum()), *interval(on("score", "built"), d)]}
    return r


def main():
    with ProcessPoolExecutor() as pool:
        out = list(pool.map(run, COUNTIES))
    (HERE / "results.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
