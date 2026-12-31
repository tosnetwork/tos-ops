"""One-seat declarations and byte preservation of the other notice text."""

import hashlib
import json

import pytest
import tos_apply as apply
from ops_support import SCRIPTS

POLICY = """One person or organization may hold only one seat under
VALIDATOR-REWARD-TERMS.md ("Eligibility"); seats found to share an operator
are judged under those terms, and bundle intake (`tos-coordinator.py intake`)
already refuses a shared operator wallet, pool, ADNL id, consensus key or public IPv4."""
ACK = "I confirm seat {node} and that I operate no other seat in this test"


@pytest.mark.parametrize(
    "kind,node,old_ack,original_sha256",
    [
        (
            "seat",
            "ext-01",
            "I confirm seat ext-01",
            "5d861fc812b3fc7510acaa1721e20b662c681ea64905e85719c754417c06d7a8",
        ),
        (
            "standby",
            "sb-03",
            "I confirm standby sb-03",
            "f01df25b44f6bf1663b93f2bf877bcbc84a848b56505782942c6eb63231570de",
        ),
    ],
)
def test_seat_and_standby_confirm_only_one_seat(kind, node, old_ack, original_sha256):
    revisions = apply.build_revisions("a" * 40, "b" * 40)
    common = (node, "validator", "-1:" + "a" * 64, "<coordinator>", revisions)
    if kind == "seat":
        text = apply.seat_notice({"name": "operator", "seat": 2, "confirm": ["clock"]}, *common)
    else:
        profile = json.loads((SCRIPTS.parent / "network/profile.json").read_text())
        text = apply.standby_notice(
            {"name": "operator", "standby": 3}, *common[:-1], profile, revisions
        )
    assert f'"{ACK.format(node=node)}"' in text
    assert text.count(POLICY) == 1
    assert revisions in text
    # Undo only the requested additions: every remaining byte must match main.
    original = text.replace(POLICY + "\n\n", "").replace(ACK.format(node=node), old_ack)
    assert hashlib.sha256(original.encode()).hexdigest() == original_sha256


@pytest.mark.parametrize(
    "kind,entry,digest",
    [
        (
            "waiting",
            {"name": "operator", "position": 2},
            "0758ce62ff42f16b487968a3e749606e3f1e545edffbf4294766d7a68d32568d",
        ),
        (
            "waiting",
            {"name": "operator", "position": 2, "standby_eligible": False},
            "48e1b0f9640083ae17ff08137f8833996378212a306f441b8aafe92eefabdadd",
        ),
        (
            "ineligible",
            {"name": "operator", "failed": ["not independent"]},
            "3cf15bbe5eee09fd0a0b1a3fe63cc7fc2d4fa30a956b2c0ac163cf4013184a89",
        ),
    ],
)
def test_waiting_and_ineligible_notices_stay_byte_identical(kind, entry, digest):
    notice = apply.waiting_notice if kind == "waiting" else apply.ineligible_notice
    assert hashlib.sha256(notice(entry, "<coordinator>").encode()).hexdigest() == digest


# APPLY.md and OPERATOR.md point to the published seat list instead (owner decision
# 2026-12-02); the coordinator packet keeps the notice text for later campaigns.
@pytest.mark.parametrize("name", ["COORDINATION-PACKET-20261205.md", "COORDINATION-PACKET-20261221.md"])
def test_notice_templates_quote_the_same_confirmation(name):
    text = (SCRIPTS.parents[1] / "testnet" / name).read_text()
    assert ACK.format(node="<node>") in " ".join(text.split())
