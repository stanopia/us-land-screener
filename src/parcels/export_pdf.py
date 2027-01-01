"""export_pdf: a one-page brief (out/parcel_01.pdf) for the best offer-able parcel.

The page is a single matplotlib figure (Agg backend, no network, no basemap
tiles) -> exactly one PDF page: the score and grade, a small map (parcel, roads,
flood zone, city limit), the points for each factor, the facts behind them, the
parcel's data gaps in plain words, the appraised value beside similar land
(plus the illustrative offer when `offer.show` is on, D47), what to check next, the
data vintage, and a disclaimer. Page facts come from the pure `pdf_content`
function (numbers in, dict out) so they unit-test offline.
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
from matplotlib.patches import FancyBboxPatch, Patch  # noqa: E402

from . import export_public, io, parcel_source, summary  # noqa: E402
from . import roads as roads_mod  # noqa: E402

M_PER_MILE = 1609.344
GRADE_FILL = {"A": "#1a9850", "B": "#fdae61", "C": "#d73027"}
GRADE_TEXT = {"B": "#15202b"}  # dark on amber; white on the others

INK, MUTED, BLUE, TRACK, RULE = "#15202b", "#5b6770", "#3987e5", "#e8eaec", "#d5d9dc"

# (label, scored column, weight key) for the points bars; the demo page uses the same labels
FACTORS = [
    ("Flat land", "s_flat", "flat"), ("Road access", "s_road", "road"),
    ("Close to a city", "s_city", "city"), ("Population growth", "s_growth", "growth"),
    ("Compact shape", "s_shape", "shape"), ("Out-of-state owner", "s_owner", "owner"),
    ("Little wetland", "s_wetlands", "wetlands"), ("Buildable soil", "s_soils", "soils"),
    ("Few trees to clear", "s_canopy", "canopy"), ("Low value for area", "s_value", "value"),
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
    """Pure: the page's key facts for a parcel row. offers use round()."""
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


def _heading(ax, text: str) -> None:
    ax.set_title(text, fontsize=11, fontweight="bold", color=INK, loc="left", pad=7)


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
    ax.set_aspect("equal", anchor="W")
    ax.set_xticks([])
    ax.set_yticks([])
    for side in ax.spines.values():
        side.set_color(RULE)
    _heading(ax, "Where it is")

    # 1-mile scale bar, lower-left
    sx = x0 + buf * 0.10
    sy = y0 + buf * 0.10
    ax.plot([sx, sx + M_PER_MILE], [sy, sy], color="black", linewidth=2.5)
    ax.text(sx + M_PER_MILE / 2, sy + buf * 0.04, "1 mi", ha="center", va="bottom", fontsize=8)

    ax.legend(
        handles=[
            Patch(facecolor=grade_color, edgecolor="black", alpha=0.4, label="Parcel"),
            Line2D([0], [0], color="#e6550d", lw=1.5, label="Major road"),
            Patch(facecolor="#9ecae1", alpha=0.5, label="FEMA flood zone"),
            Line2D([0], [0], color="#756bb1", lw=1.5, label="City limit"),
        ],
        loc="upper left", bbox_to_anchor=(-0.03, -0.01), ncol=4, fontsize=6.8, frameon=False,
        handlelength=1.3, handletextpad=0.5, columnspacing=1.1, labelcolor=MUTED,
    )


def _draw_bars(ax, row, cfg) -> None:
    """Points earned out of each factor's maximum: full-width tracks, as on the demo page."""
    weights = cfg["scoring"]["weights"]
    ax.axis("off")
    ax.set_xlim(0, 1)
    ax.set_ylim(len(FACTORS) - 0.45, -0.55)
    x0, width, height = 0.37, 0.40, 0.30
    for i, (label, col, key) in enumerate(FACTORS):
        pts, top = float(row[col]), weights[key]
        ax.text(0, i, label, va="center", fontsize=9, color=INK)
        ax.barh(i, width, height, left=x0, color=TRACK)
        ax.barh(i, width * (pts / top if top else 0), height, left=x0, color=BLUE)
        ax.text(1, i, f"{pts:.1f} of {top}", va="center", ha="right", fontsize=9, color=INK)
    _heading(ax, "Why it scored this way")


def _na(v, fmt: str) -> str:
    """Format a value, or 'no data' when it is NaN/None (any layer can be missing)."""
    return "no data" if v is None or pd.isna(v) else fmt.format(float(v))


def _text(v, blank: str) -> str:
    """A text field from the roll, or `blank` when the roll leaves it empty."""
    return blank if v is None or pd.isna(v) or not str(v).strip() else str(v).strip()


def _near(name, miles) -> str:
    return f"{_text(name, 'unnamed')}, {float(miles):.1f} mi"


def _facts(row, content) -> tuple[list, list]:
    """Pure: the (label, value) pairs of the two fact columns."""
    ratio = row.get("value_ratio")
    compared = "no usable comparison" if ratio is None or pd.isna(ratio) else (
        f"{float(ratio):.0%} of similar land nearby")
    land = [
        ("Size", f"{content['acres']:.1f} acres (measured from the map)"),
        ("Land-use code", _text(row["stat_land_use"], "blank on the tax roll")),
        ("Average slope", _na(row["mean_slope_pct"], "{:.1f}%")),
        ("Shape", _na(row["polsby_popper"], "{:.2f} (1 is a circle, 0 a sliver)")),
        ("Wetland", _na(row["pct_wetland"], "{:.1f}% of the parcel")),
        ("Tree cover", _na(row["pct_canopy"], "{:.0f}%")),
        ("Soil limits", f"septic {_na(row['soil_septic_rating'], '{:.2f}')}, "
                        f"homes {_na(row['soil_dwelling_rating'], '{:.2f}')} (1 is severe)"),
    ]
    place = [
        ("Nearest major road", _near(row["nearest_major_road"], row["dist_major_road_mi"])),
        ("Nearest city", _near(row["nearest_city"], row["dist_city_mi"])),
        ("Inside city limits", "yes" if bool(row["inside_city"]) else "no"),
        ("Population growth", _na(row["tract_growth_pct"], "{:.1f}% in its census tract")),
        ("Value an acre", compared),
    ]
    if "owner_name" in row:
        place += [
            ("Owner", _text(row["owner_name"], "blank on the tax roll")),
            ("Owner's state", _text(row["mail_state"], "blank on the tax roll")),
        ]
    else:  # a copy to share (share.py) has no owner columns
        place.append(("Owner", "left out of this copy"))
    return land, place


def _draw_facts(ax, row, content, cfg) -> None:
    """Two columns of facts, then this parcel's data gaps in plain words."""
    ax.axis("off")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    _heading(ax, "The facts")
    renderer = ax.figure.canvas.get_renderer()
    step = 0.107
    for x, pairs in zip((0.0, 0.52), _facts(row, content)):
        for i, (label, value) in enumerate(pairs):
            y = 0.96 - i * step
            ax.plot([x, x + 0.48], [y + step / 2] * 2, color=RULE, linewidth=0.6)
            ax.text(x, y, label, va="center", fontsize=8.5, color=MUTED)
            t = ax.text(x + 0.165, y, value, va="center", fontsize=8.5, color=INK, parse_math=False)
            while len(value) > 1 and t.get_window_extent(renderer).x1 > ax.transData.transform((x + 0.48, 0))[0]:
                value = value[:-1].rstrip()  # too long for its column: cut it and show that it was cut
                t.set_text(value + "\u2026")
    gaps = summary.flag_labels(row["flags"], cfg)
    ax.text(0, 0.16, "Data gaps and warnings", va="baseline", fontsize=8.5, color=MUTED)
    lines = textwrap.wrap("; ".join(gaps) or "none", width=88)
    for i, line in enumerate(lines):
        ax.text(0.215, 0.16 - i * 0.06, line, va="baseline", fontsize=8.5, color=INK)


NEXT_CHECKS = (
    "Look at a recent aerial photo first: the tax roll can miss new buildings. Not checked here: zoning,\n"
    "title, utilities, legal road access, or whether the owner would sell. Base any price on local sales."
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

    for t in (head_t, second_t, checks_t):
        t.set_color(INK)

    # small print: vintage + notes, each wrapped so nothing runs off the page.
    # The source and its year come from the config; the data-freshness
    # summary lives in run_summary.json / `parcels freshness` / the dashboard, NOT here
    # — the footer is already tight.
    sv, label = content.get("source_vintage"), content.get("source_label")
    vintage_line = f"Data: {content['vintage']} tax roll"
    vintage_line += f" ({label} {sv})." if (sv and label) else "."
    small = [vintage_line]
    small += list(notes)
    disclaimer = content["disclaimer"]

    def _small_print(size: float):
        """Draw the notes and disclaimer at `size` points; return both artists."""
        width = int(125 * 7.5 / size)  # 125 characters fill the line at 7.5 pt
        wrapped = "\n".join("\n".join(textwrap.wrap(s, width=width)) for s in small)
        style = dict(fontsize=size, color=MUTED, va="top", linespacing=1.35,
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
    the disclaimer without overlap."""
    return fig.add_gridspec(
        3, 2, height_ratios=[0.97, 0.90, 1.08], hspace=0.24, wspace=0.12,
        left=0.07, right=0.93, top=0.872, bottom=0.035,
    )


def render_pdf(parcel, row, roads, flood, places, content, notes, cfg, path: Path,
               provisional: bool = False) -> None:
    # Matplotlib's own defaults, not the machine's matplotlibrc: a wider local font
    # wraps the footer past the bottom of its box.
    with plt.style.context("default"):
        _render_page(parcel, row, roads, flood, places, content, notes, cfg, path, provisional)


def _render_page(parcel, row, roads, flood, places, content, notes, cfg, path: Path, provisional) -> None:
    fig = plt.figure(figsize=(8.5, 11))
    gs = _page_grid(fig)
    color = GRADE_FILL.get(content["grade"], "#888888")
    fig.text(0.07, 0.958, _page_title(cfg), fontsize=10, color=MUTED, va="center")
    fig.text(0.07, 0.926, f"Parcel {content['prop_id']}", fontsize=18, fontweight="bold",
             color=INK, va="center")
    fig.text(0.855, 0.948, f"{content['score']:.1f}", fontsize=23, fontweight="bold",
             color=INK, ha="right", va="center")
    fig.text(0.855, 0.921, f"of 100, rank {int(row['rank']):,}", fontsize=9, color=MUTED,
             ha="right", va="center")
    fig.add_artist(FancyBboxPatch((0.879, 0.919), 0.043, 0.034, boxstyle="round,pad=0.004",
                                  transform=fig.transFigure, facecolor=color, edgecolor="none"))
    fig.text(0.9005, 0.9355, content["grade"], fontsize=20, fontweight="bold",
             color=GRADE_TEXT.get(content["grade"], "white"), ha="center", va="center")

    if provisional:
        fig.text(0.07, 0.902, "PROVISIONAL: some land data is missing, so this score may change. See the small print.",
                 fontsize=9, fontweight="bold", color="#a01c1c", va="center")

    _draw_locator(fig.add_subplot(gs[0, 0]), parcel, roads, flood, places,
                  color)
    _draw_bars(fig.add_subplot(gs[0, 1]), row, cfg)
    _draw_facts(fig.add_subplot(gs[1, :]), row, content, cfg)
    _draw_footer(fig.add_subplot(gs[2, :]), content, notes)

    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(path), format="pdf", metadata={"Title": f"Parcel {content['prop_id']}",
                                                   "Author": "parcels screener"})
    plt.close(fig)


def run_export_pdf(cfg: dict, root: Path, *, shared_to: Path | None = None) -> tuple[Path, dict]:
    """Write the PDF. With `shared_to`, write a copy there without owner details (D59)."""
    working = cfg["crs"]["working"]
    scored = io.read_geoparquet(io.resolve_path(root, cfg["interim"]["scored"]))
    if shared_to:
        scored = export_public.drop_private(scored)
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

    s = summary.build_summary(cfg, root)
    path = shared_to or io.resolve_path(root, cfg["output"]["pdf"])
    render_pdf(parcel, row, roads, flood, places, content, s["notes"], cfg, path, s["provisional"])
    return path, content
