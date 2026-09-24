"""M7 offline tests (criterion 11): the pure pdf_content function and parcel
selection. No PDF bytes are parsed here (no pypdf); the page-count and legibility
checks are done on the real output / by Stan.
"""

from __future__ import annotations

import geopandas as gpd
import pandas as pd
from shapely.geometry import box

from parcels import export_pdf
from parcels.config import resolve_county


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


def test_vintage_and_disclaimer(scoring_cfg):
    c = export_pdf.pdf_content(_scored(False).iloc[0], scoring_cfg)
    assert c["vintage"] == 2025  # the row's tax_year, not a hardcode
    assert c["stratmap_vintage"] == 2025  # from config fetch.parcels.vintage (P4-M2)
    dl = c["disclaimer"].lower()
    assert "illustrative" in dl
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
