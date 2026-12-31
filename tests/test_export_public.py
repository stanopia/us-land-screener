"""The public export: every scored parcel, and nothing that names or locates an owner."""

from __future__ import annotations

import pandas as pd
from typer.testing import CliRunner

from parcels import cli, export_csv, export_public, io
from test_export import _scored_gdf

PRIVATE = {"owner_name", "mail_city", "mail_state", "mail_addr", "mail_line1", "mail_line2",
           "mail_zip", "situs"}


def _marked():
    """The scored fixture with a findable marker in every private field."""
    g = _scored_gdf()
    for c in PRIVATE:
        g[c] = f"PRIVATE-{c}"
    return g


def test_no_private_columns_or_values(scoring_cfg):
    out = export_public.build_public(_marked(), scoring_cfg)
    assert not PRIVATE & set(out.columns)
    assert "PRIVATE" not in out.to_csv(index=False)


def test_new_top50_columns_must_be_classified():
    # a column added to the top-50 CSV has to be listed as public or private on purpose
    assert set(export_csv.CSV_COLUMNS) - set(export_public.PUBLIC_COLUMNS) <= PRIVATE
    assert [c for c in export_csv.CSV_COLUMNS if c not in PRIVATE] == export_public.PUBLIC_COLUMNS


def test_exports_every_parcel_and_matches_top50(scoring_cfg):
    g = _marked()
    cfg = {**scoring_cfg, "ranking": {**scoring_cfg["ranking"], "top_n": 1}}
    out = export_public.build_public(g, cfg)
    assert len(out) == len(g) > 1
    top = export_csv.build_top50(g, cfg)[export_public.PUBLIC_COLUMNS]
    pd.testing.assert_frame_equal(out.head(1), top, check_dtype=False)
    assert cfg["ranking"]["top_n"] == 1  # caller's config is not modified


def test_cli_writes_file_and_missing_scored_exits_2(scoring_cfg, monkeypatch, tmp_path):
    cfg = {**scoring_cfg, "interim": {"scored": "scored.parquet"},
           "output": {**scoring_cfg["output"], "public_csv": "out/parcels_public.csv"}}
    monkeypatch.setattr(cli, "_load", lambda county=None: (cfg, tmp_path, "48257"))
    r = CliRunner().invoke(cli.app, ["export-public"])
    assert r.exit_code == 2 and "no scored data" in r.output
    io.write_geoparquet(_marked(), tmp_path / "scored.parquet")
    r = CliRunner().invoke(cli.app, ["export-public"])
    assert r.exit_code == 0
    text = (tmp_path / "out/parcels_public.csv").read_text()
    assert "PRIVATE" not in text and text.startswith("rank,prop_id,")
