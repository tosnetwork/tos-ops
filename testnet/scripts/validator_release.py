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
BINARIES = (
    "generate-random-id",
    "lite-client",
    "tos-pq-consensus-key",
    "tosctl",
    "validator-engine",
    "validator-engine-console",
    PROBE,
)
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


def verify(release: Path, revision: str, keyring: Path, signature: Path) -> dict[str, str]:
    if not REVISION.fullmatch(revision):
        raise lib.TestnetError("give the full pinned tos commit")
    for name in {*FILES, "SHA256SUMS"}:
        entry = release / name
        if not entry.is_file() or entry.is_symlink():
            raise lib.TestnetError(f"expected a regular file at {entry}")
    sums_file = release / "SHA256SUMS"
    if {p.name for p in release.iterdir()} != FILES | {"SHA256SUMS"}:
        raise lib.TestnetError("unexpected files in the release directory")
    result = subprocess.run(
        [
            "gpgv",
            "--keyring",
            str(keyring.resolve()),
            str(signature.resolve()),
            str(sums_file.resolve()),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise lib.TestnetError(f"release signature verification failed: {result.stderr.strip()}")
    sums = bundle.parse_sums(sums_file.read_text())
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
    return sums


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
    args = parser.parse_args()
    try:
        verify(args.release, args.rev, args.keyring, args.signature)
    except (OSError, ValueError, lib.TestnetError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print(f"verified signed validator release {args.rev}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
