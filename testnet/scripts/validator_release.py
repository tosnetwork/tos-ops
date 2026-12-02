#!/usr/bin/env python3
"""Verify an opt-in validator release with the ceremony's trusted keyring."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

import testnet_bundle as bundle
import testnet_lib as lib

PROBE = "test-pq-slhdsa-vectors"
VECTORS = "slh-verify-vectors.txt"
BINARIES = (*bundle.INSTALLED_BINARIES, PROBE)
BIN_DIR = Path("/usr/local/bin")
PROC = Path("/proc")
UNITS = {
    "validator-engine": "tos-testnet-validator.service",
    "tosctl": "tos-testnet-elections.service",
}
FILES = {
    *BINARIES,
    VECTORS,
    "BUILD-INFO",
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "PACKAGES",
    "gsl-source.tar",
}
IMAGE = re.compile(r"[^@\s]+@sha256:[0-9a-f]{64}")
REVISION = re.compile(r"[0-9a-f]{40}")


def verify(release: Path, revision: str, keyring: Path, signature: Path) -> bundle.PublishedRelease:
    if not REVISION.fullmatch(revision):
        raise lib.TestnetError("give the full pinned tos commit")
    for name in {*FILES, "SHA256SUMS"}:
        entry = release / name
        if not entry.is_file() or entry.is_symlink():
            raise lib.TestnetError(f"expected a regular file at {entry}")
    if {p.name for p in release.iterdir()} != FILES | {"SHA256SUMS"}:
        raise lib.TestnetError("unexpected files in the release directory")
    manifest = (release / "SHA256SUMS").read_bytes()
    result = subprocess.run(
        [
            "gpgv",
            "--keyring",
            str(keyring.resolve()),
            str(signature.resolve()),
            "-",
        ],
        input=manifest,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.decode(errors="replace").strip()
        raise lib.TestnetError(f"release signature verification failed: {detail}")
    sums = bundle.parse_sums(manifest.decode())
    if sums.keys() != FILES:
        raise lib.TestnetError("the signed SHA256SUMS does not cover the validator release files")
    for name, digest in sums.items():
        if lib.sha256_file(release / name) != digest:
            raise lib.TestnetError(f"{name} differs from the signed SHA256SUMS")
    info = bundle.parse_info((release / "BUILD-INFO").read_text(), "BUILD-INFO")
    if (
        info.get("source") != "validator-release"
        or info.get("tos_revision") != revision
        or not IMAGE.fullmatch(info.get("builder_image", ""))
        or not REVISION.fullmatch(info.get("tos_ops_revision", ""))
    ):
        raise lib.TestnetError(
            "the signed build record must identify the pinned commit and builder"
        )
    return bundle.PublishedRelease(manifest, sums)


def service_executable(unit: str) -> tuple[Path | None, int]:
    """Read systemd's effective ExecStart, including loaded drop-ins."""
    result = subprocess.run(
        ["systemctl", "show", "--property=LoadState,ExecStart,MainPID,NeedDaemonReload", unit],
        capture_output=True,
        text=True,
        check=False,
    )
    fields = dict(line.partition("=")[::2] for line in result.stdout.splitlines() if "=" in line)
    if result.returncode or not fields.get("MainPID", "").isdigit():
        raise lib.TestnetError(f"could not read the executable and MainPID of {unit}")
    pid = int(fields["MainPID"])
    if fields.get("LoadState") == "not-found" and not pid and not fields.get("ExecStart"):
        # Preparation is before activation or enrollment of the elections unit.
        return None, 0
    if fields.get("NeedDaemonReload") == "yes":
        raise lib.TestnetError(
            f"{unit} has pending changes; check its configuration and reload systemd"
        )
    paths = re.findall(r"\{\s*path=([^\s;{}]+)\s*;", fields.get("ExecStart", ""))
    if fields.get("LoadState") != "loaded" or len(paths) != 1 or not paths[0].startswith("/"):
        raise lib.TestnetError(f"{unit} must select exactly one direct executable in ExecStart")
    return Path(paths[0]), pid


def installed_binaries(release: bundle.PublishedRelease) -> dict[str, dict[str, str]]:
    """Measure the six installed executables on the operator's host."""
    measured = {}
    for name in bundle.INSTALLED_BINARIES:
        unit = UNITS.get(name)
        configured, pid = service_executable(unit) if unit else (None, 0)
        default = BIN_DIR / name
        path = configured or default
        digest = installed_digest(name, path, release.sums[name])
        entry = {"path": str(path), "sha256": digest}
        if path != default:
            entry["default_sha256"] = installed_digest(name, default, release.sums[name])
        if pid:
            try:
                running = lib.sha256_file(PROC / str(pid) / "exe")
            except OSError as exc:
                raise lib.TestnetError(
                    f"could not inspect the running executable for {unit}: {exc}"
                ) from exc
            if (configured, pid) != service_executable(unit):
                raise lib.TestnetError(f"{unit} changed during the check; regenerate the bundle")
            if running != release.sums[name]:
                raise lib.TestnetError(f"{unit} is still running a different {name} executable")
            entry["running_sha256"] = running
        measured[name] = entry
    return measured


def installed_digest(name: str, path: Path, expected: str) -> str:
    if not path.is_file() or not path.stat().st_mode & 0o111:
        raise lib.TestnetError(f"{name}: installed executable is missing or not executable: {path}")
    digest = lib.sha256_file(path)
    if digest != expected:
        raise lib.TestnetError(
            f"{name}: installed executable {path} differs from signed SHA256SUMS"
        )
    return digest


def package_owner(path: Path) -> str:
    # Ask about both spellings on merged-/usr systems, while retaining the
    # filename itself so an unowned symlink to an owned target is still visible.
    names = {str(path), str(path.parent.resolve() / path.name)}
    names.update(name.removeprefix("/usr") for name in tuple(names) if name.startswith("/usr/lib"))
    result = subprocess.run(
        ["dpkg-query", "-S", "--", *sorted(names)], capture_output=True, text=True, check=False
    )
    return ", ".join(sorted({line.partition(": ")[0] for line in result.stdout.splitlines()}))


def audit_libraries() -> list[str]:
    paths: dict[Path, set[str]] = {}
    for location in (
        "/usr/local/lib",
        "/usr/lib64",
        "/usr/lib",
        "/usr/lib32",
        "/usr/lib/x86_64-linux-gnu",
        "/usr/lib/gcc/x86_64-linux-gnu",
    ):
        directory = Path(location)
        dirs = (
            [directory, *directory.glob("[0-9]*")]
            if directory.name == "x86_64-linux-gnu" and directory.parent.name == "gcc"
            else [directory]
        )
        for libdir in dirs:
            for pattern in ("libgcc_s.so*", "libstdc++.so*"):
                for path in libdir.glob(pattern):
                    paths.setdefault(path, set()).add("standard search directory")
    cache = subprocess.run(
        ["/sbin/ldconfig", "-p"], capture_output=True, text=True, check=True
    ).stdout
    for line in cache.splitlines():
        name, _, path = line.strip().partition(" => ")
        if path.startswith("/") and name.startswith(("libgcc_s.so", "libstdc++.so")):
            cached = Path(path)
            paths.setdefault(cached.parent.resolve() / cached.name, set()).add("runtime cache")
    warnings = []
    for path, locations in sorted(paths.items()):
        resolved = path.resolve()
        owner = package_owner(path)
        target_owner = owner if resolved == path else package_owner(resolved)
        if not owner or not target_owner or not resolved.is_file():
            warnings.append(
                f"{path} ({owner or 'unowned'}) -> {resolved} "
                f"({target_owner or 'unowned'}; {', '.join(sorted(locations))})"
            )
    return warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", type=Path)
    parser.add_argument("--rev", required=True)
    parser.add_argument("--keyring", required=True, type=Path)
    parser.add_argument("--signature", required=True, type=Path)
    parser.add_argument("--print-install-identity", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        published = verify(args.release, args.rev, args.keyring, args.signature)
    except (OSError, ValueError, lib.TestnetError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    if args.print_install_identity:
        print(f"{published.manifest_sha256} {published.sums['tosctl']}")
    else:
        print(f"verified signed validator release {args.rev}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
