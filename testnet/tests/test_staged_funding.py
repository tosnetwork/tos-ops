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


def make_standby(b):
    standby_set = Path(b["args"].ceremony) / elections.STANDBY_SET_FILE
    standby_set.write_text(json.dumps([{"validator_id": pool_id(b)}]))


def standby_onboarded(b, monkeypatch):
    """node-1 registered as a standby, onboarded by both sides with no principal."""
    import test_operator_onboarding as too

    make_standby(b)
    message = coordinator_until_hand_off(b)
    assert message.rstrip().splitlines()[-2].strip().endswith("--standby")
    monkeypatch.setattr(too.operator_tool, "standby_liteserver_key", lambda: "A" * 43 + "=")
    operator(b, standby=True)
    coordinator(b)


def test_a_standby_is_onboarded_with_no_principal(external, monkeypatch):  # noqa: F811
    b = external
    standby_onboarded(b, monkeypatch)
    journal = b["ops"].journal
    assert journal.record("principal-node-1") is None
    owner_funding = journal.record("fund-owner-node-1")["value"]
    assert owner_funding == (E["pool_owner_reserve_tos"] + E["pool_deploy_tos"]) * NANO
    assert b["chain"].account(b["pool"])["balance"] <= lib.standby_pool_cap_nanotos(
        lib.load_profile()
    )
    # The election task is enabled with --standby, set to a seat's stake, idle.
    enable = [c for c in b["host"].commands if "enable-elections.sh" in c]
    assert len(enable) == 1 and enable[0].endswith("--standby")
    # No second unit for an unpromoted standby.
    set_elector(b, past_members={FOREIGN: (10_002 * NANO, False)})
    with pytest.raises(lib.TestnetError, match="unpromoted standby"):
        second(b)


def vacate_args(b, name):
    return argparse.Namespace(**dict(vars(b["args"]), name=name, reason=None))


def promote_args(b, name, vacated):
    return argparse.Namespace(**dict(vars(b["args"]), name=name, vacated=vacated))


CLOSE = ELECTION_1 - 7200  # chainbuild's elect_close for ELECTION_1


def add_vacated_seat(b, name="node-2", account="cd" * 32):
    ceremony = Path(b["args"].ceremony)
    pools = json.loads((ceremony / elections.POOLS_FILE).read_text())
    pools[name] = {"pool": f"-1:{account}", "owner": "-1:" + "0" * 64, "operator": "x"}
    (ceremony / elections.POOLS_FILE).write_text(json.dumps(pools))
    elections._append_jsonl(
        ceremony, elections.VACANCIES_FILE, {"name": name, "validator_id": account}
    )


def test_promote_funds_exactly_a_seat_and_makes_it_a_seat(external, monkeypatch):  # noqa: F811
    b = external
    standby_onboarded(b, monkeypatch)
    profile = lib.load_profile()
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    ceremony = Path(b["args"].ceremony)
    # Not vacated yet: refused, nothing sent.
    sent = len(b["chain"].sent)
    with pytest.raises(lib.TestnetError, match="node-2 is not vacated"):
        ceremony.joinpath(elections.POOLS_FILE).write_text(
            json.dumps(
                dict(
                    json.loads(ceremony.joinpath(elections.POOLS_FILE).read_text()),
                    **{"node-2": {"pool": "-1:" + "cd" * 32}},
                )
            )
        )
        elections.promote(
            promote_args(b, "node-1", "node-2"), b["ops"], 2, profile, clock=lambda: CLOSE - 3600
        )
    add_vacated_seat(b)
    # Too close to the election's close: refused.
    with pytest.raises(lib.TestnetError, match="promotion_min_seconds_before_close"):
        elections.promote(
            promote_args(b, "node-1", "node-2"), b["ops"], 2, profile, clock=lambda: CLOSE - 60
        )
    assert len(b["chain"].sent) == sent
    result = elections.promote(
        promote_args(b, "node-1", "node-2"), b["ops"], 2, profile, clock=lambda: CLOSE - 3600
    )
    journal = b["ops"].journal
    assert journal.record("fund-promote-node-1")["value"] == E["pool_tos"] * NANO
    assert journal.record("principal-node-1")["value"] == E["pool_tos"] * NANO
    assert result["principal_nanotos"] == E["pool_tos"] * NANO
    # From here on a seat: the role, the second unit on the seat schedule.
    assert elections.genesis_staking_account(ceremony, b["pool"]) == "external"
    assert elections._jsonl(ceremony, elections.PROMOTIONS_FILE)[0]["vacated"] == "node-2"
    set_elector(b, past_members={pool_id(b): (10_002 * NANO, False)})
    second(b)
    assert journal.record("fund-second-node-1")["value"] == E["second_unit_tos"] * NANO
    # A rerun of promote sends nothing more.
    sent = len(b["chain"].sent)
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    elections.promote(
        promote_args(b, "node-1", "node-2"), b["ops"], 2, profile, clock=lambda: CLOSE - 3600
    )
    assert len(b["chain"].sent) == sent


def test_promote_takes_standby_one_first_and_an_unfunded_pool_only(external, monkeypatch):  # noqa: F811
    b = external
    standby_onboarded(b, monkeypatch)
    profile = lib.load_profile()
    ceremony = Path(b["args"].ceremony)
    add_vacated_seat(b)
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    # Someone else is standby #1.
    ceremony.joinpath(elections.STANDBY_SET_FILE).write_text(
        json.dumps([{"validator_id": "ef" * 32}, {"validator_id": pool_id(b)}])
    )
    records = json.loads(ceremony.joinpath("genesis-records.json").read_text())
    ceremony.joinpath("genesis-records.json").write_text(
        json.dumps(records + [{"validator_id": "ef" * 32}])
    )
    with pytest.raises(lib.TestnetError, match="not standby #1"):
        elections.promote(
            promote_args(b, "node-1", "node-2"), b["ops"], 2, profile, clock=lambda: CLOSE - 3600
        )
    make_standby(b)
    # A standby pool someone funded is refused until the coordinator withdraws it.
    b["chain"].account(b["pool"])["balance"] += 50 * NANO
    with pytest.raises(lib.TestnetError, match="holds no principal"):
        elections.promote(
            promote_args(b, "node-1", "node-2"), b["ops"], 2, profile, clock=lambda: CLOSE - 3600
        )
    assert b["ops"].journal.record("fund-promote-node-1") is None


def vacate_world(b, monkeypatch):
    """node-1 onboarded over SSH as a seat; its pool obeys WITHDRAW, CHANGE_VALIDATOR
    and RECOVER_STAKE like single-nominator-code.fc (fake bodies, no fift)."""
    import test_elections as te

    te.onboard(b)
    pool = elections.read_pools(b["ceremony"])["node-1"]["pool"]
    withdraw = te.pool_behaviour(b["owner"])
    change = te.change_pool_behaviour(b["owner"])

    def behave(chain, address, account, message, in_msg):
        body = message.get("_body")
        op = lib.Slice(body).bits(32) if body is not None and body.bits >= 32 else None
        if op == 0x1001:
            change(chain, address, account, message, in_msg)
            account["roles_override"] = None
        else:
            withdraw(chain, address, account, message, in_msg)

    b["chain"].behaviour[pool] = behave

    def body(path_name, bits):
        def make(*args, **kwargs):
            work = args[-1] if isinstance(args[-1], Path) else kwargs["work"]
            path = work / path_name
            path.write_bytes(lib.serialize_boc(lib.cell_from_bits(bits(*args))))
            return path

        return make

    monkeypatch.setattr(
        elections,
        "change_validator_body",
        body(
            "cv.boc",
            lambda args, validator, work: (
                format(0x1001, "032b") + format(1, "064b") + elections.address_bits(validator)
            ),
        ),
    )
    monkeypatch.setattr(
        elections,
        "withdraw_body",
        body(
            "w.boc",
            lambda args, amount, work: (
                format(0x1000, "032b") + format(1, "064b") + fakechain.coins_bits(10**18)
            ),
        ),
    )
    monkeypatch.setattr(
        elections,
        "recover_stake_body",
        body("r.boc", lambda args, work: format(0x47657424, "032b") + format(1, "064b")),
    )
    return pool


def test_a_vacated_seat_loses_its_validator_role_and_principal(boarding, monkeypatch):  # noqa: F811
    b = boarding
    pool = vacate_world(b, monkeypatch)
    account = pool.split(":")[1]
    # A seat with a stake in the open election is not vacant.
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {account: 10_002 * NANO}})
    with pytest.raises(lib.TestnetError, match="not vacant"):
        elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: CLOSE - 7200)
    assert elections.vacated_validator_ids(b["ceremony"]) == set()
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    before = b["chain"].account(pool)["balance"]
    result = elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: CLOSE - 7200)
    journal = b["ops"].journal
    assert journal.record("vacate-validator-node-1")["state"] == "settled"
    assert journal.record("vacate-withdraw-node-1-1")["state"] == "settled"
    # The departed operator can never stake again; the free principal is home.
    assert elections.pool_roles_both(b["ops"], pool)[1] == b["owner"]
    assert b["chain"].account(pool)["balance"] < before - E["stake_tos"] * NANO
    assert account in elections.vacated_validator_ids(b["ceremony"])
    assert result["frozen_units"] == []
    # A frozen unit: nothing to recover before it unfreezes, then RECOVER_STAKE.
    set_elector(b, past_members={account: (10_002 * NANO, False)})
    unfreeze = ELECTION_1 + 3600
    early = elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: unfreeze - 1)
    assert early["sent"] == [] and early["frozen_units"][0]["unfreeze_at"] == unfreeze
    late = elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: unfreeze)
    assert late["sent"] == ["vacate-recover-node-1-1"]
    assert journal.record("vacate-recover-node-1-1")["value"] == (elections.RECOVER_MESSAGE_NANOTOS)
    # A vacated seat gets no second unit, and the team pool is never vacated.
    with pytest.raises(lib.TestnetError, match="was vacated"):
        second(b)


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
            "seat_below_its_stake": False,
        }
    ]
    assert result["seats_without_stake"] == []
    assert result["unpromoted_standby_holding_principal"] == []
    assert result["election_id"] == ELECTION_1


def test_a_seat_pool_staking_below_its_unit_is_flagged(external):  # noqa: F811
    b = external
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {pool_id(b): 10_001 * NANO}})
    result = participants(b)
    assert result["status"] == "FLAG" and result["flagged"] == [b["pool"]]
    assert result["participants"][0]["seat_below_its_stake"] is True


def test_a_seat_without_a_stake_is_a_vacancy_and_standby_one_is_next(external):  # noqa: F811
    b = external
    ceremony = Path(b["args"].ceremony)
    ceremony.joinpath(elections.STANDBY_SET_FILE).write_text(
        json.dumps([{"validator_id": "ab" * 32}])
    )
    records = json.loads(ceremony.joinpath("genesis-records.json").read_text())
    ceremony.joinpath("genesis-records.json").write_text(
        json.dumps(records + [{"validator_id": "ab" * 32}])
    )
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    result = elections.participants(b["args"], b["ops"], clock=lambda: CLOSE - 7200)
    assert result["seats_without_stake"] == ["node-1"]
    assert result["next_standby"] == "-1:" + "ab" * 32
    assert result["seconds_to_close"] == 7200
    # An unpromoted standby is not a seat: its missing stake is no vacancy.
    assert "-1:" + "ab" * 32 not in result["seats_without_stake"]


def test_a_seat_waiting_for_its_second_unit_is_no_vacancy(external):  # noqa: F811
    """After election 1 a seat whose second unit has not been sent cannot stake while
    its first is frozen: the coordinator's delay, never a vacancy."""
    b = external
    onboarded(b)
    set_elector(
        b,
        elect={"election_id": ELECTION_1 + 86400, "participants": {}},
        past_members={pool_id(b): (10_002 * NANO, False)},
    )
    result = participants(b)
    assert result["seats_without_stake"] == []
    assert result["seats_waiting_for_second_unit"] == ["node-1"]


def test_an_unpromoted_standby_holding_principal_or_staking_is_flagged(external):  # noqa: F811
    b = external
    make_standby(b)
    cap = lib.standby_pool_cap_nanotos(lib.load_profile())
    b["chain"].account(b["pool"])["balance"] = cap
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    assert participants(b)["status"] == "OK"
    b["chain"].account(b["pool"])["balance"] = cap + 1
    result = participants(b)
    assert result["status"] == "FLAG" and result["flagged"] == [b["pool"]]
    assert result["unpromoted_standby_holding_principal"][0]["balance_nanotos"] == cap + 1
    # Any stake from an unpromoted standby is flagged too.
    b["chain"].account(b["pool"])["balance"] = cap
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {pool_id(b): 10_002 * NANO}})
    assert participants(b)["flagged"] == [b["pool"]]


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
