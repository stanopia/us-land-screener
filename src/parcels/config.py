"""Load the YAML configuration and resolve the active county.

Every threshold, weight, cutoff, regex, code list, and raw path lives in
config.yaml (no magic numbers in code). Paths are templated with ``{fips}`` so
each county's raw/interim/output live under their own folder; ``resolve_county``
picks the active county and expands those placeholders.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import yaml


def find_config(start: Path | None = None) -> Path:
    """Locate config.yaml at the repo root by walking up from `start` (cwd)."""
    here = (start or Path.cwd()).resolve()
    for directory in (here, *here.parents):
        candidate = directory / "config.yaml"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("config.yaml not found in the current directory or any parent")


def validate_scoring(cfg: dict) -> None:
    """Load-time guardrail (D21): scoring.weights sum to 100 and the owner
    components equal weights.owner. Skipped when scoring is absent (minimal test
    configs), so it only bites the real config."""
    sc = cfg.get("scoring")
    if not sc or "weights" not in sc:
        return
    total = sum(sc["weights"].values())
    if total != 100:
        raise ValueError(f"scoring.weights must sum to 100, got {total}: {sc['weights']}")
    ow = sc.get("owner", {})
    if "out_of_state_pts" in ow and "hold_pts" in ow:
        got = ow["out_of_state_pts"] + ow["hold_pts"]
        if got != sc["weights"].get("owner"):
            raise ValueError(
                f"owner out_of_state_pts + hold_pts ({got}) must equal weights.owner "
                f"({sc['weights'].get('owner')})"
            )


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    """Return the parsed configuration as a plain dict (with {fips} placeholders)."""
    cfg_path = Path(path) if path is not None else find_config()
    with open(cfg_path, "r", encoding="utf-8") as handle:
        cfg = yaml.safe_load(handle)
    validate_scoring(cfg)
    return cfg


def _expand(obj: Any, fips: str) -> Any:
    """Recursively replace the {fips} placeholder in every string value."""
    if isinstance(obj, str):
        return obj.replace("{fips}", fips)
    if isinstance(obj, dict):
        return {k: _expand(v, fips) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_expand(v, fips) for v in obj]
    return obj


def _county_name(cfg: dict, fips: str, root: Path | None) -> str:
    """County display name: fetch manifest first, then the config map, then a fallback."""
    if root is not None:
        manifest = Path(root) / "data" / "raw" / fips / "manifest.json"
        try:
            name = json.loads(manifest.read_text()).get("county_name")
            if name:
                return str(name)
        except (OSError, ValueError):
            pass
    return cfg.get("project", {}).get("county_names", {}).get(fips, f"County {fips}")


def resolve_county(
    cfg: dict, fips: str | None = None, root: Path | None = None
) -> tuple[dict, str]:
    """Return (resolved_cfg, fips): choose the active county, derive state/county
    codes, expand {fips} in all paths, and set project.county_name.

    fips precedence: explicit arg (CLI --county) > project.default_fips.
    """
    proj_in = cfg.get("project", {})
    fips = fips or proj_in.get("default_fips") or proj_in.get("county_fips")
    if not fips:
        raise ValueError("no county selected: pass --county or set project.default_fips")
    fips = str(fips)
    if len(fips) != 5 or not fips.isdigit():
        raise ValueError(f"county fips must be 5 digits, got {fips!r}")
    out = _expand(copy.deepcopy(cfg), fips)
    proj = out.setdefault("project", {})
    proj["county_fips"] = fips
    proj["state_fips"] = fips[:2]
    proj["county_fips_3"] = fips[2:]
    proj["county_name"] = _county_name(cfg, fips, root)
    return out, fips
