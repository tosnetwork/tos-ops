"""The names a host's units, install tree and firewall table carry.

A host is a test network host unless its marker /etc/tos/network.env makes it
a mainnet host (host-naming.sh, host_naming.py). These tests keep four things:

- a host without a marker is installed exactly as before the marker existed
  (a recorded trace of the installer, see GOLDEN);
- a mainnet host gets the mainnet names everywhere, from its own unit files;
- the marker is read strictly, and alike by the shell reader, the Python
  reader and check-host-disk.py's own;
- a host that mixes the two kinds, and a test network tool on a mainnet host,
  are refused.

Everything runs on the unprivileged fake hosts of test_rpc_role.py and its
neighbours: no root, no systemd, no live host.

    python ops/tests/test_host_naming.py OPS_TREE

prints the trace of the installer in OPS_TREE (an ops/ directory), the
way GOLDEN was recorded from the revision this change started from.
"""

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import host_naming  # noqa: E402
import test_disable_elections  # noqa: E402
import test_upgrade_node  # noqa: E402
import tos_lib as lib  # noqa: E402
from test_rpc_role import build_fake_host, documented_steps  # noqa: E402
from test_tos_lib import mainnet_profile  # noqa: E402

REPO = SCRIPTS.parents[1]
TESTNET_UNITS = SCRIPTS.parent / "systemd" / "testnet"
MAINNET_UNITS = REPO / "ops" / "systemd"
GOLDEN = Path(__file__).resolve().parent / "data" / "host-naming-testnet-trace.json"
HELPER = SCRIPTS / "host-naming.sh"
ROLES = ("validator", "fullnode", "dht", "elections", "wallet-index", "rpc")
MAINNET_MARKER = (
    "TOS_NETWORK_KIND=mainnet\n"
    "TOS_UNIT_PREFIX=tos-\n"
    "TOS_INSTALL_ROOT=/opt/tos\n"
    "TOS_PROFILE=/opt/tos/network/profile.json\n"
)
TESTNET_MARKER = (
    "TOS_NETWORK_KIND=testnet\n"
    "TOS_UNIT_PREFIX=tos-testnet-\n"
    "TOS_INSTALL_ROOT=/opt/tos-testnet\n"
    "TOS_PROFILE=/opt/tos-testnet/network/profile.json\n"
)

pytestmark = pytest.mark.skipif(
    os.geteuid() == 0, reason="TOS_INSTALL_PREFIX refuses to run as root"
)


def load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_host_disk = load("check_host_disk_naming", "check-host-disk.py")

# ---------------------------------------------------------------- the installer's trace

INSTALL = "sudo /opt/tos-testnet/scripts/install-node.sh"
RELEASE = '--release "$REL" --rev "$TOS_COMMIT"'
ACTIVATE = "--global-config <GLOBAL_CONFIG_JSON> --sha256 <PUBLISHED_SHA256>"
GENESIS = "--genesis <PUBLISHED_GENESIS_DIRECTORY>"
RESOURCES = "--cache-bytes 268435456 --memory-max 2400M --memory-high 2200M"


def scenarios() -> dict[str, list[str]]:
    """Every role's prepare and activate, as the guides give them."""
    return {
        "validator": [
            f"{INSTALL} prepare --role validator --public-ip <PUBLIC_IPV4> {RELEASE}",
            f"{INSTALL} activate --role validator {ACTIVATE} {GENESIS}"
            f" --validator-id {'1' * 64} {RESOURCES}",
        ],
        "fullnode-rpc": documented_steps(),
        "fullnode-no-start": [
            f"{INSTALL} prepare --role fullnode --public-ip <PUBLIC_IPV4> {RELEASE}",
            f"{INSTALL} activate --role fullnode {ACTIVATE} {GENESIS} --no-start",
        ],
    }


# Files whose bytes are random keys or name the scratch directory.
VOLATILE = ("etc/tos/rpc-liteservers.json",)


def normalised(text: str, tmp: Path) -> str:
    text = text.replace(str(tmp), "<TMP>")
    text = re.sub(r"/tmp/(tmp\.|tos-pool-)[A-Za-z0-9_]+", "<MKTEMP>", text)
    return re.sub(r"\.rpc-liteservers\.[A-Za-z0-9]+", ".rpc-liteservers.<MKTEMP>", text)


def run_steps(host, steps: list[str], tmp: Path) -> list[str]:
    """Run the steps; each one's exit status and what it printed."""
    output = []
    for step in steps:
        for placeholder, value in host.values.items():
            step = step.replace(placeholder, value)
        assert "<" not in step and "$" not in step, step
        result = subprocess.run(step.split(), capture_output=True, text=True, env=host.env)
        output.append(
            f"exit {result.returncode}\n" + normalised(result.stdout + result.stderr, tmp)
        )
    return output


def host_files(prefix: Path) -> dict[str, str]:
    """Every file the installer left under /etc and /usr/local/bin: its digest."""
    found = {}
    for top in ("etc", "usr/local/bin"):
        for path in sorted((prefix / top).rglob("*")):
            if path.is_file():
                name = str(path.relative_to(prefix))
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                found[name] = "(not compared)" if name in VOLATILE else digest
    return found


def fake_host_with_values(tmp: Path, source: Path = SCRIPTS.parent, mainnet: bool = False):
    host = build_fake_host(tmp, source)
    if mainnet:
        # A profile that loads as a mainnet profile, where the marker's default
        # names it.
        target = host.prefix / "opt/tos/network/profile.json"
        target.parent.mkdir(parents=True)
        target.write_text(json.dumps(mainnet_profile()))
    return host


def installer_trace(tmp: Path, source: Path = SCRIPTS.parent) -> dict:
    """What install-node.sh from `source` does on a host without a marker."""
    trace = {}
    for name, steps in scenarios().items():
        directory = tmp / name
        directory.mkdir()
        host = fake_host_with_values(directory, source)
        output = run_steps(host, steps, directory)
        trace[name] = {
            "output": output,
            "host_log": normalised(host.log.read_text(), directory).splitlines(),
            "files": host_files(host.prefix),
            "active": sorted(p.name for p in host.state.iterdir()),
        }
    return trace


def test_a_host_without_a_marker_is_installed_exactly_as_before(tmp_path):
    # GOLDEN is the trace of the installer before the marker existed: every
    # command it ran on the host, every line it printed, and the digest of
    # every file it left, for each role. The same steps today give the same.
    golden = json.loads(GOLDEN.read_text())
    trace = installer_trace(tmp_path)
    assert sorted(trace) == sorted(golden)
    for name in golden:
        for part in ("host_log", "files", "active", "output"):
            assert trace[name][part] == golden[name][part], (name, part)
    # The trace is not empty-handed: it holds the units by their names.
    files = golden["fullnode-rpc"]["files"]
    for role in ("fullnode", "wallet-index", "rpc"):
        assert f"etc/systemd/system/tos-testnet-{role}.service" in files
    assert "etc/tos/network.env" not in files
    resources = "etc/systemd/system/tos-testnet-validator.service.d/50-resources.conf"
    assert resources in golden["validator"]["files"]


def test_a_test_network_host_installs_the_shipped_unit_files_byte_for_byte(tmp_path):
    trace = installer_trace(tmp_path)
    seen = set()
    for name in trace:
        for path, digest in trace[name]["files"].items():
            if path.startswith("etc/systemd/system/") and path.endswith(".service"):
                shipped = TESTNET_UNITS / Path(path).name
                assert digest == hashlib.sha256(shipped.read_bytes()).hexdigest(), path
                seen.add(Path(path).name)
    assert seen == {
        f"tos-testnet-{r}.service" for r in ("validator", "fullnode", "wallet-index", "rpc")
    }


# ---------------------------------------------------------------- one set of unit files

# The only differences a mainnet unit or firewall file may have from the test
# network's. Written out here, not taken from the renderer, so that a change
# of the renderer's table has to be made twice to pass.
NAME_TOKENS = (
    ("/opt/tos-testnet", "/opt/tos"),
    ("tos-testnet-", "tos-"),
    ("table inet tos_testnet ", "table inet tos "),
    ("TOS public testnet ", "TOS "),
    ("a public testnet host", "a mainnet host"),
)
# What a rendered file may still say with "testnet" in it, in comments only:
# the names of two scripts and of the profile's directory in this repository
# (the same on every network) and the name of the notes a limit was decided in.
COMMENT_TOKENS = (
    "tos-operator.py",
    "tos-dht.py",
    "ops/network/profile.json",
    "public-testnet",
)
PAIRS = [
    (TESTNET_UNITS / f"tos-testnet-{role}.service", MAINNET_UNITS / f"tos-{role}.service")
    for role in ROLES
] + [
    (
        SCRIPTS.parent / "firewall" / "testnet" / "tos-testnet.nft",
        REPO / "ops" / "firewall" / "tos.nft",
    )
]


# The names rewritten, in this order, when a test network file is rendered for
# a mainnet host. Nothing else of a file changes.
RENDER_TOKENS = (
    (host_naming.TESTNET.install_root, host_naming.MAINNET.install_root),
    (host_naming.TESTNET.unit_prefix, host_naming.MAINNET.unit_prefix),
    (
        f"table inet {host_naming.TESTNET.nft_table} ",
        f"table inet {host_naming.MAINNET.nft_table} ",
    ),
    ("TOS public testnet ", "TOS "),
    ("a public testnet host", "a mainnet host"),
)
# Exactly one of these names what the file is; a file without it is not a
# template this renders.
_RENDER_ANCHORS = (
    "\nDescription=TOS public testnet ",
    f"\ntable inet {host_naming.TESTNET.nft_table} {{\n",
)


def render(text: str) -> str:
    """A test network unit or firewall file with the mainnet names, or NamingError."""
    if sum(text.count(anchor) for anchor in _RENDER_ANCHORS) != 1:
        raise host_naming.NamingError(
            "not a test network unit or firewall file: it needs exactly one Description= "
            "of a public testnet service or one test network table"
        )
    for old, new in RENDER_TOKENS:
        text = text.replace(old, new)
    host_naming.check_mainnet(text, firewall="table inet tos {" in text)
    return text


def with_mainnet_names(line: str) -> str:
    for old, new in NAME_TOKENS:
        line = line.replace(old, new)
    return line


def assert_no_testnet_name(text: str, where: str) -> None:
    """No line names a test network, but for the comment tokens above."""
    for number, line in enumerate(text.splitlines(), 1):
        rest = line
        if line.lstrip().startswith("#"):
            for token in COMMENT_TOKENS:
                rest = rest.replace(token, "")
        assert "testnet" not in rest.lower(), f"{where}:{number}: {line}"


@pytest.mark.parametrize("source,rendered", PAIRS, ids=lambda p: p.name)
def test_a_mainnet_file_is_the_test_network_file_with_only_the_names_rewritten(source, rendered):
    regenerate = f"update {rendered} and {source} together"
    ours, theirs = rendered.read_text(), source.read_text()
    # Line for line: the same line, or the same line with a name rewritten.
    assert len(ours.splitlines()) == len(theirs.splitlines()), regenerate
    for number, (mainnet, testnet) in enumerate(zip(ours.splitlines(), theirs.splitlines()), 1):
        assert mainnet == with_mainnet_names(testnet), f"{rendered.name}:{number}; {regenerate}"
    assert ours.endswith("\n") == theirs.endswith("\n")
    assert with_mainnet_names(source.read_bytes().decode()).encode() == rendered.read_bytes()
    assert render(theirs) == ours, regenerate
    assert_no_testnet_name(ours, rendered.name)
    assert ours != theirs


def test_every_unit_the_installers_set_up_has_its_mainnet_copy_and_nothing_else_does():
    assert sorted(p.name for p in MAINNET_UNITS.glob("*.service")) == sorted(
        f"tos-{role}.service" for role in ROLES
    )
    assert tuple(host_naming.UNIT_ROLES) == ROLES
    assert RENDER_TOKENS == NAME_TOKENS
    assert set(host_naming.MAINNET_COMMENTS) == {
        line
        for _, shipped in PAIRS
        for line in shipped.read_text().splitlines()
        if "testnet" in line.lower()
    }
    helper = HELPER.read_text()
    assert f"NAMING_UNIT_ROLES=({' '.join(ROLES)})\n" in helper


def unit_references(text: str) -> set[str]:
    """Every unit a unit file names in a directive (not in a comment)."""
    found = set()
    for line in text.splitlines():
        if not line.lstrip().startswith("#"):
            found.update(re.findall(r"\btos-[a-z-]+\.service\b", line))
    return found


def test_mainnet_units_refer_only_to_mainnet_units_and_the_mainnet_tree():
    names = {f"tos-{role}.service" for role in ROLES}
    referenced = set()
    for _, rendered in PAIRS[:-1]:
        text = rendered.read_text()
        referenced |= unit_references(text)
        assert unit_references(text) <= names, rendered.name
        documentation = re.findall(r"(?m)^Documentation=(.*)$", text)
        assert len(documentation) == 1 and documentation[0].startswith("file:///opt/tos/")
        for line in text.splitlines():
            if line.startswith(("ExecStart=", "ExecCondition=", "ExecStartPre=")):
                assert "/opt/tos-testnet" not in line and "tos-testnet-" not in line
    # The references that exist on the test network exist here too.
    assert referenced == {
        "tos-validator.service",
        "tos-fullnode.service",
        "tos-wallet-index.service",
    }
    nft = PAIRS[-1][1].read_text()
    assert re.findall(r"(?m)^table inet (\S+) \{$", nft) == ["tos"]


@pytest.mark.parametrize(
    "change,refusal",
    [
        (
            ("ExecStart=/usr/local/bin/", "ExecStart=/opt/testnet/bin/"),
            "still names a test network",
        ),
        (("User=tos\n", "User=tos\nEnvironment=NETWORK=Testnet\n"), "still names a test network"),
        (("[Service]\n", "[Service]\n# see the testnet runbook\n"), "still names a test network"),
        (("Description=TOS public testnet ", "Description=TOS "), "not a test network unit"),
    ],
)
def test_render_refuses_a_file_it_cannot_rename_completely(change, refusal):
    text = (TESTNET_UNITS / "tos-testnet-validator.service").read_text()
    assert text.count(change[0]) >= 1
    with pytest.raises(host_naming.NamingError, match=refusal):
        render(text.replace(change[0], change[1], 1))
    # The control: the file as shipped renders.
    assert "tos-testnet" not in render(text)


def test_check_through_the_command_line_fails_closed(tmp_path):
    bad = tmp_path / "unit.service"
    bad.write_text("[Unit]\nDescription=something else\n")
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "host_naming.py"), "check", str(bad)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1 and result.stdout == ""
    assert "expected a mainnet unit Description=" in result.stderr


# ---------------------------------------------------------------- reading the marker


def shell_reader(prefix: Path) -> subprocess.CompletedProcess:
    """load_host_naming from host-naming.sh under the test prefix."""
    script = (
        'die() { echo "refused: $*" >&2; exit 1; }\n'
        f'. "{HELPER}"\n'
        "load_host_naming\n"
        'echo "$TOS_NETWORK_KIND|$TOS_UNIT_PREFIX|$TOS_INSTALL_ROOT|$TOS_NFT_TABLE|$TOS_PROFILE|$TOS_PROFILE_FILE"\n'
    )
    return subprocess.run(
        ["bash", "-euo", "pipefail", "-c", script],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "TOS_INSTALL_PREFIX": str(prefix)},
    )


def python_reader(prefix: Path, monkeypatch) -> host_naming.Naming:
    monkeypatch.setenv("TOS_INSTALL_PREFIX", str(prefix))
    return host_naming.load()


def write_marker(prefix: Path, text: str, mode: int = 0o644) -> Path:
    marker = prefix / "etc/tos/network.env"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(text)
    marker.chmod(mode)
    return marker


def readers_refuse(prefix: Path, monkeypatch) -> list[str]:
    """Each reader's refusal of the marker under prefix; fails if one accepts it."""
    shell = shell_reader(prefix)
    assert shell.returncode == 1 and shell.stdout == "", shell.stdout
    assert shell.stderr.startswith("refused: "), shell.stderr
    with pytest.raises(host_naming.NamingError) as python:
        python_reader(prefix, monkeypatch)
    with pytest.raises(ValueError) as probe:
        check_host_disk.validator_unit(str(prefix / "etc/tos/network.env"), os.getuid())
    return [shell.stderr, str(python.value), str(probe.value)]


def test_without_a_marker_every_reader_gives_the_test_network_names(tmp_path, monkeypatch):
    shell = shell_reader(tmp_path)
    assert shell.returncode == 0, shell.stderr
    assert shell.stdout == "testnet|tos-testnet-|/opt/tos-testnet|tos_testnet||\n"
    naming = python_reader(tmp_path, monkeypatch)
    assert naming == host_naming.TESTNET and naming.profile is None
    assert naming.validator_unit == "tos-testnet-validator.service"
    assert naming.elections_unit == "tos-testnet-elections.service"
    assert naming.scripts == "/opt/tos-testnet/scripts"
    missing = str(tmp_path / "etc/tos/network.env")
    assert check_host_disk.validator_unit(missing, os.getuid()) == "tos-testnet-validator"


@pytest.mark.parametrize(
    "text,names",
    [
        (MAINNET_MARKER, "mainnet|tos-|/opt/tos|tos|/opt/tos/network/profile.json"),
        (
            TESTNET_MARKER,
            "testnet|tos-testnet-|/opt/tos-testnet|tos_testnet|/opt/tos-testnet/network/profile.json",
        ),
        # Any order, and a last line without its newline.
        (
            "".join(reversed(MAINNET_MARKER.splitlines(keepends=True))).rstrip("\n"),
            "mainnet|tos-|/opt/tos|tos|/opt/tos/network/profile.json",
        ),
        (
            MAINNET_MARKER.replace("/opt/tos/network/profile.json", "/etc/tos/profile-1.json"),
            "mainnet|tos-|/opt/tos|tos|/etc/tos/profile-1.json",
        ),
    ],
)
def test_a_good_marker_reads_the_same_in_every_reader(tmp_path, monkeypatch, text, names):
    write_marker(tmp_path, text)
    shell = shell_reader(tmp_path)
    assert shell.returncode == 0, shell.stderr
    kind, prefix, root, table, profile = names.split("|")
    assert shell.stdout == f"{names}|{tmp_path}{profile}\n"
    naming = python_reader(tmp_path, monkeypatch)
    assert (naming.kind, naming.unit_prefix, naming.install_root, naming.nft_table) == (
        kind,
        prefix,
        root,
        table,
    )
    assert naming.profile == profile
    assert host_naming.parse_marker(text) == naming
    unit = check_host_disk.validator_unit(str(tmp_path / "etc/tos/network.env"), os.getuid())
    assert unit == f"{prefix}validator"


def test_the_installer_writes_exactly_the_marker_the_readers_accept():
    assert host_naming.marker_text(
        host_naming.for_kind("mainnet", "/opt/tos/network/profile.json")
    ) == (MAINNET_MARKER)
    assert host_naming.MAINNET.unit("validator") == "tos-validator.service"
    assert check_host_disk.KIND_NAMES == {
        naming.kind: (naming.unit_prefix, naming.install_root)
        for naming in (host_naming.TESTNET, host_naming.MAINNET)
    }
    assert check_host_disk.MARKER == host_naming.MARKER
    assert check_host_disk.MARKER_KEYS == host_naming.MARKER_KEYS


BAD_MARKERS = {
    "unknown key": MAINNET_MARKER + "TOS_EXTRA=1\n",
    "lower-case key": MAINNET_MARKER + "path=/usr/bin\n",
    "missing key": MAINNET_MARKER.replace("TOS_INSTALL_ROOT=/opt/tos\n", ""),
    "missing profile": MAINNET_MARKER.replace("TOS_PROFILE=/opt/tos/network/profile.json\n", ""),
    "repeated key": MAINNET_MARKER + "TOS_NETWORK_KIND=mainnet\n",
    "empty file": "",
    "blank line": MAINNET_MARKER + "\n",
    "comment line": "# the network\n" + MAINNET_MARKER,
    "export": MAINNET_MARKER.replace("TOS_NETWORK_KIND", "export TOS_NETWORK_KIND"),
    "quoted value": MAINNET_MARKER.replace("=mainnet", '="mainnet"'),
    "carriage returns": MAINNET_MARKER.replace("\n", "\r\n"),
    "not plain text": MAINNET_MARKER.replace("profile.json", "profil\u00e9.json"),
    "command substitution": MAINNET_MARKER.replace("=mainnet", "=$(id)"),
    "backticks": MAINNET_MARKER.replace("=/opt/tos\n", "=`id`\n"),
    "a second command": MAINNET_MARKER.replace("=/opt/tos\n", "=/opt/tos; id\n"),
    "a space in a value": MAINNET_MARKER.replace("profile.json", "profile 1.json"),
    "another kind": MAINNET_MARKER.replace("=mainnet", "=devnet"),
    "empty kind": MAINNET_MARKER.replace("=mainnet", "="),
    "mainnet with the testnet prefix": MAINNET_MARKER.replace("=tos-\n", "=tos-testnet-\n"),
    "mainnet with the testnet root": MAINNET_MARKER.replace("=/opt/tos\n", "=/opt/tos-testnet\n"),
    "mainnet with another prefix": MAINNET_MARKER.replace("=tos-\n", "=tos-main-\n"),
    "mainnet with another root": MAINNET_MARKER.replace("=/opt/tos\n", "=/srv/tos\n"),
    "testnet with the mainnet prefix": TESTNET_MARKER.replace("=tos-testnet-\n", "=tos-\n"),
    "testnet with the mainnet root": TESTNET_MARKER.replace("=/opt/tos-testnet\n", "=/opt/tos\n"),
    "relative profile": MAINNET_MARKER.replace("=/opt/tos/network/", "=network/"),
    "profile climbing out": MAINNET_MARKER.replace("/network/", "/../etc/"),
    "profile with an empty component": MAINNET_MARKER.replace("/network/", "//"),
    "profile that is a directory": MAINNET_MARKER.replace("profile.json", ""),
    "empty profile": MAINNET_MARKER.replace("/opt/tos/network/profile.json", ""),
}


@pytest.mark.parametrize("case", sorted(BAD_MARKERS))
def test_a_bad_marker_is_refused_by_every_reader(tmp_path, monkeypatch, case):
    write_marker(tmp_path, BAD_MARKERS[case])
    readers_refuse(tmp_path, monkeypatch)
    with pytest.raises(host_naming.NamingError):
        host_naming.parse_marker(BAD_MARKERS[case])


def test_a_marker_is_never_executed(tmp_path, monkeypatch):
    witness = tmp_path / "ran"
    for value in (f"$(touch {witness})", f"`touch {witness}`", f"x; touch {witness}"):
        write_marker(tmp_path, MAINNET_MARKER.replace("=/opt/tos\n", f"={value}\n"))
        readers_refuse(tmp_path, monkeypatch)
    assert not witness.exists()


@pytest.mark.parametrize("mode", [0o666, 0o664, 0o646, 0o622])
def test_a_marker_others_may_write_is_refused(tmp_path, monkeypatch, mode):
    write_marker(tmp_path, MAINNET_MARKER, mode)
    refusals = readers_refuse(tmp_path, monkeypatch)
    assert "writable by group or others" in refusals[0]
    assert "writable by group or others" in refusals[1]
    # The control: the same text, writable by its owner only, is accepted.
    write_marker(tmp_path, MAINNET_MARKER, 0o600)
    assert shell_reader(tmp_path).returncode == 0
    assert python_reader(tmp_path, monkeypatch).kind == "mainnet"


def test_a_marker_that_is_a_link_or_a_directory_is_refused(tmp_path, monkeypatch):
    real = tmp_path / "elsewhere.env"
    real.write_text(MAINNET_MARKER)
    marker = tmp_path / "etc/tos/network.env"
    marker.parent.mkdir(parents=True)
    marker.symlink_to(real)
    assert "not a regular file" in readers_refuse(tmp_path, monkeypatch)[0]
    marker.unlink()
    marker.mkdir()
    assert "not a regular file" in readers_refuse(tmp_path, monkeypatch)[0]
    # A link to nothing is still a marker someone put there, not an absent one.
    marker.rmdir()
    marker.symlink_to(tmp_path / "missing")
    readers_refuse(tmp_path, monkeypatch)


def test_only_root_owns_a_trusted_marker(tmp_path):
    regular = 0o100644
    host_naming.check_marker_stat(0, regular)
    with pytest.raises(host_naming.NamingError, match="owned by uid 1000, not root"):
        host_naming.check_marker_stat(1000, regular)
    # Under the test prefix the invoking user's own file counts, nobody else's.
    host_naming.check_marker_stat(1000, regular, test_uid=1000)
    with pytest.raises(host_naming.NamingError, match="owned by uid 1001"):
        host_naming.check_marker_stat(1001, regular, test_uid=1000)

    def trusted(owner: str, prefix: str, user: str) -> bool:
        script = f'. "{HELPER}"; naming_owner_trusted "$1" "$2" "$3"'
        return subprocess.run(["bash", "-c", script, "-", owner, prefix, user]).returncode == 0

    assert trusted("0", "", "1000")
    assert not trusted("1000", "", "1000")
    assert trusted("1000", "/scratch", "1000")
    assert not trusted("1001", "/scratch", "1000")
    # check-host-disk.py's own reader: a marker of any other owner is refused.
    marker = write_marker(tmp_path, MAINNET_MARKER)
    assert check_host_disk.validator_unit(str(marker), os.getuid()) == "tos-validator"
    with pytest.raises(ValueError, match="not a regular file only root may write"):
        check_host_disk.validator_unit(str(marker), os.getuid() + 1)


def test_the_shell_reader_reports_through_the_callers_die_or_its_own(tmp_path):
    write_marker(tmp_path, MAINNET_MARKER + "TOS_EXTRA=1\n")
    script = f'. "{HELPER}"; load_host_naming; echo reached'
    result = subprocess.run(
        ["bash", "-c", script],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "TOS_INSTALL_PREFIX": str(tmp_path)},
    )
    assert result.returncode == 1 and "reached" not in result.stdout
    assert result.stderr.startswith("host-naming: ") and "unknown key TOS_EXTRA" in result.stderr


def test_the_test_prefix_is_refused_as_root(monkeypatch, tmp_path):
    monkeypatch.setenv("TOS_INSTALL_PREFIX", str(tmp_path))
    monkeypatch.setattr(host_naming.os, "geteuid", lambda: 0)
    with pytest.raises(host_naming.NamingError, match="for unprivileged tests only"):
        host_naming.load()
    if shutil.which("unshare") is None:
        return
    probe = subprocess.run(
        ["unshare", "--user", "--map-root-user", "/usr/bin/id", "-u"],
        capture_output=True,
        text=True,
    )
    if probe.returncode != 0 or probe.stdout.strip() != "0":
        return
    script = f'. "{HELPER}"; load_host_naming; echo reached'
    result = subprocess.run(
        ["unshare", "--user", "--map-root-user", "bash", "-c", script],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "TOS_INSTALL_PREFIX": str(tmp_path)},
    )
    assert result.returncode == 1 and "for unprivileged tests only" in result.stderr


def test_a_marker_read_through_a_shell_on_the_host(tmp_path):
    assert host_naming.from_probe("") == host_naming.TESTNET
    regular, loose = f"{0o100644:x}", f"{0o100666:x}"
    assert host_naming.from_probe(f"0 {regular}\n{MAINNET_MARKER}").kind == "mainnet"
    for output, refusal in (
        (f"1000 {regular}\n{MAINNET_MARKER}", "owned by uid 1000, not root"),
        (f"0 {loose}\n{MAINNET_MARKER}", "writable by group or others"),
        (f"0 {0o120777:x}\n{MAINNET_MARKER}", "not a regular file"),
        (f"0 {regular}\n{MAINNET_MARKER}TOS_EXTRA=1\n", "unknown key"),
        (f"0 {regular}\n", "lacks TOS_NETWORK_KIND"),
        (MAINNET_MARKER, "could not be examined"),
    ):
        with pytest.raises(host_naming.NamingError, match=refusal):
            host_naming.from_probe(output)
    # The command prints what from_probe reads: owner and raw mode, then the text.
    marker = tmp_path / "network.env"
    marker.write_text(MAINNET_MARKER)
    marker.chmod(0o644)
    command = host_naming.PROBE_COMMAND.replace(host_naming.MARKER, str(marker))
    output = subprocess.run(["bash", "-c", command], capture_output=True, text=True, check=True)
    assert output.stdout == f"{os.getuid()} {regular}\n{MAINNET_MARKER}"
    absent = host_naming.PROBE_COMMAND.replace(host_naming.MARKER, str(tmp_path / "none"))
    assert subprocess.run(["bash", "-c", absent], capture_output=True, text=True).stdout == ""


# ---------------------------------------------------------------- a mainnet host


def mainnet(step: str) -> str:
    return step.replace(" prepare ", " prepare --network mainnet ")


def ok(result) -> None:
    assert result is None, (result.args, result.stdout, result.stderr) if result else ""


def test_prepare_writes_the_marker_and_installs_a_validator_under_the_mainnet_names(tmp_path):
    host = fake_host_with_values(tmp_path, mainnet=True)
    prepare, activate = scenarios()["validator"]
    ok(host([mainnet(prepare)]))
    marker = host.prefix / "etc/tos/network.env"
    assert marker.read_text() == MAINNET_MARKER
    assert marker.stat().st_mode & 0o777 == 0o644
    # The firewall example, with the mainnet table.
    nft = (host.prefix / "etc/tos/tos.nft").read_text()
    assert nft == (REPO / "ops/firewall/tos.nft").read_text()
    assert "table inet tos {" in nft
    # The marker decides from here: activate takes no --network.
    ok(host([activate]))
    units = host.prefix / "etc/systemd/system"
    assert sorted(p.name for p in units.iterdir()) == [
        "tos-validator.service",
        "tos-validator.service.d",
    ]
    assert (units / "tos-validator.service").read_text() == (
        MAINNET_UNITS / "tos-validator.service"
    ).read_text()
    record = json.loads((host.prefix / "etc/tos/validator-resources.json").read_text())
    assert record["unit"] == "tos-validator.service"
    assert record["drop_in"] == "tos-validator.service.d/50-resources.conf"
    assert (units / "tos-validator.service.d/50-resources.conf").is_file()
    assert [p.name for p in host.state.iterdir()] == ["tos-validator"]
    log = host.log.read_text()
    assert "systemctl enable --now tos-validator.service" in log.splitlines()
    assert "testnet-" not in "\n".join(x for x in log.splitlines() if x.startswith("systemctl "))


@pytest.mark.parametrize("role", ["dht", "elections"])
def test_mainnet_dht_and_elections_install_the_shipped_unit(tmp_path, role):
    host = fake_host_with_values(tmp_path, mainnet=True)
    write_marker(host.prefix, MAINNET_MARKER)
    if role == "dht":
        db = host.prefix / "var/lib/tos/dht"
        db.mkdir(parents=True)
        (db / "config.json").write_text("{}")
        ok(host([f"{INSTALL} activate --role dht {ACTIVATE}"]))
    else:
        result = install_elections_unit(host, tmp_path)
        assert result.returncode == 0, result.stderr
    unit = f"tos-{role}.service"
    installed = host.prefix / "etc/systemd/system" / unit
    assert installed.read_bytes() == (MAINNET_UNITS / unit).read_bytes()


def test_a_mainnet_full_node_with_the_rpc_role_gets_its_three_units(tmp_path):
    host = fake_host_with_values(tmp_path, mainnet=True)
    ok(host([mainnet(step) for step in documented_steps()]))
    assert (host.prefix / "etc/tos/network.env").read_text() == MAINNET_MARKER
    names = ["tos-fullnode.service", "tos-rpc.service", "tos-wallet-index.service"]
    units = host.prefix / "etc/systemd/system"
    assert sorted(p.name for p in units.iterdir()) == names
    for name in names:
        assert (units / name).read_text() == (MAINNET_UNITS / name).read_text()
    started = [
        line.split()[-1]
        for line in host.log.read_text().splitlines()
        if line.startswith("systemctl enable --now")
    ]
    assert started == ["tos-fullnode.service", "tos-wallet-index.service", "tos-rpc.service"]
    assert sorted(p.name for p in host.state.iterdir()) == [
        "tos-fullnode",
        "tos-rpc",
        "tos-wallet-index",
    ]


def test_nothing_a_mainnet_install_leaves_under_etc_names_a_test_network(tmp_path):
    for name, steps in scenarios().items():
        directory = tmp_path / name
        directory.mkdir()
        host = fake_host_with_values(directory, mainnet=True)
        ok(host([mainnet(step) for step in steps]))
        checked = 0
        for path in sorted((host.prefix / "etc").rglob("*")):
            assert "testnet" not in path.name.lower(), path
            if path.is_file():
                assert_no_testnet_name(path.read_text(), str(path.relative_to(host.prefix)))
                checked += 1
        assert checked >= 6, name
        # Nor does any service command the installer ran.
        for line in host.log.read_text().splitlines():
            if line.startswith("systemctl "):
                assert "testnet" not in line, line


def test_a_mainnet_host_reads_the_profile_its_marker_names(tmp_path):
    host = fake_host_with_values(tmp_path, mainnet=True)
    elsewhere = host.prefix / "etc/tos/profile.json"
    elsewhere.parent.mkdir(parents=True)
    shutil.copy(host.prefix / "opt/tos/network/profile.json", elsewhere)
    prepare, activate = scenarios()["fullnode-no-start"]
    ok(host([mainnet(prepare) + " --profile /etc/tos/profile.json"]))
    marker = (host.prefix / "etc/tos/network.env").read_text()
    assert marker == MAINNET_MARKER.replace(
        "/opt/tos/network/profile.json", "/etc/tos/profile.json"
    )
    # The marker is written once: another profile is refused, the same one is not.
    before = host.log.read_text()
    failed = host([mainnet(prepare) + " --profile /etc/tos/other.json"])
    assert failed is not None
    assert "names the profile /etc/tos/profile.json, not /etc/tos/other.json" in failed.stderr
    assert host.log.read_text() == before
    # A profile of the other kind where the marker points is refused by every step.
    profile = json.loads(elsewhere.read_text())
    profile["kind"] = "testnet"
    elsewhere.write_text(json.dumps(profile))
    failed = host([activate])
    assert failed is not None
    assert "describes a testnet network, but this is a mainnet host" in failed.stderr
    assert host.log.read_text() == before


@pytest.mark.parametrize(
    "arguments,refusal",
    [
        ("prepare --network mainnet --role validator", "describes a testnet network"),
        ("prepare --network devnet --role validator", "--network must be mainnet or testnet"),
        ("activate --network mainnet --role validator", "--network applies only to prepare"),
        ("binaries --network testnet --role validator", "--network applies only to prepare"),
        ("prepare --profile /etc/tos/p.json --role validator", "--profile applies only to prepare"),
        (
            "prepare --network mainnet --profile network/p.json --role validator",
            "--profile must be an absolute path",
        ),
    ],
)
def test_the_network_options_are_refused_before_any_change(tmp_path, arguments, refusal):
    # The bundle's own profile is a test network's, and no mainnet profile is
    # where a marker would point.
    host = fake_host_with_values(tmp_path)
    if "--profile network" not in arguments and "--network mainnet" in arguments:
        target = host.prefix / "opt/tos/network/profile.json"
        target.parent.mkdir(parents=True)
        shutil.copy(host.bundle / "network/profile.json", target)
    failed = host([f"{INSTALL} {arguments}"])
    assert failed is not None and refusal in failed.stderr, failed.stderr
    assert host.log.read_text() == ""
    assert not (host.prefix / "etc/tos/network.env").exists()


def test_a_mainnet_profile_is_refused_on_a_host_without_a_marker(tmp_path):
    host = fake_host_with_values(tmp_path)
    path = host.bundle / "network/profile.json"
    profile = json.loads(path.read_text())
    profile["kind"] = "mainnet"
    path.write_text(json.dumps(profile))
    prepare = scenarios()["validator"][0]
    failed = host([prepare])
    assert failed is not None
    assert "describes a mainnet network, but this is a testnet host" in failed.stderr
    assert host.log.read_text() == ""


def test_a_mainnet_host_has_no_standby(tmp_path):
    host = fake_host_with_values(tmp_path, mainnet=True)
    prepare, activate = scenarios()["validator"]
    ok(host([mainnet(prepare)]))
    before = host.log.read_text()
    failed = host([activate.replace(RESOURCES, "--standby")])
    assert failed is not None
    assert "--standby is refused on a mainnet host" in failed.stderr
    assert host.log.read_text() == before


# ---------------------------------------------------------------- a host is one or the other


def test_mainnet_is_refused_on_a_host_with_a_test_network_unit(tmp_path):
    host = fake_host_with_values(tmp_path, mainnet=True)
    (host.prefix / "etc/systemd/system/tos-testnet-alert-peer.service").write_text("[Unit]\n")
    failed = host([mainnet(scenarios()["validator"][0])])
    assert failed is not None
    assert "a mainnet host cannot carry the test network unit" in failed.stderr
    assert host.log.read_text() == ""
    assert not (host.prefix / "etc/tos/network.env").exists()


def test_mainnet_is_refused_on_a_host_with_a_test_network_install_tree(tmp_path):
    host = fake_host_with_values(tmp_path, mainnet=True)
    (host.prefix / "opt/tos-testnet").mkdir()
    failed = host([mainnet(scenarios()["validator"][0])])
    assert failed is not None
    assert "a mainnet host cannot carry the test network install tree" in failed.stderr
    assert host.log.read_text() == ""
    assert not (host.prefix / "etc/tos/network.env").exists()


def test_a_test_network_install_is_refused_on_a_mainnet_host(tmp_path):
    host = fake_host_with_values(tmp_path, mainnet=True)
    prepare = scenarios()["validator"][0]
    ok(host([mainnet(prepare)]))
    before = host.log.read_text()
    failed = host([prepare.replace(" prepare ", " prepare --network testnet ")])
    assert failed is not None
    assert "makes this a mainnet host; --network testnet is refused" in failed.stderr
    assert host.log.read_text() == before
    assert not list((host.prefix / "etc/systemd/system").glob("tos-testnet-*"))


@pytest.mark.parametrize("role", ROLES)
def test_a_mainnet_unit_on_a_host_marked_as_a_test_network_host_is_refused(
    tmp_path, monkeypatch, role
):
    host = fake_host_with_values(tmp_path)
    write_marker(host.prefix, TESTNET_MARKER.replace("/opt/tos-testnet/", f"{host.bundle}/"))
    assert shell_reader(host.prefix).returncode == 0
    (host.prefix / f"etc/systemd/system/tos-{role}.service").write_text("[Unit]\n")
    shell = shell_reader(host.prefix)
    assert shell.returncode == 1
    assert f"tos-{role}.service is a mainnet unit, but" in shell.stderr
    with pytest.raises(host_naming.NamingError, match="is a mainnet unit"):
        python_reader(host.prefix, monkeypatch)


def test_a_host_without_a_marker_is_not_searched_for_units_of_any_name(tmp_path, monkeypatch):
    # Unit files with plain names predate the marker on some hosts. Without a
    # marker nothing about them is read: the host is installed as before.
    host = fake_host_with_values(tmp_path)
    for role in ROLES:
        (host.prefix / f"etc/systemd/system/tos-{role}.service").write_text("[Unit]\n")
    (host.prefix / "opt/tos").mkdir(parents=True)
    assert shell_reader(host.prefix).stdout.startswith("testnet|tos-testnet-|")
    assert python_reader(host.prefix, monkeypatch) == host_naming.TESTNET
    ok(host(scenarios()["fullnode-no-start"]))
    golden = json.loads(GOLDEN.read_text())["fullnode-no-start"]
    assert normalised(host.log.read_text(), tmp_path).splitlines() == golden["host_log"]


def test_a_marker_that_contradicts_the_installed_units_is_refused_by_every_script(
    tmp_path, monkeypatch
):
    write_marker(tmp_path, MAINNET_MARKER)
    units = tmp_path / "etc/systemd/system"
    units.mkdir(parents=True)
    # The control: the marker alone is accepted.
    assert shell_reader(tmp_path).returncode == 0
    (units / "tos-testnet-validator.service").write_text("[Unit]\n")
    shell = shell_reader(tmp_path)
    assert shell.returncode == 1
    assert "a mainnet host cannot carry the test network unit" in shell.stderr
    with pytest.raises(host_naming.NamingError, match="cannot carry the test network unit"):
        python_reader(tmp_path, monkeypatch)
    env = {"PATH": f"{fake_root_id(tmp_path)}:/usr/bin:/bin", "TOS_INSTALL_PREFIX": str(tmp_path)}
    for script, arguments in (
        ("install-node.sh", ["binaries", "--role", "validator"]),
        ("upgrade-node.sh", ["swap", "--rev", "68" * 20]),
        ("upgrade-service-node.sh", ["check", "--rev", "68" * 20]),
        ("disable-elections.sh", ["--name", "node-7"]),
        ("enable-elections.sh", ["--name", "node-7"]),
        ("init-operator.sh", ["--name", "node-7", "--wallet-only"]),
        ("retire-host.sh", ["--confirm-zerostate", "AAAA"]),
        ("migrate-nonroot-services.sh", ["--role", "validator"]),
    ):
        result = subprocess.run(
            ["bash", str(SCRIPTS / script), *arguments], capture_output=True, text=True, env=env
        )
        assert result.returncode == 1, script
        assert "a mainnet host cannot carry the test network unit" in result.stderr, (
            script,
            result.stderr,
        )
    # The tree alone is as much a contradiction as a unit.
    (units / "tos-testnet-validator.service").unlink()
    (tmp_path / "opt/tos-testnet").mkdir(parents=True)
    shell = shell_reader(tmp_path)
    assert shell.returncode == 1 and "test network install tree" in shell.stderr
    with pytest.raises(host_naming.NamingError, match="test network install tree"):
        python_reader(tmp_path, monkeypatch)


# ---------------------------------------------------------------- test network tools


def fake_root_id(tmp_path: Path) -> Path:
    """A directory whose `id -u` answers 0, for the scripts' root check."""
    fakebin = tmp_path / "fake-root"
    fakebin.mkdir(exist_ok=True)
    (fakebin / "id").write_text('#!/bin/sh\n[ "$1" = -u ] && echo 0\nexit 0\n')
    (fakebin / "id").chmod(0o755)
    return fakebin


@pytest.mark.parametrize(
    "script,arguments,next_check",
    [
        ("retire-host.sh", [], "--confirm-zerostate ROOT_HASH_BASE64 is required"),
        ("migrate-nonroot-services.sh", ["--role", "none"], "--role must be validator or dht"),
        ("rehearse-loopback.sh", [], "set TOS_ROOT to a tos checkout"),
    ],
)
def test_a_test_network_tool_refuses_on_a_mainnet_host(tmp_path, script, arguments, next_check):
    env = {"PATH": f"{fake_root_id(tmp_path)}:/usr/bin:/bin", "TOS_INSTALL_PREFIX": str(tmp_path)}
    command = ["bash", str(SCRIPTS / script), *arguments]
    # The control: on a host without a marker it goes on to its own next check.
    result = subprocess.run(command, capture_output=True, text=True, env=env)
    assert result.returncode == 1 and next_check in result.stderr, result.stderr
    assert "refused on a mainnet host" not in result.stderr
    write_marker(tmp_path, MAINNET_MARKER)
    result = subprocess.run(command, capture_output=True, text=True, env=env)
    assert result.returncode == 1
    assert "refused on a mainnet host" in result.stderr, result.stderr
    assert next_check not in result.stderr


def test_the_refusal_comes_before_a_test_network_tool_reads_or_changes_anything():
    for script in ("retire-host.sh", "migrate-nonroot-services.sh", "rehearse-loopback.sh"):
        lines = [
            line
            for line in (SCRIPTS / script).read_text().splitlines()
            if line and not line.lstrip().startswith("#")
        ]
        refusal = next(i for i, x in enumerate(lines) if x.startswith("naming_refuse_mainnet "))
        before = "\n".join(lines[:refusal])
        for change in ("rm -", "mkdir", "systemctl ", "userdel", "chown", "install ", "/etc/tos/"):
            assert change not in before, (script, change)


def test_remove_old_builds_removes_the_old_copy_of_this_hosts_tree_only(tmp_path):
    keep = "4b4892b8d94e33fcb9699a9fd9b8032c12efdfd0"

    def cleanup(root: Path, marker: str | None):
        (root / f"build/release-{keep}").mkdir(parents=True)
        for name in ("tos.old", "tos-testnet.old", "tos", "tos-testnet.prev-1"):
            (root / "opt" / name).mkdir(parents=True)
        if marker:
            # A mainnet host has no test network tree beside its own.
            write_marker(root, marker)
            shutil.rmtree(root / "opt/tos-testnet.prev-1")
        env = {
            "PATH": "/usr/bin:/bin",
            "REMOVE_OLD_BUILDS_TEST": "1",
            "TOS_BUILD_ROOT": str(root / "build"),
            "TOS_OPT_ROOT": str(root / "opt"),
            "TOS_INSTALL_PREFIX": str(root),
        }
        result = subprocess.run(
            ["bash", str(SCRIPTS / "remove-old-builds.sh"), "--keep", keep],
            capture_output=True,
            text=True,
            env=env,
        )
        assert result.returncode == 0, result.stderr
        return sorted(p.name for p in (root / "opt").iterdir())

    assert cleanup(tmp_path / "testnet", None) == ["tos", "tos-testnet.prev-1", "tos.old"]
    assert cleanup(tmp_path / "mainnet", MAINNET_MARKER) == ["tos", "tos-testnet.old"]


# ---------------------------------------------------------------- the other scripts on a mainnet host


def test_upgrade_node_swaps_the_mainnet_units(tmp_path):
    host = test_upgrade_node.Host(tmp_path, units=("tos-validator", "tos-elections"))
    write_marker(host.prefix, MAINNET_MARKER)
    result = host("swap", "--rev", test_upgrade_node.REV)
    assert result.returncode == 0, result.stderr
    steps = [
        line
        for line in host.log().splitlines()
        if line.startswith(("systemctl stop", "systemctl start"))
    ]
    assert steps == [
        "systemctl stop tos-elections.service tos-validator.service",
        "systemctl start tos-validator.service",
        "systemctl start tos-elections.service",
    ]
    assert host.active("tos-validator") and host.active("tos-elections")
    asked = set(re.findall(r"systemctl is-active (\S+)", host.log()))
    assert asked >= {"tos-fullnode", "tos-dht", "tos-wallet-index", "tos-rpc"}
    assert "testnet" not in host.log()
    assert "UPGRADE OK" in result.stdout


def test_upgrade_node_refuses_while_another_mainnet_node_service_runs(tmp_path):
    host = test_upgrade_node.Host(tmp_path, units=("tos-validator", "tos-elections"))
    write_marker(host.prefix, MAINNET_MARKER)
    (host.state / "active-tos-fullnode").touch()
    result = host("swap", "--rev", test_upgrade_node.REV)
    assert result.returncode == 1 and "tos-fullnode" in result.stderr
    assert host.untouched()


def test_disable_elections_restarts_the_mainnet_election_task(tmp_path):
    host = test_disable_elections.Host(tmp_path)
    write_marker(host.prefix, MAINNET_MARKER)
    result = host("--name", "node-7")
    assert result.returncode == 0, result.stderr
    lines = host.lines()
    assert "systemctl restart tos-elections.service" in lines
    assert not any("testnet" in line for line in lines)
    assert "do not stop tos-elections or\n    tos-validator." in result.stdout
    # A failure names the mainnet units to keep running.
    failed = host("--name", "node-7", FAKE_RESTART_STATUS="1")
    assert failed.returncode == 1
    assert "Keep tos-elections and tos-validator running" in failed.stderr


def test_the_election_scripts_install_and_drive_the_hosts_unit():
    enable = (SCRIPTS / "enable-elections.sh").read_text()
    assert "UNIT=${TOS_UNIT_PREFIX}elections.service\n" in enable
    assert 'naming_check_file "$UNIT_SOURCE/$UNIT"' in enable
    assert (
        'install -m 0644 -o root -g root "$UNIT_SOURCE/$UNIT" "/etc/systemd/system/$UNIT"' in enable
    )
    for name in ("enable-elections.sh", "init-operator.sh"):
        text = (SCRIPTS / name).read_text()
        assert 'PROFILE=${TOS_PROFILE_FILE:-$PROFILE}\nnaming_check_profile "$PROFILE"\n' in text
    # No host script names a unit or the install tree by itself any more.
    for name in (
        "install-node.sh",
        "upgrade-node.sh",
        "upgrade-service-node.sh",
        "enable-elections.sh",
        "disable-elections.sh",
        "init-operator.sh",
        "retire-host.sh",
        "migrate-nonroot-services.sh",
        "remove-old-builds.sh",
    ):
        code = "\n".join(
            line
            for line in (SCRIPTS / name).read_text().splitlines()
            if not line.lstrip().startswith("#")
        )
        assert "tos-testnet" not in code and "tos_testnet" not in code, name
        assert "load_host_naming" in code, name
    for name in ("validator_host.py", "tos_lib.py", "tos-operator.py"):
        code = "\n".join(
            line
            for line in (SCRIPTS / name).read_text().splitlines()
            if not line.lstrip().startswith("#")
        )
        assert "tos-testnet-" not in code and "/opt/tos-testnet" not in code, name


def test_the_shell_helper_selects_the_hosts_unit(tmp_path):
    def unit_text(prefix: Path, unit: str) -> subprocess.CompletedProcess:
        script = (
            f'. "{HELPER}"; load_host_naming; naming_unit "elections"; '
            f'dir=$(naming_unit_dir "{MAINNET_UNITS}"); naming_check_file "$dir/{unit}"; '
            f'cat "$dir/{unit}"'
        )
        return subprocess.run(
            ["bash", "-euo", "pipefail", "-c", script],
            capture_output=True,
            text=True,
            env={"PATH": "/usr/bin:/bin", "TOS_INSTALL_PREFIX": str(prefix)},
        )

    shipped = (TESTNET_UNITS / "tos-testnet-elections.service").read_text()
    plain = unit_text(tmp_path / "none", "tos-testnet-elections.service")
    assert plain.returncode == 0 and plain.stdout == "tos-testnet-elections.service\n" + shipped
    write_marker(tmp_path, MAINNET_MARKER)
    rendered = unit_text(tmp_path, "tos-elections.service")
    assert rendered.returncode == 0, rendered.stderr
    assert (
        rendered.stdout
        == "tos-elections.service\n" + (MAINNET_UNITS / "tos-elections.service").read_text()
    )


def test_check_host_disk_reports_the_mainnet_validator_unit(tmp_path, monkeypatch, capsys):
    asked = []

    def run(argv, **kwargs):
        asked.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="ActiveState=active\n", stderr="")

    monkeypatch.setattr(check_host_disk.subprocess, "run", run)
    monkeypatch.setattr(check_host_disk, "clock_facts", lambda: {})
    db = tmp_path / "db"
    db.mkdir()
    argv = ["--db", str(db), "--min-free-gib", "0", "--rpc", "", "--metrics", ""]
    marker = write_marker(tmp_path, MAINNET_MARKER)

    def default_unit(path: Path, trusted: int) -> list[str]:
        asked.clear()
        monkeypatch.setattr(
            check_host_disk,
            "validator_unit",
            lambda: validator_unit(str(path), trusted),
        )
        status = check_host_disk.main(argv)
        report = json.loads(capsys.readouterr().out)
        return [status, report, [a[2] for a in asked if a[:2] == ["systemctl", "show"]]]

    validator_unit = check_host_disk.validator_unit
    status, report, units = default_unit(marker, os.getuid())
    assert status == 0 and units == ["tos-validator"] and report["unit_active"] == "active"
    status, report, units = default_unit(tmp_path / "none", os.getuid())
    assert status == 0 and units == ["tos-testnet-validator"]
    # A marker that cannot be trusted is a refusal, not a guess.
    status, report, units = default_unit(marker, os.getuid() + 1)
    assert status == 1 and units == [] and report["ok"] is False
    assert "not a regular file only root may write" in report["refused"]
    # An explicit --unit is taken as given.
    asked.clear()
    assert check_host_disk.main([*argv, "--unit", "other"]) == 0
    assert [a[2] for a in asked if a[:2] == ["systemctl", "show"]] == ["other"]


class RecordingHost:
    """A validator host that records its commands; `naming` as a host object carries it."""

    def __init__(self, naming=None, answers=()):
        if naming is not None:
            self.naming = naming
        self.commands, self.answers = [], dict(answers)

    def run(self, command, timeout=300):
        self.commands.append(command)
        for fragment, answer in self.answers.items():
            if fragment in command:
                return answer
        return ""


def test_the_host_steps_use_the_names_of_the_hosts_network():
    import validator_host as vh

    custody = f"post-quantum consensus custody: validator_id {'4f' * 32} key_id x\n"
    for naming, prefix, scripts in (
        (None, "tos-testnet-", "/opt/tos-testnet/scripts"),
        (host_naming.TESTNET, "tos-testnet-", "/opt/tos-testnet/scripts"),
        (host_naming.MAINNET, "tos-", "/opt/tos/scripts"),
    ):
        host = RecordingHost(naming, {"is-active": "inactive\n", "custody": custody})
        assert vh.names(host).scripts == scripts
        vh.require_stopped_elections(host)
        assert host.commands == [f"systemctl is-active {prefix}elections.service || true"]
        assert vh.node_staking_account(host) == "4f" * 32
        assert f"journalctl -u {prefix}validator -o cat" in host.commands[-1]
        running = RecordingHost(naming, {"is-active": "active\n"})
        with pytest.raises(lib.OpsError, match=f"{prefix}elections.service is running"):
            vh.require_stopped_elections(running)


def test_the_tools_read_the_profile_the_marker_names(tmp_path):
    def default_profile(prefix: Path) -> subprocess.CompletedProcess:
        code = (
            "import tos_lib as lib; print(lib.PROFILE_PATH); "
            "print(lib.network_kind(lib.load_profile()))"
        )
        return subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            cwd=SCRIPTS,
            env={"PATH": "/usr/bin:/bin", "TOS_INSTALL_PREFIX": str(prefix)},
        )

    plain = default_profile(tmp_path / "none")
    assert plain.returncode == 0, plain.stderr
    assert plain.stdout.splitlines() == [
        str(SCRIPTS.parent / "network" / "profile.json"),
        "testnet",
    ]
    write_marker(tmp_path, MAINNET_MARKER)
    profile = tmp_path / "opt/tos/network/profile.json"
    profile.parent.mkdir(parents=True)
    profile.write_text(json.dumps(mainnet_profile()))
    marked = default_profile(tmp_path)
    assert marked.returncode == 0, marked.stderr
    assert marked.stdout.splitlines() == [str(profile), "mainnet"]
    # A marker that cannot be trusted stops every tool at its first import.
    write_marker(tmp_path, MAINNET_MARKER + "TOS_EXTRA=1\n")
    refused = default_profile(tmp_path)
    assert refused.returncode == 1 and refused.stdout == ""
    assert refused.stderr.strip().startswith("tos_lib: ")
    assert "unknown key TOS_EXTRA" in refused.stderr and "Traceback" not in refused.stderr


def test_the_local_host_reads_its_own_marker(tmp_path, monkeypatch):
    import validator_host as vh

    monkeypatch.setenv("TOS_INSTALL_PREFIX", str(tmp_path))
    assert vh.names(vh.LocalHost()) == host_naming.TESTNET
    write_marker(tmp_path, MAINNET_MARKER)
    host = vh.LocalHost()
    assert vh.names(host).elections_unit == "tos-elections.service"
    assert vh.names(host).scripts == "/opt/tos/scripts"
    write_marker(tmp_path, MAINNET_MARKER + "TOS_EXTRA=1\n")
    with pytest.raises(lib.OpsError, match="unknown key TOS_EXTRA"):
        vh.names(vh.LocalHost())


def test_the_operator_tool_runs_the_scripts_of_the_hosts_tree():
    operator = load("testnet_operator_naming", "tos-operator.py")
    address = "Ef8" + "A" * 45
    for naming, scripts in (
        (None, "/opt/tos-testnet/scripts"),
        (host_naming.MAINNET, "/opt/tos/scripts"),
    ):
        host = RecordingHost(naming, {"init-operator.sh": f"op-node-1 {address}\n"})
        operator.operator_wallet_address(host, "node-1")
        assert host.commands == [f"{scripts}/init-operator.sh --name node-1 --wallet-only"]
    source = (SCRIPTS / "tos-operator.py").read_text()
    assert source.count("vh.names(host).scripts") == 3
    assert "task = vh.names(host).elections_unit\n" in source


def test_the_coordinator_reads_a_remote_hosts_marker_and_names_commands_by_kind(monkeypatch):
    elections = load("testnet_elections_naming", "tos-elections.py")
    asked = []

    def run(argv, **kwargs):
        asked.append(argv[-1])
        return subprocess.CompletedProcess(argv, 0, stdout=answer, stderr="")

    monkeypatch.setattr(elections.subprocess, "run", run)
    answer = f"0 {0o100644:x}\n{MAINNET_MARKER}"
    host = elections.Host("192.0.2.1", "key")
    assert elections.vh.names(host) == host_naming.for_kind(
        "mainnet", "/opt/tos/network/profile.json"
    )
    assert elections.vh.names(host).scripts == "/opt/tos/scripts"
    assert asked == [host_naming.PROBE_COMMAND]  # read once
    answer = ""
    assert elections.vh.names(elections.Host("192.0.2.1", "key")) == host_naming.TESTNET
    answer = f"1000 {0o100644:x}\n{MAINNET_MARKER}"
    with pytest.raises(lib.OpsError, match="owned by uid 1000, not root"):
        elections.vh.names(elections.Host("192.0.2.1", "key"))
    pool, owner = "-1:" + "ab" * 32, "0:" + "cd" * 32
    assert elections.operator_command("n", pool, owner).startswith(
        "sudo python3 /opt/tos-testnet/scripts/tos-operator.py onboard"
    )
    assert elections.operator_command("n", pool, owner, kind="mainnet").startswith(
        "sudo python3 /opt/tos/scripts/tos-operator.py onboard"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as scratch:
        print(json.dumps(installer_trace(Path(scratch), Path(sys.argv[1]).resolve()), indent=1))


@pytest.mark.parametrize(
    "file,damage,reason",
    [
        ("tos-validator.service", "Description=TOS duplicate", "exactly one"),
        ("tos-dht.service", "Environment=NET=TeStNeT", "still names"),
        ("tos-fullnode.service", "# public-testnet", "still names"),
        ("tos-wallet-index.service", "# see testnet", "still names"),
        ("tos-rpc.service", "User=tos-testnet", "still names"),
        ("tos.nft", "table inet tos {", "exactly one"),
        ("tos.nft", "table inet other {", "expected the mainnet"),
        ("tos.nft", "add table inet other", "exactly one"),
        ("tos.nft", "define x = 1; table ip other { }", "exactly one"),
        ("tos.nft", "# public-testnet", "still names"),
        ("tos.nft", "add rule inet tos_testnet", "still names"),
        ("tos.nft", "", "exactly one"),
        ("tos-validator.service", "", "exactly one"),
    ],
)
def test_damaged_mainnet_file_refuses_before_host_changes(tmp_path, file, damage, reason):
    host = fake_host_with_values(tmp_path, mainnet=True)
    if file == "tos.nft":
        path = host.bundle / "firewall" / file
        steps = [mainnet(scenarios()["validator"][0])]
        anchor = "table inet tos {"
    else:
        write_marker(host.prefix, MAINNET_MARKER)
        path = host.bundle / "systemd" / file
        role = file[4:-8].replace("wallet-index", "rpc")
        steps = [f"{INSTALL} activate --role {role} {ACTIVATE}"]
        anchor = next(
            line for line in path.read_text().splitlines() if line.startswith("Description=")
        )
    text = path.read_text()
    if damage in ("", "table inet other {"):
        text = text.replace(anchor, damage)
    else:
        text += damage + "\n"
    path.write_text(text)

    def snapshot():
        return {
            p: (p.stat().st_mode, p.read_bytes() if p.is_file() else None)
            for p in host.prefix.rglob("*")
        }

    before = snapshot()
    result = host(steps)
    assert result.returncode == 1 and reason in result.stderr
    assert snapshot() == before
    assert not list(host.state.iterdir())


@pytest.mark.parametrize(
    "guard,left,right",
    [
        ("--standby applies only", "STEP=activate", "ROLE=validator"),
        ("--genesis-ceremony applies only", "STEP=activate", "ROLE=validator"),
        ("--memory-high apply only", "STEP=activate", "ROLE=validator"),
        ("--memory-max are required together", "CACHE_BYTES=1", "MEMORY_MAX=1"),
        ("zerostate.fhash are required", "zerostate.rhash", "zerostate.fhash"),
        ("--sha256 are required", "GLOBAL_CONFIG=file", "SHA256=digest"),
    ],
)
def test_installer_compound_guards(tmp_path, guard, left, right):
    script = (SCRIPTS / "install-node.sh").read_text().replace("\\\n", "")
    (line,) = [line.strip() for line in script.splitlines() if guard in line]
    assert line.startswith("[[ ") and re.search(r" \]\]\s+\|\| die ", line)
    for a, b in ((False, False), (True, False), (False, True), (True, True)):
        env = {"genesis": str(tmp_path)}
        for value, present in ((left, a), (right, b)):
            if "=" in value:
                key, setting = value.split("=")
                env[key] = setting if present else "wrong" if key in ("STEP", "ROLE") else ""
            elif present:
                (tmp_path / value).touch()
            else:
                (tmp_path / value).unlink(missing_ok=True)
        result = subprocess.run(
            ["bash", "-euc", "die() { exit 17; }; " + line], env=env, capture_output=True
        )
        assert result.returncode == (0 if a and b else 17), result.stderr


def test_operator_help_names_the_install_root_without_a_profile(tmp_path):
    command = [
        sys.executable,
        SCRIPTS / "tos-operator.py",
        "--profile",
        tmp_path / "none",
        "--help",
    ]
    shown = subprocess.run(command, capture_output=True, text=True, check=True).stdout
    assert "<INSTALL_ROOT> is where these tools are installed: /opt/tos on the main" in shown
    assert "sudo python3 <INSTALL_ROOT>/scripts/tos-operator.py bundle" in shown


def test_the_rpc_lifecycle_check_reads_shipped_units():
    script = (Path(__file__).parent / "check-rpc-units-lifecycle.sh").read_text()
    folder = re.search(r'^SYSTEMD="\$\(dirname "\$HERE"\)/(\S+)"$', script, re.M).group(1)
    for name in re.findall(r'copy_unit "\$SYSTEMD/(\S+)"', script):
        assert (SCRIPTS.parent / folder / name).is_file(), name


def install_elections_unit(host, tmp_path):
    # Exercise the unit installation block without touching a wallet or service.
    source = (SCRIPTS / "enable-elections.sh").read_text()
    start = source.index("UNIT_SOURCE=")
    block = source[start : source.index("# The task runs", start)]
    block += source[source.index("install -m 0644") : source.index("systemctl daemon-reload")]
    block = block.replace("/etc/systemd/system/", "$TOS_INSTALL_PREFIX/etc/systemd/system/")
    return subprocess.run(
        [
            "bash",
            "-euc",
            '. "$1/scripts/host-naming.sh"; load_host_naming; OPS=$1; '
            "UNIT=${TOS_UNIT_PREFIX}elections.service\n" + block,
            "bash",
            str(host.bundle),
        ],
        env={**host.env, "TMPDIR": str(tmp_path)},
        capture_output=True,
        text=True,
    )


def test_damaged_elections_unit_refuses_before_setup(tmp_path):
    host = fake_host_with_values(tmp_path, mainnet=True)
    write_marker(host.prefix, MAINNET_MARKER)
    source = (host.bundle / "scripts/enable-elections.sh").read_text()
    assert (
        source.index("naming_check_file")
        < source.index("useradd ")
        < source.index("as_ctl tosctl config")
    )
    path = host.bundle / "systemd/tos-elections.service"
    path.write_text(path.read_text() + "User=tos-testnet\n")
    result = install_elections_unit(host, tmp_path)
    assert result.returncode == 1 and "still names" in result.stderr
    assert not list((host.prefix / "etc/systemd/system").iterdir())
