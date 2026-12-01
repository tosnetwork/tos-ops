"""Staged funding and the seat registry check (owner decision 68).

Onboarding funds each pool with one stake; `testnet-elections.py second-unit`
sends the second unit only once election 1's result is final, so no owner can
field a second pool in election 1. `participants` lists the open election's
participants and flags any pool that is not a registered seat. Both run against
the fake chain of test_elections.py.
"""

import argparse
import json
from pathlib import Path

import chainbuild
import fakechain
import pytest
import testnet_lib as lib
from test_elections import (  # noqa: F401 (boarding and pinned_tos are fixtures)
    NANO,
    boarding,
    elections,
    pinned_tos,
)
from test_operator_onboarding import (  # noqa: F401 (external is a fixture)
    coordinator,
    coordinator_until_hand_off,
    external,
    operator,
)

E = lib.load_profile()["elections"]
ELECTION_1 = 1_800_000_000
FOREIGN = "fe" * 32


def set_elector(b, elect=None, past_members=None):
    """The Elector's data on the fake chain: an open election and/or one past one."""
    past = []
    if past_members is not None:
        vset = chainbuild.validator_set(list(past_members), ELECTION_1, ELECTION_1 + 86400)
        past.append({"election_id": ELECTION_1, "set": vset, "members": past_members})
    account = b["chain"].account(elections.ELECTOR)
    account.update(
        state="active", code=fakechain.WALLET_CODE, data=chainbuild.elector_data(past, elect)
    )


def onboarded(b):
    coordinator_until_hand_off(b)
    operator(b)
    coordinator(b)


def second(b):
    return elections.second_unit(
        argparse.Namespace(**dict(vars(b["args"]), name="node-1")), b["ops"], 2, lib.load_profile()
    )


def pool_id(b):
    return b["pool"].split(":")[1]


def test_the_second_unit_waits_for_election_one(external):  # noqa: F811
    b = external
    onboarded(b)
    sent = len(b["chain"].sent)
    # Election 1 is open and not finished: nothing moves.
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {pool_id(b): 10_002 * NANO}})
    with pytest.raises(lib.TestnetError, match="election 1's result is not final"):
        second(b)
    assert len(b["chain"].sent) == sent
    assert b["ops"].journal.record("fund-second-node-1") is None


@pytest.mark.parametrize("phase", ["finished", "installed"])
def test_the_second_unit_goes_out_after_election_one(external, phase):  # noqa: F811
    b = external
    onboarded(b)
    if phase == "finished":
        set_elector(
            b,
            elect={
                "election_id": ELECTION_1,
                "participants": {pool_id(b): 10_002 * NANO},
                "finished": True,
            },
        )
    else:
        set_elector(b, past_members={pool_id(b): (10_002 * NANO, False)})
    before = b["chain"].account(b["pool"])["balance"]
    result = second(b)
    journal = b["ops"].journal
    assert journal.record("fund-second-node-1")["state"] == "settled"
    assert journal.record("fund-second-node-1")["value"] == E["second_unit_tos"] * NANO
    assert journal.record("principal2-node-1")["state"] == "settled"
    assert journal.record("principal2-node-1")["destination"] == b["pool"]
    assert b["chain"].account(b["pool"])["balance"] == before + E["second_unit_tos"] * NANO
    assert result["second_unit_nanotos"] == E["second_unit_tos"] * NANO
    # A rerun sends nothing.
    sent = len(b["chain"].sent)
    second(b)
    assert len(b["chain"].sent) == sent


def test_a_standby_gets_its_second_unit_only_once_elected(external, monkeypatch):  # noqa: F811
    """The standby owner holds its second unit from onboarding. It goes to the pool
    only when ConfigParam 34 holds the pool, and only if the pool still cannot fund a
    seat's stake with it; the bootstrap wallet sends nothing (no fund-second-)."""
    b = external
    onboarded(b)
    standby_set = Path(b["args"].ceremony) / elections.STANDBY_SET_FILE
    standby_set.write_text(json.dumps([{"validator_id": pool_id(b)}]))
    set_elector(b, past_members={pool_id(b): (10_000 * NANO, False)})
    elected = {"now": False}
    monkeypatch.setattr(elections, "pool_in_current_set", lambda ops, pool: elected["now"])
    sent = len(b["chain"].sent)
    with pytest.raises(lib.TestnetError, match="ConfigParam 34 does not hold"):
        second(b)
    assert len(b["chain"].sent) == sent
    elected["now"] = True
    b["chain"].account(b["owner"])["balance"] += E["standby_second_unit_tos"] * NANO
    # The pool still holds its unstaked funding: with the second unit it could fund a
    # seat's stake, so nothing moves.
    with pytest.raises(lib.TestnetError, match="could fund a seat's stake"):
        second(b)
    assert len(b["chain"].sent) == sent
    # Its first stake frozen in the Elector, the pool keeps a little; now it may.
    b["chain"].account(b["pool"])["balance"] = 2 * NANO
    second(b)
    journal = b["ops"].journal
    assert journal.record("fund-second-node-1") is None
    assert journal.record("principal2-node-1")["state"] == "settled"
    assert journal.record("principal2-node-1")["value"] == E["standby_second_unit_tos"] * NANO


def test_the_second_unit_needs_the_first_principal(external):  # noqa: F811
    b = external
    set_elector(b, past_members={pool_id(b): (10_002 * NANO, False)})
    with pytest.raises(lib.TestnetError, match="principal-node-1 is not settled"):
        second(b)
    assert b["chain"].sent == []


def test_onboarding_sends_one_stake_only(external):  # noqa: F811
    b = external
    onboarded(b)
    assert b["ops"].journal.record("principal-node-1")["value"] == E["pool_tos"] * NANO
    assert E["stake_tos"] <= E["pool_tos"] < 2 * E["stake_tos"]
    assert b["ops"].journal.record("fund-second-node-1") is None


def participants(b):
    return elections.participants(b["args"], b["ops"])


def test_participants_of_registered_seats_are_ok(external, capsys):  # noqa: F811
    b = external
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {pool_id(b): 10_002 * NANO}})
    result = participants(b)
    assert result["status"] == "OK" and result["flagged"] == []
    assert result["participants"] == [
        {
            "pool": b["pool"],
            "name": "node-1",
            "stake_nanotos": 10_002 * NANO,
            "registered": True,
            "standby": False,
            "standby_above_its_stake": False,
            "seat_below_its_stake": False,
        }
    ]
    assert result["standby_not_staking"] == [] and result["standby_pools_over_cap"] == []
    assert result["election_id"] == ELECTION_1


def test_a_seat_pool_staking_below_its_unit_is_flagged(external):  # noqa: F811
    """A seat that stakes the standby amount would let a standby take its place."""
    b = external
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {pool_id(b): 10_000 * NANO}})
    result = participants(b)
    assert result["status"] == "FLAG" and result["flagged"] == [b["pool"]]
    assert result["participants"][0]["seat_below_its_stake"] is True


def test_a_registered_standby_without_a_stake_is_listed(external):  # noqa: F811
    """A standby that does not stake misses that election (reward criterion S6)."""
    b = external
    standby_set = Path(b["args"].ceremony) / elections.STANDBY_SET_FILE
    standby_set.write_text(json.dumps([{"validator_id": pool_id(b)}]))
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    result = participants(b)
    assert result["standby_not_staking"] == ["node-1"]


def test_a_standby_pool_that_could_fund_a_seat_is_flagged(external, monkeypatch):  # noqa: F811
    """Each unelected election returns about 0.18 TOS more than was staked; a standby
    pool whose balance could fund a seat's stake must have the excess withdrawn."""
    b = external
    standby_set = Path(b["args"].ceremony) / elections.STANDBY_SET_FILE
    standby_set.write_text(json.dumps([{"validator_id": pool_id(b)}]))
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {pool_id(b): 10_000 * NANO}})
    seat = E["stake_tos"] * NANO
    balances = {b["pool"]: seat + elections.POOL_STORAGE_NANOTOS - 1}
    monkeypatch.setattr(b["ops"], "balance", lambda addr: balances[addr])
    assert participants(b)["standby_pools_over_cap"] == []
    balances[b["pool"]] += 1
    result = participants(b)
    assert result["status"] == "FLAG" and result["flagged"] == [b["pool"]]
    assert result["standby_pools_over_cap"][0]["balance_nanotos"] == balances[b["pool"]]


def test_a_standby_pool_staking_above_its_amount_is_flagged(external):  # noqa: F811
    """A standby pool is registered; a stake above the standby amount is flagged
    (and voids that operator's reward)."""
    b = external
    standby_set = Path(b["args"].ceremony) / elections.STANDBY_SET_FILE
    standby_set.write_text(json.dumps([{"validator_id": pool_id(b)}]))
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {pool_id(b): 10_000 * NANO}})
    result = participants(b)
    assert result["status"] == "OK"
    assert result["participants"][0]["standby"] is True
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {pool_id(b): 10_002 * NANO}})
    result = participants(b)
    assert result["status"] == "FLAG" and result["flagged"] == [b["pool"]]
    assert result["participants"][0]["standby_above_its_stake"] is True


def test_a_participant_outside_the_registry_is_flagged(external):  # noqa: F811
    b = external
    set_elector(
        b,
        elect={
            "election_id": ELECTION_1,
            "participants": {pool_id(b): 10_002 * NANO, FOREIGN: 10_002 * NANO},
        },
    )
    result = participants(b)
    assert result["status"] == "FLAG"
    assert result["flagged"] == [f"-1:{FOREIGN}"]
    flagged = next(r for r in result["participants"] if not r["registered"])
    assert flagged["name"] is None


def test_a_registered_seat_that_did_not_stake_is_listed(external):  # noqa: F811
    b = external
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {FOREIGN: 10_002 * NANO}})
    result = participants(b)
    assert result["registered_not_participating"] == ["node-1"]


def test_participants_needs_an_open_election(external):  # noqa: F811
    b = external
    set_elector(b, past_members={pool_id(b): (10_002 * NANO, False)})
    with pytest.raises(lib.TestnetError, match="no election is open"):
        participants(b)
