#!/usr/bin/env python3
"""Install only coordinator USER units. Never changes node services or root units.

  python3 testnet/scripts/install-coordinator-monitor.py --config FILE [--start]
  python3 testnet/scripts/install-coordinator-monitor.py --config FILE \
      --election-watch WATCH.json [--replace] [--start]

Without --start, writes/verifies templates but does not call systemctl. Configure
private paths and SSH aliases first; the pinned tool Python validates the config.
Existing units are changed only with --replace; no files are removed.

With --election-watch the monitor's minute run first polls the election watch,
and a second minute timer runs its watcher. Without it the units are exactly
what they were, and no election watch unit is written.
"""

import argparse
import importlib.util
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location(
    "coordinator_monitor_install", HERE / "coordinator-monitor.py"
)
monitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)
TEMPLATES = HERE.parent / "systemd" / "user"


def quote(value):
    if any(c in str(value) for c in ("\n", "\r", "\0")):
        raise ValueError("unit argument contains a control character")
    return (
        '"'
        + str(value).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$")
        + '"'
    )


def render(c, config, watch=None):
    values = {
        "PYTHON": quote(c["python"]),
        "SCRIPT": quote(HERE / "coordinator-monitor.py"),
        "CONFIG": quote(config),
        # The poll runs first in the minute, so a slow check cannot make it
        # late; "-" keeps its failure from stopping the monitor's own checks.
        # A slot it fails to record is marked missing by the watcher.
        "WATCH_POLL": "",
    }
    names = [
        "tos-coordinator-monitor.service",
        "tos-coordinator-scheduler.service",
        "tos-coordinator-sample@.service",
        "tos-coordinator-failed@.service",
    ]
    if watch is not None:
        values["WATCH_SCRIPT"] = quote(HERE / "election_watch_run.py")
        values["WATCH"] = quote(watch)
        values["WATCH_POLL"] = (
            f"ExecStart=-{values['PYTHON']} {values['WATCH_SCRIPT']} "
            f"--config {values['CONFIG']} --watch {values['WATCH']} poll\n"
        )
        names.append("tos-coordinator-election-watch.service")
    units = {}
    for name in names:
        text = (TEMPLATES / (name + ".in")).read_text()
        for key, value in values.items():
            text = text.replace("@" + key + "@", value)
        units[name] = text
    units["tos-coordinator-monitor.timer"] = (
        TEMPLATES / "tos-coordinator-monitor.timer"
    ).read_text()
    units["tos-coordinator-scheduler.timer"] = (
        TEMPLATES / "tos-coordinator-scheduler.timer"
    ).read_text()
    if watch is not None:
        units["tos-coordinator-election-watch.timer"] = (
            TEMPLATES / "tos-coordinator-election-watch.timer"
        ).read_text()
    for i, node in enumerate(c["team_nodes"], 1):
        text = (TEMPLATES / "tos-coordinator-tunnel.service.in").read_text()
        for key, value in {
            "NUMBER": str(i),
            "PORT": str(node["local_port"]),
            "ALIAS": node["ssh_alias"],
        }.items():
            text = text.replace("@" + key + "@", value)
        units[f"tos-coordinator-tunnel-{i}.service"] = text
    return units


def main(argv=None):
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--config", type=Path, required=True)
    p.add_argument("--election-watch", type=Path, help="the election watch's configuration")
    p.add_argument("--replace", action="store_true")
    p.add_argument("--start", action="store_true")
    args = p.parse_args(argv)
    try:
        if os.geteuid() == 0:
            raise ValueError("run as the coordinator user, never root")
        config = args.config.resolve()
        info = config.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("configuration must belong to this user and have mode 0600")
        c = monitor.config(config)
        for key in ("python", "fift", "genesis_config", "profile"):
            if not Path(c[key]).is_file():
                raise ValueError(f"configure the existing {key} file first")
        for key in ("token_file", "chat_file"):
            info = Path(c["alert"][key]).stat()
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError("alert credential must belong to this user and be private")
        # No credential is read or copied. The existing relay alone consumes it.
        watch = None
        if args.election_watch is not None:
            watch = args.election_watch.resolve()
            info = watch.stat()
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError("the watch configuration must belong to this user, mode 0600")
            sys.path.insert(0, str(HERE))
            import election_watch_run

            election_watch_run.watch_config(watch)
        units = render(c, config, watch)
        directory = (
            Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd" / "user"
        )
        for name, text in units.items():
            path = directory / name
            if path.exists() and path.read_text() != text and not args.replace:
                raise ValueError("unit differs; inspect it and use --replace explicitly")
        with tempfile.TemporaryDirectory(prefix="coordinator-unit-check-") as temporary:
            files = []
            for name, text in units.items():
                path = Path(temporary) / name
                path.write_text(text)
                files.append(str(path))
            subprocess.run(["systemd-analyze", "--user", "verify", *files], check=True)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        for name, text in units.items():
            monitor.atomic(directory / name, text)
        print("Installed coordinator user units; run the offline and live dry runs before Dec 6.")
        if args.start:
            lingering = subprocess.run(
                ["loginctl", "show-user", str(os.getuid()), "--property=Linger", "--value"],
                capture_output=True,
                text=True,
                check=True,
            )
            if lingering.stdout.strip() != "yes":
                raise ValueError("user lingering must already be enabled for unattended timers")
            for command in (
                ["systemctl", "--user", "daemon-reload"],
                [
                    "systemctl",
                    "--user",
                    "enable",
                    "--now",
                    "tos-coordinator-tunnel-1.service",
                    "tos-coordinator-tunnel-2.service",
                    "tos-coordinator-monitor.timer",
                    "tos-coordinator-scheduler.timer",
                    *(["tos-coordinator-election-watch.timer"] if watch is not None else []),
                ],
            ):
                subprocess.run(command, check=True)
        return 0
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(
            f"installation refused ({type(exc).__name__}); no system units touched", file=sys.stderr
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
