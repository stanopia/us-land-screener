"""M7 offline tests (criterion 11): the pure pdf_content function and parcel
selection. No PDF bytes are parsed here (no pypdf); the page-count and legibility
checks are done on the real output / by Stan.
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
    assert c["source_vintage"] == 2025 and c["source_label"] == "StratMap"  # P5-M2b (was stratmap_vintage)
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
    heavy note load. Phase 2/3 added notes until the fixed-position notes ran into
    the disclaimer; the flowed layout must survive more notes than Kaufman has.
    Renders offline (Agg) and measures text extents -- no PDF bytes parsed."""
    import matplotlib.pyplot as plt

    content = export_pdf.pdf_content(_scored(False).iloc[0], scoring_cfg)
    # 7 notes: acq (D13) + vacancy (D43) + growth (D15) + all three env layers missing
    # (D24) + value (D26) -- a heavier load than Kaufman's 5, to catch a future note
    # tipping the block back into the disclaimer.
    notes = [
        "no_acq_date flags every parcel by design: the StratMap source carries a "
        "constant snapshot acquisition date (D13), so the hold component is 0 for all.",
        summary.vacancy_note(["imp_zero_fallback"] * 2008 + [""] * 828, 2836),
        "tract_growth_pct spans a 3-year ACS window (2021->2024), not the SPEC's "
        "4-year; the growth threshold is unchanged (D15).",
        "wetlands: no data for this county, so it scored half points and each parcel "
        "is flagged (D24).",
        "soils: no data for this county, so it scored half points and each parcel "
        "is flagged (D24).",
        "canopy: no data for this county, so it scored half points and each parcel "
        "is flagged (D24).",
        "value factor: appraised $/acre vs the median of comparable vacant/ag parcels "
        "(appraisal_peers: within 5 mi, +/-50% acreage, >=5 peers) -- a noisy "
        "lead-finder, not a valuation; 23 parcels had too few peers and 107 no usable "
        "value (half points, flagged no_comps).",
    ]

    sources = scoring_cfg["parcels"]["sources"]
    if load == "north_carolina":  # the longest real set of notes
        nc = sources["north_carolina"]
        notes = [nc["acq_note"], notes[1], notes[2], notes[-1], f"parcels: {nc['note']}",
                 f"roads: {scoring_cfg['roads']['sources']['tiger']['note']}",
                 "working CRS: EPSG:26917 (utm_auto: NAD83 / UTM zone 17N from the parcel "
                 "extent); acres/distances are computed in this projection (D37)."]
    elif load == "kaufman":
        notes = [notes[0], notes[1], notes[2],
                 "soils: 5 parcels had no data (half points, flagged).", notes[-1]]

    fig = plt.figure(figsize=(8.5, 11))
    ax = fig.add_subplot(export_pdf._page_grid(fig)[2, :])
    export_pdf._draw_footer(ax, content, notes)
    fig.canvas.draw()
    r = fig.canvas.get_renderer()

    notes_t = next(t for t in ax.texts if t.get_text().startswith("Data vintage"))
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
