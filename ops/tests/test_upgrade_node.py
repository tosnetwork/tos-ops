"""upgrade-node.sh: build and swap a validator's binaries, on an unprivileged fake host.

No root and no live host: the script runs from a copy of its directory in which
check-release.sh is the real one and the build, install and host-report helpers
are fakes; TOS_INSTALL_PREFIX roots the host paths. The fake systemctl keeps the
units' state in files, and starting the validator moves the head and logs a
custody line, as the tests set it.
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
REV = "68" * 20
OLD = "59" * 20
VID, OTHER = "4f" * 32, "5e" * 32
BINARIES = (
    "validator-engine validator-engine-console lite-client generate-random-id tos-pq-consensus-key"
).split()
VALIDATOR, ELECTIONS = "tos-testnet-validator", "tos-testnet-elections"

FAKE_ID = '#!/bin/sh\necho "${FAKE_UID:-0}"\n'
# `date -u +%FT%T` marks the stop; the custody line of the new process is later.
FAKE_DATE = """#!/bin/sh
case "$2" in
  +%H%M) echo "$FAKE_HHMM" ;;
  +%H:%M) echo "$FAKE_HHMM" ;;
  *) echo 2026-12-27T03:10:00 ;;
esac
"""
FAKE_SYSTEMCTL = """#!/usr/bin/env python3
import os, sys
from pathlib import Path
state = Path(os.environ["FAKE_STATE"])
args = [a for a in sys.argv[1:] if a != "--quiet"]
with open(state / "log", "a") as log:
    log.write("systemctl " + " ".join(args) + "\\n")
verb, units = args[0], [a.removesuffix(".service") for a in args[1:]]
if verb == "is-active":
    flag = state / ("active-" + units[0])
    found = (flag.read_text() or "active") if flag.exists() else "inactive"
    print(found)
    if units[0] == "tos-upgrade-build" and flag.exists():
        # The build ends after it was seen running once.
        flag.unlink()
        if not os.environ.get("FAKE_BUILD_FAILS"):
            (state / "built").rename(os.environ["FAKE_RELEASE"])
    sys.exit(0 if found == "active" else 3)
if verb == "is-enabled":
    sys.exit(0 if (state / ("enabled-" + units[0])).exists() else 1)
for unit in units:
    flag = state / ("active-" + unit)
    if verb == "stop":
        flag.unlink(missing_ok=True)
    elif verb == "start":
        if unit in os.environ.get("FAKE_START_FAILS", "").split():
            sys.exit(1)
        flag.write_text("activating" if unit == os.environ.get("FAKE_CRASHES") else "")
        if unit.endswith("-elections") and os.environ.get("FAKE_LATE_CRASH"):
            (state / ("active-" + unit.replace("-elections", "-validator"))).write_text("activating")
        if unit.endswith("-validator"):
            (state / "report").write_text(os.environ["FAKE_REPORT_AFTER"])
            (state / "rises").write_text(os.environ["FAKE_RISES"])
            with open(os.environ["FAKE_NODE_LOG"], "a") as log:
                log.write(os.environ["FAKE_CUSTODY_AFTER"])
"""
FAKE_SYSTEMD_RUN = """#!/bin/sh
echo "systemd-run $*" >> "$FAKE_STATE/log"
for word in "$@"; do
  case "$word" in --unit=*) unit=${word#--unit=}; : > "$FAKE_STATE/active-${unit%.service}" ;; esac
done
"""
# The started node's head goes up by one per reading, FAKE_RISES times.
FAKE_REPORT = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
state = Path(os.environ["FAKE_STATE"])
text = (state / "report").read_text()
print(text)
rises = int((state / "rises").read_text()) if (state / "rises").exists() else 0
if rises > 0:
    values = json.loads(text)
    if values["head_seqno"] is not None:
        values["head_seqno"] += 1
        (state / "report").write_text(json.dumps(values))
        (state / "rises").write_text(str(rises - 1))
"""
FAKE_INSTALL = """#!/bin/bash
echo "install-node $*" >> "$FAKE_STATE/log"
[ "${FAKE_INSTALL_FAILS:-}" != early ] || { echo "install-node: refused" >&2; exit 1; }
cp "$FAKE_RELEASE/validator-engine" "$TOS_INSTALL_PREFIX/usr/local/bin/validator-engine"
[ "${FAKE_INSTALL_FAILS:-}" != halfway ] || { echo "install-node: refused" >&2; exit 1; }
for name in validator-engine-console lite-client generate-random-id tos-pq-consensus-key; do
  cp "$FAKE_RELEASE/$name" "$TOS_INSTALL_PREFIX/usr/local/bin/$name"
done
"""
FAKE_DF = """#!/bin/sh
echo "Filesystem 1024-blocks Used Available Capacity Mounted on"
echo "/dev/disk 1 1 $((${FAKE_FREE_GIB:-100} * 1048576)) 1% /"
"""
FAKE_CURL = """#!/bin/sh
echo '{"result": {"last": {"seqno": 1006, "root_hash": "ROOT", "file_hash": "FILE"}}}'
"""
FAKE_SLEEP = '#!/bin/sh\necho "sleep $1" >> "$FAKE_STATE/log"\n'
FAKE_FLOCK = '#!/bin/sh\nexit "${FAKE_LOCKED:-0}"\n'


def custody(clock: str, who: str = VID) -> str:
    return (
        f"[ 2][t 1][2026-12-27 {clock}.497602366][validator-engine.cpp:2615][!validator-engine]\t"
        f"post-quantum consensus custody: validator_id {who} key_id {'ab' * 32} valid_from 0\n"
    )


def report(head, age=1.5) -> str:
    return json.dumps({"head_seqno": head, "head_age_seconds": age})


class Host:
    def __init__(self, tmp_path: Path, units: tuple[str, str] = (VALIDATOR, ELECTIONS)):
        self.state = tmp_path / "state"
        self.state.mkdir()
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        self.scripts = tmp_path / "scripts"
        self.scripts.mkdir()
        for name in ("upgrade-node.sh", "check-release.sh", "host-naming.sh"):
            shutil.copy(SCRIPTS / name, self.scripts / name)
        for path, text in (
            (self.bin / "id", FAKE_ID),
            (self.bin / "date", FAKE_DATE),
            (self.bin / "nproc", "#!/bin/sh\necho 16\n"),
            (self.bin / "df", FAKE_DF),
            (self.bin / "curl", FAKE_CURL),
            (self.bin / "flock", FAKE_FLOCK),
            (self.bin / "sleep", FAKE_SLEEP),
            (self.bin / "systemctl", FAKE_SYSTEMCTL),
            (self.bin / "systemd-run", FAKE_SYSTEMD_RUN),
            (self.scripts / "check-host-disk.py", FAKE_REPORT),
            (self.scripts / "install-node.sh", FAKE_INSTALL),
        ):
            path.write_text(text)
            path.chmod(0o755)
        # macOS has no sha256sum in the system directories of the test's PATH.
        if not Path("/usr/bin/sha256sum").exists() and shutil.which("sha256sum"):
            (self.bin / "sha256sum").symlink_to(shutil.which("sha256sum"))
        self.prefix = tmp_path / "root"
        self.work = self.prefix / "var/lib/tos-build"
        self.logs = self.prefix / "var/log/tos/validator"
        self.engine = self.prefix / "usr/local/bin/validator-engine"
        for directory in (self.work, self.logs, self.engine.parent):
            directory.mkdir(parents=True)
        for name in BINARIES:
            self.engine_file(self.engine.parent / name, OLD)
        self.release = self.work / f"release-{REV}"
        self.make_release(self.release)
        (self.logs / "node.log").write_text(custody("01:00:00"))
        (self.state / "report").write_text(report(1000))
        for unit in units:
            (self.state / f"active-{unit}").touch()
        (self.state / f"enabled-{units[1]}").touch()

    @staticmethod
    def engine_file(path: Path, rev: str) -> None:
        path.write_text(f'#!/bin/sh\necho "validator-engine build information: [ Commit: {rev}]"\n')
        path.chmod(0o755)

    def make_release(self, directory: Path, rev: str = REV) -> None:
        directory.mkdir()
        for name in BINARIES:
            self.engine_file(directory / name, rev)
        (directory / "SHA256SUMS").write_text(
            "".join(
                f"{hashlib.sha256((directory / n).read_bytes()).hexdigest()}  {n}\n"
                for n in BINARIES
            )
        )
        (directory / "BUILD-INFO").write_text(f"tos_revision {rev}\n")

    def active(self, unit: str) -> bool:
        return (self.state / f"active-{unit}").exists()

    def log(self) -> str:
        path = self.state / "log"
        return path.read_text() if path.exists() else ""

    def all_old(self) -> bool:
        return all(OLD in (self.engine.parent / name).read_text() for name in BINARIES)

    def untouched(self) -> bool:
        return " stop " not in self.log() and "install-node" not in self.log() and self.all_old()

    def __call__(self, *args: str, **extra: str) -> subprocess.CompletedProcess:
        env = {
            "PATH": f"{self.bin}:{Path(sys.executable).parent}:/usr/bin:/bin",
            "FAKE_STATE": str(self.state),
            "FAKE_RELEASE": str(self.release),
            "FAKE_NODE_LOG": str(self.logs / "node.log.thread1.log"),
            "FAKE_HHMM": "0310",
            "FAKE_REPORT_AFTER": report(1005),
            "FAKE_RISES": "99",
            "FAKE_CUSTODY_AFTER": custody("03:10:01"),
            "TOS_INSTALL_PREFIX": str(self.prefix),
            "TOS_UPGRADE_WAIT": "2",
            "TOS_UPGRADE_POLL": "0",
            **extra,
        }
        return subprocess.run(
            ["bash", str(self.scripts / "upgrade-node.sh"), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )


@pytest.fixture
def host(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("TOS_INSTALL_PREFIX refuses to run as root")
    return Host(tmp_path)


def test_swap_stops_installs_starts_and_reports(host):
    result = host("swap", "--rev", REV)
    assert result.returncode == 0, result.stderr
    steps = [
        line
        for line in host.log().splitlines()
        if line.startswith(("systemctl stop", "systemctl start", "install-node", "sleep 1"))
    ]
    assert steps == [
        f"systemctl stop {ELECTIONS}.service {VALIDATOR}.service",
        f"install-node binaries --role validator --release {host.release} --rev {REV}",
        "sleep 1",  # the new custody line gets a later second than the stop
        f"systemctl start {VALIDATOR}.service",
        f"systemctl start {ELECTIONS}.service",
    ]
    assert host.active(VALIDATOR) and host.active(ELECTIONS)
    assert "UPGRADE OK" in result.stdout
    for text in (REV, "1006", VID, "ROOT", "FILE"):
        assert text in result.stdout


@pytest.mark.parametrize("clock", ["0159", "0355", "0434", "0755", "0834", "1130", "1500", "2359"])
def test_swap_refuses_outside_the_allowed_time(host, clock):
    result = host("swap", "--rev", REV, FAKE_HHMM=clock)
    assert result.returncode == 1 and "Nothing was stopped" in result.stderr
    assert host.untouched()


@pytest.mark.parametrize("clock", ["0200", "0354", "0435", "0754", "0835", "0908", "1129"])
def test_swap_runs_within_the_allowed_time(host, clock):
    assert host("swap", "--rev", REV, FAKE_HHMM=clock).returncode == 0


def test_the_coordinator_can_approve_another_time(host):
    assert host("swap", "--rev", REV, "--coordinator-approved", FAKE_HHMM="1500").returncode == 0


@pytest.mark.parametrize("state", [report(1000, 121), report(None), report(1000, None), "", "{}"])
def test_swap_refuses_an_unhealthy_or_unreadable_node(host, state):
    (host.state / "report").write_text(state)
    result = host("swap", "--rev", REV)
    assert result.returncode == 1 and "Nothing was stopped" in result.stderr
    assert host.untouched()


def test_swap_refuses_without_a_verified_release(host):
    (host.release / "lite-client").write_text("damaged")
    assert host("swap", "--rev", REV).returncode == 1
    shutil.rmtree(host.release)
    assert host("swap", "--rev", REV).returncode == 1
    host.make_release(host.release, OLD)
    assert host("swap", "--rev", REV).returncode == 1
    assert host.untouched()


@pytest.mark.parametrize("state", ["active", "activating"])
def test_swap_refuses_a_host_with_another_node_service(host, state):
    (host.state / "active-tos-testnet-dht").write_text(state)
    result = host("swap", "--rev", REV)
    assert result.returncode == 1 and "tos-testnet-dht" in result.stderr
    assert host.untouched()


@pytest.mark.parametrize("how", ["early", "halfway"])
def test_a_failed_install_puts_the_old_version_back(host, how):
    result = host("swap", "--rev", REV, FAKE_INSTALL_FAILS=how)
    assert result.returncode == 1 and "refused" in result.stderr
    assert host.active(VALIDATOR) and host.active(ELECTIONS)
    assert host.all_old()
    result = host("swap", "--rev", REV)
    assert result.returncode == 0, result.stderr


def test_a_validator_that_does_not_start_is_reported_and_gets_no_elections(host):
    result = host("swap", "--rev", REV, FAKE_START_FAILS=VALIDATOR)
    assert result.returncode == 1 and "THE VALIDATOR IS DOWN" in result.stdout
    assert not host.active(ELECTIONS)
    assert "THE VALIDATOR IS DOWN" in (host.work / f"swap-{REV}.log").read_text()


def test_a_half_installed_version_is_not_taken_for_installed(host):
    host.engine_file(host.engine, REV)
    result = host("swap", "--rev", REV)
    assert result.returncode == 0, result.stderr
    assert "install-node" in host.log()


def test_a_second_swap_at_the_same_time_is_refused(host):
    result = host("swap", "--rev", REV, FAKE_LOCKED="1")
    assert result.returncode == 1 and "another swap" in result.stderr
    assert host.untouched()


def test_an_engine_that_does_not_run_is_refused_before_the_stop(host):
    engine = host.release / "validator-engine"
    engine.write_text("#!/bin/sh\nexit 1\n")
    sums = host.release / "SHA256SUMS"
    lines = [x for x in sums.read_text().splitlines() if not x.endswith("  validator-engine")]
    lines.append(f"{hashlib.sha256(engine.read_bytes()).hexdigest()}  validator-engine")
    sums.write_text("\n".join(lines) + "\n")
    assert host("swap", "--rev", REV).returncode == 1
    assert host.untouched()


def test_an_election_task_that_fails_after_its_start_is_not_a_success(host):
    result = host("swap", "--rev", REV, FAKE_CRASHES=ELECTIONS)
    assert result.returncode == 1 and "does not stay active" in result.stderr
    assert "UPGRADE OK" not in result.stdout


@pytest.mark.parametrize(
    "extra", [{"FAKE_CRASHES": VALIDATOR, "FAKE_RISES": "0"}, {"FAKE_LATE_CRASH": "1"}]
)
def test_a_validator_that_fails_after_its_start_is_reported_as_down(host, extra):
    result = host("swap", "--rev", REV, **extra)
    assert result.returncode == 1 and "THE VALIDATOR IS DOWN" in result.stderr
    assert "UPGRADE OK" not in result.stdout


@pytest.mark.parametrize("state", ["active", "activating"])
def test_an_election_task_started_by_hand_is_started_again(host, state):
    (host.state / f"enabled-{ELECTIONS}").unlink()
    (host.state / f"active-{ELECTIONS}").write_text(state)
    result = host("swap", "--rev", REV)
    assert result.returncode == 0 and host.active(ELECTIONS), result.stderr


@pytest.mark.parametrize(
    "extra",
    [
        {"FAKE_REPORT_AFTER": report(999), "FAKE_RISES": "1"},
        {"FAKE_RISES": "0"},
        {"FAKE_REPORT_AFTER": report(1005, 500)},
        {"FAKE_REPORT_AFTER": report(None)},
        {"FAKE_CUSTODY_AFTER": ""},
        {"FAKE_CUSTODY_AFTER": custody("03:10:01", OTHER)},
    ],
    ids=[
        "head-not-above-the-old",
        "head-from-the-database",
        "head-old",
        "head-unknown",
        "no-custody",
        "other-validator",
    ],
)
def test_elections_stay_stopped_when_a_check_fails(host, extra):
    result = host("swap", "--rev", REV, **extra)
    assert result.returncode == 1 and "NOT started" in result.stderr
    assert host.active(VALIDATOR) and not host.active(ELECTIONS)
    assert "UPGRADE OK" not in result.stdout


def test_a_rerun_only_finishes_what_is_missing(host):
    assert host("swap", "--rev", REV, FAKE_RISES="0").returncode == 1
    (host.state / "rises").write_text("99")
    (host.state / "log").unlink()
    result = host("swap", "--rev", REV, FAKE_HHMM="1500")
    assert result.returncode == 0, result.stderr
    assert " stop " not in host.log() and "install-node" not in host.log()
    assert host.active(ELECTIONS)


@pytest.mark.parametrize("line", ["", custody("03:10:01", OTHER)], ids=["missing", "other"])
def test_a_rerun_still_checks_custody_against_the_record(host, line):
    for _ in range(2):
        result = host("swap", "--rev", REV, FAKE_CUSTODY_AFTER=line)
        assert result.returncode == 1 and not host.active(ELECTIONS)


def test_a_host_without_an_election_task_gets_none(host):
    (host.state / f"enabled-{ELECTIONS}").unlink()
    (host.state / f"active-{ELECTIONS}").unlink()
    result = host("swap", "--rev", REV)
    assert result.returncode == 0 and "not set up on this host" in result.stdout
    assert not host.active(ELECTIONS)
    assert f"systemctl stop {VALIDATOR}.service" in host.log().splitlines()


def test_build_runs_in_its_own_unit_and_changes_nothing(host):
    host.release.rename(host.state / "built")
    result = host("build", "--rev", REV)
    assert result.returncode == 0 and "BUILD OK" in result.stdout, result.stderr
    assert f"build-node-binaries.sh --rev {REV} --role validator --jobs 3" in host.log()
    assert host.untouched()
    (host.state / "log").unlink()
    assert "already built" in host("build", "--rev", REV).stdout
    assert "systemd-run" not in host.log()


def test_build_reports_a_failure_and_a_full_disk(host):
    host.release.rename(host.state / "built")
    assert host("build", "--rev", REV, FAKE_BUILD_FAILS="1").returncode == 1
    (host.state / "log").unlink()
    result = host("build", "--rev", REV, FAKE_FREE_GIB="24")
    assert result.returncode == 1 and "free" in result.stderr
    assert "systemd-run" not in host.log()


@pytest.mark.parametrize(
    "args",
    [
        (),
        ("swap",),
        ("swap", "--rev"),
        ("swap", "--rev", "68fd7a20b"),
        ("swap", "--rev", REV, "--jobs", "3"),
        ("install", "--rev", REV),
        ("swap", "--rev", REV, "--force"),
    ],
)
def test_wrong_arguments_are_refused(host, args):
    assert host(*args).returncode == 1
    assert host.untouched()


def test_root_is_required(host):
    result = host("swap", "--rev", REV, FAKE_UID="1000")
    assert result.returncode == 1 and "run as root" in result.stderr
