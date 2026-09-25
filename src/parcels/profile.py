"""profile: parcel count, vintage (tax_year), and per-field null rates.

The field map (DATA MODEL name -> source column) lives in config and is authored
from evidence. When it is incomplete, profile dumps the raw schema (bootstrap
mode) so the map can be written; it never guesses a mapping. See M1.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from . import io, parcel_source
from . import roads as roads_mod


def required_fields(cfg: dict) -> list[str]:
    p = cfg["profile"]
    return [p["id_field"], p["vintage_field"], *p["null_rate_fields"]]


def unmapped_fields(cfg: dict) -> list[str]:
    fm = parcel_source.field_map(cfg)
    out = []
    for f in required_fields(cfg):
        v = fm.get(f)
        # null or blank str is unmapped; a constant {value: X} counts as mapped
        if v is None or (isinstance(v, str) and v.strip() == ""):
            out.append(f)
    return out


def missing_source_columns(field_map: dict, columns) -> list[tuple[str, str]]:
    cols = set(columns)  # only str-mapped columns can be "missing"; null/const are not
    return [(dm, src) for dm, src in field_map.items() if isinstance(src, str) and src not in cols]


def is_null(s: pd.Series) -> pd.Series:
    """True where a value is missing OR (for text) blank/whitespace-only."""
    n = s.isna()
    if s.dtype == object or str(s.dtype).startswith("str"):
        stripped = s.astype("string").str.strip()
        n = n | stripped.isna() | stripped.eq("")
    return n.fillna(False).astype(bool)


def _short_dtype(dtype) -> str:
    if pd.api.types.is_integer_dtype(dtype):
        return "int"
    if pd.api.types.is_float_dtype(dtype):
        return "float"
    if pd.api.types.is_numeric_dtype(dtype):
        return "num"
    return "str"


def _pct(n: int, total: int) -> str:
    return f"{(100.0 * n / total):.1f}%" if total else "-"


def describe_schema(df: pd.DataFrame, sample_values: int, top_values: int) -> pd.DataFrame:
    rows = []
    n = len(df)
    for col in df.columns:
        s = df[col]
        nul = int(is_null(s).sum())
        non_null = n - nul
        distinct_nonnull = s[~is_null(s)]
        samples = list(pd.unique(distinct_nonnull))[:sample_values]
        top = s[~is_null(s)].value_counts().head(top_values)
        rows.append(
            {
                "column": col,
                "dtype": _short_dtype(s.dtype),
                "non_null": non_null,
                "null%": _pct(nul, n),
                "n_uniq": int(s[~is_null(s)].nunique()),
                "samples": " | ".join(str(x) for x in samples),
                "top": " ; ".join(f"{k} ({v})" for k, v in top.items()),
            }
        )
    return pd.DataFrame(rows)


def name_match_hints(required: list[str], columns) -> list[tuple[str, str]]:
    """Exact case-insensitive equality only — informational, never applied."""
    lower = {c.lower(): c for c in columns}
    out = [(f, lower[f.lower()]) for f in required if f.lower() in lower]
    return sorted(out)


def null_rate_table(df: pd.DataFrame, field_map: dict, fields: list[str]) -> pd.DataFrame:
    n = len(df)
    rows = []
    for f in fields:
        src = field_map.get(f)
        if parcel_source.is_const(src):
            rows.append({"field": f, "source": f"(const {src['value']})", "dtype": "-", "n": n,
                         "nulls": "-", "null%": "-", "n_uniq": "-", "zeros": "-", "usable": "-"})
            continue
        if src is None or src not in df.columns:
            rows.append(
                {
                    "field": f,
                    "source": src or "-",
                    "dtype": "-",
                    "n": n,
                    "nulls": "-",
                    "null%": "-",
                    "n_uniq": "-",
                    "zeros": "-",
                    "usable": "-",
                }
            )
            continue
        s = df[src]
        nul = int(is_null(s).sum())
        row = {
            "field": f,
            "source": src,
            "dtype": _short_dtype(s.dtype),
            "n": n,
            "nulls": nul,
            "null%": _pct(nul, n),
            "n_uniq": int(s[~is_null(s)].nunique()),
        }
        if pd.api.types.is_numeric_dtype(s.dtype):
            row["zeros"] = int((s == 0).sum())
            row["usable"] = int((s.notna() & (s > 0)).sum())
        else:
            row["zeros"] = "-"
            row["usable"] = "-"
        rows.append(row)
    return pd.DataFrame(rows)


def vintage_summary(df: pd.DataFrame, column: str) -> pd.Series:
    return df[column].value_counts(dropna=False).sort_index()


def token_counts(s: pd.Series, sep: str = ",") -> pd.Series:
    """Split comma-combined codes into tokens and count them (blank kept)."""
    ss = s.astype("string").str.strip()
    blank = int((ss.isna() | ss.eq("")).sum())
    toks = ss[~(ss.isna() | ss.eq(""))].str.split(sep).explode().str.strip()
    vc = toks.value_counts()
    if blank:
        vc = pd.concat([vc, pd.Series({"(blank)": blank})])
    return vc.sort_values(ascending=False)


def field_presence(df: pd.DataFrame, name: str, top_values: int) -> str:
    if name not in df.columns:
        return f"{name}: ABSENT"
    vc = df[name].value_counts(dropna=False).head(top_values)
    vals = " ; ".join(f"{k} ({v})" for k, v in vc.items())
    return f"{name}: present -> {vals}"


def run_profile(cfg: dict, root: Path, source: str | None, rows: int | None, schema: bool):
    """Return (exit_code, text)."""
    src_name = source or cfg["profile"]["source"]
    spec = cfg["raw"].get(src_name)
    if spec is None:
        return 1, f"profile: unknown source '{src_name}'"
    if spec.get("kind") != "vector":
        return 1, f"profile: source '{src_name}' is not a vector source"

    directory = io.resolve_path(root, spec["dir"])
    try:
        cands = io.discover(directory, spec.get("glob", "*"))
        ref, notes = io.select_vector(src_name, cands, spec.get("layer"))
        info = io.inspect_vector(src_name, ref)
        df = io.read_attributes(ref, max_rows=rows, encoding=spec.get("encoding"))
    except io.DataError as e:
        return 1, str(e)

    L: list[str] = [
        f"profile: {src_name}",
        f"  path: {ref.path.name} [{info.layer}]  crs={info.crs}",
        f"  rows loaded: {len(df)} of {info.features if info.features >= 0 else 'unknown'}",
    ]
    for nnote in notes:
        L.append(f"  note: {nnote}")

    is_default = src_name == cfg["profile"]["source"]
    sd = cfg["profile"]["schema_dump"]

    if is_default:
        fm = parcel_source.field_map(cfg)
        sp = parcel_source.spec(cfg)
        L.append(f"  parcel source: {sp['name']} ({sp['label']}; field_map.{sp['field_map']})")
        unmapped = unmapped_fields(cfg)
        missing = missing_source_columns(fm, df.columns)
        if unmapped or missing:  # bootstrap mode
            L.append(f"\n  raw schema (author field_map.{sp['field_map']} from this — never guess):")
            L.append(
                describe_schema(df, sd["sample_values"], sd["top_values"]).to_string(index=False)
            )
            hints = name_match_hints(required_fields(cfg), df.columns)
            if hints:
                L.append(
                    "\n  name-match hints (exact-name only; verify sample values, never applied):"
                )
                for f, c in hints:
                    L.append(f"    {f} ~= {c}")
            if unmapped:
                L.append(f"\n  field_map.{sp['field_map']} incomplete: unmapped={unmapped}")
            if missing:
                L.append(f"  mapped columns not found in data: {missing}")
            return 1, "\n".join(L)

        # map complete
        if schema:
            L.append("\n  raw schema:")
            L.append(
                describe_schema(df, sd["sample_values"], sd["top_values"]).to_string(index=False)
            )
        id_name, v_name = cfg["profile"]["id_field"], cfg["profile"]["vintage_field"]
        idf, vf = fm.get(id_name), fm.get(v_name)
        if isinstance(idf, str) and idf in df.columns:
            L.append(f"\n  parcel count: {len(df)}  (distinct {id_name}: {df[idf].nunique()})")
        else:
            detail = f"constant {idf['value']}" if parcel_source.is_const(idf) else "unmapped"
            L.append(f"\n  parcel count: {len(df)}  ({id_name}: {detail})")
        L.append(f"  vintage ({v_name}):")
        if isinstance(vf, str) and vf in df.columns:
            for k, v in vintage_summary(df, vf).items():
                L.append(f"    {k}: {v}")
        elif parcel_source.is_const(vf):
            L.append(f"    constant: {vf['value']}")
        else:
            L.append("    unmapped")
        L.append("\n  null-rate table (nulls include blank/whitespace):")
        tbl = null_rate_table(df, fm, cfg["profile"]["null_rate_fields"])
        L.append(tbl.to_string(index=False))
        # land-use token distribution (evidence for the M2 use-filter / D14)
        lu = fm.get("stat_land_use")
        if isinstance(lu, str) and lu in df.columns:
            L.append(f"\n  land-use tokens (stat_land_use={lu}, comma-split, top 20):")
            for k, v in token_counts(df[lu]).head(20).items():
                L.append(f"    {k}: {v}")
        return 0, "\n".join(L)

    # non-default vector source: schema dump + targeted presence checks
    L.append("\n  raw schema:")
    L.append(describe_schema(df, sd["sample_values"], sd["top_values"]).to_string(index=False))
    if src_name == "nfhl":
        L.append(
            "\n  " + field_presence(df, cfg["exclusions"]["flood"]["sfha_field"], sd["top_values"])
        )
    if src_name == "roads":
        if "roads" not in cfg:
            L.append("\n  config has no roads: block")
        else:
            sp = roads_mod.spec(cfg)
            L.append(f"\n  road source: {sp['name']} ({sp['label']})")
            for f in roads_mod.required_fields(sp):
                L.append("  " + field_presence(df, f, 20))
    return 0, "\n".join(L)
