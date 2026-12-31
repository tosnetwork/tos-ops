"""The election watch's units and installation, and one build from the
coordinator monitor's real configuration code."""

# The `cfg` fixture is imported, so every test that takes it redefines the name.
# ruff: noqa: F811

import json
import os
import subprocess
from pathlib import Path

import election_watch as watch
import election_watch_run as run
import pytest
from test_coordinator_monitor import cfg, install, m  # noqa: F401  (cfg is a fixture)

ROOT = Path(run.__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def keep_the_environment(monkeypatch):
    """A real build sets TOS_ROOT for the tools it loads. Left set, every later
    test in the run would look for the node sources in a temporary directory."""
    monkeypatch.setenv("TOS_ROOT", os.environ.get("TOS_ROOT", ""))


EXAMPLE = ROOT / "testnet/network/election-watch.example.json"


def watch_file(tmp_path, **changes):
    w = {
        "version": 1,
        "state_dir": str(tmp_path / "watch-state"),
        "elector": "-1:" + "3" * 64,
        "roster": {"repo": str(tmp_path / "memo"), "commit": "a" * 40, "path": "roster.json"},
        "receipts": str(tmp_path / "receipts"),
        "send": False,
        "alive_hour_utc": 0,
        **changes,
    }
    path = tmp_path / "watch.json"
    path.write_text(json.dumps(w))
    path.chmod(0o600)
    return path


def test_without_the_watch_the_units_are_what_they_were(cfg, tmp_path):
    units = install.render(cfg, tmp_path / "config.json")
    assert sorted(units) == [
        "tos-coordinator-failed@.service",
        "tos-coordinator-monitor.service",
        "tos-coordinator-monitor.timer",
        "tos-coordinator-sample@.service",
        "tos-coordinator-scheduler.service",
        "tos-coordinator-scheduler.timer",
        "tos-coordinator-tunnel-1.service",
        "tos-coordinator-tunnel-2.service",
    ]
    service = units["tos-coordinator-monitor.service"]
    assert service.count("ExecStart=") == 1 and "@" not in service.replace("failed@%n", "")
    template = (ROOT / "testnet/systemd/user/tos-coordinator-monitor.service.in").read_text()
    python, script, config = (
        install.quote(cfg["python"]),
        install.quote(ROOT / "testnet/scripts/coordinator-monitor.py"),
        install.quote(tmp_path / "config.json"),
    )
    # Byte for byte the unit an installation without the watch already has.
    assert service == template.replace("@WATCH_POLL@", "").replace("@PYTHON@", python).replace(
        "@SCRIPT@", script
    ).replace("@CONFIG@", config)
    assert f"\nExecStart={python} {script} --config {config} tick\n" in service


def test_with_the_watch_the_poll_runs_first_and_cannot_stop_the_monitor(cfg, tmp_path):
    units = install.render(cfg, tmp_path / "config.json", tmp_path / "watch.json")
    lines = [
        line
        for line in units["tos-coordinator-monitor.service"].splitlines()
        if "ExecStart" in line
    ]
    runner = install.quote(ROOT / "testnet/scripts/election_watch_run.py")
    config, w = install.quote(tmp_path / "config.json"), install.quote(tmp_path / "watch.json")
    python = install.quote(cfg["python"])
    assert lines[0] == f"ExecStart=-{python} {runner} --config {config} --watch {w} poll"
    assert (
        lines[1].startswith("ExecStart=" + python)
        and lines[1].endswith(" tick")
        and len(lines) == 2
    )
    service = units["tos-coordinator-election-watch.service"]
    assert f"ExecStart={python} {runner} --config {config} --watch {w} watch\n" in service
    assert "OnFailure=tos-coordinator-failed@%n.service" in service
    assert "ExecStart=-" not in service, "a failing watcher must be reported"
    timer = units["tos-coordinator-election-watch.timer"]
    assert (
        "OnCalendar=*-*-* *:*:00 UTC" in timer
        and "Unit=tos-coordinator-election-watch.service" in timer
    )
    assert not [name for name, text in units.items() if "@WATCH" in text or "@PYTHON@" in text]


def test_the_units_with_the_watch_are_valid_user_units(cfg, tmp_path):
    units = install.render(cfg, tmp_path / "config.json", tmp_path / "watch with space.json")
    paths = []
    for name, text in units.items():
        path = tmp_path / name
        path.write_text(text)
        paths.append(str(path))
    result = subprocess.run(
        ["systemd-analyze", "--user", "verify", *paths], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr


def prepare(config, tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    m.atomic(path, config)
    for key in ("fift", "profile", "genesis_config"):
        Path(config[key]).touch()
    for key in ("token_file", "chat_file"):
        Path(config["alert"][key]).touch(mode=0o600)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    calls = []

    def fake_run(argv, **kw):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="yes\n", stderr="")

    monkeypatch.setattr(install.subprocess, "run", fake_run)
    return path, calls


def test_the_installer_writes_and_starts_the_watch_only_when_asked(cfg, tmp_path, monkeypatch):
    path, calls = prepare(cfg, tmp_path, monkeypatch)
    units = tmp_path / "xdg/systemd/user"
    assert install.main(["--config", str(path), "--start"]) == 0
    assert not (units / "tos-coordinator-election-watch.service").exists()
    assert not any("tos-coordinator-election-watch.timer" in argv for argv in calls)
    before = (units / "tos-coordinator-monitor.service").read_text()

    w = watch_file(tmp_path)
    calls.clear()
    # The monitor's unit changes, so the operator has to say so.
    assert install.main(["--config", str(path), "--election-watch", str(w)]) == 1
    assert (units / "tos-coordinator-monitor.service").read_text() == before
    assert not (units / "tos-coordinator-election-watch.service").exists()
    assert install.main(["--config", str(path), "--election-watch", str(w), "--replace"]) == 0
    assert " poll\n" in (units / "tos-coordinator-monitor.service").read_text()
    assert (units / "tos-coordinator-election-watch.timer").is_file()
    assert not any(argv[0] == "systemctl" for argv in calls), "nothing is started without --start"
    assert install.main(["--config", str(path), "--election-watch", str(w), "--start"]) == 0
    enable = next(argv for argv in calls if "enable" in argv)
    assert "tos-coordinator-election-watch.timer" in enable and "--user" in enable


@pytest.mark.parametrize("problem", ["mode", "content", "absent"])
def test_the_installer_refuses_a_watch_configuration_it_cannot_trust(
    cfg, tmp_path, monkeypatch, problem
):
    path, calls = prepare(cfg, tmp_path, monkeypatch)
    w = watch_file(tmp_path, **({"send": "yes"} if problem == "content" else {}))
    if problem == "mode":
        w.chmod(0o644)
    if problem == "absent":
        w.unlink()
    assert install.main(["--config", str(path), "--election-watch", str(w), "--replace"]) == 1
    assert not (tmp_path / "xdg/systemd/user").exists()


def test_the_example_configuration_has_the_right_shape_and_no_real_value(tmp_path):
    example = json.loads(EXAMPLE.read_text())
    assert example["send"] is False, "an installation starts by recording only"
    filled = json.dumps(example).replace(
        "<ABSOLUTE_PRIVATE_DIRECTORY_FOR_THIS_NETWORK>", "/private/net"
    )
    filled = filled.replace("<ABSOLUTE_PATH_OF_THE_REPOSITORY_HOLDING_THE_ROSTER>", "/srv/roster")
    filled = filled.replace("<FULL_40_DIGIT_COMMIT_ID>", "a" * 40)
    filled = filled.replace(
        "<PATH_OF_THE_ROSTER_FILE_INSIDE_THE_REPOSITORY>", "rosters/network.json"
    )
    path = tmp_path / "watch.json"
    path.write_text(filled)
    assert run.watch_config(path)["state_dir"] == "/private/net/election-watch"
    with pytest.raises(watch.WatchError):
        run.watch_config(EXAMPLE)


def test_build_from_the_monitors_real_configuration(cfg, tmp_path, monkeypatch):
    """The real monitor module: its configuration check, identity binding,
    source addresses, pacing locks and relay command."""
    path = tmp_path / "config.json"
    m.atomic(path, cfg)
    setup = run.build(path, watch_file(tmp_path))
    identity = json.loads((Path(cfg["state_dir"]) / "identity.json").read_text())["zero_state"]
    assert setup.config.urls == ("http://localhost:18881", "http://localhost:18882")
    assert setup.config.zero_state == (-1, str(-(2**63)), 0, identity[3], identity[4])
    assert setup.sending_lock == Path(cfg["state_dir"]) / "notify.lock"
    assert os.environ["TOS_ROOT"] == cfg["tos_root"]
    bound = json.loads((setup.directory / "identity.json").read_text())
    assert bound["zero_state"] == [-1, str(-(2**63)), 0, identity[3], identity[4]]
    assert run.status(setup) == {
        "send": False,
        "high_water": -1,
        "newest_slots": [],
        "open_alerts": [],
        "acknowledged": [],
        "waiting": [],
    }
    # Another genesis under the same monitor configuration path: the monitor refuses first.
    genesis = Path(cfg["ceremony"]) / "genesis.json"
    changed = json.loads(genesis.read_text())
    changed["zero_state"]["root_hash"] = "33" * 32
    genesis.write_text(json.dumps(changed))
    with pytest.raises(ValueError):
        run.build(path, watch_file(tmp_path))
