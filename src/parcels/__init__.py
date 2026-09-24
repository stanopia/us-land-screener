"""parcels — config-driven raw-land screener for Texas counties (CLI + local dashboard).

A per-county pipeline: fetch -> filter -> enrich -> score -> export/run, plus
outreach (owner mailing list), freshness (data-staleness checks), and schedule
(auto-refresh). See config.yaml for every threshold and path, and CLAUDE.md for
conventions and guardrails.
"""

__version__ = "0.2.0"
