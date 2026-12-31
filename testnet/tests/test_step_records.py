"""A settled step counts only as the step its name says.

Any command that takes an operation id can write a record under any name. Where a
command decides by "STEP-NAME is settled" that a message may be signed, the
record is compared with what that step is for the seat: who pays whom how much,
and the evidence of its settlement (elections.onboarding_step_plans,
Operations.settled_as). A settled record under that name that is anything else:
nothing is signed, nothing is sent, and the refusal names the operation and what
differs.
"""

import argparse

import pytest
import testnet_lib as lib
from test_elections import NANO, boarding, elections, pinned_tos  # noqa: F401 (fixtures)
from test_join import give_back, taken_back  # noqa: F401 (taken_back is a fixture)
from test_operator_onboarding import (  # noqa: F401 (external is a fixture)
    coordinator,
    coordinator_until_hand_off,
    external,
    operator,
)
from test_staged_funding import (
    ELECTION_1,
    add_seat,
    onboarded,
    pool_id,
    promote,
    second,
    set_elector,
    standby_onboarded,
)

ops = elections.ops
OTHER = "-1:" + "5e" * 32
PROFILE = lib.load_profile()
AMOUNTS = lib.pool_amounts(PROFILE, False)


def moved(b) -> tuple:
    """What a command may not change when it refuses: the messages sent, and every
    line of the journal."""
    journal = b["ops"].journal.path("x").parent
    lines = sorted((p.name, p.read_bytes()) for p in journal.iterdir() if p.is_file())
    return len(b["chain"].sent), lines


def election_one_is_final(b) -> None:
    set_elector(b, past_members={pool_id(b): (10_002 * NANO, False)})


# ---------------------------------------------------------------- the sequence, by commands alone


def test_a_payment_named_like_the_first_principal_releases_no_second_unit(external):  # noqa: F811
    """No journal line is written by hand: a bootstrap payment to some other account
    settles under the name of a seat's first principal, and the seat never got one.
    `second-unit` then pays nothing."""
    b = external
    election_one_is_final(b)
    squat = dict(to=OTHER, amount="1", label="other", op_id="principal-node-1", dry_run=False)
    elections.fund(argparse.Namespace(**dict(vars(b["args"]), **squat)), b["ops"], 2)
    record = b["ops"].journal.record("principal-node-1")
    assert record["state"] == "settled" and record["destination"] == OTHER
    before = moved(b)
    with pytest.raises(ops.OperationRefused) as refused:
        second(b)
    message = str(refused.value)
    assert message.startswith(
        "operation principal-node-1 is settled and is not the step its name says"
    )
    for field in ("'kind': ('fund', 'principal')", "'destination'", "'wallet'", "'value'"):
        assert field in message
    assert message.endswith("nothing was signed, sent or handed over")
    assert moved(b) == before
    assert b["ops"].journal.record("fund-second-node-1") is None


# ---------------------------------------------------------------- every read that lets value move

# What a settled record under a step's name can be instead of that step.
NOT_THE_STEP = {
    "another kind": lambda record: {"kind": "owner-fund"},
    "another destination": lambda record: {"destination": OTHER},
    "another amount": lambda record: {"value": record["value"] + NANO},
    "another payer": lambda record: {"wallet": OTHER},
    "no evidence": lambda record: {"evidence": {}},
    "no transaction of the wallet": lambda record: {
        "evidence": {k: v for k, v in record["evidence"].items() if k != "wallet_tx"}
    },
    "no transaction of the destination": lambda record: {
        "evidence": {k: v for k, v in record["evidence"].items() if k != "destination_tx"}
    },
}
NAMED = {
    "another kind": "'kind'",
    "another destination": "'destination'",
    "another amount": "'value'",
    "another payer": "'wallet'",
    "no evidence": "evidence.wallet_tx",
    "no transaction of the wallet": "evidence.wallet_tx",
    "no transaction of the destination": "evidence.destination_tx",
}


def stop_before_the_owner_pays(monkeypatch):
    """A run that ends where the owner's message to the pool would be signed: its
    conditions refuse once."""
    real = elections.verify_pool_both

    def refuse(*args, **kwargs):
        raise lib.TestnetError("not now")

    monkeypatch.setattr(elections, "verify_pool_both", refuse)
    return lambda: monkeypatch.setattr(elections, "verify_pool_both", real)


def before_the_principal(b, monkeypatch):
    """onboard --no-host with every step settled but the principal, which the
    seat's group does not allow yet."""
    real = elections.joined_seat_may_be_funded

    def wait(*args, **kwargs):
        raise elections.WaitingForSeats("not now")

    monkeypatch.setattr(elections, "joined_seat_may_be_funded", wait)
    with pytest.raises(elections.WaitingForSeats, match="^not now$"):
        coordinator(b)
    monkeypatch.setattr(elections, "joined_seat_may_be_funded", real)
    assert b["ops"].journal.record("deploy-pool-node-1")["state"] == "settled"
    assert b["ops"].journal.record("principal-node-1") is None
    return lambda: coordinator(b)


def before_the_second_principal(b, monkeypatch):
    """second-unit with the owner paid and the second principal planned."""
    onboarded(b)
    election_one_is_final(b)
    go_on = stop_before_the_owner_pays(monkeypatch)
    with pytest.raises(lib.TestnetError, match="^not now$"):
        second(b)
    go_on()
    assert b["ops"].journal.record("fund-second-node-1")["state"] == "settled"
    assert b["ops"].journal.record("principal2-node-1")["state"] == "planned"
    return lambda: second(b)


def before_the_second_unit(b, monkeypatch):
    """second-unit after election 1, nothing of it journaled."""
    onboarded(b)
    election_one_is_final(b)
    return lambda: second(b)


def before_the_promotion(b, monkeypatch):
    """promote of a standby that is ready, into a seat that was vacated."""
    summary = standby_onboarded(b, monkeypatch)
    add_seat(b, monkeypatch)
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    return lambda: promote(b, summary)


# (the command and where it stands, the step whose record it reads): each of these
# reads decides whether a key held here signs a payment.
GATING_READS = [
    (before_the_principal, "fund-op"),
    (before_the_principal, "fund-owner"),
    (before_the_principal, "activate-owner"),
    (before_the_principal, "deploy-pool"),
    (before_the_second_unit, "principal"),
    (before_the_second_principal, "fund-second"),
    (before_the_promotion, "fund-op"),
    (before_the_promotion, "fund-owner"),
    (before_the_promotion, "activate-owner"),
    (before_the_promotion, "deploy-pool"),
]


def changed(b, label: str, how: str) -> None:
    """The settled record of `label`, with one thing that is not the step's."""
    journal = b["ops"].journal
    record = journal.record(label)
    assert record["state"] == "settled"
    journal.append(label, dict(NOT_THE_STEP[how](record), state="settled"))


# A wallet's own deployment has no other account, and no transaction of one.
CASES = [
    (stand, step, how)
    for stand, step in GATING_READS
    for how in sorted(NOT_THE_STEP)
    if (step, how) != ("activate-owner", "no transaction of the destination")
]


@pytest.mark.parametrize(
    "stand,step,how", CASES, ids=[f"{s.__name__}-{step}-{how}" for s, step, how in CASES]
)
def test_a_settled_record_that_is_not_the_step_moves_nothing(  # noqa: PLR0913
    external,  # noqa: F811
    monkeypatch,
    stand,
    step,
    how,
):
    b = external
    run = stand(b, monkeypatch)
    label = f"{step}-node-1"
    changed(b, label, how)
    before = moved(b)
    with pytest.raises(ops.OperationRefused) as refused:
        run()
    message = str(refused.value)
    assert message.startswith(f"operation {label} is settled"), message
    assert NAMED[how] in message and "nothing was signed, sent or handed over" in message
    assert moved(b) == before


@pytest.mark.parametrize("how", sorted(NOT_THE_STEP))
def test_no_principal_is_returned_on_a_record_that_is_not_the_first_principal(taken_back, how):  # noqa: F811
    b = taken_back
    changed(b, "principal-node-1", how)
    before = moved(b)
    with pytest.raises(ops.OperationRefused) as refused:
        give_back(b, group=["ext-02"])
    message = str(refused.value)
    assert message.startswith("operation principal-node-1 is settled"), message
    assert NAMED[how] in message
    assert moved(b) == before


def test_the_steps_as_their_commands_journal_them_count(external, monkeypatch):  # noqa: F811
    """The other side: every record a real onboarding, promotion-free, leaves is the
    step its name says, for the seat's own amounts."""
    b = external
    onboarded(b)
    election_one_is_final(b)
    second(b)
    state = elections.step_states(b["args"], b["ops"], PROFILE)
    journal = b["ops"].journal
    for step in ("fund-op", "fund-owner", "activate-owner", "deploy-pool", "principal"):
        assert state("node-1", step) == "settled"
    for step in ("fund-second", "principal2"):
        assert state("node-1", step) == "settled"
    assert state("node-1", "fund-promote") is None
    assert journal.record("fund-owner-node-1")["value"] == AMOUNTS["owner_funding"]
    with pytest.raises(lib.TestnetError, match="fund-extra-node-1 is no step of a seat's"):
        elections.onboarding_step_plans(b["ceremony"], PROFILE, "node-1", "fund-extra")
    # A seat that never was a standby has no promotion funding: a settled record
    # of that name is nothing of its onboarding.
    journal.append("fund-promote-node-1", dict(journal.record("fund-second-node-1")))
    with pytest.raises(ops.OperationRefused, match="this seat has no step fund-promote-node-1"):
        state("node-1", "fund-promote")


def test_a_step_that_is_not_settled_is_read_as_before(external):  # noqa: F811
    b = external
    state = elections.step_states(b["args"], b["ops"], PROFILE)
    assert state("node-1", "principal") is None
    b["ops"].journal.append("principal-node-1", {"state": "planned", "kind": "fund"})
    assert state("node-1", "principal") == "planned"


def test_a_step_of_another_seat_is_not_asked_of_this_one(external):  # noqa: F811
    b = external
    _, settled, require = elections.journal_steps(b["args"], b["ops"], "node-1", PROFILE)
    for ask in (settled, require):
        with pytest.raises(lib.TestnetError, match="^fund-op-node-2 is not a step of node-1$"):
            ask("fund-op-node-2")
    assert settled("fund-op-node-1") is False


def test_an_owners_order_counts_with_its_request_and_its_result(external):  # noqa: F811
    """The record of an order an offline owner signed carries no transactions: what
    its settlement journals is the request and the tool's result."""
    b = external
    journal, operations = b["ops"].journal, b["ops"]
    plan = {"kind": "principal", "wallet": OTHER, "destination": b["pool"], "value": NANO}
    order = dict(plan, signer=ops.OFFLINE_SIGNER, state="settled")
    journal.append("an-order", dict(order, request_hash="ab" * 32, result={"ok": True}))
    assert operations.settled_as("an-order", [plan])["id"] == "an-order"
    for lacking, named in (
        ({"request_hash": None}, "request_hash"),
        ({"request_hash": ""}, "request_hash"),
        ({"result": None}, "result"),
    ):
        journal.append("an-order", dict(lacking, state="settled"))
        with pytest.raises(ops.OperationRefused) as refused:
            operations.settled_as("an-order", [plan])
        assert str(refused.value).startswith(
            f"operation an-order is settled without the evidence of its settlement ({named})"
        )
        journal.append("an-order", {"request_hash": "ab" * 32, "result": {}, "state": "settled"})
        assert operations.settled_as("an-order", [plan])
    # One of several forms of a step is enough, and the closest one is named.
    other = dict(plan, kind="owner-deploy-pool", value=2 * NANO)
    assert operations.settled_as("an-order", [other, plan])
    with pytest.raises(ops.OperationRefused, match=r"\{'value': \(1000000000, 3000000000\)\}"):
        operations.settled_as("an-order", [other, dict(plan, value=3 * NANO)])
    # A message signed here is not excused from its transactions by that field.
    journal.append("an-order", {"signer": None, "state": "settled"})
    with pytest.raises(ops.OperationRefused, match="evidence.wallet_tx, evidence.destination_tx"):
        operations.settled_as("an-order", [plan])


# ---------------------------------------------------------------- the units a pool was given


def squat(b, label):
    """A bootstrap payment to another account that settles under `label`: the
    command `fund --id`, no journal line written by hand."""
    paid = dict(to=OTHER, amount="1", label="other", op_id=label, dry_run=False)
    elections.fund(argparse.Namespace(**dict(vars(b["args"]), **paid)), b["ops"], 2)
    assert b["ops"].journal.record(label)["state"] == "settled"


def test_a_payment_named_like_the_second_principal_sends_no_extra_unit(taken_back):  # noqa: F811
    """A seat has its one principal in its pool, and its owner holds another unit.
    A payment to some other account settles under the name of the second principal:
    the pool does not count as given two units, and return-principal sends nothing."""
    b = taken_back
    named = dict(group=["ext-02"])
    unit = PROFILE["elections"]["stake_tos"] * NANO
    assert give_back(b, **named)["nanotos"] > unit
    assert give_back(b, **named)["nanotos"] == 0
    b["chain"].account(b["owner"])["balance"] = 10_015 * NANO
    assert give_back(b, **named)["nanotos"] == 0
    squat(b, "principal2-node-1")
    before = moved(b)
    message = "^operation principal2-node-1 is settled and is not the step its name says"
    for dry in (True, False):
        with pytest.raises(ops.OperationRefused, match=message):
            give_back(b, dry_run=dry, **named)
    with pytest.raises(ops.OperationRefused, match=message):
        elections.principal_due(b["args"], b["ops"], "node-1", b["pool"])
    assert moved(b) == before and b["ops"].journal.record("return-node-1-2") is None


@pytest.mark.parametrize("how", sorted(NOT_THE_STEP))
def test_a_unit_counts_only_by_a_principal_that_is_that_step(external, how):  # noqa: F811
    b = external
    onboarded(b)
    election_one_is_final(b)
    second(b)
    unit = PROFILE["elections"]["stake_tos"] * NANO
    assert elections.principal_due(b["args"], b["ops"], "node-1", b["pool"]) == unit
    for step in ("principal", "principal2"):
        record = b["ops"].journal.record(f"{step}-node-1")
        changed(b, f"{step}-node-1", how)
        with pytest.raises(ops.OperationRefused, match=f"^operation {step}-node-1 is settled"):
            elections.principal_due(b["args"], b["ops"], "node-1", b["pool"])
        restored = {k: record[k] for k in ("kind", "destination", "value", "wallet", "evidence")}
        b["ops"].journal.append(f"{step}-node-1", dict(restored, state="settled"))
    assert elections.principal_due(b["args"], b["ops"], "node-1", b["pool"]) == unit


# ---------------------------------------------------------------- the seats that can stand


def test_a_seat_counts_as_one_that_can_stand_only_with_a_principal_to_come_or_its_own(
    boarding,  # noqa: F811
):
    """A seat whose key is held here, pool deployed. With its first principal still
    to come it counts, as it always did; with that principal failed (a person must
    start another attempt), or with a settled record of that name that is not its
    principal, it has no unit and none is on its way: it is not counted. The
    question itself is never refused by another seat's record."""
    b = boarding
    (b["ceremony"] / elections.STANDBY_SET_FILE).write_text("[]")
    b["chain"].account(b["pool"])["state"] = "active"
    unit = PROFILE["elections"]["stake_tos"] * NANO
    journal = b["ops"].journal

    def count() -> int:
        return elections.seats_that_can_stand(b["args"], b["ops"], unit, 2_000_000_000)

    assert journal.record("principal-node-1") is None and count() == 1
    plan = elections.onboarding_step_plans(b["ceremony"], PROFILE, "node-1", "principal")[-1]
    journal.append("principal-node-1", dict(plan, state="planned"))
    assert count() == 1
    journal.append("principal-node-1", {"state": "failed"})
    assert count() == 0
    # Another attempt, started by a person, is a principal to come again.
    journal.append("principal-node-1.attempt-2", dict(plan, state="planned"))
    assert count() == 1
    # A payment to another account that settled under the name.
    paid = {"kind": "fund", "wallet": plan["wallet"], "destination": OTHER, "value": NANO}
    evidence = {"wallet_tx": "ab" * 32, "destination_tx": "cd" * 32}
    journal.append("principal-node-1.attempt-3", dict(paid, state="planned"))
    journal.append("principal-node-1.attempt-3", {"state": "settled", "evidence": evidence})
    b["chain"].account(b["pool"])["balance"] = unit + 2 * NANO
    assert count() == 0
