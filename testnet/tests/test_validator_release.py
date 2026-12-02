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
        calls.append((command, _kwargs["input"]))
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(release.subprocess, "run", run)
    verified = release.verify(folder, REV, keyring, sig)
    assert verified.sums.keys() == release.FILES
    assert verified.manifest == (folder / "SHA256SUMS").read_bytes()
    assert calls == [
        (["gpgv", "--keyring", str(keyring.resolve()), str(sig.resolve()), "-"], verified.manifest),
    ]
    (folder / release.PROBE).write_text("replacement")
    with pytest.raises(lib.TestnetError, match="differs from the signed"):
        release.verify(folder, REV, keyring, sig)


def test_self_consistent_release_with_bad_signature_is_refused(published, monkeypatch):
    folder, keyring, sig = published
    monkeypatch.setattr(
        release.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess([], 1, b"", b"bad signature"),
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


def test_installed_files_follow_the_effective_unit_and_reject_old_running_inode(
    tmp_path, monkeypatch
):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setattr(release, "BIN_DIR", bin_dir)
    monkeypatch.setattr(release, "PROC", tmp_path / "proc")
    configured = tmp_path / "different-directory" / "validator-engine"
    configured.parent.mkdir()
    services = {
        release.UNITS["tosctl"]: (None, 0),
        release.UNITS["validator-engine"]: (configured, 0),
    }
    monkeypatch.setattr(release, "service_executable", services.__getitem__)
    digests = {}
    for name in release.bundle.INSTALLED_BINARIES:
        path = bin_dir / name
        path.write_text(name)
        path.chmod(0o755)
        digests[name] = lib.sha256_file(path)
    configured.write_text("validator-engine")
    configured.chmod(0o755)
    published = release.bundle.PublishedRelease(b"", digests)

    outputs = release.installed_binaries(published)
    assert outputs["validator-engine"]["path"] == str(configured)
    assert outputs["validator-engine"]["default_sha256"] == digests["validator-engine"]
    assert outputs["tosctl"]["path"] == str(bin_dir / "tosctl")

    (bin_dir / "tosctl").write_text("old")
    with pytest.raises(lib.TestnetError, match="tosctl: installed executable.*differs"):
        release.installed_binaries(published)
    (bin_dir / "tosctl").write_text("tosctl")
    services[release.UNITS["validator-engine"]] = configured, 42
    running = release.PROC / "42" / "exe"
    running.parent.mkdir(parents=True)
    running.write_text("old")
    with pytest.raises(lib.TestnetError, match="still running a different validator-engine"):
        release.installed_binaries(published)
    running.write_text("validator-engine")
    assert (
        release.installed_binaries(published)["validator-engine"]["running_sha256"]
        == digests["validator-engine"]
    )


def test_systemd_uses_the_loaded_execstart_and_refuses_multiple_commands(monkeypatch):
    single = (
        "MainPID=44\nLoadState=loaded\nNeedDaemonReload=no\n"
        "ExecStart={ path=/opt/overrides/validator-engine ; argv[]=/opt/overrides/validator-engine ; }\n"
    )
    result = subprocess.CompletedProcess([], 0, single, "")
    monkeypatch.setattr(release.subprocess, "run", lambda *args, **kwargs: result)
    from pathlib import Path

    assert release.service_executable("validator.service") == (
        Path("/opt/overrides/validator-engine"),
        44,
    )
    result.stdout = single.rstrip() + " { path=/usr/bin/other ; argv[]=/usr/bin/other ; }\n"
    with pytest.raises(lib.TestnetError, match="one direct executable"):
        release.service_executable("validator.service")
    result.stdout = "MainPID=0\nLoadState=not-found\nNeedDaemonReload=no\n"
    assert release.service_executable("validator.service") == (None, 0)
