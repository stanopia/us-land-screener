"""parcel_normalize: turn a state's raw parcel attributes into loadable columns.

Statewide parcel layers often publish numbers as text, a mailing address as one line,
or taxable and exempt classes in two columns. `normalize` applies the steps a source
declares in `fetch.<key>.normalize` (config.yaml), once, at download time, and returns
an audit of everything it changed or could not read. The audit goes into the county's
fetch manifest, so a gap in the source is reported instead of guessed at.

Pure: a frame in, a frame + audit out. No network, no files. Steps run in this order:
  drop_ids        rows whose id is a map label (ROW, WATER, ...) or blank, not a parcel
  numeric         text -> number; unreadable text becomes null and is counted
  fill_difference a null column = minuend - subtrahend, where both are present
  join            several code columns -> one comma-separated column, blanks skipped
  extract         a regex group from a text column -> a new column (no match = null)
"""

from __future__ import annotations

import pandas as pd


def _clean_text(s: pd.Series) -> pd.Series:
    """Trimmed text with blanks as null."""
    t = s.astype("string").str.strip()
    return t.mask(t.eq("").fillna(False))


def normalize(gdf, spec: dict | None):
    """Return (normalized copy, audit dict). An unknown step or column raises."""
    spec = spec or {}
    unknown = set(spec) - {"drop_ids", "numeric", "fill_difference", "join", "extract"}
    if unknown:
        raise ValueError(f"unknown normalize steps: {sorted(unknown)}")
    out = gdf.copy()
    audit: dict = {"rows_in": int(len(out))}

    d = spec.get("drop_ids")
    if d:
        ids = _clean_text(out[d["column"]])
        label = ids.str.upper().isin([str(v).upper() for v in d["values"]]).fillna(False)
        drop = (label | ids.isna()).astype(bool)
        audit["dropped_non_parcels"] = int(drop.sum())
        out = out.loc[~drop].reset_index(drop=True)

    unreadable = {}
    for col in spec.get("numeric") or []:
        text = _clean_text(out[col])
        num = pd.to_numeric(text, errors="coerce").astype("float64")
        bad = int((num.isna() & text.notna()).sum())
        if bad:
            unreadable[col] = bad
        out[col] = num
    if unreadable:
        audit["unreadable_numbers"] = unreadable

    for col, f in (spec.get("fill_difference") or {}).items():
        diff = out[f["minuend"]] - out[f["subtrahend"]]
        fill = out[col].isna() & diff.notna()
        out[col] = out[col].where(~fill, diff)
        audit.setdefault("filled_by_difference", {})[col] = int(fill.sum())

    for col, parts in (spec.get("join") or {}).items():
        texts = [_clean_text(out[p]) for p in parts]
        out[col] = [",".join(v for v in row if not pd.isna(v)) or None for row in zip(*texts)]

    for col, e in (spec.get("extract") or {}).items():
        out[col] = _clean_text(out[e["from"]]).str.extract(e["regex"], expand=False).astype(object)
        out[col] = out[col].where(out[col].notna(), None)

    audit["rows_out"] = int(len(out))
    audit["null_counts"] = {c: int(out[c].isna().sum()) for c in out.columns
                            if c != out.geometry.name}
    return out, audit
