"""The copy to share: the same results, with nothing that names or locates an owner."""

from __future__ import annotations

import zipfile

import pandas as pd
import pytest
from typer.testing import CliRunner

from parcels import cli, export_map, export_pdf, export_public, filters, scoring, summary
from parcels import enrich as enrich_mod
from parcels.config import resolve_county
from test_byo_county import _cfg, _fixtures
from test_map import _mini_scored
from test_pdf_content import _full_row

OWNERS = ("SMITH FAMILY TRUST", "JONES LLC", "Dallas", "Tulsa")


@pytest.fixture
def county(tmp_path, scoring_cfg):
    _fixtures(tmp_path)
    cfg, fips = resolve_county(_cfg(scoring_cfg), "40109", root=tmp_path)
    filters.run_filter(cfg, tmp_path)
    enrich_mod.run_enrich(cfg, tmp_path)
    scoring.run_score(cfg, tmp_path)
    return cfg, tmp_path, fips


def test_share_zip_holds_the_results_without_owners(county, monkeypatch):
    cfg, root, fips = county
    drawn = []
    real = export_pdf._render_page
    monkeypatch.setattr(export_pdf, "_render_page",
                        lambda parcel, row, *a: (drawn.append((parcel, row)), real(parcel, row, *a)))
    monkeypatch.setattr(cli, "_load", lambda county=None: county_args)
    county_args = (cfg, root, fips)
    r = CliRunner().invoke(cli.app, ["share"])
    assert r.exit_code == 0, r.output
    with zipfile.ZipFile(root / f"out/{fips}/share_{fips}.zip") as z:
        assert z.namelist() == ["READ ME FIRST.txt", "map.html", "parcel_01.pdf", "top50.csv"]
        text = {n: z.read(n).decode("utf-8") for n in z.namelist() if not n.endswith(".pdf")}
        assert z.read("parcel_01.pdf").startswith(b"%PDF")
        table = pd.read_csv(z.open("top50.csv"))
    for name, body in text.items():
        assert not [o for o in OWNERS if o in body], name
    # the PDF is drawn from a row that has no owner fields at all
    (parcel, row), = drawn
    assert not set(export_public.PRIVATE_COLUMNS) & (set(parcel.columns) | set(row.index))
    assert len(table) == 2 and not set(export_public.PRIVATE_COLUMNS) & set(table.columns)
    assert summary.LIMITS in text["READ ME FIRST.txt"] and summary.LIMITS in text["map.html"]
    # the everyday files are not written or changed by sharing
    assert [p.name for p in (root / f"out/{fips}").iterdir()] == [f"share_{fips}.zip"]


def test_everyday_map_still_shows_owners(scoring_cfg):
    g = _mini_scored()
    assert "SMITH FAMILY TRUST" in export_map.build_map(g, None, None, None, scoring_cfg).get_root().render()


def test_pdf_facts_say_the_owner_was_left_out(scoring_cfg):
    row = _full_row()
    content = export_pdf.pdf_content(row, scoring_cfg)
    assert dict(export_pdf._facts(row, content)[1])["Owner"] == "MADE-UP OWNER"
    shared = {k: v for k, v in row.items() if k not in export_public.PRIVATE_COLUMNS}
    place = dict(export_pdf._facts(shared, content)[1])
    assert place["Owner"] == "left out of this copy" and "Owner's state" not in place


def test_private_list_covers_every_owner_field(scoring_cfg):
    fields = scoring_cfg["parcels"]["fields"]
    personal = {f for f in fields if f.startswith(("owner", "mail", "situs"))}
    assert personal == set(export_public.PRIVATE_COLUMNS)


def test_share_needs_results_first(scoring_cfg, monkeypatch, tmp_path):
    cfg, fips = resolve_county(scoring_cfg, "48397", root=tmp_path)
    monkeypatch.setattr(cli, "_load", lambda county=None: (cfg, tmp_path, fips))
    r = CliRunner().invoke(cli.app, ["share"])
    assert r.exit_code == 2 and "no scored data" in r.output


def test_every_output_states_the_limits():
    for words in ("not appraisals", "not sale prices", "zoning", "title", "utilities", "owner would sell"):
        assert words in summary.LIMITS
    for words in ("zoning", "title", "utilities", "owner would sell", "local sales"):
        assert words in export_pdf.NEXT_CHECKS.replace("\n", " ")
    assert f"limits: {summary.LIMITS}" in summary.format_summary(
        {"county": "X", "tax_year": 1, "funnel": [], "grades": dict.fromkeys("ABC", 0), "scored": 0,
         "value_suspect": 0, "acs_growth_window": None, "limits": summary.LIMITS})
