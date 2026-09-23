"""Offline tests for the load-time scoring validation (D21): weights sum to 100
and the owner components equal weights.owner."""

from __future__ import annotations

import pytest

from parcels.config import find_config, load_config, validate_scoring


def test_validate_skips_without_scoring():
    validate_scoring({"project": {}})  # no scoring block -> no-op (minimal test configs)


def test_validate_accepts_sum_100():
    validate_scoring({"scoring": {"weights": {"a": 60, "b": 40}}})  # no owner -> sum check only


def test_validate_rejects_bad_sum():
    with pytest.raises(ValueError, match="sum to 100"):
        validate_scoring({"scoring": {"weights": {"a": 60, "b": 30}}})


def test_validate_rejects_owner_mismatch():
    cfg = {"scoring": {"weights": {"owner": 6, "rest": 94},
                       "owner": {"out_of_state_pts": 6, "hold_pts": 4}}}  # 10 != 6
    with pytest.raises(ValueError, match="weights.owner"):
        validate_scoring(cfg)


def test_shipped_config_passes_validation():
    # the real config.yaml must load without raising (weights sum 100, owner 6 == 6)
    load_config(find_config())
