"""setup-local.sh changes nothing on a host that runs a node of a real network."""

import re
import subprocess
from pathlib import Path

import pytest

SETUP = Path(__file__).resolve().parents[1] / "scripts" / "setup-local.sh"
SIGNS = (
    "etc/tos/network.env",
    "opt/tos",
    "opt/tos-testnet",
    "etc/systemd/system/tos-testnet-validator.service",
)


@pytest.mark.parametrize("dangling", [False, True])
@pytest.mark.parametrize("sign", [*SIGNS, None])
def test_a_real_node_is_refused_before_anything_changes(tmp_path, sign, dangling):
    text = SETUP.read_text()
    (guard,) = re.findall(
        r"^for path in /etc/tos/network\.env .*?^done\n", text, re.MULTILINE | re.DOTALL
    )
    changes = ("exec 9>", "systemctl", "rm -", "install -m", "mktemp", "exec python3")
    assert text.index(guard) < min(text.index(word) for word in changes)
    (tmp_path / "etc/systemd/system").mkdir(parents=True)
    # The units of an earlier development network are no such sign.
    (tmp_path / "etc/systemd/system/tos-pq-dht.service").touch()
    if sign:
        path = tmp_path / sign
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(tmp_path / "missing") if dangling else path.touch()
    script = re.sub(r" /(etc|opt)/", rf" {tmp_path}/\1/", guard) + "echo continued\n"
    done = subprocess.run(
        ["bash", "-euc", script], capture_output=True, text=True, check=False
    )
    if sign:
        assert done.returncode == 1 and done.stdout.startswith(
            f"refused: {tmp_path}/{sign} "
        )
        assert "continued" not in done.stdout
    else:
        assert (done.returncode, done.stdout) == (0, "continued\n")
