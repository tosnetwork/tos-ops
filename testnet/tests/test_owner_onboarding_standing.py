"""What another seat may rely on about the onboarding of a seat whose owner signs
on an offline machine: one answer, read from the journal, the request
directories and the chain, to "would its onboarding go on now, with which step".
The answer is held here against the onboarding commands themselves, run right
after the question against the stand-in for the owner's tool, in every state a
step of the onboarding can be left in."""

import argparse
import copy
import fcntl
import json
import os
import subprocess
import tempfile
from typing import NamedTuple

import fakechain
import pytest
import test_owner_onboarding as boarding_tests
import testnet_lib as lib
import testnet_owner as towner
from offline_owner import SEAT, seat  # noqa: F401 (seat is a fixture)
from test_elections import (  # noqa: F401 (the fixtures)
    boarding,
    elections,
    elector_idle,
    pinned_tos,
)
from test_owner_onboarding import (
    AMOUNTS,
    DEPLOY,
    PRINCIPAL,
    PROFILE,
    SECOND,
    election_one_is_final,
    no_host,
    onboarded,
    operator_is_ready,
    second_unit,
    ssh,
)
from test_staged_funding import set_elector

NANO = 10**9
ops = elections.ops
FUND_OP, FUND_OWNER, FUND_SECOND = f"fund-op-{SEAT}", f"fund-owner-{SEAT}", f"fund-second-{SEAT}"
FIRST, SECOND_UNIT = elections.FIRST_UNIT, elections.SECOND_UNIT
UNIT = int(PROFILE["elections"]["stake_tos"]) * NANO


class Crash(BaseException):
    """A run that stops where it stands."""


def earlier_ceremony(s, name, wallets) -> str:
    """The directory of an earlier epoch's ceremony that records these wallets."""
    directory = s.ceremony.parent / name
    directory.mkdir()
    (directory / lib.WALLETS_FILE).write_text(json.dumps(wallets))
    return str(directory)


@pytest.fixture(autouse=True)
def an_earlier_epoch(request):
    """The seat's onboarding is told one earlier epoch, which used other wallets:
    its first run records it, and the answer is given with that record."""
    if "seat" in request.fixturenames:
        s = request.getfixturevalue("seat")
        s.args.previous_ceremony = [earlier_ceremony(s, "earlier", {"op-old": "-1:" + "0e" * 32})]


def history_is_recorded(s) -> None:
    """As the first lines of the seat's own onboarding record it."""
    elections.seat_history(s.ceremony, elections.previous_wallets(s.args))


class Case(NamedTuple):
    """One step of the onboarding: the command that takes it, the part of the
    onboarding it belongs to, and what must have happened before the command."""

    step: str
    command: object
    unit: str
    before: object


def host_is_ready(s) -> None:
    operator_is_ready(s)


CASES = {
    "deploy-pool": Case(DEPLOY, no_host, FIRST, host_is_ready),
    "principal": Case(PRINCIPAL, no_host, FIRST, host_is_ready),
    "principal2": Case(SECOND, second_unit, SECOND_UNIT, onboarded),
}
FUNDINGS = {
    "fund-op": Case(FUND_OP, no_host, FIRST, host_is_ready),
    "fund-owner": Case(FUND_OWNER, no_host, FIRST, host_is_ready),
    "fund-second": Case(FUND_SECOND, second_unit, SECOND_UNIT, onboarded),
}


def run(s, case):
    return case.command(s)


def waits(s, case) -> str:
    with pytest.raises(towner.OwnerWaiting) as caught:
        run(s, case)
    return str(caught.value)


def profile_now() -> dict:
    """The profile the commands run with, and the questions are asked with."""
    return boarding_tests.PROFILE


def another_profile(monkeypatch, **more_tos) -> None:
    """From now on the commands and the questions go by a profile in which each of
    these amounts of elections is that many TOS more: a valid one, planned anew."""
    other = copy.deepcopy(PROFILE)
    for key, more in more_tos.items():
        other["elections"][key] += more
    plan = lib.election_plan(other, external=4)
    other["elections"]["bootstrap_wallet_tos"] = plan["bootstrap_wallet_tos"]
    other["genesis"]["total_supply_tos"] = plan["total_supply_tos"]
    monkeypatch.setattr(boarding_tests, "PROFILE", other)


def another_amount(s, step) -> None:
    """The step was journaled with one nanotos less than its command names now."""

    def less(order_args):
        return dict(order_args, amount_nanotos=order_args["amount_nanotos"] - 1)

    record = s.journal.record(s.newest(step))
    fields = {"value": record["value"] - 1}
    if "order_args" in record:
        fields["order_args"] = less
    s.journaled_otherwise(step, **fields)


def standing(s, case):
    return elections.offline_onboarding_standing(s.args, s.ops, SEAT, case.unit, profile_now())


def everything_in(directory) -> dict:
    """Every file and directory under `directory`, with what each file holds."""
    return {
        str(path.relative_to(directory)): path.read_bytes() if path.is_file() else None
        for path in sorted(directory.rglob("*"))
    }


def no_program(*args, **kwargs):
    pytest.fail(f"the question ran a program or made a temporary file: {args}")


def answer(s, case) -> bool:
    """Whether the onboarding's standing says that this step is next and would go
    on now. The question asks the tool nothing, runs no program, makes no
    temporary file, and leaves the ceremony's directory, every file of it, as it
    was."""
    calls, sent, before = s.calls(), list(s.chain.sent), everything_in(s.ceremony)
    journal = str(s.journal.dir.relative_to(s.ceremony))
    if journal not in before:
        # A ceremony without a journal: taking its lock makes the empty directory
        # and the empty lock file, and nothing else.
        before.update({journal: None, f"{journal}/.lock": b""})
    with pytest.MonkeyPatch.context() as m:
        m.setattr(subprocess, "Popen", no_program)
        m.setattr(tempfile, "mkdtemp", no_program)
        m.setattr(tempfile, "mkstemp", no_program)
        now = standing(s, case)
    assert s.calls() == calls and s.chain.sent == sent
    assert everything_in(s.ceremony) == before
    assert ops.Journal.held_here == set()
    return now.proceeds and now.step == case.step


def counted(s, returning=()) -> int:
    """How many seats another seat's check finds able to stand: this ceremony has
    the one seat. The check loads the profile itself, as every command's does."""
    profile = s.ceremony.parent / "profile.json"
    profile.write_text(json.dumps(profile_now()))
    args = argparse.Namespace(**dict(vars(s.args), profile=str(profile)))
    return elections.seats_that_can_stand(args, s.ops, UNIT, 2_000_000_000, returning)


def its_turn(s, case) -> None:
    """Every step before this one is settled, and nothing of this one exists."""
    case.before(s)
    real = elections.offline_owner_order

    def stop(args, operations, name, operation, step, *rest, **more):
        if step == case.step:
            raise Crash()
        return real(args, operations, name, operation, step, *rest, **more)

    with pytest.MonkeyPatch.context() as m:
        m.setattr(elections, "offline_owner_order", stop)
        with pytest.raises(Crash):
            s.finish(lambda: run(s, case))
    assert case.step not in s.states()


def crash_at(monkeypatch, op_id, point) -> None:
    def stop(i, p):
        if (i, p) == (op_id, point):
            raise Crash()

    monkeypatch.setattr(ops, "crash_point", stop)


def stopped(point, *, signed=False, expire=False, unknown=False):
    """The step's command run until it stops at `point`."""

    def reach(s, monkeypatch, case):
        if unknown:
            s.edit(lambda state: state.update(on_send="unknown"))
        if signed or expire:
            waits(s, case)
        if signed:
            s.sign(case.step)
        if expire:
            s.fate(case.step, "expired")
        crash_at(monkeypatch, case.step, point)
        with pytest.raises(Crash):
            run(s, case)
        monkeypatch.setattr(ops, "crash_point", lambda i, p: None)

    return reach


def nothing_yet(s, monkeypatch, case):
    pass


def handed_over(s, monkeypatch, case):
    waits(s, case)


def signed_order_here(s, monkeypatch, case):
    waits(s, case)
    s.sign(case.step)


def withheld(s, monkeypatch, case):
    stopped("request")(s, monkeypatch, case)
    with pytest.raises(lib.TestnetError, match="is not to be signed or sent"):
        run(s, case)


def withheld_and_signed(s, monkeypatch, case):
    withheld(s, monkeypatch, case)
    s.sign(case.step)


def result_unknown(s, monkeypatch, case):
    s.edit(lambda state: state.update(on_send="unknown"))
    signed_order_here(s, monkeypatch, case)
    waits(s, case)


def order_failed(s, monkeypatch, case):
    s.edit(lambda state: state.update(on_send="failed"))
    signed_order_here(s, monkeypatch, case)
    with pytest.raises(lib.TestnetError, match=f"operation {case.step} failed"):
        run(s, case)
    s.edit(lambda state: state.update(on_send="confirmed"))


def failed_and_retried(s, monkeypatch, case):
    order_failed(s, monkeypatch, case)
    s.orders.retry(case.step, "the pool was not ready")


def order_settled(s, monkeypatch, case):
    signed_order_here(s, monkeypatch, case)
    try:
        run(s, case)
    except towner.OwnerWaiting:
        pass  # the request of the step after this one


def closed_as_not_executed(s, monkeypatch, case):
    handed_over(s, monkeypatch, case)
    current = s.view(case.step).current
    s.journal.append(
        case.step,
        {
            "state": "closed-manual",
            "by": "owner-close",
            "generation": current.number,
            "request_hash": current.request_hash,
            "manual": {"verdict": "not-executed"},
        },
    )


def given_up(s, monkeypatch, case):
    stopped("planned")(s, monkeypatch, case)
    s.orders.abandon(case.step, "another plan", "a person", lambda *a: None)


def expired_and_given_up(s, monkeypatch, case):
    stopped("closed", expire=True)(s, monkeypatch, case)
    s.orders.abandon(case.step, "another plan", "a person", lambda *a: None)


# state -> (how it is reached from the step's turn, the journal state of the
# step's newest attempt it leaves)
ORDER_STATES = {
    "nothing yet": (nothing_yet, None),
    "stopped at planned": (stopped("planned"), "planned"),
    "stopped at prepare": (stopped("prepare"), "planned"),
    "stopped at request": (stopped("request"), "planned"),
    "stopped at prepared": (stopped("prepared"), "prepared"),
    "handed over": (handed_over, "prepared"),
    "signed order here": (signed_order_here, "prepared"),
    "withheld": (withheld, "prepared"),
    "withheld and signed": (withheld_and_signed, "prepared"),
    "stopped at close": (stopped("close", expire=True), "prepared"),
    "stopped at closed": (stopped("closed", expire=True), "planned"),
    "stopped at send": (stopped("send", signed=True), "prepared"),
    "stopped at broadcast": (stopped("broadcast", signed=True), "broadcast"),
    "stopped at sent": (stopped("sent", signed=True), "broadcast"),
    "stopped at sent, unknown": (stopped("sent", signed=True, unknown=True), "broadcast"),
    "stopped at settle": (stopped("settle", signed=True), "broadcast"),
    "stopped at settled": (stopped("settled", signed=True), "settled"),
    "result unknown": (result_unknown, "broadcast"),
    "failed": (order_failed, "failed"),
    "failed and retried": (failed_and_retried, "planned"),
    "closed as not executed": (closed_as_not_executed, "closed-manual"),
    "given up": (given_up, "closed-manual"),
    "expired and given up": (expired_and_given_up, "closed-manual"),
    "settled": (order_settled, "settled"),
}
# The cells in which the command goes on and the answer for others is still "no":
# what became of a request that is out is known only by asking the owner's tool,
# which the answer never does. No cell may differ the other way.
ANSWER_NO_COMMAND_GOES_ON = {
    ("signed order here", False),
    ("stopped at send", False),
    # The journal says sent, the tool was never asked to: the command finds the
    # request unused and sends it.
    ("stopped at broadcast", False),
}


def expire_every_request(s, step) -> bool:
    """The owner's tool will prove every request of the step that it has not run
    expired. False when there is none."""
    sent = set(s.state()["sent"])
    unsent = [
        digest
        for digest, entry in s.state()["requests"].items()
        if entry["operation"].startswith(step) and digest not in sent
    ]

    def expire_unsent(state):
        for digest in unsent:
            state["requests"][digest]["fate"] = "expired"

    s.edit(expire_unsent)
    return bool(unsent)


def asks(s, case) -> set[str]:
    """What the command, run now, asks the owner's tool for this step: to prepare
    a request, to send its signed order, both or neither."""
    before = len(s.calls())
    try:
        run(s, case)
    except (lib.TestnetError, OSError):
        # A refusal, or a write that the system refused: nothing went on.
        pass
    mine = [argv for argv in s.calls()[before:] if any(case.step in word for word in argv)]
    asked = {"prepare" for argv in mine if "prepare" in argv}
    return asked | {"send" for argv in mine if "submit" in argv and "--no-broadcast" not in argv}


def goes_on(s, case) -> bool:
    """Whether the command, run now, asks the owner's tool to prepare a request of
    this step or to send its signed order."""
    return bool(asks(s, case))


def may_be_funded(s) -> bool:
    """Whether another seat takes this one as a seat that was given a principal, or
    may have been."""
    set_elector({"chain": s.chain})
    elector_idle(s.chain)
    account = s.pool.split(":")[1]
    return account in elections.other_funded_seats(s.ops, s.ceremony, "00" * 32, UNIT)


# How the plan a step was journaled with comes to differ from the one its command
# builds now. The profile names another amount for the order while the owner is
# funded with the same sum (one TOS more for the order, one less of the reserve);
# the second unit is the stake of a seat and cannot be another amount in a valid
# profile, so there the journaled line itself names another amount.
ANOTHER_PLAN = {
    "deploy-pool": lambda s, m: another_profile(m, pool_deploy_tos=1, pool_owner_reserve_tos=-1),
    "principal": lambda s, m: another_profile(m, pool_tos=1, pool_owner_reserve_tos=-1),
    "principal2": lambda s, m: another_amount(s, SECOND),
}
PLANS = ["the plan journaled", "another plan now"]


@pytest.mark.parametrize("plan", PLANS)
@pytest.mark.parametrize("expired", [False, True], ids=["not expired", "expiry provable"])
@pytest.mark.parametrize("state", sorted(ORDER_STATES))
@pytest.mark.parametrize("order", sorted(CASES))
def test_the_answer_for_an_order_is_yes_only_where_its_own_command_would_go_on(
    seat,  # noqa: F811
    monkeypatch,
    order,
    state,
    expired,
    plan,
):
    s, case = seat, CASES[order]
    its_turn(s, case)
    reach, journaled = ORDER_STATES[state]
    reach(s, monkeypatch, case)
    assert s.states().get(s.newest(case.step)) == journaled
    if expired and not expire_every_request(s, case.step):
        pytest.skip("no request of the step could still expire")
    differs = plan == "another plan now"
    if differs:
        if journaled is None:
            pytest.skip("nothing is journaled that could differ")
        ANOTHER_PLAN[order](s, monkeypatch)
        now = standing(s, case)
        assert "exists with another plan (differing: ['order_args', 'value'])" in str(now.refusal)
        assert now.step == case.step
    said = answer(s, case)
    # Another seat counts this one, before its first principal has settled, in
    # exactly the cells in which its onboarding would ask the owner for that
    # principal now.
    if case.step == PRINCIPAL and s.states().get(s.newest(PRINCIPAL)) != "settled":
        assert counted(s) == int(said)
    funded = case.step == PRINCIPAL and may_be_funded(s)
    asked = asks(s, case)
    command = bool(asked)
    if case.step == PRINCIPAL and "send" in asked:
        # A principal is never sent from a state in which another seat takes this
        # one as surely not funded.
        assert funded
    if differs:
        # A plan never changes under its name: in no state does the command go on
        # with another one, and the answer says so in every one of them.
        assert (said, command) == (False, False)
    elif (state, expired) in ANSWER_NO_COMMAND_GOES_ON:
        assert (said, command) == (False, True)
    else:
        assert said == command


def test_every_crash_point_and_every_final_state_is_a_row_of_that_table():
    points = {state.split(",")[0].removeprefix("stopped at ") for state in ORDER_STATES}
    assert points >= set(towner.CRASH_POINTS)
    journaled = {state for _, state in ORDER_STATES.values()}
    assert journaled == {None, "planned", "prepared", "broadcast", *towner.FINISHED_STATES}
    assert {case.step for case in CASES.values()} == {DEPLOY, PRINCIPAL, SECOND}


# ---------------------------------------------------------------- the steps the bootstrap wallet signs
#
# fund-owner- and fund-second- are signed here, by the same run of the command. A
# run that stopped after signing is for a person (reconcile, then record or
# resubmit), and the answer says "not now" for it as the command does.


def funding_stopped(point):
    def reach(s, monkeypatch, case):
        crash_at(monkeypatch, case.step, point)
        with pytest.raises(Crash):
            run(s, case)
        monkeypatch.setattr(ops, "crash_point", lambda i, p: None)

    return reach


def funding_failed(s, monkeypatch, case):
    funding_stopped("planned")(s, monkeypatch, case)
    s.journal.append(case.step, {"state": "failed", "evidence": {"form": "never ran"}})


def funding_retried(s, monkeypatch, case):
    funding_failed(s, monkeypatch, case)
    retry = dict(vars(s.args), command="retry", step=case.step, reason="it never ran")
    elections.manual(argparse.Namespace(**retry), s.ops)


def funding_settled(s, monkeypatch, case):
    try:
        run(s, case)
    except towner.OwnerWaiting:
        pass  # the request of the owner's order after it


FUNDING_STATES = {
    "nothing yet": (nothing_yet, None),
    "stopped at planned": (funding_stopped("planned"), "planned"),
    "stopped at signed": (funding_stopped("signed"), "signed"),
    "stopped at broadcast": (funding_stopped("broadcast"), "broadcast"),
    "failed": (funding_failed, "failed"),
    "failed and retried": (funding_retried, "planned"),
    "settled": (funding_settled, "settled"),
}


def funding_turn(s, case) -> None:
    """Every step before this funding is settled, and nothing of it exists."""
    case.before(s)
    real = elections.fund_from_bootstrap

    def stop(args, operations, global_id, steps, op_id, *rest):
        if op_id == case.step:
            raise Crash()
        return real(args, operations, global_id, steps, op_id, *rest)

    with pytest.MonkeyPatch.context() as m:
        m.setattr(elections, "fund_from_bootstrap", stop)
        with pytest.raises(Crash):
            s.finish(lambda: run(s, case))
    assert case.step not in s.states()


def funds(s, case) -> bool:
    """Whether the command, run now, has the bootstrap wallet sign this step."""
    before = len(s.journal.lines(s.newest(case.step))) if case.step in s.states() else 0
    try:
        run(s, case)
    except lib.TestnetError:
        pass
    lines = s.journal.lines(s.newest(case.step)) if s.states().get(case.step) else []
    return any(line.get("state") == "signed" for line in lines[before:])


# As ANOTHER_PLAN, for the parameters a funding was journaled with: the profile
# names another amount for the operator or another reserve for the owner; the
# second unit cannot be another amount there, so its journaled line names one.
OTHER_PARAMETERS = {
    "fund-op": lambda s, m: another_profile(m, operator_funding_tos=1),
    "fund-owner": lambda s, m: another_profile(m, pool_owner_reserve_tos=1),
    "fund-second": lambda s, m: another_amount(s, FUND_SECOND),
}


@pytest.mark.parametrize("plan", PLANS)
@pytest.mark.parametrize("state", sorted(FUNDING_STATES))
@pytest.mark.parametrize("funding", sorted(FUNDINGS))
def test_the_answer_for_a_funding_is_yes_only_where_its_own_command_would_sign_it(
    seat,  # noqa: F811
    monkeypatch,
    funding,
    state,
    plan,
):
    s, case = seat, FUNDINGS[funding]
    funding_turn(s, case)
    reach, journaled = FUNDING_STATES[state]
    reach(s, monkeypatch, case)
    assert s.states().get(s.newest(case.step)) == journaled
    if plan == "another plan now":
        if journaled is None:
            pytest.skip("nothing is journaled that could differ")
        OTHER_PARAMETERS[funding](s, monkeypatch)
        now = standing(s, case)
        assert "exists with other parameters: {'value'" in str(now.refusal)
        assert now.step == case.step
        assert not answer(s, case) and not funds(s, case)
        return
    said = answer(s, case)
    assert said == funds(s, case)
    assert said == (journaled in (None, "planned"))


# ---------------------------------------------------------------- a step journaled with another plan


def test_a_principal_planned_with_another_amount_is_not_one_to_come(seat, monkeypatch):  # noqa: F811
    """The owner is funded and its pool deployed, the first principal is planned and
    nothing of it is prepared; then the profile names one TOS more for the principal
    and one less for the owner's reserve. The command refuses the plan under its
    name, so no other seat may count on that principal."""
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    stopped("planned")(s, monkeypatch, case)
    assert answer(s, case) and counted(s) == 1
    another_profile(monkeypatch, pool_tos=1, pool_owner_reserve_tos=-1)
    amounts = lib.pool_amounts(profile_now(), team=True)
    assert amounts["principal"] == AMOUNTS["principal"] + NANO
    assert amounts["owner_funding"] == AMOUNTS["owner_funding"]
    assert amounts["deploy"] == AMOUNTS["deploy"] and amounts["stake"] == AMOUNTS["stake"]
    assert s.chain.account(s.owner)["balance"] > amounts["principal"] + NANO
    with pytest.raises(lib.TestnetError) as refused:
        run(s, case)
    text = f"operation {PRINCIPAL} exists with another plan (differing: ['order_args', 'value'])"
    assert text in str(refused.value)
    now = standing(s, case)
    assert text in str(now.refusal) and now.step == PRINCIPAL
    assert not answer(s, case) and counted(s) == 0


# The steps the command passes before the first principal, each journaled with
# parameters or a plan that the profile no longer gives it. The command refuses at
# that step and never reaches the principal.
EARLIER_STEPS = {
    "fund-op": ({"operator_funding_tos": 1}, FUND_OP, "exists with other parameters"),
    "fund-owner": ({"pool_owner_reserve_tos": 1}, FUND_OWNER, "exists with other parameters"),
    "deploy-pool": (
        {"pool_deploy_tos": 1, "pool_owner_reserve_tos": -1},
        DEPLOY,
        "exists with another plan",
    ),
}


@pytest.mark.parametrize("earlier", sorted(EARLIER_STEPS))
@pytest.mark.parametrize("state", ["nothing yet", "stopped at planned", "signed order here"])
def test_no_principal_is_to_come_after_a_step_journaled_otherwise(  # noqa: PLR0913
    seat,  # noqa: F811
    monkeypatch,
    earlier,
    state,
):
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    ORDER_STATES[state][0](s, monkeypatch, case)
    more, step, text = EARLIER_STEPS[earlier]
    another_profile(monkeypatch, **more)
    now = standing(s, case)
    assert now.step == step and f"operation {step} {text}" in str(now.refusal)
    assert not answer(s, case) and counted(s) == 0
    # The command reads a settled step by what it holds before it would run it
    # again, and refuses the same operation in its own words.
    with pytest.raises(lib.TestnetError) as refused:
        run(s, case)
    assert f"operation {step} is settled and is not the step its name says" in str(refused.value)
    assert not goes_on(s, case)


def other(value):
    return lambda was: value


# Every field of an order's plan, journaled as something else than the command
# builds now.
OTHER_FIELDS = {
    "kind": "owner-fund",
    "wallet": "0:" + "ab" * 32,
    "destination": "-1:" + "cd" * 32,
    "name": "node-9",
    "signer": "coordinator",
    "owner_wallet": "another-wallet",
    "order": "withdraw",
    "order_args": lambda was: dict(was, amount_nanotos=was["amount_nanotos"] - 1),
    "intent": "another intent",
    "value": lambda was: was - 1,
}


def test_every_field_of_a_plan_has_a_row_of_that_table():
    assert set(OTHER_FIELDS) == set(towner.PLAN_FIELDS)


@pytest.mark.parametrize("field", sorted(OTHER_FIELDS))
@pytest.mark.parametrize("order", sorted(CASES))
def test_a_plan_journaled_with_any_other_field_is_refused_as_by_its_command(
    seat,  # noqa: F811
    monkeypatch,
    order,
    field,
):
    s, case = seat, CASES[order]
    its_turn(s, case)
    stopped("planned")(s, monkeypatch, case)
    assert answer(s, case)
    s.journaled_otherwise(case.step, **{field: OTHER_FIELDS[field]})
    now = standing(s, case)
    assert now.refusal is not None and not answer(s, case)
    if case.step == PRINCIPAL:
        assert counted(s) == 0
    with pytest.raises(lib.TestnetError) as refused:
        run(s, case)
    assert not goes_on(s, case)
    if "another plan" in str(refused.value):
        # The command came as far as its comparison: the answer names the same one.
        assert f"exists with another plan (differing: ['{field}'])" in str(now.refusal)
        assert f"exists with another plan (differing: ['{field}'])" in str(refused.value)


# ---------------------------------------------------------------- the steps in their order


def test_the_standing_names_each_step_of_the_onboarding_in_the_commands_order(seat):  # noqa: F811
    s = seat
    operator_is_ready(s)
    first, second = CASES["principal"], CASES["principal2"]
    seen = []
    for _ in range(8):
        now = standing(s, first)
        assert now.refusal is None
        if (now.step, now.order, now.value) not in seen:
            # Before the first run the ceremony records no earlier epochs. That run
            # funds both wallets and prepares the order after them: an order is
            # first seen here with its request out.
            assert not now.proceeds
            if now.step == FUND_OP:
                assert "records no earlier epochs" in now.held_back
            seen.append((now.step, now.order, now.value))
        if now.step is None:
            break
        try:
            no_host(s)
        except towner.OwnerWaiting as waiting:
            assert not standing(s, first).proceeds
            s.sign(str(waiting).split()[0])
    assert seen == [
        (FUND_OP, None, AMOUNTS["operator_funding"]),
        (DEPLOY, "deploy-pool", AMOUNTS["deploy"]),
        (PRINCIPAL, "deposit", AMOUNTS["principal"]),
        (None, None, 0),
    ]
    assert not standing(s, first).proceeds
    set_elector({"chain": s.chain})
    now = standing(s, second)
    assert str(now.refusal).startswith("election 1's result is not final yet")
    assert (now.step, now.order) == (FUND_SECOND, None)
    election_one_is_final(s)
    now = standing(s, second)
    assert now.proceeds and (now.step, now.value) == (FUND_SECOND, AMOUNTS["second_unit"])
    with pytest.raises(towner.OwnerWaiting):
        second_unit(s)
    now = standing(s, second)
    assert (now.step, now.order, now.value) == (SECOND, "deposit", AMOUNTS["second_unit"])
    assert now.refusal is None and "is prepared" in now.held_back
    s.finish(lambda: second_unit(s))
    assert standing(s, second) == (None, None, 0, None, None)


def test_the_second_unit_is_not_next_before_the_first_has_settled(seat):  # noqa: F811
    s = seat
    its_turn(s, CASES["principal"])
    election_one_is_final(s)
    now = standing(s, CASES["principal2"])
    assert str(now.refusal) == f"operation {PRINCIPAL} is not settled"
    assert now.step is None and not now.proceeds


def test_a_vacated_seat_has_no_second_unit_to_come(seat):  # noqa: F811
    s = seat
    its_turn(s, CASES["principal2"])
    assert standing(s, CASES["principal2"]).proceeds
    with pytest.MonkeyPatch.context() as m:
        m.setattr(elections, "vacated_validator_ids", lambda ceremony: {s.pool.split(":")[1]})
        now = standing(s, CASES["principal2"])
    assert "was vacated" in str(now.refusal) and now.step is None


def test_the_standing_names_the_amounts_of_the_profile_it_is_asked_with(seat, monkeypatch):  # noqa: F811
    s, case = seat, CASES["deploy-pool"]
    its_turn(s, case)
    assert standing(s, case).value == AMOUNTS["deploy"]
    another_profile(monkeypatch, pool_deploy_tos=1, pool_owner_reserve_tos=-1)
    now = standing(s, case)
    assert now.proceeds and (now.step, now.value) == (DEPLOY, AMOUNTS["deploy"] + NANO)


def test_a_part_of_the_onboarding_that_does_not_exist_is_refused(seat):  # noqa: F811
    with pytest.raises(lib.TestnetError, match="not a part of a seat's onboarding: 'third'"):
        elections.offline_onboarding_standing(seat.args, seat.ops, SEAT, "third", PROFILE)


def test_a_seat_whose_key_is_held_here_has_no_such_standing(boarding):  # noqa: F811
    b = boarding
    now = elections.offline_onboarding_standing(b["args"], b["ops"], "node-1", FIRST, PROFILE)
    assert "owner key is held on this machine" in str(now.refusal) and not now.proceeds


def test_only_the_teams_own_pool_has_such_a_standing(seat):  # noqa: F811
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    assert counted(s) == 1
    (s.ceremony / "genesis-set.json").write_text("[]")
    now = standing(s, case)
    assert "only the team's own pool may have one, so its onboarding is refused" in str(now.refusal)
    assert now.step is None and counted(s) == 0 and not goes_on(s, case)


# ---------------------------------------------------------------- the conditions of a step


def poor_owner(s, case):
    s.chain.account(s.owner)["balance"] = 0
    return "the pool owner .*holds"


def other_code(s, case):
    pool = s.chain.account(s.pool)
    pool["code"] = s.chain.account(s.operator)["code"]
    return "code"


def owner_of_another_seat(s, case):
    identity = json.loads(s.identity.read_text())
    identity["address"] = "0:" + "d5" * 32
    s.identity.write_text(json.dumps(identity))
    return f"not {SEAT}'s owner"


CONDITIONS = {
    ("deploy-pool", poor_owner),
    ("principal", poor_owner),
    ("principal", other_code),
    ("principal2", poor_owner),
    ("principal2", other_code),
    ("deploy-pool", owner_of_another_seat),
    ("principal", owner_of_another_seat),
    ("principal2", owner_of_another_seat),
}


@pytest.mark.parametrize("order,condition", sorted(CONDITIONS, key=lambda c: (c[0], c[1].__name__)))
def test_a_condition_of_the_command_is_a_refusal_of_the_standing(seat, order, condition):  # noqa: F811
    s, case = seat, CASES[order]
    its_turn(s, case)
    assert answer(s, case)
    message = condition(s, case)
    now = standing(s, case)
    assert now.refusal is not None and not now.proceeds
    # A seat whose first principal has settled is counted whatever its second
    # unit does, unless its owner's address no longer follows from its identity
    # file as it is.
    rewritten = condition is owner_of_another_seat
    assert counted(s) == (0 if case.unit == FIRST or rewritten else 1)
    files = s.journal_files()
    with pytest.raises(lib.TestnetError, match=message) as refused:
        run(s, case)
    if condition is not owner_of_another_seat:
        assert str(refused.value) == str(now.refusal)
    assert s.calls() == [] or all("prepare" not in argv for argv in s.calls()[-1:])
    assert s.journal_files() == files


@pytest.mark.parametrize("order", sorted(CASES))
def test_a_signed_order_is_not_sent_once_the_standing_refuses(seat, monkeypatch, order):  # noqa: F811
    s, case = seat, CASES[order]
    its_turn(s, case)
    signed_order_here(s, monkeypatch, case)
    sent = s.sent()
    poor_owner(s, case)
    refusal = standing(s, case).refusal
    with pytest.raises(lib.TestnetError, match="Nothing was sent") as refused:
        run(s, case)
    assert str(refused.value).startswith(str(refusal))
    assert s.sent() == sent and s.states()[case.step] == "prepared"


def test_the_check_of_a_run_is_the_standing_asked_again(seat, monkeypatch):  # noqa: F811
    """Before a request is prepared and before its signed order is sent, and
    nowhere else."""
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    asked = []
    real = elections.offline_onboarding_standing

    def traced(args, operations, name, unit=FIRST, profile=None):
        asked.append((unit, s.actions()[-1:] if s.calls() else []))
        return real(args, operations, name, unit, profile)

    monkeypatch.setattr(elections, "offline_onboarding_standing", traced)
    before = len(s.calls())
    waits(s, case)
    assert asked == [(FIRST, s.actions()[before - 1 : before] if before else [])]
    assert s.actions()[before:] == [f"prepare {PRINCIPAL}"]
    s.sign(PRINCIPAL)
    del asked[:]
    try:
        run(s, case)
    except lib.TestnetError:
        pass
    assert asked == [(FIRST, ["look"])] and s.actions()[-1] == "send"


def check(s, step, value, unit=FIRST):
    return elections.offline_onboarding_check(s.args, s.ops, SEAT, unit, step, value, PROFILE)


def test_a_run_goes_on_only_with_the_step_and_the_amount_the_standing_names(seat):  # noqa: F811
    s = seat
    its_turn(s, CASES["deploy-pool"])
    check(s, DEPLOY, AMOUNTS["deploy"])
    with pytest.raises(lib.TestnetError, match=f"^operation {DEPLOY} is not settled$"):
        check(s, PRINCIPAL, AMOUNTS["principal"])
    with pytest.raises(lib.TestnetError, match=f"^{DEPLOY} would move {AMOUNTS['deploy']} nano"):
        check(s, DEPLOY, AMOUNTS["deploy"] + 1)
    with pytest.raises(lib.TestnetError, match=f"^operation {PRINCIPAL} is not settled$"):
        check(s, SECOND, AMOUNTS["second_unit"], SECOND_UNIT)
    assert s.calls() == [] and DEPLOY not in s.states()


def test_a_step_that_is_done_is_not_checked_as_the_next_one(seat):  # noqa: F811
    s = seat
    its_turn(s, CASES["principal2"])
    with pytest.raises(lib.TestnetError, match=f"^{PRINCIPAL} is not what {SEAT}'s onboarding"):
        check(s, PRINCIPAL, AMOUNTS["principal"])
    check(s, SECOND, AMOUNTS["second_unit"], SECOND_UNIT)


# ---------------------------------------------------------------- what cannot be known without acting


def test_a_pool_deployed_from_its_team_host_is_not_counted_before_its_principal(seat):  # noqa: F811
    """What the host still has to do before the principal is seen only by a run
    of onboard on it: the answer for others is "not now", and the run itself,
    which has just done it, goes on."""
    s, case = seat, Case(PRINCIPAL, ssh, FIRST, lambda s: None)
    its_turn(s, case)
    assert s.journal.record(DEPLOY)["kind"] == "deploy-pool"
    now = standing(s, case)
    assert now.step == PRINCIPAL and now.refusal is None
    assert "was deployed from its team host" in now.held_back
    assert not answer(s, case) and counted(s) == 0
    assert goes_on(s, case)


def test_a_deployment_from_the_operator_wallet_that_is_open_is_not_gone_on_with(seat):  # noqa: F811
    s, case = seat, CASES["deploy-pool"]
    its_turn(s, case)
    plan = {"kind": "deploy-pool", "wallet": s.operator, "destination": s.pool, "name": SEAT}
    s.journal.append(DEPLOY, dict(plan, state="planned"))
    for state in ("planned", "signed", "broadcast", "failed"):
        if state != "planned":
            s.journal.append(DEPLOY, {"state": state})
        now = standing(s, case)
        assert f"from the operator wallet on {SEAT}'s team host that is {state}" in str(now.refusal)
        assert now.step == DEPLOY and not goes_on(s, case)


def test_a_pool_that_is_deployed_already_has_its_principal_next(seat):  # noqa: F811
    s, case = seat, CASES["deploy-pool"]
    its_turn(s, case)
    init = elections.pool_state_init(elections.single_nominator_code(s.tos), s.owner, s.operator)
    pool = s.chain.account(s.pool)
    pool.update(state="active", code=init.refs[0], data=init.refs[1])
    assert standing(s, case).step == PRINCIPAL and counted(s) == 1
    pool["code"] = s.chain.account(s.operator)["code"]
    now = standing(s, case)
    assert now.step == DEPLOY and now.refusal is not None and counted(s) == 0
    assert not goes_on(s, case) and not goes_on(s, CASES["principal"])


# ---------------------------------------------------------------- the earlier epochs
#
# Every run of the first unit checks the seat's two wallets against the earlier
# epochs. The ceremony records the epochs a run was told; the answer reads that
# record and nothing else.


def forget_the_history(s) -> None:
    (s.ceremony / elections.HISTORY_FILE).unlink()
    s.args.previous_ceremony = []


FIRST_UNIT_STEPS = {**{k: v for k, v in CASES.items() if v.unit == FIRST}, **FUNDINGS}
del FIRST_UNIT_STEPS["fund-second"]


def turn_of(s, name) -> Case:
    case = FIRST_UNIT_STEPS[name]
    (its_turn if name in CASES else funding_turn)(s, case)
    return case


def acts(s, name, case) -> bool:
    return goes_on(s, case) if name in CASES else funds(s, case)


@pytest.mark.parametrize("name", sorted(FIRST_UNIT_STEPS))
def test_without_recorded_epochs_every_step_of_the_first_unit_is_not_now(seat, name):  # noqa: F811
    """A ceremony that records no earlier epochs: whether one of them used the
    seat's wallets is told only to its own command. The answer is "not now" for
    every step; the command, told none, goes on. No cell differs the other way."""
    s = seat
    case = turn_of(s, name)
    assert answer(s, case)
    forget_the_history(s)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(elections, "previous_wallets", lambda args: pytest.fail("an earlier ceremony"))
        now = standing(s, case)
    assert (now.step, now.refusal) == (case.step, None)
    assert "records no earlier epochs" in now.held_back
    assert not answer(s, case) and counted(s) == 0
    assert acts(s, name, case)
    assert not (s.ceremony / elections.HISTORY_FILE).exists()


def test_the_second_unit_does_not_wait_for_recorded_epochs(seat):  # noqa: F811
    s, case = seat, CASES["principal2"]
    its_turn(s, case)
    forget_the_history(s)
    assert answer(s, case) and goes_on(s, case)


@pytest.mark.parametrize("wallet", ["operator", "owner"])
@pytest.mark.parametrize("name", sorted(FIRST_UNIT_STEPS))
def test_a_wallet_of_a_recorded_earlier_epoch_is_a_refusal_at_every_step(seat, name, wallet):  # noqa: F811
    s = seat
    case = turn_of(s, name)
    assert answer(s, case)
    used = {"op-before": getattr(s, wallet)}
    path = s.ceremony / elections.HISTORY_FILE
    recorded = json.loads(path.read_text())
    path.write_text(json.dumps({"epochs": [*recorded["epochs"], used]}))
    now = standing(s, case)
    assert "of an earlier testnet" in str(now.refusal)
    assert not answer(s, case) and counted(s) == 0
    with pytest.raises(lib.TestnetError) as refused:
        run(s, case)
    assert str(refused.value) == str(now.refusal)
    assert not acts(s, name, case)


@pytest.mark.parametrize("state", ["nothing yet", "stopped at planned", "stopped at closed"])
def test_an_earlier_epoch_first_told_to_a_later_run_is_recorded_by_it(seat, monkeypatch, state):  # noqa: F811
    """The owner is funded, the pool deployed, the principal not prepared; then the
    seat's command is given an earlier ceremony that used this operator wallet. It
    refuses before it prepares anything and records the epoch, so from then on
    the answer is that refusal too. Until a run was told, nothing on this
    machine knew of that epoch."""
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    ORDER_STATES[state][0](s, monkeypatch, case)
    assert answer(s, case) and counted(s) == 1
    before = len(s.calls())
    s.args.previous_ceremony = [
        *s.args.previous_ceremony,
        earlier_ceremony(s, "another", {"op-before": s.operator}),
    ]
    with pytest.raises(lib.TestnetError, match="of an earlier testnet") as refused:
        run(s, case)
    assert s.calls()[before:] == []
    assert len(elections.recorded_history(s.ceremony)) == 2
    now = standing(s, case)
    assert str(now.refusal) == str(refused.value)
    assert not answer(s, case) and counted(s) == 0
    # A run that is not told again reads the record.
    s.args.previous_ceremony = []
    with pytest.raises(lib.TestnetError, match="of an earlier testnet"):
        run(s, case)
    assert s.calls()[before:] == []


def test_the_recorded_epochs_only_grow_and_are_told_once(seat):  # noqa: F811
    s = seat
    history_is_recorded(s)
    first = elections.recorded_history(s.ceremony)
    assert first == [{"op-old": "-1:" + "0e" * 32}]
    assert elections.seat_history(s.ceremony, []) == first
    text = (s.ceremony / elections.HISTORY_FILE).read_bytes()
    history_is_recorded(s)
    assert (s.ceremony / elections.HISTORY_FILE).read_bytes() == text
    more = {"op-other": "-1:" + "0f" * 32}
    assert elections.seat_history(s.ceremony, [more, more, first[0]]) == [*first, more]
    assert elections.recorded_history(s.ceremony) == [*first, more]


def test_the_first_run_over_ssh_records_the_epochs_too(seat):  # noqa: F811
    s = seat
    assert elections.recorded_history(s.ceremony) is None
    try:
        ssh(s)
    except lib.TestnetError:
        pass
    assert elections.recorded_history(s.ceremony) == [{"op-old": "-1:" + "0e" * 32}]


def test_a_seat_whose_key_is_held_here_records_no_epochs(boarding):  # noqa: F811
    assert not (boarding["ceremony"] / elections.HISTORY_FILE).exists()


def unreadable_record(s, path):
    path.write_text("{}")


def linked_record(s, path):
    kept = path.with_name("kept.json")
    path.rename(kept)
    path.symlink_to(kept)


def record_of_nothing(s, path):
    path.write_text(json.dumps({"epochs": [{}]}))


@pytest.mark.parametrize("damage", [unreadable_record, linked_record, record_of_nothing])
def test_a_record_of_earlier_epochs_that_cannot_be_read_is_a_refusal(seat, damage):  # noqa: F811
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    damage(s, s.ceremony / elections.HISTORY_FILE)
    now = standing(s, case)
    assert now.refusal is not None
    assert not answer(s, case) and counted(s) == 0
    with pytest.raises(lib.TestnetError) as refused:
        run(s, case)
    assert str(refused.value) == str(now.refusal)
    assert not goes_on(s, case)


def test_the_lock_of_the_wallet_records_must_be_one_the_command_can_take(seat):  # noqa: F811
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    lock = s.ceremony / f".{lib.WALLETS_FILE}.lock"
    if os.path.lexists(lock):
        lock.unlink()
    lock.symlink_to(s.ceremony / "elsewhere")
    now = standing(s, case)
    assert str(now.refusal) == f"{lock} is a symlink"
    assert not answer(s, case) and counted(s) == 0
    with pytest.raises(lib.TestnetError, match="is a symlink"):
        run(s, case)
    assert not goes_on(s, case)


# ---------------------------------------------------------------- the owner's address is established
#
# No key held here pays the owner or its pool, and the owner is asked for
# nothing, unless the owner's tool derived the owner's address from the identity
# file as it is now. The command asks the tool where that does not hold; the
# answer never does, and is "not now".

ALL_STEPS = CASES | FUNDINGS


def checks_file(s):
    return s.ceremony / ops.OWNER_IDENTITY_CHECKS_FILE


def checks_lost(s) -> None:
    checks_file(s).unlink()


def identity_file_changed(s) -> None:
    """The same identity, another file: what was derived was derived from the
    file as it was."""
    s.identity.write_text(s.identity.read_text() + "\n")


def checked_for_a_later_use(s) -> None:
    """Every recorded check shows a wallet whose keys have changed: none of them
    is one on a first payment's terms."""
    lines = [json.loads(line) for line in checks_file(s).read_text().splitlines()]
    for line in lines:
        line["report"]["initial_authority"] = False
    checks_file(s).write_text("".join(json.dumps(line, sort_keys=True) + "\n" for line in lines))


def turn_of_any(s, name) -> Case:
    case = ALL_STEPS[name]
    (its_turn if name in CASES else funding_turn)(s, case)
    return case


def acts_now(s, name, case) -> bool:
    return goes_on(s, case) if name in CASES else funds(s, case)


@pytest.mark.parametrize("how", [checks_lost, identity_file_changed])
@pytest.mark.parametrize("name", sorted(ALL_STEPS))
def test_an_address_that_is_not_established_for_the_file_as_it_is_is_not_now(seat, name, how):  # noqa: F811
    """The answer does not ask the owner's tool. The command does, and goes on
    where the tool derives the address again: the one difference, in the safe
    direction."""
    s = seat
    case = turn_of_any(s, name)
    assert answer(s, case)
    how(s)
    checks = s.tool_checks()
    now = standing(s, case)
    assert not now.proceeds and "holds no check" in str(now.refusal or now.held_back)
    assert not answer(s, case)
    assert s.tool_checks() == checks
    if case.step == PRINCIPAL:
        assert counted(s) == 0
    assert acts_now(s, name, case)
    assert s.tool_checks() > checks
    assert ops.owner_identity_unestablished(s.ceremony, SEAT) is None


@pytest.mark.parametrize("name", ["fund-op", "fund-owner"])
def test_a_check_that_is_not_one_of_a_first_payment_is_not_now_before_that_payment(seat, name):  # noqa: F811
    s = seat
    case = turn_of_any(s, name)
    assert answer(s, case)
    checked_for_a_later_use(s)
    now = standing(s, case)
    assert not now.proceeds and "a wallet never used" in str(now.refusal or now.held_back)
    assert not answer(s, case)
    assert funds(s, case)


@pytest.mark.parametrize("name", ["fund-owner", "fund-second"])
def test_the_bootstrap_wallet_would_not_sign_for_an_owner_that_is_not_established(seat, name):  # noqa: F811
    """What begin refuses at its guard, the question about a funding refuses too,
    by itself: its destination is the owner's wallet."""
    s = seat
    case = turn_of_any(s, name)
    step, to, value, label = elections.onboarding_funding(
        name, SEAT, lib.pool_amounts(profile_now(), True, False), operator=s.operator, owner=s.owner
    )
    plan = elections.bootstrap_fund_plan(to, value, label)
    with s.journal.reading():
        assert s.ops.would_sign(step, plan)
    checks_lost(s)
    with s.journal.reading(), pytest.raises(ops.OperationRefused, match="is not paid"):
        s.ops.would_sign(step, plan)
    with pytest.raises(ops.OperationRefused, match="is not paid"):
        with s.journal.lock():
            s.ops.begin(step, plan)
    assert case.step not in s.states()


# ---------------------------------------------------------------- what already stands where a run writes
#
# The command refuses a request directory that is there and is not a private
# directory of this user, before it asks the tool; and it cannot write a record
# through a symlink. The answer checks the same of what exists, and creates
# nothing.


def open_to_others(path):
    path.mkdir(mode=0o700, exist_ok=True)
    path.chmod(0o755)


def a_file(path):
    assert not os.path.lexists(path)
    path.write_text("")


def a_link(path):
    assert not os.path.lexists(path)
    kept = path.with_name(f"kept-{path.name}")
    kept.mkdir(mode=0o700)
    path.symlink_to(kept)


@pytest.mark.parametrize("damage", [open_to_others, a_file, a_link])
@pytest.mark.parametrize("which", ["all requests", "the operation", "the generation"])
@pytest.mark.parametrize("order", sorted(CASES))
def test_a_request_directory_that_is_not_private_is_not_prepared_in(seat, order, which, damage):  # noqa: F811
    s, case = seat, CASES[order]
    its_turn(s, case)
    assert answer(s, case)
    root, operation, generation = s.orders.request_dirs(case.step, 1)
    path = {"all requests": root, "the operation": operation, "the generation": generation}[which]
    if damage is not open_to_others and os.path.lexists(path):
        pytest.skip("the directory is there already, with what earlier steps left in it")
    for parent in (root, operation):
        if parent != path and path != root and not parent.exists():
            parent.mkdir(mode=0o700)
        if parent == path:
            break
    damage(path)
    now = standing(s, case)
    assert now.refusal is None and now.held_back is not None
    assert not answer(s, case)
    if case.step == PRINCIPAL:
        assert counted(s) == 0
    with pytest.raises((lib.TestnetError, OSError)) as refused:
        run(s, case)
    assert not goes_on(s, case)
    if damage is open_to_others:
        assert now.held_back == f"{path} is accessible to group or others"
    if damage is a_link and which != "the generation":
        # A link where the generation's own directory would be is "something the
        # journal does not know" to the answer; a file where a directory is made
        # is refused by the system itself.
        assert str(refused.value) == now.held_back == f"{path} is a symlink"


# What stands at the operation's record, at the name its first line is written
# under, and at every other path a run writes before it moves value is held
# against the answer in test_owner_onboarding_paths.py, from a trace of the run.


def test_a_request_the_journal_does_not_know_holds_back_a_step_that_is_not_journaled(seat):  # noqa: F811
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    root, operation, generation = s.orders.request_dirs(case.step, 1)
    for path in (operation, generation, generation / towner.REQUEST_DIR):
        path.mkdir(mode=0o700)
    now = standing(s, case)
    assert "holds something the journal does not know" in now.held_back
    assert not answer(s, case) and counted(s) == 0
    assert not goes_on(s, case)


def test_a_plan_that_is_no_plan_of_an_order_is_refused_as_by_the_command(seat, monkeypatch):  # noqa: F811
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    assert answer(s, case)
    monkeypatch.setattr(towner, "MAX_NANOTOS", AMOUNTS["principal"] - 1)
    now = standing(s, case)
    assert "not an amount of an order" in str(now.refusal)
    assert not answer(s, case) and counted(s) == 0
    with pytest.raises(lib.TestnetError, match="not an amount of an order"):
        run(s, case)
    assert not goes_on(s, case)


@pytest.mark.parametrize("label", [f"op-{SEAT}", f"pool-owner-{SEAT}"])
def test_a_wallet_recorded_as_another_one_is_a_refusal(seat, label):  # noqa: F811
    s, case = seat, FUNDINGS["fund-op"]
    operator_is_ready(s)
    path = s.ceremony / lib.WALLETS_FILE
    recorded = json.loads(path.read_text()) if path.exists() else {}
    path.write_text(json.dumps(dict(recorded, **{label: "-1:" + "ee" * 32})))
    now = standing(s, case)
    assert "a recorded wallet identity is never changed" in str(now.refusal)
    assert not answer(s, CASES["principal"])
    with pytest.raises(lib.TestnetError, match="a recorded wallet identity is never changed"):
        no_host(s)


def test_a_swept_bootstrap_wallet_ends_the_onboarding_for_the_answer_too(seat):  # noqa: F811
    """The command sends every funding through the bootstrap wallet's own command
    again, settled or not, and that refuses once the wallet is swept."""
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    assert answer(s, case)
    sweep = {"kind": "sweep", "wallet": elections.BOOTSTRAP_WALLET, "state": "planned"}
    s.journal.append("sweep-bootstrap", sweep)
    s.journal.append("sweep-bootstrap", {"state": "settled", "evidence": {"wallet_tx": "ab"}})
    now = standing(s, case)
    assert "the bootstrap wallet has been swept" in str(now.refusal)
    assert not answer(s, case) and counted(s) == 0
    with pytest.raises(lib.TestnetError, match="the bootstrap wallet has been swept"):
        run(s, case)
    assert not goes_on(s, case)


def test_the_bootstrap_wallet_must_hold_what_a_funding_sends(seat):  # noqa: F811
    s, case = seat, FUNDINGS["fund-owner"]
    funding_turn(s, case)
    s.chain.account(elections.BOOTSTRAP_WALLET)["balance"] = AMOUNTS["owner_funding"]
    now = standing(s, case)
    assert str(now.refusal).startswith("the bootstrap wallet holds")
    assert not funds(s, case)


def test_a_funding_waits_for_an_unexplained_message_of_the_bootstrap_wallet(seat):  # noqa: F811
    s, case = seat, FUNDINGS["fund-owner"]
    funding_turn(s, case)
    assert answer(s, case)
    wallet = elections.BOOTSTRAP_WALLET
    stray = fakechain.internal_message("-1:" + "0f" * 32, NANO, False)
    s.chain.send(fakechain.build_external(wallet, 2, s.ops.seqno(wallet), s.chain.now + 300, stray))
    s.chain.settle_all()
    now = standing(s, case)
    assert now.step == FUND_OWNER and now.refusal is not None
    assert not answer(s, case)
    with pytest.raises(lib.TestnetError) as refused:
        run(s, case)
    assert str(refused.value) == str(now.refusal)
    assert not funds(s, case)


def test_a_funding_waits_for_another_message_of_the_bootstrap_wallet(seat):  # noqa: F811
    s, case = seat, FUNDINGS["fund-owner"]
    funding_turn(s, case)
    plan = {"kind": "fund", "wallet": elections.BOOTSTRAP_WALLET, "state": "planned"}
    s.journal.append("fund-elsewhere", plan)
    s.journal.append("fund-elsewhere", {"state": "signed", "external_hash": "ab" * 32})
    now = standing(s, case)
    assert "operation fund-elsewhere of" in str(now.refusal) and "is open" in str(now.refusal)
    assert not funds(s, case)


def test_in_a_ceremony_without_a_journal_the_question_leaves_only_its_empty_lock(seat):  # noqa: F811
    """Taking the journal lock is the one thing the question may leave behind: the
    journal's directory and its empty lock file, where a ceremony has none yet. No
    command reads either as anything but an empty journal."""
    s, case = seat, FUNDINGS["fund-op"]
    operator_is_ready(s)
    history_is_recorded(s)
    assert not s.journal.dir.exists()
    before = everything_in(s.ceremony)
    now = standing(s, case)
    assert now.proceeds and now.step == FUND_OP
    journal = s.journal.dir.relative_to(s.ceremony)
    left = {name: held for name, held in everything_in(s.ceremony).items() if name not in before}
    assert left == {str(journal): None, str(journal / ".lock"): b""}
    assert s.journal.all() == [] and funds(s, case)


def test_the_fee_wallets_cap_holds_a_funding_for_the_answer_as_for_the_command(seat):  # noqa: F811
    s, case = seat, FUNDINGS["fund-op"]
    funding_turn(s, case)
    assert answer(s, case)
    path = s.ceremony / lib.WALLETS_FILE
    recorded = json.loads(path.read_text())
    path.write_text(json.dumps(dict(recorded, **{ops.FEE_WALLET_LABEL: s.operator})))
    s.chain.account(s.operator)["balance"] = 10**18
    now = standing(s, case)
    assert now.step == FUND_OP and "fee wallet" in str(now.refusal)
    assert not answer(s, case) and not funds(s, case)


def test_the_bootstrap_wallets_address_file_must_be_here_to_sign_a_funding(seat):  # noqa: F811
    s, case = seat, FUNDINGS["fund-owner"]
    funding_turn(s, case)
    assert answer(s, case)
    (s.ceremony / "main-wallet.addr").rename(s.ceremony / "elsewhere.addr")
    now = standing(s, case)
    assert "the bootstrap wallet's message cannot be signed" in str(now.refusal)
    assert not answer(s, case)
    sent = list(s.chain.sent)
    with pytest.raises((lib.TestnetError, OSError)):
        run(s, case)
    assert s.states().get(FUND_OWNER) in (None, "planned") and s.chain.sent == sent


def test_a_journal_directory_open_to_others_is_refused_before_anything_is_read(seat):  # noqa: F811
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    s.journal.dir.chmod(0o755)
    now = standing(s, case)
    assert str(now.refusal) == f"{s.journal.dir} is accessible to group or others"
    assert not answer(s, case)
    with pytest.raises(lib.TestnetError) as refused:
        run(s, case)
    assert str(refused.value) == str(now.refusal)
    assert not goes_on(s, case)
    s.journal.dir.chmod(0o700)


def test_the_bootstrap_key_must_be_here_for_a_funding(seat):  # noqa: F811
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    key = s.ceremony / "secret" / "main-wallet.pk"
    key.rename(key.with_name("elsewhere.pk"))
    now = standing(s, case)
    assert "the bootstrap key stays with the coordinator" in str(now.refusal)
    assert not answer(s, case) and counted(s) == 0
    with pytest.raises(lib.TestnetError, match="the bootstrap key stays with the coordinator"):
        run(s, case)
    assert not goes_on(s, case)


def test_the_form_without_a_host_needs_the_teams_factor_to_be_an_external_pools(  # noqa: PLR0913
    seat,  # noqa: F811
    monkeypatch,
):
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    other = copy.deepcopy(PROFILE)
    assert other["elections"]["max_factor"] == other["elections"]["external_max_factor"]
    other["elections"]["max_factor"] = "2.0"
    monkeypatch.setattr(boarding_tests, "PROFILE", other)
    now = standing(s, case)
    assert "--team-operator-run needs elections.max_factor" in str(now.refusal)
    assert not answer(s, case) and counted(s) == 0
    with pytest.raises(lib.TestnetError, match="--team-operator-run needs elections.max_factor"):
        run(s, case)
    assert not goes_on(s, case)


@pytest.mark.parametrize(
    "file,field,value", [("identity", "address", "0:" + "ab" * 32), ("config", "schema", "another")]
)
def test_the_owners_public_files_must_be_the_recorded_owners(seat, file, field, value):  # noqa: F811
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    assert answer(s, case)
    wallet = elections.seat_owner(s.ceremony, SEAT).wallet
    path = elections.owner_wallet_paths(s.ceremony, wallet)[file]
    path.write_text(json.dumps(dict(json.loads(path.read_text()), **{field: value})))
    now = standing(s, case)
    assert now.refusal is not None
    assert not answer(s, case) and counted(s) == 0
    with pytest.raises(lib.TestnetError) as refused:
        run(s, case)
    assert str(refused.value) == str(now.refusal)
    assert not goes_on(s, case)


@pytest.mark.parametrize("what", ["global id", "namespace"])
def test_an_owner_wallet_that_is_no_longer_of_the_ceremonys_network_is_a_refusal(seat, what):  # noqa: F811
    """The identity's global id and namespace are compared with the network on every
    reading of the seat's owner, by the answer as by the command."""
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    assert answer(s, case)
    path = s.ceremony / "genesis.json"
    genesis = json.loads(path.read_text())
    if what == "global id":
        genesis["global_id"] += 1
    else:
        tag = genesis["auth_policy"]["network_tag_hex"]
        genesis["auth_policy"]["network_tag_hex"] = ("0" if tag[0] != "0" else "1") + tag[1:]
    path.write_text(json.dumps(genesis))
    now = standing(s, case)
    assert "of the network" in str(now.refusal) or "of the namespace" in str(now.refusal)
    assert not answer(s, case) and counted(s) == 0
    with pytest.raises(lib.TestnetError) as refused:
        run(s, case)
    assert str(refused.value) == str(now.refusal)
    assert not goes_on(s, case)


def test_another_network_than_the_ceremonys_is_a_refusal(seat, monkeypatch):  # noqa: F811
    s, case = seat, CASES["principal"]
    its_turn(s, case)

    def another_network():
        raise ops.OperationRefused("the validators serve another network")

    monkeypatch.setattr(s.ops, "check_network", another_network)
    # Every read of the chain is refused for another network, the answer's too.
    now = standing(s, case)
    assert "another network" in str(now.refusal)
    assert not answer(s, case)
    with pytest.raises(lib.TestnetError, match="another network"):
        run(s, case)
    assert not goes_on(s, case)


def test_nothing_is_counted_while_another_process_holds_the_journal(seat):  # noqa: F811
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    assert answer(s, case) and counted(s) == 1
    lock = s.journal.dir / ".lock"
    fd = os.open(lock, os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        now = standing(s, case)
        assert now.refusal is not None and now.step is None
        assert counted(s) == 0 and not goes_on(s, case)
    finally:
        os.close(fd)
    assert counted(s) == 1


def test_the_answer_is_given_within_a_run_that_holds_the_journal(seat):  # noqa: F811
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    with s.ops.journal.lock(s.owner):
        assert standing(s, case).proceeds and counted(s) == 1
    assert ops.Journal.held_here == set()


def test_a_request_the_journal_does_not_know_holds_the_step_back(seat, monkeypatch):  # noqa: F811
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    stopped("request")(s, monkeypatch, case)
    now = standing(s, case)
    assert now.refusal is None and "holds something the journal does not know" in now.held_back
    assert counted(s) == 0


def test_another_unfinished_order_of_the_owner_holds_the_step_back(seat):  # noqa: F811
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    plan = dict(s.journal.lines(DEPLOY)[0], intent="another one")
    s.journal.append("w-1", plan)
    now = standing(s, case)
    assert now.refusal is None and "operation w-1 of" in now.held_back
    assert counted(s) == 0 and not goes_on(s, case)


def test_a_deployment_that_is_planned_is_not_a_principal_to_come(seat, monkeypatch):  # noqa: F811
    """The pool appeared on the chain while its deployment was planned here: the
    onboarding would still ask the owner for the deployment, not the principal."""
    s, case = seat, CASES["deploy-pool"]
    its_turn(s, case)
    stopped("planned")(s, monkeypatch, case)
    init = elections.pool_state_init(elections.single_nominator_code(s.tos), s.owner, s.operator)
    s.chain.account(s.pool).update(state="active", code=init.refs[0], data=init.refs[1])
    now = standing(s, case)
    assert now.proceeds and now.step == DEPLOY
    assert counted(s) == 0 and goes_on(s, case)


# ---------------------------------------------------------------- beside the standing


def test_an_offline_principal_goes_only_to_the_pool_of_the_recorded_operator(seat):  # noqa: F811
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    steps, calls = elections.journal_steps(s.args, s.ops, SEAT), s.calls()
    with pytest.raises(lib.TestnetError, match="not to one whose validator role is"):
        elections.send_principal(
            s.args,
            s.ops,
            2,
            SEAT,
            s.pool,
            s.owner,
            s.operator,
            AMOUNTS["principal"],
            steps,
            validator="-1:" + "7a" * 32,
            operation="onboard",
            profile=PROFILE,
        )
    assert s.calls() == calls and PRINCIPAL not in s.states()


@pytest.mark.parametrize("order", ["principal", "principal2"])
def test_the_group_and_the_election_are_checked_beside_the_standing(seat, monkeypatch, order):  # noqa: F811
    """As for a key held here: once before the step, and with the margin of a
    signing before a request is prepared and before its signed order is sent."""
    s, case = seat, CASES[order]
    its_turn(s, case)
    asked = []

    def may_be_funded(args, operations, pool, second=False, signing=False, returning=()):
        asked.append((pool, second, signing, s.actions()[-1:]))

    monkeypatch.setattr(elections, "joined_seat_may_be_funded", may_be_funded)
    waits(s, case)
    second = order == "principal2"
    assert [a[:3] for a in asked] == [(s.pool, second, False), (s.pool, second, True)]
    assert s.actions()[-1] == f"prepare {case.step}" and asked[1][3] != [f"prepare {case.step}"]
    s.sign(case.step)
    del asked[:]
    run(s, case) if second else goes_on(s, case)
    assert (s.pool, second, True, ["look"]) in asked and s.sent()[-1] == case.step


def test_a_planned_transfer_that_left_its_recipients_file_holds_the_step_back(seat):  # noqa: F811
    """A transfer by identity whose preparation the tool refused stays planned and
    keeps the copy of the recipient's file in the directory of its next request.
    For other seats it may be out; the onboarding does not go on beside it, and
    neither does the answer, until a person gives the transfer up."""
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    assert answer(s, case) and counted(s) == 1
    first = s.journal.lines(DEPLOY)[0]
    plan = {k: v for k, v in first.items() if k in towner.PLAN_FIELDS}
    plan.update(order="transfer", order_args={"to_identity": "{}", "amount_nanotos": NANO})
    s.journal.append("transfer-1", dict(plan, state="planned", kind="owner-fund"))
    directory = s.ceremony / "owner-requests" / "transfer-1" / "g1"
    directory.mkdir(parents=True)
    (directory / towner.RECIPIENT_FILE).write_text("{}")
    assert elections.offline_request_may_be_out(s.ceremony, s.journal.record("transfer-1"))
    now = standing(s, case)
    assert now.refusal is None and "operation transfer-1 of" in now.held_back
    assert not answer(s, case) and counted(s) == 0 and not goes_on(s, case)
    s.orders.abandon("transfer-1", "the tool refused it", "a person", lambda *a: None)
    assert answer(s, case) and counted(s) == 1 and goes_on(s, case)


# ---------------------------------------------------------------- who reads it


def test_a_returning_group_counts_the_seat_only_when_it_names_it(seat):  # noqa: F811
    s, case = seat, CASES["principal"]
    its_turn(s, case)
    assert counted(s) == 1
    assert counted(s, returning=[SEAT]) == 1
    assert counted(s, returning=["ext-02"]) == 0
    waits(s, case)
    assert counted(s) == 0 and counted(s, returning=[SEAT]) == 0


def test_a_seat_whose_key_is_held_here_is_counted_as_it_always_was(boarding, monkeypatch):  # noqa: F811
    """Its first principal still to come and its pool deployed: counted, and its
    onboarding is not asked."""
    b = boarding

    def never(*args, **kwargs):
        raise AssertionError("asked for the standing of a seat whose key is held here")

    monkeypatch.setattr(elections, "offline_onboarding_standing", never)
    (b["ceremony"] / elections.STANDBY_SET_FILE).write_text("[]")
    pool = b["chain"].account(b["pool"])

    def count() -> int:
        return elections.seats_that_can_stand(b["args"], b["ops"], UNIT, 2_000_000_000)

    assert count() == 0
    pool["state"] = "active"
    assert "principal-node-1" not in {r["id"] for r in b["ops"].journal.all() if r}
    assert count() == 1
