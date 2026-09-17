"""Load the YAML configuration.

Every threshold, weight, cutoff, regex, code list, and raw path lives in
config.yaml (no magic numbers in code). This module only locates and parses it.
"""

from __future__ import annotations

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
    raise FileNotFoundError(
        "config.yaml not found in the current directory or any parent"
    )


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    """Return the parsed configuration as a plain dict."""
    cfg_path = Path(path) if path is not None else find_config()
    with open(cfg_path, "r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)
