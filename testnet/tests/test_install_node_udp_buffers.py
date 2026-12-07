"""install-node.sh raises the kernel's UDP buffer ceilings before a node starts.

The node's QUIC server asks for 16 MiB socket buffers, and Linux silently caps
them at net.core.rmem_max and wmem_max (212,992 bytes by default). prepare,
binaries and activate write /etc/sysctl.d/90-udp-buffer.conf and apply it,
unless the limits are already high enough. Runs on the unprivileged fake host
of test_rpc_role.py: no root, no live host.
"""

import re
import stat
from pathlib import Path

import pytest
from test_rpc_role import FAKE_ID, FAKE_INSTALL, fake_host  # noqa: F401  (pytest fixtures)

TESTNET = Path(__file__).resolve().parents[1]
SCRIPT = TESTNET / "scripts" / "install-node.sh"
OPERATOR_MD = TESTNET / "OPERATOR.md"
INSTALLED = "etc/sysctl.d/90-udp-buffer.conf"
INSTALL = "sudo /opt/tos-testnet/scripts/install-node.sh"
RELEASE = '--release "$REL" --rev "$TOS_COMMIT"'
PREPARE = f"{INSTALL} prepare --role validator --public-ip <PUBLIC_IPV4> {RELEASE}"
BINARIES = f"{INSTALL} binaries --role validator {RELEASE}"
WANT = 33554432
CONTENT = f"net.core.rmem_max = {WANT}\nnet.core.wmem_max = {WANT}\n"
KEYS = ("net.core.rmem_max", "net.core.wmem_max")


def script_value() -> int:
    (value,) = re.findall(r"^UDP_BUFFER_BYTES=(\d+)$", SCRIPT.read_text(), re.M)
    return int(value)


def sysctl(fake_host, key):  # noqa: F811
    path = fake_host.sysctl / key
    return int(path.read_text()) if path.exists() else 212992


def set_sysctl(fake_host, key, value):  # noqa: F811
    fake_host.sysctl.mkdir(exist_ok=True)
    (fake_host.sysctl / key).write_text(f"{value}\n")


def ok(result):
    assert result is None, (result.args, result.stderr) if result else ""


def test_the_script_and_the_operator_guide_set_the_same_value():
    assert script_value() == WANT
    text = OPERATOR_MD.read_text()
    printed = re.search(r"printf '(net\.core\.rmem_max[^']*)'", text)
    assert printed, "OPERATOR.md section 2 step 5 prints the file"
    assert printed[1].replace("\\n", "\n") == CONTENT


@pytest.mark.parametrize("step", [PREPARE, BINARIES])
def test_a_step_raises_the_limits_and_writes_the_file(fake_host, step):  # noqa: F811
    ok(fake_host([step]))
    path = fake_host.prefix / INSTALLED
    assert path.read_text() == CONTENT
    assert stat.S_IMODE(path.stat().st_mode) == 0o644
    assert [sysctl(fake_host, k) for k in KEYS] == [WANT, WANT]
    assert f"sysctl -p {path}" in fake_host.log.read_text()


def test_higher_limits_are_left_alone(fake_host):  # noqa: F811
    for key in KEYS:
        set_sysctl(fake_host, key, 2 * WANT)
    ok(fake_host([PREPARE]))
    assert not (fake_host.prefix / INSTALLED).exists()
    assert [sysctl(fake_host, k) for k in KEYS] == [2 * WANT, 2 * WANT]
    assert "sysctl -p" not in fake_host.log.read_text()


@pytest.mark.parametrize("high", KEYS)
def test_one_low_limit_is_raised_and_the_higher_one_kept(fake_host, high):  # noqa: F811
    # Each limit becomes the larger of its value and WANT: the low one rises,
    # the one already above WANT keeps its value, in the system and in the file.
    low = next(k for k in KEYS if k != high)
    set_sysctl(fake_host, high, 2 * WANT)
    ok(fake_host([BINARIES]))
    assert sysctl(fake_host, high) == 2 * WANT
    assert sysctl(fake_host, low) == WANT
    values = {k: (2 * WANT if k == high else WANT) for k in KEYS}
    assert (fake_host.prefix / INSTALLED).read_text() == "".join(
        f"{k} = {values[k]}\n" for k in KEYS
    )


def test_the_standard_file_is_rewritten_to_keep_a_higher_limit(fake_host):  # noqa: F811
    # The installer's own standard file, under one limit raised elsewhere and the
    # other low: rewritten with the higher value kept, not refused, not lowered.
    path = fake_host.prefix / INSTALLED
    path.parent.mkdir(parents=True)
    path.write_text(CONTENT)
    set_sysctl(fake_host, "net.core.rmem_max", 2 * WANT)
    ok(fake_host([BINARIES]))
    assert sysctl(fake_host, "net.core.rmem_max") == 2 * WANT
    assert path.read_text() == f"net.core.rmem_max = {2 * WANT}\nnet.core.wmem_max = {WANT}\n"


def test_an_operators_own_file_is_never_overwritten(fake_host):  # noqa: F811
    # Limits below the value under a file with other content: refused, the file
    # kept as it was, before the step installs anything else of its own.
    path = fake_host.prefix / INSTALLED
    path.parent.mkdir(parents=True)
    path.write_text("net.core.rmem_max = 1048576\n")
    failed = fake_host([BINARIES])
    assert failed is not None and "exists with other content" in failed.stderr
    assert path.read_text() == "net.core.rmem_max = 1048576\n"
    assert sysctl(fake_host, "net.core.rmem_max") == 212992


def test_an_operators_own_file_with_high_enough_limits_is_accepted(fake_host):  # noqa: F811
    # For example rmem/wmem defaults and maxima all set to the value.
    path = fake_host.prefix / INSTALLED
    path.parent.mkdir(parents=True)
    own = CONTENT + f"net.core.rmem_default = {WANT}\nnet.core.wmem_default = {WANT}\n"
    path.write_text(own)
    for key in KEYS:
        set_sysctl(fake_host, key, WANT)
    ok(fake_host([BINARIES]))
    assert path.read_text() == own


def test_the_same_file_not_yet_applied_is_applied(fake_host):  # noqa: F811
    path = fake_host.prefix / INSTALLED
    path.parent.mkdir(parents=True)
    path.write_text(CONTENT)
    ok(fake_host([BINARIES]))
    assert [sysctl(fake_host, k) for k in KEYS] == [WANT, WANT]


def test_a_kernel_that_keeps_the_low_limit_is_refused(fake_host):  # noqa: F811
    # A container or a policy that ignores the write: the step stops instead of
    # starting a node on the small buffers.
    fake_host.sysctl.mkdir()
    (fake_host.sysctl / "readonly").touch()
    failed = fake_host([PREPARE])
    assert failed is not None
    assert "below 33554432" in failed.stderr
