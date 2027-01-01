"""Regression: a fresh Kaufman (48257) run reproduces the pre-refactor
top50.csv byte-for-byte (baseline hash captured before the county refactor).

Runs in-process (ACS from cache -> no socket) and skips where the Kaufman raw
data / ACS cache aren't present, so it exercises the real pipeline on the
analyst's machine and no-ops in CI or a fresh clone.

This test *recomputes and overwrites* Kaufman's interim/out files, so it is
opt-in: set PARCELS_REGRESSION=1 to run it (see the README test line). The
default `pytest` run stays fast and side-effect-free.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from parcels import enrich as enrich_mod
from parcels import export_csv, filters, scoring
from parcels.config import find_config, load_config, resolve_county

REPO = Path(__file__).parents[1]
FIPS = "48257"


@pytest.mark.e2e
def test_kaufman_top50_byte_identical():
    if os.environ.get("PARCELS_REGRESSION") != "1":
        pytest.skip("set PARCELS_REGRESSION=1 to run the Kaufman regression (rewrites out/48257)")
    raw = REPO / f"data/raw/{FIPS}/parcels"
    acs = REPO / f"data/interim/{FIPS}/acs_2021.json"
    if not (raw.is_dir() and any(raw.iterdir()) and acs.exists()):
        pytest.skip("Kaufman raw data / ACS cache not present (run `parcels fetch --county 48257`)")

    cfg, _ = resolve_county(load_config(find_config()), FIPS, root=REPO)
    filters.run_filter(cfg, REPO)
    enrich_mod.run_enrich(cfg, REPO)  # ACS read from cache; no network
    scoring.run_score(cfg, REPO)
    path, _ = export_csv.run_export_csv(cfg, REPO)

    got = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    baseline = (REPO / "tests/fixtures/kaufman_top50_baseline.sha256").read_text().strip()
    assert got == baseline, "Kaufman top50.csv changed vs the pre-refactor baseline"
