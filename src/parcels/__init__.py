"""parcels — config-driven raw-land screener for U.S. counties (CLI + local dashboard).

A per-county pipeline: fetch -> filter -> enrich -> score -> export/run, plus
outreach (owner mailing list), freshness (data-staleness checks), and schedule
(auto-refresh). See config.yaml for every threshold and path, CLAUDE.md for
conventions, and docs/decisions.md for past decisions.
"""

__version__ = "0.2.0"
