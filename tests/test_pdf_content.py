"""Offline tests: the pure pdf_content function and parcel
selection. No PDF bytes are parsed here (no pypdf); the page-count and legibility
checks are done by a person on the real output.
"""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")  # headless; set before anything below imports pyplot

import geopandas as gpd  # noqa: E402
import pandas as pd  # noqa: E402
import pytest
from shapely.geometry import box  # noqa: E402

from parcels import export_pdf, summary  # noqa: E402
from parcels.config import resolve_county  # noqa: E402


def _scored(value_suspect_rank1: bool, capped_rank1: bool = False) -> gpd.GeoDataFrame:
    # rank 1 and rank 2 parcels; rank 1 may be value_suspect or wetland-capped
    rows = [
        {"prop_id": "1", "rank": 1, "value_suspect": value_suspect_rank1,
         "mkt_value": 0.0 if value_suspect_rank1 else 900_000.0, "gis_acres": 30.0,
         "grade": "C" if capped_rank1 else "A", "score": 90.0, "tax_year": 2025,
         "flags": "wetland_grade_cap" if capped_rank1 else ""},
        {"prop_id": "2", "rank": 2, "value_suspect": False,
         "mkt_value": 500_000.0, "gis_acres": 25.0, "grade": "A", "score": 85.0,
         "tax_year": 2025, "flags": ""},
    ]
    df = pd.DataFrame(rows)
    geom = [box(0, 0, 100, 100), box(200, 0, 300, 100)]
    return gpd.GeoDataFrame(df, geometry=geom, crs=32138)


def test_offers_match_spec_rounding(scoring_cfg):
    row = _scored(False).iloc[0]  # mkt 900,000
    c = export_pdf.pdf_content(row, scoring_cfg)
    assert c["offer_low"] == round(0.30 * 900_000.0)   # 270000
    assert c["offer_high"] == round(0.40 * 900_000.0)  # 360000
    assert c["prop_id"] == "1"


def test_page_leads_with_the_appraisal_unless_offers_are_turned_on(scoring_cfg):
    row = {**_scored(False).iloc[0], "value_ratio": 0.5, "comp_median_vpa": 60_000.0, "comp_n": 24}
    c = export_pdf.pdf_content(row, scoring_cfg)
    head, second = export_pdf._value_lines(c)
    assert "$900,000" in head and "$30,000 an acre" in head
    assert "24 similar parcels" in second and "$60,000 an acre" in second
    assert "offer:" not in head + second and "30-40%" not in c["disclaimer"]

    # a comparison that was masked (D28) is never printed
    masked = export_pdf.pdf_content({**row, "value_ratio": float("nan")}, scoring_cfg)
    assert "$60,000" not in export_pdf._value_lines(masked)[1]

    on = {**scoring_cfg, "offer": {**scoring_cfg["offer"], "show": True}}
    c = export_pdf.pdf_content(row, on)
    assert "$270,000 - $360,000" in export_pdf._value_lines(c)[0]
    assert "30-40%" in c["disclaimer"]


def test_vintage_and_disclaimer(scoring_cfg):
    c = export_pdf.pdf_content(_scored(False).iloc[0], scoring_cfg)
    assert c["vintage"] == 2025  # the row's tax_year, not a hardcode
    assert c["source_vintage"] == 2025 and c["source_label"] == "StratMap"
    dl = c["disclaimer"].lower()
    assert "not an appraisal" in dl and "offer to purchase" in dl
    assert "comps" in dl or "comparable" in dl


def test_select_skips_value_suspect_top(scoring_cfg):
    # rank 1 is value_suspect -> pick rank 2
    picked = export_pdf.select_pdf_parcel(_scored(True), scoring_cfg)
    assert picked["prop_id"] == "2"
    # rank 1 is fine -> pick rank 1
    picked = export_pdf.select_pdf_parcel(_scored(False), scoring_cfg)
    assert picked["prop_id"] == "1"


def test_select_skips_wetland_capped_top(scoring_cfg):
    # rank 1 keeps its full score but is grade-capped to C (D22): don't present it
    # as the "best" parcel -> pick rank 2 instead.
    picked = export_pdf.select_pdf_parcel(_scored(False, capped_rank1=True), scoring_cfg)
    assert picked["prop_id"] == "2"


def test_per_acre_values(scoring_cfg):
    c = export_pdf.pdf_content(_scored(False).iloc[0], scoring_cfg)  # 900k / 30 ac
    assert c["value_per_acre"] == 900_000.0 / 30.0
    assert c["offer_low_per_acre"] == c["offer_low"] / 30.0


@pytest.fixture
def pdf_style():
    """The style render_pdf applies, so layout is measured as it is drawn."""
    import matplotlib.pyplot as plt

    with plt.style.context("default"):
        yield


def test_render_pdf_ignores_the_machines_matplotlib_style(monkeypatch, tmp_path):
    import matplotlib.pyplot as plt

    seen = {}
    monkeypatch.setattr(export_pdf, "_render_page", lambda *a: seen.update(plt.rcParams))
    with plt.rc_context({"font.family": ["serif"], "figure.dpi": 200}):
        export_pdf.render_pdf(None, None, None, None, None, {}, [], {}, tmp_path / "x.pdf")
    assert seen["font.family"] == ["sans-serif"]
    assert seen["figure.dpi"] == 100


@pytest.mark.parametrize("load", ["stress", "north_carolina", "kaufman"])
def test_footer_notes_and_disclaimer_do_not_overlap(scoring_cfg, pdf_style, load):
    """Layout regression: the footer must keep the notes block, the italic
    disclaimer, and the footer box from colliding or overflowing even under a
    heavy note load. Notes were added until the fixed-position notes ran into
    the disclaimer; the flowed layout must survive more notes than Kaufman has.
    Renders offline (Agg) and measures text extents -- no PDF bytes parsed."""
    import matplotlib.pyplot as plt

    content = export_pdf.pdf_content(_scored(False).iloc[0], scoring_cfg)
    # provisional (all three environmental layers missing) + purchase dates + vacancy
    # + growth + value -- a heavier load than Kaufman's 5, to catch a future note tipping the block
    # back into the disclaimer. The wording matches summary.build_summary.
    missing = {"env": {n: {"status": "missing: no files"} for n in ("wetlands", "canopy", "soils")}}
    gap = summary.provisional_note(scoring_cfg, missing)
    notes = [
        "Purchase dates: the Texas parcel data has no real ones, so no parcel earns points "
        "for long ownership.",
        summary.vacancy_note(["imp_zero_fallback"] * 2008 + [""] * 828, 2836),
        "Population growth covers 3 years (2021 to 2024), but the points scale was set for 4, "
        "so growth points run a little low.",
        "Value: compares each tax appraisal per acre with the median of similar vacant or farm "
        "parcels (within 5 miles, size within 50%, at least 5 of them). It finds leads, not "
        "market value. 23 parcels had too few to compare with and 107 no usable value, so they "
        "scored half points.",
    ]

    sources = scoring_cfg["parcels"]["sources"]
    value = notes[-1]
    if load == "stress":
        notes.insert(0, gap)
    if load == "north_carolina":  # the longest real set of notes
        nc = sources["north_carolina"]
        notes = [gap, nc["acq_note"], notes[1], notes[2], value, f"Parcels: {nc['note']}",
                 f"Roads: {scoring_cfg['roads']['sources']['tiger']['note']}",
                 "Map projection: EPSG:26917 (utm_auto: NAD83 / UTM zone 17N from the parcel "
                 "extent). Acres and distances are measured in it."]
    elif load == "kaufman":
        notes = [notes[0], notes[1], notes[2],
                 "Soils: 5 parcels had no data, so they scored half points on it.", notes[-1]]

    fig = plt.figure(figsize=(8.5, 11))
    ax = fig.add_subplot(export_pdf._page_grid(fig)[2, :])
    export_pdf._draw_footer(ax, content, notes)
    fig.canvas.draw()
    r = fig.canvas.get_renderer()

    notes_t = next(t for t in ax.texts if t.get_text().startswith("Data: 2025 tax roll"))
    disc_t = next(t for t in ax.texts if t.get_fontstyle() == "italic")
    assert not any(t.get_parse_math() for t in ax.texts if t.get_text().count("$") > 1), (
        "two dollar signs on a line would be drawn as a formula")
    notes_bb = notes_t.get_window_extent(r)
    disc_bb = disc_t.get_window_extent(r)
    axes_bb = ax.get_window_extent(r)
    plt.close(fig)

    if load == "kaufman":
        assert notes_t.get_fontsize() == 7.5, "Kaufman's small print should not shrink"
    # 1) the notes block ends above where the disclaimer begins (the actual bug)
    assert notes_bb.y0 > disc_bb.y1, "notes block overlaps the disclaimer"
    # 2) the disclaimer stays inside the footer box (not spilled off the bottom)
    assert disc_bb.y0 >= axes_bb.y0 - 1.0, "disclaimer spills below the footer box"
    # 3) neither block runs off the right edge of the footer box
    assert notes_bb.x1 <= axes_bb.x1 + 1.0, "notes overflow the right edge"
    assert disc_bb.x1 <= axes_bb.x1 + 1.0, "disclaimer overflows the right edge"


def _full_row(**over) -> dict:
    return {**_scored(False).iloc[0], "owner_name": "MADE-UP OWNER", "mail_state": None,
            "stat_land_use": "", "mean_slope_pct": 1.0, "polsby_popper": 0.6, "pct_wetland": None,
            "pct_canopy": 25.0, "soil_septic_rating": float("nan"), "soil_dwelling_rating": 0.4,
            "nearest_major_road": "Sample Road 1", "dist_major_road_mi": 0.3, "nearest_city": "Dunmore",
            "dist_city_mi": 0.5, "inside_city": False, "tract_growth_pct": 10.0,
            "value_ratio": 0.5, "comp_n": 24, "comp_median_vpa": 60_000.0, **over}


def test_facts_say_when_data_is_missing(scoring_cfg):
    row = _full_row()
    land, place = map(dict, export_pdf._facts(row, export_pdf.pdf_content(row, scoring_cfg)))
    assert land["Wetland"] == "no data" and "septic no data, homes 0.40" in land["Soil limits"]
    assert land["Land-use code"] == place["Owner's state"] == "blank on the tax roll"
    assert place["Value an acre"] == "50% of similar land nearby"
    masked = _full_row(value_ratio=float("nan"), comp_n=None)
    assert dict(export_pdf._facts(masked, export_pdf.pdf_content(masked, scoring_cfg))[1])[
        "Value an acre"] == "no usable comparison"


def test_every_flag_has_plain_words_and_they_fit_the_page(scoring_cfg, pdf_style):
    import matplotlib.pyplot as plt

    labels = scoring_cfg["flags"]["labels"]
    assert set(labels) == set(scoring_cfg["ui"]["flag_glossary"])
    assert summary.flag_labels("no_comps;brand_new", scoring_cfg) == [labels["no_comps"], "brand_new"]
    assert summary.flag_labels("", scoring_cfg) == []

    row = _full_row(flags=";".join(labels), owner_name="A VERY LONG MADE-UP OWNER NAME " * 3)
    fig = plt.figure(figsize=(8.5, 11))
    grid = export_pdf._page_grid(fig)
    ax, below = fig.add_subplot(grid[1, :]), fig.add_subplot(grid[2, :])
    export_pdf._draw_facts(ax, row, export_pdf.pdf_content(row, scoring_cfg), scoring_cfg)
    r = fig.canvas.get_renderer()
    boxes = [t.get_window_extent(r) for t in ax.texts]
    shown = " ".join(t.get_text() for t in ax.texts)
    plt.close(fig)
    assert not any(code in shown for code in labels)
    assert min(b.y0 for b in boxes) > below.get_window_extent(r).y1
    assert max(b.x1 for b in boxes) <= ax.get_window_extent(r).x1 + 1
    # no text in one column runs into the next
    assert not any(a is not b and a.overlaps(b) for a in boxes for b in boxes)


def test_title_reflects_configured_county(scoring_cfg):
    # Kaufman via the real resolved config: byte-identical to the legacy title (D16).
    # root=None so it never reads a local data/raw/<fips>/manifest.json.
    kaufman, _ = resolve_county(scoring_cfg, "48257", root=None)
    assert export_pdf._page_title(kaufman) == "Kaufman County, TX - Raw-Land Screening"

    # Any other county flows through from cfg instead of the old hardcode.
    other = {"project": {"county_name": "Van Zandt County, TX"}}
    title = export_pdf._page_title(other)
    assert title == "Van Zandt County, TX - Raw-Land Screening"
    assert "Kaufman" not in title
