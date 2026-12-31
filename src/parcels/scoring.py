"""scoring: ten pure sub-score functions, total, grade, rank, offers, flags.

Sub-score functions take numbers and return a number (no I/O), so they test
offline. Each is linear between two config thresholds and clamped to [0, weight].
Scores are kept full-precision here; the M5 CSV rounds to 2 dp. See M4.
"""

from __future__ import annotations

import math
import time
from pathlib import Path

import pandas as pd

from . import io


def _is_missing(x) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x))


def _linear(x, at_full, at_zero, weight) -> float:
    """weight at x == at_full, 0 at x == at_zero, linear between, clamped."""
    if _is_missing(x):
        return 0.0
    if at_full == at_zero:
        return float(weight) if x <= at_full else 0.0
    t = (x - at_zero) / (at_full - at_zero)
    return max(0.0, min(1.0, t)) * float(weight)


# --- base sub-scores ---------------------------------------------------------


def s_flat(slope_pct, cfg) -> float:
    c = cfg["scoring"]["flat"]
    return _linear(slope_pct, c["slope_full_pct"], c["slope_zero_pct"], cfg["scoring"]["weights"]["flat"])


def s_road(dist_mi, cfg) -> float:
    c = cfg["scoring"]["road"]
    return _linear(dist_mi, c["dist_full_mi"], c["dist_zero_mi"], cfg["scoring"]["weights"]["road"])


def s_city(dist_mi, inside_city, cfg) -> float:
    c = cfg["scoring"]["city"]
    w = cfg["scoring"]["weights"]["city"]
    if bool(inside_city):
        return c["inside_factor"] * w  # inside city limits -> 0.7 * full
    return _linear(dist_mi, c["dist_full_mi"], c["dist_zero_mi"], w)


def s_growth(pct, cfg) -> float:
    c = cfg["scoring"]["growth"]
    return _linear(pct, c["pct_full"], c["pct_zero"], cfg["scoring"]["weights"]["growth"])


def s_shape(polsby_popper, cfg) -> float:
    c = cfg["scoring"]["shape"]
    return _linear(polsby_popper, c["pp_full"], c["pp_zero"], cfg["scoring"]["weights"]["shape"])


def s_owner(out_of_state, hold_years, cfg) -> float:
    c = cfg["scoring"]["owner"]
    pts = 0.0
    if bool(out_of_state):
        pts += c["out_of_state_pts"]
    if not _is_missing(hold_years) and hold_years >= c["hold_years_full"]:
        pts += c["hold_pts"]  # null/short hold -> 0 for this part
    return pts


# --- environmental sub-scores (Phase 2; wired into score_all at M4) ---------


def _env_score(x, at_full, at_zero, weight, cfg) -> float:
    """A linear env sub-score, but a MISSING value scores half the weight (D24),
    not 0 — a data gap must not read as bad land."""
    if _is_missing(x):
        return cfg["scoring"]["missing_data_factor"] * float(weight)
    return _linear(x, at_full, at_zero, weight)


def s_wetlands(pct, cfg) -> float:
    c = cfg["scoring"]["wetlands"]
    return _env_score(pct, c["pct_full"], c["pct_zero"], cfg["scoring"]["weights"]["wetlands"], cfg)


def s_canopy(pct, cfg) -> float:
    c = cfg["scoring"]["canopy"]
    return _env_score(pct, c["pct_full"], c["pct_zero"], cfg["scoring"]["weights"]["canopy"], cfg)


def s_soils(rating, cfg) -> float:
    # rating 0.0 "Not limited" -> full; 1.0 "Very limited" -> 0 (worse-of-two input)
    c = cfg["scoring"]["soils"]
    return _env_score(rating, c["rating_full"], c["rating_zero"], cfg["scoring"]["weights"]["soils"], cfg)


def s_value(ratio, cfg) -> float:
    # appraised/peer ratio <= ratio_full (well under peers) -> full; >= ratio_zero -> 0;
    # missing (too few peers or unusable own value) -> half points (D24-style). Phase 3.
    c = cfg["scoring"]["value"]
    return _env_score(ratio, c["ratio_full"], c["ratio_zero"], cfg["scoring"]["weights"]["value"], cfg)


def wetland_cap_mask(pct, cap_pct) -> bool:
    """True where wetland share exceeds the cap (grade then forced no better than cap_grade)."""
    if _is_missing(pct):
        return False
    return pct > cap_pct


def cap_grade(letter: str, cap: str, order=("A", "B", "C")) -> str:
    """Return `letter` capped so it is no better than `cap` (A is best, C worst)."""
    return cap if order.index(letter) < order.index(cap) else letter


# --- grade, value, offers ---------------------------------------------------


def grade(score, cfg) -> str:
    g = cfg["grades"]
    if score >= g["a_min"]:
        return "A"
    if score >= g["b_min"]:
        return "B"
    return "C"


def is_value_suspect(value_per_acre, mkt_value, cfg) -> bool:
    if _is_missing(mkt_value) or mkt_value <= 0:  # D9: null/zero mkt_value
        return True
    if _is_missing(value_per_acre) or value_per_acre < cfg["value"]["floor_per_acre"]:
        return True
    return False


def offers(mkt_value, suspect, cfg):
    """Return (offer_low, offer_high) whole dollars, or (None, None) if suspect."""
    if suspect:
        return None, None
    lo = int(round(cfg["offer"]["low_pct"] * mkt_value))
    hi = int(round(cfg["offer"]["high_pct"] * mkt_value))
    return lo, hi


def _add_flag(flags: pd.Series, mask, name: str) -> list[str]:
    out = []
    for s, add in zip(flags.fillna(""), mask):
        parts = set(x for x in s.split(";") if x)
        if add:
            parts.add(name)
        out.append(";".join(sorted(parts)))
    return out


# --- scoring the enriched table --------------------------------------------


def score_all(g: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    g = g.copy()
    g["s_flat"] = g["mean_slope_pct"].map(lambda x: s_flat(x, cfg))
    g["s_road"] = g["dist_major_road_mi"].map(lambda x: s_road(x, cfg))
    g["s_city"] = [s_city(d, ic, cfg) for d, ic in zip(g["dist_city_mi"], g["inside_city"])]
    g["s_growth"] = g["tract_growth_pct"].map(lambda x: s_growth(x, cfg))
    g["s_shape"] = g["polsby_popper"].map(lambda x: s_shape(x, cfg))
    g["s_owner"] = [s_owner(o, h, cfg) for o, h in zip(g["out_of_state"], g["hold_years"])]
    # value_suspect computed here so the value factor can't reward a data problem: a
    # suspect parcel's ratio is masked to NaN -> half points + no_comps (D9/D25).
    suspect = [is_value_suspect(v, m, cfg) for v, m in zip(g["value_per_acre"], g["mkt_value"])]
    g["value_suspect"] = suspect
    ratio_in = g["value_ratio"].where(~pd.Series(suspect, index=g.index))
    # environmental factors (Phase 2) + value (Phase 3)
    g["s_wetlands"] = g["pct_wetland"].map(lambda x: s_wetlands(x, cfg))
    g["s_soils"] = g["soil_rating"].map(lambda x: s_soils(x, cfg))
    g["s_canopy"] = g["pct_canopy"].map(lambda x: s_canopy(x, cfg))
    g["s_value"] = ratio_in.map(lambda x: s_value(x, cfg))
    score_cols = ["s_flat", "s_road", "s_city", "s_growth", "s_shape", "s_owner",
                  "s_wetlands", "s_soils", "s_canopy", "s_value"]
    g["score"] = g[score_cols].sum(axis=1)
    g["grade"] = g["score"].map(lambda s: grade(s, cfg))

    # wetland grade cap (D22): a mostly-wetland parcel can't grade better than cap_grade
    wc = cfg["scoring"]["wetlands"]
    capped = [wetland_cap_mask(p, wc["cap_pct"]) for p in g["pct_wetland"]]
    g["grade"] = [cap_grade(gr, wc["cap_grade"]) if c else gr for gr, c in zip(g["grade"], capped)]

    # flags: value_suspect (D9), env half-data (D24), no_comps (D25), wetland cap (D22)
    g["flags"] = _add_flag(g["flags"], suspect, "value_suspect")
    g["flags"] = _add_flag(g["flags"], g["pct_wetland"].isna().tolist(), "no_wetland_data")
    g["flags"] = _add_flag(g["flags"], g["pct_canopy"].isna().tolist(), "no_canopy_data")
    g["flags"] = _add_flag(g["flags"], g["soil_rating"].isna().tolist(), "no_soil_data")
    g["flags"] = _add_flag(g["flags"], ratio_in.isna().tolist(), "no_comps")
    g["flags"] = _add_flag(g["flags"], capped, "wetland_grade_cap")
    lo_hi = [offers(m, s, cfg) for m, s in zip(g["mkt_value"], suspect)]
    g["offer_low"] = pd.array([x[0] for x in lo_hi], dtype="Int64")
    g["offer_high"] = pd.array([x[1] for x in lo_hi], dtype="Int64")

    # rank: full-precision score desc, gis_acres desc, prop_id asc
    g = g.sort_values(
        ["score", "gis_acres", "prop_id"], ascending=[False, False, True], kind="stable"
    ).reset_index(drop=True)
    g["rank"] = range(1, len(g) + 1)
    # store sorted by prop_id (rank travels as a column)
    return g.sort_values("prop_id", kind="stable").reset_index(drop=True)


def run_score(cfg: dict, root: Path) -> tuple[dict, float]:
    t0 = time.perf_counter()
    g = io.read_geoparquet(io.resolve_path(root, cfg["interim"]["enriched"]))
    g = score_all(g, cfg)
    io.write_geoparquet(g, io.resolve_path(root, cfg["interim"]["scored"]))
    counts = g["grade"].value_counts().to_dict()
    stats = {
        "n": len(g),
        "grades": {k: int(counts.get(k, 0)) for k in ("A", "B", "C")},
        "value_suspect": int(g["value_suspect"].sum()),
        "wetland_grade_cap": int(g["flags"].str.contains("wetland_grade_cap").sum()),
        "no_comps": int(g["flags"].str.contains("no_comps").sum()),
    }
    return stats, time.perf_counter() - t0
