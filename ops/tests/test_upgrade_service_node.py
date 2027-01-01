"""upgrade-service-node.sh: move a full node or DHT host, on an unprivileged fake host.

As in test_upgrade_node.py: the script runs from a copy of its directory with the real
check-release.sh and host-naming.sh, and fakes for the install, the host report and
systemctl. Starting a service copies the installed program to its process's /proc entry,
so the script's own comparison decides what runs.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
REV, OLD = "68" * 20, "59" * 20
PREFIX = "tos-testnet-"
PROGRAMS = {
    "dht": "dht-server",
    "fullnode": "validator-engine",
    "wallet-index": "tos-wallet-index",
    "rpc": "tos-rpc",
}
PIDS = {"dht": "11", "fullnode": "12", "wallet-index": "13", "rpc": "14"}
NODE = (
    "validator-engine validator-engine-console lite-client generate-random-id tos-pq-consensus-key"
).split()

FAKE_ID = '#!/bin/sh\necho "${FAKE_UID:-0}"\n'
# FAKE_CRASH_LOOP names a service whose new version is always active, in another process
# each time: it crashes and systemd starts it again.
FAKE_SYSTEMCTL = """#!/usr/bin/env python3
import os, shutil, sys
from pathlib import Path
state, root = Path(os.environ["FAKE_STATE"]), Path(os.environ["TOS_INSTALL_PREFIX"])
programs, pids = eval(os.environ["FAKE_PROGRAMS"]), eval(os.environ["FAKE_PIDS"])
args = [a for a in sys.argv[1:] if a != "--quiet"]
with open(state / "log", "a") as log:
    log.write("systemctl " + " ".join(args) + "\\n")
verb = args[0]
if verb == "show":
    role = args[-1].removesuffix(".service").removeprefix("tos-testnet-")
    # Each start gives another process: the role's number and how often it was started.
    starts = state / ("starts-" + role)
    count = int(starts.read_text()) if starts.exists() else 0
    installed = root / "usr/local/bin" / programs[role]
    new = count and os.environ["FAKE_REV"] in installed.read_text()
    shows = state / ("shows-" + role + str(count))
    shows.write_text(shows.read_text() + "x" if shows.exists() else "x")
    crashes = role == os.environ.get("FAKE_CRASH_LOOP") and new
    # Once, between the first two looks at the started process.
    once = os.environ.get("FAKE_CRASH_ONCE" if new else "FAKE_OLD_CRASHES")
    if role == once and count and not (state / "crashed").exists() and len(shows.read_text()) == 2:
        (state / "crashed").touch()
        crashes = True
    if crashes:
        count += 1
        starts.write_text(str(count))
        proc = root / "proc" / (pids[role] + str(count))
        proc.mkdir()
        shutil.copy(installed, proc / "exe")
    running = (state / ("active-" + args[-1].removesuffix(".service"))).exists()
    print(pids[role] + str(count) if running else 0)
    sys.exit(0)
units = [a.removesuffix(".service") for a in args[1:]]
if verb == "is-active":
    flag = state / ("active-" + units[0])
    found = (flag.read_text() or "active") if flag.exists() else "inactive"
    if "--quiet" not in sys.argv:
        print(found)
    sys.exit(0 if found == "active" else 3)
if verb == "is-enabled":
    sys.exit(0 if (state / ("enabled-" + units[0])).exists() else 1)
if verb == "restart":
    for unit in units:
        (state / ("active-" + unit)).unlink(missing_ok=True)
    verb = "start"
if verb == "stop":
    calls = state / "stops"
    calls.write_text(calls.read_text() + "x" if calls.exists() else "x")
    if str(len(calls.read_text())) == os.environ.get("FAKE_STOP_FAILS"):
        sys.exit(1)
for unit in units:
    flag, role = state / ("active-" + unit), unit.removeprefix("tos-testnet-")
    if verb == "stop":
        flag.unlink(missing_ok=True)
    elif verb == "start" and not flag.exists():
        installed = root / "usr/local/bin" / programs[role]
        new = os.environ["FAKE_REV"] in installed.read_text()
        if role == os.environ.get("FAKE_START_FAILS") and new:
            sys.exit(1)
        starts = state / ("starts-" + role)
        count = int(starts.read_text()) + 1 if starts.exists() else 1
        starts.write_text(str(count))
        proc = root / "proc" / (pids[role] + str(count))
        proc.mkdir()
        stale = role == os.environ.get("FAKE_STALE") and new
        shutil.copy(root / "proc" / (pids[role] + str(count - 1)) / "exe" if stale else installed, proc / "exe")
        flag.write_text("activating" if role == os.environ.get("FAKE_CRASHES") and new else "")
        if role == "fullnode":
            (state / "report").write_text(os.environ["FAKE_REPORT_AFTER"])
            (state / "rises").write_text(os.environ["FAKE_RISES"])
"""
# The started node's head goes up by one per reading, FAKE_RISES times.
FAKE_REPORT = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
state = Path(os.environ["FAKE_STATE"])
assert sys.argv[1:] == [
    "--db", os.environ["TOS_INSTALL_PREFIX"] + "/var/lib/tos/fullnode", "--unit", "", "--min-free-gib", "0"
], sys.argv
text = (state / "report").read_text()
print(text)
late = os.environ.get("FAKE_LATE_CRASH")
if late and (state / "rises").exists():
    (state / ("active-tos-testnet-" + late)).write_text("activating")
rises = int((state / "rises").read_text()) if (state / "rises").exists() else 0
if rises > 0:
    values = json.loads(text)
    values["head_seqno"] += 1
    (state / "report").write_text(json.dumps(values))
    (state / "rises").write_text(str(rises - 1))
"""
FAKE_INSTALL = """#!/bin/bash
echo "install-node $*" >> "$FAKE_STATE/log"
[ "${FAKE_INSTALL_FAILS:-}" != early ] || { echo "install-node: refused" >&2; exit 1; }
for path in "$FAKE_RELEASE"/*; do
  name=$(basename "$path")
  case "$name" in
    SHA256SUMS) ;;
    BUILD-INFO) cp "$path" "$TOS_INSTALL_PREFIX/etc/tos/BUILD-INFO" ;;
    *) cp "$path" "$TOS_INSTALL_PREFIX/usr/local/bin/$name"
       [ "${FAKE_INSTALL_FAILS:-}" != halfway ] || { echo "install-node: refused" >&2; exit 1; } ;;
  esac
done
"""
FAKE_SLEEP = '#!/bin/sh\necho "sleep $1" >> "$FAKE_STATE/log"\n'
FAKE_FLOCK = '#!/bin/sh\nexit "${FAKE_LOCKED:-0}"\n'


def report(head, age=1.5) -> str:
    return json.dumps({"head_seqno": head, "head_age_seconds": age})


class Host:
    def __init__(self, tmp_path: Path, *roles: str):
        self.roles = roles
        self.state, self.bin = tmp_path / "state", tmp_path / "bin"
        self.scripts, self.prefix = tmp_path / "scripts", tmp_path / "root"
        self.work = self.prefix / "var/lib/tos-build"
        self.installed = self.prefix / "usr/local/bin"
        self.etc = self.prefix / "etc/tos"
        self.profile = tmp_path / "network/profile.json"
        self.profile.parent.mkdir()
        self.profile.write_text("{}")
        db = self.prefix / "var/lib/tos/fullnode"
        for directory in (self.state, self.bin, self.scripts, self.work, self.installed, self.etc):
            directory.mkdir(parents=True)
        for name in ("upgrade-service-node.sh", "check-release.sh", "host-naming.sh"):
            shutil.copy(SCRIPTS / name, self.scripts / name)
        for path, text in (
            (self.bin / "id", FAKE_ID),
            (self.bin / "flock", FAKE_FLOCK),
            (self.bin / "sleep", FAKE_SLEEP),
            (self.bin / "systemctl", FAKE_SYSTEMCTL),
            (self.scripts / "check-host-disk.py", FAKE_REPORT),
            (self.scripts / "install-node.sh", FAKE_INSTALL),
        ):
            path.write_text(text)
            path.chmod(0o755)
        if not Path("/usr/bin/sha256sum").exists() and shutil.which("sha256sum"):
            (self.bin / "sha256sum").symlink_to(shutil.which("sha256sum"))
        self.names = ["generate-random-id"] if roles == ("dht",) else list(NODE)
        if "dht" in roles:
            self.names.append("dht-server")
        if "rpc" in roles:
            self.names += ["tos-rpc", "tos-wallet-index"]
        for name in self.names:
            self.program(self.installed / name, OLD)
        (self.etc / "BUILD-INFO").write_text(f"tos_revision {OLD}\n")
        if "fullnode" in roles:
            db.mkdir(parents=True)
            (db / "config.json").write_text('{"old": 1}')
            (self.state / "report").write_text(report(1000))
        for role in roles:
            (self.state / f"active-{PREFIX}{role}").touch()
            (self.state / f"enabled-{PREFIX}{role}").touch()
            proc = self.prefix / "proc" / (PIDS[role] + "0")
            proc.mkdir(parents=True)
            shutil.copy(self.installed / PROGRAMS[role], proc / "exe")
        self.release = self.work / f"release-{REV}"
        self.make_release(self.names)

    @staticmethod
    def program(path: Path, rev: str) -> None:
        path.write_text(f'#!/bin/sh\necho "{path.name} build information: [ Commit: {rev}]"\n')
        path.chmod(0o755)

    def make_release(self, names) -> None:
        shutil.rmtree(self.release, ignore_errors=True)
        self.release.mkdir()
        for name in names:
            self.program(self.release / name, REV)
        (self.release / "SHA256SUMS").write_text(
            "".join(
                f"{hashlib.sha256((self.release / n).read_bytes()).hexdigest()}  {n}\n"
                for n in names
            )
        )
        (self.release / "BUILD-INFO").write_text(f"tos_revision {REV}\n")

    def log(self) -> str:
        path = self.state / "log"
        return path.read_text() if path.exists() else ""

    def verbs(self, verb: str) -> list[str]:
        prefix = f"systemctl {verb} "
        lines = [line.removeprefix(prefix) for line in self.log().splitlines() if prefix in line]
        return [u.removeprefix(PREFIX).removesuffix(".service") for x in lines for u in x.split()]

    def running(self, role: str) -> Path:
        starts = self.state / f"starts-{role}"
        count = starts.read_text() if starts.exists() else "0"
        return self.prefix / "proc" / (PIDS[role] + count) / "exe"

    def all_are(self, rev: str) -> bool:
        files = [self.installed / n for n in self.names]
        files += [self.running(r) for r in self.roles]
        return (
            all(rev in f.read_text() for f in files)
            and rev in (self.etc / "BUILD-INFO").read_text()
        )

    def all_run(self) -> bool:
        flags = [self.state / f"active-{PREFIX}{r}" for r in self.roles]
        return all(f.exists() and f.read_text() == "" for f in flags)

    def untouched(self) -> bool:
        return not self.verbs("stop") and "install-node" not in self.log() and self.all_are(OLD)

    def __call__(self, *args: str, **extra: str) -> subprocess.CompletedProcess:
        env = {
            "PATH": f"{self.bin}:{Path(sys.executable).parent}:/usr/bin:/bin",
            "FAKE_STATE": str(self.state),
            "FAKE_RELEASE": str(self.release),
            "FAKE_PROGRAMS": repr(PROGRAMS),
            "FAKE_PIDS": repr(PIDS),
            "FAKE_REV": REV,
            "FAKE_REPORT_AFTER": report(1005),
            "FAKE_RISES": "99",
            "TOS_INSTALL_PREFIX": str(self.prefix),
            # Every case but the ones of a lagging node ends by what it sees, not by this.
            "TOS_UPGRADE_WAIT": "600",
            "TOS_UPGRADE_POLL": "0",
            **extra,
        }
        return subprocess.run(
            ["bash", str(self.scripts / "upgrade-service-node.sh"), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def swap(self, **extra: str) -> subprocess.CompletedProcess:
        return self("swap", "--rev", REV, **extra)


ALL = ("dht", "fullnode", "wallet-index", "rpc")
KINDS = [("dht",), ("fullnode",), ("dht", "fullnode"), ALL]


@pytest.fixture
def make(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("TOS_INSTALL_PREFIX refuses to run as root")
    return lambda *roles: Host(tmp_path, *roles)


@pytest.mark.parametrize("roles", KINDS, ids="+".join)
def test_a_swap_moves_every_service_of_the_host(make, roles):
    host = make(*roles)
    done = host.swap()
    assert done.returncode == 0, done.stderr
    assert "UPGRADE OK" in done.stdout and host.all_are(REV) and host.all_run()
    assert host.verbs("stop") == list(reversed(roles)) and host.verbs("start") == list(roles)
    role = "rpc" if "rpc" in roles else "fullnode" if "fullnode" in roles else "dht"
    assert f"install-node binaries --role {role} " in host.log()
    kept = host.work / f"config-before-{REV}.json"
    assert kept.exists() == ("fullnode" in roles)


@pytest.mark.parametrize("roles", KINDS, ids="+".join)
def test_check_changes_nothing(make, roles):
    host = make(*roles)
    before = sorted(p for p in host.work.rglob("*"))
    done = host("check", "--rev", REV)
    assert done.returncode == 0 and "CHECK OK" in done.stdout
    assert host.untouched() and before == sorted(p for p in host.work.rglob("*"))


def test_a_second_run_stops_nothing(make):
    host = make("dht", "fullnode")
    assert host.swap().returncode == 0
    (host.state / "log").unlink()
    done = host.swap()
    assert done.returncode == 0 and "nothing is stopped" in done.stdout
    assert "UPGRADE OK" in done.stdout
    assert not host.verbs("stop") and "install-node" not in host.log()


def test_a_second_run_does_not_pass_a_head_that_stands_still(make):
    host = make("dht", "fullnode")
    assert host.swap().returncode == 0
    (host.state / "rises").write_text("0")
    (host.state / "log").unlink()
    done = host.swap(TOS_UPGRADE_WAIT="1")
    assert done.returncode == 1 and "left running" in done.stderr
    assert not host.verbs("stop") and host.all_are(REV)


def test_a_version_that_does_not_follow_the_chain_can_be_left(make):
    host = make("dht", "fullnode")
    (host.state / "report").write_text(report(1000, 900))
    assert "behind" in host.swap().stderr and host.untouched()
    done = host("swap", "--rev", REV, "--node-is-behind")
    assert done.returncode == 0 and host.all_are(REV)


def test_an_unreadable_head_is_no_bar_to_leaving_a_version(make):
    host = make("fullnode")
    (host.state / "report").write_text("no json")
    done = host("swap", "--rev", REV, "--node-is-behind")
    assert done.returncode == 0 and host.all_are(REV)


def test_the_programs_that_ran_are_put_back_not_the_installed_ones(make):
    host = make("dht")
    shutil.copy(host.release / "dht-server", host.installed / "dht-server")
    done = host.swap(FAKE_START_FAILS="dht")
    assert done.returncode == 1 and "the previous version runs again" in done.stdout
    assert host.all_are(OLD) and host.all_run()


def test_a_profile_of_another_network_is_refused_before_the_stop(make):
    host = make("dht")
    host.profile.write_text('{"kind": "mainnet"}')
    done = host("check", "--rev", REV)
    assert done.returncode == 1 and "describes a mainnet network" in done.stderr
    assert host.untouched()


def test_a_release_with_a_program_that_is_new_here_is_refused(make):
    host = make("dht")
    host.make_release([*NODE, "dht-server"])
    done = host.swap()
    assert done.returncode == 1 and "not installed here" in done.stderr and host.untouched()


def test_an_installed_version_that_does_not_run_yet_is_started(make):
    host = make("dht", "fullnode")
    for name in host.names:
        shutil.copy(host.release / name, host.installed / name)
    done = host.swap()
    assert done.returncode == 0, done.stderr
    assert "nothing is stopped" not in done.stdout and host.all_are(REV)


@pytest.mark.parametrize("unit", ["validator", "elections"])
@pytest.mark.parametrize("flag", ["active", "enabled"])
def test_a_validator_host_is_refused(make, unit, flag):
    host = make("fullnode")
    (host.state / f"{flag}-{PREFIX}{unit}").touch()
    done = host.swap()
    assert done.returncode == 1 and "upgrade-node.sh" in done.stderr and host.untouched()


def test_a_service_that_is_down_is_settled_first(make):
    host = make("dht", "fullnode")
    (host.state / f"active-{PREFIX}dht").unlink()
    done = host.swap()
    assert done.returncode == 1 and "not running" in done.stderr and host.untouched()


def test_a_service_in_a_restart_loop_is_settled_first(make):
    host = make("dht", "fullnode")
    (host.state / f"enabled-{PREFIX}dht").unlink()
    (host.state / f"active-{PREFIX}dht").write_text("activating")
    done = host.swap()
    assert done.returncode == 1 and "not running" in done.stderr and host.untouched()


def test_a_host_without_services_is_refused(make):
    host = make("dht")
    (host.state / f"active-{PREFIX}dht").unlink()
    (host.state / f"enabled-{PREFIX}dht").unlink()
    done = host.swap()
    assert done.returncode == 1 and "no full node or DHT service" in done.stderr


@pytest.mark.parametrize("fault", ["missing", "digest", "commit", "dht", "version"])
def test_an_unusable_release_is_refused(make, fault):
    host = make("dht", "fullnode")
    if fault == "missing":
        shutil.rmtree(host.release)
    elif fault == "digest":
        (host.release / "dht-server").write_text("other")
    elif fault == "commit":
        (host.release / "BUILD-INFO").write_text(f"tos_revision {OLD}\n")
    elif fault == "dht":
        host.make_release(NODE)
    else:
        host.program(host.release / "validator-engine", OLD)
        lines = (host.release / "SHA256SUMS").read_text().splitlines()
        digest = hashlib.sha256((host.release / "validator-engine").read_bytes()).hexdigest()
        lines = [
            f"{digest}  validator-engine" if "validator-engine" == x.split()[1] else x
            for x in lines
        ]
        (host.release / "SHA256SUMS").write_text("\n".join(lines) + "\n")
    done = host.swap()
    assert done.returncode == 1 and "no usable release" in done.stderr and host.untouched()


def test_an_installed_program_that_would_stay_behind_is_refused(make):
    host = make("fullnode")
    host.program(host.installed / "dht-server", OLD)
    done = host.swap()
    assert done.returncode == 1 and "the release has none" in done.stderr and host.untouched()


@pytest.mark.parametrize("head", [report(1000, 121), report(None, None), "no json"])
def test_an_unhealthy_full_node_is_refused(make, head):
    host = make("fullnode")
    (host.state / "report").write_text(head)
    done = host.swap()
    assert done.returncode == 1 and "Nothing was stopped" in done.stderr and host.untouched()


def test_an_unreadable_running_program_is_refused(make):
    host = make("dht")
    host.running("dht").unlink()
    done = host.swap()
    assert done.returncode == 1 and "cannot be read" in done.stderr
    assert not host.verbs("stop") and "install-node" not in host.log()


def test_two_swaps_do_not_run_together(make):
    host = make("dht")
    done = host.swap(FAKE_LOCKED="1")
    assert done.returncode == 1 and "another swap" in done.stderr and host.untouched()


FAILURES = [
    {"FAKE_STOP_FAILS": "1"},
    {"FAKE_START_FAILS": "fullnode", "FAKE_STOP_FAILS": "2"},
    {"FAKE_INSTALL_FAILS": "early"},
    {"FAKE_INSTALL_FAILS": "halfway"},
    {"FAKE_START_FAILS": "dht"},
    {"FAKE_START_FAILS": "fullnode"},
    {"FAKE_CRASHES": "fullnode"},
    {"FAKE_STALE": "fullnode"},
    {"FAKE_LATE_CRASH": "fullnode"},
    {"FAKE_LATE_CRASH": "dht"},
    {"FAKE_CRASH_LOOP": "dht"},
    {"FAKE_CRASH_LOOP": "fullnode"},
    {"FAKE_CRASH_ONCE": "dht"},
]


@pytest.mark.parametrize(
    "fault", FAILURES, ids=lambda f: "-".join(f"{k}-{v}" for k, v in f.items())
)
def test_a_failed_swap_puts_the_previous_version_back(make, fault):
    host = make("dht", "fullnode")
    done = host.swap(**fault)
    assert done.returncode == 1 and "the previous version runs again" in done.stdout
    assert host.all_are(OLD) and host.all_run()


def test_a_crash_loop_on_a_dht_host_is_no_success(make):
    host = make("dht")
    done = host.swap(FAKE_CRASH_LOOP="dht")
    assert done.returncode == 1 and "the previous version runs again" in done.stdout
    assert host.all_are(OLD) and host.all_run()


def test_a_previous_version_that_does_not_stay_up_is_reported(make):
    host = make("dht", "fullnode")
    done = host.swap(FAKE_START_FAILS="fullnode", FAKE_OLD_CRASHES="dht")
    assert done.returncode == 1 and "DOES NOT STAY UP" in done.stdout
    assert "the previous version runs again" not in done.stdout


def test_a_head_without_an_age_still_counts_as_the_one_before(make):
    host = make("fullnode")
    (host.state / "report").write_text(report(1000, None))
    done = host(
        "swap", "--rev", REV, "--node-is-behind",
        FAKE_REPORT_AFTER=report(900), FAKE_RISES="3", TOS_UPGRADE_WAIT="1",
    )  # fmt: skip
    assert done.returncode == 1 and "before: 1000" in done.stderr


@pytest.mark.parametrize(
    "after",
    [(report(1000), "0"), (report(1005), "0"), (report(900), "3"), (report(1005, 500), "9")],
)
def test_a_node_that_is_not_level_is_left_running_and_reported(make, after):
    host = make("dht", "fullnode")
    done = host.swap(FAKE_REPORT_AFTER=after[0], FAKE_RISES=after[1], TOS_UPGRADE_WAIT="1")
    assert done.returncode == 1 and "left running" in done.stderr
    assert host.all_are(REV) and host.all_run() and "UPGRADE OK" not in done.stdout


@pytest.mark.parametrize(
    "args",
    [
        (),
        ("swap",),
        ("build", "--rev", REV),
        ("swap", "--rev", "main"),
        ("swap", "--rev"),
        ("swap", "--x"),
    ],
)
def test_bad_arguments_are_refused(make, args):
    host = make("dht")
    assert host(*args).returncode == 1 and host.untouched()


def test_it_runs_as_root_only(make):
    host = make("dht")
    done = host.swap(FAKE_UID="1000")
    assert done.returncode == 1 and "run as root" in done.stderr and host.untouched()
