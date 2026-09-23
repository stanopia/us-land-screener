"""M4 criterion 8: a null acquisition date scores hold = 0, sets no_acq_date,
and still yields a computed total.

This flows the D13 owner signal (date_acq_usable false) through merge_flags and
score_all exactly as run_enrich -> run_score does, so the flag and the finite
total are checked end to end, not just on the pure s_owner helper.
"""

from __future__ import annotations

import pandas as pd

from parcels import enrich, scoring


def test_null_acq_hold_zero_flag_and_total(scoring_cfg):
    # one out-of-state parcel; date_acq is unusable (D13) for the whole dataset
    df = pd.DataFrame({"mail_state": ["CA"]})
    oos, hold, no_mail, no_acq = enrich.owner_signal(df, scoring_cfg)
    assert bool(hold.iloc[0]) is False  # hold_years == 0
    assert bool(no_acq.iloc[0]) is True

    # pure helper: null hold -> 0 for the hold part, out-of-state still counts
    assert scoring.s_owner(True, None, scoring_cfg) == scoring_cfg["scoring"]["owner"]["out_of_state_pts"]

    # end to end through score_all
    enriched = pd.DataFrame(
        {
            "prop_id": ["X"],
            "mean_slope_pct": [3.0],
            "dist_major_road_mi": [1.0],
            "dist_city_mi": [2.0],
            "inside_city": [False],
            "tract_growth_pct": [15.0],
            "polsby_popper": [0.60],
            "out_of_state": oos,
            "hold_years": hold,
            "value_per_acre": [10_000.0],
            "mkt_value": [150_000.0],
            "gis_acres": [40.0],
            "pct_wetland": [0.0],
            "pct_canopy": [10.0],
            "soil_rating": [0.0],
            "value_ratio": [0.75],
            "flags": enrich.merge_flags(pd.Series([""]), [(no_acq, "no_acq_date")]),
        }
    )
    scored = scoring.score_all(enriched, scoring_cfg)
    row = scored.iloc[0]
    assert row["s_owner"] == 6.0            # hold part 0, out-of-state 6
    assert "no_acq_date" in row["flags"]    # flag carried through
    assert pd.notna(row["score"])           # total still computed
    expected = (
        scoring.s_flat(3.0, scoring_cfg)
        + scoring.s_road(1.0, scoring_cfg)
        + scoring.s_city(2.0, False, scoring_cfg)
        + scoring.s_growth(15.0, scoring_cfg)
        + scoring.s_shape(0.60, scoring_cfg)
        + scoring.s_owner(True, None, scoring_cfg)
        + scoring.s_wetlands(0.0, scoring_cfg)
        + scoring.s_soils(0.0, scoring_cfg)
        + scoring.s_canopy(10.0, scoring_cfg)
        + scoring.s_value(0.75, scoring_cfg)
    )
    assert abs(row["score"] - expected) < 1e-9
