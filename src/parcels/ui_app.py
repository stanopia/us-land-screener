"""ui_app: the local Streamlit dashboard (D19). Launch it with `parcels ui`.

A thin shell over `pipeline.run_pipeline` — it changes no scoring or output. Pick
a county (TX, or any county already on disk), click Run (fetches if needed, then the reuse cascade + exports),
watch per-stage progress, and read the funnel, caveats, map, and top-50 table with
CSV/PDF downloads. All UI tunables live in config.yaml `ui:`.
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path

# `streamlit run src/parcels/ui_app.py` prepends this file's directory
# (src/parcels) to sys.path, which would shadow stdlib/third-party modules that
# share a name with our files (io.py, profile.py, ...). Remove it before importing
# the package so `from parcels import io` resolves to the real modules.
_PKG_DIR = str(Path(__file__).resolve().parent)
sys.path[:] = [p for p in sys.path if p and str(Path(p).resolve()) != _PKG_DIR]

import pandas as pd  # noqa: E402
import requests  # noqa: E402
import streamlit as st  # noqa: E402
import streamlit.components.v1 as components  # noqa: E402

from parcels import (  # noqa: E402
    io,
    map_app,
    outreach,
    parcel_source,
    pipeline,
    share,
    summary,
    ui_model,
)
from parcels.config import load_config, resolve_county  # noqa: E402
from parcels.export_map import GRADE_COLORS  # noqa: E402
from parcels.fetch import FetchError, plain_error  # noqa: E402

STAGE_LABELS = {
    "fetch": "Downloading data",
    "filter": "Filtering parcels",
    "enrich": "Measuring each parcel",
    "score": "Scoring & grading",
    "csv": "Writing CSV",
    "map": "Building map",
    "pdf": "Building PDF",
    "summary": "Writing summary",
}


@st.cache_resource
def _run_lock() -> threading.Lock:
    """One lock across sessions/reruns (a module-level lock is recreated on every
    Streamlit rerun; cache_resource persists it)."""
    return threading.Lock()


@st.cache_data(show_spinner="Drawing the map…", max_entries=4)
def _map_page(_cfg: dict, _root: Path, _dash, key: tuple) -> str:
    """The map-first page for this county, cached by the files it reads (`key`). It holds owner
    names, so it goes only to this browser and is never saved."""
    ui = _cfg["ui"]
    return map_app.in_frame(map_app.local_page(
        _cfg, _root, generated=f"{_dash.generated_at:%B %d, %Y at %H:%M}",
        cad_url=lambda pid: ui_model.cad_url(pid, _dash.fips, _dash.county, ui["cad_url_templates"],
                                             ui["cad_url_fallback"], tax_year=_dash.tax_year)))


@st.cache_data(show_spinner=False)
def _mail_bytes(_cfg: dict, _root: Path, key: tuple) -> bytes | None:
    """Build the owner mailing-list CSV bytes, cached by the scored-parquet
    fingerprint (`key` = path + mtime + size) so reruns — every slider tick or
    search keystroke — don't re-read scored.parquet (with geometry) and rebuild it.
    The leading-underscore args are excluded from Streamlit's cache hashing.
    Returns None when scored data is missing or predates the mail fields, or when
    the parcel source's terms rule out a mailing list (D41)."""
    try:
        return outreach.mailing_list_bytes(_cfg, _root)
    except (ValueError, FileNotFoundError, outreach.OutreachBlocked):
        return None


@st.cache_data(show_spinner="Making a copy without owner names…")
def _share_bytes(_cfg: dict, _root: Path, key: tuple) -> bytes:
    """The ZIP without owner details, cached by the scored-parquet fingerprint."""
    return share.run_share(_cfg, _root).read_bytes()


def _county_label(o: ui_model.CountyOption) -> str:
    if o.has_outputs:
        tag = "  ✓ results"
    elif o.has_raw:
        tag = "  • data ready"
    else:
        tag = ""
    return f"{o.name} — {o.fips}{tag}"


def _run(cfg: dict, root: Path, fips: str, fresh: bool) -> bool:
    """Drive run_pipeline, mapping each StageEvent to an st.status container. True when it
    finished and every source worked, so its messages can be cleared away."""
    lock = _run_lock()
    if not lock.acquire(blocking=False):
        st.warning("A run is already in progress (another browser tab). Wait for it to finish.")
        return False

    st.session_state["last_run_log"] = []
    statuses: dict[str, object] = {}
    problems: list[str] = []

    def report(ev: pipeline.StageEvent) -> None:
        st.session_state["last_run_log"].append((ev.stage, ev.status, ev.detail))
        if ev.status == "start":
            c = st.status(STAGE_LABELS[ev.stage] + "…", state="running",
                          expanded=(ev.stage == "fetch"))
            statuses[ev.stage] = c
            if ev.detail:
                c.write(ev.detail)
        elif ev.status == "progress":
            if statuses.get(ev.stage) is not None:
                statuses[ev.stage].write(ev.detail.strip())
        elif ev.status == "reused":
            st.status(STAGE_LABELS[ev.stage] + " — already done, reusing it", state="complete")
        elif ev.status == "done":
            c = statuses.get(ev.stage)
            if ev.stage == "fetch":
                stats = ev.result or {}
                ok, total = stats.get("ok"), stats.get("total")
                if c is not None:
                    c.update(label=f"{STAGE_LABELS['fetch']} — {ok}/{total} sources",
                             state="complete" if ok == total else "error")
                    if stats.get("sources"):
                        c.dataframe(_named_sources(pd.DataFrame(stats["sources"]), cfg),
                                    hide_index=True)
                if ev.detail:
                    problems.append(ev.detail)
                    st.warning(ev.detail)
            elif c is not None:
                secs = f" — {ev.seconds:.1f}s" if ev.seconds is not None else ""
                c.update(label=STAGE_LABELS[ev.stage] + f" — done{secs}", state="complete")

    try:
        pipeline.run_pipeline(cfg, root, fips, fresh=fresh, report=report)
        if not problems:
            return True
        st.success(f"Done — results for {cfg['project']['county_name']} are below.")
    except FetchError as e:
        st.error("\n\n".join(str(e).splitlines()))
    except io.DataError as e:
        st.error(f"Problem with the {e.source} data: {e.message}.")
    except requests.RequestException as e:
        st.error(f"Download failed: {plain_error(e)}. Check your connection, then try again.")
    except Exception as e:  # noqa: BLE001 — surface any failure to the user, don't crash the app
        st.error(f"Run failed: {e}")
        with st.expander("Error detail"):
            st.exception(e)
    finally:
        lock.release()
    return False


def _named_sources(df: pd.DataFrame, cfg: dict, column: str = "name") -> pd.DataFrame:
    """A source table with plain source names instead of config keys."""
    labels = cfg.get("source_labels") or {}
    return df.assign(**{column: [labels.get(n, n) for n in df[column]]})


def _column_config(labels: dict[str, str]) -> dict:
    """Display formatting for the top-50 table (cosmetic only — no domain values):
    money columns as whole dollars, scores/distances/acres to a sensible precision,
    the Google-Maps link as an 'Open' button, and prop_id as a link to the county
    appraisal district record (the cell shows the id via the fragment regex)."""
    money = ["mkt_value", "value_per_acre", "offer_low", "offer_high", "comp_median_vpa"]
    two = ["score", "s_flat", "s_road", "s_city", "s_growth", "s_shape", "s_owner",
           "s_wetlands", "s_soils", "s_canopy", "s_value", "gis_acres", "polsby_popper",
           "dist_city_mi", "dist_major_road_mi",
           "soil_septic_rating", "soil_dwelling_rating", "soil_rating", "value_ratio"]
    one = ["mean_slope_pct", "pct_floodplain", "tract_growth_pct", "pct_wetland", "pct_canopy"]
    cfg: dict = {"maps_url": st.column_config.LinkColumn("Map", display_text="Open"),
                 "prop_id": st.column_config.LinkColumn(
                     "prop_id", display_text=ui_model.CAD_LINK_DISPLAY_TEXT,
                     help="Opens the county appraisal district record (a web search "
                          "when this county has no direct link set up)"),
                 "comp_n": st.column_config.NumberColumn("comp_n", format="%d")}
    for c in money:
        cfg[c] = st.column_config.NumberColumn(c, format="$%d")
    for c in two:
        cfg[c] = st.column_config.NumberColumn(c, format="%.2f")
    for c in one:
        cfg[c] = st.column_config.NumberColumn(c, format="%.1f")
    for c, label in labels.items():  # plain headings
        cfg[c] = {**cfg.get(c, {}), "label": label}
    return cfg


def _style(view: pd.DataFrame):
    """Tint the grade cell green/amber/red to match the map and PDF (verified live
    against the pinned pandas/streamlit)."""
    if "grade" not in view.columns:
        return view
    return view.style.map(
        lambda g: f"background-color: {GRADE_COLORS.get(g, '')}; color: white",
        subset=["grade"],
    )


def _show_results(cfg: dict, root: Path) -> None:
    dash = ui_model.load_dashboard(cfg, root)
    if dash is None:
        st.info("No results yet for this county. Pick it in the sidebar and click "
                "**Run screener**.")
        return

    if dash.provisional:
        st.error(dash.provisional)
    vacancy = ui_model.vacancy_warning(dash.flag_counts, len(dash.top50))
    if vacancy:
        st.warning(vacancy)
    fresh = dash.staleness  # assessed live, as of today
    if fresh and fresh["warnings"]:  # beside the map, so the map keeps the top of the page
        st.sidebar.warning(f"Some data may be out of date: {fresh['counts']['stale']} old, "
                   f"{fresh['counts']['unknown']} with no known date. See **Data and notes**.")

    headings = cfg["ui"].get("column_labels") or {}
    col_labels = {c: st.column_config.Column(label=label) for c, label in headings.items()}
    flag_names = cfg.get("flags", {}).get("labels") or {}
    paths = ui_model.output_paths(cfg, root)

    names = ["Map and ranking", "Top 50", "How it was narrowed", "Data and notes", "Downloads"]
    if dash.shortlist is not None:  # only after `parcels shortlist` (D46)
        names.insert(2, f"Checked shortlist ({len(dash.shortlist)})")
    tabs = dict(zip(names, st.tabs(names)))

    with tabs["Map and ranking"]:
        scored = io.resolve_path(root, cfg["interim"]["scored"])
        if scored.exists():
            # Every file the page reads, so a new run or a new check redraws it
            files = [scored, paths["run_summary"]]
            if "built_check" in cfg:
                files.append(io.resolve_path(root, cfg["built_check"]["out"]))
            key = tuple((str(f), f.stat().st_mtime_ns, f.stat().st_size) for f in files if f.exists())
            # components.html puts the whole page in its own frame. st.html would mix it into
            # the dashboard, and the streamlit pin keeps components.html available.
            components.html(_map_page(cfg, root, dash, key), height=cfg["ui"]["map_height_px"], scrolling=False)
            st.caption(f"{summary.LIMITS} Aerial photos need an internet connection.")
        else:
            st.warning("No map yet for this county. Click **Run screener**.")

    with tabs["Top 50"]:
        df = dash.top50
        c1, c2 = st.columns([2, 3])
        grades_sel = c1.multiselect("Grade", ["A", "B", "C"], default=["A", "B", "C"])
        flags_sel = c2.multiselect("Has any of these data gaps", list(dash.flag_counts.keys()), default=[],
                                   format_func=lambda f: flag_names.get(f, f))
        acres_sel = None
        if "gis_acres" in df.columns and len(df):
            amin, amax = float(df["gis_acres"].min()), float(df["gis_acres"].max())
            if amin < amax:
                acres_sel = st.slider("Acres", min_value=amin, max_value=amax, value=(amin, amax))
        query = st.text_input("Search (owner, address, parcel ID, city)", "")

        filtered = ui_model.filter_top50(
            df, grades=grades_sel, acres=acres_sel, flags_any=flags_sel,
            query=query, search_columns=cfg["ui"]["search_columns"],
        )
        columns = list(cfg["ui"]["table_columns"])
        if cfg["offer"].get("show", False):  # off by default (D47)
            at = columns.index("value_per_acre") + 1
            columns[at:at] = ["offer_low", "offer_high"]
        if "built_check" in filtered.columns:  # only after `parcels check-built` (D45)
            columns.insert(columns.index("prop_id") + 1, "built_check")
            st.caption("**Built on?** `looks_built` means check a photo first. "
                       "`no_sign` can still miss one small new home.")
        view, missing = ui_model.table_view(filtered, columns)
        view = ui_model.with_cad_links(
            view, dash.fips, dash.county,
            cfg["ui"]["cad_url_templates"], cfg["ui"]["cad_url_fallback"],
            tax_year=dash.tax_year)
        view = ui_model.plain_flags(view, cfg)
        st.caption(f"{len(view)} of {len(df)} parcels")
        if missing:
            st.caption("columns not present in this county's data: " + ", ".join(missing))
        st.dataframe(
            _style(view), hide_index=True, height=cfg["ui"]["table_height_px"],
            column_config=_column_config(headings),
        )

    if dash.shortlist is not None:
        with tabs[names[2]]:
            st.caption("The best-ranked parcels where the checks found no sign of building. Ranks and scores are "
                       "the original ones. The checks can miss one small new home, so look at a photo first.")
            st.dataframe(
                _style(ui_model.with_cad_links(
                    ui_model.plain_flags(dash.shortlist, cfg), dash.fips, dash.county,
                    cfg["ui"]["cad_url_templates"], cfg["ui"]["cad_url_fallback"], tax_year=dash.tax_year)),
                hide_index=True, height=cfg["ui"]["table_height_px"], column_config=_column_config(headings),
            )
            short_p = io.resolve_path(root, cfg["shortlist"]["out"])
            st.download_button("Download the shortlist (CSV)", data=short_p.read_bytes(),
                               file_name=f"shortlist_{dash.fips}.csv", mime="text/csv")

    with tabs["How it was narrowed"]:
        bits = []
        if dash.tax_year:
            bits.append(f"tax year {dash.tax_year}")
        if dash.acs_window:
            bits.append(f"population growth {dash.acs_window['base']} to {dash.acs_window['current']}")
        bits.append(f"downloaded {dash.acquired_at[:10]}" if dash.acquired_at
                    else "data downloaded by hand")
        if dash.generated_at:
            bits.append(f"last run {dash.generated_at:%Y-%m-%d %H:%M}")
        st.caption(" · ".join(bits))
        cols = st.columns(5)
        cols[0].metric("Scored", f"{dash.scored:,}")
        cols[1].metric("Grade A", dash.grades.get("A", 0))
        cols[2].metric("Grade B", dash.grades.get("B", 0))
        cols[3].metric("Grade C", dash.grades.get("C", 0))
        cols[4].metric("Unusable value", dash.value_suspect)
        funnel_df = ui_model.funnel_table(dash.funnel, cfg)
        st.dataframe(
            funnel_df[["label", "remaining", "removed", "share_pct"]],
            hide_index=True, width="stretch",
            column_config={
                "label": "Step",
                "remaining": st.column_config.NumberColumn("Remaining", format="%d"),
                "removed": st.column_config.NumberColumn("Removed", format="%d"),
                "share_pct": st.column_config.ProgressColumn(
                    "Share of all parcels", min_value=0, max_value=100, format="%.1f%%"),
            },
        )

    with tabs["Data and notes"]:
        # data-staleness banner, assessed live as of today
        if fresh:
            c = fresh["counts"]
            if fresh["warnings"]:
                st.warning(
                    f"**Some data may be out of date** (checked {fresh['as_of']}): {c['stale']} old, "
                    f"{c['unknown']} with no known date.\n\n"
                    + "\n".join(f"- {w}" for w in ui_model.clean_freshness_warnings(
                        fresh, cfg.get("source_labels")))
                )
            else:
                st.caption(f"All data is recent enough (checked {fresh['as_of']}).")
            with st.expander("Data sources and dates"):
                src_df = _named_sources(pd.DataFrame(fresh["sources"]), cfg, "source")
                want = cfg["ui"].get("freshness_columns", [])
                have = [col for col in want if col in src_df.columns]
                st.dataframe(src_df[have] if have else src_df, hide_index=True, width="stretch",
                             column_config=col_labels)
                missing = [col for col in want if col not in src_df.columns]
                if missing:
                    st.caption("columns not available: " + ", ".join(missing))

        if dash.caveats or dash.notes:
            st.subheader("Data gaps and notes")
            for cav in dash.caveats:
                st.warning(f"**{flag_names.get(cav.flag, cav.flag)}** ({cav.count} of the top {cav.total}). "
                           f"{cav.text} In the CSV: `{cav.flag}`.")
            for note in dash.notes:
                st.info(note)

    with tabs["Downloads"]:
        st.caption("These files show owner names, so keep them to yourself. To send results to someone, "
                   "use the copy below them.")
        d1, d2, d3 = st.columns(3)
        if paths["csv"].exists():
            d1.download_button("Download the top 50 (CSV)", data=paths["csv"].read_bytes(),
                               file_name=f"top50_{dash.fips}.csv", mime="text/csv")
        if paths["pdf"].exists():
            d2.download_button("Download the one-page report (PDF)", data=paths["pdf"].read_bytes(),
                               file_name=f"parcel_01_{dash.fips}.pdf", mime="application/pdf")
        # Owner mailing list carries PII (names + addresses): built in memory (cached by
        # the scored-parquet fingerprint), never written into the app or committed. Hidden
        # if scored data is missing or predates the mail fields.
        scored_p = io.resolve_path(root, cfg["interim"]["scored"])
        mail_bytes, key = None, None
        if scored_p.exists():
            s = scored_p.stat()
            key = (str(scored_p), s.st_mtime_ns, s.st_size)
            mail_bytes = _mail_bytes(cfg, root, key)
        if mail_bytes is not None:
            d3.download_button(
                "Download owner mailing list (private)", data=mail_bytes,
                file_name=f"owner_mailing_list_{dash.fips}.csv", mime="text/csv",
                help="Names and mailing addresses from the public tax roll. Keep it private.",
            )

        if key is not None:
            st.subheader("Share these results")
            st.caption("A ZIP with the map, top 50 and one-page report, without owner names or addresses. Parcel "
                       "IDs and locations stay in, and the county's website may show the owners.")
            if st.button("Make a copy to share"):
                st.session_state["share_key"] = key
            if st.session_state.get("share_key") == key:
                try:
                    zipped = _share_bytes(cfg, root, key)
                except (io.DataError, ValueError, OSError) as e:
                    st.error(f"Couldn't make the copy: {e}")
                else:
                    st.download_button("Download the copy without owner names (ZIP)", data=zipped,
                                       file_name=f"share_{dash.fips}.zip", mime="application/zip")


# Small touches the theme settings can't reach: less empty space on top, number tiles.
CSS = """<style>
.block-container {padding: .9rem 1rem 1rem; max-width: none}
.block-container h1 {font-size: 1.5rem; padding: 0}
.block-container [data-testid="stVerticalBlock"] {gap: .6rem}
.block-container [data-testid="stAlertContainer"] {padding: .5rem 2.6rem .5rem .9rem}
[data-testid="stHeader"] {background: none} /* it lies over the tabs, so only its buttons take clicks */
[data-testid="stHeader"], [data-testid="stHeader"] div {pointer-events: none}
[data-testid="stHeader"] button, [data-testid="stHeader"] button * {pointer-events: auto}
.stApp:has([data-testid="stExpandSidebarButton"]) .block-container {padding-top: 3rem}
[data-testid="stSidebarHeader"] {height: 2.5rem; margin: 0}
[data-testid="stMetric"] {background: #232819; border: 1px solid #3a4030; border-radius: 10px; padding: .4rem .9rem}
[data-testid="stMetricValue"] {font-size: 1.5rem; font-weight: 650}
.stTabs [data-baseweb="tab"] p {font-size: 1rem; font-weight: 600}
button[kind="primary"], button[kind="primary"] p, [data-tag], [data-tag] * {color: #171b13}
iframe {border-radius: 10px; height: max(620px, calc(100vh - 150px))}  /* the map fills the window */
@media (max-width: 768px) {.block-container {padding-top: 3rem}}
</style>"""


def main() -> None:
    loc = ui_model.locate_workspace()
    cfg_path, root = loc.config, loc.root
    cfg_raw = load_config(cfg_path)
    st.set_page_config(page_title=cfg_raw["ui"]["title"], layout="wide")
    st.html(CSS)

    st.sidebar.title(cfg_raw["ui"]["title"])
    options = ui_model.list_counties(cfg_raw, root)
    by_fips = {o.fips: o for o in options}
    fips_options = [o.fips for o in options]  # stable across runs (sorted by name)
    default_fips = cfg_raw.get("project", {}).get("default_fips")
    default_idx = fips_options.index(default_fips) if default_fips in fips_options else 0
    # The browser sends the chosen label back, so a label that changes mid-session
    # ("data ready" to "results" after a run) no longer matches and the picker jumps to
    # the default county. Keep each label as first shown; a page reload refreshes them.
    labels = ui_model.keep_labels(st.session_state.setdefault("county_labels", {}),
                                  {o.fips: _county_label(o) for o in options})
    choice_fips = st.sidebar.selectbox(
        "County", fips_options, index=default_idx, key="county_fips",
        format_func=lambda f: labels[f],
    )
    under_county = st.sidebar.container()
    choice = by_fips[choice_fips]
    fresh = st.sidebar.checkbox("Start over instead of reusing saved steps", value=False)
    run_clicked = st.sidebar.button("Run screener", type="primary", width="stretch")
    finished = st.sidebar.container()
    if not choice.has_raw:
        st.sidebar.caption("The first run of a county downloads its data, often 0.4 to 1.5 GB. "
                           "That takes minutes, or longer on a slow connection.")
    st.sidebar.caption("Please don't click anything while it runs, because that stops it. "
                       "If it stops, click Run screener again and it carries on.")

    cfg, fips = resolve_county(cfg_raw, choice.fips, root=root)
    heading = st.empty()
    if not ui_model.output_paths(cfg, root)["run_summary"].exists() or run_clicked:
        heading.title(cfg["project"]["county_name"])  # with results, the map page names the county
    # parcel-source-aware caption (P5): StratMap shows its vintage; a BYO file shows its label
    psp = parcel_source.spec(cfg)
    fk = psp.get("fetch")
    sv = cfg["fetch"][fk].get("vintage") if fk else psp.get("vintage")
    vlabel = psp.get("vintage_label")
    src_bit = f"{vlabel} parcels, {sv}" if (vlabel and sv) else psp["label"]
    under_county.caption(f"County code {fips} · {src_bit}")

    # Always drawn, so the tabs below keep their place. Otherwise the first click after a
    # run removes the run's messages, the tabs are rebuilt, and the page jumps to Map.
    progress = st.empty()
    if run_clicked:
        with progress.container():
            clean = _run(cfg, root, fips, fresh)
        if clean:  # nothing to read there, so make room for the map. The log stays at the bottom.
            progress.empty()
            heading.empty()
            finished.success(f"Done — results for {cfg['project']['county_name']} are on the right.")

    _show_results(cfg, root)

    log = st.session_state.get("last_run_log")
    if log:
        with st.expander("Log of the last run"):
            st.dataframe(pd.DataFrame(log, columns=["stage", "status", "detail"]),
                         hide_index=True, width="stretch")


if __name__ == "__main__":
    main()
