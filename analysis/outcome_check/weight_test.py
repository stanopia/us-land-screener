"""How much do the rankings move when the weights change? The second part of METHOD.md.

    uv run python analysis/outcome_check/weight_test.py out/48257/parcels_public.csv

Reads one county's `parcels export-public` file (and the two test counties, if set up) and
prints totals only.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from outcomes import (  # noqa: E402
    COUNTIES,
    FACTORS,
    SEED,
    WEIGHT_DRAWS,
    WORK,
    random_weights,
    ranks,
)

TOP = 50


def nudged(rng, base, by, draws):
    """The base weights, each moved at random by up to `by`, rescaled to add to 100."""
    w = base * rng.uniform(1 - by, 1 + by, (draws, len(base)))
    return w / w.sum(axis=1, keepdims=True) * 100


def top_rows(score, acres, n=TOP):
    """Positions of the n best, ties broken by acreage as the screener does."""
    return np.lexsort((-acres, -score))[:n]


def compare(share, acres, base, weights):
    """How far each set of weights moves the top 50 chosen by the base weights."""
    score = share @ base
    first = top_rows(score, acres)
    was = np.isin(np.arange(len(acres)), first)
    times = np.zeros(len(acres))
    kept, corr, r0 = [], [], ranks(score)
    for w in weights:
        s = share @ w
        t = top_rows(s, acres)
        times[t] += 1
        kept.append(was[t].sum())
        corr.append(np.corrcoef(r0, ranks(s))[0, 1])
    lo, mid, hi = np.percentile(kept, [2.5, 50, 97.5])
    return {"top50_kept": [int(mid), int(lo), int(hi)],
            "rank_correlation": round(float(np.median(corr)), 3),
            "always_near_top": int((times >= 0.9 * len(weights)).sum())}


def run(name, d, base):
    share = np.column_stack([d[f] / base[i] for i, f in enumerate(FACTORS)])
    acres = d["gis_acres"].to_numpy()
    rng = np.random.default_rng(SEED)
    return {"county": name, "parcels": len(d),
            "up to 25%": compare(share, acres, base, nudged(rng, base, 0.25, WEIGHT_DRAWS)),
            "up to 50%": compare(share, acres, base, nudged(rng, base, 0.50, WEIGHT_DRAWS)),
            "any weights": compare(share, acres, base, random_weights(rng, WEIGHT_DRAWS, len(base)))}


def main():
    w = yaml.safe_load((HERE.parents[1] / "config.yaml").read_text(encoding="utf-8"))["scoring"]["weights"]
    base = np.array([w[f[2:]] for f in FACTORS], dtype=float)
    out = [run("Kaufman (published)", pd.read_csv(sys.argv[1]), base)] if len(sys.argv) > 1 else []
    for fips, name in COUNTIES.items():
        p = WORK / fips / "data" / "interim" / fips / "scored.parquet"
        if p.exists():
            out.append(run(f"{name} (old map)", pd.read_parquet(p), base))
    (HERE / "weights.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
