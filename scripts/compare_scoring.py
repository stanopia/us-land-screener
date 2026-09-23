"""Re-baseline gate (P2-M4): compare Kaufman scored parcels under the old 6-factor
model vs the new 9-factor reweighted model, and write out/<fips>/phase2_compare.md
(+ .json) for Stan's review BEFORE the byte-identical baseline hash is updated.

`compare` is pure (two DataFrames in, a dict out) so it is testable; `main` reads
the two scored.parquet files and writes the report. Joins on prop_id only — no
owner names/addresses in the report.

Usage: uv run python scripts/compare_scoring.py [<fips>]
       (before = data/interim/<fips>/phase2_before/scored.parquet, snapshotted at Step 0;
        after  = data/interim/<fips>/scored.parquet)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

GRADES = ("A", "B", "C")
SHARED = ["s_flat", "s_road", "s_city", "s_growth", "s_shape", "s_owner"]
NEW = ["s_wetlands", "s_soils", "s_canopy"]


def _mix(df: pd.DataFrame) -> dict[str, int]:
    return {g: int((df["grade"] == g).sum()) for g in GRADES}


_MISSING_FLAG = {"s_wetlands": "no_wetland_data", "s_soils": "no_soil_data",
                 "s_canopy": "no_canopy_data"}


def _reason(b_row, a_row) -> str:
    """The biggest per-factor point changes explaining a parcel's score move. A new
    env factor's points are a gain UNLESS the parcel carries its no_*_data flag, in
    which case the points are the half-for-missing fallback, not a soil/wetland reward."""
    flags = str(a_row.get("flags") or "")
    deltas = {f: float(a_row.get(f, 0.0)) - float(b_row.get(f, 0.0)) for f in SHARED}
    for f in NEW:  # new factors are absent in the old model
        deltas[f] = float(a_row.get(f, 0.0))
    top = sorted(deltas.items(), key=lambda kv: abs(kv[1]), reverse=True)[:3]
    bits = []
    for f, d in top:
        if abs(d) < 0.05:
            continue
        mf = _MISSING_FLAG.get(f)
        tag = " (half, no data)" if mf and mf in flags else ""
        bits.append(f"{f} {d:+.1f}{tag}")
    if a_row.get("_capped"):
        bits.append("wetland cap->C")
    return ", ".join(bits) or "no material change"


def compare(before: pd.DataFrame, after: pd.DataFrame, top_n: int = 20, n_movers: int = 10) -> dict:
    # a few source rows carry a blank/duplicate prop_id; keep the first so the index
    # is unique (the top parcels all have real, unique ids).
    b = before.drop_duplicates("prop_id").set_index("prop_id")
    a = after.drop_duplicates("prop_id").set_index("prop_id")
    common = b.index.intersection(a.index)
    b, a = b.loc[common], a.loc[common]
    a = a.copy()
    a["_capped"] = a["flags"].fillna("").str.contains("wetland_grade_cap")

    trans = {}
    for og in GRADES:
        for ng in GRADES:
            n = int(((b["grade"] == og) & (a["grade"] == ng)).sum())
            if n:
                trans[f"{og}->{ng}"] = n

    old_top = b.sort_values("rank").head(top_n)
    new_top = a.sort_values("rank").head(top_n)
    old_ids, new_ids = set(old_top.index), set(new_top.index)
    capped_ids = set(a.index[a["_capped"]])

    rank_delta = (a["rank"] - b["rank"]).abs().sort_values(ascending=False)
    movers = []
    for pid in rank_delta.head(n_movers).index:
        movers.append({
            "prop_id": str(pid),
            "rank": [int(b.loc[pid, "rank"]), int(a.loc[pid, "rank"])],
            "score": [round(float(b.loc[pid, "score"]), 1), round(float(a.loc[pid, "score"]), 1)],
            "grade": [b.loc[pid, "grade"], a.loc[pid, "grade"]],
            "why": _reason(b.loc[pid], a.loc[pid]),
        })

    return {
        "n_common": int(len(common)),
        "score_mean": [round(float(b["score"].mean()), 2), round(float(a["score"].mean()), 2)],
        "grade_mix": {"before": _mix(b), "after": _mix(a)},
        "transitions": trans,
        "wetland_capped": {"total": len(capped_ids),
                           "in_old_top20": len(capped_ids & old_ids)},
        "top20": {"kept": sorted(old_ids & new_ids), "entered": sorted(new_ids - old_ids),
                  "left": sorted(old_ids - new_ids)},
        "movers": movers,
    }


def to_markdown(r: dict, fips: str) -> str:
    mb, ma = r["grade_mix"]["before"], r["grade_mix"]["after"]
    L = [
        f"# Phase 2 re-baseline — {fips}: old 6-factor vs new 9-factor",
        "",
        f"Scored parcels compared (joined on prop_id): **{r['n_common']:,}**  ",
        f"Score mean: **{r['score_mean'][0]} -> {r['score_mean'][1]}**",
        "",
        "## Grade mix",
        "",
        "| Grade | Before | After | Delta |",
        "|---|---:|---:|---:|",
    ]
    for g in GRADES:
        L.append(f"| {g} | {mb[g]} | {ma[g]} | {ma[g] - mb[g]:+d} |")
    L += ["", "## Grade transitions (before -> after)", ""]
    L += [f"- {k}: {v}" for k, v in sorted(r["transitions"].items())]
    L += [
        "",
        f"## Wetland grade cap (D22): **{r['wetland_capped']['total']}** parcels "
        f"({r['wetland_capped']['in_old_top20']} were in the old top 20)",
        "",
        "## Top 20 stability",
        "",
        f"- kept: **{len(r['top20']['kept'])}** of {20}",
        f"- entered: {r['top20']['entered']}",
        f"- left: {r['top20']['left']}",
        "",
        "## 10 biggest rank movers",
        "",
        "| prop_id | rank (old->new) | score (old->new) | grade | why |",
        "|---|---|---|---|---|",
    ]
    for m in r["movers"]:
        L.append(f"| {m['prop_id']} | {m['rank'][0]}->{m['rank'][1]} | "
                 f"{m['score'][0]}->{m['score'][1]} | {m['grade'][0]}->{m['grade'][1]} | {m['why']} |")
    L.append("")
    return "\n".join(L)


def _read(path: Path) -> pd.DataFrame:
    df = pd.read_parquet(path)
    return df.drop(columns=[c for c in ("geometry",) if c in df.columns])


def main() -> None:
    fips = sys.argv[1] if len(sys.argv) > 1 else "48257"
    root = Path(__file__).resolve().parents[1]
    before = _read(root / f"data/interim/{fips}/phase2_before/scored.parquet")
    after = _read(root / f"data/interim/{fips}/scored.parquet")
    r = compare(before, after)
    out_dir = root / f"out/{fips}"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "phase2_compare.json").write_text(json.dumps(r, indent=2))
    (out_dir / "phase2_compare.md").write_text(to_markdown(r, fips))
    print(to_markdown(r, fips))


if __name__ == "__main__":
    main()
