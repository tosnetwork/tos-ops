"""install-node.sh keeps needrestart from restarting TOS units after package updates.

On Ubuntu 24.04 needrestart restarts the services that use an updated library
right after the update, also from unattended-upgrades. A node restart is
maintenance the coordinator must know about first, so prepare (every role) and
binaries install /etc/needrestart/conf.d/50-tos-jobs.conf, which defers every
tos- unit. Runs on the unprivileged fake host of test_rpc_role.py: no root, no
systemd, no live host.
"""

import os
import re
import stat
import subprocess
from pathlib import Path

import pytest
from test_rpc_role import FAKE_ID, FAKE_INSTALL, documented_steps, fake_host, host  # noqa: F401  (pytest fixtures)

TESTNET = Path(__file__).resolve().parents[1]
CONF = TESTNET / "needrestart" / "50-tos-jobs.conf"
INSTALLED = "etc/needrestart/conf.d/50-tos-jobs.conf"
OPERATOR_MD = TESTNET / "OPERATOR.md"
INSTALL = "sudo /opt/tos-testnet/scripts/install-node.sh"
RELEASE = '--release "$REL" --rev "$TOS_COMMIT"'
DIRECTIVE = re.compile(r"^\$nrconf\{override_rc\}\{qr\((?P<pattern>[^)]*)\)\} = (?P<value>[01]);$")


def directives() -> list[str]:
    """The Perl statements of the shipped file (comments and blank lines dropped)."""
    lines = CONF.read_text().splitlines()
    return [x for x in lines if x.strip() and not x.lstrip().startswith("#")]


def deferred_pattern() -> re.Pattern[str]:
    (line,) = directives()
    match = DIRECTIVE.match(line)
    assert match, line
    assert match["value"] == "0", "0 defers the restart; 1 would restart"
    return re.compile(match["pattern"])


def unit_names() -> list[str]:
    names = []
    for path in (TESTNET / "systemd").rglob("*"):
        name = path.name.removesuffix(".in")
        if name.endswith((".service", ".timer")):
            names.append(name)
    return sorted(names)


def test_the_file_is_one_override_that_defers_and_never_restarts():
    deferred_pattern()


def test_every_shipped_unit_and_a_transient_tos_job_is_deferred():
    pattern = deferred_pattern()
    names = unit_names()
    assert "tos-testnet-validator.service" in names
    assert "tos-testnet-elections.service" in names
    for name in names + ["tos-dht-clock-check.service"]:
        assert pattern.search(name), name


@pytest.mark.parametrize(
    "other", ["ssh.service", "ntpsec.service", "cron.service", "run-u57.service"]
)
def test_other_services_keep_the_distribution_default(other):
    assert not deferred_pattern().search(other)


def test_the_documented_one_off_install_writes_the_same_directive():
    text = OPERATOR_MD.read_text()
    section = text[text.index("### Operating-system updates") : text.index("## 8. Upgrade")]
    block = section[section.index("```bash\n") + 8 :]
    block = block[: block.index("```")]
    printed = re.search(r"printf '%s\\n' '([^']*)'", block)
    assert printed, block
    assert [printed[1]] == directives()
    assert "/etc/needrestart/conf.d/50-tos-jobs.conf" in block
    assert "needrestart -r l -b" in section, "the daily check lists pending restarts"


def installed(fake_host) -> Path:  # noqa: F811
    path = fake_host.prefix / INSTALLED
    assert path.read_bytes() == CONF.read_bytes()
    assert stat.S_IMODE(path.stat().st_mode) == 0o644
    return path


# The DHT role takes the same path (the override comes before the clock setup);
# the fake release carries no dht-server to prepare it with.
@pytest.mark.parametrize("role", ["validator", "fullnode"])
def test_prepare_installs_the_override_for_every_node_role(fake_host, tmp_path, role):  # noqa: F811
    # setup-time.sh may run apt-get install ntpsec, whose package hook runs
    # needrestart: the override must already be in place when it starts.
    clock = tmp_path / "bundle" / "scripts" / "setup-time.sh"
    assert clock.exists()
    clock.write_text(
        "#!/bin/sh\n"
        f'[ -f "{fake_host.prefix / INSTALLED}" ] && exit 0\n'
        'echo "setup-time.sh ran before the needrestart override" >&2\n'
        "exit 1\n"
    )
    step = f"{INSTALL} prepare --role {role} --public-ip <PUBLIC_IPV4> {RELEASE}"
    failed = fake_host([step])
    assert failed is None, (failed.args, failed.stderr) if failed else ""
    installed(fake_host)


def test_prepare_of_the_rpc_role_installs_the_override(fake_host):  # noqa: F811
    # The documented order: the full node first (it brings the binaries), then
    # rpc. Without the full node's copy, rpc's own step installs it again.
    prepare_fullnode, prepare_rpc, _activate_fullnode, _activate_rpc = documented_steps()
    failed = fake_host([prepare_fullnode])
    assert failed is None, (failed.args, failed.stderr) if failed else ""
    installed(fake_host).unlink()
    failed = fake_host([prepare_rpc])
    assert failed is None, (failed.args, failed.stderr) if failed else ""
    installed(fake_host)


def test_binaries_reinstalls_the_override_on_an_upgrade(fake_host):  # noqa: F811
    # A host prepared before the override existed gets it at its next upgrade;
    # a changed copy is replaced by the shipped one.
    stale = fake_host.prefix / INSTALLED
    stale.parent.mkdir(parents=True)
    stale.write_text("# hand-edited\n")
    failed = fake_host([f"{INSTALL} binaries --role validator {RELEASE}"])
    assert failed is None, (failed.args, failed.stderr) if failed else ""
    installed(fake_host)


def test_a_refused_prepare_installs_nothing(host):  # noqa: F811
    # The preflight refusal comes before any write, the override included.
    result = host(
        "prepare",
        "--role",
        "validator",
        "--public-ip",
        "192.0.2.10",
        active="tos-testnet-validator",
    )
    assert result.returncode != 0
    # Refused by the running-service guard itself, not by a later missing binary.
    assert "is running; stop it first" in result.stderr, result.stderr
    assert host.log.read_text() == ""


# Records whether the override was already in place when APT ran, then stops
# the build there: nothing after the first APT call is under test.
FAKE_APT_GET = """#!/bin/sh
conf="$TOS_INSTALL_PREFIX/etc/needrestart/conf.d/50-tos-jobs.conf"
if cmp -s "$conf" "$SHIPPED_CONF"; then state=installed; else state=missing; fi
echo "apt-get $1 override=$state" >> "$FAKE_LOG"
exit 1
"""


def test_the_build_installs_the_override_before_its_first_apt_call(tmp_path):
    # OPERATOR.md section 8 builds while the node still runs. On a host prepared
    # before install-node.sh shipped the override, build-node-binaries.sh's own
    # apt-get install would otherwise let the package hook restart a tos- unit.
    prefix = tmp_path / "root"
    prefix.mkdir()
    fakebin = tmp_path / "fakebin"
    fakebin.mkdir()
    for name, text in (("id", FAKE_ID), ("install", FAKE_INSTALL), ("apt-get", FAKE_APT_GET)):
        (fakebin / name).write_text(text)
        (fakebin / name).chmod(0o755)
    log = tmp_path / "host.log"
    log.write_text("")
    env = dict(
        os.environ,
        PATH=f"{fakebin}:{os.environ['PATH']}",
        TOS_INSTALL_PREFIX=str(prefix),
        FAKE_LOG=str(log),
        SHIPPED_CONF=str(CONF),
    )
    result = subprocess.run(
        [
            "bash",
            str(TESTNET / "scripts" / "build-node-binaries.sh"),
            "--rev",
            "0" * 40,
            "--role",
            "validator",
            "--jobs",
            "1",
        ],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0  # the fake apt-get stops the build
    calls = [x for x in log.read_text().splitlines() if x.startswith("apt-get ")]
    assert calls == ["apt-get update override=installed"], (calls, result.stderr)
    installed_conf = prefix / INSTALLED
    assert installed_conf.read_bytes() == CONF.read_bytes()
    assert stat.S_IMODE(installed_conf.stat().st_mode) == 0o644
