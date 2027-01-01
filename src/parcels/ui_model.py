"""ui_model: pure view-model helpers for the Streamlit dashboard (D19).

Everything the dashboard needs that can be computed without Streamlit lives here
so it is testable offline (the project's pattern: pure functions, no I/O beyond
reading the pipeline's own outputs). **No `streamlit` import in this module** —
a test asserts that, so the model stays reusable and unit-testable.

The county list is built from the committed 254-county Texas table
(`tx_counties.json`) plus any FIPS already present on disk, using cheap templated
path checks — never `resolve_county` per county (that deep-copies the config).
Only the *selected* county is resolved, in the app.
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote, quote_plus

import pandas as pd

from . import built_check, io, shortlist, staleness, summary
from .config import CONFIG_ENV, ROOT_ENV, Locations, locate  # noqa: F401 (re-exported)

_TX_COUNTIES_PATH = Path(__file__).with_name("tx_counties.json")


# --- config / county discovery ---------------------------------------------


def locate_workspace() -> Locations:
    """The config + writable root for the dashboard — same rule as the CLI: honor
    PARCELS_CONFIG/PARCELS_ROOT (exported by `parcels ui`), else walk up from the
    Streamlit cwd, else the packaged default."""
    return locate()


def locate_config() -> Path:          # kept for callers of the old name
    return locate_workspace().config


def streamlit_flags(toml_path: Path) -> list[str]:
    """`streamlit run` flags equivalent to a .streamlit/config.toml, so an installed
    tool keeps the no-telemetry / no-email-prompt settings even in a workspace that
    has no such file. Pure; stdlib tomllib; booleans rendered as true/false."""
    with open(toml_path, "rb") as fh:
        data = tomllib.load(fh)
    flags: list[str] = []
    for section, opts in data.items():
        for key, val in opts.items():
            rendered = "true" if val is True else "false" if val is False else str(val)
            flags += [f"--{section}.{key}", rendered]
    return flags


@lru_cache(maxsize=1)
def load_tx_counties() -> dict[str, str]:
    """{fips: '<Name> County, TX'} for all 254 TX counties (committed table)."""
    return json.loads(_TX_COUNTIES_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_state_counties() -> dict[str, str]:
    """{fips: '<Name> County, <ST>'} for the other states with automatic parcel
    downloads (committed table, from the Census 2020 county reference)."""
    return json.loads(Path(__file__).with_name("state_counties.json").read_text(encoding="utf-8"))


@dataclass(frozen=True)
class CountyOption:
    fips: str
    name: str
    has_raw: bool
    has_outputs: bool
    last_run: datetime | None


def list_counties(cfg_raw: dict, root: Path) -> list[CountyOption]:
    """Every selectable county, sorted by name. `cfg_raw` is the UNexpanded config
    (paths still hold `{fips}`); existence is checked with a cheap string replace
    so this stays fast enough to run on every Streamlit rerun."""
    # TX plus every state the config can download parcels for (D41)
    auto = (cfg_raw.get("parcels") or {}).get("state_sources") or {}
    table = load_tx_counties() | {f: n for f, n in load_state_counties().items() if f[:2] in auto}
    fips_set = set(table)
    # include any county already on disk even if (somehow) absent from the table
    for base in ("data/raw", "data/interim", "out"):
        d = io.resolve_path(root, base)
        if d.is_dir():
            for child in d.iterdir():
                if child.is_dir() and len(child.name) == 5 and child.name.isdigit():
                    fips_set.add(child.name)

    raw_tpl = cfg_raw["raw"]["parcels"]["dir"]
    sum_tpl = cfg_raw["output"]["run_summary"]
    man_tpl = cfg_raw.get("interim", {}).get("manifest", "data/raw/{fips}/manifest.json")
    options: list[CountyOption] = []
    for f in fips_set:
        raw_dir = io.resolve_path(root, raw_tpl.replace("{fips}", f))
        has_raw = raw_dir.is_dir() and any(raw_dir.iterdir())
        sum_path = io.resolve_path(root, sum_tpl.replace("{fips}", f))
        has_outputs = sum_path.exists()
        last_run = datetime.fromtimestamp(sum_path.stat().st_mtime) if has_outputs else None
        # TX counties come from the committed table; a non-TX county on disk is named
        # from its fetch manifest (a user-supplied parcel file), else the bare-FIPS fallback.
        name = table.get(f) or _disk_county_name(root, man_tpl, f) or f"County {f}"
        options.append(CountyOption(f, name, has_raw, has_outputs, last_run))
    return sorted(options, key=lambda o: o.name)


def keep_labels(shown: dict[str, str], current: dict[str, str]) -> dict[str, str]:
    """`shown` with any new county added. A label already shown never changes."""
    for fips, label in current.items():
        shown.setdefault(fips, label)
    return shown


def _disk_county_name(root: Path, man_tpl: str, fips: str) -> str | None:
    """county_name from a county's fetch manifest, if present (cheap; None on any miss)."""
    try:
        man = json.loads(io.resolve_path(root, man_tpl.replace("{fips}", fips)).read_text(encoding="utf-8"))
        name = man.get("county_name")
        return str(name) if name else None
    except (OSError, ValueError):
        return None


def output_paths(cfg: dict, root: Path) -> dict[str, Path]:
    """Resolved output paths for the active (already county-resolved) cfg."""
    return {
        "csv": io.resolve_path(root, cfg["output"]["csv"]),
        "map": io.resolve_path(root, cfg["output"]["map"]),
        "pdf": io.resolve_path(root, cfg["output"]["pdf"]),
        "run_summary": io.resolve_path(root, cfg["output"]["run_summary"]),
        "manifest": io.resolve_path(root, cfg["interim"]["manifest"]),
    }


# --- funnel / flags / caveats ----------------------------------------------


def _threshold_suffixes(cfg: dict) -> dict[str, str]:
    """Human threshold hints appended to funnel labels, read defensively from the
    real filter/exclusion config so nothing is duplicated as a magic number."""
    f = cfg.get("filters", {})
    ex = cfg.get("exclusions", {})
    out: dict[str, str] = {}
    if "acres_min" in f and "acres_max" in f:
        out["acreage"] = f" ({f['acres_min']} to {f['acres_max']} acres)"
    if "max_pct_area" in ex.get("flood", {}):
        out["excl_flood"] = f" ({ex['flood']['max_pct_area']}% of the parcel at most)"
    if "max_dist_m" in ex.get("frontage", {}):
        out["excl_frontage"] = f" (within {ex['frontage']['max_dist_m']} m)"
    return out


def funnel_table(funnel: list[dict], cfg: dict) -> pd.DataFrame:
    """Funnel stages as a DataFrame: stage, label, remaining, removed, share_pct
    (remaining as a percentage of the first stage's count)."""
    labels = cfg.get("ui", {}).get("funnel_labels", {})
    suffix = _threshold_suffixes(cfg)
    total = funnel[0]["remaining"] if funnel else 0
    rows = []
    for st in funnel:
        stage = st["stage"]
        rows.append({
            "stage": stage,
            "label": labels.get(stage, stage) + suffix.get(stage, ""),
            "remaining": st["remaining"],
            "removed": st["removed"],
            "share_pct": round(st["remaining"] / total * 100, 1) if total else 0.0,
        })
    return pd.DataFrame(rows, columns=["stage", "label", "remaining", "removed", "share_pct"])


def flag_counts(flags: pd.Series) -> dict[str, int]:
    """Count each `;`-joined flag across the rows, sorted by count desc then name.
    Pass the column as df['flags'] (never df.flags)."""
    counts: dict[str, int] = {}
    for cell in flags.fillna(""):
        for f in str(cell).split(";"):
            f = f.strip()
            if f:
                counts[f] = counts.get(f, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


@dataclass(frozen=True)
class Caveat:
    flag: str
    count: int
    total: int
    text: str


def caveats(counts: dict[str, int], glossary: dict[str, str], total: int) -> list[Caveat]:
    """One Caveat per flag present in the top N; unknown flags get a visible
    placeholder rather than being hidden."""
    placeholder = "no description configured (add it to config ui.flag_glossary)"
    return [Caveat(flag, count, total, glossary.get(flag, placeholder))
            for flag, count in counts.items()]


def vacancy_warning(counts: dict[str, int], rows: int) -> str | None:
    """The always-visible dashboard warning for leads whose vacancy is only inferred
    (imp_zero_fallback, D43); None when no listed parcel has the flag."""
    n = counts.get("imp_zero_fallback", 0)
    if not n:
        return None
    return (
        f"**Check these are still vacant.** {n} of the top {rows} parcels have no usable "
        "land-use code. They count as vacant only because the tax roll shows no building "
        "value, and the roll can miss recent construction. Look at a recent aerial photo first."
    )


# --- top-50 table -----------------------------------------------------------


def filter_top50(
    df: pd.DataFrame,
    grades: list[str] | None = None,
    acres: tuple[float, float] | None = None,
    flags_any: list[str] | None = None,
    query: str = "",
    search_columns: list[str] | None = None,
) -> pd.DataFrame:
    """Filter the top-50 rows by grade, acreage range, any-of flags, and a
    case-insensitive substring over `search_columns` (pure; returns a view)."""
    out = df
    if grades:
        out = out[out["grade"].isin(grades)]
    if acres:
        lo, hi = acres
        out = out[(out["gis_acres"] >= lo) & (out["gis_acres"] <= hi)]
    if flags_any:
        out = out[out["flags"].apply(
            lambda s: any(f in str(s).split(";") for f in flags_any))]
    if query and search_columns:
        q = query.strip().lower()
        cols = [c for c in search_columns if c in out.columns]
        mask = pd.Series(False, index=out.index)
        for c in cols:
            mask = mask | out[c].astype(str).str.lower().str.contains(q, na=False, regex=False)
        out = out[mask]
    return out


def table_view(df: pd.DataFrame, columns: list[str]) -> tuple[pd.DataFrame, list[str]]:
    """Return (df with the configured columns that exist, in order; list of any
    configured columns missing from the data — surfaced, not dropped silently)."""
    present = [c for c in columns if c in df.columns]
    missing = [c for c in columns if c not in df.columns]
    return df[present], missing


# --- freshness banner / CAD links ------------------------------------------

_HINT_SEP = " — "  # staleness.assess joins "<source>: <human> — <fix hint>" with this


def clean_freshness_warnings(block: dict, labels: dict[str, str] | None = None) -> list[str]:
    """The UI-only view of the staleness `warnings`: the human message without the
    trailing CLI fix hint. The SAME warning strings feed `parcels freshness`/`run`
    stdout (a byte-identical proof), so the hint is stripped HERE, never in
    staleness.py. "unknown" warnings carry no separator and pass through unchanged."""
    out: list[str] = []
    for w in block.get("warnings", []):
        head = w.partition(_HINT_SEP)[0].rstrip()
        source, colon, rest = head.partition(":")
        if labels and colon and source in labels:
            head = f"{labels[source]}:{rest}".replace(": vintage ", ": data from ")
        if head:
            out.append(head)
    return out


def plain_flags(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """The table with its flag codes in plain words (the CSV keeps the codes)."""
    if "flags" not in df.columns:
        return df
    return df.assign(flags=["; ".join(summary.flag_labels(f, cfg)) for f in df["flags"].fillna("")])


# Streamlit LinkColumn display_text regex. In streamlit 1.64 a display_text string is
# treated as a regex ONLY when it contains parentheses, and is compiled with the `u`
# flag — so it must contain NO escapes. Keep it EXACTLY `#([^#]*)$`: it captures the
# `#<prop_id>` fragment that cad_url appends, so the cell shows the id while the link
# opens the record (the frontend URL-decodes the captured group).
CAD_LINK_DISPLAY_TEXT = r"#([^#]*)$"


def cad_url(prop_id, fips: str, county: str,
            templates: dict | None, fallback: str | None,
            tax_year: int | str | None = None) -> str | None:
    """Build one parcel's County Appraisal District record URL (pure; UI only).

    Picks `templates[fips]` else `fallback`, formats {prop_id} (URL-encoded),
    {county} (URL-encoded), and {tax_year} (the scored roll year; "" when unknown,
    which a query-param template renders as an empty value the CAD ignores), then
    appends `#<prop_id>` so the table cell can display the id via CAD_LINK_DISPLAY_TEXT.
    Returns None for a blank/NA prop_id; raises ValueError on a malformed template
    (no {prop_id}, a stray '#', or no source)."""
    if pd.isna(prop_id):
        return None
    pid_raw = str(prop_id).strip()
    if not pid_raw:
        return None
    template = (templates or {}).get(fips) or fallback
    if not template:
        raise ValueError(
            f"no ui.cad_url_templates entry for {fips} and no ui.cad_url_fallback")
    if "{prop_id}" not in template:
        raise ValueError(f"CAD URL template for {fips} has no {{prop_id}}: {template!r}")
    if "#" in template:
        raise ValueError(
            f"CAD URL template for {fips} must not contain '#' (reserved for the id "
            f"fragment): {template!r}")
    pid = quote(pid_raw, safe="")  # quote, not quote_plus: '+' -> %2B, decodes back to '+'
    ty = "" if tax_year is None else quote(str(tax_year), safe="")
    try:
        url = template.format(prop_id=pid, county=quote_plus(county or ""), tax_year=ty)
    except (KeyError, IndexError) as e:
        raise ValueError(
            f"unknown placeholder in CAD URL template for {fips}: {template!r}") from e
    return f"{url}#{pid}"


def with_cad_links(df: pd.DataFrame, fips: str, county: str,
                   templates: dict | None, fallback: str | None,
                   tax_year: int | str | None = None) -> pd.DataFrame:
    """A copy of `df` with prop_id replaced by its CAD record URL (display only; the
    input is never mutated). A frame with no prop_id column is returned unchanged.
    Call AFTER filtering/search, which run on the real prop_id values."""
    if "prop_id" not in df.columns:
        return df
    return df.assign(prop_id=df["prop_id"].map(
        lambda p: cad_url(p, fips, county, templates, fallback, tax_year)))


# --- the whole dashboard ----------------------------------------------------


@dataclass(frozen=True)
class Dashboard:
    county: str
    fips: str
    tax_year: int | None
    generated_at: datetime | None
    acquired_at: str | None
    sources: list[dict] | None
    funnel: list[dict]
    scored: int
    grades: dict[str, int]
    value_suspect: int
    acs_window: dict | None
    notes: list[str]
    provisional: str | None  # why the grades may still change (D65)
    top50: pd.DataFrame
    flag_counts: dict[str, int]
    caveats: list[Caveat]
    staleness: dict | None
    shortlist: pd.DataFrame | None = None  # only after `parcels shortlist` (D46)


def load_dashboard(cfg: dict, root: Path, today: date | None = None) -> Dashboard | None:
    """Assemble a Dashboard from a county's run_summary.json + top50.csv (+ the
    optional fetch manifest). Returns None when there are no results yet.

    Data freshness is recomputed LIVE (as of `today`, default now) rather than read
    from the run_summary block, since the dashboard may be opened long after a run."""
    paths = output_paths(cfg, root)
    if not paths["run_summary"].exists():
        return None
    s = json.loads(paths["run_summary"].read_text(encoding="utf-8"))

    top50 = pd.read_csv(
        paths["csv"], dtype={"prop_id": str, "geo_id": str, "tract_geoid": str}
    )
    top50["flags"] = top50["flags"].fillna("") if "flags" in top50.columns else ""
    for col in ("offer_low", "offer_high"):
        if col in top50.columns:  # "n/a" -> NA so the column sorts numerically and renders blank
            top50[col] = pd.to_numeric(top50[col], errors="coerce").astype("Int64")

    if "built_check" in cfg:  # a workspace config copied before D45 has no such block
        top50 = built_check.add_to_view(top50, io.resolve_path(root, cfg["built_check"]["out"]))

    short = shortlist.load(cfg, root, top50) if "shortlist" in cfg else None
    if short is not None:  # "n/a" -> NA, as for the top 50
        for col in ("offer_low", "offer_high"):
            short[col] = pd.to_numeric(short[col], errors="coerce").astype("Int64")

    acquired_at, sources = None, None
    if paths["manifest"].exists():
        try:
            man = json.loads(paths["manifest"].read_text(encoding="utf-8"))
            acquired_at = man.get("acquired_at")
            sources = man.get("sources")
        except (OSError, ValueError):
            pass

    counts = flag_counts(top50["flags"]) if "flags" in top50.columns else {}
    glossary = cfg.get("ui", {}).get("flag_glossary", {})
    total = int(s.get("scored") or len(top50))
    provisional = s["notes"][0] if s.get("provisional") else None  # summary puts it first
    return Dashboard(
        county=s.get("county") or cfg["project"]["county_name"],
        fips=cfg["project"]["county_fips"],
        tax_year=s.get("tax_year"),
        generated_at=datetime.fromtimestamp(paths["run_summary"].stat().st_mtime),
        acquired_at=acquired_at,
        sources=sources,
        funnel=s.get("funnel", []),
        scored=int(s.get("scored", 0)),
        grades=s.get("grades", {}),
        value_suspect=int(s.get("value_suspect", 0)),
        acs_window=s.get("acs_growth_window"),
        notes=s["notes"][1:] if provisional else s.get("notes", []),
        provisional=provisional,
        top50=top50,
        flag_counts=counts,
        caveats=caveats(counts, glossary, min(len(top50), total)),
        shortlist=short,
        staleness=staleness.report(cfg, root, today=today, tax_year=s.get("tax_year")),
    )
