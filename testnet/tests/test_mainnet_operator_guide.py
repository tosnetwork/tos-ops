"""MAINNET-OPERATOR.md states the mainnet profile's values and real tool options."""

import json
import re
import subprocess
import sys
from pathlib import Path

TESTNET = Path(__file__).resolve().parent.parent
GUIDE = (TESTNET / "MAINNET-OPERATOR.md").read_text()
PROFILE = json.loads((TESTNET / "network" / "profile-mainnet.json").read_text())


def blocks(language):
    return re.findall(rf"```{language}\n(.*?)```", GUIDE.replace("\n   ", "\n"), re.S)


def test_every_tos_commit_is_the_pinned_one():
    commits = set(re.findall(r"\b[0-9a-f]{40}\b", GUIDE))
    assert commits == {PROFILE["genesis"]["tos_revision"]["value"]}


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


def test_commands_use_mainnet_names_and_existing_scripts():
    commands = "\n".join(blocks("bash") + blocks("text"))
    assert "/opt/tos-testnet" not in commands and "tos-testnet-" not in commands
    scripts = set(re.findall(r"/opt/tos/scripts/([\w.-]+)", commands))
    assert scripts and all((TESTNET / "scripts" / name).is_file() for name in scripts)
    assert "--genesis-ceremony" not in commands
    assert "retire-host.sh" not in commands


def test_the_height_comes_from_the_operators_own_node():
    assert "explorer" not in GUIDE.lower()
    assert any("tosctl node status" in b for b in blocks("bash"))
    assert set(re.findall(r"https?://[\w.:-]+", "\n".join(blocks("bash")))) <= {
        "http://127.0.0.1:8081",
        "https://github.com",
    }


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
        text = (TESTNET / name).read_text() if name else GUIDE
        assert not anchor or anchor in anchors(text), target
