"""Load the YAML configuration and resolve the active county.

Every threshold, weight, cutoff, regex, code list, and raw path lives in
config.yaml (no magic numbers in code). Paths are templated with ``{fips}`` so
each county's raw/interim/output live under their own folder; ``resolve_county``
picks the active county and expands those placeholders.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

import yaml

from . import io, parcel_source  # neither imports config; keep it that way or this cycles

ROOT_ENV = "PARCELS_ROOT"      # writable workspace root (data/ + out/ resolve against it)
CONFIG_ENV = "PARCELS_CONFIG"  # explicit config.yaml path
_PKG_DIR = Path(__file__).parent


def find_config(start: Path | None = None) -> Path:
    """Locate config.yaml at the repo root by walking up from `start` (cwd)."""
    here = (start or Path.cwd()).resolve()
    for directory in (here, *here.parents):
        candidate = directory / "config.yaml"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("config.yaml not found in the current directory or any parent")


def _follow_link_text(p: Path) -> Path:
    """`p`, or the file it names when git wrote a symlink out as text. Git on Windows
    does that by default: the file then holds just '../../config.yaml'."""
    try:
        text = p.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return p
    if text.startswith("..") and "\n" not in text:
        target = (p.parent / text).resolve()
        if target.is_file():
            return target
    return p


def default_config_path() -> Path:
    """The config.yaml shipped inside the package: a symlink to the repo config.yaml
    in a checkout, a real copy inside an installed wheel (uv_build follows the link)."""
    return _follow_link_text(_PKG_DIR / "default_config.yaml")


def default_streamlit_path() -> Path:
    """The .streamlit/config.toml shipped inside the package (telemetry/email off)."""
    return _follow_link_text(_PKG_DIR / "default_streamlit.toml")


def _packaged_default_ok() -> bool:
    """True if the packaged default is real config content, not the literal target
    path ('../../config.yaml') a no-symlink (e.g. Windows) checkout leaves behind when
    it can't materialize the symlink. A working symlink or a real copy reads as config;
    a minimal but valid config is still accepted (we check the content, not its size)."""
    p = default_config_path()
    try:
        return p.is_file() and not p.read_text(encoding="utf-8", errors="ignore").lstrip().startswith("..")
    except OSError:
        return False


@dataclass(frozen=True)
class Locations:
    """Where the CLI/UI found its config and where it will write data/ + out/."""

    config: Path   # the config.yaml to load
    root: Path     # writable workspace root
    source: str    # "explicit" | "found" | "packaged"


def locate(cwd: Path | None = None, env: Mapping[str, str] | None = None,
           root: Path | None = None, config: Path | None = None) -> Locations:
    """Resolve the config file and the writable workspace root, decoupled so an
    installed tool never writes into site-packages.

    config: `--config`/PARCELS_CONFIG > walk-up from **cwd** > the packaged default.
    root:   `--root`/PARCELS_ROOT > the found config's directory > cwd.
    The config walk-up ALWAYS starts at cwd — `--root` only relocates the workspace,
    it never steers config discovery. In the repo with nothing set this is exactly
    `find_config().parent`, so behavior/outputs are unchanged.
    """
    cwd = (cwd or Path.cwd()).resolve()
    env = os.environ if env is None else env

    root_hint = root if root is not None else (Path(env[ROOT_ENV]) if env.get(ROOT_ENV) else None)
    if root_hint is not None:
        root_hint = (cwd / root_hint).resolve()          # relative values bind to cwd
        if not root_hint.is_dir():
            raise NotADirectoryError(
                f"root directory does not exist: {root_hint} "
                f"(create it, or run `parcels init {root_hint}`)")

    cfg_hint = config if config is not None else (Path(env[CONFIG_ENV]) if env.get(CONFIG_ENV) else None)
    if cfg_hint is not None:
        cfg_path = (cwd / cfg_hint).resolve()
        if not cfg_path.is_file():
            raise FileNotFoundError(f"config file not found: {cfg_path}")
        return Locations(cfg_path, root_hint or cwd, "explicit")

    try:
        found = find_config(cwd)
    except FileNotFoundError:
        if not _packaged_default_ok():
            raise FileNotFoundError(
                "no config.yaml found and the packaged default is missing/broken "
                "(symlink checkout?); run `parcels init` to scaffold one"
            ) from None
        return Locations(default_config_path(), root_hint or cwd, "packaged")
    return Locations(found, root_hint or found.parent, "found")


def scaffold_workspace(target: Path, force: bool = False) -> list[tuple[Path, str]]:
    """Copy the packaged config.yaml + .streamlit/config.toml into `target` (created
    if missing). Existing files are kept unless `force`. Returns [(path, wrote|kept)]."""
    target = Path(target).resolve()
    target.mkdir(parents=True, exist_ok=True)
    out: list[tuple[Path, str]] = []
    for src, rel in ((default_config_path(), "config.yaml"),
                     (default_streamlit_path(), ".streamlit/config.toml")):
        dst = target / rel
        if dst.exists() and not force:
            out.append((dst, "kept"))
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)                         # follows the symlink -> real content
        out.append((dst, "wrote"))
    return out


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


def validate_roads(cfg: dict) -> None:
    """Load-time guardrail (D36) for the road-source seam. Skipped when `roads` is
    absent (minimal test configs). Catches a retired `enrich.major_road` key and any
    malformed profile so misconfiguration fails at load, not deep in enrich."""
    rd = cfg.get("roads")
    if not rd:
        return
    if cfg.get("enrich", {}).get("major_road") is not None:
        raise ValueError("enrich.major_road is retired; move its values to roads.sources.txdot (D36)")
    if "raw" in cfg and "roads" not in cfg["raw"]:
        raise ValueError("roads: block requires raw.roads (the road source directory)")
    sources = rd.get("sources") or {}
    if not sources:
        raise ValueError("roads.sources must define at least one profile")
    src = rd.get("source", "auto")
    if src != "auto" and src not in sources:
        raise ValueError(f"roads.source {src!r} is not one of {sorted(sources)} (or 'auto')")
    if rd.get("default_source") not in sources:
        raise ValueError(f"roads.default_source must be one of {sorted(sources)}")
    for st, name in (rd.get("state_sources") or {}).items():
        if name not in sources:
            raise ValueError(f"roads.state_sources[{st!r}]={name!r} is not a defined source")
    fetch = cfg.get("fetch")
    for name, sp in sources.items():
        if not isinstance(sp.get("major_field"), str) or not sp.get("major_values"):
            raise ValueError(f"roads.sources.{name} needs a str major_field and non-empty major_values")
        if not isinstance(sp.get("name_field"), str):
            raise ValueError(f"roads.sources.{name} needs a str name_field")
        if sp.get("fetch_kind") not in ("arcgis", "tiger"):
            raise ValueError(f"roads.sources.{name}.fetch_kind must be 'arcgis' or 'tiger'")
        if not sp.get("fetch_key"):
            raise ValueError(f"roads.sources.{name} needs a fetch_key")
        if sp.get("frontage_field") is not None and not sp.get("frontage_values"):
            raise ValueError(f"roads.sources.{name} sets frontage_field but no frontage_values")
        if fetch is not None and sp["fetch_key"] not in fetch:
            raise ValueError(f"roads.sources.{name}.fetch_key {sp['fetch_key']!r} has no fetch.{sp['fetch_key']} block")


@lru_cache(maxsize=1)
def load_state_abbrs() -> dict[str, str]:
    """state FIPS (2-digit) -> USPS abbreviation, from the packaged us_states.json."""
    return json.loads((_PKG_DIR / "us_states.json").read_text(encoding="utf-8"))


def validate_crs(cfg: dict) -> None:
    """Load-time guardrail (D37) for the per-county working-CRS rule. Skipped when
    `crs` is absent (minimal test configs)."""
    crs = cfg.get("crs")
    if not crs:
        return
    working = crs.get("working")
    if working != "auto" and not isinstance(working, int):
        raise ValueError(f"crs.working must be an int EPSG or 'auto', got {working!r}")
    for key in ("state_working", "county_working"):
        m = crs.get(key)
        if m is not None and (not isinstance(m, dict)
                              or not all(isinstance(v, int) for v in m.values())):
            raise ValueError(f"crs.{key} must map FIPS strings to int EPSG codes")
    if working == "auto" and not isinstance(crs.get("utm_datum"), str):
        raise ValueError("crs.working is 'auto' but crs.utm_datum (e.g. NAD83) is unset")


def resolve_working_crs(cfg: dict, fips: str, root: Path | None) -> tuple[int | str, str]:
    """Pick the working CRS for a county (D37). Order: explicit int crs.working >
    crs.county_working[fips] > crs.state_working[state] > a NAD83 UTM zone estimated
    from the parcel file's extent. Never raises: an unresolvable CRS is returned as a
    loud "unresolved: ..." string (which downstream to_crs() rejects) so nothing
    silently proceeds in the wrong projection. Returns (crs, basis)."""
    crs = cfg["crs"]
    working = crs.get("working")
    if isinstance(working, int):
        return working, "config crs.working"
    cw = (crs.get("county_working") or {}).get(fips)
    if isinstance(cw, int):
        return cw, "crs.county_working"
    sw = (crs.get("state_working") or {}).get(fips[:2])
    if isinstance(sw, int):
        return sw, "crs.state_working"
    if root is None:
        return "unresolved: no workspace root", "unresolved"
    raw = cfg.get("raw", {}).get("parcels")
    if not raw:
        return "unresolved: no raw.parcels configured", "unresolved"
    try:
        cands = io.discover(io.resolve_path(root, raw["dir"]), raw.get("glob", "*"))
        ref, _ = io.select_vector("parcels", cands, raw.get("layer"))
        info = io.inspect_vector("parcels", ref)
        if info.crs is None:
            return "unresolved: parcels have no CRS", "unresolved"
        import geopandas as gpd
        from shapely.geometry import box
        est = gpd.GeoSeries([box(*info.total_bounds)], crs=info.crs).estimate_utm_crs(
            datum_name=crs["utm_datum"])
        return est.to_epsg(), f"utm_auto: {est.name} from the parcel extent"
    except Exception as e:  # noqa: BLE001 — best-effort; a sentinel is loud enough downstream
        return f"unresolved: cannot read parcels ({str(e)[:120]})", "unresolved"


def validate_parcels(cfg: dict) -> None:
    """Load-time guardrail (D38) for the parcel-source seam. Skipped when `parcels`
    is absent (minimal test configs). Rejects the retired `field_map.parcels` key and
    any malformed profile / field_map so misconfiguration fails at load."""
    pc = cfg.get("parcels")
    if not pc:
        return
    if "parcels" in cfg.get("field_map", {}):
        raise ValueError("field_map.parcels is retired; rename it to field_map.stratmap (P5-M2b)")
    sources = pc.get("sources") or {}
    if not sources:
        raise ValueError("parcels.sources must define at least one profile")
    src = pc.get("source", "auto")
    if src != "auto" and src not in sources:
        raise ValueError(f"parcels.source {src!r} is not one of {sorted(sources)} (or 'auto')")
    if pc.get("default_source") not in sources:
        raise ValueError(f"parcels.default_source must be one of {sorted(sources)}")
    for st, name in (pc.get("state_sources") or {}).items():
        if name not in sources:
            raise ValueError(f"parcels.state_sources[{st!r}]={name!r} is not a defined source")
    fields = set(pc.get("fields") or [])
    if not fields:
        raise ValueError("parcels.fields must list the DATA MODEL field names")
    if not set(pc.get("required_fields") or []) <= fields:
        raise ValueError("parcels.required_fields must be a subset of parcels.fields")
    if not set(pc.get("numeric_fields") or []) <= fields:
        raise ValueError("parcels.numeric_fields must be a subset of parcels.fields")
    field_maps = cfg.get("field_map", {})
    fetch = cfg.get("fetch")
    for name, sp in sources.items():
        if not isinstance(sp.get("label"), str):
            raise ValueError(f"parcels.sources.{name} needs a str label")
        fmk = sp.get("field_map")
        if fmk not in field_maps:
            raise ValueError(f"parcels.sources.{name}.field_map {fmk!r} has no field_map.{fmk} block")
        if set(field_maps[fmk]) != fields:
            extra = set(field_maps[fmk]) - fields
            missing = fields - set(field_maps[fmk])
            raise ValueError(f"field_map.{fmk} keys must equal parcels.fields "
                             f"(extra={sorted(extra)}, missing={sorted(missing)})")
        if sp.get("fetch") is not None and fetch is not None and sp["fetch"] not in fetch:
            raise ValueError(f"parcels.sources.{name}.fetch {sp['fetch']!r} has no fetch.{sp['fetch']} block")


def _deep_merge(base: dict, over: dict) -> dict:
    """`over` laid onto `base` in place: dicts merge, anything else replaces."""
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = copy.deepcopy(v)
    return base


def apply_source_overrides(cfg: dict) -> None:
    """Lay the active parcel source's `overrides` onto the config (D41), e.g. a state's
    own land-use codes. A source without overrides (StratMap, file) changes nothing."""
    if not cfg.get("parcels"):
        return
    over = parcel_source.spec(cfg).get("overrides")
    if over:
        _deep_merge(cfg, over)


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    """Return the parsed configuration as a plain dict (with {fips} placeholders)."""
    cfg_path = Path(path) if path is not None else find_config()
    with open(cfg_path, "r", encoding="utf-8") as handle:
        cfg = yaml.safe_load(handle)
    validate_scoring(cfg)
    validate_roads(cfg)
    validate_crs(cfg)
    validate_parcels(cfg)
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
            name = json.loads(manifest.read_text(encoding="utf-8")).get("county_name")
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
    proj["state_abbr"] = load_state_abbrs().get(fips[:2])   # None if unknown (P5-M2a)
    apply_source_overrides(out)
    if "crs" in out:  # per-county working CRS (D37); TX hits state_working before any disk read
        out["crs"]["working"], out["crs"]["working_basis"] = resolve_working_crs(out, fips, root)
    return out, fips
