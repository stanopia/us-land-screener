"""Offline tests for the generated auto-refresh schedule (P4-M3).

The generators are pure text; tests assert the wrapper is freshness-gated, the
launchd/cron artifacts encode the cadence, and nothing leaks the host home dir or
a wall-clock date (determinism). `run_schedule` writes into a tmp out dir; nothing
is ever installed.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from parcels import schedule


def _cfg():
    return {"schedule": {"cadence": "weekly", "weekday": 1, "hour": 3, "minute": 0,
                         "out_dir": "out/{fips}/schedule", "label": "com.parcels.refresh.{fips}"}}


def test_wrapper_is_freshness_gated_and_leak_free():
    root = Path("/srv/land")   # outside any home folder; Windows keeps its temp folder inside one
    text = schedule.wrapper_script("48467", root, root / "out/48467/schedule/refresh.log")
    assert "freshness --county 48467" in text
    assert "run --county 48467 --refetch" in text
    assert "--refetch --allow-rebaseline" not in text   # never auto-opts-in on the run line
    assert f'cd "{root}"' in text
    assert "exit $code" in text                       # propagates the run's exit code
    assert str(Path.home()) not in text               # no host home leak ($HOME is fine)


def test_launchd_plist_weekly_vs_daily(tmp_path):
    wp = tmp_path / "refresh.sh"
    log = tmp_path / "refresh.log"
    weekly = schedule.launchd_plist("L", wp, "weekly", 1, 3, 0, log)
    assert "<key>Weekday</key>" in weekly and "<integer>1</integer>" in weekly
    assert "<key>Hour</key>" in weekly and str(wp) in weekly
    daily = schedule.launchd_plist("L", wp, "daily", 1, 3, 0, log)
    assert "<key>Weekday</key>" not in daily
    # deterministic: no clock/host leakage
    assert schedule.launchd_plist("L", wp, "weekly", 1, 3, 0, log) == weekly


def test_cron_line_weekday_mapping(tmp_path):
    wp = tmp_path / "refresh.sh"
    assert schedule.cron_line(wp, "weekly", 1, 3, 0) == f"0 3 * * 1 /bin/sh {wp}"
    assert schedule.cron_line(wp, "weekly", 7, 3, 0).endswith("* * 0 /bin/sh " + str(wp))  # 7%7=Sun
    assert schedule.cron_line(wp, "daily", 1, 3, 30) == f"30 3 * * * /bin/sh {wp}"


def test_bad_cadence_raises(tmp_path):
    with pytest.raises(ValueError, match="cadence"):
        schedule.launchd_plist("L", tmp_path / "w.sh", "hourly", 1, 3, 0, tmp_path / "l")
    with pytest.raises(ValueError, match="cadence"):
        schedule.cron_line(tmp_path / "w.sh", "hourly", 1, 3, 0)


def test_run_schedule_writes_artifacts_installs_nothing(tmp_path):
    r = schedule.run_schedule(_cfg(), tmp_path, "48467")
    assert r["wrapper"].exists() and r["plist"].exists() and r["readme"].exists()
    assert r["out_dir"] == (tmp_path / "out/48467/schedule").resolve() or \
        r["out_dir"] == tmp_path / "out/48467/schedule"
    if sys.platform != "win32":                       # Windows has no executable bit
        assert r["wrapper"].stat().st_mode & 0o111
    assert r["plist"].name == "com.parcels.refresh.48467.plist"
    assert r["cron"].endswith(str(r["wrapper"]))
    # INSTALL.md tells the user how, but nothing under ~/Library was touched here
    assert "launchctl load" in r["readme"].read_text()


def test_run_schedule_cadence_override(tmp_path):
    r = schedule.run_schedule(_cfg(), tmp_path, "48467", cadence="daily")
    assert r["cadence"] == "daily"
    assert "<key>Weekday</key>" not in r["plist"].read_text()


def test_cli_schedule_bad_cadence_exits_2(monkeypatch, tmp_path):
    from typer.testing import CliRunner

    from parcels import cli
    monkeypatch.setattr(cli, "_load", lambda county=None: (_cfg(), tmp_path, "48467"))
    r = CliRunner().invoke(cli.app, ["schedule", "--cadence", "hourly"])
    assert r.exit_code == 2


def test_cli_schedule_on_windows_points_to_task_scheduler(monkeypatch, tmp_path):
    from typer.testing import CliRunner

    from parcels import cli
    monkeypatch.setattr(cli, "_load", lambda county=None: (_cfg(), tmp_path, "48467"))
    monkeypatch.setattr(cli.sys, "platform", "win32")
    r = CliRunner().invoke(cli.app, ["schedule"])
    assert r.exit_code == 2
    assert "Task Scheduler" in r.output and "run --county 48467 --refetch" in r.output
    assert not (tmp_path / "out").exists()            # no unusable script left behind
