"""Offline tests for `parcels ui`: the launch command line is built correctly and
the command shells out to streamlit with the right cwd/env — without ever spawning
a process or opening a socket (subprocess.call is faked)."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

import parcels.cli as cli

runner = CliRunner()


def test_launch_command_shape():
    cmd = cli.launch_command(8765, False, python="py")
    assert cmd == [
        "py", "-m", "streamlit", "run",
        str(Path(cli.__file__).with_name("ui_app.py")),
        "--server.address", "localhost", "--server.port", "8765", "--server.headless", "false",
    ]


def _write_cfg(tmp_path, port=8501):
    (tmp_path / "config.yaml").write_text(
        f'project:\n  default_fips: "48257"\nui:\n  port: {port}\n'
    )


def test_ui_shells_out_to_streamlit(tmp_path, monkeypatch):
    _write_cfg(tmp_path)
    monkeypatch.chdir(tmp_path)
    calls = {}
    monkeypatch.setattr(cli.subprocess, "call",
                        lambda cmd, cwd=None, env=None: calls.update(cmd=cmd, cwd=cwd, env=env) or 0)
    res = runner.invoke(cli.app, ["ui"])
    assert res.exit_code == 0, res.output
    assert Path(calls["cwd"]).resolve() == tmp_path.resolve()
    assert calls["env"][cli.ui_model.ROOT_ENV] == str(tmp_path.resolve())
    assert calls["env"][cli.CONFIG_ENV] == str((tmp_path / "config.yaml").resolve())
    assert "--server.port" in calls["cmd"] and "8501" in calls["cmd"]
    assert calls["cmd"][:4] == [cli.sys.executable, "-m", "streamlit", "run"]
    # no .streamlit/config.toml in this workspace -> telemetry/email flags appended
    assert "--browser.gatherUsageStats" in calls["cmd"]


def test_ui_omits_flags_when_workspace_has_streamlit_config(tmp_path, monkeypatch):
    _write_cfg(tmp_path)
    (tmp_path / ".streamlit").mkdir()
    (tmp_path / ".streamlit/config.toml").write_text("[browser]\ngatherUsageStats = false\n")
    monkeypatch.chdir(tmp_path)
    calls = {}
    monkeypatch.setattr(cli.subprocess, "call",
                        lambda cmd, cwd=None, env=None: calls.update(cmd=cmd) or 0)
    res = runner.invoke(cli.app, ["ui"])
    assert res.exit_code == 0, res.output
    # in-repo parity: the workspace file governs, so the command has no appended flags
    assert calls["cmd"] == cli.launch_command(8501, False)


def test_ui_honors_port_option(tmp_path, monkeypatch):
    _write_cfg(tmp_path)
    monkeypatch.chdir(tmp_path)
    calls = {}
    monkeypatch.setattr(cli.subprocess, "call",
                        lambda cmd, cwd=None, env=None: calls.update(cmd=cmd) or 0)
    res = runner.invoke(cli.app, ["ui", "--port", "9000"])
    assert res.exit_code == 0, res.output
    assert "9000" in calls["cmd"] and "8501" not in calls["cmd"]


def test_ui_errors_when_streamlit_missing(tmp_path, monkeypatch):
    _write_cfg(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli.importlib.util, "find_spec", lambda name: None)
    # subprocess.call must never be reached
    monkeypatch.setattr(cli.subprocess, "call",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("spawned")))
    res = runner.invoke(cli.app, ["ui"])
    assert res.exit_code == 2
