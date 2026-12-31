"""Offline tests for config/workspace discovery (P4-M4).

`locate()` is pure over (cwd, env, root, config); these assert the in-repo path is
unchanged, the packaged-default fallback fires only when nothing is found, `--root`
never steers config discovery, and the packaged defaults don't drift from the repo
originals. No network (socket blocked); no real install.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
import yaml

from parcels import __version__, config, ui_model
from parcels.config import (
    default_config_path,
    default_streamlit_path,
    load_config,
    locate,
    scaffold_workspace,
)

REPO = Path(__file__).parents[1]


def _mini_cfg(tmp: Path) -> Path:
    p = tmp / "config.yaml"
    p.write_text("project:\n  default_fips: '48257'\nrun:\n  reuse_interim: true\n")
    return p


# --- in-repo invariance (the byte-identical guarantee) ----------------------


def test_in_repo_resolution_unchanged():
    for cwd in (REPO, REPO / "tests"):
        loc = locate(cwd=cwd, env={})
        assert loc.config == REPO / "config.yaml"
        assert loc.root == REPO
        assert loc.source == "found"


# --- walk-up + packaged fallback -------------------------------------------


def test_walk_up_from_cwd_sets_root_to_config_dir(tmp_path):
    _mini_cfg(tmp_path)
    (tmp_path / "sub").mkdir()
    loc = locate(cwd=tmp_path / "sub", env={})
    assert loc.config == tmp_path / "config.yaml" and loc.root == tmp_path
    assert loc.source == "found"


def test_packaged_default_when_nothing_found(tmp_path):
    loc = locate(cwd=tmp_path, env={})
    assert loc.config == default_config_path()
    assert loc.root == tmp_path and loc.source == "packaged"


def test_broken_symlink_default_raises_with_init_hint(tmp_path, monkeypatch):
    # a no-symlink (e.g. Windows) checkout leaves the literal target path in the file
    broken = tmp_path / "default_config.yaml"
    broken.write_text("../../config.yaml\n")
    monkeypatch.setattr("parcels.config.default_config_path", lambda: broken)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(FileNotFoundError, match="parcels init"):
        locate(cwd=empty, env={})


# --- root only relocates the workspace, never steers config discovery --------


def test_root_flag_relocates_workspace_but_config_walk_up_starts_at_cwd(tmp_path):
    _mini_cfg(tmp_path)
    ws = tmp_path / "ws"
    ws.mkdir()
    # cwd has a config (found); --root points elsewhere -> config still the cwd one
    loc = locate(cwd=tmp_path, env={}, root=ws)
    assert loc.config == tmp_path / "config.yaml"   # NOT the packaged default
    assert loc.root == ws.resolve() and loc.source == "found"


def test_root_env_and_flag_precedence(tmp_path):
    _mini_cfg(tmp_path)
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    assert locate(cwd=tmp_path, env={"PARCELS_ROOT": str(a)}).root == a.resolve()
    assert locate(cwd=tmp_path, env={"PARCELS_ROOT": str(a)}, root=b).root == b.resolve()  # flag wins


def test_nonexistent_root_raises_with_init_hint(tmp_path):
    with pytest.raises(NotADirectoryError, match="parcels init"):
        locate(cwd=tmp_path, env={}, root=tmp_path / "missing")


# --- explicit config --------------------------------------------------------


def test_explicit_config_arg_and_env(tmp_path):
    cfg = _mini_cfg(tmp_path)
    loc = locate(cwd=tmp_path, env={}, config=cfg)                       # absolute arg
    assert loc.config == cfg.resolve() and loc.source == "explicit"
    loc2 = locate(cwd=tmp_path, env={"PARCELS_CONFIG": "config.yaml"})   # relative env -> cwd
    assert loc2.config == cfg.resolve() and loc2.source == "explicit"


def test_explicit_config_missing_raises(tmp_path):
    with pytest.raises(FileNotFoundError, match="config file not found"):
        locate(cwd=tmp_path, env={}, config=tmp_path / "nope.yaml")


# --- packaged defaults don't drift from the repo originals -------------------


def test_packaged_defaults_match_repo():
    assert load_config(default_config_path()) == load_config(REPO / "config.yaml")
    with open(default_streamlit_path(), "rb") as a, open(REPO / ".streamlit/config.toml", "rb") as b:
        assert tomllib.load(a) == tomllib.load(b)


def test_version_matches_pyproject():
    with open(REPO / "pyproject.toml", "rb") as fh:
        assert __version__ == tomllib.load(fh)["project"]["version"]


# --- scaffold + streamlit flags --------------------------------------------


def test_scaffold_workspace_keeps_unless_force(tmp_path):
    ws = tmp_path / "ws"
    first = dict(scaffold_workspace(ws))
    assert all(v == "wrote" for v in first.values())
    assert (ws / "config.yaml").is_file() and (ws / ".streamlit/config.toml").is_file()
    (ws / "config.yaml").write_text("edited: true\n")
    assert all(v == "kept" for _, v in scaffold_workspace(ws))         # second call keeps
    assert yaml.safe_load((ws / "config.yaml").read_text()) == {"edited": True}
    scaffold_workspace(ws, force=True)                                  # force restores default
    assert load_config(ws / "config.yaml") == load_config(REPO / "config.yaml")


def test_streamlit_flags_render_settings():
    flags = ui_model.streamlit_flags(default_streamlit_path())
    pairs = list(zip(flags[::2], flags[1::2]))
    assert ("--server.headless", "true") in pairs or ("--browser.gatherUsageStats", "false") in pairs
    assert "--browser.gatherUsageStats" in flags and "false" in flags


def test_default_config_works_when_git_wrote_the_symlink_as_text(tmp_path, monkeypatch):
    # what a default Windows checkout looks like: the link file holds its target's path
    pkg = tmp_path / "src" / "parcels"
    pkg.mkdir(parents=True)
    (tmp_path / "config.yaml").write_text("project: {}\n", encoding="utf-8")
    (pkg / "default_config.yaml").write_text("../../config.yaml", encoding="utf-8")
    monkeypatch.setattr(config, "_PKG_DIR", pkg)
    assert config.default_config_path() == (tmp_path / "config.yaml").resolve()
    assert config._packaged_default_ok()


def test_text_files_are_read_and_written_as_utf8():
    """Windows' default text encoding isn't UTF-8, so every call must name one."""
    bare = [f"{p.name}:{i}" for p in (REPO / "src/parcels").glob("*.py")
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
            if (".read_text(" in line or ".write_text(" in line) and "encoding=" not in line]
    assert bare == []
