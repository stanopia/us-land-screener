"""Test the scores against real sales, as set out in METHOD.md.

Reads each county's scored parcels and sales from data/sales_check/ and prints totals only,
never a single parcel or sale.

    uv run python analysis/sales_check/evaluate.py
"""

from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
WORK = HERE.parents[1] / "data" / "sales_check"
LAND = ["s_flat", "s_road", "s_city", "s_growth", "s_shape", "s_wetlands", "s_soils", "s_canopy"]
SEED, DRAWS = 20261231, 4000
MIN_PRICE_PER_ACRE = 500
CELL_M = 5000
COUNTIES = {
    "37101": {"name": "Johnston", "since": "2019-01-01", "value_since": "2019-01-01"},
    "37021": {"name": "Buncombe", "since": "2014-01-01", "value_since": "2017-01-01"},
}


# --- pure helpers (tested) ----------------------------------------------------


def residual(y, controls):
    """What is left of y after a straight-line fit on the controls (plus a constant)."""
    x = np.column_stack([np.ones(len(y)), controls])
    return y - x @ np.linalg.lstsq(x, y, rcond=None)[0]


def ranks(a):
    """Average ranks, ties shared."""
    _, inv, n = np.unique(np.asarray(a, dtype=float), return_inverse=True, return_counts=True)
    return (np.cumsum(n) - (n - 1) / 2)[inv]


def controls(acres, years, rank=True):
    """Acreage plus one column per sale year after the first."""
    size = ranks(acres) if rank else np.log(np.asarray(acres, dtype=float))
    years = np.asarray(years)
    dummies = (years[:, None] == np.unique(years)[1:]).astype(float)
    return np.column_stack([size, dummies])


def partial_rank_corr(x, y, acres, years):
    """Rank correlation of x and y once acreage and sale year are accounted for."""
    c = controls(acres, years)
    rx, ry = residual(ranks(x), c), residual(ranks(y), c)
    if rx @ rx < 1e-9 * len(rx) ** 3:  # x says nothing beyond acreage and year
        return float("nan")
    return float(rx @ ry / np.sqrt((rx @ rx) * (ry @ ry)))


def cluster_draws(cells, rng, draws):
    """Row positions for each resample: whole map squares, drawn with replacement."""
    groups = [np.flatnonzero(cells == c) for c in np.unique(cells)]
    for _ in range(draws):
        yield np.concatenate([groups[i] for i in rng.integers(0, len(groups), len(groups))])


def interval(stat, df, draws=DRAWS):
    """(estimate, low, high): a 95% range from resampling map squares."""
    rng = np.random.default_rng(SEED)
    vals = [stat(df.iloc[i]) for i in cluster_draws(df["cell"].to_numpy(), rng, draws)]
    lo, hi = np.nanpercentile(vals, [2.5, 97.5])
    return [round(float(v), 3) for v in (stat(df), lo, hi)]


def corr_on(col):
    return lambda d: partial_rank_corr(d[col], d["ppa"], d["acres"], d["year"])


def third_ratio(d, col="land"):
    """Price per acre in the top third of `col` over the bottom third, size and year adjusted."""
    cut = d[col].rank(pct=True, method="first").to_numpy()
    top, mid = (cut > 2 / 3).astype(float), ((cut > 1 / 3) & (cut <= 2 / 3)).astype(float)
    x = np.column_stack([np.ones(len(d)), top, mid, controls(d["acres"], d["year"], rank=False)])
    return float(np.exp(np.linalg.lstsq(x, np.log(d["ppa"].to_numpy()), rcond=None)[0][1]))


def value_effect(d):
    """Percent change in price per 1% change in the parcel's ratio to its neighbours' value."""
    x = np.column_stack([np.ones(len(d)), np.log(d["value_ratio"]), np.log(d["comp_median_vpa"]),
                         controls(d["acres"], d["year"], rank=False)])
    return float(np.linalg.lstsq(x, np.log(d["ppa"].to_numpy()), rcond=None)[0][1])


def nonneg_fit(x, y, steps=3000):
    """Least squares with no negative weights (projected gradient)."""
    w = np.zeros(x.shape[1])
    gram, xy = x.T @ x, x.T @ y
    step = 1 / max(np.linalg.eigvalsh(gram)[-1], 1e-9)
    for _ in range(steps):
        w = np.maximum(0, w - step * (gram @ w - xy))
    return w


def held_out_fit(d, folds=5):
    """Fit weights on some map squares, score the others; returns the held-out scores."""
    rng = np.random.default_rng(SEED)
    cells = np.unique(d["cell"])
    fold = dict(zip(rng.permutation(cells), np.arange(len(cells)) % folds))
    f = d["cell"].map(fold).to_numpy()
    x, y = d[LAND].to_numpy(), np.log(d["ppa"].to_numpy())
    c = controls(d["acres"], d["year"], rank=False)
    out = np.zeros(len(d))
    for k in range(folds):
        tr = f != k
        rx = np.column_stack([residual(x[tr, j], c[tr]) for j in range(x.shape[1])])
        out[~tr] = x[~tr] @ nonneg_fit(rx, residual(y[tr], c[tr]))
    return out


# --- data ---------------------------------------------------------------------


def with_cells(d):
    p = d.geometry.representative_point()
    return d.assign(cell=(p.x // CELL_M).astype(int).astype(str) + "_"
                    + (p.y // CELL_M).astype(int).astype(str))


def link(scored, sales, since):
    """Scored parcels with one usable single-parcel sale each, plus the count at each step."""
    on_deed = sales.groupby("deed")["prop_id"].transform("size")
    s = sales[~sales["prop_id"].duplicated(keep=False)]
    step = {"scored": len(scored)}
    m = scored.merge(s[["prop_id", "price", "sale_date", "deed", "usable"]], on="prop_id")
    m = m[(m["price"] > 0) & (m["sale_date"] >= since)]
    step["priced since start date"] = len(m)
    m = m[m["usable"]]
    step["market sale"] = len(m)
    m = m[m["deed"].map(dict(zip(sales["deed"], on_deed))) == 1]
    step["one parcel on the deed"] = len(m)
    m = m.assign(ppa=m["price"] / m["gis_acres"], acres=m["gis_acres"], year=m["sale_date"].dt.year)
    m = m[m["ppa"] >= MIN_PRICE_PER_ACRE]
    step["price at least $500 an acre"] = len(m)
    return m, step


def multi_parcel(scored, sales, since):
    """Code A deeds: total price over all acres on the deed, one row per deed."""
    a = sales[sales["multi"] & (sales["price"] > 0) & (sales["sale_date"] >= since)]
    deeds = a.groupby("deed").agg(price=("price", "max"), same=("price", "nunique"),
                                  acres_all=("legal_acres", "sum"), sale_date=("sale_date", "max"))
    deeds = deeds[deeds["same"] == 1]
    m = scored.merge(a[["prop_id", "deed"]], on="prop_id").merge(deeds, on="deed")
    m = m.sort_values(["gis_acres", "prop_id"], ascending=[False, True]).drop_duplicates("deed")
    m = m.assign(ppa=m["price"] / m["acres_all"], acres=m["acres_all"], year=m["sale_date"].dt.year)
    return m[m["ppa"] >= MIN_PRICE_PER_ACRE]


def add_scores(d):
    d = with_cells(d)
    d["land"] = d[LAND].sum(axis=1)
    full = d[LAND].max()  # equal weights: each factor as a share of its own best
    d["equal"] = (d[LAND] / full.where(full > 0, 1)).sum(axis=1)
    d["near_city"] = -d["dist_city_mi"]
    return d


def run(fips, c):
    import geopandas as gpd

    scored = gpd.read_parquet(WORK / fips / "data" / "interim" / fips / "scored.parquet")
    sales = pd.read_parquet(WORK / fips / "sales.parquet")
    m, steps = link(scored, sales, c["since"])
    d = add_scores(m)
    r = {"county": c["name"], "steps": steps, "map_squares": int(d["cell"].nunique()),
         "median_price_per_acre": round(float(d["ppa"].median())),
         "grades": d["grade"].value_counts().to_dict()}
    r["main"] = interval(corr_on("land"), d)
    r["top_vs_bottom_third"] = interval(third_ratio, d)
    r["rivals"] = {k: interval(corr_on(k), d) for k in ("score", "near_city", "equal", "value_per_acre")}
    r["factors"] = {k: interval(corr_on(k), d) for k in [*LAND, "s_value"] if d[k].nunique() > 1}
    r["held_out_fitted_weights"] = interval(corr_on("fit"), d.assign(fit=held_out_fit(d)))

    v = d[(d["sale_date"] >= c["value_since"]) & d["value_ratio"].notna() & ~d["value_suspect"]]
    r["value"] = {"n": len(v), "ratio_effect": interval(value_effect, v)}
    low = v[v["value_ratio"] < 1]
    r["value"]["below_neighbours"] = {"n": len(low), "ratio_effect": interval(value_effect, low)}

    p = d["ppa"]
    checks = {"since 2021": d[d["year"] >= 2021], "middle 90% of prices": d[p.between(*p.quantile([.05, .95]))]}
    r["repeat"] = {k: [len(x), *interval(corr_on("land"), x)] for k, x in checks.items() if len(x) >= 30}
    big = d["nearest_city"].value_counts()
    same = d[d["nearest_city"].isin(big[big >= 8].index)]

    def within_city(x):
        g = pd.get_dummies(x["nearest_city"]).to_numpy(dtype=float)[:, 1:]
        k = np.column_stack([controls(x["acres"], x["year"]), g])
        a, b = residual(ranks(x["land"]), k), residual(ranks(x["ppa"]), k)
        return float(a @ b / np.sqrt((a @ a) * (b @ b)))

    r["repeat"]["same nearest city"] = [len(same), *interval(within_city, same)]
    extra = multi_parcel(scored, sales, c["since"])
    if len(extra):
        both = add_scores(pd.concat([m, extra], ignore_index=True))
        r["repeat"]["with multi-parcel deeds"] = [len(both), *interval(corr_on("land"), both)]
    return r


def main():
    with ProcessPoolExecutor() as pool:
        out = list(pool.map(run, COUNTIES, COUNTIES.values()))
    (HERE / "results.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
