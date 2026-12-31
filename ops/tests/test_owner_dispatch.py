"""The one way a command of a seat with an offline owner reaches the owner's tool,
and what the rest of the tooling makes of the journal records it leaves."""

import json

import pytest
import testnet_lib as lib
import testnet_owner as towner
from offline_owner import NANO, OWNER, SEAT, seat  # noqa: F401 (seat is a fixture)
from test_elections import (  # noqa: F401 (the fixtures)
    boarding,
    elections,
    onboard,
    pinned_tos,
)
from test_join import PEER as PEER_ACCOUNT
from test_join import UNIT, taken_back  # noqa: F401 (taken_back is a fixture)
from test_operator_onboarding import external  # noqa: F401 (a fixture)

ops = elections.ops
OPERATION = "a-test-operation"
STEP = f"principal-{SEAT}"
AMOUNT = 5 * NANO


class Checks:
    """The command's side of an order: its business check and its reading of a
    confirmed result, each of which a test can make refuse, and what was asked."""

    def __init__(self):
        self.asked: list[str] = []
        self.refuse_business: str | None = None
        self.unsettled: str | None = None

    def business(self) -> None:
        self.asked.append("business")
        if self.refuse_business:
            raise lib.TestnetError(self.refuse_business)

    def reading(self, args, operations, plan):
        def settles(line):
            self.asked.append("settles")
            return self.unsettled

        def observe():
            self.asked.append("observe")
            return {"read": True}

        return settles, observe


@pytest.fixture
def enabled(seat, monkeypatch):  # noqa: F811
    """One operation and one order made available to the offline seat, as a step
    that enables them does."""
    checks = Checks()
    monkeypatch.setattr(elections, "OFFLINE_OWNER_OPERATIONS", frozenset({OPERATION}))
    monkeypatch.setattr(elections, "OFFLINE_ORDER_READINGS", {"deposit": checks.reading})
    seat.checks = checks
    return seat


def order(s, step=STEP, amount=AMOUNT, operation=OPERATION, order="deposit", **changes):
    fields = dict(
        order_args={"pool": SEAT, "amount_nanotos": amount},
        destination=s.pool,
        business=s.checks.business,
    )
    fields.update(changes)
    return elections.offline_owner_order(s.args, s.ops, SEAT, operation, step, order, **fields)


def look(s, steps=(STEP,), operation=OPERATION):
    return elections.offline_owner_look(s.args, s.ops, SEAT, operation, list(steps))


def waits(s, **kw) -> str:
    with pytest.raises(towner.OwnerWaiting) as caught:
        order(s, **kw)
    return str(caught.value)


def untouched(s, call, message):
    """`call` is refused with `message`; the tool was not run and nothing was
    journaled."""
    calls, files = s.calls(), s.journal_files()
    with pytest.raises(lib.TestnetError, match=message) as caught:
        call()
    assert not isinstance(caught.value, towner.OwnerWaiting)
    assert s.calls() == calls and s.journal_files() == files
    return str(caught.value)


# ---------------------------------------------------------------- what reaches the tool


def test_no_operation_reaches_the_tool_unless_it_is_enabled(seat):  # noqa: F811
    seat.checks = Checks()
    untouched(
        seat,
        lambda: order(seat),
        f"^{OPERATION} is not available yet for a seat with an offline owner: {SEAT}",
    )
    untouched(seat, lambda: look(seat), f"^{OPERATION} is not available yet")


def test_an_enabled_operation_does_not_enable_an_order_without_its_reading(enabled):
    s = enabled
    untouched(
        s,
        lambda: order(s, order="withdraw"),
        "^the order withdraw is not available yet for a seat with an offline owner",
    )


def test_the_plan_is_made_from_the_seats_record_and_reaches_the_tool(enabled, capsys):
    s = enabled
    assert "waits for the owner's signature" in waits(s)
    directory = s.generation(STEP)
    assert s.calls() == [
        [
            "wallet",
            "owner",
            "prepare",
            "--quantum-identity",
            str(s.identity),
            "--owner-config",
            str(s.identity.with_name("owner-online.json")),
            "--operation",
            STEP,
            "--output",
            str(directory / "request"),
            "deposit",
            "--pool",
            SEAT,
            "--amount-nanotos",
            str(AMOUNT),
        ]
    ]
    first = s.journal.lines(STEP)[0]
    assert {k: v for k, v in first.items() if k != "utc"} == {
        "state": "planned",
        "kind": "principal",
        "wallet": OWNER,
        "destination": s.pool,
        "name": SEAT,
        "signer": "tosctl",
        "owner_wallet": SEAT,
        "order": "deposit",
        "order_args": {"pool": SEAT, "amount_nanotos": AMOUNT},
    }
    # What the owner is told: what to carry, what to bring back, the request.
    shown = capsys.readouterr().out
    request_hash = s.view(STEP).current.request_hash
    assert f"request {request_hash}" in shown
    assert f"The owner carries {directory / 'request'} to the offline machine" in shown
    assert f"the signed order is placed at {directory / 'signed.json'}" in shown
    assert "wallet owner sign" in shown and "--rescue" not in shown


def test_an_intent_and_a_value_are_part_of_the_plan(enabled):
    s = enabled
    waits(s, intent="amount", value=AMOUNT)
    first = s.journal.lines(STEP)[0]
    assert (first["intent"], first["value"]) == ("amount", AMOUNT)


@pytest.mark.parametrize("amount", [0, -1, 2**64, "5", 5.0, True])
def test_an_amount_that_is_not_a_positive_integer_is_refused(enabled, amount):
    untouched(enabled, lambda: order(enabled, amount=amount), "not an amount of an order")


def test_a_pool_order_goes_only_to_the_recorded_and_derived_pool(enabled):
    s = enabled
    other = "-1:" + "5e" * 32
    untouched(
        s,
        lambda: order(s, destination=other),
        f"names the pool {other} .* but {SEAT}'s recorded pool is {s.pool}",
    )
    # A record that its owner and operator do not derive is refused as well.
    pools = json.loads((s.ceremony / "pools.json").read_text())
    pools[SEAT]["pool"] = other
    (s.ceremony / "pools.json").write_text(json.dumps(pools))
    for name in ("genesis-records.json", "genesis-set.json"):
        (s.ceremony / name).write_text(json.dumps([{"validator_id": other.split(":")[1]}]))
    # The changed record is no longer the one the owner's tool derived the pool for:
    # the tool is asked again and states the pool the identity gives.
    untouched(
        s,
        lambda: order(s, destination=other),
        rf"the owner's tool reports for .* the pools .*{s.pool}.*, not .*{other}",
    )
    # And this side's own derivation refuses it where the tool is told to agree.
    s.edit(lambda state: state.update(pools={SEAT: other}))
    untouched(s, lambda: order(s, destination=other), "but its owner and operator derive")


def test_an_order_after_a_rewritten_identity_asks_the_tool_for_the_address_first(enabled):
    """The tool rewrites the identity file when the owner changes the wallet's keys.
    The file is then not the one the address was derived from: the next order asks
    the tool again, before anything is planned."""
    s = enabled
    asked, lines = s.tool_checks(), len(s.identity_checks())
    path = s.identity
    original = path.read_text()
    path.write_text(json.dumps(dict(json.loads(original), wallet_id=43)))
    s.edit(lambda state: state.update(identity_check={"derived": "0:" + "ab" * 32}))
    text = untouched(s, lambda: order(s), r"\(check-identity, exit status 3\)")
    assert "nothing was signed, sent or recorded" in text
    assert s.tool_checks() == asked + 1 and len(s.identity_checks()) == lines
    # Without the tool nothing derives it either.
    given, s.args.owner_tosctl = s.args.owner_tosctl, None
    untouched(s, lambda: order(s), "needs the owner's tool")
    s.args.owner_tosctl = given
    # A file the tool derives the same address from and that records a change of
    # the keys: refused as long as the first payment is due.
    s.edit(
        lambda state: state.update(
            identity_check={"line": {"initial_authority": False, "candidate": True}}
        )
    )
    untouched(s, lambda: order(s), "the initial_authority false, not true")
    assert s.tool_checks() == asked + 2 and len(s.identity_checks()) == lines
    asked += 1
    # Once the owner was paid, as the wallet never used that was registered, such a
    # file counts again, with a line of its own: a wallet that changed its keys is
    # not held to a first payment's terms.
    path.write_text(original)
    assert s.first_funding()["state"] == "settled"
    path.write_text(json.dumps(dict(json.loads(original), candidate={"policy": 1})))
    s.edit(
        lambda state: state.update(
            identity_check={"line": {"initial_authority": False, "candidate": True}}
        )
    )
    waits(s)
    assert s.tool_checks() == asked + 2 and len(s.identity_checks()) == lines + 1
    # From then on an order asks the tool for the order only.
    waits(s)
    assert s.tool_checks() == asked + 2


def test_a_pool_the_tool_derives_otherwise_is_never_handed_to_the_owner(enabled, capsys):
    s = enabled
    other = "-1:" + "5e" * 32
    s.edit(lambda state: state.update(prepare={"pool": other}))
    with pytest.raises(lib.TestnetError, match="is not to be signed or sent") as caught:
        order(s)
    assert f"the tool computed the pool ['{SEAT} {other}']" in str(caught.value)
    assert s.view(STEP).current.line["withheld"]
    assert "The owner carries" not in capsys.readouterr().out
    # Also not when its signed order turns up.
    s.sign(STEP)
    with pytest.raises(lib.TestnetError, match="is not to be signed or sent"):
        order(s)
    assert s.sent() == []


def test_a_seat_whose_key_is_held_here_never_reaches_the_tool(boarding, monkeypatch):  # noqa: F811
    b = boarding
    monkeypatch.setattr(elections, "OFFLINE_OWNER_OPERATIONS", frozenset({OPERATION}))
    with pytest.raises(lib.TestnetError, match="owner key is held on this machine"):
        elections.offline_owner_order(
            b["args"],
            b["ops"],
            "node-1",
            OPERATION,
            "principal-node-1",
            "deposit",
            {"pool": "node-1", "amount_nanotos": AMOUNT},
            b["pool"],
            lambda: None,
        )
    assert b["ops"].journal.all() == []


@pytest.mark.parametrize(
    "option,value",
    [
        ("owner_tosctl", "/usr/local/bin/tosctl"),
        ("owner_tosctl_config", "tosctl.json"),
        ("valid_for", 900),
        ("owner_new_ledger", True),
    ],
)
def test_a_seat_whose_key_is_held_here_takes_no_option_of_the_owners_tool(
    boarding,  # noqa: F811
    option,
    value,
):
    b = boarding
    args = elections.argparse.Namespace(**dict(vars(b["args"]), **{option: value}))
    with pytest.raises(lib.TestnetError, match=f"take no option of the owner's tool \\({option}"):
        elections.offline_owner_look(args, b["ops"], "node-1", "onboard", [])
    assert elections.offline_owner_look(b["args"], b["ops"], "node-1", "onboard", []) == (
        ops.OWNER_KIND_COORDINATOR
    )


def test_an_order_needs_its_check_of_what_it_may_spend(enabled):
    untouched(enabled, lambda: order(enabled, business=None), "has no check of what it may spend")


def test_the_tool_options_are_passed_on_only_when_given(enabled):
    s = enabled
    s.args.valid_for, s.args.owner_new_ledger = 900, True
    waits(s)
    argv = s.calls()[0]
    assert argv[argv.index("--output") + 2 : argv.index("deposit")] == [
        "--valid-for",
        "900",
        "--new-ledger",
    ]


def test_without_the_tool_nothing_is_planned(enabled):
    s = enabled
    s.args.owner_tosctl = None
    untouched(s, lambda: order(s), "needs the owner's tool: --owner-tosctl PATH")


# ---------------------------------------------------------------- the order of a run


def test_a_run_looks_first_then_checks_then_sends(enabled):
    s = enabled
    waits(s)
    assert s.checks.asked == ["business"] and s.actions() == [f"prepare {STEP}"]
    s.sign(STEP)
    record = order(s)
    assert record["state"] == "settled"
    assert s.actions() == [f"prepare {STEP}", "look", "send"]
    # Asked when it was planned and again right before the message went out,
    # and never before the look.
    assert s.checks.asked == ["business", "business", "settles", "observe"]
    assert record["observed"] == {"read": True}
    assert s.sent() == [STEP]


def test_a_result_that_is_already_there_is_recorded_whatever_the_check_says_now(enabled):
    s = enabled
    waits(s)
    s.sign(STEP)
    # The message went out and ran; the run that sent it never wrote that down.
    s.fate(STEP, "confirmed")
    s.checks.asked.clear()
    s.checks.refuse_business = "the pool does not lack this any more"
    assert order(s)["state"] == "settled"
    assert s.checks.asked == ["settles", "observe"]
    assert s.actions()[1:] == ["look"] and s.sent() == []


def test_a_look_records_what_became_of_an_open_request_and_sends_nothing(enabled):
    s = enabled
    waits(s)
    s.sign(STEP)
    s.checks.asked.clear()
    files = s.journal_files()
    # The request is unused and its signed order is here: a look goes no further.
    assert look(s) == ops.OWNER_KIND_OFFLINE
    assert s.actions()[1:] == ["look"] and s.sent() == []
    assert s.journal_files() == files and s.checks.asked == []
    s.fate(STEP, "confirmed")
    look(s)
    assert s.states() == {STEP: "settled"}
    assert s.checks.asked == ["settles", "observe"] and s.sent() == []
    # Nothing is left to look at.
    calls = s.calls()
    look(s)
    assert s.calls() == calls


def test_a_look_prepares_nothing_and_hands_an_unsigned_request_over_again(enabled, capsys):
    s = enabled
    look(s)
    assert s.calls() == [] and s.journal_files() == {}
    s.journal.append(STEP, dict(plan_of(s), state="planned"))
    look(s)
    assert s.calls() == [] and s.checks.asked == []
    waits(s)
    capsys.readouterr()
    with pytest.raises(towner.OwnerWaiting, match="waits for the owner's signature"):
        look(s)
    assert "The owner carries" in capsys.readouterr().out
    assert s.actions() == [f"prepare {STEP}", "look"]


def plan_of(s, amount=AMOUNT) -> dict:
    return {
        "kind": "principal",
        "wallet": OWNER,
        "destination": s.pool,
        "name": SEAT,
        "signer": "tosctl",
        "owner_wallet": SEAT,
        "order": "deposit",
        "order_args": {"pool": SEAT, "amount_nanotos": amount},
    }


def test_a_look_records_a_request_the_tool_wrote_before_the_run_stopped(enabled):
    s = enabled

    def stop(op_id, point):
        if point == "request":
            raise KeyboardInterrupt

    with pytest.MonkeyPatch.context() as m:
        m.setattr(ops, "crash_point", stop)
        with pytest.raises(KeyboardInterrupt):
            order(s)
    assert s.states() == {STEP: "planned"}
    s.checks.refuse_business = "not now"
    # Recorded by the look alone, whatever the command's conditions say now; the
    # tool's statement of the pool was lost, so it is never signed.
    with pytest.raises(lib.TestnetError, match="is not to be signed or sent"):
        look(s)
    assert s.states() == {STEP: "prepared"} and s.checks.asked == ["business"]


def test_a_look_leaves_a_record_of_a_key_held_here_alone(enabled):
    s = enabled
    step = f"deploy-pool-{SEAT}"
    s.journal.append(step, {"kind": "deploy-pool", "wallet": s.operator, "state": "planned"})
    s.journal.append(step, {"state": "broadcast"})
    files = s.journal_files()
    look(s, [step])
    assert s.calls() == [] and s.journal_files() == files


def test_a_look_is_for_the_seats_own_orders_only(enabled):
    s = enabled
    s.journal.append(STEP, dict(plan_of(s), wallet="0:" + "d5" * 32, state="planned"))
    untouched(s, lambda: look(s), "not of node-1's owner")


def test_nothing_is_sent_that_the_check_no_longer_allows(enabled):
    s = enabled
    waits(s)
    s.sign(STEP)
    s.checks.refuse_business = "the pool does not lack this any more"
    files = s.journal_files()
    with pytest.raises(lib.TestnetError) as caught:
        order(s)
    text = str(caught.value)
    assert text.startswith("the pool does not lack this any more. Nothing was sent: ")
    current = s.view(STEP).current
    assert f"generation 1, request {current.request_hash}" in text
    assert f"left to expire (deadline {current.line['deadline']})" in text
    assert "prepares the next request under the same name" in text
    assert s.sent() == [] and s.journal_files() == files
    assert s.actions()[1:] == ["look"]
    # Left alone, it expires; only then is the next request prepared, under the
    # same name, and only when the check passes again.
    s.fate(STEP, "expired")
    with pytest.raises(towner.OwnerWaiting, match="expired unused"):
        order(s)
    with pytest.raises(lib.TestnetError, match="^the pool does not lack this any more$"):
        order(s)
    assert [a for a in s.actions() if a.startswith("prepare")] == [f"prepare {STEP}"]
    s.checks.refuse_business = None
    waits(s)
    assert s.generation(STEP).name == "g2" and s.sent() == []


@pytest.mark.parametrize("kind", ["seats", "owner"])
def test_a_check_that_waits_still_ends_the_command_as_waiting(enabled, kind):
    s = enabled
    waits(s)
    s.sign(STEP)
    waiting = {"seats": elections.WaitingForSeats, "owner": towner.OwnerWaiting}[kind]

    def business():
        raise waiting("the next election may open too soon")

    with pytest.raises(waiting, match="too soon. Nothing was sent: the signed request"):
        order(s, business=business)
    assert s.sent() == []


def test_one_request_per_owner_wallet(enabled):
    s = enabled
    waits(s)
    for state in ("prepared", "broadcast", "planned"):
        if state == "broadcast":
            s.journal.append(STEP, {"state": "broadcast"})
        if state == "planned":
            s.fate(STEP, "expired")
            with pytest.raises(towner.OwnerWaiting):
                order(s)
        assert s.states() == {STEP: state}
        untouched(
            s,
            lambda: order(s, step=f"principal2-{SEAT}"),
            f"operation {STEP} of {OWNER} is unfinished \\({state}\\); finish it first, by "
            f"running its own command again: nothing was prepared for principal2-{SEAT}",
        )
        if state == "broadcast":
            # As it was before the line written by hand above.
            path = s.journal.path(STEP)
            path.write_text("".join(path.read_text().splitlines(keepends=True)[:-1]))


# ---------------------------------------------------------------- the result


def test_a_confirmation_this_side_does_not_read_as_done_never_settles(enabled):
    s = enabled
    waits(s)
    s.sign(STEP)
    s.checks.unsettled = "the pool was credited 4 nanotos, not the planned 5"
    with pytest.raises(lib.TestnetError, match="stays as it is: the pool was credited 4"):
        order(s)
    assert s.states() == {STEP: "broadcast"} and s.sent() == [STEP]
    # Running again looks, reads the same, and sends nothing more.
    with pytest.raises(lib.TestnetError, match="stays as it is: the pool was credited 4"):
        order(s)
    assert s.states() == {STEP: "broadcast"} and s.sent() == [STEP]
    assert "observe" not in s.checks.asked
    s.checks.unsettled = None
    assert order(s)["state"] == "settled"
    assert s.sent() == [STEP]


def test_a_failed_order_is_never_tried_again_by_itself(enabled):
    s = enabled
    s.edit(lambda state: state.update(on_send="failed"))
    waits(s)
    s.sign(STEP)
    with pytest.raises(lib.TestnetError, match=f"operation {STEP} failed"):
        order(s)
    assert s.states() == {STEP: "failed"}
    calls = s.calls()
    for _ in range(2):
        with pytest.raises(lib.TestnetError, match="A person may start another attempt"):
            order(s)
        with pytest.raises(lib.TestnetError, match="A person may start another attempt"):
            order(s, business=lambda: None)
    look(s)
    assert s.calls() == calls and s.sent() == [STEP]
    assert "settles" not in s.checks.asked


# ---------------------------------------------------------------- the waiting exit status


def argv(s, *command) -> list[str]:
    common = ["--ceremony", str(s.ceremony), "--tos-root", str(s.tos), "--fift", "fift"]
    return [*command, *common, "--rpc", "http://a", "--confirm-rpc", "http://b"]


def test_waiting_for_the_owner_ends_the_command_with_the_waiting_status(
    enabled, monkeypatch, capsys
):
    s = enabled
    monkeypatch.setattr(elections, "operations_for", lambda args, global_id: s.ops)

    def second_unit(args, operations, global_id, profile):
        return order(s)

    monkeypatch.setattr(elections, "second_unit", second_unit)
    assert elections.main(argv(s, "second-unit", "--name", SEAT)) == elections.WAITING_EXIT
    printed = capsys.readouterr()
    directory = s.generation(STEP)
    assert f"The owner carries {directory / 'request'}" in printed.out
    assert f"request {s.view(STEP).current.request_hash}" in printed.out
    assert printed.err == (
        f"testnet-elections: waiting for the owner: {STEP} waits for the owner's signature\n"
    )
    s.sign(STEP)
    assert elections.main(argv(s, "second-unit", "--name", SEAT)) == 0
    # A refusal is not waiting.
    s.edit(lambda state: state.update(on_send="failed"))
    monkeypatch.setattr(elections, "second_unit", lambda *a: order(s, step=f"principal2-{SEAT}"))
    assert elections.main(argv(s, "second-unit", "--name", SEAT)) == elections.WAITING_EXIT
    s.sign(f"principal2-{SEAT}")
    assert elections.main(argv(s, "second-unit", "--name", SEAT)) == 1


# ---------------------------------------------------------------- a person's commands


def manual(s, command, **fields):
    base = dict(
        command=command,
        settled=False,
        failed=None,
        abandoned=False,
        checkpoint=False,
        dry_run=False,
        hint=None,
        block_boc=None,
    )
    base.update(fields)
    return elections.manual(elections.argparse.Namespace(**dict(vars(s.args), **base)), s.ops)


def failed(s, step=STEP):
    s.edit(lambda state: state.update(on_send="failed"))
    waits(s, step=step)
    s.sign(step)
    with pytest.raises(lib.TestnetError, match="failed"):
        order(s, step=step)
    s.edit(lambda state: state.update(on_send="confirmed"))


def test_retry_gives_a_failed_order_a_new_name_and_takes_over_the_plan_only(enabled, capsys):
    s = enabled
    failed(s)
    manual(s, "retry", step=STEP, reason="the pool was not ready")
    shown = json.loads(capsys.readouterr().out.splitlines()[-1])
    successor = f"{STEP}.attempt-2"
    assert shown == {
        "id": successor,
        "state": "planned",
        "predecessor": STEP,
        "reason": "the pool was not ready",
    }
    lines = s.journal.lines(successor)
    assert len(lines) == 1
    assert {k: v for k, v in lines[0].items() if k != "utc"} == dict(
        plan_of(s), state="planned", predecessor=STEP, reason="the pool was not ready"
    )
    assert s.journal.record(STEP)["state"] == "failed"
    # The same command goes on with the new attempt, from its first request.
    waits(s)
    assert s.generation(STEP) == s.ceremony / "owner-requests" / successor / "g1"
    s.sign(STEP)
    assert order(s)["id"] == successor
    assert s.sent() == [STEP, successor]


def test_a_plan_never_changes_under_its_name(enabled):
    s = enabled
    waits(s)
    untouched(
        s,
        lambda: order(s, amount=AMOUNT + 1),
        f"operation {STEP} exists with another plan \\(differing: \\['order_args'\\]\\)",
    )
    failed_step = f"principal2-{SEAT}"
    s.fate(STEP, "expired")
    with pytest.raises(towner.OwnerWaiting):
        order(s)
    waits(s)
    s.sign(STEP)
    order(s)
    failed(s, failed_step)
    manual(s, "retry", step=failed_step, reason="again")
    # Another amount is not the retried step's: it needs a name of its own.
    untouched(
        s,
        lambda: order(s, step=failed_step, amount=AMOUNT + 1),
        f"operation {failed_step}.attempt-2 exists with another plan",
    )


@pytest.mark.parametrize("state", ["planned", "prepared", "broadcast", "settled"])
def test_retry_is_only_for_an_order_that_failed_or_was_closed(enabled, state):
    s = enabled
    if state == "planned":
        s.journal.append(STEP, dict(plan_of(s), state="planned"))
    else:
        waits(s)
    if state == "broadcast":
        s.sign(STEP)
        s.edit(lambda st: st.update(on_send="unknown"))
        with pytest.raises(towner.OwnerWaiting):
            order(s)
    if state == "settled":
        s.sign(STEP)
        order(s)
    assert s.states() == {STEP: state}
    untouched(
        s,
        lambda: manual(s, "retry", step=STEP, reason="again"),
        f"the newest attempt {STEP} is {state}; only a failed one, or one a person closed",
    )


def test_retry_needs_a_reason(enabled):
    failed(enabled)
    untouched(
        enabled, lambda: manual(enabled, "retry", step=STEP, reason=" "), "a retry needs a reason"
    )


def test_retry_of_a_key_held_here_goes_the_way_it_always_did(boarding, monkeypatch):  # noqa: F811
    b = boarding
    seen = []
    monkeypatch.setattr(b["ops"], "retry", lambda step, reason: seen.append(step) or {})
    args = elections.argparse.Namespace(
        **dict(vars(b["args"]), command="retry", step="fund-op-node-1", reason="again")
    )
    elections.manual(args, b["ops"])
    assert seen == ["fund-op-node-1"]


def test_retry_takes_the_owners_path_only_for_the_seats_own_order(enabled, monkeypatch):
    s = enabled
    # An order of the tool for a wallet the seat does not name: no path retries it.
    other = dict(plan_of(s), wallet="0:" + "d5" * 32)
    s.journal.append(STEP, dict(other, state="planned"))
    s.journal.append(STEP, {"state": "failed"})
    untouched(
        s,
        lambda: manual(s, "retry", step=STEP, reason="again"),
        "^retry is not available for a seat with an offline owner",
    )
    # A record no tool signed goes the way of a key held here, whatever it names.
    step, seen = f"principal2-{SEAT}", []
    held = {k: v for k, v in plan_of(s).items() if k != "signer"}
    s.journal.append(step, dict(held, state="planned"))
    s.journal.append(step, {"state": "failed"})
    monkeypatch.setattr(s.ops, "retry", lambda step, reason: seen.append(step) or {})
    manual(s, "retry", step=step, reason="again")
    assert seen == [step] and s.journal.attempts(step) == [(1, step)]


def test_record_abandoned_stays_refused_and_names_owner_abandon(enabled, capsys):
    s = enabled
    s.journal.append(STEP, dict(plan_of(s), state="planned"))
    capsys.readouterr()
    untouched(
        s,
        lambda: manual(s, "record", id=STEP, abandoned=True),
        "^record --abandoned is not available for a seat with an offline owner: operation "
        f"{STEP} of seat {SEAT}",
    )
    assert f"`owner-abandon --id {STEP} --decided-by NAME --reason TEXT`" in capsys.readouterr().err


@pytest.mark.parametrize(
    "command,fields",
    [
        ("record", dict(settled=True, hint="ab" * 32)),
        ("record", dict(failed="c")),
        ("resubmit", {}),
    ],
)
def test_the_other_manual_commands_stay_refused_for_an_order_of_the_tool(enabled, command, fields):
    s = enabled
    waits(s)
    untouched(
        s,
        lambda: manual(s, command, id=STEP, **fields),
        "is not available for a seat with an offline owner",
    )


# ---------------------------------------------------------------- what reads the journal


def test_a_closed_order_is_not_an_open_return(enabled):
    s = enabled
    journal, name = s.journal, SEAT
    assert elections.next_return(journal, name) == (f"return-{name}-1", None)
    journal.append(f"return-{name}-1", dict(plan_of(s), state="planned"))
    for state in ("prepared", "broadcast"):
        journal.append(f"return-{name}-1", {"state": state})
        op_id, existing = elections.next_return(journal, name)
        assert (op_id, existing["state"]) == (f"return-{name}-1", state)
    journal.append(f"return-{name}-1", {"state": "closed-manual"})
    assert elections.next_return(journal, name) == (f"return-{name}-2", None)


def peer_seat(b):
    """A second seat whose principal step the journal knows, and its owner."""
    pools = elections.read_pools(b["ceremony"])
    owner = pools["ext-02"]["owner"] = "-1:" + "cc" * 32
    pools["ext-02"]["operator"] = "-1:" + "dd" * 32
    (b["ceremony"] / "pools.json").write_text(json.dumps(pools))
    return owner


def test_a_principal_whose_request_is_out_may_have_been_sent(taken_back):  # noqa: F811
    b = taken_back
    peer_seat(b)
    own = b["pool"].split(":")[1]
    journal = b["ops"].journal

    def funded():
        return elections.other_funded_seats(b["ops"], b["ceremony"], own, UNIT)

    assert funded() == set()
    journal.append("principal-ext-02", {"kind": "principal", "state": "planned"})
    assert funded() == set()
    journal.append("principal-ext-02", {"state": "prepared"})
    assert funded() == {PEER_ACCOUNT}
    journal.append("principal-ext-02", {"state": "closed-manual"})
    assert funded() == set()


def test_a_withdrawal_whose_request_is_out_may_take_the_stake(taken_back):  # noqa: F811
    b = taken_back
    owner = peer_seat(b)
    journal = b["ops"].journal
    done = {k: v for k, v in journal.record("principal-node-1").items() if k not in ("id", "utc")}
    # The peer's first principal as its own onboarding journals it: from its owner.
    journal.append(
        "principal-ext-02",
        dict(done, name="ext-02", wallet=owner, destination=f"-1:{PEER_ACCOUNT}"),
    )
    b["chain"].account(f"-1:{PEER_ACCOUNT}")["balance"] = UNIT + 2 * NANO
    upcoming = elections.next_election(b["ops"], elections.elector_state(b["ops"]))

    def counts():
        return elections.seats_that_can_stand(b["args"], b["ops"], UNIT, upcoming["closes"])

    standing = counts()
    journal.append("w-1", {"kind": "withdraw", "wallet": owner, "state": "planned"})
    journal.append("w-1", {"state": "prepared"})
    assert counts() == standing - 1
    journal.append("w-1", {"state": "closed-manual"})
    assert counts() == standing
