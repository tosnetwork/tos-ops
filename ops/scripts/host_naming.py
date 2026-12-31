#!/usr/bin/env python3
"""The names a host's services, install tree and firewall table carry.

  host_naming.py render FILE     a test network unit or firewall file as a
                                 mainnet host installs it, on standard output
  host_naming.py marker PROFILE  the marker of a mainnet host whose scripts
                                 read the network profile at PROFILE

A host is a test network host unless the root-owned marker /etc/tos/network.env
says otherwise. `install-node.sh prepare --network mainnet` writes the marker;
nothing else does. Without it every name is the test network's.

The marker holds these four lines and nothing else, in any order:

  TOS_NETWORK_KIND=mainnet|testnet
  TOS_UNIT_PREFIX=...      the kind's unit prefix, nothing else is admitted
  TOS_INSTALL_ROOT=...     the kind's install root, nothing else is admitted
  TOS_PROFILE=/abs/path    the network profile the host scripts read

It is data, never executed. host-naming.sh is the same reader for the shell
scripts; a test keeps the two in agreement.

There is one set of unit templates and one firewall example, the test
network's under testnet/systemd and testnet/firewall. A mainnet host's units
are those files with only the names rewritten (render): the unit prefix, the
install root, the description wording and the firewall table. render refuses a
file in which a test network name would survive outside a comment.

Standard library only, and no import of the other scripts: every host script
can load it.
"""

from __future__ import annotations

import os
import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

KIND_TESTNET = "testnet"
KIND_MAINNET = "mainnet"
MARKER = "/etc/tos/network.env"
MARKER_KEYS = ("TOS_NETWORK_KIND", "TOS_UNIT_PREFIX", "TOS_INSTALL_ROOT", "TOS_PROFILE")
PREFIX_ENV = "TOS_INSTALL_PREFIX"
# Every unit the installers set up, by the name it has after the prefix.
UNIT_ROLES = ("validator", "fullnode", "dht", "elections", "wallet-index", "rpc")
_LINE = re.compile(r"([A-Z_]+)=([A-Za-z0-9/._-]*)")
_PROFILE = re.compile(r"(/[A-Za-z0-9_-][A-Za-z0-9._-]*)+")


class NamingError(ValueError):
    """The marker, or what is installed beside it, is not a state to act on."""


@dataclass(frozen=True)
class Naming:
    kind: str
    unit_prefix: str
    install_root: str
    nft_table: str
    # The profile the marker names; None on a host without a marker, whose
    # scripts read the profile of their own tree.
    profile: str | None = None

    def unit(self, role: str) -> str:
        """A unit's name on this host, for one of UNIT_ROLES."""
        return f"{self.unit_prefix}{role}.service"

    @property
    def scripts(self) -> str:
        return f"{self.install_root}/scripts"

    @property
    def validator_unit(self) -> str:
        return self.unit("validator")

    @property
    def elections_unit(self) -> str:
        return self.unit("elections")


TESTNET = Naming(KIND_TESTNET, "tos-testnet-", "/opt/tos-testnet", "tos_testnet")
MAINNET = Naming(KIND_MAINNET, "tos-", "/opt/tos", "tos")
_BY_KIND = {KIND_TESTNET: TESTNET, KIND_MAINNET: MAINNET}


def for_kind(kind: str, profile: str | None = None) -> Naming:
    """The fixed names of a network kind."""
    if kind not in _BY_KIND:
        raise NamingError(f"network kind must be mainnet or testnet, got {kind!r}")
    base = _BY_KIND[kind]
    return Naming(base.kind, base.unit_prefix, base.install_root, base.nft_table, profile)


def check_profile_path(path: str) -> str:
    """A profile path as the marker may name it: absolute, plain components."""
    if not isinstance(path, str) or _PROFILE.fullmatch(path) is None:
        raise NamingError(f"TOS_PROFILE must be an absolute path of plain components, got {path!r}")
    return path


def parse_marker(text: str) -> Naming:
    """The names a marker's text gives, or NamingError."""
    values: dict[str, str] = {}
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    for number, line in enumerate(lines, 1):
        match = _LINE.fullmatch(line)
        if match is None:
            raise NamingError(f"line {number} is not KEY=value of plain path characters")
        key, value = match.groups()
        if key in values:
            raise NamingError(f"names {key} twice")
        if key not in MARKER_KEYS:
            raise NamingError(f"has the unknown key {key}")
        values[key] = value
    for key in MARKER_KEYS:
        if key not in values:
            raise NamingError(f"lacks {key}")
    kind = values["TOS_NETWORK_KIND"]
    if kind not in _BY_KIND:
        raise NamingError(f"TOS_NETWORK_KIND must be mainnet or testnet, got {kind!r}")
    base = _BY_KIND[kind]
    if values["TOS_UNIT_PREFIX"] != base.unit_prefix:
        raise NamingError(
            f"a {kind} host's unit prefix is {base.unit_prefix}, not {values['TOS_UNIT_PREFIX']!r}"
        )
    if values["TOS_INSTALL_ROOT"] != base.install_root:
        raise NamingError(
            f"a {kind} host's install root is {base.install_root}, "
            f"not {values['TOS_INSTALL_ROOT']!r}"
        )
    return for_kind(kind, check_profile_path(values["TOS_PROFILE"]))


def marker_text(naming: Naming) -> str:
    """The marker install-node.sh writes for these names."""
    if naming.profile is None:
        raise NamingError("a marker names the profile the host scripts read")
    values = (naming.kind, naming.unit_prefix, naming.install_root, naming.profile)
    text = "".join(f"{key}={value}\n" for key, value in zip(MARKER_KEYS, values))
    parse_marker(text)
    return text


def check_marker_stat(owner: int, mode: int, test_uid: int | None = None) -> None:
    """Refuse a marker that is not a regular file root alone may write.

    test_uid is the invoking user under the unprivileged test prefix, the only
    other owner admitted, and only there."""
    if not stat.S_ISREG(mode):
        raise NamingError("is not a regular file")
    if owner != 0 and (test_uid is None or owner != test_uid):
        raise NamingError(f"is owned by uid {owner}, not root; refusing to trust it")
    if mode & 0o022:
        raise NamingError(
            f"(mode {stat.S_IMODE(mode):o}) is writable by group or others; refusing to trust it"
        )


def install_prefix() -> str:
    """TOS_INSTALL_PREFIX, which roots the host paths for unprivileged tests."""
    prefix = os.environ.get(PREFIX_ENV, "")
    if prefix and os.geteuid() == 0:
        raise NamingError(f"{PREFIX_ENV} is for unprivileged tests only; unset it")
    return prefix


def check_host(naming: Naming, prefix: str = "") -> None:
    """Refuse a host that carries the other kind's units or install tree.

    A test network host is not searched for a main network install tree: that
    path is too plain a name to read as evidence. For the same reason load
    searches a test network host for mainnet units only when a marker says it
    is one: a host without a marker is left exactly as it was before markers
    existed, whatever unit files it has."""
    units = Path(f"{prefix}/etc/systemd/system")
    if naming.kind == KIND_MAINNET:
        found = sorted(units.glob(f"{TESTNET.unit_prefix}*")) if units.is_dir() else []
        tree = Path(f"{prefix}{TESTNET.install_root}")
        if found:
            raise NamingError(
                f"a mainnet host cannot carry the test network unit {found[0]}; "
                "a host runs one network"
            )
        if os.path.lexists(tree):
            raise NamingError(
                f"a mainnet host cannot carry the test network install tree {tree}; "
                "a host runs one network"
            )
        return
    for role in UNIT_ROLES:
        path = units / MAINNET.unit(role)
        if os.path.lexists(path):
            raise NamingError(
                f"{path} is a mainnet unit, but {prefix}{MARKER} makes this a test "
                "network host; a host runs one network"
            )


def load() -> Naming:
    """This host's names: the marker's, or the test network's without one."""
    prefix = install_prefix()
    marker = f"{prefix}{MARKER}"
    try:
        facts = os.lstat(marker)
    except FileNotFoundError:
        return TESTNET
    try:
        check_marker_stat(facts.st_uid, facts.st_mode, os.getuid() if prefix else None)
        # Bytes, not text mode: a carriage return is not a line end here.
        naming = parse_marker(Path(marker).read_bytes().decode("ascii"))
    except UnicodeDecodeError as exc:
        raise NamingError(f"{marker} is not plain text") from exc
    except NamingError as exc:
        raise NamingError(f"{marker} {exc}") from exc
    check_host(naming, prefix)
    return naming


# Reads the marker of a host reached through a shell (as root): its owner,
# mode and type on one line, then its text. Nothing when there is no marker.
PROBE_COMMAND = (
    f"if [ -e {MARKER} ] || [ -L {MARKER} ]; then "
    f"stat -c '%u %f' -- {MARKER} && cat -- {MARKER}; fi"
)


def from_probe(output: str) -> Naming:
    """The names of the host PROBE_COMMAND ran on."""
    if output == "":
        return TESTNET
    head, _, text = output.partition("\n")
    try:
        match = re.fullmatch(r"([0-9]+) ([0-9a-f]+)", head)
        if match is None:
            raise NamingError("could not be examined")
        check_marker_stat(int(match.group(1)), int(match.group(2), 16))
        return parse_marker(text)
    except NamingError as exc:
        raise NamingError(f"{MARKER} {exc}") from exc


# ---------------------------------------------------------------- one set of templates

# The names rewritten, in this order, when a test network file is rendered for
# a mainnet host. Nothing else of a file changes.
RENDER_TOKENS = (
    (TESTNET.install_root, MAINNET.install_root),
    (TESTNET.unit_prefix, MAINNET.unit_prefix),
    (f"table inet {TESTNET.nft_table} ", f"table inet {MAINNET.nft_table} "),
    ("TOS public testnet ", "TOS "),
    ("a public testnet host", "a mainnet host"),
)
# What still reads "testnet" after rendering, in comments only: the names of
# scripts and of the profile's directory in this repository, which are the
# same on every network, and a reference to the notes a limit was decided in.
RENDER_COMMENT_TOKENS = (
    "testnet-operator.py",
    "testnet-dht.py",
    "testnet/network/profile.json",
    "public-testnet",
)
# Exactly one of these names what the file is; a file without it is not a
# template this renders.
_RENDER_ANCHORS = ("\nDescription=TOS public testnet ", f"\ntable inet {TESTNET.nft_table} {{\n")


def render(text: str) -> str:
    """A test network unit or firewall file with the mainnet names, or NamingError."""
    if sum(text.count(anchor) for anchor in _RENDER_ANCHORS) != 1:
        raise NamingError(
            "not a test network unit or firewall file: it needs exactly one Description= "
            "of a public testnet service or one test network table"
        )
    for old, new in RENDER_TOKENS:
        text = text.replace(old, new)
    for number, line in enumerate(text.split("\n"), 1):
        rest = line
        if line.lstrip().startswith("#"):
            for token in RENDER_COMMENT_TOKENS:
                rest = rest.replace(token, "")
        if KIND_TESTNET in rest.lower():
            raise NamingError(f"line {number} still names a test network: {line.strip()!r}")
    return text


def main(argv: list[str]) -> int:
    try:
        if len(argv) == 2 and argv[0] == "render":
            sys.stdout.write(render(Path(argv[1]).read_text()))
        elif len(argv) == 2 and argv[0] == "marker":
            sys.stdout.write(marker_text(for_kind(KIND_MAINNET, argv[1])))
        else:
            print("usage: host_naming.py render FILE | marker PROFILE", file=sys.stderr)
            return 2
    except (NamingError, OSError) as exc:
        print(f"host-naming: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
