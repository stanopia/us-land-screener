"""Scoring tests: reference fixture, each sub-score at both
thresholds and its midpoint, clamping, grade cutoffs, and offers.

All tests use the real shipped config (``scoring_cfg``), so a change to any
weight or threshold in config.yaml breaks these — a deliberate guardrail.
"""

from __future__ import annotations

import pandas as pd
import pytest

from parcels import scoring

# --- the reference parcel -------------------------------------------------------


def test_reference_fixture(scoring_cfg):
    # slope 3%, road 1.0 mi, 2.0 mi outside city, growth 15%, PP 0.60, out-of-state,
    # held 8 yr, 0% wetland, 20% canopy, soil 0.0, value_ratio 0.75 ->
    # 12.25 + 13.47 + 12.8 + 7.2 + 4.8 + 6.0 + 8.0 + 8.0 + 4.0 + 5.0 = 81.52
    total = (
        scoring.s_flat(3, scoring_cfg)
        + scoring.s_road(1.0, scoring_cfg)
        + scoring.s_city(2.0, False, scoring_cfg)
        + scoring.s_growth(15, scoring_cfg)
        + scoring.s_shape(0.60, scoring_cfg)
        + scoring.s_owner(True, 8, scoring_cfg)
        + scoring.s_wetlands(0, scoring_cfg)
        + scoring.s_soils(0.0, scoring_cfg)
        + scoring.s_canopy(20, scoring_cfg)
        + scoring.s_value(0.75, scoring_cfg)
    )
    assert abs(total - 81.52) <= 0.1
    assert scoring.grade(total, scoring_cfg) == "A"


def test_reference_fixture_parts(scoring_cfg):
    assert scoring.s_flat(3, scoring_cfg) == pytest.approx(12.25)
    assert scoring.s_road(1.0, scoring_cfg) == pytest.approx(13.4737, abs=1e-3)
    assert scoring.s_city(2.0, False, scoring_cfg) == pytest.approx(12.8)
    assert scoring.s_growth(15, scoring_cfg) == pytest.approx(7.2)
    assert scoring.s_shape(0.60, scoring_cfg) == pytest.approx(4.8)
    assert scoring.s_owner(True, 8, scoring_cfg) == pytest.approx(6.0)
    assert scoring.s_wetlands(0, scoring_cfg) == pytest.approx(8.0)
    assert scoring.s_soils(0.0, scoring_cfg) == pytest.approx(8.0)
    assert scoring.s_canopy(20, scoring_cfg) == pytest.approx(4.0)
    assert scoring.s_value(0.75, scoring_cfg) == pytest.approx(5.0)


# --- each sub-score at both thresholds and the midpoint ---------------------


@pytest.mark.parametrize(
    "slope,expected",
    [(2, 14.0), (10, 0.0), (6, 7.0), (1, 14.0), (12, 0.0)],  # full, zero, mid, clamps
)
def test_s_flat(scoring_cfg, slope, expected):
    assert scoring.s_flat(slope, scoring_cfg) == pytest.approx(expected)


@pytest.mark.parametrize(
    "dist,expected",
    [(0.25, 16.0), (5, 0.0), (2.625, 8.0), (0.0, 16.0), (9, 0.0)],
)
def test_s_road(scoring_cfg, dist, expected):
    assert scoring.s_road(dist, scoring_cfg) == pytest.approx(expected)


@pytest.mark.parametrize(
    "dist,inside,expected",
    [
        (1, False, 16.0),   # outside, <= 1 mi -> full
        (6, False, 0.0),    # outside, 6 mi -> zero
        (3.5, False, 8.0),  # midpoint
        (0.5, True, 11.2),  # inside -> 0.7 * 16, regardless of distance
        (0.0, True, 11.2),  # a real inside parcel measures 0, which must not read as "no distance"
        (10, False, 0.0),   # clamp beyond zero
    ],
)
def test_s_city(scoring_cfg, dist, inside, expected):
    assert scoring.s_city(dist, inside, scoring_cfg) == pytest.approx(expected)


@pytest.mark.parametrize(
    "pct,expected",
    [(25, 12.0), (0, 0.0), (12.5, 6.0), (-5, 0.0), (40, 12.0)],
)
def test_s_growth(scoring_cfg, pct, expected):
    assert scoring.s_growth(pct, scoring_cfg) == pytest.approx(expected)


@pytest.mark.parametrize(
    "pp,expected",
    [(0.70, 6.0), (0.20, 0.0), (0.45, 3.0), (0.85, 6.0), (0.05, 0.0)],
)
def test_s_shape(scoring_cfg, pp, expected):
    assert scoring.s_shape(pp, scoring_cfg) == pytest.approx(expected)


@pytest.mark.parametrize(
    "oos,hold,expected",
    [
        (True, None, 6.0),   # out-of-state only (null hold -> 0)
        (False, 15, 0.0),    # D13/D21: hold_pts is 0 now, so a long hold scores nothing
        (True, 15, 6.0),     # out-of-state only (hold adds 0)
        (False, 0, 0.0),     # neither
        (True, 20, 6.0),     # out-of-state only
    ],
)
def test_s_owner(scoring_cfg, oos, hold, expected):
    assert scoring.s_owner(oos, hold, scoring_cfg) == pytest.approx(expected)


# --- grade cutoffs ----------------------------------------------------------


@pytest.mark.parametrize("score,grade", [(70, "A"), (69.999, "B"), (50, "B"), (49.999, "C"), (0, "C")])
def test_grade_cutoffs(scoring_cfg, score, grade):
    assert scoring.grade(score, scoring_cfg) == grade


# --- value_suspect + offers (D9) --------------------------------------------


def test_value_suspect_and_offers(scoring_cfg):
    # healthy value -> not suspect, offers are 30% / 40% rounded to whole dollars
    assert scoring.is_value_suspect(10_000, 150_000, scoring_cfg) is False
    assert scoring.offers(150_000, False, scoring_cfg) == (45_000, 60_000)
    # below the per-acre floor -> suspect, no offers
    assert scoring.is_value_suspect(2_999, 100, scoring_cfg) is True
    # D9: null/zero mkt_value -> suspect even if value_per_acre is fine
    assert scoring.is_value_suspect(9_999, 0, scoring_cfg) is True
    assert scoring.is_value_suspect(9_999, None, scoring_cfg) is True
    assert scoring.offers(0, True, scoring_cfg) == (None, None)


# --- score_all: determinism of rank + rounding headroom ---------------------


def _row(prop_id, slope, road, city_d, inside, growth, pp, oos, hold, vpa, mkt, acres,
         wet=0.0, can=10.0, soil=0.0, vr=0.75):
    return {
        "prop_id": prop_id,
        "mean_slope_pct": slope,
        "dist_major_road_mi": road,
        "dist_city_mi": city_d,
        "inside_city": inside,
        "tract_growth_pct": growth,
        "polsby_popper": pp,
        "out_of_state": oos,
        "hold_years": hold,
        "value_per_acre": vpa,
        "mkt_value": mkt,
        "gis_acres": acres,
        "pct_wetland": wet,
        "pct_canopy": can,
        "soil_rating": soil,
        "value_ratio": vr,
        "flags": "",
    }


def test_score_all_rank_and_rounding(scoring_cfg):
    # clean env + value_ratio 0.75 (s_value 5) preserves the base ordering:
    # C (95, suspect->s_value half) > A (81.52) > B (25).
    df = pd.DataFrame(
        [
            _row("A", 3, 1.0, 2.0, False, 15, 0.60, True, 8, 10_000, 150_000, 40.0),
            _row("B", 10, 5, 6, False, 0, 0.20, False, 0, 10_000, 150_000, 40.0),
            _row("C", 2, 0.25, 1, False, 25, 0.70, True, 20, 100, 0, 40.0),  # suspect (mkt 0)
        ]
    )
    scored = scoring.score_all(df, scoring_cfg)
    # stored sorted by prop_id
    assert scored["prop_id"].tolist() == ["A", "B", "C"]
    by_pid = scored.set_index("prop_id")
    # rank is a column: C (95) = 1, A (81.52) = 2, B (25) = 3
    assert by_pid.loc["C", "rank"] == 1
    assert by_pid.loc["A", "rank"] == 2
    assert by_pid.loc["B", "rank"] == 3
    # rounding headroom: |sum(round(s_i,2)) - round(score,2)| <= 0.1
    subs = ["s_flat", "s_road", "s_city", "s_growth", "s_shape", "s_owner",
            "s_wetlands", "s_soils", "s_canopy", "s_value"]
    for _, r in scored.iterrows():
        drift = abs(sum(round(r[s], 2) for s in subs) - round(r["score"], 2))
        assert drift <= 0.1
    # C is value_suspect (zero mkt_value): its ratio is masked -> half value points + no_comps,
    # no offers, but still ranked #1
    assert bool(by_pid.loc["C", "value_suspect"]) is True
    assert by_pid.loc["C", "s_value"] == pytest.approx(5.0)
    assert "no_comps" in by_pid.loc["C", "flags"]
    assert pd.isna(by_pid.loc["C", "offer_low"]) and pd.isna(by_pid.loc["C", "offer_high"])
    assert "value_suspect" in by_pid.loc["C", "flags"]
    # A is healthy -> offers present
    assert by_pid.loc["A", "offer_low"] == 45_000
    assert by_pid.loc["A", "offer_high"] == 60_000


def test_equal_scores_rank_the_larger_parcel_first_then_the_lower_id(scoring_cfg):
    same = (3, 1.0, 2.0, False, 15, 0.60, True, 8, 10_000, 150_000)
    df = pd.DataFrame([_row("A", *same, 20.0), _row("C", *same, 80.0), _row("B", *same, 80.0)])
    ranks = scoring.score_all(df, scoring_cfg).set_index("prop_id")["rank"].to_dict()
    assert ranks == {"B": 1, "C": 2, "A": 3}


# --- environmental sub-scores ----------------------------------------------------


def _wet_cfg(weight=8):
    return {
        "scoring": {
            "weights": {"wetlands": weight},
            "wetlands": {"pct_full": 0, "pct_zero": 50, "cap_pct": 50, "cap_grade": "C"},
            "missing_data_factor": 0.5,
        }
    }


def test_s_wetlands_curve_and_missing_half():
    cfg = _wet_cfg(8)
    assert scoring.s_wetlands(0, cfg) == 8
    assert scoring.s_wetlands(25, cfg) == 4
    assert scoring.s_wetlands(50, cfg) == 0
    assert scoring.s_wetlands(80, cfg) == 0
    assert scoring.s_wetlands(float("nan"), cfg) == 4  # missing -> half the weight (D24)


def test_wetland_cap_mask_strict():
    assert scoring.wetland_cap_mask(60, 50) is True
    assert scoring.wetland_cap_mask(50, 50) is False   # strict >
    assert scoring.wetland_cap_mask(float("nan"), 50) is False


def test_cap_grade():
    assert scoring.cap_grade("A", "C") == "C"
    assert scoring.cap_grade("B", "C") == "C"
    assert scoring.cap_grade("C", "C") == "C"
    assert scoring.cap_grade("C", "B") == "C"  # already worse than the cap -> unchanged


def test_weights_sum_to_100_with_ten_factors():
    # the ten factors are live and the weights sum to 100 (the load-time assert).
    from parcels.config import find_config, load_config

    weights = load_config(find_config())["scoring"]["weights"]
    assert set(weights) == {"flat", "road", "city", "growth", "shape", "owner",
                            "wetlands", "soils", "canopy", "value"}
    assert sum(weights.values()) == 100


def test_score_all_wetland_cap_and_half_data_flags(scoring_cfg):
    df = pd.DataFrame([
        # base is a near-perfect parcel; >50% wetland must cap the grade to C
        _row("CAP", 2, 0.25, 1, False, 25, 0.70, True, 20, 10_000, 150_000, 40.0, wet=60.0),
        # all env layers + comps missing -> half points each + four no_*_data/no_comps flags, no cap
        _row("NAN", 2, 0.25, 1, False, 25, 0.70, True, 20, 10_000, 150_000, 40.0,
             wet=float("nan"), can=float("nan"), soil=float("nan"), vr=float("nan")),
    ])
    s = scoring.score_all(df, scoring_cfg).set_index("prop_id")
    assert s.loc["CAP", "grade"] == "C" and "wetland_grade_cap" in s.loc["CAP", "flags"]
    f = s.loc["NAN", "flags"]
    assert all(t in f for t in ("no_wetland_data", "no_canopy_data", "no_soil_data", "no_comps"))
    assert s.loc["NAN", "s_wetlands"] == pytest.approx(4.0)  # half of 8
    assert s.loc["NAN", "s_canopy"] == pytest.approx(2.0)    # half of 4
    assert s.loc["NAN", "s_soils"] == pytest.approx(4.0)     # half of 8
    assert s.loc["NAN", "s_value"] == pytest.approx(5.0)     # half of 10
    assert "wetland_grade_cap" not in f


def test_s_canopy_curve_and_missing_half():
    cfg = {"scoring": {"weights": {"canopy": 4},
                       "canopy": {"pct_full": 40, "pct_zero": 90}, "missing_data_factor": 0.5}}
    assert scoring.s_canopy(0, cfg) == 4     # partial cover is fine -> full below 40%
    assert scoring.s_canopy(40, cfg) == 4
    assert scoring.s_canopy(65, cfg) == 2    # midpoint of the 40->90 decline
    assert scoring.s_canopy(90, cfg) == 0
    assert scoring.s_canopy(100, cfg) == 0
    assert scoring.s_canopy(float("nan"), cfg) == 2  # missing -> half


def test_s_soils_curve_and_missing_half():
    cfg = {"scoring": {"weights": {"soils": 8},
                       "soils": {"rating_full": 0.0, "rating_zero": 1.0}, "missing_data_factor": 0.5}}
    assert scoring.s_soils(0.0, cfg) == 8    # "Not limited" -> full
    assert scoring.s_soils(0.5, cfg) == 4
    assert scoring.s_soils(1.0, cfg) == 0    # "Very limited" -> 0
    assert scoring.s_soils(float("nan"), cfg) == 4


def test_s_value_curve_and_missing_half():
    cfg = {"scoring": {"weights": {"value": 10},
                       "value": {"ratio_full": 0.5, "ratio_zero": 1.0}, "missing_data_factor": 0.5}}
    assert scoring.s_value(0.2, cfg) == 10   # well under peers -> full (bargain)
    assert scoring.s_value(0.5, cfg) == 10
    assert scoring.s_value(0.75, cfg) == 5   # midpoint
    assert scoring.s_value(1.0, cfg) == 0    # at peer median
    assert scoring.s_value(1.5, cfg) == 0    # over-appraised -> floor 0
    assert scoring.s_value(float("nan"), cfg) == 5  # no comps -> half
