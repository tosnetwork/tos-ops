"""disable-elections.sh: stop new stakes at the end of a round, on an unprivileged fake host.

No root and no live host: TOS_INSTALL_PREFIX roots /etc/tos and /var/lib/tos-ctl
under a temporary directory; `id`, `runuser`, `tosctl`, `systemctl` and
`journalctl` are fakes on PATH that log their arguments. The fake journal holds
what the restarted election task logged; TOS_DISABLE_ELECTIONS_WAIT=0 makes the
script read it once instead of polling for 90 s.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
SCRIPT = SCRIPTS / "disable-elections.sh"
INVOCATION = "0123456789abcdef0123456789abcdef"

FAKE_ID = """#!/bin/sh
[ "$1" = -u ] && { echo "${FAKE_UID:-0}"; exit 0; }
exit 0
"""
# runuser -u USER -- COMMAND...: runs the command as the caller.
FAKE_RUNUSER = """#!/bin/sh
echo "runuser $*" >> "$FAKE_LOG"
[ "$1" = -u ] && [ "$3" = -- ] || exit 2
shift 3
exec "$@"
"""
# tosctl's configuration commands on $CONFIG_PATH; FAKE_TOSCTL_NOOP leaves the
# binding as it was, as a tosctl that saved nothing would.
FAKE_TOSCTL = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write("tosctl " + " ".join(sys.argv[1:]) + "\\n")
args = sys.argv[1:]
path = os.environ["CONFIG_PATH"]
if args[:3] == ["config", "elections", "disable"]:
    with open(path) as f:
        config = json.load(f)
    for name in args[3:]:
        if name not in config["bindings"]:
            sys.exit(f"Error: Binding for node '{name}' not found")
        if not os.environ.get("FAKE_TOSCTL_NOOP"):
            config["bindings"][name]["enable"] = False
    with open(path, "w") as f:
        json.dump(config, f)
    print("OK Elections disabled for: " + ", ".join(args[3:]))
elif args[:3] == ["config", "elections", "show"]:
    with open(path) as f:
        config = json.load(f)
    for name, binding in config["bindings"].items():
        print(name, "yes" if binding.get("enable") else "no")
else:
    sys.exit("fake tosctl: unexpected " + " ".join(args))
"""
FAKE_SYSTEMCTL = """#!/bin/sh
echo "systemctl $*" >> "$FAKE_LOG"
case "$1" in
  restart) exit "${FAKE_RESTART_STATUS:-0}" ;;
  show) echo "${FAKE_INVOCATION-}"; exit 0 ;;
  is-active)
    if [ "${FAKE_ACTIVE:-active}" = active ]; then
      [ "$2" = --quiet ] || echo active
      exit 0
    fi
    [ "$2" = --quiet ] || echo "$FAKE_ACTIVE"
    exit 3 ;;
esac
exit 1
"""
FAKE_JOURNALCTL = """#!/bin/sh
echo "journalctl $*" >> "$FAKE_LOG"
cat "$FAKE_JOURNAL"
"""

NO_ELECTIONS = "\x1b[2m2026-12-19T00:00:01Z\x1b[0m \x1b[32m INFO\x1b[0m no active elections\n"
FINISHED = "2026-12-19T00:00:01Z  WARN elections are finished\n"
EXCLUDED = (
    "2026-12-19T00:00:01Z  INFO node [node-7] recover stake\n"
    "2026-12-19T00:00:01Z  INFO node [node-7] skip elections: excluded=true, "
    "recover_amount=0 TOS\n"
)


class Host:
    def __init__(self, tmp_path: Path, enable: bool = True):
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        for name, text in (
            ("id", FAKE_ID),
            ("runuser", FAKE_RUNUSER),
            ("tosctl", FAKE_TOSCTL),
            ("systemctl", FAKE_SYSTEMCTL),
            ("journalctl", FAKE_JOURNALCTL),
        ):
            (self.bin / name).write_text(text)
            (self.bin / name).chmod(0o755)
        self.prefix = tmp_path / "root"
        (self.prefix / "etc/tos").mkdir(parents=True)
        (self.prefix / "var/lib/tos-ctl").mkdir(parents=True)
        self.config = self.prefix / "var/lib/tos-ctl/config.json"
        self.write_config(
            {
                "pools": {"pool-node-7": {"address": "-1:" + "ab" * 32}},
                "bindings": {"node-7": {"pool": "pool-node-7", "enable": enable}},
            }
        )
        (self.prefix / "etc/tos/tosctl.env").write_text(f"CONFIG_PATH={self.config}\n")
        self.log = tmp_path / "host.log"
        self.log.write_text("")
        self.journal = tmp_path / "journal.txt"
        self.journal.write_text(NO_ELECTIONS)

    def write_config(self, config: dict) -> None:
        self.config.write_text(json.dumps(config))

    def binding(self) -> dict:
        return json.loads(self.config.read_text())["bindings"]["node-7"]

    def lines(self) -> list[str]:
        return self.log.read_text().splitlines()

    def __call__(self, *args: str, **extra: str) -> subprocess.CompletedProcess:
        env = {
            "PATH": f"{self.bin}:{Path(sys.executable).parent}:/usr/bin:/bin",
            "FAKE_LOG": str(self.log),
            "FAKE_JOURNAL": str(self.journal),
            "FAKE_INVOCATION": INVOCATION,
            "TOS_INSTALL_PREFIX": str(self.prefix),
            "TOS_DISABLE_ELECTIONS_WAIT": "0",
            **extra,
        }
        return subprocess.run(
            ["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=60
        )


@pytest.fixture
def host(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("TOS_INSTALL_PREFIX refuses to run as root")
    return Host(tmp_path)


def restarted(host: Host) -> bool:
    return "systemctl restart tos-testnet-elections.service" in host.lines()


def test_disables_restarts_and_reports_no_active_elections(host):
    result = host("--name", "node-7")
    assert result.returncode == 0, result.stderr
    assert host.binding()["enable"] is False
    lines = host.lines()
    disable = lines.index("tosctl config elections disable node-7")
    restart = lines.index("systemctl restart tos-testnet-elections.service")
    assert disable < restart
    # Every tosctl call runs as tos-ctl.
    assert lines[disable - 1] == "runuser -u tos-ctl -- tosctl config elections disable node-7"
    assert "tosctl config elections show" in lines[restart:]
    # The colour codes are gone, and the binding state and reminder are shown.
    assert "no active elections" in result.stdout and "\x1b" not in result.stdout
    assert "node-7 no" in result.stdout
    assert "Keep both services running" in result.stdout
    assert "coordinator's confirmation" in result.stdout
    assert "Do not retire this host" in result.stdout


def test_reads_only_what_the_restarted_task_logged(host):
    host("--name", "node-7")
    journal = [line for line in host.lines() if line.startswith("journalctl ")]
    assert journal and all("--since @" in line for line in journal)
    assert all(f"_SYSTEMD_INVOCATION_ID={INVOCATION}" in line for line in journal)
    # Without an invocation id it falls back to the unit's journal since the restart.
    host.log.write_text("")
    assert host("--name", "node-7", FAKE_INVOCATION="").returncode == 0
    journal = [line for line in host.lines() if line.startswith("journalctl ")]
    assert journal and all("-u tos-testnet-elections.service --since @" in j for j in journal)


def test_elections_are_finished_counts_as_success(host):
    host.journal.write_text(FINISHED)
    result = host("--name", "node-7")
    assert result.returncode == 0, result.stderr
    assert "elections are finished" in result.stdout


def test_an_open_election_shows_the_node_excluded(host):
    host.journal.write_text(EXCLUDED)
    result = host("--name", "node-7")
    assert result.returncode == 0, result.stderr
    assert "skip elections: excluded=true" in result.stdout


def test_another_nodes_exclusion_is_not_this_ones(host):
    host.journal.write_text(EXCLUDED.replace("node-7", "node-8"))
    result = host("--name", "node-7")
    assert result.returncode == 1
    assert "tell the coordinator before the next election opens" in result.stderr


@pytest.mark.parametrize(
    "journal",
    [
        "2026-12-19T00:00:01Z ERROR failed to reopen vault: no such file\n" + NO_ELECTIONS,
        "2026-12-19T00:00:01Z  INFO node [node-7] participate in elections: id=1765000000\n",
        "2026-12-19T00:00:01Z  INFO node [node-7] skip elections: excluded=false, "
        "recover_amount=5 TOS\n",
    ],
    ids=["reopen-vault", "participates", "not-excluded"],
)
def test_a_task_that_did_not_apply_the_change_fails(host, journal):
    host.journal.write_text(journal)
    result = host("--name", "node-7")
    assert result.returncode == 1
    assert "tell the coordinator before the next election opens" in result.stderr
    assert "Keep tos-testnet-elections and tos-testnet-validator running" in result.stderr
    assert "Keep both services running" not in result.stdout


def test_no_matching_line_within_the_wait_fails(host):
    host.journal.write_text("2026-12-19T00:00:01Z  INFO starting\n")
    result = host("--name", "node-7")
    assert result.returncode == 1
    assert "within 0 s of the restart" in result.stderr
    assert "tell the coordinator before the next election opens" in result.stderr


def test_an_inactive_unit_fails_even_with_a_success_line(host):
    result = host("--name", "node-7", FAKE_ACTIVE="failed")
    assert result.returncode == 1
    assert "is not active after the restart" in result.stderr


def test_a_failed_restart_fails(host):
    result = host("--name", "node-7", FAKE_RESTART_STATUS="1")
    assert result.returncode == 1
    assert "systemctl restart tos-testnet-elections.service failed" in result.stderr


def test_a_binding_that_does_not_read_back_disabled_is_not_restarted(host):
    result = host("--name", "node-7", FAKE_TOSCTL_NOOP="1")
    assert result.returncode == 1
    assert "does not read back elections disabled" in result.stderr
    assert host.binding()["enable"] is True
    assert not restarted(host)


def test_running_again_on_a_disabled_binding_succeeds(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("TOS_INSTALL_PREFIX refuses to run as root")
    host = Host(tmp_path, enable=False)
    for _ in range(2):
        result = host("--name", "node-7")
        assert result.returncode == 0, result.stderr
        assert host.binding()["enable"] is False
    assert host.lines().count("systemctl restart tos-testnet-elections.service") == 2
    assert host.lines().count("tosctl config elections disable node-7") == 2


@pytest.mark.parametrize(
    "args, message",
    [
        (["--name", "node-9"], "pool-node-9 is not configured"),
        (["--name", "Node_7"], "--name must be lower-case"),
        ([], "--name must be lower-case"),
        (["--name"], "--name needs a value"),
        (["--name", "node-7", "--force"], "unknown option --force"),
    ],
)
def test_refuses_an_unknown_or_invalid_name_before_any_change(host, args, message):
    result = host(*args)
    assert result.returncode == 1
    assert message in result.stderr
    assert host.binding()["enable"] is True
    assert not any(line.startswith(("tosctl", "systemctl")) for line in host.lines())


def test_refuses_a_pool_without_a_binding(host):
    host.write_config({"pools": {"pool-node-7": {"address": "x"}}, "bindings": {}})
    result = host("--name", "node-7")
    assert result.returncode == 1
    assert "node node-7 has no binding" in result.stderr
    assert not restarted(host)


def test_refuses_a_binding_without_its_pool(host):
    host.write_config({"pools": {}, "bindings": {"node-7": {"enable": True}}})
    result = host("--name", "node-7")
    assert result.returncode == 1
    assert "pool-node-7 is not configured" in result.stderr
    assert not restarted(host)


def test_refuses_unless_root(host):
    result = host("--name", "node-7", FAKE_UID="1000")
    assert result.returncode == 1
    assert "run as root" in result.stderr
    assert host.lines() == []


@pytest.mark.parametrize("missing", ["etc/tos/tosctl.env", "var/lib/tos-ctl"])
def test_refuses_a_host_without_the_election_setup(host, missing):
    path = host.prefix / missing
    if path.is_dir():
        path.joinpath("config.json").unlink()
        path.rmdir()
    else:
        path.unlink()
    result = host("--name", "node-7")
    assert result.returncode == 1
    assert "is missing" in result.stderr
    assert host.lines() == []


def test_never_stops_a_unit():
    text = SCRIPT.read_text()
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "systemctl stop" not in code
    assert "disable --now" not in code and "kill" not in code
    for unit in ("tos-testnet-elections", "tos-testnet-validator"):
        assert f"systemctl stop {unit}" not in text
    # The header says why.
    assert "It never stops either unit." in text


def test_the_operator_guide_runs_the_script():
    guide = (SCRIPTS.parent / "OPERATOR.md").read_text()
    section = guide.split("### Stop staking and leave at the end of a round", 1)[1]
    section = section.split("\n### ", 1)[0]
    assert "sudo /opt/tos-testnet/scripts/disable-elections.sh --name <NODE_NAME>" in section
    # The manual steps stay as a fallback.
    assert "tosctl config elections disable <NODE_NAME>" in section
    assert "sudo systemctl restart tos-testnet-elections" in section
