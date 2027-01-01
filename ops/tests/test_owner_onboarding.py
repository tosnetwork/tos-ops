"""Onboarding a seat whose owner signs on an offline machine: the pool deployment
and the two principal deposits through the owner's own tool, and the same
commands for a seat whose owner key is held here, which must not change."""

import argparse
import hashlib
import json
import re

import fakechain
import pytest
import tos_lib as lib
import tos_owner as towner
from offline_owner import NAMESPACE, ORDER_FEE, SEAT, seat  # noqa: F401 (seat is a fixture)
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
    name_in_genesis_set,
    operator,
    planned_profile,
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


# ---------------------------------------------------------------- a seat with an offline owner

PROFILE = planned_profile(4)
AMOUNTS = lib.pool_amounts(PROFILE, team=True)
DEPLOY, PRINCIPAL, SECOND = f"deploy-pool-{SEAT}", f"principal-{SEAT}", f"principal2-{SEAT}"
OTHER_POOL = "-1:" + "5e" * 32


def ssh(s):
    return elections.onboard(s.args, s.ops, 2, PROFILE)


def no_host(s):
    args = argparse.Namespace(
        **dict(vars(s.args), no_host=True, team_operator_run=True, host=None, ssh_key=None)
    )
    return elections.onboard_external(args, s.ops, 2, PROFILE)


def second_unit(s):
    return elections.second_unit(s.args, s.ops, 2, PROFILE)


def operator_is_ready(s):
    """The operator's own steps are done: its wallet is active."""
    s.chain.account(s.operator).update(state="active", code=fakechain.WALLET_CODE)


def election_one_is_final(s):
    set_elector({"chain": s.chain}, past_members={s.pool.split(":")[1]: (10_002 * NANO, False)})


def until(s, command, step):
    """Run `command`, the owner signing every earlier request, until the request of
    `step` waits for the owner's signature."""
    for _ in range(8):
        with pytest.raises(towner.OwnerWaiting) as waiting:
            command(s)
        assert "waits for the owner's signature" in str(waiting.value)
        waits_for = str(waiting.value).split()[0]
        if waits_for == step:
            return
        s.sign(waits_for)
    raise AssertionError(f"{step} was never prepared")


def onboarded(s):
    s.finish(lambda: ssh(s))
    election_one_is_final(s)


# The three orders of onboarding: the command that asks for each, what must have
# happened before, and the amount the same command sends for a key held here.
ORDERS = {
    DEPLOY: (no_host, lambda s: None, AMOUNTS["deploy"], "deploy-pool"),
    PRINCIPAL: (ssh, lambda s: None, AMOUNTS["principal"], "deposit"),
    SECOND: (second_unit, onboarded, AMOUNTS["second_unit"], "deposit"),
}
each_order = pytest.mark.parametrize("step", sorted(ORDERS))


def prepared(s, step):
    """The request of `step` is out and its signed order is back; nothing was sent."""
    command, before, amount, order = ORDERS[step]
    before(s)
    if command is no_host:
        operator_is_ready(s)
    until(s, command, step)
    s.sign(step)
    return (lambda: command(s)), amount


def settled(s) -> list[str]:
    return sorted(op_id for op_id, state in s.states().items() if state == "settled")


@pytest.mark.parametrize("command", [ssh, no_host])
def test_nothing_is_paid_to_an_owner_wallet_made_for_another_namespace(seat, command):  # noqa: F811
    """The public files were swapped after the seat was registered: the bootstrap
    wallet signs nothing for it, not even the operator's fee money."""
    s = seat
    other = "00" * 31 + "01"
    for path in (s.identity, s.identity.with_name("owner-online.json")):
        path.write_text(json.dumps(dict(json.loads(path.read_text()), namespace=other)))
    sent, journal = list(s.chain.sent), s.states()
    with pytest.raises(
        lib.OpsError,
        match=f"of the namespace '{other}', not of this network's AUTH tag {NAMESPACE}.*"
        "nothing is paid to it",
    ):
        command(s)
    assert s.chain.sent == sent and s.states() == journal
    assert f"fund-owner-{SEAT}" not in s.states() and s.calls() == []


def test_a_team_host_is_onboarded_with_the_owners_deposit(seat, capsys):  # noqa: F811
    s = seat
    with pytest.raises(towner.OwnerWaiting, match=f"{PRINCIPAL} waits for the owner's signature"):
        ssh(s)
    shown = capsys.readouterr().out
    assert f"The owner carries {s.generation(PRINCIPAL) / 'request'}" in shown
    # Everything before the owner's order is done, and nothing after it.
    assert settled(s) == [DEPLOY, f"fund-op-{SEAT}", f"fund-owner-{SEAT}"]
    assert not any("enable-elections.sh" in c for c in s.host.commands)
    assert s.states()[PRINCIPAL] == "prepared" and s.sent() == []
    s.sign(PRINCIPAL)
    ssh(s)
    assert settled(s) == [DEPLOY, f"fund-op-{SEAT}", f"fund-owner-{SEAT}", PRINCIPAL]
    assert f"activate-owner-{SEAT}" not in s.states()
    # The pool was deployed by the host's operator wallet, as for any team host.
    deployed = s.journal.record(DEPLOY)
    assert (deployed["kind"], deployed["wallet"]) == ("deploy-pool", s.operator)
    assert "signer" not in deployed
    # One order of the owner: the principal, to the seat's pool.
    record = s.journal.record(PRINCIPAL)
    assert s.sent() == [PRINCIPAL]
    assert (record["kind"], record["signer"], record["order"]) == ("principal", "tosctl", "deposit")
    assert record["order_args"] == {"pool": SEAT, "amount_nanotos": AMOUNTS["principal"]}
    assert (record["wallet"], record["destination"]) == (s.owner, s.pool)
    assert record["value"] == AMOUNTS["principal"]
    assert record["observed"] == {
        "pool": s.pool,
        "pool_nanotos": AMOUNTS["deploy"] + AMOUNTS["principal"],
    }
    assert s.actions() == [f"prepare {PRINCIPAL}", "look", "look", "send"]
    assert elections.read_pools(s.ceremony)[SEAT]["principal_sent"] is True
    assert s.host.commands[-1].endswith(f"--name {SEAT} --stake-tos 10002 --max-factor 3.0")
    # No key of the owner was made, placed or looked for on this machine.
    assert sorted(p.name for p in (s.ceremony / "secret").iterdir()) == ["main-wallet.pk"]
    assert not (s.ceremony / "pool-owners").exists()


def test_a_host_of_its_operator_gets_the_pool_and_the_principal_from_the_owner(seat):  # noqa: F811
    s = seat
    with pytest.raises(towner.OwnerWaiting, match=f"{DEPLOY} waits for the owner's signature"):
        no_host(s)
    assert settled(s) == [f"fund-op-{SEAT}", f"fund-owner-{SEAT}"]
    assert s.chain.account(s.pool)["state"] != "active"
    s.sign(DEPLOY)
    # The principal's request is prepared only after the deployment has settled.
    with pytest.raises(towner.OwnerWaiting, match=f"{PRINCIPAL} waits for the owner's signature"):
        no_host(s)
    assert s.states()[DEPLOY] == "settled" and s.sent() == [DEPLOY]
    s.sign(PRINCIPAL)
    with pytest.raises(elections.WaitingForOperator, match="tos-operator.py onboard"):
        no_host(s)
    assert s.sent() == [DEPLOY, PRINCIPAL]
    assert s.actions() == [
        f"prepare {DEPLOY}",
        "look",
        "look",
        "send",
        f"prepare {PRINCIPAL}",
        "look",
        "look",
        "send",
    ]
    record = s.journal.record(DEPLOY)
    assert (record["kind"], record["signer"]) == ("owner-deploy-pool", "tosctl")
    assert record["order"] == "deploy-pool"
    assert record["order_args"] == {"pool": SEAT, "amount_nanotos": AMOUNTS["deploy"]}
    assert (record["wallet"], record["destination"]) == (s.owner, s.pool)
    assert f"activate-owner-{SEAT}" not in s.states()
    operator_is_ready(s)
    done = no_host(s)
    assert done["pool_nanotos"] == AMOUNTS["deploy"] + AMOUNTS["principal"]
    assert s.sent() == [DEPLOY, PRINCIPAL]


def test_the_second_unit_is_the_owners_deposit_too(seat, capsys):  # noqa: F811
    s = seat
    s.finish(lambda: ssh(s))
    set_elector({"chain": s.chain})
    with pytest.raises(lib.OpsError, match="election 1's result is not final"):
        second_unit(s)
    assert f"fund-second-{SEAT}" not in s.states()
    election_one_is_final(s)
    with pytest.raises(towner.OwnerWaiting, match=f"{SECOND} waits for the owner's signature"):
        second_unit(s)
    assert s.states()[f"fund-second-{SEAT}"] == "settled"
    s.sign(SECOND)
    capsys.readouterr()
    done = second_unit(s)
    record = s.journal.record(SECOND)
    assert (record["kind"], record["order"], record["state"]) == ("principal", "deposit", "settled")
    assert record["order_args"] == {"pool": SEAT, "amount_nanotos": AMOUNTS["second_unit"]}
    assert s.sent() == [PRINCIPAL, SECOND]
    total = AMOUNTS["deploy"] + AMOUNTS["principal"] + AMOUNTS["second_unit"]
    assert done == {
        "name": SEAT,
        "pool": s.pool,
        "second_unit_nanotos": AMOUNTS["second_unit"],
        "pool_nanotos": total,
    }
    assert s.chain.account(s.pool)["balance"] == total


# What each step of a team pool's onboarding and second unit moves.
VALUES = {
    f"fund-op-{SEAT}": AMOUNTS["operator_funding"],
    f"fund-owner-{SEAT}": AMOUNTS["owner_funding"],
    DEPLOY: AMOUNTS["deploy"],
    PRINCIPAL: AMOUNTS["principal"],
    f"fund-second-{SEAT}": AMOUNTS["second_unit"],
    SECOND: AMOUNTS["second_unit"],
}


def values(journal) -> dict:
    return {r["id"]: r["value"] for r in journal.all() if r and "value" in r}


def test_what_a_key_held_here_moves_for_the_teams_pool(boarding):  # noqa: F811
    b = boarding
    name_in_genesis_set(b)
    elections.onboard(b["args"], b["ops"], 2, PROFILE)
    set_elector(b, past_members={pool_id(b): (10_002 * NANO, False)})
    elections.second_unit(b["args"], b["ops"], 2, PROFILE)
    # Its one step more, the activation of the owner wallet, moves nothing.
    assert values(b["ops"].journal) == dict(VALUES, **{f"activate-owner-{SEAT}": 0})
    assert b["chain"].account(b["pool"])["balance"] == sum(
        AMOUNTS[k] for k in ("deploy", "principal", "second_unit")
    )


@pytest.mark.parametrize("command", [ssh, no_host])
def test_an_offline_owner_moves_the_same_amounts(seat, command):  # noqa: F811
    """The same commands for the same kind of pool: every step moves what it moves
    for a key held here, whoever deploys the pool."""
    s = seat
    if command is no_host:
        operator_is_ready(s)
    s.finish(lambda: command(s))
    election_one_is_final(s)
    s.finish(lambda: second_unit(s))
    assert values(s.journal) == VALUES
    assert s.chain.account(s.pool)["balance"] == sum(
        AMOUNTS[k] for k in ("deploy", "principal", "second_unit")
    )
    spent = AMOUNTS["principal"] + AMOUNTS["second_unit"]
    spent += AMOUNTS["deploy"] if command is no_host else 0
    assert s.sent() == ([DEPLOY] if command is no_host else []) + [PRINCIPAL, SECOND]
    paid = AMOUNTS["owner_funding"] + AMOUNTS["second_unit"] - s.chain.account(s.owner)["balance"]
    assert paid == spent + len(s.sent()) * ORDER_FEE


# ---------------------------------------------------------------- the order of a run


@each_order
def test_a_deposit_that_is_out_is_recorded_before_any_condition_of_the_command(seat, step):  # noqa: F811
    s = seat
    command, _ = prepared(s, step)
    s.land(step)

    def down():
        raise lib.OpsError("the network cannot be read")

    with pytest.MonkeyPatch.context() as m:
        # The first thing each of the commands does after its look.
        m.setattr(elections, "previous_wallets", lambda args: down())
        m.setattr(elections.lib, "pool_amounts", lambda *a, **k: down())
        with pytest.raises(lib.OpsError, match="^the network cannot be read$"):
            command()
    assert s.states()[step] == "settled"
    assert s.sent().count(step) == 1 and s.actions()[-1] == "look"


@each_order
def test_a_signed_deposit_is_not_sent_once_the_owner_cannot_pay_it(seat, step):  # noqa: F811
    s = seat
    command, amount = prepared(s, step)
    sent, files = s.sent(), s.journal_files()
    wallet = s.chain.account(s.owner)
    before, wallet["balance"] = wallet["balance"], amount - 1
    with pytest.raises(lib.OpsError, match="the pool owner .*holds") as refused:
        command()
    assert "Nothing was sent: the signed request of " + step in str(refused.value)
    assert "left to expire" in str(refused.value)
    assert s.sent() == sent and s.journal_files() == files
    wallet["balance"] = before
    command() if step != DEPLOY else s.finish(command)
    assert s.states()[step] == "settled" and s.sent().count(step) == 1


@pytest.mark.parametrize("step", [PRINCIPAL, SECOND])
def test_a_signed_deposit_is_not_sent_to_a_pool_that_changed(seat, step):  # noqa: F811
    s = seat
    command, _ = prepared(s, step)
    sent = s.sent()
    pool = s.chain.account(s.pool)
    code, pool["code"] = pool["code"], fakechain.WALLET_CODE
    with pytest.raises(lib.OpsError, match="Nothing was sent"):
        command()
    assert s.sent() == sent and s.states()[step] == "prepared"
    pool["code"] = code
    command()
    assert s.states()[step] == "settled"


class Stopped(BaseException):
    """A run that stops where it stands."""


@pytest.mark.parametrize("funded", ["nothing", "the operator"])
@pytest.mark.parametrize("call", ["principal", "deploy"])
def test_no_order_is_planned_before_the_owner_was_funded(seat, call, funded):  # noqa: F811
    s = seat
    missing = "fund-op"
    if funded == "the operator":

        def stop(*args, **kwargs):
            raise Stopped()

        with pytest.MonkeyPatch.context() as m:
            m.setattr(elections, "fund_offline_owner", stop)
            with pytest.raises(Stopped):
                no_host(s)
        assert s.states() == {f"fund-op-{SEAT}": "settled"}
        missing = "fund-owner"
    files = s.journal_files()
    steps = elections.journal_steps(s.args, s.ops, SEAT)
    common = (s.args, s.ops, 2, SEAT, s.pool, s.owner, s.operator)
    with pytest.raises(lib.OpsError, match=f"operation {missing}-{SEAT} is not settled"):
        if call == "principal":
            s.chain.account(s.pool).update(state="active")
            elections.send_principal(*common, AMOUNTS["principal"], steps, operation="onboard")
        else:
            elections.owner_deploys_pool(
                *common,
                AMOUNTS["deploy"],
                AMOUNTS["principal"],
                steps,
                elections.ops.OWNER_KIND_OFFLINE,
            )
    assert s.calls() == [] and s.journal_files() == files


def test_a_principal_outside_an_enabled_command_is_refused(seat):  # noqa: F811
    s = seat
    steps = elections.journal_steps(s.args, s.ops, SEAT)
    with pytest.raises(lib.OpsError, match=f"^{PRINCIPAL} is not available yet for a seat"):
        elections.send_principal(
            s.args, s.ops, 2, SEAT, s.pool, s.owner, s.operator, AMOUNTS["principal"], steps
        )
    assert s.calls() == [] and s.journal_files() == {}


# ---------------------------------------------------------------- what settles a deposit


@each_order
def test_a_deposit_settles_only_with_the_planned_amount_credited(seat, step):  # noqa: F811
    s = seat
    command, amount = prepared(s, step)
    digest = s.view(step).current.request_hash
    s.edit(lambda state: state["requests"][digest].update(credited=amount - 1))
    message = (
        f"stays as it is: the tool reports {amount - 1} nanotos credited to the pool "
        f"{s.pool}, not the planned {amount}"
    )
    for _ in range(2):
        with pytest.raises(lib.OpsError, match=re.escape(message)):
            command()
        assert s.states()[step] == "broadcast" and s.sent().count(step) == 1
    if step == PRINCIPAL:
        assert "principal_sent" not in elections.read_pools(s.ceremony)[SEAT]
        assert not any("enable-elections.sh" in c for c in s.host.commands)


@each_order
def test_a_deposit_settles_only_when_the_pool_reads_as_planned(seat, step):  # noqa: F811
    s = seat
    command, _ = prepared(s, step)
    s.land(step)
    pool = s.chain.account(s.pool)
    code, pool["code"] = pool["code"], fakechain.WALLET_CODE
    for _ in range(2):
        with pytest.raises(lib.OpsError, match="but the pool is not the expected one"):
            command()
        assert s.states()[step] == "prepared" and s.sent().count(step) == 1
    pool["code"] = code
    # A pool that cannot be read is not a mismatch: the command waits.
    with pytest.MonkeyPatch.context() as m:

        def unread(*args, **kwargs):
            raise lib.OpsError("http://b: timed out")

        m.setattr(elections, "verify_pool_both", unread)
        with pytest.raises(towner.OwnerWaiting, match="could not be read on both validators"):
            command()
    assert s.states()[step] == "prepared"
    s.finish(command)
    assert s.states()[step] == "settled" and s.sent().count(step) == 1


def test_the_second_unit_reaches_a_pool_whose_role_was_moved_on_record(seat):  # noqa: F811
    """A seat moved to a new host: the pool still derives from the recorded operator
    and its validator role is the new wallet's. The deposit is sent and settles when
    the ceremony recorded that change, and is not even planned when it did not."""
    s = seat
    onboarded(s)
    moved = "-1:" + "7a" * 32
    s.chain.account(s.pool)["data"] = lib.cell_from_bits(
        elections.address_bits(s.owner) + elections.address_bits(moved)
    )
    with pytest.raises(lib.OpsError, match="reports roles"):
        second_unit(s)
    assert SECOND not in s.states()
    entry = {
        "id": f"change-{SEAT}-1",
        "name": SEAT,
        "pool": s.pool,
        "previous": s.operator,
        "validator": moved,
    }
    (s.ceremony / lib.VALIDATOR_CHANGES_FILE).write_text(json.dumps(entry) + "\n")
    s.finish(lambda: second_unit(s))
    assert s.states()[SECOND] == "settled" and s.sent() == [PRINCIPAL, SECOND]


@each_order
def test_a_failed_deposit_is_sent_again_only_by_a_persons_retry(seat, step):  # noqa: F811
    s = seat
    command, _ = prepared(s, step)
    s.edit(lambda state: state.update(on_send="failed"))
    with pytest.raises(lib.OpsError, match=f"operation {step} failed"):
        command()
    s.edit(lambda state: state.update(on_send="confirmed"))
    calls = s.calls()
    for _ in range(2):
        with pytest.raises(lib.OpsError, match=f"A person may start.*retry --step {step}"):
            command()
    assert s.calls() == calls and s.sent().count(step) == 1
    assert s.states()[step] == "failed"
    if step != SECOND:
        assert "principal_sent" not in elections.read_pools(s.ceremony)[SEAT]
    towner.OwnerOrders(s.ceremony).retry(step, "the pool was not ready")
    s.finish(command)
    assert s.states()[f"{step}.attempt-2"] == "settled"
    assert s.sent().count(f"{step}.attempt-2") == 1 and s.sent().count(step) == 1


# ---------------------------------------------------------------- the pool


@each_order
def test_a_request_for_a_pool_the_tool_derives_otherwise_is_withheld(seat, step, capsys):  # noqa: F811
    s = seat
    command, before, _, _ = ORDERS[step]
    before(s)
    s.edit(lambda state: state.update(prepare={"pool": OTHER_POOL}))
    capsys.readouterr()
    with pytest.raises(lib.OpsError, match="is not to be signed or sent") as refused:
        command(s)
    assert f"the tool computed the pool ['{SEAT} {OTHER_POOL}']" in str(refused.value)
    assert "The owner carries" not in capsys.readouterr().out
    assert s.view(step).current.line["withheld"]
    # Not sent even when a signed order for it turns up.
    s.sign(step)
    with pytest.raises(lib.OpsError, match="is not to be signed or sent"):
        command(s)
    assert step not in s.sent()


@pytest.mark.parametrize("command", [ssh, no_host, second_unit])
def test_a_recorded_pool_that_the_roles_do_not_derive_is_refused(seat, command):  # noqa: F811
    s = seat
    pools = json.loads((s.ceremony / "pools.json").read_text())
    pools[SEAT]["pool"] = OTHER_POOL
    (s.ceremony / "pools.json").write_text(json.dumps(pools))
    for name in ("genesis-records.json", "genesis-set.json"):
        (s.ceremony / name).write_text(json.dumps([{"validator_id": OTHER_POOL.split(":")[1]}]))
    # Refused by this side's own derivation, or before it by the owner's tool, which
    # is asked again because the record is not the one it derived the pool for.
    either = "but its owner and operator derive|the owner's tool reports for .* the pools"
    sent = list(s.chain.sent)
    with pytest.raises(lib.OpsError, match=either):
        command(s)
    assert s.calls() == [] and s.journal_files() == {} and s.chain.sent == sent


def test_a_pool_that_is_deployed_already_gets_no_deployment_order(seat, capsys):  # noqa: F811
    s = seat
    init = elections.pool_state_init(elections.single_nominator_code(s.tos), s.owner, s.operator)
    s.chain.account(s.pool).update(state="active", code=init.refs[0], data=init.refs[1])
    until(s, no_host, PRINCIPAL)
    assert DEPLOY not in s.states() and s.actions() == [f"prepare {PRINCIPAL}"]
    assert "is already deployed with the pinned code and roles" in capsys.readouterr().out


def test_the_owner_does_not_take_over_a_failed_deployment_of_the_operator_wallet(seat):  # noqa: F811
    s = seat
    plan = {"kind": "deploy-pool", "wallet": s.operator, "destination": s.pool, "name": SEAT}
    s.journal.append(DEPLOY, dict(plan, state="planned"))
    s.journal.append(DEPLOY, {"state": "failed"})
    with pytest.raises(lib.OpsError, match="does not succeed an attempt of another wallet"):
        no_host(s)
    assert s.calls() == [] and s.journal.attempts(DEPLOY) == [(1, DEPLOY)]


# ---------------------------------------------------------------- who may, and with what


@pytest.mark.parametrize("command", [ssh, no_host, second_unit])
def test_a_standby_pool_is_not_onboarded_with_an_offline_owner(seat, command):  # noqa: F811
    s = seat
    (s.ceremony / "genesis-set.json").write_text("[]")
    (s.ceremony / elections.STANDBY_SET_FILE).write_text(
        json.dumps([{"validator_id": s.pool.split(":")[1]}])
    )
    sent = list(s.chain.sent)
    with pytest.raises(lib.OpsError, match="is a standby pool: only a seat may have one"):
        command(s)
    assert s.calls() == [] and s.journal_files() == {} and s.chain.sent == sent


@pytest.mark.parametrize("command", [ssh, no_host])
def test_an_owner_wallet_that_is_not_the_seats_is_never_funded(seat, command):  # noqa: F811
    s = seat
    identity = json.loads(s.identity.read_text())
    identity["address"] = "0:" + "d5" * 32
    s.identity.write_text(json.dumps(identity))
    sent = list(s.chain.sent)
    with pytest.raises(lib.OpsError, match=f"not {SEAT}'s owner"):
        command(s)
    assert s.journal_files() == {} and s.chain.sent == sent


def test_an_owner_wallet_of_an_earlier_epoch_is_never_funded(seat, monkeypatch):  # noqa: F811
    s = seat
    monkeypatch.setattr(
        elections, "previous_wallets", lambda args: [{f"pool-owner-{SEAT}": s.owner}]
    )
    with pytest.raises(lib.OpsError, match="earlier"):
        ssh(s)
    assert f"fund-owner-{SEAT}" not in s.states() and s.calls() == []


@pytest.mark.parametrize("command", ["onboard", "second-unit"])
def test_a_seat_whose_key_is_held_here_takes_no_owner_tool(boarding, command):  # noqa: F811
    b = boarding
    args = argparse.Namespace(**dict(vars(b["args"]), owner_tosctl="/usr/local/bin/tosctl"))
    run = elections.onboard if command == "onboard" else elections.second_unit
    with pytest.raises(lib.OpsError, match="take no option of the owner's tool"):
        run(args, b["ops"], 2, PROFILE)
    assert b["chain"].sent == [] and b["ops"].journal.all() == []
    assert b["host"].commands == []


def test_an_open_order_needs_the_tool_and_a_settled_onboarding_does_not(seat):  # noqa: F811
    s = seat
    tool, s.args.owner_tosctl = s.args.owner_tosctl, None
    with pytest.raises(lib.OpsError, match="needs the owner's tool: --owner-tosctl PATH"):
        ssh(s)
    assert PRINCIPAL not in s.states()
    s.args.owner_tosctl = tool
    s.finish(lambda: ssh(s))
    calls, files = s.calls(), s.journal_files()
    s.args.owner_tosctl = None
    ssh(s)
    assert s.calls() == calls and s.journal_files() == files


def test_the_commands_take_the_owner_tool_options_and_end_as_waiting(seat, monkeypatch, capsys):  # noqa: F811
    s = seat
    monkeypatch.setattr(elections, "operations_for", lambda args, global_id: s.ops)
    monkeypatch.setattr(elections.lib, "load_profile", lambda *a, **k: PROFILE)
    common = ["--ceremony", str(s.ceremony), "--tos-root", str(s.tos), "--fift", "fift"]
    common += ["--rpc", "http://a", "--confirm-rpc", "http://b", "--name", SEAT]
    tool = ["--owner-tosctl", str(s.executable), "--valid-for", "900"]
    onboard_argv = ["onboard", *common, "--host", "h", "--ssh-key", "k", *tool]
    assert elections.main(onboard_argv) == elections.WAITING_EXIT
    printed = capsys.readouterr()
    assert f"waiting for the owner: {PRINCIPAL} waits for the owner's signature" in printed.err
    assert f"The owner carries {s.generation(PRINCIPAL) / 'request'}" in printed.out
    assert f"request {s.view(PRINCIPAL).current.request_hash}" in printed.out
    argv = s.calls()[0]
    assert argv[argv.index("--valid-for") + 1] == "900"
    s.sign(PRINCIPAL)
    assert elections.main(onboard_argv) == 0
    election_one_is_final(s)
    assert elections.main(["second-unit", *common, *tool]) == elections.WAITING_EXIT
    s.sign(SECOND)
    assert elections.main(["second-unit", *common, *tool]) == 0
    assert s.sent() == [PRINCIPAL, SECOND]


# ---------------------------------------------------------------- a run that stops


@each_order
@pytest.mark.parametrize("point", towner.CRASH_POINTS)
def test_a_stopped_run_is_finished_by_the_same_command_with_one_message(seat, step, point):  # noqa: F811
    s = seat
    command, before, _, _ = ORDERS[step]
    before(s)
    if command is no_host:
        operator_is_ready(s)
    stopped = []
    if point in ("close", "closed"):
        # Points that only a request passes which is closed unused: its first
        # request expires before the owner signs it.
        until(s, command, step)
        s.fate(step, "expired")

    def stop(op_id, at):
        if op_id == step and at == point and not stopped:
            stopped.append(at)
            raise KeyboardInterrupt

    with pytest.MonkeyPatch.context() as m:
        m.setattr(elections.ops, "crash_point", stop)
        try:
            s.finish(lambda: command(s))
        except KeyboardInterrupt:
            pass
        assert stopped == [point]
        s.finish(lambda: command(s))
    assert s.states()[step] == "settled"
    sent = s.sent()
    assert sent.count(step) == 1 and len(sent) == len(set(sent))
    expected = [DEPLOY, PRINCIPAL] if command is no_host else [PRINCIPAL]
    assert sent == (expected if step != SECOND else [PRINCIPAL, SECOND])
