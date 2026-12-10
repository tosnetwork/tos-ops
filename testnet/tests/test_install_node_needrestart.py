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


def test_the_documented_one_off_install_is_the_needrestart_step():
    text = OPERATOR_MD.read_text()
    section = text[text.index("### Operating-system updates") : text.index("## 8. Upgrade")]
    assert f"{INSTALL} needrestart\n" in section
    assert "/opt/tos-testnet/scripts/install-node.sh needrestart --check\n" in section
    assert "| sudo tee" not in section, "the guide gives the step, not a hand-written file"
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


NEEDRESTART = f"{INSTALL} needrestart"


def run_needrestart(fake_host, *options):  # noqa: F811
    """(result or None, host log) of the needrestart step with the options."""
    before = fake_host.log.read_text()
    failed = fake_host([" ".join([NEEDRESTART, *options])])
    return failed, fake_host.log.read_text()[len(before) :]


def test_the_needrestart_step_installs_the_override_while_the_node_runs(fake_host):  # noqa: F811
    (fake_host.state / "tos-testnet-validator").touch()
    (fake_host.state / "tos-testnet-elections").touch()
    failed, log = run_needrestart(fake_host)
    assert failed is None, (failed.args, failed.stderr) if failed else ""
    installed(fake_host)
    # One directory and one file; no service was asked about, stopped or started.
    assert "systemctl" not in log, log
    assert [line.split()[0] for line in log.splitlines()] == ["install", "install"], log
    assert (fake_host.state / "tos-testnet-validator").exists()


def test_the_needrestart_step_needs_no_role_and_takes_none(fake_host):  # noqa: F811
    failed, log = run_needrestart(fake_host, "--role", "validator")
    assert failed is not None and "needrestart takes only --check" in failed.stderr
    assert log == "" and not (fake_host.prefix / INSTALLED).exists()


def test_the_needrestart_step_is_idempotent(fake_host):  # noqa: F811
    assert run_needrestart(fake_host)[0] is None
    failed, log = run_needrestart(fake_host)
    assert failed is None and log == "", "a second run writes nothing"


def test_the_check_reports_a_missing_override_and_writes_nothing(fake_host):  # noqa: F811
    failed, log = run_needrestart(fake_host, "--check")
    assert failed is not None and failed.returncode == 1
    assert "needrestart override: NOT in effect" in failed.stderr
    assert "unprotected tos-testnet-validator.service: no rule matches it" in failed.stderr
    assert log == "" and not (fake_host.prefix / INSTALLED).exists()


def test_the_check_passes_once_the_override_is_installed(fake_host):  # noqa: F811
    assert run_needrestart(fake_host)[0] is None
    failed, log = run_needrestart(fake_host, "--check")
    assert failed is None and log == ""


def write_conf(fake_host, name, text):  # noqa: F811
    path = fake_host.prefix / "etc/needrestart/conf.d" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())
    return path


DEFER = "$nrconf{override_rc}{qr(^tos-)} = 0;"
RESTART = "$nrconf{override_rc}{qr(^tos-)} = 1;"


@pytest.mark.parametrize(
    "content",
    [DEFER + "\n", DEFER + "   \n", DEFER + "\r\n", "# by hand\n\n" + DEFER.replace(" = ", "=") + "\n"],
    ids=["as-documented", "trailing-space", "crlf", "other-spelling"],
)
def test_a_hand_written_file_that_defers_counts_and_is_left_alone(fake_host, content):  # noqa: F811
    # What counts is the policy the file sets, not its bytes.
    path = write_conf(fake_host, "50-tos-jobs.conf", content)
    assert run_needrestart(fake_host, "--check")[0] is None
    failed, log = run_needrestart(fake_host)
    assert failed is None and log == ""
    assert path.read_bytes() == content.encode()


@pytest.mark.parametrize(
    "content,reason",
    [
        ("", "unprotected tos-testnet-validator.service: no rule matches it"),
        ("# " + DEFER + "\n", "unprotected tos-testnet-validator.service"),
        (RESTART + "\n", "sets (?^:^tos-) to 1"),
        (DEFER + "\n" + RESTART + "\n", "sets (?^:^tos-) to 1"),  # the later assignment wins
        ("$nrconf{override_rc}{qr(^tos-testnet-)} = 0;\n", "unprotected tos-job-1.service"),
    ],
    ids=["empty", "commented-out", "restart", "defer-then-restart", "misses-transient-jobs"],
)
def test_a_managed_file_that_does_not_protect_is_reported_and_replaced(fake_host, content, reason):  # noqa: F811
    write_conf(fake_host, "50-tos-jobs.conf", content)
    failed, log = run_needrestart(fake_host, "--check")
    assert failed is not None and failed.returncode == 1 and log == ""
    assert reason in failed.stderr, failed.stderr
    assert run_needrestart(fake_host)[0] is None
    installed(fake_host)
    assert run_needrestart(fake_host, "--check")[0] is None


@pytest.mark.parametrize(
    "name,rule",
    [
        ("99-local.conf", RESTART),  # the same pattern, assigned again by a later file
        ("99-local.conf", "$nrconf{override_rc}{qr(^tos-testnet-validator\\.service$)} = 1;"),  # an overlapping one
        ("10-early.conf", "$nrconf{override_rc}{qr(validator)} = 1;"),  # overlapping, from an earlier file
    ],
    ids=["later-same-pattern", "later-overlap", "earlier-overlap"],
)
def test_a_rule_in_another_file_that_restarts_a_tos_service_is_refused(fake_host, name, rule):  # noqa: F811
    write_conf(fake_host, "50-tos-jobs.conf", CONF.read_text())
    other = write_conf(fake_host, name, rule + "\n")
    failed, log = run_needrestart(fake_host, "--check")
    assert failed is not None and failed.returncode == 1 and log == ""
    assert f"conflict tos-testnet-validator.service: {other} sets" in failed.stderr, failed.stderr
    # The step repairs its own file only, and does not claim protection.
    failed, _ = run_needrestart(fake_host)
    assert failed is not None and "still not protected" in failed.stderr
    assert str(other) in failed.stderr and "in effect" not in failed.stdout
    assert other.read_text() == rule + "\n", "another file is never changed"
    installed(fake_host)


def test_a_rule_for_other_services_in_another_file_is_no_conflict(fake_host):  # noqa: F811
    write_conf(fake_host, "50-tos-jobs.conf", CONF.read_text())
    write_conf(fake_host, "60-site.conf", "$nrconf{override_rc}{qr(^nginx)} = 1;\n$nrconf{restart} = 'a';\n")
    assert run_needrestart(fake_host, "--check")[0] is None


def test_a_file_that_is_not_perl_is_an_error_not_protection(fake_host):  # noqa: F811
    write_conf(fake_host, "50-tos-jobs.conf", CONF.read_text())
    broken = write_conf(fake_host, "70-broken.conf", "$nrconf{override_rc}{ = ;\n")
    failed, _ = run_needrestart(fake_host, "--check")
    assert failed is not None and failed.returncode == 1
    assert f"error {broken}:" in failed.stderr


def test_the_check_needs_no_root(tmp_path):
    # The check only reads: it runs for an ordinary user on a real host.
    fakebin = tmp_path / "fakebin"
    fakebin.mkdir()
    (fakebin / "id").write_text("#!/bin/sh\necho 1000\n")
    (fakebin / "id").chmod(0o755)
    prefix = tmp_path / "root"
    conf = prefix / INSTALLED
    conf.parent.mkdir(parents=True)
    env = {"PATH": f"{fakebin}:/usr/bin:/bin", "TOS_INSTALL_PREFIX": str(prefix)}
    script = str(TESTNET / "scripts" / "install-node.sh")
    missing = subprocess.run(["bash", script, "needrestart", "--check"], capture_output=True, text=True, env=env)
    assert missing.returncode == 1 and "NOT in effect" in missing.stderr
    refused = subprocess.run(["bash", script, "needrestart"], capture_output=True, text=True, env=env)
    assert refused.returncode == 1 and "run as root" in refused.stderr and not conf.exists()
    conf.write_bytes(CONF.read_bytes())
    present = subprocess.run(["bash", script, "needrestart", "--check"], capture_output=True, text=True, env=env)
    assert present.returncode == 0 and "in effect" in present.stdout
