"""The Census population reader: parsing, caching, and what happens when a year is missing."""

from __future__ import annotations

import pytest
import requests

from parcels import acs
from parcels.config import resolve_county

ROWS = """GEO_ID|B01003_E001|B01003_M001
0400000US48|30000000|0
1400000US48257050100|4200|310
1400000US48257050200|-555555555|0
1400000US48257050300||
1400000US48259970100|9999|10"""


class _Resp:
    encoding = None

    def __init__(self, text: str, status: int):
        self.text, self.status = text, status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(f"{self.status}")

    def iter_lines(self, decode_unicode=False):
        return iter(self.text.splitlines())


@pytest.fixture
def census(monkeypatch, scoring_cfg, tmp_path):
    """Serve ROWS for the years in `years`, and 404 for any other. Records each request."""
    cfg, _ = resolve_county(scoring_cfg, "48257", root=tmp_path)

    def serve(years, text=ROWS):
        asked = []

        def get(url, **kwargs):
            year = int(url.split("summary_file/")[1][:4])
            asked.append(year)
            return _Resp(text, 200 if year in years else 404)
        monkeypatch.setattr(acs.requests, "get", get)
        return cfg, tmp_path, asked
    return serve


def test_reads_only_this_countys_tracts_and_keeps_gaps_as_gaps(census):
    cfg, root, asked = census({2024})
    want = {"48257050100": 4200.0, "48257050200": None, "48257050300": None}   # never 0 or -555555555
    assert acs.fetch_vintage(cfg, root, 2024) == want
    assert acs.fetch_vintage(cfg, root, 2024) == want and asked == [2024]      # the second came from disk


def test_a_county_with_no_rows_is_an_error_and_is_not_cached(census):
    cfg, root, _ = census({2024}, text="GEO_ID|B01003_E001\n1400000US01001000100|5")
    with pytest.raises(RuntimeError, match="no tracts for county 48257"):
        acs.fetch_vintage(cfg, root, 2024)
    assert not list(root.rglob("acs_*.json"))


def test_growth_uses_the_nearest_published_years_and_reports_them(census):
    cfg, root, _ = census({2022, 2023})      # asked for 2021 and 2024
    _, _, base, current = acs.get_growth(cfg, root)
    assert (base, current) == (2022, 2023)


@pytest.mark.parametrize("years, message", [
    (set(), "no ACS 5-year base vintage"), ({2021}, "no ACS 5-year current vintage")])
def test_growth_stops_when_there_is_nothing_to_compare(census, years, message):
    cfg, root, _ = census(years)
    with pytest.raises(RuntimeError, match=message):
        acs.get_growth(cfg, root)
