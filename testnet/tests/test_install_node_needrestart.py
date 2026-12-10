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
    assert "unprotected: no rule defers every service whose name starts with tos-" in failed.stderr
    assert log == "" and not (fake_host.prefix / INSTALLED).exists()


def test_the_check_passes_once_the_override_is_installed(fake_host):  # noqa: F811
    assert run_needrestart(fake_host)[0] is None
    failed, log = run_needrestart(fake_host, "--check")
    assert failed is None and log == ""


def write_conf(fake_host, name, text):  # noqa: F811
    """A file under etc/needrestart: conf.d/NAME, or the main needrestart.conf."""
    base = fake_host.prefix / "etc/needrestart"
    path = base / name if name == "needrestart.conf" else base / "conf.d" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())
    return path


DEFER = "$nrconf{override_rc}{qr(^tos-)} = 0;"
RESTART = "$nrconf{override_rc}{qr(^tos-)} = 1;"
# The rule table of Ubuntu 24.04's own needrestart.conf (needrestart 3.6), abridged.
DISTRIBUTION_CONF = """# needrestart - Restart daemons after library updates.
#$nrconf{verbosity} = 2;

# Blacklist binaries (list of regex).
$nrconf{blacklist} = [
    # ignore sudo (not a daemon)
    qr(^/usr/bin/sudo(\\.dpkg-new)?$),
    qr(^/sbin/(dhclient|dhcpcd5|pump|udhcpc)(\\.dpkg-new)?$),
];

#$nrconf{blacklist_rc} = [
#];

# Override service default selection (hash of regex).
$nrconf{override_rc} = {
    # DBus
    qr(^dbus) => 0,

    # networking stuff
    qr(^network) => 0,
    qr(^(open|free|libre|strong)swan) => 0,

    # gettys
    qr(^getty@.+\\.service) => 0,
    qr(^user@\\d+\\.service) => 0,
    qr(^google-(shutdown|startup)-scripts\\.service$) => 0,
    qr(^cron-.*\\.service$) => 0,
    qr(^systemd-logind) => 0,
};

$nrconf{override_cont} = {
};

$nrconf{blacklist_mappings} = [
    qr(^/(SYSV00000000( \\(deleted\\))?|drm(\\s|$)|dev/)),
    qr(^/\\[aio\\]),
    qr#/orcexec\\.[\\w\\d]+( \\(deleted\\))?$#,
    qr(/#\\d+( \\(deleted\\))?$),
    qr#^(/var)?/tmp/#,
];

$nrconf{skip_mapfiles} = -1;

# Read additional config snippets.
if(-d q(/etc/needrestart/conf.d)) {
      foreach my $fn (sort </etc/needrestart/conf.d/*.conf>) {
\t      print STDERR "$LOGPREF eval $fn\\n" if($nrconf{verbosity} > 1);
\t      eval do { local(@ARGV, $/) = $fn; <>};
\t      die "Error parsing $fn: $@" if($@);
      }
}
"""


@pytest.mark.parametrize(
    "content",
    [DEFER + "\n", DEFER + "   \n", DEFER + "\r\n", "# by hand\n\n" + DEFER.replace(" = ", "=") + "\n"],
    ids=["as-documented", "trailing-space", "crlf", "other-spelling"],
)
def test_a_hand_written_file_that_defers_counts_and_is_left_alone(fake_host, content):  # noqa: F811
    path = write_conf(fake_host, "50-tos-jobs.conf", content)
    assert run_needrestart(fake_host, "--check")[0] is None
    failed, log = run_needrestart(fake_host)
    assert failed is None and log == ""
    assert path.read_bytes() == content.encode()


def test_the_distribution_configuration_is_read_and_is_no_conflict(fake_host):  # noqa: F811
    write_conf(fake_host, "needrestart.conf", DISTRIBUTION_CONF)
    failed, _ = run_needrestart(fake_host, "--check")
    assert failed is not None and "unprotected" in failed.stderr and "unverified" not in failed.stderr
    assert run_needrestart(fake_host)[0] is None
    assert run_needrestart(fake_host, "--check")[0] is None


@pytest.mark.parametrize(
    "content",
    [
        "",
        "# " + DEFER + "\n",
        RESTART + "\n",
        DEFER + "\n" + RESTART + "\n",  # the later assignment wins
        "$nrconf{override_rc}{qr(^tos-testnet-)} = 0;\n",  # misses transient tos- jobs
        "$nrconf{override_rc}{qr(tos-)} = 0;\n",  # unanchored: not shown to match every name
    ],
    ids=["empty", "commented-out", "restart", "defer-then-restart", "misses-transient-jobs", "unanchored"],
)
def test_a_managed_file_that_does_not_protect_is_reported_and_replaced(fake_host, content):  # noqa: F811
    write_conf(fake_host, "50-tos-jobs.conf", content)
    failed, log = run_needrestart(fake_host, "--check")
    assert failed is not None and failed.returncode == 1 and log == ""
    assert "unprotected: no rule defers every service" in failed.stderr, failed.stderr
    assert run_needrestart(fake_host)[0] is None
    installed(fake_host)
    assert run_needrestart(fake_host, "--check")[0] is None


@pytest.mark.parametrize(
    "name,rule",
    [
        ("99-local.conf", RESTART),  # the same pattern, assigned again by a later file
        ("99-local.conf", "$nrconf{override_rc}{qr(^tos-testnet-validator\\.service$)} = 1;"),
        ("99-local.conf", "$nrconf{override_rc}{qr(^tos-job-2\\.service$)} = 1;"),  # a transient job no list names
        ("10-early.conf", "$nrconf{override_rc}{qr(validator)} = 1;"),  # unanchored, from an earlier file
        ("99-local.conf", "$nrconf{override_rc}{qr(^t)} = 1;"),
        ("99-local.conf", "$nrconf{override_rc}{qr(^nginx|tos)} = 1;"),  # the anchor binds one alternative only
        ("99-local.conf", "$nrconf{override_rc}{qr(^x?tos-)} = 1;"),  # an optional first character
        ("needrestart.conf", "$nrconf{override_rc}{qr(^tos-testnet-validator)} = 1;"),  # the main file
    ],
    ids=["same-pattern", "one-unit", "transient-job", "unanchored", "short-prefix", "alternation", "optional", "main-file"],
)
def test_a_restart_rule_elsewhere_that_can_match_a_tos_service_is_refused(fake_host, name, rule):  # noqa: F811
    write_conf(fake_host, "50-tos-jobs.conf", CONF.read_text())
    other = write_conf(fake_host, name, rule + "\n")
    failed, log = run_needrestart(fake_host, "--check")
    assert failed is not None and failed.returncode == 1 and log == ""
    assert f"conflict {other}:1: the rule" in failed.stderr, failed.stderr
    # The step repairs its own file only, and does not claim protection.
    failed, _ = run_needrestart(fake_host)
    assert failed is not None and "still not protected" in failed.stderr
    assert f"{other}:1" in failed.stderr and "in effect" not in failed.stdout
    assert other.read_text() == rule + "\n", "another file is never changed"
    installed(fake_host)


def test_a_restart_rule_for_other_services_is_no_conflict(fake_host):  # noqa: F811
    write_conf(fake_host, "50-tos-jobs.conf", CONF.read_text())
    write_conf(fake_host, "60-site.conf", "$nrconf{override_rc}{qr(^nginx)} = 1;\n$nrconf{restart} = 'a';\n")
    assert run_needrestart(fake_host, "--check")[0] is None


@pytest.mark.parametrize(
    "text",
    [
        "$nrconf{override_rc}{ = ;",  # not Perl
        "$nrconf{override_rc}{qr(^tos-)} = ($> == 0 ? 1 : 0);",  # differs between root and a user
        "$nrconf{override_rc}{qr(^TOS-)i} = 1;",
        "delete $nrconf{override_rc}{qr(^tos-)};",
        "%nrconf = ();",
        "$nrconf{override_rc} = {",  # a table that is never closed
        # Two statements on a line: the second one restarts.
        "$nrconf{override_rc}{qr(^nginx)} = 1; $nrconf{override_rc}{qr(^tos-)} = 1;",
        "$nrconf{override_rc} = {\n    qr(^tos-) => 0,\n    qr(^nginx) => 1, qr(^tos-) => 1,\n};",
        # A pattern built from a variable.
        "my $suffix = '|^tos-';\n$nrconf{override_rc}{qr(^nginx$suffix)} = 1;",
        "$nrconf{override_rc}{qr(^nginx$suffix)} = 1;",
        "$nrconf{override_rc}{qr(^nginx(?{ 1 }))} = 1;",
        # The table reached through a computed key.
        "my $key = 'override' . '_rc';\n$nrconf{$key}{qr(^tos-)} = 1;",
        "$nrconf{$key}{qr(^tos-)} = 1;",
        "$nrconf{restart} = `id`;",
    ],
    ids=[
        "broken", "computed", "flags", "delete", "whole-table", "unclosed", "two-statements", "two-entries",
        "interpolated", "interpolated-alone", "code-group", "indirect-key", "indirect-key-alone", "backticks",
    ],
)  # fmt: skip
def test_a_line_that_is_not_a_plain_setting_is_unverified(fake_host, text):  # noqa: F811
    write_conf(fake_host, "50-tos-jobs.conf", CONF.read_text())
    other = write_conf(fake_host, "70-local.conf", text + "\n")
    failed, _ = run_needrestart(fake_host, "--check")
    assert failed is not None and failed.returncode == 1
    assert f"unverified {other}" in failed.stderr, failed.stderr
    # The step cannot make it verifiable either, and does not claim protection.
    failed, _ = run_needrestart(fake_host)
    assert failed is not None and "in effect" not in failed.stdout
    assert other.read_text() == text + "\n"


@pytest.mark.parametrize(
    "text",
    [
        "if (0) {\n    " + DEFER + "\n}\n",  # never executed
        "=pod\n" + DEFER + "\n=cut\n",  # documentation
        "my $text = <<'RULE';\n" + DEFER + "\nRULE\n",  # a string
        "__END__\n" + DEFER + "\n",
    ],
    ids=["dead-branch", "pod", "here-document", "after-end"],
)
def test_a_defer_line_that_perl_would_not_run_is_no_protection(fake_host, text):  # noqa: F811
    # As the only file: the line looks like the rule, but it is not one.
    own = write_conf(fake_host, "50-tos-jobs.conf", text)
    failed, _ = run_needrestart(fake_host, "--check")
    assert failed is not None and failed.returncode == 1
    assert f"unverified {own}" in failed.stderr, failed.stderr
    # The file is the step's own: it is put back as shipped, and then protects.
    assert run_needrestart(fake_host)[0] is None
    installed(fake_host)
    # In another file the same text stays unverified: the step fails.
    other = write_conf(fake_host, "40-other.conf", text)
    failed, _ = run_needrestart(fake_host, "--check")
    assert failed is not None and f"unverified {other}" in failed.stderr


def test_a_configuration_file_is_read_and_never_run(fake_host, tmp_path):  # noqa: F811
    # The files are Perl. The check reads them as text: code in one has no
    # effect, and makes the result unverified.
    marker = tmp_path / "ran"
    write_conf(fake_host, "50-tos-jobs.conf", CONF.read_text())
    other = write_conf(
        fake_host,
        "60-local.conf",
        f"open(my $fh, '>', '{marker}') or die; print $fh 'ran'; close($fh);\nsystem('touch', '{marker}');\n",
    )
    failed, _ = run_needrestart(fake_host, "--check")
    assert failed is not None and f"unverified {other}:1" in failed.stderr
    assert run_needrestart(fake_host)[0] is not None
    assert not marker.exists()


def test_the_loader_loop_is_accepted_only_in_the_main_file(fake_host):  # noqa: F811
    write_conf(fake_host, "50-tos-jobs.conf", CONF.read_text())
    loop = DISTRIBUTION_CONF[DISTRIBUTION_CONF.index("if(-d q(") :]
    other = write_conf(fake_host, "60-loop.conf", loop)
    failed, _ = run_needrestart(fake_host, "--check")
    assert failed is not None and f"unverified {other}:1" in failed.stderr


def test_a_directory_named_like_a_configuration_file_is_unverified(fake_host):  # noqa: F811
    write_conf(fake_host, "50-tos-jobs.conf", CONF.read_text())
    directory = fake_host.prefix / "etc/needrestart/conf.d/70-directory.conf"
    directory.mkdir()
    failed, _ = run_needrestart(fake_host, "--check")
    assert failed is not None and f"unverified {directory}: cannot be read" in failed.stderr


def test_the_success_line_says_what_was_read(fake_host):  # noqa: F811
    assert run_needrestart(fake_host)[0] is None
    result = subprocess.run(
        ["bash", str(fake_host.prefix.parent / "bundle/scripts/install-node.sh"), "needrestart", "--check"],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "TOS_INSTALL_PREFIX": str(fake_host.prefix)},
    )
    assert result.returncode == 0, result.stderr
    assert "read as text, not run" in result.stdout and "every line in them is a plain setting" in result.stdout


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
