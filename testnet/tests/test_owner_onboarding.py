"""Onboarding a seat whose owner signs on an offline machine: the pool deployment
and the two principal deposits through the owner's own tool, and the same
commands for a seat whose owner key is held here, which must not change."""

import hashlib
import json

from test_elections import (  # noqa: F401 (the fixtures)
    boarding,
    elections,
    onboard,
    pinned_tos,
)
from test_operator_onboarding import (  # noqa: F401 (external is a fixture)
    coordinator,
    coordinator_until_hand_off,
    external,
    operator,
)
from test_staged_funding import pool_id, second, set_elector

NANO = 10**9
ops = elections.ops


# ---------------------------------------------------------------- a seat whose key is held here


def ordinary_trace(b, capsys) -> dict:
    """Everything an onboarding leaves behind and shows: each journal line without
    its wall-clock stamp, each command the host was given, each message sent, the
    two public records and what was printed."""
    journal = b["ops"].journal
    lines = {
        path.stem: [
            {k: v for k, v in json.loads(line).items() if k != "utc"}
            for line in path.read_text().splitlines()
        ]
        for path in sorted(journal.dir.glob("*.jsonl"))
    }
    printed = capsys.readouterr()
    root = str(b["ceremony"].parent)
    return {
        "journal": lines,
        "host": b["host"].commands,
        "sent": b["chain"].sent,
        "pools": (b["ceremony"] / "pools.json").read_text(),
        "wallets": (b["ceremony"] / "wallets.json").read_text(),
        "stdout": printed.out.replace(root, "ROOT"),
        "stderr": printed.err.replace(root, "ROOT"),
    }


def digest(trace: dict) -> str:
    return hashlib.sha256(json.dumps(trace, sort_keys=True).encode()).hexdigest()


# Taken on the tree before any command of a seat with an offline owner reached the
# owner's tool: an onboarding over SSH, and an onboarding of an operator-run host
# followed by the second unit.
ORDINARY_SSH_TRACE = "9619340fb20b86e8d0711f157758f0bf141a6e03408501a49526bc08cfe54014"
ORDINARY_NO_HOST_TRACE = "b384f435ac3be27b3fd523ff1da0a8502c2e0fb4d5fcb9932cf303efb139fcdb"


def test_an_ordinary_onboarding_over_ssh_runs_and_records_what_it_always_did(
    boarding,  # noqa: F811
    capsys,
):
    b = boarding
    onboard(b)
    onboard(b)
    trace = ordinary_trace(b, capsys)
    assert len(trace["journal"]) == 5 and len(trace["sent"]) == 6
    assert digest(trace) == ORDINARY_SSH_TRACE


def test_an_ordinary_operator_run_onboarding_runs_and_records_what_it_always_did(
    external,  # noqa: F811
    capsys,
):
    b = external
    coordinator_until_hand_off(b)
    operator(b)
    coordinator(b)
    set_elector(b, past_members={pool_id(b): (10_002 * NANO, False)})
    second(b)
    trace = ordinary_trace(b, capsys)
    assert len(trace["journal"]) == 7
    assert digest(trace) == ORDINARY_NO_HOST_TRACE
