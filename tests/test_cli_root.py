"""CLI-level tests for the packaging plumbing: global --root/--config, the
packaged-config fallback + stderr notice, `parcels init`, --version, and how the
schedule wrapper invokes the CLI. No network; no real install (run_pipeline faked).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parcels import __version__, cli, schedule

runner = CliRunner()


def _mini_cfg(tmp: Path) -> Path:
    p = tmp / "config.yaml"
    p.write_text("project:\n  default_fips: '48257'\nrun:\n  reuse_interim: true\n  baseline_fips: '48257'\n")
    return p


def _spy(monkeypatch) -> dict:
    cap: dict = {}

    def fake(cfg, root, fips, **kwargs):
        cap.update(cfg=cfg, root=root, fips=fips)

    monkeypatch.setattr(cli.pipeline, "run_pipeline", fake)
    return cap


def test_packaged_fallback_notice_and_workspace(monkeypatch, tmp_path):
    cap = _spy(monkeypatch)
    monkeypatch.chdir(tmp_path)                                  # empty dir, no config up-tree
    r = runner.invoke(cli.app, ["run", "--county", "48257"])
    assert r.exit_code == 0, r.output
    assert cap["root"] == tmp_path.resolve()
    assert cap["cfg"]["project"]["county_fips"] == "48257"      # packaged default loaded
    assert "packaged default" in r.output


def test_in_repo_workspace_prints_no_notice(monkeypatch, tmp_path):
    cap = _spy(monkeypatch)
    _mini_cfg(tmp_path)
    monkeypatch.chdir(tmp_path)
    r = runner.invoke(cli.app, ["run", "--county", "48257"])
    assert r.exit_code == 0 and "packaged default" not in r.output
    assert cap["root"] == tmp_path.resolve()


def test_root_flag_and_env_relocate_workspace(monkeypatch, tmp_path):
    cap = _spy(monkeypatch)
    _mini_cfg(tmp_path)
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.chdir(tmp_path)
    r = runner.invoke(cli.app, ["--root", str(ws), "run", "--county", "48257"])
    assert r.exit_code == 0 and cap["root"] == ws.resolve()
    r = runner.invoke(cli.app, ["run", "--county", "48257"], env={"PARCELS_ROOT": str(ws)})
    assert r.exit_code == 0 and cap["root"] == ws.resolve()


def test_bad_config_and_root_exit_2(monkeypatch, tmp_path):
    _spy(monkeypatch)
    monkeypatch.chdir(tmp_path)
    r = runner.invoke(cli.app, ["--config", str(tmp_path / "nope.yaml"), "run", "--county", "48257"])
    assert r.exit_code == 2 and "config file not found" in r.output
    r = runner.invoke(cli.app, ["--root", str(tmp_path / "missing"), "run", "--county", "48257"])
    assert r.exit_code == 2 and "parcels init" in r.output


def test_version(monkeypatch):
    r = runner.invoke(cli.app, ["--version"])
    assert r.exit_code == 0 and r.output.strip() == f"parcels {__version__}"


def test_init_scaffolds_then_keeps(monkeypatch, tmp_path):
    cap = _spy(monkeypatch)
    ws = tmp_path / "ws"
    r = runner.invoke(cli.app, ["init", str(ws)])
    assert r.exit_code == 0 and "wrote" in r.output
    assert (ws / "config.yaml").is_file() and (ws / ".streamlit/config.toml").is_file()
    r = runner.invoke(cli.app, ["init", str(ws)])
    assert "kept" in r.output
    # a run from the scaffolded workspace uses it and prints no packaged notice
    monkeypatch.chdir(ws)
    r = runner.invoke(cli.app, ["run", "--county", "48257"])
    assert r.exit_code == 0 and "packaged default" not in r.output and cap["root"] == ws.resolve()


def test_parcels_command_picks_uv_vs_module(tmp_path):
    with_lock = tmp_path / "withlock"
    with_lock.mkdir()
    (with_lock / "uv.lock").write_text("")
    assert cli.parcels_command(with_lock) == "uv run parcels"
    no_lock = tmp_path / "nolock"
    no_lock.mkdir()
    assert cli.parcels_command(no_lock, python="/opt/py thon") == "'/opt/py thon' -m parcels.cli"


def test_schedule_wrapper_uses_injected_cmd(tmp_path):
    from parcels.config import load_config
    cfg = load_config(_mini_cfg_full(tmp_path))
    r = schedule.run_schedule(cfg, tmp_path, "48467", cmd="XCMD")
    assert "XCMD freshness --county 48467" in r["wrapper"].read_text()


def _mini_cfg_full(tmp: Path) -> Path:
    p = tmp / "config.yaml"
    p.write_text(
        "schedule:\n  cadence: weekly\n  weekday: 1\n  hour: 3\n  minute: 0\n"
        "  out_dir: out/{fips}/schedule\n  label: com.parcels.refresh.{fips}\n"
    )
    return p


@pytest.mark.integration
def test_module_entrypoint_version():
    # the installed-tool schedule wrapper relies on `python -m parcels.cli`
    out = subprocess.run([sys.executable, "-m", "parcels.cli", "--version"],
                         capture_output=True, text=True)
    if out.returncode != 0 and "No module named" in out.stderr:
        pytest.skip(f"parcels not importable under {sys.executable}")   # env, not a code fault
    assert out.stdout.strip() == f"parcels {__version__}"
