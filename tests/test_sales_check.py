"""analysis/sales_check: the statistics find a real link, and don't invent one. Made-up data."""

import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box

SALES_CHECK = Path(__file__).resolve().parent.parent / "analysis" / "sales_check"
sys.path.insert(0, str(SALES_CHECK))

import evaluate as ev  # noqa: E402


def made_up(effect, n=600, seed=1):
    rng = np.random.default_rng(seed)
    d = pd.DataFrame({c: rng.uniform(0, 10, n) for c in ev.LAND})
    d["land"] = d[ev.LAND].sum(axis=1)
    d["acres"] = rng.uniform(10, 200, n)
    d["year"] = rng.integers(2019, 2023, n)
    d["cell"] = rng.integers(0, 60, n).astype(str)
    log_ppa = 9 + effect * d["land"] - 0.5 * np.log(d["acres"]) + 0.1 * (d["year"] - 2019)
    d["ppa"] = np.exp(log_ppa + rng.normal(0, 0.5, n))
    return d


def test_finds_a_real_link_and_not_a_missing_one():
    est, lo, _ = ev.interval(ev.corr_on("land"), made_up(0.1), draws=200)
    assert est > 0.5 and lo > 0
    est, lo, hi = ev.interval(ev.corr_on("land"), made_up(0.0), draws=200)
    assert abs(est) < 0.1 and lo < 0 < hi


def test_a_score_that_only_tracks_size_gets_no_credit():
    d = made_up(0.0)
    d["land"] = -d["acres"]
    assert abs(d["land"].rank().corr(d["ppa"].rank())) > 0.3
    assert np.isnan(ev.corr_on("land")(d))


def test_ranks_match_pandas_with_ties():
    a = np.array([3.0, 1, 3, 2, 2, 9])
    assert ev.ranks(a).tolist() == pd.Series(a).rank().tolist()


def test_value_effect_recovers_the_true_number():
    d = made_up(0.0)
    rng = np.random.default_rng(2)
    d["comp_median_vpa"] = rng.uniform(5000, 20000, len(d))
    d["value_ratio"] = rng.uniform(0.4, 1.5, len(d))
    noise = np.exp(rng.normal(0, 0.1, len(d)))
    d["ppa"] = d["comp_median_vpa"] * d["value_ratio"] ** 0.7 * noise
    assert ev.value_effect(d) == pytest.approx(0.7, abs=0.05)


def test_held_out_fit_does_not_flatter_noise():
    d = made_up(0.0)
    assert ev.corr_on("fit")(d.assign(fit=ev.held_out_fit(d))) < 0.15


def test_link_drops_shared_deeds_token_prices_and_early_sales():
    ids = list("abcdef")
    scored = gpd.GeoDataFrame({"prop_id": ids, "gis_acres": 10.0},
                              geometry=[box(i, 0, i + 1, 1) for i in range(6)])
    sales = pd.DataFrame({
        "prop_id": [*ids, "z"], "price": [1e5, 1e5, 1e5, 100, 0, 1e5, 1e5],
        "sale_date": pd.to_datetime(["2020-01-01"] * 5 + ["2010-01-01", "2020-01-01"]),
        "deed": ["1", "2", "3", "4", "5", "6", "2"],
        "usable": [True, True, False, True, True, True, True]})
    m, steps = ev.link(scored, sales, "2019-01-01")
    assert m["prop_id"].tolist() == ["a"]
    assert list(steps.values()) == [6, 4, 3, 2, 1]
