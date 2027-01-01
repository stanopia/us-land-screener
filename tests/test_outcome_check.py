"""analysis/outcome_check: the development and weight tests measure what they say. Made-up data."""

import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box

CHECK = Path(__file__).resolve().parent.parent / "analysis" / "outcome_check"
sys.path.insert(0, str(CHECK))

import outcomes as oc  # noqa: E402
import weight_test as wt  # noqa: E402


def test_auc_is_perfect_reversed_or_a_coin_flip():
    y = [False, False, True, True]
    assert oc.auc([1, 2, 3, 4], y) == 1
    assert oc.auc([4, 3, 2, 1], y) == 0
    assert oc.auc([5, 5, 5, 5], y) == 0.5
    assert np.isnan(oc.auc([1, 2], [True, True]))


def test_comparing_similar_sizes_removes_a_size_effect():
    rng = np.random.default_rng(3)
    group = np.repeat(np.arange(5), 800)
    score = group + rng.uniform(0, 1, 4000)          # score only says which size group
    y = rng.uniform(0, 1, 4000) < 0.05 + 0.1 * group  # bigger land develops more
    assert oc.auc(score, y) > 0.6
    assert oc.auc_within(score, y, group) == pytest.approx(0.5, abs=0.05)


def test_range_covers_half_when_the_score_says_nothing():
    rng = np.random.default_rng(4)
    d = pd.DataFrame({"s": rng.uniform(size=1500), "y": rng.uniform(size=1500) < 0.05,
                      "cell": rng.integers(0, 80, 1500).astype(str)})
    _, lo, hi = oc.interval(lambda x: oc.auc(x["s"], x["y"]), d, draws=200)
    assert lo < 0.5 < hi


def points(boxes, building):
    g = gpd.GeoSeries(boxes, crs=32138)
    return gpd.GeoDataFrame({"acres": g.area / oc.SQM_PER_ACRE, "building": building},
                            geometry=g.representative_point())


def write_county(tmp_path, old, now):
    fips = "99001"
    interim = tmp_path / "data" / "interim" / fips
    interim.mkdir(parents=True)
    old.assign(imp_value=0.0).to_parquet(interim / "parcels_clean.parquet")
    now.to_parquet(tmp_path / "now.parquet")
    return fips


def test_lots_are_counted_only_where_they_are_new(tmp_path):
    split, same = box(0, 0, 400, 400), box(1000, 0, 1400, 400)
    old = gpd.GeoDataFrame({"prop_id": ["split", "same"]}, geometry=[split, same], crs=32138)
    lots = [box(x, y, x + 100, y + 100) for x in range(0, 400, 100) for y in range(0, 400, 100)]
    now = points([*lots, same], [50_000.0] * 16 + [0.0])
    fips = write_county(tmp_path, old, now)
    d = oc.add_outcomes(old.copy(), tmp_path, fips).set_index("prop_id")
    assert d["new_lots"].to_dict() == {"split": 16, "same": 0}
    assert d["lots"].to_dict() == {"split": True, "same": False}
    assert d["built"].to_dict() == {"split": True, "same": False}


def test_weights_add_to_100_and_small_changes_stay_small():
    rng = np.random.default_rng(5)
    base = np.array([60.0, 30, 10])
    w = wt.nudged(rng, base, 0.25, 500)
    assert np.allclose(w.sum(axis=1), 100)
    assert np.allclose(oc.random_weights(rng, 500, 3).sum(axis=1), 100)
    assert (np.abs(w / base - 1) < 0.7).all()


def test_rankings_hold_when_factors_agree_and_move_when_they_do_not():
    rng = np.random.default_rng(6)
    base, acres = np.array([50.0, 50]), rng.uniform(10, 200, 1000)
    a, b = rng.uniform(size=1000), rng.uniform(size=1000)
    w = oc.random_weights(rng, 200, 2)
    agree = wt.compare(np.column_stack([a, a]), acres, base, w)
    differ = wt.compare(np.column_stack([a, b]), acres, base, w)
    assert agree["top50_kept"] == [50, 50, 50] and agree["always_near_top"] == 50
    assert differ["top50_kept"][0] < 45
