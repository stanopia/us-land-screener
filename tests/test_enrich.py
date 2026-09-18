"""M3 offline tests for the pure enrich helpers (D7/D8/D13, shape)."""

from __future__ import annotations

import geopandas as gpd
import pandas as pd
from shapely.geometry import box

from parcels import enrich


def test_growth_series_zero_and_null_base_flagged():
    tg = pd.Series(["A", "B", "C", "D"])
    base = {"A": 100.0, "B": 0.0, "C": None, "D": 200.0}
    current = {"A": 125.0, "B": 50.0, "C": 60.0, "D": None}
    pct, no_base = enrich.growth_series(tg, base, current)
    # A: +25%; B: zero base -> 0 + flag; C: null base -> 0 + flag; D: null current -> 0 + flag
    assert pct.tolist() == [25.0, 0.0, 0.0, 0.0]
    assert no_base.tolist() == [False, True, True, True]


def test_owner_signal_d7_d13():
    cfg = {"owner": {"date_acq_usable": False}}
    df = pd.DataFrame({"mail_state": ["TX", "CA", None, "  "]})
    out_of_state, hold_years, no_mail, no_acq = enrich.owner_signal(df, cfg)
    assert out_of_state.tolist() == [False, True, False, False]  # null/blank not out-of-state
    assert no_mail.tolist() == [False, False, True, True]  # null/blank -> no_mail_state (D7)
    assert bool((hold_years == 0).all()) and bool(no_acq.all())  # D13: hold 0 + no_acq_date all


def test_polsby_popper_square():
    g = gpd.GeoDataFrame(geometry=[box(0, 0, 100, 100)], crs=32138)
    pp = enrich.polsby_popper(g)
    assert abs(pp.iloc[0] - 3.14159265 / 4) < 0.01  # square -> pi/4 ~= 0.785


def test_merge_flags_sorted_and_deduped():
    existing = pd.Series(["imp_zero_fallback", "", "no_acq_date"])
    mask = pd.Series([True, True, False])
    out = enrich.merge_flags(existing, [(mask, "no_acq_date")])
    assert out == ["imp_zero_fallback;no_acq_date", "no_acq_date", "no_acq_date"]
