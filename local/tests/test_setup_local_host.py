"""setup-local.sh changes nothing on a host that runs a node of a real network."""

import re
import subprocess
from pathlib import Path

import pytest

SETUP = Path(__file__).resolve().parents[1] / "scripts" / "setup-local.sh"


@pytest.mark.parametrize("marker", ["file", "dangling link", "none"])
def test_a_marked_host_is_refused_before_anything_changes(tmp_path, marker):
    text = SETUP.read_text()
    (guard,) = re.findall(
        r"^if \[\[ -e /etc/tos/network\.env .*?^fi\n", text, re.MULTILINE | re.DOTALL
    )
    first_change = min(
        text.index(word)
        for word in (
            "exec 9>",
            "systemctl",
            "rm -",
            "install -m",
            "mktemp",
            "--build build",
            "exec python3",
        )
        if word in text
    )
    assert text.index(guard) < first_change
    path = tmp_path / "network.env"
    if marker == "file":
        path.write_text("TOS_NETWORK_KIND=mainnet\n")
    if marker == "dangling link":
        path.symlink_to(tmp_path / "missing")
    script = guard.replace("/etc/tos/network.env", str(path)) + "echo continued\n"
    done = subprocess.run(["bash", "-euc", script], capture_output=True, text=True)
    if marker == "none":
        assert (done.returncode, done.stdout) == (0, "continued\n")
    else:
        assert done.returncode == 1 and done.stdout.startswith("refused:")
        assert "continued" not in done.stdout
