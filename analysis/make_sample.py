"""Write MADE-UP sample data in the screener's output format.

    uv run python analysis/make_sample.py

Creates two invented counties (FIPS 99001 and 99003, codes no real county uses)
under out/. The inputs are random; the sub-scores, grades and flags come from the
screener's own scoring code, so the columns behave like a real run. Same seed,
same files. Never quote these numbers as findings.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from parcels import config, scoring
from parcels.export_csv import _ROUND, _SCORE_COLS

COUNTIES = {
    "99001": {"name": "Sample County A (made up)", "n": 340, "vpa": 14000, "slope": 2.4,
              "growth": 13, "cities": ["Maple Fork", "Dunmore", "Eastlake", "Pine Hollow"]},
    "99003": {"name": "Sample County B (made up)", "n": 260, "vpa": 8500, "slope": 4.6,
              "growth": 5, "cities": ["Harlan Creek", "Westbury", "Old Mill"]},
}
SEED = 7


def make_county(fips: str, spec: dict, cfg: dict, rng: np.random.Generator) -> pd.DataFrame:
    n = spec["n"]
    acres = np.clip(rng.lognormal(3.4, 0.7, n), 10, 200)
    city = rng.choice(spec["cities"], n)
    dist_city = rng.gamma(1.8, 2.0, n)
    inside = rng.random(n) < 0.08
    peer_vpa = spec["vpa"] * rng.lognormal(0, 0.25, n) / (1 + dist_city / 12)
    vpa = peer_vpa * rng.lognormal(-0.05, 0.40, n)
    suspect = rng.random(n) < 0.05
    vpa[suspect] = rng.uniform(100, 2500, suspect.sum())
    comp_n = rng.poisson(14, n)
    comp_n[rng.random(n) < 0.07] = 2
    has_comps = comp_n >= cfg["valuation"]["appraisal_peers"]["min_peers"]
    mkt = (vpa * acres).round(-1)
    # some gaps, so missing-data handling can be practised
    wet = np.where(rng.random(n) < 0.55, 0.0, rng.beta(0.8, 5, n) * 100)
    wet[rng.random(n) < 0.02] = 70
    soil = np.clip(rng.beta(3, 1.2, n), 0, 1)
    soil[rng.random(n) < 0.06] = np.nan
    fallback = rng.random(n) < 0.10
    no_state = rng.random(n) < 0.03

    df = pd.DataFrame({
        "prop_id": [f"SAMPLE-{fips}-{i:04d}" for i in range(1, n + 1)],
        "gis_acres": acres,
        "stat_land_use": np.where(fallback, None, rng.choice(["D1", "D2", "E", "E1", "C1"], n,
                                                           p=[.6, .1, .15, .1, .05])),
        "mkt_value": mkt,
        "value_per_acre": mkt / acres,
        "hold_years": np.nan,
        "pct_floodplain": np.where(rng.random(n) < 0.6, 0.0, rng.uniform(0, 25, n)),
        "mean_slope_pct": rng.gamma(4, spec["slope"] / 4, n),
        "dist_major_road_mi": rng.gamma(1.3, 1.1, n),
        "nearest_major_road": [f"Sample Road {i}" for i in rng.integers(1, 9, n)],
        "dist_city_mi": np.where(inside, 0.0, dist_city),
        "nearest_city": city,
        "inside_city": inside,
        "tract_geoid": [f"{fips}{i:06d}" for i in rng.integers(1, 13, n) * 100],
        "polsby_popper": np.clip(rng.normal(0.58, 0.13, n), 0.08, 0.78),
        "pct_wetland": wet,
        "pct_canopy": rng.beta(1.1, 2.6, n) * 100,
        "soil_septic_rating": soil,
        "soil_dwelling_rating": soil * rng.uniform(0.6, 1, n),
        "soil_rating": soil,
        "comp_n": comp_n,
        "comp_median_vpa": np.where(has_comps, peer_vpa, np.nan),
        "value_ratio": np.where(has_comps, mkt / acres / peer_vpa, np.nan),
        "out_of_state": (rng.random(n) < 0.14) & ~no_state,
    })
    growth = {t: rng.normal(spec["growth"], 7) for t in sorted(df["tract_geoid"].unique())}
    df["tract_growth_pct"] = df["tract_geoid"].map(growth)
    df["flags"] = [";".join(sorted(["no_acq_date"] + ["imp_zero_fallback"] * a + ["no_mail_state"] * b))
                   for a, b in zip(fallback.astype(int), no_state.astype(int))]

    df = scoring.score_all(df, cfg).sort_values("rank")
    dec = {c: cfg["output"]["csv_decimals"] for c in _SCORE_COLS}
    return df.round({**{c: d for c, d in _ROUND.items() if c in df}, **dec})


def make_checks(df: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """Made-up results of checking each parcel against a county roll."""
    n = len(df)
    check = rng.choice(["confirmed", "review", "not_in_roll"], n, p=[.95, .03, .02])
    deed = pd.Timestamp("2025-06-01") - pd.to_timedelta(rng.gamma(1.4, 3300, n), unit="D")
    return pd.DataFrame({
        "rank": df["rank"].to_numpy(), "land_use_check": check,
        "review_reason": np.where(check == "review", "county_lists_buildings", None),
        "state_code_blank": df["stat_land_use"].isna().astype(int).to_numpy(),
        "last_deed_date": np.where(rng.random(n) < .13, None, deed.strftime("%Y-%m-%d")),
    })


def make_funnel(n: int, rng: np.random.Generator) -> list[dict]:
    """Work backwards from the scored count so the funnel reconciles."""
    stages = [("excl_gov", .04), ("excl_frontage", .22), ("excl_flood", .17),
              ("acreage", .78), ("use_filter", .70)]
    out, remaining = [], n
    for stage, share in stages:
        before = round(remaining / (1 - share * rng.uniform(.9, 1.1)))
        out.append({"stage": stage, "remaining": remaining, "removed": before - remaining})
        remaining = before
    out.append({"stage": "total", "remaining": remaining, "removed": 0})
    return out[::-1]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=Path("out"))
    args = ap.parse_args()
    cfg = config.load_config()
    for fips, spec in COUNTIES.items():
        rng = np.random.default_rng([SEED, int(fips)])
        df = make_county(fips, spec, cfg, rng)
        d = args.out / fips
        d.mkdir(parents=True, exist_ok=True)
        df.drop(columns=["out_of_state", "value_suspect"]).to_csv(d / "parcels_public.csv", index=False)
        make_checks(df, rng).to_csv(d / "parcel_checks.csv", index=False)
        (d / "run_summary.json").write_text(json.dumps({
            "county": spec["name"], "tax_year": 2025, "scored": len(df),
            "funnel": make_funnel(len(df), rng), "sample": True}, indent=2), encoding="utf-8")
        print(f"{d}: {len(df)} made-up parcels")


if __name__ == "__main__":
    main()
