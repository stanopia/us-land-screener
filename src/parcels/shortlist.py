"""shortlist: the best-ranked parcels that show no sign of being built on (D46).

`check-built` raises false alarms, so its flags must not change a score. But a false alarm
costs little when other good parcels are next in line. This step walks down the
ranking and passes over each parcel that a check questions, until the list is full:

- **shortlist.csv**: the leads to look at first. Each keeps its original rank and score.
- **set_aside.csv**: the better-ranked parcels passed over, and why, so a person can look
  at a photo and overrule the checks.

A person's own verdict (reviews file) beats every check. Nothing here feeds scoring, flags,
the funnel, the top 50 or any other output. No owner names or addresses. No network.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pandas as pd

from . import built_check, io, roll_check

OPEN, BUILT = "open", "built"
COLUMNS = ["rank", "prop_id", "grade", "score", "gis_acres", "nearest_city", "dist_city_mi",
           "offer_low", "offer_high", "flags", "checked_by", "maps_url"]
ASIDE_COLUMNS = ["rank", "prop_id", "grade", "score", "gis_acres", "nearest_city", "reason", "maps_url"]
REVIEW_COLUMNS = ["prop_id", "verdict"]


def read_reviews(path: Path) -> pd.DataFrame:
    """The person's verdicts, or an empty table. An unreadable verdict is an error, not a guess."""
    if not path.exists():
        return pd.DataFrame(columns=REVIEW_COLUMNS, dtype=str)
    r = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    if missing := [c for c in REVIEW_COLUMNS if c not in r.columns]:
        raise ValueError(f"{path}: missing column(s) {', '.join(missing)}")
    r = r[REVIEW_COLUMNS].apply(lambda c: c.str.strip())
    r["verdict"] = r["verdict"].str.lower()
    bad = r[~r["verdict"].isin([OPEN, BUILT]) | (r["prop_id"] == "")]
    if len(bad):
        raise ValueError(f"{path}: each row needs a prop_id and a verdict of {OPEN} or {BUILT}; "
                         f"check line {bad.index[0] + 2}")
    if r["prop_id"].duplicated().any():
        raise ValueError(f"{path}: {r.loc[r['prop_id'].duplicated(), 'prop_id'].iloc[0]} is listed twice")
    return r


def _same_run(scored: pd.DataFrame, check: pd.DataFrame, dec: int) -> bool:
    """True when a check file describes exactly these scored parcels in this order."""
    return (len(check) == len(scored)
            and (check["rank"].to_numpy() == scored["rank"].to_numpy()).all()
            and (check["prop_id"].to_numpy() == scored["prop_id"].to_numpy()).all()
            and (check["score"].round(dec).to_numpy() == scored["score"].round(dec).to_numpy()).all())


def judge(built: str, built_reason: str, land_use: str | None, roll_reason: str,
          verdict: str | None) -> tuple[bool, str]:
    """(keep, why). `why` names what cleared a kept parcel, or what set it aside. Land no
    check could see is set aside too: unknown must not read as open."""
    if verdict is not None:
        return verdict == OPEN, "your_review"
    reasons = [] if built == built_check.NO_SIGN else [built_reason or built]
    if land_use == roll_check.REVIEW:
        reasons.append(roll_reason)
    if reasons:
        return False, ";".join(reasons)
    return True, "built_check;county_roll" if land_use == roll_check.CONFIRMED else "built_check"


def build(scored: pd.DataFrame, built: pd.DataFrame, roll: pd.DataFrame | None,
          reviews: pd.DataFrame, cfg: dict) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """(shortlist, parcels passed over above its last row, reviewed IDs not used). `built`
    and `roll` must be row-aligned with `scored`, all by rank."""
    repeated = set(scored.loc[scored["prop_id"].duplicated(), "prop_id"])
    usable = set(scored["prop_id"]) - repeated  # one ID on two parcels: a verdict can't say which
    verdicts = {p: v for p, v in zip(reviews["prop_id"], reviews["verdict"]) if p in usable}
    unused = [p for p in reviews["prop_id"] if p not in usable]

    n = len(scored)
    land_use = roll["land_use_check"] if roll is not None else [None] * n
    roll_reason = roll["review_reason"].fillna("") if roll is not None else [""] * n
    res = [judge(*row) for row in zip(built["built_check"], built["built_reason"].fillna(""), land_use,
                                      roll_reason, [verdicts.get(p) for p in scored["prop_id"]])]
    g = scored.copy()
    g["keep"], g["why"] = [r[0] for r in res], [r[1] for r in res]
    g["maps_url"] = built["maps_url"].to_numpy()
    dec = cfg["output"]["csv_decimals"]
    g = g.round({"score": dec, "gis_acres": dec, "dist_city_mi": dec})

    keep = g[g["keep"]].head(cfg["shortlist"]["top_n"]).rename(columns={"why": "checked_by"})
    full = len(keep) == cfg["shortlist"]["top_n"]
    aside = g[~g["keep"] & ((g["rank"] < keep["rank"].max()) if full else True)]
    aside = aside.rename(columns={"why": "reason"})
    for c in ("offer_low", "offer_high"):  # same rule as the top-50 CSV (D9)
        keep[c] = keep[c].map(lambda v: "n/a" if pd.isna(v) else int(v))
    return keep[COLUMNS].reset_index(drop=True), aside[ASIDE_COLUMNS].reset_index(drop=True), unused


def run_shortlist(cfg: dict, root: Path) -> tuple[Path, Path, pd.DataFrame, pd.DataFrame, list[str]]:
    """Read the scored parcels and the check files; write both lists. Returns their paths,
    the tables and plain-language notes."""
    need = ["rank", "prop_id", "grade", "score", "gis_acres", "nearest_city", "dist_city_mi",
            "offer_low", "offer_high", "flags", "geometry"]
    scored: gpd.GeoDataFrame = io.read_geoparquet(io.resolve_path(root, cfg["interim"]["scored"]), columns=need)
    scored = pd.DataFrame(scored.drop(columns="geometry")).sort_values("rank", kind="stable").reset_index(drop=True)
    scored["prop_id"] = scored["prop_id"].astype(str)
    dec = cfg["output"]["csv_decimals"]

    def read_check(rel: str, command: str) -> pd.DataFrame | None:
        path = io.resolve_path(root, rel)
        if not path.exists():
            return None
        t = pd.read_csv(path, dtype={"prop_id": str})
        if not _same_run(scored, t, dec):
            raise ValueError(f"{path} is from a different run; run `parcels {command}` again")
        return t

    notes = []
    built = read_check(cfg["built_check"]["out"], "check-built")
    if built is None:
        raise ValueError("no built_check.csv for this county; run `parcels check-built` first")
    roll = read_check(cfg["county_rolls"]["out"], "check-roll")
    if roll is None:
        notes.append("county tax roll not used (no parcel_checks.csv; `parcels check-roll` makes it where available)")
    reviews_path = io.resolve_path(root, cfg["shortlist"]["reviews"])
    reviews = read_reviews(reviews_path)
    keep, aside, unused = build(scored, built, roll, reviews, cfg)
    if unused:
        notes.append(f"{len(unused)} review(s) not used, ID not scored or on more than one parcel: "
                     + ", ".join(unused[:5]))
    if len(keep) < cfg["shortlist"]["top_n"]:
        notes.append(f"WARNING: only {len(keep)} parcels passed. Parcels no check could see are set aside, not passed.")

    paths = [io.resolve_path(root, cfg["shortlist"][k]) for k in ("out", "set_aside")]
    paths[0].parent.mkdir(parents=True, exist_ok=True)
    for path, table in zip(paths, (keep, aside)):
        table.to_csv(path, index=False, lineterminator="\n", encoding="utf-8")
    return paths[0], paths[1], keep, aside, notes


def load(cfg: dict, root: Path, top50: pd.DataFrame) -> pd.DataFrame | None:
    """Dashboard only: the saved shortlist, or None when there is none or it is from an
    older run (a listed parcel that is in the top 50 must match it on rank, ID and score)."""
    path = io.resolve_path(root, cfg["shortlist"]["out"])
    if not path.exists():
        return None
    t = pd.read_csv(path, dtype={"prop_id": str})
    keys = ["rank", "prop_id", "score"]
    seen = t[t["rank"] <= len(top50)]
    return t if len(seen.merge(top50[keys], on=keys)) == len(seen) else None
