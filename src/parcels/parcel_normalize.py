"""parcel_normalize: turn a state's raw parcel attributes into loadable columns.

Statewide parcel layers often publish numbers as text, a mailing address as one line,
or taxable and exempt classes in two columns. `normalize` applies the steps a source
declares in `fetch.<key>.normalize` (config.yaml), once, at download time, and returns
an audit of everything it changed or could not read. The audit goes into the county's
fetch manifest, so a gap in the source is reported instead of guessed at.

Pure: a frame in, a frame + audit out. No network, no files. Steps run in this order:
  drop_ids        rows whose id is a map label (ROW, WATER, ...) or blank, not a parcel
  numeric         text -> number; unreadable text becomes null and is counted
  difference      minuend - subtrahend -> a new column (null if either is null)
  fill_difference a null column = minuend - subtrahend, where both are present
  join            several code columns -> one comma-separated column, blanks skipped
  need_values     a numeric column with no value above 0 anywhere -> stop with an error
  year_of         the latest year in an ArcGIS date column -> one constant year column
  extract         a regex group from a text column -> a new column (no match = null)
  classify        text columns -> one label: the first rule whose regex matches, else null
  sum             required columns added up (null if any is null), plus optional ones if present
  blank_where     a copy of a column, null on rows whose other column matches a regex
  merge_parts     pieces of one parcel that carry the same record -> one multi-part shape
  blank_groups    names the towns where a column is empty on every parcel, or on most (audit only)
"""

from __future__ import annotations

import pandas as pd

AUDIT_NAME = "audit.json"    # written beside the downloaded parcels; `summary` reads it


def _clean_text(s: pd.Series) -> pd.Series:
    """Trimmed text with blanks as null."""
    t = s.astype("string").str.strip()
    return t.mask(t.eq("").fillna(False))


def join_roll(polys, roll, spec: dict):
    """Attach an assessor table to parcel shapes on `key`. Several tax records can share
    one shape (condos, lots assessed apart): their values are added up, their `codes` (read
    with a regex) are listed together, and the rest comes from the record with the highest `first_by`. A shape with
    no record keeps blank attributes. Returns (joined copy, audit)."""
    key = spec["key"]
    r = roll[roll[key].notna()].sort_values([spec["first_by"], spec["id"]], ascending=[False, True],
                                            kind="stable")
    for col, e in spec["codes"].items():
        r[col] = _clean_text(r[e["from"]]).str.extract(e["regex"], expand=False)
    g = r.groupby(key, sort=False)
    one = r.drop_duplicates(key, keep="first").set_index(key)
    for c in spec["sum"]:
        one[c] = g[c].sum(min_count=1)
    for c in spec["codes"]:
        one[c] = g[c].agg(lambda s: ",".join(sorted(set(s.dropna()))) or None)
    out = polys.merge(one.reset_index(), on=key, how="left", validate="many_to_one")
    audit = {"shapes_without_a_record": int((~polys[key].isin(one.index)).sum()),
             "records_without_a_shape": int((~roll[key].isin(polys[key])).sum()),
             "shapes_with_several_records": int(polys[key].map(g.size()).gt(1).sum())}
    return out, audit


def normalize(gdf, spec: dict | None):
    """Return (normalized copy, audit dict). An unknown step or column raises."""
    spec = spec or {}
    unknown = set(spec) - {"drop_ids", "numeric", "fill_difference", "need_values", "year_of",
                           "join", "extract", "classify", "sum", "blank_where", "blank_groups",
                           "merge_parts", "difference"}
    if unknown:
        raise ValueError(f"unknown normalize steps: {sorted(unknown)}")
    out = gdf.copy()
    audit: dict = {"rows_in": int(len(out))}

    drops = spec.get("drop_ids") or []
    for d in [drops] if isinstance(drops, dict) else drops:
        ids = _clean_text(out[d["column"]])
        label = ids.str.upper().isin([str(v).upper() for v in d["values"]]).fillna(False)
        drop = (label | ids.isna()).astype(bool)
        audit["dropped_non_parcels"] = audit.get("dropped_non_parcels", 0) + int(drop.sum())
        out = out.loc[~drop].reset_index(drop=True)

    mp = spec.get("merge_parts")
    if mp:
        # only when every column but the row number agrees: one record drawn in several pieces
        by = [c for c in out.columns if c not in (out.geometry.name, mp["row_id"])]
        part = out.duplicated(by, keep=False) & ~out.geometry.to_wkb().duplicated(keep=False)
        if part.any():
            merged = out[part].dissolve(by=by, dropna=False, aggfunc="first").reset_index()
            audit["pieces_merged"] = int(part.sum() - len(merged))
            out = pd.concat([out[~part], merged[out.columns]], ignore_index=True)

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

    for col, e in (spec.get("classify") or {}).items():
        text = out[e["from"][0]].fillna("").astype(str).str.strip()
        for c in e["from"][1:]:
            text = text + "|" + out[c].fillna("").astype(str).str.strip()
        label = pd.Series(None, index=out.index, dtype=object)
        for name, regex in e["rules"]:
            hit = text.str.contains(regex, case=False, regex=True) & label.isna()
            label = label.mask(hit, name)
        out[col] = label.where(label.notna(), None)
        audit.setdefault("classified", {})[col] = {str(k): int(v) for k, v in
                                                   out[col].value_counts().sort_index().items()}

    for col, f in (spec.get("sum") or {}).items():
        total = out[f["of"]].sum(axis=1, min_count=len(f["of"]), skipna=False)
        for c in f.get("plus_if_present") or []:
            audit.setdefault("optional_part_blank", {})[c] = int((out[c].isna() & total.notna()).sum())
            total = total + out[c].fillna(0)
        out[col] = total

    for col, f in (spec.get("difference") or {}).items():
        out[col] = out[f["minuend"]] - out[f["subtrahend"]]
        audit.setdefault("negative_differences", {})[col] = int((out[col] < 0).sum())

    for col, b in (spec.get("blank_where") or {}).items():
        hit = out[b["column"]].fillna("").astype(str).str.contains(b["regex"], regex=True)
        audit.setdefault("blanked", {})[col] = int((hit & out[b["from"]].notna()).sum())
        out[col] = out[b["from"]].mask(hit)

    bg = spec.get("blank_groups")
    if bg:
        blank = out[bg["column"]].isna().groupby(out[bg["by"]].fillna("")).mean()

        def names(picked):
            return sorted(str(k).title() if str(k).isupper() else str(k) for k in blank.index[picked] if k)

        audit["groups_without_values"] = names(blank == 1)
        audit["groups_mostly_without"] = names((blank >= bg["mostly"]) & (blank < 1))
        audit["missing_there"] = bg["what"]

    # A county that reports 0 (or nothing) for every parcel hasn't published the column.
    # Reading those zeros as "no buildings" would let every house through as vacant land.
    empty = [c for c in spec.get("need_values") or [] if not (out[c] > 0).any()]
    if empty:
        raise ValueError(f"this county publishes no usable {' or '.join(empty)}, so vacant land "
                         "can't be told apart or valued; use your own parcel file instead "
                         "(parcels.source: file)")

    for col, src in (spec.get("year_of") or {}).items():
        when = pd.to_datetime(out[src], unit="ms", errors="coerce")
        if when.isna().all():
            raise ValueError(f"no readable date in {src}")
        out[col] = int(when.max().year)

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
