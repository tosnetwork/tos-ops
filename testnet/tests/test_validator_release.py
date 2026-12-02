import hashlib
import subprocess

import pytest
import testnet_lib as lib
import validator_release as release

REV = "a" * 40
BUILDER = "registry.example/tos/builder@sha256:" + "b" * 64


@pytest.fixture
def published(tmp_path):
    folder = tmp_path / "release"
    folder.mkdir()
    for name in release.FILES:
        (folder / name).write_text(name)
    (folder / "BUILD-INFO").write_text(
        f"source validator-release\ntos_revision {REV}\nbuilder_image {BUILDER}\n"
        f"tos_ops_revision {'c' * 40}\n"
    )
    (folder / "SHA256SUMS").write_text(
        "".join(
            f"{hashlib.sha256((folder / name).read_bytes()).hexdigest()}  {name}\n"
            for name in sorted(release.FILES)
        )
    )
    return folder, tmp_path / "trusted.gpg", tmp_path / "SHA256SUMS.asc"


def test_validator_release_checks_its_signature_and_all_content(published, monkeypatch):
    folder, keyring, sig = published
    calls = []

    def run(command, **_kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(release.subprocess, "run", run)
    sums = release.verify(folder, REV, keyring, sig)
    assert sums.keys() == release.FILES
    assert calls == [
        [
            "gpgv",
            "--keyring",
            str(keyring.resolve()),
            str(sig.resolve()),
            str((folder / "SHA256SUMS").resolve()),
        ]
    ]
    (folder / release.PROBE).write_text("replacement")
    with pytest.raises(lib.TestnetError, match="differs from the signed"):
        release.verify(folder, REV, keyring, sig)


def test_self_consistent_release_with_bad_signature_is_refused(published, monkeypatch):
    folder, keyring, sig = published
    monkeypatch.setattr(
        release.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess([], 1, "", "bad signature"),
    )
    with pytest.raises(lib.TestnetError, match="signature verification failed"):
        release.verify(folder, REV, keyring, sig)


def test_signed_release_of_a_different_commit_is_refused(published, monkeypatch):
    folder, keyring, sig = published
    monkeypatch.setattr(
        release.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess([], 0, "", ""),
    )
    with pytest.raises(lib.TestnetError, match="pinned commit"):
        release.verify(folder, "d" * 40, keyring, sig)
