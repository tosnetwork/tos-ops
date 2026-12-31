"""Keep historical names out of current commands and protect both checkout layouts."""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HISTORICAL = {
    "testnet/APPLY.md",
    "testnet/SETUP-20261221.md",
    "testnet/VALIDATOR-REWARD-TERMS.md",
    "ops/network/profile-production-timing.json",
    "ops/network/profile.json",
    "local/evidence/stablecoin-acceptance/README.md",
    *(
        f"testnet/{doc}-{date}.md"
        for doc in ("ANNOUNCEMENT", "COORDINATION-PACKET", "REWARD-ACCEPTANCE")
        for date in ("20261205", "20261221")
    ),
}
LEGACY_OPERATOR = {
    "ops/scripts/tos-operator.py",
    "ops/tests/test_address_argv.py",
    "ops/tests/test_onefile_submission.py",
}
OLD = re.compile(
    rb"testnet-(?:operator|coordinator|dht|governance|elections)\.py|(?:check|watch)-testnet\.py"
    rb"|testnet_(?:support|lib|ops|owner|apply|bundle)|test_(?:check|watch)_testnet"
)


def test_current_files_use_current_names():
    paths = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    for name in paths:
        if not name or name in HISTORICAL:
            continue
        data = (ROOT / name).read_bytes()
        found = OLD.findall(data)
        if name != "testnet/scripts/testnet-" + "operator.py":
            assert not OLD.search(name.encode()), name
        assert found == ([b"testnet-" + b"operator.py"] if name in LEGACY_OPERATOR else []), name
        if name.startswith("ops/scripts/") or (name.startswith("ops/") and name.endswith(".md")):
            assert not re.search(
                rb"packet \(?section [\d.]+, step |packet \xc2\xa73\.5|#35-operator-steps"
                rb"|follow \[.*?\]\(\.\./testnet/",
                data,
                re.I,
            ), name


def test_previous_operator_finds_a_checkout_and_the_pointer_refuses():
    pointer = ROOT / "testnet/scripts" / ("testnet-" + "operator.py")
    assert (ROOT / ".git").exists() and pointer.is_file()
    result = subprocess.run([sys.executable, str(pointer)], capture_output=True, text=True)
    assert result.returncode != 0
    assert result.stderr.strip() == "Moved to ops/scripts/tos-operator.py"
