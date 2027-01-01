"""acs: fetch ACS 5-year tract population (table B01003) and cache per vintage.

D2 was resolved as keyless Census API, but the API now requires a key for every
query (it redirects to a "missing key" page otherwise). Per the approved cut #3,
this module instead downloads the official, keyless **table-based Summary File**
from www2.census.gov and caches only this county's tracts in
data/interim/acs_<vintage>.json.

Network access lives only in this module; once the cache exists there is none.
The table-based SF starts at 2021 (no 2020 5-year), so the growth base is 2021.
To use the true 2020 5-year base, set CENSUS_API_KEY and switch back to the API.
"""

from __future__ import annotations

import json
from pathlib import Path

import requests

from . import io


def _table_id(variable: str) -> str:
    return variable.split("_")[0].lower()  # B01003_001E -> b01003


def _sf_url(cfg: dict, vintage: int) -> str:
    base = cfg["acs"]["summary_file_base"]
    tid = _table_id(cfg["acs"]["variable"])
    return f"{base}/{vintage}/table-based-SF/data/5YRData/acsdt5y{vintage}-{tid}.dat"


def _cache_path(cfg: dict, root: Path, vintage: int) -> Path:
    return io.resolve_path(root, cfg["acs"]["cache_dir"]) / f"acs_{vintage}.json"


def fetch_vintage(cfg: dict, root: Path, vintage: int) -> dict[str, float | None]:
    """Return {tract_geoid: population} for one ACS 5-year vintage (cached)."""
    cache = _cache_path(cfg, root, vintage)
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))["pop"]

    fips = str(cfg["project"]["county_fips"])
    prefix = f"1400000US{fips}"  # summary level 140 (tract) within the county
    # D55: Connecticut's tracts kept their numbers but moved to new county codes in 2022.
    # Tract numbers are unique across the state, so match on those from that year on.
    renumbered = cfg["acs"].get("match_by_tract_number_from")
    by_number = renumbered is not None and vintage >= renumbered
    if by_number:
        prefix = f"1400000US{fips[:2]}"
    resp = requests.get(_sf_url(cfg, vintage), timeout=180, stream=True)
    resp.raise_for_status()
    resp.encoding = resp.encoding or "utf-8"  # .dat has no charset header
    pop: dict[str, float | None] = {}
    for line in resp.iter_lines(decode_unicode=True):
        if not line or not line.startswith(prefix):
            continue
        parts = line.split("|")
        geoid = parts[0].split("US")[-1]  # 48257XXXXXX (11-digit tract geoid)
        if by_number:
            geoid = fips + geoid[-6:]
        try:
            est = float(parts[1])
        except (IndexError, ValueError):
            est = None
        pop[geoid] = est if (est is not None and est >= 0) else None
    if not pop:
        raise RuntimeError(f"no tracts for county {fips} in {_sf_url(cfg, vintage)}")

    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"vintage": vintage, "source": _sf_url(cfg, vintage), "pop": pop}), encoding="utf-8")
    return pop


def get_growth(cfg: dict, root: Path) -> tuple[dict, dict, int, int]:
    """Return (base_pop, current_pop, base_vintage_used, current_vintage_used).

    Base: the configured vintage_base, or the earliest available above it.
    Current: the configured vintage_current, or the latest available below it.
    """
    base_v = int(cfg["acs"]["vintage_base"])
    cur_v = int(cfg["acs"]["vintage_current"])

    base = base_used = None
    for y in range(base_v, cur_v):
        try:
            base, base_used = fetch_vintage(cfg, root, y), y
            break
        except requests.HTTPError:
            continue
    if base is None:
        raise RuntimeError(f"no ACS 5-year base vintage available from {base_v}")

    current = cur_used = None
    for y in range(cur_v, base_used, -1):
        try:
            current, cur_used = fetch_vintage(cfg, root, y), y
            break
        except requests.HTTPError:
            continue
    if current is None:
        raise RuntimeError(f"no ACS 5-year current vintage available down to {base_used + 1}")

    return base, current, base_used, cur_used
