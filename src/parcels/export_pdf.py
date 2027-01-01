"""export_pdf: a one-page brief (out/parcel_01.pdf) for the best offer-able parcel.

The page is a single matplotlib figure (Agg backend, no network, no basemap
tiles) -> exactly one PDF page: a locator plot (parcel, roads, flood, city
limit), a stats table, sub-score bars, the appraised value beside similar land
(plus the illustrative offer when `offer.show` is on, D47), what to check next, the
data vintage, and a disclaimer. Page facts come from the pure `pdf_content`
function (numbers in, dict out) so they unit-test offline. See M7.
"""

from __future__ import annotations

import textwrap
from collections.abc import Mapping
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # headless, no display, no network

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

from . import io, parcel_source, summary  # noqa: E402
from . import roads as roads_mod  # noqa: E402

M_PER_MILE = 1609.344
GRADE_FILL = {"A": "#1a9850", "B": "#fdae61", "C": "#d73027"}

# (label, scored column, weight key) for the sub-score bars
FACTORS = [
    ("Flatness", "s_flat", "flat"), ("Road", "s_road", "road"),
    ("City", "s_city", "city"), ("Growth", "s_growth", "growth"),
    ("Shape", "s_shape", "shape"), ("Owner", "s_owner", "owner"),
    ("Wetlands", "s_wetlands", "wetlands"), ("Soils", "s_soils", "soils"),
    ("Canopy", "s_canopy", "canopy"), ("Value", "s_value", "value"),
]


def select_pdf_parcel(scored, cfg):
    """Highest-ranked parcel that is not value_suspect, has a usable mkt_value, and
    is not wetland-grade-capped (D22) — a capped parcel keeps its full score and
    could otherwise rank #1 and be presented as the 'best' parcel while graded C."""
    capped = scored["flags"].fillna("").str.contains("wetland_grade_cap")
    cand = scored[(~scored["value_suspect"].astype(bool)) & (scored["mkt_value"] > 0) & (~capped)]
    if cand.empty:
        raise ValueError("no offer-able parcel (all value_suspect, capped, or mkt_value <= 0)")
    return cand.sort_values("rank", kind="stable").iloc[0]


def _source_vintage(cfg: dict) -> dict:
    """The parcel source's vintage + label for the footer (D38): StratMap -> its
    fetch.parcels.vintage + "StratMap"; a BYO file -> (None, None) so only the data's
    tax year prints."""
    sp = parcel_source.spec(cfg)
    fk = sp.get("fetch")
    sv = cfg["fetch"][fk].get("vintage") if fk else sp.get("vintage")
    return {"source_vintage": sv, "source_label": sp.get("vintage_label")}


def pdf_content(row: Mapping, cfg: dict) -> dict:
    """Pure: the page's key facts for a parcel row. offers use the SPEC's round()."""
    mkt = float(row["mkt_value"])
    acres = float(row["gis_acres"])
    lo = int(round(cfg["offer"]["low_pct"] * mkt))
    hi = int(round(cfg["offer"]["high_pct"] * mkt))
    show_offer = bool(cfg["offer"].get("show", False))
    peer_vpa, peer_n = row.get("comp_median_vpa"), row.get("comp_n")
    has_peers = row.get("value_ratio") is not None and not pd.isna(row.get("value_ratio"))
    return {
        "prop_id": str(row["prop_id"]),
        "mkt_value": mkt,
        "offer_low": lo,
        "offer_high": hi,
        "offer_low_per_acre": lo / acres if acres else None,
        "offer_high_per_acre": hi / acres if acres else None,
        "value_per_acre": mkt / acres if acres else None,
        "show_offer": show_offer,
        "peer_value_per_acre": float(peer_vpa) if has_peers else None,
        "peer_n": int(peer_n) if has_peers else None,
        "acres": acres,
        "grade": str(row["grade"]),
        "score": float(row["score"]),
        "vintage": int(row["tax_year"]),
        **_source_vintage(cfg),
        "disclaimer": (
            ("Illustrative offer at 30-40% of appraised market value. " if show_offer else "")
            + "A screening lead, not an appraisal or an offer to purchase. Comparisons use tax "
            "appraisals of nearby vacant parcels, not comparable sales (comps)."
        ),
    }


def _money(v) -> str:
    return f"${v:,.0f}"


def _page_title(cfg: dict) -> str:
    """Report title for the active county (from resolved cfg, like summary.py).

    Byte-identical to the legacy hardcode for Kaufman (D16); reflects the real
    county for any other fips.
    """
    return f"{cfg['project']['county_name']} - Raw-Land Screening"


def _draw_locator(ax, parcel, roads, flood, places, grade_color: str) -> None:
    minx, miny, maxx, maxy = parcel.total_bounds
    cx, cy = (minx + maxx) / 2, (miny + maxy) / 2
    half = max((maxx - minx), (maxy - miny)) / 2
    buf = max(half * 1.4, M_PER_MILE)  # >= ~1 mile of context
    x0, x1, y0, y1 = cx - buf, cx + buf, cy - buf, cy + buf

    def clip(gdf):
        return gdf.cx[x0:x1, y0:y1] if gdf is not None and len(gdf) else None

    fc = clip(flood)
    if fc is not None and len(fc):
        fc.plot(ax=ax, color="#9ecae1", alpha=0.5, edgecolor="none")
    rc = clip(roads)
    if rc is not None and len(rc):
        rc.plot(ax=ax, color="#e6550d", linewidth=0.9)
    pc = clip(places)
    if pc is not None and len(pc):
        pc.boundary.plot(ax=ax, color="#756bb1", linewidth=1.2)
    parcel.plot(ax=ax, facecolor=grade_color, alpha=0.4, edgecolor="black", linewidth=1.8)

    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title("Locator (no basemap)", fontsize=10, fontweight="bold")

    # 1-mile scale bar, lower-left
    sx = x0 + buf * 0.10
    sy = y0 + buf * 0.10
    ax.plot([sx, sx + M_PER_MILE], [sy, sy], color="black", linewidth=2.5)
    ax.text(sx + M_PER_MILE / 2, sy + buf * 0.04, "1 mi", ha="center", va="bottom", fontsize=8)

    ax.legend(
        handles=[
            Patch(facecolor=grade_color, edgecolor="black", alpha=0.4, label="Parcel"),
            Line2D([0], [0], color="#e6550d", lw=1.5, label="Major road"),
            Patch(facecolor="#9ecae1", alpha=0.5, label="Flood (SFHA)"),
            Line2D([0], [0], color="#756bb1", lw=1.5, label="City limit"),
        ],
        loc="upper right", fontsize=7, framealpha=0.9,
    )


def _draw_bars(ax, row, cfg) -> None:
    weights = cfg["scoring"]["weights"]
    labels = [f[0] for f in FACTORS]
    vals = [float(row[f[1]]) for f in FACTORS]
    maxes = [weights[f[2]] for f in FACTORS]
    y = range(len(FACTORS))
    ax.barh(list(y), maxes, color="#eeeeee")  # capacity
    ax.barh(list(y), vals, color="#4575b4")   # achieved
    ax.set_yticks(list(y))
    ax.set_yticklabels(labels, fontsize=9)
    ax.invert_yaxis()
    ax.set_xlim(0, max(maxes) + 6)
    ax.set_xlabel("points", fontsize=8)
    ax.tick_params(axis="x", labelsize=8)
    for i, (v, mx) in enumerate(zip(vals, maxes)):
        ax.text(mx + 0.4, i, f"{v:.1f}/{mx}", va="center", fontsize=8)
    ax.set_title("Sub-scores", fontsize=10, fontweight="bold")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)


def _na(v, fmt: str) -> str:
    """Format a value, or 'n/a' when it is NaN/None (env layers can be missing)."""
    return "n/a" if v is None or v != v else fmt.format(float(v))


def _draw_table(ax, row, content) -> None:
    ax.axis("off")
    rows = [
        ["Owner", str(row["owner_name"]).strip() or "(blank)"],
        ["Mailing state", str(row["mail_state"]).strip() or "(blank)"],
        ["Land use", str(row["stat_land_use"]).strip() or "(blank)"],
        ["Acres (from geometry)", f"{content['acres']:.1f}"],
        ["Appraised market value", _money(content["mkt_value"])],
        ["Value per acre", _money(content["value_per_acre"])],
        ["Mean slope", f"{float(row['mean_slope_pct']):.1f}%"],
        ["Nearest major road", f"{str(row['nearest_major_road'])} ({float(row['dist_major_road_mi']):.2f} mi)"],
        ["Nearest city", f"{str(row['nearest_city'])} ({float(row['dist_city_mi']):.2f} mi)"],
        ["Inside city limits", "yes" if bool(row["inside_city"]) else "no"],
        ["Tract growth", f"{float(row['tract_growth_pct']):.1f}%"],
        ["Shape (Polsby-Popper)", f"{float(row['polsby_popper']):.2f}"],
        ["Wetland share", _na(row["pct_wetland"], "{:.1f}%")],
        ["Tree canopy", _na(row["pct_canopy"], "{:.0f}%")],
        ["Soil limit. septic / dwellings",
         f"{_na(row['soil_septic_rating'], '{:.2f}')} / {_na(row['soil_dwelling_rating'], '{:.2f}')}"],
        ["Appraised vs peers",
         "n/a (no usable comparison)" if row.get("value_ratio") != row.get("value_ratio")
         else f"{float(row['value_ratio']):.2f}x peer median $/ac ({int(row['comp_n'])} comps)"],
        ["Flags", str(row["flags"]) or "(none)"],
    ]
    tbl = ax.table(cellText=rows, colWidths=[0.32, 0.68], cellLoc="left", loc="center")
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(8)
    tbl.scale(1, 1.15)
    for (r, c), cell in tbl.get_celld().items():
        cell.set_edgecolor("#cccccc")
        if c == 0:
            cell.set_text_props(fontweight="bold")


NEXT_CHECKS = (
    "Before you act: look at a recent aerial photo (the tax roll can miss new buildings), then check\n"
    "zoning, utilities, title and legal road access. Base any price on recent local sales."
)


def _value_lines(content) -> tuple[str, str]:
    """Pure: the footer's headline and second line. The offer range is a config choice
    (D47); by default the page compares the appraisal with similar land instead."""
    if content["show_offer"]:
        return (
            f"Illustrative offer:  {_money(content['offer_low'])} - {_money(content['offer_high'])}"
            f"   (30-40% of {_money(content['mkt_value'])} appraised)",
            f"Per acre:  {_money(content['offer_low_per_acre'])} - "
            f"{_money(content['offer_high_per_acre'])} /acre"
            f"   (appraised {_money(content['value_per_acre'])}/acre)",
        )
    headline = (f"Appraised for taxes at {_money(content['mkt_value'])}"
                f"   ({_money(content['value_per_acre'])} an acre)")
    if content["peer_value_per_acre"] is None:
        return headline, "Too little similar land nearby, or too few usable values, to compare it with."
    return headline, (f"{content['peer_n']} similar parcels nearby: median tax appraisal of "
                      f"{_money(content['peer_value_per_acre'])} an acre")


def _draw_footer(ax, content, notes) -> None:
    """Value headline, second line, next checks, the vintage+notes block, then the disclaimer — flowed
    top-down so each block sits just below the *measured* bottom of the one above
    it. The number of wrapped note lines varies by county (D24 env/comp gaps add
    notes), so pinning blocks at fixed y-fractions collided the notes into the
    disclaimer; measuring keeps them clear whatever the note count."""
    ax.axis("off")

    # Agg renderer is available before savefig; extents are deterministic here
    # because render_pdf sets fixed gridspec margins (no tight/constrained layout).
    renderer = ax.figure.canvas.get_renderer()

    def _below(artist, gap: float) -> float:
        """Axes-fraction y a `gap` (axes fraction) under `artist`'s drawn bottom."""
        y0_disp = artist.get_window_extent(renderer).y0
        return float(ax.transAxes.inverted().transform((0.0, y0_disp))[1]) - gap

    headline, second = _value_lines(content)
    # parse_math off: matplotlib reads the text between two dollar signs as a formula
    head_t = ax.text(0.0, 1.0, headline, fontsize=12, fontweight="bold", va="top",
                     parse_math=False, transform=ax.transAxes)
    second_t = ax.text(0.0, _below(head_t, 0.035), second, fontsize=10, va="top",
                       parse_math=False, transform=ax.transAxes)
    checks_t = ax.text(0.0, _below(second_t, 0.04), NEXT_CHECKS, fontsize=9, va="top",
                       linespacing=1.35, transform=ax.transAxes)

    # small print: vintage + notes, each wrapped so nothing runs off the page.
    # P4-M2 parametrizes the previously-hardcoded "(StratMap 2025)"; the data-freshness
    # summary lives in run_summary.json / `parcels freshness` / the dashboard, NOT here
    # — the footer is already tight (see the P4-M2 report's note on footer overflow).
    sv, label = content.get("source_vintage"), content.get("source_label")
    vintage_line = f"Data vintage: tax year {content['vintage']}"
    vintage_line += f" ({label} {sv})." if (sv and label) else "."
    small = [vintage_line]
    small += ["Note: " + n for n in notes]
    disclaimer = content["disclaimer"]

    def _small_print(size: float):
        """Draw the notes and disclaimer at `size` points; return both artists."""
        width = int(115 * 7.5 / size)  # 115 characters fill the line at 7.5 pt
        wrapped = "\n".join("\n".join(textwrap.wrap(s, width=width)) for s in small)
        style = dict(fontsize=size, color="#444444", va="top", linespacing=1.35,
                     transform=ax.transAxes)
        notes_t = ax.text(0.0, _below(checks_t, 0.045), wrapped, **style)
        disc_t = ax.text(0.0, _below(notes_t, 0.04),
                         "\n".join(textwrap.wrap(disclaimer, width=width)),
                         style="italic", **style)
        return notes_t, disc_t

    # 7.5 pt normally; step down only when a county has so many notes (D41 + D43) that
    # the disclaimer would run out of the footer box.
    bottom = ax.get_window_extent(renderer).y0
    for size in (7.5, 7.0, 6.5, 6.0):
        artists = _small_print(size)
        if artists[1].get_window_extent(renderer).y0 >= bottom or size == 6.0:
            break
        for t in artists:
            t.remove()


def _page_grid(fig):
    """The one-page 3x2 gridspec, shared by render_pdf and the footer layout test.
    The footer row (row 2) is tall enough for the vintage line + wrapped notes +
    the disclaimer without overlap; the 17-row table row is kept ~unchanged."""
    return fig.add_gridspec(
        3, 2, height_ratios=[0.97, 0.95, 1.08], hspace=0.18, wspace=0.22,
        left=0.07, right=0.93, top=0.90, bottom=0.035,
    )


def render_pdf(parcel, row, roads, flood, places, content, notes, cfg, path: Path) -> None:
    # Matplotlib's own defaults, not the machine's matplotlibrc: a wider local font
    # wraps the footer past the bottom of its box.
    with plt.style.context("default"):
        _render_page(parcel, row, roads, flood, places, content, notes, cfg, path)


def _render_page(parcel, row, roads, flood, places, content, notes, cfg, path: Path) -> None:
    fig = plt.figure(figsize=(8.5, 11))
    gs = _page_grid(fig)
    fig.text(0.07, 0.955, _page_title(cfg),
             fontsize=15, fontweight="bold")
    fig.text(0.07, 0.925,
             f"Parcel {content['prop_id']}   |   Rank {int(row['rank'])}   |   "
             f"Grade {content['grade']}   |   Score {content['score']:.1f}/100",
             fontsize=11)

    _draw_locator(fig.add_subplot(gs[0, 0]), parcel, roads, flood, places,
                  GRADE_FILL.get(content["grade"], "#888888"))
    _draw_bars(fig.add_subplot(gs[0, 1]), row, cfg)
    _draw_table(fig.add_subplot(gs[1, :]), row, content)
    _draw_footer(fig.add_subplot(gs[2, :]), content, notes)

    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(path), format="pdf", metadata={"Title": f"Parcel {content['prop_id']}",
                                                   "Author": "parcels screener"})
    plt.close(fig)


def run_export_pdf(cfg: dict, root: Path) -> tuple[Path, dict]:
    working = cfg["crs"]["working"]
    scored = io.read_geoparquet(io.resolve_path(root, cfg["interim"]["scored"]))
    row = select_pdf_parcel(scored, cfg)
    parcel = scored.loc[[row.name]]
    content = pdf_content(row, cfg)

    flood = io.load_vector("nfhl", cfg["raw"]["nfhl"], root, to_crs=working)
    fld = cfg["exclusions"]["flood"]
    if fld["sfha_field"] in flood.columns:
        flood = flood[flood[fld["sfha_field"]] == fld["sfha_true_value"]]
    places = io.load_vector("tiger_places", cfg["raw"]["tiger_places"], root, to_crs=working)
    pc = cfg["enrich"]["places"]
    if pc.get("exclude_cdp"):
        places = places[places["LSAD"] != pc["cdp_lsad"]]
    roads = roads_mod.major_subset(roads_mod.load_roads(cfg, root, working), roads_mod.spec(cfg))

    notes = summary.build_summary(cfg, root)["notes"]
    path = io.resolve_path(root, cfg["output"]["pdf"])
    render_pdf(parcel, row, roads, flood, places, content, notes, cfg, path)
    return path, content
