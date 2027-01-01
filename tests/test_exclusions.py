"""Exclusion-rule tests: offline synthetic geometries."""

from __future__ import annotations

import geopandas as gpd
from shapely.geometry import LineString, box

from parcels import filters
from parcels import roads as roads_mod

CRS = 32138  # working CRS, meters


def _cfg():
    return {
        "exclusions": {
            "order": ["flood", "no_frontage", "gov_owner"],
            "flood": {"sfha_field": "SFHA_TF", "sfha_true_value": "T", "max_pct_area": 25},
            "frontage": {"max_dist_m": 30},
            "gov_owner": {
                "regex_terms": [
                    "COUNTY",
                    "CITY OF",
                    "STATE OF",
                    "ISD",
                    "SCHOOL",
                    "MUD",
                    "DISTRICT",
                    "AUTHORITY",
                    "UNITED STATES",
                    "CHURCH",
                    "CEMETERY",
                    "UNIVERSITY",
                    "RAILROAD",
                    "UTILITY",
                ],
                "exempt_land_use_codes": [],
            },
        },
        "filters": {"use_codes": ["C1", "D1", "D2", "E"], "use_code_match": "family_token"},
    }


def _parcel(owner="SMITH FAMILY TRUST"):
    # 100x100 m parcel = 10,000 m^2
    return gpd.GeoDataFrame(
        {"owner_name": [owner], "stat_land_use": ["E1"]},
        geometry=[box(0, 0, 100, 100)],
        crs=CRS,
    )


def _flood(frac):
    # T polygon covering the bottom `frac` of the parcel
    return gpd.GeoDataFrame({"SFHA_TF": ["T"]}, geometry=[box(0, 0, 100, 100 * frac)], crs=CRS)


def _flood_none():
    # a T polygon far away -> 0% overlap
    return gpd.GeoDataFrame({"SFHA_TF": ["T"]}, geometry=[box(9000, 9000, 9100, 9100)], crs=CRS)


def _road_near():  # 10 m above the parcel top edge -> within 30 m
    return gpd.GeoDataFrame(
        {"HSYS": ["CR"]}, geometry=[LineString([(0, 110), (100, 110)])], crs=CRS
    )


def _road_far():  # 200 m away -> beyond 30 m
    return gpd.GeoDataFrame(
        {"HSYS": ["CR"]}, geometry=[LineString([(0, 300), (100, 300)])], crs=CRS
    )


_TIGER = {"name": "tiger", "label": "TIGER", "frontage_field": "MTFCC",
          "frontage_values": ["S1100", "S1200", "S1400", "S1630", "S1640"],
          "major_field": "MTFCC", "major_values": ["S1100", "S1200"], "name_field": "FULLNAME"}


def test_tiger_frontage_ignores_nonvehicular_roads():
    # a walkway (S1710) within 30 m and a vehicular road (S1400) 300 m away
    roads = gpd.GeoDataFrame(
        {"MTFCC": ["S1710", "S1400"], "FULLNAME": ["Walk", "County Rd"]},
        geometry=[LineString([(0, 110), (100, 110)]), LineString([(0, 400), (100, 400)])], crs=CRS,
    )
    # TIGER frontage excludes the walkway -> nearest vehicular road is 300 m -> no_frontage
    out, _ = filters.apply_exclusions(
        _parcel(), _flood_none(), roads_mod.frontage_subset(roads, _TIGER), _cfg())
    assert out["exclusion_reason"].iloc[0] == "no_frontage"
    # counting the walkway (no subset) it would pass -> shows why the include list matters
    out2, _ = filters.apply_exclusions(_parcel(), _flood_none(), roads, _cfg())
    assert not bool(out2["excluded"].iloc[0])


def test_flood_30pct_excluded_20pct_passes():
    c = _cfg()
    out, _ = filters.apply_exclusions(_parcel(), _flood(0.30), _road_near(), c)
    assert out["exclusion_reason"].iloc[0] == "flood"
    assert 29 < out["pct_floodplain"].iloc[0] < 31
    out, _ = filters.apply_exclusions(_parcel(), _flood(0.20), _road_near(), c)
    assert not bool(out["excluded"].iloc[0])


def test_flood_exactly_25_passes():
    c = _cfg()
    out, _ = filters.apply_exclusions(_parcel(), _flood(0.25), _road_near(), c)
    assert abs(out["pct_floodplain"].iloc[0] - 25.0) < 0.01
    assert not bool(out["excluded"].iloc[0])  # exactly 25% passes


def test_no_frontage_100m_excluded():
    c = _cfg()
    out, _ = filters.apply_exclusions(_parcel(), _flood_none(), _road_far(), c)
    assert out["exclusion_reason"].iloc[0] == "no_frontage"
    out, _ = filters.apply_exclusions(_parcel(), _flood_none(), _road_near(), c)
    assert not bool(out["excluded"].iloc[0])


def test_gov_owner_regex_word_boundaries():
    c = _cfg()
    owners = [
        "KAUFMAN COUNTY",
        "FORNEY ISD",
        "CITY OF FORNEY",
        "SMITH FAMILY TRUST",
        "WISDOM RANCH LLC",
    ]
    g = gpd.GeoDataFrame(
        {"owner_name": owners, "stat_land_use": ["E1"] * len(owners)},
        geometry=[box(0, 0, 10, 10) for _ in owners],
        crs=CRS,
    )
    mask = filters.gov_owner_mask(g, c).tolist()
    # gov, gov, gov, not, not (WISDOM must NOT match ISD)
    assert mask == [True, True, True, False, False]


def test_gov_owner_excludes_in_pipeline():
    c = _cfg()
    out, _ = filters.apply_exclusions(_parcel("KAUFMAN COUNTY"), _flood_none(), _road_near(), c)
    assert out["exclusion_reason"].iloc[0] == "gov_owner"
    out, _ = filters.apply_exclusions(_parcel("SMITH FAMILY TRUST"), _flood_none(), _road_near(), c)
    assert not bool(out["excluded"].iloc[0])


def test_use_code_family_token_match():
    codes = ["C1", "D1", "D2", "E"]
    import pandas as pd

    s = pd.Series(["E1", "E4", "E", "A1", "D2", "A1,E1", "D1", "C1", "F1", ""])
    got = filters.use_code_mask(s, codes, "family_token").tolist()
    # E1/E4/E match E family; A1 no; D2 exact; A1,E1 via E1; D1 exact; C1 exact; F1 no; blank no
    assert got == [True, True, True, False, True, True, True, True, False, False]


def test_overlapping_flood_shapes_count_once():
    both = gpd.GeoDataFrame({"SFHA_TF": ["T", "T"]},
                            geometry=[box(0, 0, 100, 20), box(0, 10, 100, 24)], crs=CRS)
    out, removed = filters.apply_exclusions(_parcel(), both, _road_near(), _cfg())
    assert abs(out["pct_floodplain"].iloc[0] - 24) < 0.01    # 34 if the overlap counted twice
    assert removed["flood"] == 0


def test_a_parcel_that_breaks_every_rule_is_counted_once():
    out, removed = filters.apply_exclusions(_parcel("SAMPLE COUNTY"), _flood(0.9), _road_far(), _cfg())
    assert removed == {"flood": 1, "no_frontage": 0, "gov_owner": 0}
    assert out["exclusion_reason"].tolist() == ["flood"]     # the first rule gives the reason
