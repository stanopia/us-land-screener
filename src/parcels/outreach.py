"""outreach: build an owner mailing-list CSV for the top-N ranked parcels.

Phase 4 (P4-M1). The list is drawn ONLY from the public appraisal roll already
carried through the pipeline (owner name + mailing address columns mapped in
field_map) — no skip tracing, no third-party lookup. It therefore contains owner
PII and is written under out/{fips}/ (gitignored) and never committed; no mailing
column is added to the top-50 CSV, the map, the PDF, or the UI table.

`build_mailing_list` is pure (a DataFrame in, a DataFrame out) so it tests
offline. It adds two review aids the analyst asked for:
  * review_reason — the configured "check before mailing" flags present on the row
    (value_suspect, wetland_grade_cap) plus `incomplete_address` when a required
    mailing field is blank; and
  * dup_of_rank — when two ranked rows share the same (owner, mailing address),
    the later one points back to the first so one letter can cover both.
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from . import io, parcel_source

# The street-level mailing fields P4-M1 added: confined to this mailing list and
# asserted OUT of the top-50 CSV / map / PDF / UI table by tests. (owner_name,
# mail_city, mail_state and situs predate P4-M1 and already appear in those
# gitignored outputs, so they are deliberately not in this set.)
MAIL_ONLY_COLUMNS = ("mail_addr", "mail_line1", "mail_line2", "mail_zip")


class OutreachBlocked(Exception):
    """The parcel source's terms restrict using its owner data for mailings (D41)."""


def blocked_reason(cfg: dict) -> str | None:
    """Why this county's source can't be used for a mailing list, or None."""
    return parcel_source.spec(cfg).get("outreach_blocked") if cfg.get("parcels") else None


def _norm(value) -> str:
    """Uppercase, trim, and collapse internal whitespace for a match key. NA -> ''."""
    if pd.isna(value):
        return ""
    return re.sub(r"\s+", " ", str(value).strip().upper())


def _blank(value) -> bool:
    return pd.isna(value) or str(value).strip() == ""


def _offer(value) -> object:
    """Mirror export_csv: n/a where value_suspect left an offer null (D9)."""
    return "n/a" if pd.isna(value) else int(value)


def build_mailing_list(scored: pd.DataFrame, cfg: dict, top_n: int | None = None) -> pd.DataFrame:
    """Return the top-N owner mailing rows in configured column order (pure).

    Raises ValueError naming the missing columns when `scored` predates the
    mailing fields (a pre-P4-M1 interim), so callers can tell the user to re-run.
    """
    oc = cfg["outreach"]
    columns: list[str] = list(oc["columns"])
    computed = {"review_reason", "dup_of_rank"}
    required = [c for c in columns if c not in computed]

    missing = [c for c in required if c not in scored.columns]
    if missing:
        raise ValueError(
            "scored data is missing mailing columns: " + ", ".join(missing)
            + " — regenerate with `parcels run` (it predates the P4-M1 mailing fields)"
        )

    n = oc["top_n"] if top_n is None else top_n
    g = scored.sort_values("rank", kind="stable").head(n).copy().reset_index(drop=True)

    # review_reason: configured review flags present on the row + incomplete_address
    review_flags = set(oc["review_flags"])
    address_required = oc["address_required"]

    def _reason(row) -> str:
        present = {t for t in str(row["flags"]).split(";") if t} & review_flags
        if any(_blank(row[c]) for c in address_required):
            present = present | {"incomplete_address"}
        return ";".join(sorted(present))

    g["review_reason"] = g.apply(_reason, axis=1)

    # dup_of_rank: rows sharing the normalized dedupe key point back to the first
    # (lowest-rank) occurrence; blank keys and first occurrences stay empty.
    key = pd.Series(
        [" | ".join(_norm(r[c]) for c in oc["dedupe_key"]) for _, r in g.iterrows()],
        index=g.index,
    )
    first_rank = g["rank"].groupby(key).transform("first")
    is_blank_key = key.str.replace("|", "", regex=False).str.strip() == ""
    is_dup = (g["rank"] != first_rank) & ~is_blank_key
    g["dup_of_rank"] = [int(fr) if d else "" for d, fr in zip(is_dup, first_rank)]

    g["offer_low"] = g["offer_low"].map(_offer)
    g["offer_high"] = g["offer_high"].map(_offer)

    return g[columns].reset_index(drop=True)


def _load_and_build(cfg: dict, root: Path, top_n: int | None) -> pd.DataFrame:
    reason = blocked_reason(cfg)
    if reason:
        raise OutreachBlocked(reason)
    scored = io.read_geoparquet(io.resolve_path(root, cfg["interim"]["scored"]))
    return build_mailing_list(scored, cfg, top_n=top_n)


def run_export_mailing(cfg: dict, root: Path, top_n: int | None = None) -> tuple[Path, int]:
    """Write out/{fips}/owner_mailing_list.csv and return (path, rows)."""
    table = _load_and_build(cfg, root, top_n)
    path = io.resolve_path(root, cfg["outreach"]["csv"])
    path.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(path, index=False, lineterminator="\n")
    return path, len(table)


def mailing_list_bytes(cfg: dict, root: Path, top_n: int | None = None) -> bytes:
    """The mailing-list CSV as bytes (for the UI download; nothing written to disk)."""
    return _load_and_build(cfg, root, top_n).to_csv(index=False, lineterminator="\n").encode("utf-8")
