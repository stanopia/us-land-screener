"""Smoke test: the CLI loads and exposes every command."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from parcels.cli import app

runner = CliRunner()

EXPECTED_COMMANDS = [
    "check-data",
    "profile",
    "filter",
    "enrich",
    "score",
    "export",
    "outreach",
    "share",
    "shortlist",
    "freshness",
    "schedule",
    "init",
    "run",
    "fetch",
    "ui",
]


@pytest.mark.integration
def test_help_lists_all_commands():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0, result.output
    for command in EXPECTED_COMMANDS:
        assert command in result.output, f"missing command in --help: {command}"
