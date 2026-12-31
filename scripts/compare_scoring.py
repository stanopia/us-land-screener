"""Re-baseline gate: compare a county's scored parcels before vs after a scoring
change (Phase 2's 9-factor reweight, or Phase 3's 10-factor value factor), and
write out/<fips>/<phase>_compare.md (+ .json) for review BEFORE the
byte-identical baseline hash is updated.

`compare` is pure (two DataFrames + the factor lists in, a dict out) so it is
testable; `main` reads the two scored.parquet files and writes the report. Joins on
prop_id only — no owner names/addresses in the report.

Usage: uv run python scripts/compare_scoring.py [<fips>] [<phase>]   # default 48257 phase3
       (before = data/interim/<fips>/<phase>_before/scored.parquet, snapshotted at Step 0)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

GRADES = ("A", "B", "C")

# Each phase: the "before" snapshot dir, the output stem, a title, and the sub-scores
# shared with the old model vs new in this phase (drives the mover "why" attribution).
PHASES = {
    "phase2": {
        "before_dir": "phase2_before", "out": "phase2_compare",
        "title": "old 6-factor vs new 9-factor",
        "shared": ["s_flat", "s_road", "s_city", "s_growth", "s_shape", "s_owner"],
        "new": ["s_wetlands", "s_soils", "s_canopy"],
    },
    "phase3": {
        "before_dir": "phase3_before", "out": "phase3_compare",
        "title": "old 9-factor vs new 10-factor (value)",
        "shared": ["s_flat", "s_road", "s_city", "s_growth", "s_shape", "s_owner",
                   "s_wetlands", "s_soils", "s_canopy"],
        "new": ["s_value"],
    },
}

_MISSING_FLAG = {"s_wetlands": "no_wetland_data", "s_soils": "no_soil_data",
                 "s_canopy": "no_canopy_data", "s_value": "no_comps"}


def _mix(df: pd.DataFrame) -> dict[str, int]:
    return {g: int((df["grade"] == g).sum()) for g in GRADES}


def _reason(b_row, a_row, shared, new) -> str:
    """The biggest per-factor point changes explaining a parcel's move. A new factor's
    points are a gain UNLESS the row carries its no_*_data/no_comps flag, in which
    case they are the half-for-missing fallback, not a reward."""
    flags = str(a_row.get("flags") or "")
    deltas = {f: float(a_row.get(f, 0.0)) - float(b_row.get(f, 0.0)) for f in shared}
    for f in new:  # absent in the old model
        deltas[f] = float(a_row.get(f, 0.0))
    bits = []
    for f, d in sorted(deltas.items(), key=lambda kv: abs(kv[1]), reverse=True)[:3]:
        if abs(d) < 0.05:
            continue
        mf = _MISSING_FLAG.get(f)
        tag = ""
        if mf and mf in flags:  # points are the half-for-missing fallback, not a reward
            tag = " (half, no comps)" if f == "s_value" else " (half, no data)"
        bits.append(f"{f} {d:+.1f}{tag}")
    if a_row.get("_capped"):
        bits.append("wetland cap->C")
    return ", ".join(bits) or "no material change"


def compare(before, after, shared, new, top_n: int = 20, n_movers: int = 10) -> dict:
    # a few source rows carry a blank/duplicate prop_id; keep the first so the index
    # is unique (the top parcels all have real, unique ids).
    b = before.drop_duplicates("prop_id").set_index("prop_id")
    a = after.drop_duplicates("prop_id").set_index("prop_id").copy()
    common = b.index.intersection(a.index)
    b, a = b.loc[common], a.loc[common]
    a["_capped"] = a["flags"].fillna("").str.contains("wetland_grade_cap")

    trans = {}
    for og in GRADES:
        for ng in GRADES:
            n = int(((b["grade"] == og) & (a["grade"] == ng)).sum())
            if n:
                trans[f"{og}->{ng}"] = n

    old_ids = set(b.sort_values("rank").head(top_n).index)
    new_ids = set(a.sort_values("rank").head(top_n).index)

    rank_delta = (a["rank"] - b["rank"]).abs().sort_values(ascending=False)
    movers = [{
        "prop_id": str(pid),
        "rank": [int(b.loc[pid, "rank"]), int(a.loc[pid, "rank"])],
        "score": [round(float(b.loc[pid, "score"]), 1), round(float(a.loc[pid, "score"]), 1)],
        "grade": [b.loc[pid, "grade"], a.loc[pid, "grade"]],
        "why": _reason(b.loc[pid], a.loc[pid], shared, new),
    } for pid in rank_delta.head(n_movers).index]

    out = {
        "n_common": int(len(common)),
        "score_mean": [round(float(b["score"].mean()), 2), round(float(a["score"].mean()), 2)],
        "grade_mix": {"before": _mix(b), "after": _mix(a)},
        "transitions": trans,
        "top20": {"kept": sorted(old_ids & new_ids), "entered": sorted(new_ids - old_ids),
                  "left": sorted(old_ids - new_ids)},
        "movers": movers,
    }
    if "s_value" in a.columns:  # Phase 3 value factor detail
        sv = a["s_value"]
        vr = a["value_ratio"] if "value_ratio" in a.columns else pd.Series(dtype=float)
        out["value_factor"] = {
            "mean": round(float(sv.mean()), 2),
            "full_10": int((sv >= 9.99).sum()),
            "zero": int((sv <= 0.01).sum()),
            "no_comps": int(a["flags"].fillna("").str.contains("no_comps").sum()),
            "ratio_q05_25_50_75": [round(float(vr.dropna().quantile(q)), 3) for q in (0.05, 0.25, 0.5, 0.75)] if len(vr) else None,
            "old_top20_ratio_median": round(float(a.loc[sorted(old_ids), "value_ratio"].dropna().median()), 3) if len(vr) and old_ids else None,
        }
    return out


def to_markdown(r: dict, fips: str, title: str) -> str:
    mb, ma = r["grade_mix"]["before"], r["grade_mix"]["after"]
    L = [
        f"# Re-baseline — {fips}: {title}",
        "",
        f"Scored parcels compared (joined on prop_id): **{r['n_common']:,}**  ",
        f"Score mean: **{r['score_mean'][0]} -> {r['score_mean'][1]}**",
        "",
        "## Grade mix",
        "",
        "| Grade | Before | After | Delta |",
        "|---|---:|---:|---:|",
    ]
    L += [f"| {g} | {mb[g]} | {ma[g]} | {ma[g] - mb[g]:+d} |" for g in GRADES]
    if "value_factor" in r:
        v = r["value_factor"]
        L += [
            "", "## Value factor", "",
            f"- mean s_value: **{v['mean']}/10**  (full 10: {v['full_10']}, zero: {v['zero']}, "
            f"no_comps/half: {v['no_comps']})",
            f"- value_ratio q05/25/50/75: {v['ratio_q05_25_50_75']}",
            f"- **old top-20's ratio median: {v['old_top20_ratio_median']}** "
            "(>1 means the current leaders are appraised above their peers -> they lose value points)",
        ]
    L += ["", "## Grade transitions (before -> after)", ""]
    L += [f"- {k}: {v}" for k, v in sorted(r["transitions"].items())]
    L += [
        "", "## Top 20 stability", "",
        f"- kept: **{len(r['top20']['kept'])}** of 20",
        f"- entered: {r['top20']['entered']}",
        f"- left: {r['top20']['left']}",
        "", "## 10 biggest rank movers", "",
        "| prop_id | rank (old->new) | score (old->new) | grade | why |",
        "|---|---|---|---|---|",
    ]
    L += [f"| {m['prop_id']} | {m['rank'][0]}->{m['rank'][1]} | {m['score'][0]}->{m['score'][1]} | "
          f"{m['grade'][0]}->{m['grade'][1]} | {m['why']} |" for m in r["movers"]]
    L.append("")
    return "\n".join(L)


def _read(path: Path) -> pd.DataFrame:
    df = pd.read_parquet(path)
    return df.drop(columns=[c for c in ("geometry",) if c in df.columns])


def main() -> None:
    fips = sys.argv[1] if len(sys.argv) > 1 else "48257"
    phase = sys.argv[2] if len(sys.argv) > 2 else "phase3"
    ph = PHASES[phase]
    root = Path(__file__).resolve().parents[1]
    before = _read(root / f"data/interim/{fips}/{ph['before_dir']}/scored.parquet")
    after = _read(root / f"data/interim/{fips}/scored.parquet")
    r = compare(before, after, ph["shared"], ph["new"])
    out_dir = root / f"out/{fips}"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{ph['out']}.json").write_text(json.dumps(r, indent=2), encoding="utf-8")
    (out_dir / f"{ph['out']}.md").write_text(to_markdown(r, fips, ph["title"]), encoding="utf-8")
    print(to_markdown(r, fips, ph["title"]))


if __name__ == "__main__":
    main()
