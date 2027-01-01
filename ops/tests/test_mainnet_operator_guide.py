"""MAINNET-OPERATOR.md states the mainnet profile's values and real tool options."""

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parent.parent
GUIDE = (OPS / "MAINNET-OPERATOR.md").read_text()
PROFILE = json.loads((OPS / "network" / "profile-mainnet.json").read_text())


def blocks(language):
    return re.findall(rf"```{language}\n(.*?)```", GUIDE.replace("\n   ", "\n"), re.S)


def test_every_tos_commit_is_the_pinned_one():
    commits = re.findall(r"\| `tos` commit \| `([^`]*)` \||^TOS_COMMIT='([^']*)'$", GUIDE, re.M)
    assert len(commits) == 3
    assert {a or b for a, b in commits} == {
        (OPS.parent / ".github" / "tos-revision").read_text().strip()
    }
    assert f"`{PROFILE['genesis']['tos_revision']['value'][:9]}`" in GUIDE


def test_the_chain_values_agree():
    row = dict(re.findall(r"^\| ([^|]+?) \| `([0-9a-f]{40,64})` \|$", GUIDE, re.M))
    assert f"OPS_COMMIT='{row['`tos-ops` commit']}'" in GUIDE
    config = (OPS / "network" / "global-config-mainnet.json").read_bytes()
    checksum = hashlib.sha256(config).hexdigest()
    assert row["SHA-256 of the genesis [global config](network/global-config-mainnet.json)"] == (
        checksum
    )
    assert f"CONFIG_SHA256='{checksum}'" in GUIDE
    for name in ("root", "file"):
        shown = re.search(rf"^- `{name}_hash`: `([^`]+)`$", GUIDE, re.M).group(1)
        assert base64.b64decode(shown).hex() == row[f"Zero state {name} hash"]
    assert f"(`{PROFILE['genesis']['source_date_epoch']}`)" in GUIDE


def test_the_election_clock_is_the_profiles():
    election = PROFILE["genesis"]["election_params"]
    term = election["elected_for"]
    opens, closes = election["elections_start_before"], election["elections_end_before"]
    assert f"S − {opens:,} s" in GUIDE
    assert f"S − {closes:,} s" in GUIDE
    assert f"| Term ends | S + {term:,} s" in GUIDE
    assert f"S + {term + election['stake_held_for']:,} s" in GUIDE
    genesis = PROFILE["genesis"]["source_date_epoch"]
    assert f"G, T = {genesis}, {term}" in GUIDE
    assert f"utc(s + T - {opens})" in GUIDE and f"utc(s + T - {closes})" in GUIDE


def test_the_schedule_snippet_runs():
    (snippet,) = [b for b in blocks("bash") if "python3 - <<'PY'" in b]
    code = snippet.split("<<'PY'\n")[1].split("\nPY")[0]
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    assert done.stdout.count("next election") == 2
    genesis, term = PROFILE["genesis"]["source_date_epoch"], 65536
    ids = [int(found) for found in re.findall(r", id (\d+)$", done.stdout, re.M)]
    assert len(ids) == 2 and ids[1] - ids[0] == term and (ids[0] - genesis) % term == 0


def test_commands_use_mainnet_names_and_existing_scripts():
    commands = "\n".join(b for b in blocks("bash") + blocks("text") if b != clearing_block())
    assert "/opt/tos-testnet" not in commands and "tos-testnet-" not in commands
    scripts = set(re.findall(r"/opt/tos/scripts/([\w.-]+)", commands))
    assert scripts and all((OPS / "scripts" / name).is_file() for name in scripts)
    assert "--genesis-ceremony" not in commands
    assert "retire-host.sh" not in commands


def clearing_block():
    (block,) = [b for b in blocks("bash") if "rm -rf" in b]
    return block


def test_clearing_removes_what_the_mainnet_install_refuses(tmp_path):
    units, root = tmp_path / "etc/systemd/system", tmp_path / "opt/tos-testnet"
    for path in (units / "tos-testnet-validator.service.d", root):
        path.mkdir(parents=True)
    (units / "tos-testnet-elections.service").touch()
    (units / "ssh.service").touch()
    naming = f"""TOS_INSTALL_PREFIX={tmp_path}; . {OPS}/scripts/host-naming.sh
        naming_check_host mainnet {tmp_path}"""
    refused = subprocess.run(["bash", "-c", naming], capture_output=True, text=True)
    assert refused.returncode != 0 and "test network unit" in refused.stderr
    script = (
        clearing_block()
        .replace("sudo ", "")
        .replace("/etc/", f"{tmp_path}/etc/")
        .replace("/opt/", f"{tmp_path}/opt/")
    )

    def clear(active):
        systemctl = f"systemctl() {{ [ $1 != is-active ] || return {0 if active else 3}; }}\n"
        env = {**os.environ, "LC_ALL": "C"}
        return subprocess.run(
            ["bash", "-c", systemctl + script], env=env, capture_output=True, text=True
        )

    assert "STOP" in clear(active=True).stdout and root.is_dir()
    done = clear(active=False)
    assert done.stdout == "" and done.stderr.count("No such file or directory") == 2
    assert [p.name for p in units.iterdir()] == ["ssh.service"]
    accepted = subprocess.run(["bash", "-c", naming], capture_output=True, text=True)
    assert accepted.returncode == 0, accepted.stderr


@pytest.mark.parametrize("case", ["new", "returning", "unknown commit", "occupied"])
def test_the_tools_are_installed_only_at_the_asked_commit(tmp_path, case):
    def git(*args, cwd):
        command = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args]
        done = subprocess.run(command, cwd=cwd, check=True, capture_output=True, text=True)
        return done.stdout.strip()

    origin, home, opt = tmp_path / "origin", tmp_path / "home", tmp_path / "opt-tos"
    (origin / "ops").mkdir(parents=True)
    home.mkdir()
    git("init", "-q", cwd=origin)
    for version in ("old", "new"):
        (origin / "ops" / "version").write_text(version)
        git("add", "-A", cwd=origin)
        git("commit", "-qm", version, cwd=origin)
        if version == "old" and case != "new":
            git("clone", "-q", str(origin), "tos-ops", cwd=home)
    commit = "0" * 40 if case == "unknown commit" else git("rev-parse", "HEAD", cwd=origin)
    if case == "returning":
        (home / "tos-ops" / "ops" / "version").write_text("changed by hand")
        (home / "tos-ops" / "ops" / "extra").touch()
    if case == "occupied":
        opt.mkdir()
    (block,) = [b for b in blocks("bash") if "echo installed" in b]
    script = "\n".join(line for line in block.splitlines() if "apt-get" not in line)
    script = script.replace("sudo ", "").replace(
        "https://github.com/tosnetwork/tos-ops.git", str(origin)
    )
    script = script.replace("/opt/tos", str(opt))
    script, pinned = re.subn(r"OPS_COMMIT='[0-9a-f]{40}'", f"OPS_COMMIT='{commit}'", script)
    assert pinned == 1
    done = subprocess.run(
        ["bash", "-c", script],
        env={**os.environ, "HOME": str(home)},
        capture_output=True,
        text=True,
    )
    good = case in ("new", "returning")
    assert ("installed" in done.stdout) == good, done.stderr
    assert (opt / "version").is_file() == good
    if good:
        assert (opt / "version").read_text() == "new" and commit in done.stdout
        assert [p.name for p in opt.iterdir()] == ["version"]
        assert (opt / "version").stat().st_mode & 0o022 == 0


@pytest.mark.parametrize("preflight_passes", [True, False])
def test_the_bundle_uses_only_a_fresh_report(tmp_path, preflight_passes):
    block = next(b for b in blocks("bash") if "tos-operator.py bundle" in b)
    old = tmp_path / "tos-bundle"
    old.mkdir()
    (old / "preflight.json").write_text("old")
    for name in re.findall(r"<[A-Z0-9_]+>", block):
        block = block.replace(name, "value")
    block = block.replace("/root/", f"{tmp_path}/")
    # Stand-ins for sudo and the tools: the report is new, or the check fails.
    tools = f"""
sudo() {{ if [ "$1 $2" = "mv -T" ]; then shift 2; mv "$@"; else "$@"; fi; }}
python3() {{
  case $1 in
    */preflight.py) for out; do :; done
      [ ! -e "$out" ] && {str(preflight_passes).lower()} && echo new > "$out" ;;
    */check-clock.py) echo "clock ok: test" ;;
    */tos-operator.py) cat {old}/preflight.json {old}/clock.txt > {tmp_path}/bundled ;;
  esac
}}
"""
    done = subprocess.run(["bash", "-c", tools + block], capture_output=True, text=True)
    (moved,) = tmp_path.glob("tos-bundle.*")
    assert (moved / "preflight.json").read_text() == "old"
    assert (done.returncode == 0) is preflight_passes, done.stderr
    assert (tmp_path / "bundled").exists() is preflight_passes
    if preflight_passes:
        assert (tmp_path / "bundled").read_text() == "new\nclock ok: test\n"


def test_no_wallet_is_made_unless_the_host_is_a_mainnet_host():
    (block,) = [b for b in blocks("bash") if "init-operator.sh" in b]
    assert re.search(
        r'--rev "\$TOS_COMMIT" \\\n  && grep -x TOS_NETWORK_KIND=mainnet \S+ \\\n  && sudo \S+init-op',
        block,
    )


def test_the_old_tosctl_objects_are_moved_before_the_build():
    assert GUIDE.index("mv -T /var/lib/tos-build/tosctl-target") < GUIDE.index("build-tosctl.sh")


def test_the_height_comes_from_the_operators_own_node():
    assert "explorer" not in GUIDE.lower()
    assert any("tosctl node status" in b for b in blocks("bash"))
    assert set(re.findall(r"https?://[\w.:-]+", "\n".join(blocks("bash")))) <= {
        "http://127.0.0.1:8081",
        "https://github.com",
        "https://raw.githubusercontent.com",
    }
    (config,) = re.findall(r"https://raw\.githubusercontent\.com/\S+", GUIDE)
    assert re.fullmatch(
        r"\S+/tosnetwork/tos-ops/[0-9a-f]{40}/ops/network/global-config-mainnet\.json", config
    )


def test_every_shell_block_parses():
    for block in blocks("bash"):
        filled = re.sub(r"<[A-Z0-9_]+>", "X", block)
        done = subprocess.run(["bash", "-n"], input=filled, capture_output=True, text=True)
        assert done.returncode == 0, (block, done.stderr)


def test_links_reach_a_file_and_heading():
    def anchors(text):
        found = re.findall(r"^#+ (.+)$", text, re.M)
        return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in found}

    for target in re.findall(r"\]\(([^)]+)\)", GUIDE):
        name, _, anchor = target.partition("#")
        text = (OPS / name).read_text() if name else GUIDE
        assert not anchor or anchor in anchors(text), target
