"""Staged funding and the seat registry check (owner decision 68).

Onboarding funds each pool with one stake; `tos-elections.py second-unit`
sends the second unit only once election 1's result is final, so no owner can
field a second pool in election 1. `participants` lists the open election's
participants and flags any pool that is not a registered seat. Both run against
the fake chain of test_elections.py.
"""

import argparse
import json
import time
from pathlib import Path

import chainbuild
import fakechain
import pytest
import tos_lib as lib
from ops_support import profile_fixture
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

E = profile_fixture()["elections"]
ELECTION_1 = 1_800_000_000
FOREIGN = "fe" * 32


def set_elector(b, elect=None, past_members=None, credits=None):
    """The Elector's data on the fake chain: an open election and/or one past one,
    and credits (unfrozen stakes)."""
    past = []
    if past_members is not None:
        vset = chainbuild.validator_set(list(past_members), ELECTION_1, ELECTION_1 + 86400)
        past.append({"election_id": ELECTION_1, "set": vset, "members": past_members})
    account = b["chain"].account(elections.ELECTOR)
    account.update(
        state="active",
        code=fakechain.WALLET_CODE,
        data=chainbuild.elector_data(past, elect, credits),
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
    with pytest.raises(lib.OpsError, match="election 1's result is not final"):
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
    summary = operator(b, standby=True)
    coordinator(b)
    path = Path(b["args"].ceremony).parent / "summary-node-1.json"
    path.write_text(json.dumps(summary))
    return path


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
    with pytest.raises(lib.OpsError, match="unpromoted standby"):
        second(b)


def vacate_args(b, name):
    return argparse.Namespace(**dict(vars(b["args"]), name=name, reason=None))


CLOSE = ELECTION_1 - 7200  # chainbuild's elect_close for ELECTION_1
SEAT_OWNER = "-1:" + "0e" * 32


def write_probes(b, synced_at=CLOSE - 4 * 3600, status="synced"):
    """standby-probe's JSON lines with one row for node-1."""
    path = Path(b["args"].ceremony).parent / "standby-samples.jsonl"
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(synced_at))
    row = {"node": "node-1", "status": status, "probed_utc": stamp}
    path.write_text(json.dumps({"rows": [row]}) + "\n")
    return path


def promote_args(b, name, vacated, summary=None, probes="default", cancel=False):
    if probes == "default":
        probes = write_probes(b)
    fields = dict(vars(b["args"]), name=name, vacated=vacated, summary=summary)
    return argparse.Namespace(**dict(fields, probes=probes, cancel=cancel))


def add_seat(b, monkeypatch, name="node-2", account="cd" * 32, state="complete", roles=None):
    """A second seat in pools.json, its vacancy recorded in `state`; its pool's roles on
    chain are `roles` (default: the owner holds the validator role, as vacate leaves it)."""
    ceremony = Path(b["args"].ceremony)
    pools = json.loads((ceremony / elections.POOLS_FILE).read_text())
    pools[name] = {"pool": f"-1:{account}", "owner": SEAT_OWNER, "operator": "x"}
    (ceremony / elections.POOLS_FILE).write_text(json.dumps(pools))
    if state is not None:
        elections._append_jsonl(
            ceremony,
            elections.VACANCIES_FILE,
            {"name": name, "validator_id": account, "state": state},
        )
    real = elections.pool_roles_both
    seat_roles = roles or (SEAT_OWNER, SEAT_OWNER)
    monkeypatch.setattr(
        elections,
        "pool_roles_both",
        lambda ops_, pool: seat_roles if pool == f"-1:{account}" else real(ops_, pool),
    )


def promote(b, summary, clock=CLOSE - 3600, name="node-1", **extra):
    return elections.promote(
        promote_args(b, name, "node-2", summary, **extra),
        b["ops"],
        2,
        lib.load_profile(),
        clock=lambda: clock,
    )


def test_promote_needs_a_recent_synced_probe(external, monkeypatch):  # noqa: F811
    b = external
    summary = standby_onboarded(b, monkeypatch)
    add_seat(b, monkeypatch)
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    now = CLOSE - 3600
    with pytest.raises(lib.OpsError, match="--probes"):
        promote(b, summary, probes=None)
    # Synced 8 h and 1 s ago: too old. Behind 1 h ago: not synced.
    stale = write_probes(b, synced_at=now - 8 * 3600 - 1)
    with pytest.raises(lib.OpsError, match="no synced standby-probe row in the last 8 h"):
        promote(b, summary, probes=stale)
    behind = write_probes(b, synced_at=now - 3600, status="behind")
    with pytest.raises(lib.OpsError, match="not ready"):
        promote(b, summary, probes=behind)
    assert elections._jsonl(Path(b["args"].ceremony), elections.PROMOTIONS_FILE) == []
    # Exactly 8 h ago is still alive.
    assert promote(b, summary, probes=write_probes(b, synced_at=now - 8 * 3600))["state"] == (
        "complete"
    )


def test_a_stuck_promotion_intent_can_be_cancelled(external, monkeypatch):  # noqa: F811
    b = external
    summary = standby_onboarded(b, monkeypatch)
    add_seat(b, monkeypatch)
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    ceremony = Path(b["args"].ceremony)
    # An intent whose funding never started (as if the run died after writing it).
    entry = {
        "name": "node-1",
        "validator_id": pool_id(b),
        "vacated": "node-2",
        "election_id": ELECTION_1,
        "state": "intent",
    }
    elections._append_jsonl(ceremony, elections.PROMOTIONS_FILE, entry)
    cancelled = promote(b, summary, cancel=True)
    assert cancelled["state"] == "cancelled"
    # The standby is out of the queue; the seat is free for the next standby.
    assert elections.standby_queue(ceremony) == []
    # A cancelled intent no longer stops the sweep's promotion check.
    unfinished = [
        e["name"]
        for e in elections.latest_states(ceremony, elections.PROMOTIONS_FILE).values()
        if e["state"] not in ("complete", "cancelled")
    ]
    assert unfinished == []
    # Once the principal is under way, cancelling is refused.
    elections._append_jsonl(ceremony, elections.PROMOTIONS_FILE, dict(entry, utc=1))
    b["ops"].journal.append("principal-node-1", {"state": "planned", "kind": "principal"})
    with pytest.raises(lib.OpsError, match="finish the promotion"):
        promote(b, summary, cancel=True)


def test_promote_funds_exactly_a_seat_and_makes_it_a_seat(external, monkeypatch):  # noqa: F811
    b = external
    summary = standby_onboarded(b, monkeypatch)
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    ceremony = Path(b["args"].ceremony)
    sent = len(b["chain"].sent)
    # Only an intent, not a complete vacancy: refused, nothing written or sent.
    add_seat(b, monkeypatch, state="intent")
    with pytest.raises(lib.OpsError, match="vacancy is not complete"):
        promote(b, summary)
    add_seat(b, monkeypatch)
    # Too close to the close, or the election already closed: refused.
    with pytest.raises(lib.OpsError, match="promotion_min_seconds_before_close"):
        promote(b, summary, clock=CLOSE - 60)
    with pytest.raises(lib.OpsError, match="promotion_min_seconds_before_close"):
        promote(b, summary, clock=CLOSE + 60)
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}, "finished": True})
    with pytest.raises(lib.OpsError, match="no election is open"):
        promote(b, summary)
    assert len(b["chain"].sent) == sent
    assert elections._jsonl(ceremony, elections.PROMOTIONS_FILE) == []
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    result = promote(b, summary)
    journal = b["ops"].journal
    assert journal.record("fund-promote-node-1")["value"] == E["pool_tos"] * NANO
    assert journal.record("principal-node-1")["value"] == E["pool_tos"] * NANO
    assert result["principal_nanotos"] == E["pool_tos"] * NANO
    # Intent, then complete once funded; from here on a seat.
    states = [e["state"] for e in elections._jsonl(ceremony, elections.PROMOTIONS_FILE)]
    assert states == ["intent", "complete"]
    assert elections.genesis_staking_account(ceremony, b["pool"]) == "external"
    set_elector(b, past_members={pool_id(b): (10_002 * NANO, False)})
    second(b)
    assert journal.record("fund-second-node-1")["value"] == E["second_unit_tos"] * NANO
    # A rerun of promote sends nothing more.
    sent = len(b["chain"].sent)
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    promote(b, summary)
    assert len(b["chain"].sent) == sent


def test_promote_rechecks_the_vacancy_on_chain(external, monkeypatch):  # noqa: F811
    b = external
    summary = standby_onboarded(b, monkeypatch)
    # The seat's validator role went back to its operator: not vacated.
    add_seat(b, monkeypatch, roles=(SEAT_OWNER, "-1:" + "77" * 32))
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    with pytest.raises(lib.OpsError, match="validator role is not its owner"):
        promote(b, summary)
    # A stake from the vacated seat in the open election: no promotion.
    add_seat(b, monkeypatch, state=None)
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {"cd" * 32: 10_002 * NANO}})
    with pytest.raises(lib.OpsError, match="node-2 has a stake"):
        promote(b, summary)
    assert b["ops"].journal.record("fund-promote-node-1") is None


def test_promote_takes_standby_one_first_and_an_unfunded_pool_only(external, monkeypatch):  # noqa: F811
    b = external
    summary = standby_onboarded(b, monkeypatch)
    ceremony = Path(b["args"].ceremony)
    add_seat(b, monkeypatch)
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    # Someone else is standby #1.
    ceremony.joinpath(elections.STANDBY_SET_FILE).write_text(
        json.dumps([{"validator_id": "ef" * 32}, {"validator_id": pool_id(b)}])
    )
    records = json.loads(ceremony.joinpath("genesis-records.json").read_text())
    ceremony.joinpath("genesis-records.json").write_text(
        json.dumps(records + [{"validator_id": "ef" * 32}])
    )
    pools = json.loads(ceremony.joinpath(elections.POOLS_FILE).read_text())
    pools["sb-dead"] = {"pool": "-1:" + "ef" * 32, "owner": SEAT_OWNER, "operator": "x"}
    ceremony.joinpath(elections.POOLS_FILE).write_text(json.dumps(pools))
    with pytest.raises(lib.OpsError, match="not standby #1: the next standby is sb-dead"):
        promote(b, summary)
    # Standby #1 is not ready: passed over with a reason, node-1 becomes next.
    with pytest.raises(lib.OpsError, match="--reason"):
        elections.skip_standby(
            argparse.Namespace(**dict(vars(b["args"]), name="sb-dead", reason=""))
        )
    elections.skip_standby(
        argparse.Namespace(**dict(vars(b["args"]), name="sb-dead", reason="not-ready"))
    )
    assert elections.standby_queue(ceremony) == [pool_id(b)]
    # A standby pool someone funded is refused until the coordinator withdraws it.
    b["chain"].account(b["pool"])["balance"] += 50 * NANO
    with pytest.raises(lib.OpsError, match="holds no principal"):
        promote(b, summary)
    assert b["ops"].journal.record("fund-promote-node-1") is None
    assert elections._jsonl(ceremony, elections.PROMOTIONS_FILE) == []


def test_an_ssh_standby_interrupted_after_deploy_pool_is_not_ready(boarding):  # noqa: F811
    """onboard() settles deploy-pool before it configures the pool, checks custody
    and enables the election task: only its completion record makes the standby
    ready, so an interrupted onboarding never gets a funded pool."""
    import test_elections as te

    b = boarding
    make_standby(b)
    real_run = b["host"].run

    def interrupted(command, timeout=300):
        if "enable-elections.sh" in command:
            raise lib.OpsError("ssh: connection lost")
        return real_run(command, timeout)

    b["host"].run = interrupted
    with pytest.raises(lib.OpsError, match="connection lost"):
        te.onboard(b)
    journal = b["ops"].journal
    assert ops_state(journal, "deploy-pool-node-1") == "settled"
    assert journal.record(journal.newest("deploy-pool-node-1"))["kind"] == "deploy-pool"
    operator = elections.read_pools(b["ceremony"])["node-1"]["operator"]
    args = argparse.Namespace(**dict(vars(b["args"]), probes=write_probes(b), summary=None))
    with pytest.raises(lib.OpsError, match="did not complete"):
        elections.standby_ready(args, b["ops"], "node-1", operator, clock=lambda: CLOSE)
    # The rerun finishes the onboarding and writes the record: now it is ready.
    b["host"].run = real_run
    with pytest.raises(lib.OpsError, match="--reenable-elections"):
        te.onboard(b)
    assert not elections._jsonl(b["ceremony"], elections.ONBOARD_COMPLETE_FILE)
    b["args"].reenable_elections = True
    te.onboard(b)
    assert elections._jsonl(b["ceremony"], elections.ONBOARD_COMPLETE_FILE)[0]["name"] == "node-1"
    elections.standby_ready(args, b["ops"], "node-1", operator, clock=lambda: CLOSE)


def test_promote_needs_a_ready_standby(external, monkeypatch):  # noqa: F811
    b = external
    summary = standby_onboarded(b, monkeypatch)
    add_seat(b, monkeypatch)
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    with pytest.raises(lib.OpsError, match="give its onboarding summary"):
        promote(b, None)
    bad = json.loads(summary.read_text())
    bad["elections_unit"] = "failed"
    summary.write_text(json.dumps(bad))
    with pytest.raises(lib.OpsError, match="elections_unit"):
        promote(b, summary)
    assert elections._jsonl(Path(b["args"].ceremony), elections.PROMOTIONS_FILE) == []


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
    with pytest.raises(lib.OpsError, match="not vacant"):
        elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: CLOSE - 7200)
    assert elections.vacated_validator_ids(b["ceremony"]) == set()
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    before = b["chain"].account(pool)["balance"]
    result = elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: CLOSE - 7200)
    journal = b["ops"].journal
    assert journal.record(f"vacate-validator-node-1-{ELECTION_1}")["state"] == "settled"
    assert journal.record("vacate-withdraw-node-1-1")["state"] == "settled"
    # The departed operator can never stake again; the free principal is home.
    assert elections.pool_roles_both(b["ops"], pool)[1] == b["owner"]
    assert b["chain"].account(pool)["balance"] < before - E["stake_tos"] * NANO
    assert account in elections.vacated_validator_ids(b["ceremony"])
    states = [e["state"] for e in elections._jsonl(b["ceremony"], elections.VACANCIES_FILE)]
    assert states == ["intent", "complete"]
    assert result["frozen_units"] == []
    # A frozen unit: nothing to recover before it unfreezes, then RECOVER_STAKE.
    set_elector(b, past_members={account: (10_002 * NANO, False)})
    unfreeze = ELECTION_1 + 3600
    early = elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: unfreeze - 1)
    assert early["sent"] == [] and early["frozen_units"][0]["unfreeze_at"] == unfreeze
    assert early["principal_recovered"] is False
    late = elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: unfreeze)
    assert late["sent"] == ["vacate-recover-node-1-1"]
    assert journal.record("vacate-recover-node-1-1")["value"] == (elections.RECOVER_MESSAGE_NANOTOS)
    # Released: the past entry is gone and the Elector holds a credit for the pool.
    # vacate must still recover it, and is done only once nothing is held.
    set_elector(b, credits={account: 10_002 * NANO})
    after = elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: unfreeze + 9)
    assert after["frozen_units"] == [] and after["elector_credit_nanotos"] == 10_002 * NANO
    # (The fake pool keeps the recovery message's value, so a withdrawal comes first.)
    assert after["sent"][-1] == "vacate-recover-node-1-2"
    assert after["principal_recovered"] is False
    set_elector(b)
    # The recovered value is withdrawn on the next run; the run after finds nothing.
    elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: unfreeze + 99)
    done = elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: unfreeze + 99)
    assert done["sent"] == [] and done["principal_recovered"] is True
    # A vacated seat gets no second unit.
    with pytest.raises(lib.OpsError, match="was vacated"):
        second(b)


def test_a_stale_takeover_plan_is_given_up_when_the_seat_staked_later(
    boarding,  # noqa: F811
    monkeypatch,
):
    b = boarding
    pool = vacate_world(b, monkeypatch)
    account, take = pool.split(":")[1], f"vacate-validator-node-1-{ELECTION_1}"
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    run = lambda: elections.vacate(  # noqa: E731
        vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: CLOSE - 7200
    )
    with monkeypatch.context() as m:
        m.setattr(elections, "sign_wallet_v3", lambda *a, **k: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            run()
    assert ops_state(b["ops"].journal, take) == "planned"
    later = ELECTION_1 + 3600
    set_elector(b, elect={"election_id": later, "participants": {account: 10_002 * NANO}})
    with pytest.raises(lib.OpsError, match=f"record --id {take} --abandoned"):
        run()
    b["chain"].tick()
    b["ops"].record_abandoned(take)
    assert run()["state"] == "cancelled"
    assert elections.pool_roles_both(b["ops"], pool)[1] != b["owner"]


def test_vacate_continues_an_unsettled_step_and_needs_a_retry_after_a_failure(
    boarding,  # noqa: F811
    monkeypatch,
):
    """A failed withdrawal is never succeeded by a new numbered step: vacate stops
    until a person authorizes `retry --step`, then runs that retry attempt, and only
    after it settles is the next step numbered."""
    import test_elections as te

    b = boarding
    pool = vacate_world(b, monkeypatch)
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: CLOSE - 7200)
    journal = b["ops"].journal
    assert elections._next_op_id(b["ops"], "vacate-withdraw-node-1") == "vacate-withdraw-node-1-2"
    # More principal arrives (a recovered unit); the pool refuses this withdrawal.
    accepting = b["chain"].behaviour[pool]
    b["chain"].behaviour[pool] = te.pool_behaviour(b["owner"], refuse=True)
    b["chain"].account(pool)["balance"] += 100 * NANO
    with pytest.raises(lib.OpsError):
        elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: CLOSE - 7000)
    step = "vacate-withdraw-node-1-2"
    assert ops_state(journal, step) == "failed"
    # A rerun neither opens a third step nor resends: it asks for a retry.
    with pytest.raises(lib.OpsError, match="retry --step"):
        elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: CLOSE - 7000)
    assert elections._next_op_id(b["ops"], "vacate-withdraw-node-1") == step
    assert journal.attempts("vacate-withdraw-node-1-3") == []
    # The retry attempt is continued, not skipped.
    b["ops"].retry(step, "the pool refused; fixed")
    b["chain"].behaviour[pool] = accepting
    result = elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: CLOSE - 7000)
    assert step in result["sent"]
    assert journal.newest(step) == f"{step}.attempt-2" and ops_state(journal, step) == "settled"
    assert journal.attempts("vacate-withdraw-node-1-3") == []
    # Settled: the next one is numbered 3, and only when there is more to withdraw.
    assert elections._next_op_id(b["ops"], "vacate-withdraw-node-1") == "vacate-withdraw-node-1-3"


def test_the_recover_body_is_the_same_on_every_attempt(tmp_path):
    first = elections.recover_stake_body(None, tmp_path).read_bytes()
    (tmp_path / "again").mkdir()
    assert elections.recover_stake_body(None, tmp_path / "again").read_bytes() == first
    s = lib.Slice(lib.parse_boc(first))
    assert s.bits(32) == 0x47657424 and s.bits(64) == elections.RECOVER_QUERY_ID


def ops_state(journal, step):
    return journal.record(journal.newest(step)).get("state")


def test_a_stake_in_the_gap_cancels_the_vacancy(boarding, monkeypatch):  # noqa: F811
    """The intent is recorded; the seat's stake lands before the validator role
    changes. The re-read finds it: the role goes back to the operator, the vacancy is
    cancelled, and promote would refuse."""
    b = boarding
    pool = vacate_world(b, monkeypatch)
    account = pool.split(":")[1]
    operator = elections.pool_roles_both(b["ops"], pool)[1]
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    real = elections.pool_staked_in
    monkeypatch.setattr(elections, "pool_staked_in", lambda ops_, acct, eid: True)
    result = elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: CLOSE - 7200)
    assert result["state"] == "cancelled"
    assert result["sent"] == [
        f"vacate-validator-node-1-{ELECTION_1}",
        f"vacate-restore-node-1-{ELECTION_1}",
    ]
    assert elections.pool_roles_both(b["ops"], pool)[1] == operator
    assert account not in elections.vacated_validator_ids(b["ceremony"])
    monkeypatch.setattr(elections, "pool_staked_in", real)
    assert elections.pool_staked_in(b["ops"], account, ELECTION_1) is False
    # A later election the seat misses: a new intent with its own role change, which
    # really moves the role again (the earlier, settled op id is not reused).
    later = ELECTION_1 + 86400
    set_elector(b, elect={"election_id": later, "participants": {}})
    result = elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: later - 9000)
    assert result["state"] == "complete"
    assert result["sent"][0] == f"vacate-validator-node-1-{later}"
    assert elections.pool_roles_both(b["ops"], pool)[1] == b["owner"]
    assert account in elections.vacated_validator_ids(b["ceremony"])


def test_a_restore_that_settled_before_its_record_ends_cancelled(boarding, monkeypatch):  # noqa: F811
    """The restore transaction settled, then the process died before `cancelled` was
    recorded. The rerun must finish as cancelled (not take the seat over again or
    refuse forever), and a later election's vacancy must still work."""
    b = boarding
    pool = vacate_world(b, monkeypatch)
    account = pool.split(":")[1]
    operator = elections.pool_roles_both(b["ops"], pool)[1]
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    real_staked, real_append = elections.pool_staked_in, elections._append_jsonl
    monkeypatch.setattr(elections, "pool_staked_in", lambda ops_, acct, eid: True)

    def dies_before_cancelled(ceremony, name, entry):
        if entry.get("state") == "cancelled":
            raise KeyboardInterrupt("killed after the restore settled")
        real_append(ceremony, name, entry)

    monkeypatch.setattr(elections, "_append_jsonl", dies_before_cancelled)
    with pytest.raises(KeyboardInterrupt):
        elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: CLOSE - 7200)
    journal = b["ops"].journal
    assert ops_state(journal, f"vacate-restore-node-1-{ELECTION_1}") == "settled"
    assert elections.pool_roles_both(b["ops"], pool)[1] == operator
    monkeypatch.setattr(elections, "_append_jsonl", real_append)
    sent = len(b["chain"].sent)
    result = elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: CLOSE - 7100)
    assert result["state"] == "cancelled" and len(b["chain"].sent) == sent
    assert elections.pool_roles_both(b["ops"], pool)[1] == operator
    states = [e["state"] for e in elections._jsonl(b["ceremony"], elections.VACANCIES_FILE)]
    assert states == ["intent", "cancelled"]
    # A later election the seat misses: its own intent and role change, complete.
    monkeypatch.setattr(elections, "pool_staked_in", real_staked)
    later = ELECTION_1 + 86400
    set_elector(b, elect={"election_id": later, "participants": {}})
    result = elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: later - 9000)
    assert result["state"] == "complete"
    assert elections.pool_roles_both(b["ops"], pool)[1] == b["owner"]
    assert account in elections.vacated_validator_ids(b["ceremony"])


def test_promote_resumes_after_the_principal_settled_before_complete(external, monkeypatch):  # noqa: F811
    """The principal settled, then the process died before `complete`: the rerun
    sends nothing more and records complete."""
    b = external
    summary = standby_onboarded(b, monkeypatch)
    add_seat(b, monkeypatch)
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    real_append = elections._append_jsonl

    def dies_before_complete(ceremony, name, entry):
        if name == elections.PROMOTIONS_FILE and entry.get("state") == "complete":
            raise KeyboardInterrupt("killed after the principal settled")
        real_append(ceremony, name, entry)

    monkeypatch.setattr(elections, "_append_jsonl", dies_before_complete)
    with pytest.raises(KeyboardInterrupt):
        promote(b, summary)
    assert ops_state(b["ops"].journal, "principal-node-1") == "settled"
    monkeypatch.setattr(elections, "_append_jsonl", real_append)
    sent = len(b["chain"].sent)
    assert promote(b, summary)["state"] == "complete"
    assert len(b["chain"].sent) == sent
    ceremony = Path(b["args"].ceremony)
    states = [e["state"] for e in elections._jsonl(ceremony, elections.PROMOTIONS_FILE)]
    assert states == ["intent", "complete"]
    # A completed promotion is not cancelled: --cancel only reports it.
    assert promote(b, summary, cancel=True)["state"] == "complete"
    assert elections._jsonl(ceremony, elections.PROMOTIONS_FILE)[-1]["state"] == "complete"


def test_a_vacancy_whose_election_failed_lapses(boarding, monkeypatch):  # noqa: F811
    """The intent's election produced no result and the next one is open: vacate
    stops with a clear message instead of asking for reruns forever; the role stays
    with the owner and the next check decides afresh."""
    b = boarding
    pool = vacate_world(b, monkeypatch)
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    monkeypatch.setattr(elections, "pool_staked_in", lambda ops_, acct, eid: None)
    with pytest.raises(lib.OpsError, match="neither open nor recorded"):
        elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: CLOSE - 7200)
    later = ELECTION_1 + 86400
    set_elector(b, elect={"election_id": later, "participants": {}})
    with pytest.raises(lib.OpsError, match=f"lapsed.*election {later}'s check"):
        elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: later - 9000)
    assert elections.pool_roles_both(b["ops"], pool)[1] == b["owner"]
    states = [e["state"] for e in elections._jsonl(b["ceremony"], elections.VACANCIES_FILE)]
    assert states == ["intent", "lapsed"]


def test_an_excused_seat_is_not_vacated(boarding, monkeypatch):  # noqa: F811
    b = boarding
    vacate_world(b, monkeypatch)
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    args = argparse.Namespace(
        **dict(
            vars(b["args"]),
            name="node-1",
            election_id=ELECTION_1,
            exception="X2",
            reason="team-caused outage",
        )
    )
    with pytest.raises(lib.OpsError, match="X1 to X6"):
        elections.excuse(argparse.Namespace(**dict(vars(args), exception="X9")))
    elections.excuse(args)
    with pytest.raises(lib.OpsError, match="recorded exception X2"):
        elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: CLOSE - 7200)
    assert b["ops"].journal.record(f"vacate-validator-node-1-{ELECTION_1}") is None
    result = elections.participants(b["args"], b["ops"], clock=lambda: CLOSE - 7200)
    assert result["seats_without_stake"] == [] and result["seats_excused"] == ["node-1"]


def test_the_second_unit_needs_the_first_principal(external):  # noqa: F811
    b = external
    set_elector(b, past_members={pool_id(b): (10_002 * NANO, False)})
    with pytest.raises(lib.OpsError, match="principal-node-1 is not settled"):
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
    # The first unit, unfrozen, is a credit now: still waiting, still no vacancy.
    set_elector(
        b,
        elect={"election_id": ELECTION_1 + 86400, "participants": {}},
        past_members={FOREIGN: (10_002 * NANO, False)},
        credits={pool_id(b): 10_002 * NANO},
    )
    assert participants(b)["seats_waiting_for_second_unit"] == ["node-1"]


def test_a_promoted_standby_that_never_staked_is_a_seat_without_stake(external):  # noqa: F811
    """Promoted in a later election, its first stake never went in: other elections
    have results, but none holds this pool's unit, so no second unit explains the
    missing stake. It is a vacancy, not a seat waiting for its second unit."""
    b = external
    make_standby(b)
    ceremony = Path(b["args"].ceremony)
    entry = {"name": "node-1", "validator_id": pool_id(b), "vacated": "node-2"}
    elections._append_jsonl(ceremony, elections.PROMOTIONS_FILE, dict(entry, state="complete"))
    set_elector(
        b,
        elect={"election_id": ELECTION_1 + 86400, "participants": {}},
        past_members={FOREIGN: (10_002 * NANO, False)},
    )
    result = participants(b)
    assert result["seats_without_stake"] == ["node-1"]
    assert result["seats_waiting_for_second_unit"] == []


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
    with pytest.raises(lib.OpsError, match="no election is open"):
        participants(b)


MOVED = "-1:" + "6a" * 32


def hold_role(b, wallet):
    """The pool's validator role moved to `wallet` (CHANGE_VALIDATOR_ADDRESS)."""
    b["chain"].account(b["pool"])["data"] = lib.cell_from_bits(
        elections.address_bits(b["owner"]) + elections.address_bits(wallet)
    )


def test_the_second_unit_reaches_a_pool_whose_role_moved(external):  # noqa: F811
    """A seat moved to a new host: the pool still derives from the recorded operator,
    and its role is the new wallet's. The second unit goes out all the same."""
    b = external
    onboarded(b)
    set_elector(b, past_members={pool_id(b): (10_002 * NANO, False)})
    hold_role(b, MOVED)
    # A change the ceremony did not record is refused: nobody approved that wallet.
    with pytest.raises(lib.OpsError, match="reports roles"):
        second(b)
    entry = {
        "id": "change-node-1-1",
        "name": "node-1",
        "pool": b["pool"],
        "previous": b["host"].operator,
        "validator": MOVED,
    }
    (b["ceremony"] / lib.VALIDATOR_CHANGES_FILE).write_text(json.dumps(entry) + "\n")
    before = b["chain"].account(b["pool"])["balance"]
    second(b)
    assert b["ops"].journal.record("principal2-node-1")["state"] == "settled"
    assert b["chain"].account(b["pool"])["balance"] == before + E["second_unit_tos"] * NANO


def test_no_second_unit_while_the_owner_holds_the_role(external):  # noqa: F811
    b = external
    onboarded(b)
    set_elector(b, past_members={pool_id(b): (10_002 * NANO, False)})
    hold_role(b, b["owner"])
    with pytest.raises(lib.OpsError, match="reports roles"):
        second(b)
    assert b["ops"].journal.record("principal2-node-1") is None or (
        b["ops"].journal.record("principal2-node-1")["state"] != "settled"
    )


def test_a_cancelled_vacancy_of_a_moved_seat_restores_the_new_wallet(boarding, monkeypatch):  # noqa: F811
    """The seat moved to a new host's wallet before the vacancy check; its stake lands
    in the gap. The role goes back to the wallet the vacancy took it from (the
    journal's `previous`), not to the operator pools.json records."""
    b = boarding
    pool = vacate_world(b, monkeypatch)
    b["chain"].account(pool)["data"] = lib.cell_from_bits(
        elections.address_bits(b["owner"]) + elections.address_bits(MOVED)
    )
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    monkeypatch.setattr(elections, "pool_staked_in", lambda ops_, acct, eid: True)
    result = elections.vacate(vacate_args(b, "node-1"), b["ops"], 2, clock=lambda: CLOSE - 7200)
    assert result["state"] == "cancelled"
    taken = b["ops"].journal.record(f"vacate-validator-node-1-{ELECTION_1}")
    assert taken["previous"] == MOVED
    assert elections.pool_roles_both(b["ops"], pool)[1] == MOVED


def moved_standby(b, monkeypatch):
    """A standby onboarded, then moved to a new host: its pool's role is MOVED, the
    change recorded as change-validator records it. Returns the old host's summary."""
    summary = standby_onboarded(b, monkeypatch)
    add_seat(b, monkeypatch)
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    hold_role(b, MOVED)
    entry = {
        "id": "change-node-1-1",
        "name": "node-1",
        "pool": b["pool"],
        "previous": b["host"].operator,
        "validator": MOVED,
    }
    (b["ceremony"] / lib.VALIDATOR_CHANGES_FILE).write_text(json.dumps(entry) + "\n")
    return summary


def test_a_moved_standby_is_promoted_on_its_new_hosts_summary(external, monkeypatch):  # noqa: F811
    b = external
    old = moved_standby(b, monkeypatch)
    b["chain"].wallet(MOVED, NANO)
    new = old.with_name("summary-node-1-moved.json")
    new.write_text(json.dumps(dict(json.loads(old.read_text()), operator_wallet=MOVED)))
    # The old host's summary names the deployment wallet: not the host that holds
    # the role now.
    with pytest.raises(lib.OpsError, match=r"\['operator_wallet'\] differ"):
        promote(b, old)
    assert b["ops"].journal.record("principal-node-1") is None
    result = promote(b, new)
    assert result["state"] == "complete"
    assert b["ops"].journal.record("principal-node-1")["state"] == "settled"


def test_a_moved_standby_whose_new_wallet_is_not_active_is_not_promoted(external, monkeypatch):  # noqa: F811
    """The new host never initialized its wallet: the old host's summary must not
    stand in for it, and nothing is funded."""
    b = external
    old = moved_standby(b, monkeypatch)
    sent = len(b["chain"].sent)
    with pytest.raises(lib.OpsError, match=f"operator wallet {MOVED} is not active"):
        promote(b, old)
    assert len(b["chain"].sent) == sent
    assert b["ops"].journal.record("principal-node-1") is None
    assert b["ops"].journal.record("fund-promote-node-1") is None
