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
from typing import NamedTuple

import pytest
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
FUND_OWNER, FUND_SECOND = f"fund-owner-{SEAT}", f"fund-second-{SEAT}"
FIRST, SECOND_UNIT = elections.FIRST_UNIT, elections.SECOND_UNIT
UNIT = int(PROFILE["elections"]["stake_tos"]) * NANO


class Crash(BaseException):
    """A run that stops where it stands."""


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
    "fund-owner": Case(FUND_OWNER, no_host, FIRST, host_is_ready),
    "fund-second": Case(FUND_SECOND, second_unit, SECOND_UNIT, onboarded),
}


def run(s, case):
    return case.command(s)


def waits(s, case) -> str:
    with pytest.raises(towner.OwnerWaiting) as caught:
        run(s, case)
    return str(caught.value)


def standing(s, case):
    return elections.offline_onboarding_standing(s.args, s.ops, SEAT, case.unit, PROFILE)


def answer(s, case) -> bool:
    """Whether the onboarding's standing says that this step is next and would go
    on now; the question asks the tool nothing and writes nothing."""
    calls, files, sent = s.calls(), s.journal_files(), list(s.chain.sent)
    requests = sorted(str(p) for p in (s.ceremony / "owner-requests").rglob("*"))
    records = {p.name: p.read_bytes() for p in s.ceremony.glob("*.json*")}
    now = standing(s, case)
    assert s.calls() == calls and s.journal_files() == files and s.chain.sent == sent
    assert requests == sorted(str(p) for p in (s.ceremony / "owner-requests").rglob("*"))
    assert records == {p.name: p.read_bytes() for p in s.ceremony.glob("*.json*")}
    assert ops.Journal.held_here == set()
    return now.proceeds and now.step == case.step


def counted(s, returning=()) -> int:
    """How many seats another seat's check finds able to stand: this ceremony has
    the one seat. The check loads the profile itself, as every command's does."""
    profile = s.ceremony.parent / "profile.json"
    profile.write_text(json.dumps(PROFILE))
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
    except lib.TestnetError:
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


@pytest.mark.parametrize("expired", [False, True], ids=["not expired", "expiry provable"])
@pytest.mark.parametrize("state", sorted(ORDER_STATES))
@pytest.mark.parametrize("order", sorted(CASES))
def test_the_answer_for_an_order_is_yes_only_where_its_own_command_would_go_on(
    seat,  # noqa: F811
    monkeypatch,
    order,
    state,
    expired,
):
    s, case = seat, CASES[order]
    its_turn(s, case)
    reach, journaled = ORDER_STATES[state]
    reach(s, monkeypatch, case)
    assert s.states().get(s.newest(case.step)) == journaled
    if expired and not expire_every_request(s, case.step):
        pytest.skip("no request of the step could still expire")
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
    if (state, expired) in ANSWER_NO_COMMAND_GOES_ON:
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


@pytest.mark.parametrize("state", sorted(FUNDING_STATES))
@pytest.mark.parametrize("funding", sorted(FUNDINGS))
def test_the_answer_for_a_funding_is_yes_only_where_its_own_command_would_sign_it(
    seat,  # noqa: F811
    monkeypatch,
    funding,
    state,
):
    s, case = seat, FUNDINGS[funding]
    funding_turn(s, case)
    reach, journaled = FUNDING_STATES[state]
    reach(s, monkeypatch, case)
    assert s.states().get(s.newest(case.step)) == journaled
    said = answer(s, case)
    assert said == funds(s, case)
    assert said == (journaled in (None, "planned"))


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
            # One run funds the owner and prepares the order after it: an order is
            # first seen here with its request out.
            assert now.proceeds == (now.step == FUND_OWNER)
            seen.append((now.step, now.order, now.value))
        if now.step is None:
            break
        try:
            no_host(s)
        except towner.OwnerWaiting as waiting:
            assert not standing(s, first).proceeds
            s.sign(str(waiting).split()[0])
    assert seen == [
        (FUND_OWNER, None, AMOUNTS["owner_funding"]),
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


def test_the_standing_names_the_amounts_of_the_profile_it_is_asked_with(seat):  # noqa: F811
    s, case = seat, CASES["deploy-pool"]
    its_turn(s, case)
    other = copy.deepcopy(PROFILE)
    other["elections"]["pool_deploy_tos"] += 1
    plan = lib.election_plan(other, external=4)
    other["elections"]["bootstrap_wallet_tos"] = plan["bootstrap_wallet_tos"]
    other["genesis"]["total_supply_tos"] = plan["total_supply_tos"]
    now = elections.offline_onboarding_standing(s.args, s.ops, SEAT, FIRST, other)
    assert now.step == DEPLOY and now.value == AMOUNTS["deploy"] + NANO
    assert standing(s, case).value == AMOUNTS["deploy"]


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
    assert counted(s) == (0 if case.unit == FIRST else 1)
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


def test_an_owner_wallet_of_an_earlier_epoch_is_not_about_to_be_funded(seat, monkeypatch):  # noqa: F811
    s, case = seat, FUNDINGS["fund-owner"]
    funding_turn(s, case)
    assert answer(s, case)
    asking = argparse.Namespace(**dict(vars(s.args)))
    del asking.previous_ceremony
    now = elections.offline_onboarding_standing(asking, s.ops, SEAT, FIRST, PROFILE)
    assert now.refusal is None and "an earlier epoch used" in now.held_back
    monkeypatch.setattr(
        elections, "previous_wallets", lambda args: [{f"pool-owner-{SEAT}": s.owner}]
    )
    now = standing(s, case)
    assert "earlier" in str(now.refusal) and now.step == FUND_OWNER
    assert not funds(s, case)


def test_the_bootstrap_wallet_must_hold_what_a_funding_sends(seat):  # noqa: F811
    s, case = seat, FUNDINGS["fund-owner"]
    funding_turn(s, case)
    s.chain.account(elections.BOOTSTRAP_WALLET)["balance"] = AMOUNTS["owner_funding"]
    now = standing(s, case)
    assert str(now.refusal).startswith("the bootstrap wallet holds")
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
    steps, calls = elections.journal_steps(s.ops, SEAT), s.calls()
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
