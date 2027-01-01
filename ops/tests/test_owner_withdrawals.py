"""Taking stake out of a pool, putting a withdrawn principal back and naming
another operator, for a seat whose owner signs on an offline machine: through the
owner's own tool, with every condition the same commands have for a seat whose
owner key is held here, which must not change."""

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path

import fakechain
import path_trace
import pytest
import tos_lib as lib
import tos_owner as towner
from offline_owner import ORDER_FEE, OWNER, SEAT, Seat
from test_elections import (  # noqa: F401 (the fixtures)
    boarded,
    boarding,
    change_args,
    change_pool_behaviour,
    elections,
    elector_idle,
    num,
    pinned_tos,
    withdraw_args,
)
from test_join import UNIT, give_back, set_ends, taken_back  # noqa: F401 (taken_back is a fixture)
from test_operator_onboarding import external  # noqa: F401 (a fixture)
from test_staged_funding import set_elector

NANO = 10**9
ops = elections.ops


# ---------------------------------------------------------------- a seat whose key is held here


def fift_stub(monkeypatch, commands: list) -> None:
    """The two bodies an owner key held here signs, built by the real functions with
    a stand-in for the Fift run that records its command line."""
    bodies = {
        "withdraw.fif": lambda argv: (
            "withdraw.boc",
            format(0x1000, "032b")
            + format(1, "064b")
            + fakechain.coins_bits(elections.parse_tos(argv[-1], "a")),
        ),
        "change-validator.fif": lambda argv: (
            "change-validator.boc",
            format(0x1001, "032b") + format(1, "064b") + elections.address_bits(argv[-1]),
        ),
    }

    def run(argv, cwd, **options):
        commands.append([str(part) for part in argv])
        name, bits = bodies[Path(argv[-2]).name](argv)
        (Path(cwd) / name).write_bytes(lib.serialize_boc(lib.cell_from_bits(bits)))
        return elections.subprocess.CompletedProcess(argv, 0, "", "")

    for name in ("withdraw_body", "change_validator_body"):
        real = getattr(elections, name)
        monkeypatch.setattr(
            elections, name, lambda args, what, work, real=real: real(args, what, work, run=run)
        )


def ordinary_trace(b, commands, capsys, first: int) -> dict:
    """What the commands run after the journal held `first` records left behind and
    showed: each journal line without its wall-clock stamp, each Fift command, each
    message sent, the two files of results and what was printed."""
    ceremony = b["ceremony"]
    journal = b["ops"].journal
    paths = sorted(journal.dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime_ns)
    lines = {
        path.stem: [
            {k: v for k, v in json.loads(line).items() if k != "utc"}
            for line in path.read_text().splitlines()
        ]
        for path in paths[first:]
    }
    printed = capsys.readouterr()
    roots = [(str(ceremony.parent), "ROOT"), (str(b["tos"]), "TOS")]

    def plain(text: str) -> str:
        for root, name in roots:
            text = text.replace(root, name)
        return text

    def file(name: str) -> str | None:
        path = ceremony / name
        return path.read_text() if path.is_file() else None

    return {
        "journal": lines,
        "fift": [[plain(part) for part in argv] for argv in commands],
        "sent": b["chain"].sent,
        "withdrawals": file("withdrawals.jsonl"),
        "changes": file("validator-changes.jsonl"),
        "stdout": plain(printed.out),
        "stderr": plain(printed.err),
    }


def digest(trace: dict) -> str:
    return hashlib.sha256(json.dumps(trace, sort_keys=True).encode()).hexdigest()


def with_rewards(b, pool: str, rewards: int = 20 * NANO) -> None:
    """An Elector that holds nothing for the pool and has no election open, and a
    pool with `rewards` above its principal."""
    set_elector(b)
    elector_idle(b["chain"])
    b["chain"].account(pool)["balance"] += rewards


# Taken on the tree before any of these commands reached the owner's tool for a
# seat with an offline owner.
ORDINARY_WITHDRAWALS_TRACE = "8abcd5803b1df3e7bf139b667ca6bbb27e2a6c8030f420feb534021272f86dbc"
ORDINARY_CHANGE_TRACE = "b85c97cfb66fac5c5fba6a4aa266ea035c85d45df34b24ce674258126bfd1d85"
ORDINARY_RETURN_TRACE = "9590b331876c408d3420b8d0fdbf851a6e64a22841c3adbe41ab959daa497870"


def test_an_ordinary_withdrawal_runs_and_records_what_it_always_did(
    boarding,  # noqa: F811
    monkeypatch,
    capsys,
):
    b, commands = boarding, []
    with_rewards(b, boarded(b))
    fift_stub(monkeypatch, commands)
    first = len(list(b["ops"].journal.dir.glob("*.jsonl")))
    sent = len(b["chain"].sent)
    capsys.readouterr()
    elections.withdraw(withdraw_args(b), b["ops"], 2)
    elections.withdraw(withdraw_args(b, new=False), b["ops"], 2)
    assert elections.withdraw(withdraw_args(b, id="withdraw-3", dry_run=True), b["ops"], 2) == {
        "dry_run": True
    }
    elections.withdraw(withdraw_args(b, id="withdraw-2", all=True, amount=None), b["ops"], 2)
    trace = ordinary_trace(b, commands, capsys, first)
    trace["sent"] = trace["sent"][sent:]
    assert list(trace["journal"]) == ["withdraw-1", "withdraw-2"]
    assert len(trace["sent"]) == 2 and len(trace["fift"]) == 4
    assert digest(trace) == ORDINARY_WITHDRAWALS_TRACE


def test_an_ordinary_change_of_operator_runs_and_records_what_it_always_did(
    boarding,  # noqa: F811
    monkeypatch,
    capsys,
):
    b, commands = boarding, []
    pool = boarded(b)
    b["chain"].behaviour[pool] = change_pool_behaviour(b["owner"])
    with_rewards(b, pool)
    fift_stub(monkeypatch, commands)
    operator = elections.pool_roles_both(b["ops"], pool)[1]
    first = len(list(b["ops"].journal.dir.glob("*.jsonl")))
    sent = len(b["chain"].sent)
    capsys.readouterr()
    assert elections.change_validator(change_args(b, dry_run=True), b["ops"], 2) == {
        "dry_run": True
    }
    elections.change_validator(change_args(b), b["ops"], 2)
    elections.change_validator(change_args(b, new=False), b["ops"], 2)
    elections.change_validator(change_args(b, id="p1-restore", to=operator), b["ops"], 2)
    trace = ordinary_trace(b, commands, capsys, first)
    trace["sent"] = trace["sent"][sent:]
    assert list(trace["journal"]) == ["p1-to-probe", "p1-restore"]
    # Since that tree a role change also keeps where the wallet's history stood at its
    # plan. Nothing else of the trace may differ.
    for lines in trace["journal"].values():
        heads = [line.pop("plan_head") for line in lines if "plan_head" in line]
        assert heads and all(heads)
    assert len(trace["sent"]) == 2 and len(trace["fift"]) == 4
    assert digest(trace) == ORDINARY_CHANGE_TRACE


def test_an_ordinary_return_of_principal_runs_and_records_what_it_always_did(
    taken_back,  # noqa: F811
    capsys,
):
    b = taken_back
    first = len(list(b["ops"].journal.dir.glob("*.jsonl")))
    sent = len(b["chain"].sent)
    capsys.readouterr()
    named = {"group": ["ext-02"]}
    assert give_back(b, dry_run=True, **named) == {"dry_run": True}
    give_back(b, **named)
    assert give_back(b, **named)["nanotos"] == 0
    trace = ordinary_trace(b, [], capsys, first)
    trace["sent"] = trace["sent"][sent:]
    assert list(trace["journal"]) == ["return-node-1-1"] and len(trace["sent"]) == 1
    assert digest(trace) == ORDINARY_RETURN_TRACE


# ---------------------------------------------------------------- a seat with an offline owner

PROBE = "-1:" + "9c" * 32
REWARDS = 20 * NANO
# The first principal of the profile, as onboarding sends it.
PRINCIPAL = lib.pool_amounts(lib.load_profile(), True)["principal"]
# What the stand-in for the owner's tool reports as arrived beyond what the pool
# paid: the 0.5 TOS a withdrawal carries, less the pool's fees.
CARRIED_BACK = 497_461_500
ALL = elections.WITHDRAW_ALL_NANOTOS


class PoolSeat(Seat):
    """The offline seat with what a withdrawal and a change of operator that the
    owner's tool reports as confirmed did on the fake chain."""

    # The messages the fixture sent to put the seat where the tests begin.
    before = 0

    def sent(self) -> list[str]:
        return super().sent()[self.before :]

    def runner(self, command, **options):
        if "submit" in command and "--no-broadcast" not in command:
            self.edit(self.cap)
        return super().runner(command, **options)

    def cap(self, state) -> None:
        """A pool pays at most what it holds above its storage reserve."""
        for request in state["requests"].values():
            body = request["order"].get("withdraw")
            if body and request["fate"] == "open" and "pool_paid" not in request:
                liquid = self.chain.account(self.pool)["balance"] - NANO
                request["pool_paid"] = max(min(body["amount_nanotos"], liquid), 0)

    def effect(self, request) -> None:
        (key, body), pool = next(iter(request["order"].items())), self.chain.account(self.pool)
        wallet = self.chain.account(OWNER)
        wallet["balance"] -= ORDER_FEE
        if request["fate"] != "confirmed":
            return
        if key == "withdraw":
            paid = request.get("pool_paid", body["amount_nanotos"])
            pool["balance"] -= paid
            wallet["balance"] += paid + CARRIED_BACK - towner.WITHDRAW_ATTACH_NANOTOS
        else:
            wallet["balance"] -= towner.CHANGE_ATTACH_NANOTOS
            pool["balance"] += towner.CHANGE_ATTACH_NANOTOS
            pool["data"] = lib.cell_from_bits(
                elections.address_bits(OWNER) + elections.address_bits(body["new_operator"])
            )

    def apply(self) -> None:
        state = self.state()
        fresh = state["sent"][self.applied :]
        assert len(fresh) <= 1
        request = state["requests"][fresh[0]] if fresh else {"order": {}}
        if not set(request["order"]) & {"withdraw", "change_operator"}:
            return super().apply()
        self.applied = len(state["sent"])
        if request["fate"] in ("confirmed", "failed"):
            state["wallet"]["nonce"] += 1
            self.effect(request)
            self.state_path.write_text(json.dumps(state))

    def land(self, step) -> None:
        """The message of the step's open request ran after all, while the tool could
        not say so: its fate becomes confirmed and the chain shows what it did."""
        digest = self.view(step).current.request_hash

        def confirm(state):
            state["requests"][digest]["fate"] = "confirmed"
            state["wallet"]["nonce"] += 1

        self.edit(confirm)
        self.effect(self.state()["requests"][digest])

    def pool_pays(self, step, nanotos) -> None:
        digest = self.view(step).current.request_hash
        self.edit(lambda state: state["requests"][digest].update(pool_paid=nanotos))

    def balance(self, address) -> int:
        return self.chain.account(address)["balance"]

    def roles(self) -> tuple:
        return elections.pool_roles_both(self.ops, self.pool)

    def file(self, name) -> list[dict]:
        path = self.ceremony / name
        return (
            [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []
        )

    def lines(self, step) -> list[dict]:
        return [
            {k: v for k, v in line.items() if k != "utc"}
            for line in self.journal.lines(self.newest(step))
        ]

    def open_election(self, election=7) -> None:
        self.chain.account(elections.ELECTOR)["getters"]["active_election_id"] = lambda: {
            "exit_code": 0,
            "stack": [num(election)],
        }


def no_reading(args, operations, plan):
    return (lambda line: None), (lambda: {})


@pytest.fixture
def seat(boarding, tmp_path, monkeypatch):  # noqa: F811
    """The team's own seat with an offline owner, its pool deployed and holding its
    principal and some rewards, no election open. The deployment and the principal
    went through the owner's tool by a path of this fixture's own: onboarding is
    not available to such a seat here."""
    monkeypatch.setenv("VAULT_URL", "file:///nowhere?master_key=never")
    s = PoolSeat(boarding, tmp_path, monkeypatch)
    s.chain.account(OWNER)["balance"] = UNIT + 100 * NANO
    with pytest.MonkeyPatch.context() as m:
        m.setattr(elections, "OFFLINE_OWNER_OPERATIONS", frozenset({"a fixture"}))
        m.setattr(
            elections, "OFFLINE_ORDER_READINGS", {"deploy-pool": no_reading, "deposit": no_reading}
        )
        for step, order, amount in (
            (f"deploy-pool-{SEAT}", "deploy-pool", 2 * NANO),
            (f"principal-{SEAT}", "deposit", PRINCIPAL),
        ):
            s.finish(
                lambda step=step, order=order, amount=amount: elections.offline_owner_order(
                    s.args,
                    s.ops,
                    SEAT,
                    "a fixture",
                    step,
                    order,
                    {"pool": SEAT, "amount_nanotos": amount},
                    s.pool,
                    lambda: None,
                    value=amount,
                )
            )
    set_elector({"chain": s.chain})
    elector_idle(s.chain)
    s.chain.account(s.pool)["balance"] += REWARDS
    # The fake chain's head does not move by itself.
    monkeypatch.setattr(s.ops, "wait_blocks", lambda count: s.chain.tick(count))
    s.edit(lambda state: state.update(calls=[]))
    s.before = len(s.state()["sent"])
    return s


def take(s, new=None, **extra):
    """withdraw, as its command calls it; --new on the first run of an id only."""
    fields = dict(id="w-1", amount="5", all=False, dry_run=False)
    fields.update(extra)
    if fields["all"]:
        fields["amount"] = None
    if new is None:
        new = s.journal.record(fields["id"]) is None
    args = argparse.Namespace(**dict(vars(s.args), new=new, **fields))
    return elections.withdraw(args, s.ops, 2)


def change(s, new=None, **extra):
    fields = dict(id="c-1", to=PROBE, dry_run=False)
    fields.update(extra)
    if new is None:
        new = s.journal.record(fields["id"]) is None
    args = argparse.Namespace(**dict(vars(s.args), new=new, **fields))
    return elections.change_validator(args, s.ops, 2)


def back(s, **extra):
    fields = dict(group=None, dry_run=False)
    fields.update(extra)
    return elections.return_principal(argparse.Namespace(**dict(vars(s.args), **fields)), s.ops, 2)


def waits(command) -> str:
    with pytest.raises(towner.OwnerWaiting) as caught:
        command()
    return str(caught.value)


def refused(s, command, message) -> str:
    """`command` is refused with `message`, and is not waiting; the tool was asked
    for nothing new to sign or send and the journal is as it was."""
    asked, files = s.actions(), s.journal_files()
    with pytest.raises(lib.OpsError, match=message) as caught:
        command()
    assert not isinstance(caught.value, towner.OwnerWaiting)
    assert [a for a in s.actions()[len(asked) :] if a != "look"] == []
    assert s.journal_files() == files
    return str(caught.value)


def emptied(s) -> None:
    """The seat's whole principal taken out: the pool keeps its storage reserve."""
    s.finish(lambda: take(s, id="w-all", all=True))
    assert s.balance(s.pool) == NANO


# ---------------------------------------------------------------- what is enabled


def test_these_three_operations_and_their_orders_are_available_and_nothing_else():
    assert elections.OFFLINE_OWNER_OPERATIONS >= {
        "withdraw",
        "return-principal",
        "change-validator",
    }
    readings = elections.OFFLINE_ORDER_READINGS
    assert readings["withdraw"] is elections.withdrawal_reading
    assert readings["change-operator"] is elections.operator_change_reading
    # A return is a deposit: it is read as every deposit into a seat's pool is.
    assert readings["deposit"] is elections.offline_pool_reading
    assert sorted(readings) == ["change-operator", "deploy-pool", "deposit", "transfer", "withdraw"]


# ---------------------------------------------------------------- a withdrawal


def test_a_withdrawal_of_an_amount_goes_through_the_owners_tool(seat, capsys):
    s = seat
    pool, owner = s.balance(s.pool), s.balance(OWNER)
    assert "w-1 waits for the owner's signature" in waits(lambda: take(s))
    directory = s.generation("w-1")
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
            "w-1",
            "--output",
            str(directory / "request"),
            "withdraw",
            "--pool",
            SEAT,
            "--amount-nanotos",
            str(5 * NANO),
        ]
    ]
    assert s.lines("w-1")[0] == {
        "state": "planned",
        "kind": "withdraw",
        "wallet": OWNER,
        "destination": s.pool,
        "name": SEAT,
        "signer": "tosctl",
        "owner_wallet": SEAT,
        "order": "withdraw",
        "order_args": {"pool": SEAT, "amount_nanotos": 5 * NANO},
        "intent": "amount",
    }
    # The request the tool wrote carries what the tool attaches by itself.
    request = json.loads((directory / "request" / "request.json").read_text())
    assert request["order"] == {
        "withdraw": {"pool": SEAT, "amount_nanotos": 5 * NANO, "attach_nanotos": NANO // 2}
    }
    s.sign("w-1")
    capsys.readouterr()
    result = take(s)
    request_hash = s.view("w-1").current.request_hash
    assert result == {
        "id": "w-1",
        "name": SEAT,
        "pool": s.pool,
        "owner": OWNER,
        "amount_tos": "5.000000000",
        "intent": "amount",
        "request_hash": request_hash,
        "message_hash": s.journal.record("w-1")["result"]["message_hash"],
        "requested_nanotos": 5 * NANO,
        "pool_paid_nanotos": 5 * NANO,
        "arrived_nanotos": 5 * NANO + CARRIED_BACK,
        "short_nanotos": 0,
    }
    assert json.loads(capsys.readouterr().out) == result
    assert s.file("withdrawals.jsonl") == [result]
    assert s.sent() == ["w-1"] and s.states()["w-1"] == "settled"
    assert s.balance(s.pool) == pool - 5 * NANO
    assert s.balance(OWNER) == owner + 5 * NANO + CARRIED_BACK - NANO // 2 - ORDER_FEE
    settled = s.lines("w-1")[-1]
    assert settled["state"] == "settled" and settled["result"]["result"] == "confirmed"
    assert settled["observed"] == {
        "pool_nanotos": s.balance(s.pool),
        "owner_nanotos": s.balance(OWNER),
        "roles": [OWNER, s.operator],
    }
    # The same id again reports its outcome, asks the tool nothing and records nothing.
    calls, files = s.calls(), s.journal_files()
    assert take(s) == result
    assert s.calls() == calls and s.journal_files() == files
    assert s.file("withdrawals.jsonl") == [result]


def traced(s, monkeypatch, *checks) -> list[str]:
    """What a command asks, in order: each named check of this side as it is
    entered, and each thing the owner's tool is asked for."""
    order: list[str] = []
    for name in checks:
        real = getattr(elections, name)
        monkeypatch.setattr(
            elections,
            name,
            lambda *a, real=real, name=name, **kw: order.append(name) or real(*a, **kw),
        )
    run = s.runner

    def runner(command, **options):
        if "prepare" in command:
            order.append("prepare")
        else:
            order.append("look" if "--no-broadcast" in command else "send")
        return run(command, **options)

    monkeypatch.setattr(s, "runner", runner)
    return order


def test_a_withdrawal_looks_first_then_checks_then_prepares_or_sends(seat, monkeypatch):
    s = seat
    order = traced(s, monkeypatch, "withdrawal_preflight", "keeps_its_principal")
    waits(lambda: take(s))
    assert order == ["withdrawal_preflight", "keeps_its_principal", "prepare"]
    del order[:]
    # Without the signed order a run looks and hands the request over again.
    waits(lambda: take(s))
    assert order == ["look"]
    s.sign("w-1")
    del order[:]
    take(s)
    # The look of the command's entry, then the run's own, and only then the checks.
    assert order == ["look", "look", "withdrawal_preflight", "keeps_its_principal", "send"]


class Crash(BaseException):
    """A run that stops where it stands."""


def crash_at(monkeypatch, op_id, point, hit=None) -> None:
    def stop(i, p):
        if hit is not None:
            hit.append((i, p))
        if (i, p) == (op_id, point):
            raise Crash()

    monkeypatch.setattr(ops, "crash_point", stop)


def test_a_withdrawal_that_ran_is_recorded_whatever_the_checks_say_now(seat, monkeypatch):
    s = seat
    waits(lambda: take(s))
    s.sign("w-1")
    crash_at(monkeypatch, "w-1", "sent")
    with pytest.raises(Crash):
        take(s)
    monkeypatch.setattr(ops, "crash_point", lambda i, p: None)
    assert s.states()["w-1"] == "broadcast" and s.sent() == ["w-1"]
    # An election opened meanwhile: no withdrawal would be sent now.
    s.open_election()
    order = traced(s, monkeypatch, "withdrawal_preflight", "keeps_its_principal")
    result = take(s)
    assert order == ["look"]
    assert result["pool_paid_nanotos"] == 5 * NANO and s.states()["w-1"] == "settled"
    assert s.sent() == ["w-1"] and len(s.file("withdrawals.jsonl")) == 1


def test_nothing_is_prepared_while_another_request_of_the_owner_is_open(seat):
    s = seat
    emptied(s)
    waits(lambda: change(s))
    unfinished = f"operation c-1 of {OWNER} is unfinished \\(prepared\\); finish it first"
    refused(s, lambda: take(s, id="w-2", all=True), unfinished + ".*nothing was prepared for w-2")
    refused(s, lambda: back(s), unfinished + f".*nothing was prepared for return-{SEAT}-1")
    refused(
        s,
        lambda: change(s, id="c-2", to="-1:" + "9d" * 32),
        unfinished + ".*nothing was prepared for c-2",
    )
    assert s.sent() == ["w-all"]


def test_a_signed_withdrawal_the_checks_no_longer_allow_is_left_to_expire(seat):
    s = seat
    waits(lambda: take(s))
    s.sign("w-1")
    s.open_election()
    text = refused(s, lambda: take(s), "^election 7 is open")
    current = s.view("w-1").current
    assert "Nothing was sent: the signed request of w-1 (generation 1, request " in text
    assert f"left to expire (deadline {current.line['deadline']})" in text
    assert s.sent() == [] and s.states()["w-1"] == "prepared"
    # Only after the tool has proven it expired is another request prepared, under
    # the same name, and only while the checks pass.
    s.fate("w-1", "expired")
    assert "expired unused" in waits(lambda: take(s))
    assert refused(s, lambda: take(s), "^election 7 is open").endswith("withdraw between elections")
    elector_idle(s.chain)
    waits(lambda: take(s))
    assert s.generation("w-1").name == "g2" and s.sent() == []
    s.sign("w-1")
    assert take(s)["pool_paid_nanotos"] == 5 * NANO
    assert s.sent() == ["w-1"]


# -- every condition of a withdrawal signed here holds for one signed by the owner


def other_owner(s):
    s.chain.account(s.pool)["data"] = lib.cell_from_bits(
        elections.address_bits("-1:" + "ee" * 32) + elections.address_bits(s.operator)
    )


def other_code(s):
    s.chain.account(s.pool)["code"] = lib.cell_from_bits("1")


def poor_owner(s):
    s.chain.account(OWNER)["balance"] = NANO


def pool_without_the_amount(s):
    s.chain.account(s.pool)["balance"] = 4 * NANO


def pool_without_rewards(s):
    # Its principal, its storage reserve and less than the 5 TOS asked for.
    s.chain.account(s.pool)["balance"] = UNIT + 2 * NANO + 4 * NANO


CONDITIONS = {
    "an election is open": (lambda s: s.open_election(), "election 7 is open"),
    "the pool has another owner": (other_owner, "'s owner is -1:eeee"),
    "the pool runs other code": (other_code, "not the pinned single-nominator code"),
    "the owner cannot pay": (poor_owner, "the owner wallet cannot pay for the withdrawal"),
    "the pool holds less": (pool_without_the_amount, "3.000000000 withdrawable"),
    "the amount is principal": (pool_without_rewards, "are rewards. To take the principal out"),
}


@pytest.mark.parametrize("condition", sorted(CONDITIONS))
def test_a_withdrawal_is_not_prepared_against_a_condition_of_the_command(seat, condition):
    s = seat
    spoil, message = CONDITIONS[condition]
    spoil(s)
    refused(s, lambda: take(s), message)
    assert s.calls() == [] and s.journal.record("w-1") is None


@pytest.mark.parametrize("condition", sorted(CONDITIONS))
def test_a_signed_withdrawal_is_not_sent_against_a_condition_of_the_command(seat, condition):
    s = seat
    spoil, message = CONDITIONS[condition]
    waits(lambda: take(s))
    s.sign("w-1")
    spoil(s)
    assert "Nothing was sent: the signed request of w-1" in refused(s, lambda: take(s), message)
    assert s.sent() == [] and s.file("withdrawals.jsonl") == []


def test_all_takes_the_principal_that_an_amount_may_not(seat):
    s = seat
    pool_without_rewards(s)
    refused(s, lambda: take(s), "To take the principal out, use --all")
    s.finish(lambda: take(s, id="w-2", all=True))
    assert s.balance(s.pool) == NANO


def test_a_withdrawal_needs_the_seats_settled_principal(seat):
    s = seat
    s.journal.append(f"principal-{SEAT}", {"state": "failed"})
    refused(s, lambda: take(s), f"the principal of {SEAT} is not settled; nothing to withdraw yet")
    assert s.calls() == []


@pytest.mark.parametrize(
    "extra,message",
    [
        ({"new": False, "id": "w-9"}, "no operation w-9; create a withdrawal with --new"),
        ({"id": "Bad Id"}, "not an operation id"),
        ({"id": "w" * 65}, "is not a name the owner's tool takes"),
        ({"amount": "0"}, "--amount must be positive"),
        ({"amount": "-1"}, "--amount must be a positive number of TOS"),
        ({"amount": "1.0000000001"}, "--amount must be a positive number of TOS"),
    ],
)
def test_a_withdrawal_refuses_bad_requests(seat, extra, message):
    refused(seat, lambda: take(seat, **extra), message)
    assert seat.calls() == [] and seat.journal_files().keys() == {
        f"deploy-pool-{SEAT}.jsonl",
        f"principal-{SEAT}.jsonl",
    }


def test_new_never_continues_a_withdrawal_and_says_how_to_go_on(seat):
    s = seat
    waits(lambda: take(s))
    refused(
        s,
        lambda: take(s, new=True),
        "operation w-1 exists; --new needs a new id. To go on with w-1, run this command again "
        "without --new",
    )


def test_a_withdrawal_never_changes_under_its_name(seat):
    s = seat
    waits(lambda: take(s))
    refused(s, lambda: take(s, amount="6"), "operation w-1 exists with another plan.*'order_args'")
    refused(s, lambda: take(s, all=True), "operation w-1 exists with another plan")
    s.sign("w-1")
    take(s)
    # Not when it is settled either.
    refused(s, lambda: take(s, amount="6"), "operation w-1 exists with another plan")
    assert s.sent() == ["w-1"]


def test_a_dry_run_of_a_withdrawal_checks_and_asks_the_tool_nothing(seat, capsys):
    s = seat
    files = s.journal_files()
    capsys.readouterr()
    assert take(s, dry_run=True) == {"dry_run": True}
    assert capsys.readouterr().out == (
        f"dry run: withdrawal w-1 of 5.000000000 TOS from {s.pool}; nothing prepared or sent\n"
    )
    assert s.calls() == [] and s.journal_files() == files
    s.open_election()
    refused(s, lambda: take(s, dry_run=True), "election 7 is open")
    # Not even a look at an open request.
    elector_idle(s.chain)
    waits(lambda: take(s))
    calls = s.calls()
    assert take(s, dry_run=True) == {"dry_run": True}
    assert s.calls() == calls


# -- the result


def plan_of(s, amount=5 * NANO, intent="amount") -> dict:
    return {
        "kind": "withdraw",
        "wallet": OWNER,
        "destination": s.pool,
        "name": SEAT,
        "signer": "tosctl",
        "owner_wallet": SEAT,
        "order": "withdraw",
        "order_args": {"pool": SEAT, "amount_nanotos": amount},
        "intent": intent,
    }


def result_line(requested=5 * NANO, paid=5 * NANO, arrived=None, **changes) -> dict:
    line = {
        "result": "confirmed",
        "requested_nanotos": str(requested),
        "pool_paid_nanotos": str(paid),
        "arrived_nanotos": str(paid + CARRIED_BACK if arrived is None else arrived),
    }
    line.update(changes)
    return {k: v for k, v in line.items() if v is not None}


def test_the_recorded_results_of_the_owners_tool_read_as_what_they_were(seat):
    s = seat
    results = Path(__file__).parent / "data" / "owner-orders" / "results"

    def recorded(name):
        return json.loads((results / name).read_text())

    plain = recorded("confirmed-withdraw.json")
    assert elections.withdrawal_amounts(plain, plan_of(s, 30 * NANO)) == {
        "requested_nanotos": 30 * NANO,
        "pool_paid_nanotos": 30 * NANO,
        "arrived_nanotos": 30_497_461_500,
        "short_nanotos": 0,
    }
    everything = recorded("confirmed-withdraw-all.json")
    assert elections.withdrawal_amounts(everything, plan_of(s, ALL, "all")) == {
        "requested_nanotos": None,
        "pool_paid_nanotos": 39_999_672_917,
        "arrived_nanotos": 40_497_134_417,
        "short_nanotos": 0,
    }
    partial = recorded("confirmed-withdraw-partial.json")
    assert elections.withdrawal_amounts(partial, plan_of(s, 500 * NANO)) == {
        "requested_nanotos": 500 * NANO,
        "pool_paid_nanotos": 118_999_345_820,
        "arrived_nanotos": 119_496_807_320,
        "short_nanotos": 500 * NANO - 118_999_345_820,
    }
    # What the tool attaches by itself is what the requests it wrote carry.
    requests = results.parent / "requests"
    withdraw = json.loads((requests / "withdraw.json").read_text())["order"]["withdraw"]
    changed = json.loads((requests / "change.json").read_text())["order"]["change_operator"]
    assert withdraw["attach_nanotos"] == towner.WITHDRAW_ATTACH_NANOTOS == NANO // 2
    assert changed["attach_nanotos"] == towner.CHANGE_ATTACH_NANOTOS == NANO // 5


@pytest.mark.parametrize(
    "line,plan,message",
    [
        (dict(pool_paid_nanotos=None), {}, "gives no amount pool_paid_nanotos as a decimal"),
        (dict(arrived_nanotos=None), {}, "gives no amount arrived_nanotos as a decimal string"),
        (dict(requested_nanotos=None), {}, "gives no amount requested_nanotos as a decimal"),
        (dict(pool_paid_nanotos=5 * NANO), {}, "gives no amount pool_paid_nanotos"),
        (dict(arrived_nanotos="5e9"), {}, "gives no amount arrived_nanotos"),
        (dict(pool_paid_nanotos="-1"), {}, "gives no amount pool_paid_nanotos"),
        (dict(pool_paid_nanotos="05"), {}, "gives no amount pool_paid_nanotos"),
        (dict(requested=6 * NANO), {}, "a withdrawal of 6000000000 nanotos, not the planned 5"),
        (dict(paid=5 * NANO + 1), {}, "the pool paid 5000000001 nanotos, more than the 5000000000"),
        (
            dict(arrived=5 * NANO + NANO // 2 + 1),
            {},
            "5500000001 nanotos arrived, more than the 5000000000 the pool paid and the 500000000",
        ),
        ({}, dict(intent="all"), "planned as 'all' for 5000000000 nanotos is none of this"),
        ({}, dict(intent=None), "planned as None for 5000000000 nanotos is none of this command"),
        (dict(requested=ALL), dict(amount=ALL), "planned as 'amount' for 1000000000000000000"),
    ],
)
def test_a_confirmation_whose_amounts_do_not_fit_the_plan_never_settles(seat, line, plan, message):
    s = seat
    line, plan = result_line(**line), plan_of(s, **plan)
    with pytest.raises(lib.OpsError, match=message):
        elections.withdrawal_amounts(line, plan)
    settles, _ = elections.withdrawal_reading(s.args, s.ops, plan)
    assert message in settles(line).replace("'", "'")
    assert settles(line).startswith("the confirmed withdrawal is not taken as done: ")


def test_a_confirmation_that_fits_the_plan_and_the_chain_settles(seat):
    s = seat
    settles, observe = elections.withdrawal_reading(s.args, s.ops, plan_of(s))
    assert settles(result_line()) is None
    # What arrives may be less than the pool paid: fees, not a shortfall.
    assert settles(result_line(arrived=5 * NANO - 1)) is None
    assert settles(result_line(paid=0, arrived=0)) is None
    assert observe() == {
        "pool_nanotos": s.balance(s.pool),
        "owner_nanotos": s.balance(OWNER),
        "roles": [OWNER, s.operator],
    }


@pytest.mark.parametrize("change", [other_owner, other_code])
def test_a_confirmation_is_read_against_the_pool_on_the_chain(seat, change):
    s = seat
    settles, _ = elections.withdrawal_reading(s.args, s.ops, plan_of(s))
    change(s)
    assert settles(result_line()).startswith("the confirmed withdrawal is not taken as done: -1:")


def test_a_pool_that_cannot_be_read_does_not_settle_and_is_recorded_as_unread(seat, monkeypatch):
    s = seat
    settles, observe = elections.withdrawal_reading(s.args, s.ops, plan_of(s))

    def unreachable(*args, **kwargs):
        raise ops.Unknown("the validators disagree or one lags")

    monkeypatch.setattr(elections, "owner_role_check", unreachable)
    monkeypatch.setattr(s.ops, "balance", unreachable)
    assert settles(result_line()) == (
        "the confirmed withdrawal is not taken as done: the validators disagree or one lags"
    )
    assert observe() == {"unread": "the validators disagree or one lags"}


def after_the_send(s, monkeypatch, change) -> None:
    """`change` happens on the chain right after the tool sent a message."""
    run = s.runner

    def runner(command, **options):
        done = run(command, **options)
        if "submit" in command and "--no-broadcast" not in command:
            change(s)
        return done

    monkeypatch.setattr(s, "runner", runner)


def test_a_confirmed_withdrawal_stays_open_until_this_side_reads_the_pool_as_its_own(
    seat, monkeypatch
):
    s = seat
    data = s.chain.account(s.pool)["data"]
    waits(lambda: take(s))
    s.sign("w-1")
    after_the_send(s, monkeypatch, other_owner)
    with pytest.raises(lib.OpsError, match="stays as it is: the confirmed withdrawal is not"):
        take(s)
    assert s.states()["w-1"] == "broadcast" and s.file("withdrawals.jsonl") == []
    with pytest.raises(lib.OpsError, match="stays as it is: the confirmed withdrawal is not"):
        take(s)
    assert s.states()["w-1"] == "broadcast" and s.sent() == ["w-1"]
    s.chain.account(s.pool)["data"] = data
    assert take(s)["pool_paid_nanotos"] == 5 * NANO
    assert s.sent() == ["w-1"] and len(s.file("withdrawals.jsonl")) == 1


def test_all_asks_for_more_than_any_pool_holds_and_settles_with_what_the_pool_paid(seat, capsys):
    s = seat
    pool, owner = s.balance(s.pool), s.balance(OWNER)
    waits(lambda: take(s, all=True))
    # The owner reads "all" in words; the amount that stands for it is not printed.
    handed = capsys.readouterr().out
    assert "    requested amount  all the pool can pay (the screen shows one billion TOS" in handed
    assert "1000000000000000000" not in handed and "1000000000." not in handed
    assert f"             paid to  {OWNER} (this wallet)\n" in handed
    argv = s.calls()[-1]
    assert argv[argv.index("withdraw") :] == [
        "withdraw",
        "--pool",
        SEAT,
        "--amount-nanotos",
        "1000000000000000000",
    ]
    first = s.lines("w-1")[0]
    assert first["intent"] == "all" and first["order_args"]["amount_nanotos"] == 10**18
    s.sign("w-1")
    capsys.readouterr()
    result = take(s, all=True)
    paid = pool - NANO
    assert (result["amount_tos"], result["intent"]) == ("1000000000.000000000", "all")
    assert result["requested_nanotos"] is None and result["short_nanotos"] == 0
    assert result["pool_paid_nanotos"] == paid and result["arrived_nanotos"] == paid + CARRIED_BACK
    assert s.file("withdrawals.jsonl") == [result]
    assert s.journal.record("w-1")["result"]["requested_nanotos"] == "1000000000000000000"
    assert s.balance(s.pool) == NANO
    assert s.balance(OWNER) == owner + paid + CARRIED_BACK - NANO // 2 - ORDER_FEE
    assert capsys.readouterr().err == ""


def test_all_is_done_with_whatever_the_pool_paid(seat):
    s = seat
    waits(lambda: take(s, all=True))
    s.sign("w-1")
    # Most of the pool's funds are staked: it has 3 TOS above its reserve.
    s.pool_pays("w-1", 3 * NANO)
    result = take(s, all=True)
    assert result["pool_paid_nanotos"] == 3 * NANO and result["short_nanotos"] == 0
    assert result["requested_nanotos"] is None
    assert s.file("withdrawals.jsonl") == [result]


SHORT = (
    "^withdrawal w-1: the pool paid 3000000000 nanotos, 2000000000 less than the 5000000000 "
    "asked for .*The request ran: it is settled with what the pool paid and is not sent again. "
    "To take the rest, start another withdrawal under a new --id$"
)


def test_a_pool_that_paid_less_than_the_amount_is_not_recorded_as_having_paid_it(seat, capsys):
    s = seat
    pool = s.balance(s.pool)
    waits(lambda: take(s))
    s.sign("w-1")
    # A stake left the pool between the check and the pool's own transaction.
    s.pool_pays("w-1", 3 * NANO)
    capsys.readouterr()
    with pytest.raises(lib.OpsError, match=SHORT):
        take(s)
    shown = json.loads(capsys.readouterr().out)
    assert (shown["requested_nanotos"], shown["pool_paid_nanotos"]) == (5 * NANO, 3 * NANO)
    assert (
        shown["short_nanotos"] == 2 * NANO and shown["arrived_nanotos"] == 3 * NANO + CARRIED_BACK
    )
    assert s.file("withdrawals.jsonl") == [shown]
    assert s.balance(s.pool) == pool - 3 * NANO
    # The wallet used the request: settled with what was paid, never failed, never
    # sent again, never retried.
    assert s.states()["w-1"] == "settled" and s.sent() == ["w-1"]
    calls, files = s.calls(), s.journal_files()
    for _ in range(2):
        with pytest.raises(lib.OpsError, match=SHORT):
            take(s)
    assert s.calls() == calls and s.journal_files() == files
    assert s.file("withdrawals.jsonl") == [shown]
    with pytest.raises(lib.OpsError, match="the newest attempt w-1 is settled; only a failed"):
        retry(s, "w-1")
    # The rest is another withdrawal, under its own name.
    s.finish(lambda: take(s, id="w-2", amount="2"))
    assert [line["pool_paid_nanotos"] for line in s.file("withdrawals.jsonl")] == [
        3 * NANO,
        2 * NANO,
    ]


def test_what_arrives_short_of_what_the_pool_paid_is_not_a_short_payment(seat):
    s = seat
    waits(lambda: take(s))
    digest = s.view("w-1").current.request_hash
    s.edit(lambda state: state["requests"][digest].update(line={"arrived_nanotos": str(4 * NANO)}))
    s.sign("w-1")
    result = take(s)
    assert (result["pool_paid_nanotos"], result["arrived_nanotos"]) == (5 * NANO, 4 * NANO)
    assert result["short_nanotos"] == 0


def test_a_withdrawal_the_owner_closed_as_executed_is_reported_without_amounts(seat):
    s = seat
    waits(lambda: take(s))
    current = s.view("w-1").current
    unknown = {"result": "unknown", "authority_changed": True, "message_hash": None}
    s.journal.append(
        "w-1",
        {
            "state": "settled",
            "by": "owner-close",
            "generation": current.number,
            "request_hash": current.request_hash,
            "manual": {"verdict": "executed"},
            "result": unknown,
            "result_line": json.dumps(unknown),
        },
    )
    calls = s.calls()
    result = take(s)
    assert result["closed_by"] == "owner-close" and s.calls() == calls
    assert {result[k] for k in result if k.endswith("_nanotos")} == {None}
    assert s.file("withdrawals.jsonl") == [result]


# -- a failed order


def retry(s, step, reason="the pool refused it"):
    args = argparse.Namespace(**dict(vars(s.args), command="retry", step=step, reason=reason))
    return elections.manual(args, s.ops)


def fails(s, command, step) -> None:
    """The step's order runs and the tool reports it failed."""
    s.edit(lambda state: state.update(on_send="failed"))
    waits(command)
    s.sign(step)
    with pytest.raises(lib.OpsError, match=f"operation {step} failed"):
        command()
    s.edit(lambda state: state.update(on_send="confirmed"))
    assert s.states()[step] == "failed"


def test_a_failed_withdrawal_is_tried_again_only_by_a_person_under_a_new_name(seat, capsys):
    s = seat
    fails(s, lambda: take(s), "w-1")
    calls, files = s.calls(), s.journal_files()
    for _ in range(2):
        with pytest.raises(lib.OpsError, match="A person may start another attempt"):
            take(s)
    assert s.calls() == calls and s.journal_files() == files
    assert s.file("withdrawals.jsonl") == [] and s.sent() == ["w-1"]
    retry(s, "w-1")
    assert s.lines("w-1.attempt-2") == [
        dict(plan_of(s), state="planned", predecessor="w-1", reason="the pool refused it")
    ]
    assert "w-1.attempt-2 waits for the owner's signature" in waits(lambda: take(s))
    assert s.generation("w-1") == s.ceremony / "owner-requests" / "w-1.attempt-2" / "g1"
    # The new attempt has the plan of the failed one and no other.
    refused(s, lambda: take(s, amount="6"), "operation w-1.attempt-2 exists with another plan")
    s.sign("w-1")
    result = take(s)
    assert result["id"] == "w-1.attempt-2" and result["pool_paid_nanotos"] == 5 * NANO
    assert s.sent() == ["w-1", "w-1.attempt-2"]
    assert [line["id"] for line in s.file("withdrawals.jsonl")] == ["w-1.attempt-2"]


# ---------------------------------------------------------------- a change of operator


def pools_file(s) -> bytes:
    return (s.ceremony / "pools.json").read_bytes()


def test_a_change_of_operator_goes_through_the_owners_tool(seat, capsys):
    s = seat
    pools = pools_file(s)
    assert "c-1 waits for the owner's signature" in waits(lambda: change(s))
    directory = s.generation("c-1")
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
            "c-1",
            "--output",
            str(directory / "request"),
            "change-operator",
            "--pool",
            SEAT,
            "--new-operator",
            PROBE,
        ]
    ]
    assert s.lines("c-1")[0] == {
        "state": "planned",
        "kind": "change-validator",
        "wallet": OWNER,
        "destination": s.pool,
        "name": SEAT,
        "signer": "tosctl",
        "owner_wallet": SEAT,
        "order": "change-operator",
        "order_args": {"pool": SEAT, "new_operator": PROBE},
        "intent": f"replaces {s.operator}",
    }
    request = json.loads((directory / "request" / "request.json").read_text())
    assert request["order"] == {
        "change_operator": {"pool": SEAT, "new_operator": PROBE, "attach_nanotos": NANO // 5}
    }
    # Nothing of the seat's records changes while the owner has not signed.
    assert s.file("validator-changes.jsonl") == [] and s.roles() == (OWNER, s.operator)
    s.sign("c-1")
    capsys.readouterr()
    result = change(s)
    assert result == {
        "id": "c-1",
        "name": SEAT,
        "pool": s.pool,
        "owner": OWNER,
        "previous": s.operator,
        "validator": PROBE,
        "request_hash": s.view("c-1").current.request_hash,
        "message_hash": s.journal.record("c-1")["result"]["message_hash"],
    }
    assert json.loads(capsys.readouterr().out) == result
    assert s.roles() == (OWNER, PROBE) and s.sent() == ["c-1"]
    assert s.file("validator-changes.jsonl") == [result]
    assert lib.change_wallets(s.ceremony, SEAT, s.pool) == [s.operator, PROBE]
    assert s.lines("c-1")[-1]["observed"]["roles"] == [OWNER, PROBE]
    # The operator the pool's address derives from is never rewritten.
    assert pools_file(s) == pools
    # The same id again reports the change and asks the tool nothing.
    calls, files = s.calls(), s.journal_files()
    assert change(s) == result
    assert s.calls() == calls and s.journal_files() == files
    assert s.file("validator-changes.jsonl") == [result]
    # Restoring the operator is the same command, under its own name.
    restored = s.finish(lambda: change(s, id="c-2", to=s.operator))
    assert (restored["previous"], restored["validator"]) == (PROBE, s.operator)
    assert s.roles() == (OWNER, s.operator)
    assert [line["id"] for line in s.file("validator-changes.jsonl")] == ["c-1", "c-2"]


def test_a_change_looks_first_then_checks_then_prepares_or_sends(seat, monkeypatch):
    s = seat
    order = traced(s, monkeypatch, "owner_role_check")
    waits(lambda: change(s))
    assert order == ["owner_role_check", "prepare"]
    s.sign("c-1")
    del order[:]
    change(s)
    # The last one is the reading of the confirmed result.
    assert order == ["look", "look", "owner_role_check", "send", "owner_role_check"]


def already_changed(s):
    s.chain.account(s.pool)["data"] = lib.cell_from_bits(
        elections.address_bits(OWNER) + elections.address_bits(PROBE)
    )


def owner_without_the_attachment(s):
    s.chain.account(OWNER)["balance"] = NANO // 5 + NANO // 10 - 1


CHANGE_CONDITIONS = {
    "an election is open": (lambda s: s.open_election(), "election 7 is open"),
    "the pool has another owner": (other_owner, "'s owner is -1:eeee"),
    "the pool runs other code": (other_code, "not the pinned single-nominator code"),
    "the wallet holds the role": (already_changed, f"{PROBE} already holds {SEAT}'s validator"),
    "the owner cannot pay": (owner_without_the_attachment, "cannot pay for the change message"),
}


@pytest.mark.parametrize("condition", sorted(CHANGE_CONDITIONS))
def test_a_change_is_not_prepared_against_a_condition_of_the_command(seat, condition):
    s = seat
    spoil, message = CHANGE_CONDITIONS[condition]
    spoil(s)
    refused(s, lambda: change(s), message)
    assert s.calls() == [] and s.journal.record("c-1") is None


@pytest.mark.parametrize("condition", sorted(CHANGE_CONDITIONS))
def test_a_signed_change_is_not_sent_against_a_condition_of_the_command(seat, condition):
    s = seat
    spoil, message = CHANGE_CONDITIONS[condition]
    waits(lambda: change(s))
    s.sign("c-1")
    spoil(s)
    assert "Nothing was sent: the signed request of c-1" in refused(s, lambda: change(s), message)
    assert s.sent() == [] and s.file("validator-changes.jsonl") == []


def test_the_owner_pays_what_the_tool_attaches_to_a_change(seat):
    s = seat
    s.chain.account(OWNER)["balance"] = NANO // 5 + NANO // 10
    waits(lambda: change(s))


@pytest.mark.parametrize(
    "extra,message",
    [
        ({"to": "0:" + "9c" * 32}, "not a masterchain wallet"),
        ({"to": "not an address"}, "address"),
        ({"new": False, "id": "c-9"}, "no operation c-9; create a change with --new"),
        ({"id": "Bad Id"}, "not an operation id"),
        ({"id": "c" * 65}, "is not a name the owner's tool takes"),
    ],
)
def test_a_change_refuses_bad_requests(seat, extra, message):
    refused(seat, lambda: change(seat, **extra), message)
    assert seat.calls() == []


def test_a_name_the_tool_does_not_take_is_refused_before_anything_is_looked_at(seat, monkeypatch):
    s = seat

    def never(*args, **kwargs):
        raise AssertionError("an operation was looked at under a name the tool does not take")

    monkeypatch.setattr(elections, "offline_look", never)
    long = "c" * 65
    for command in (lambda: take(s, id=long), lambda: change(s, id=long)):
        refused(s, command, "is not a name the owner's tool takes")
    assert s.calls() == []


def test_a_change_refuses_the_pool_and_the_wallet_that_holds_the_role(seat):
    s = seat
    refused(s, lambda: change(s, to=s.pool), "is the pool or its owner, not a validator wallet")
    refused(s, lambda: change(s, to=s.operator), "already holds")
    assert s.calls() == []


def test_a_change_keeps_its_target_under_its_name(seat):
    s = seat
    waits(lambda: change(s))
    other = "-1:" + "9d" * 32
    refused(s, lambda: change(s, to=other), f"operation c-1 names {PROBE}, not {other}")
    refused(s, lambda: change(s, new=True), "operation c-1 exists; --new needs a new id")
    s.sign("c-1")
    change(s)
    refused(s, lambda: change(s, to=other), f"operation c-1 names {PROBE}, not {other}")
    assert s.sent() == ["c-1"]


def test_a_dry_run_of_a_change_checks_and_asks_the_tool_nothing(seat, capsys):
    s = seat
    files = s.journal_files()
    capsys.readouterr()
    assert change(s, dry_run=True) == {"dry_run": True}
    assert capsys.readouterr().out == (
        f"dry run: c-1: {s.pool}'s validator role to {PROBE}; nothing prepared or sent\n"
    )
    assert s.calls() == [] and s.journal_files() == files
    s.open_election()
    refused(s, lambda: change(s, dry_run=True), "election 7 is open")


def test_a_change_that_ran_is_recorded_though_the_wallet_holds_the_role_now(seat, monkeypatch):
    s = seat
    waits(lambda: change(s))
    s.sign("c-1")
    crash_at(monkeypatch, "c-1", "sent")
    with pytest.raises(Crash):
        change(s)
    monkeypatch.setattr(ops, "crash_point", lambda i, p: None)
    assert s.roles() == (OWNER, PROBE) and s.file("validator-changes.jsonl") == []
    # The command's own check would refuse now: the wallet holds the role already.
    result = change(s)
    assert result["validator"] == PROBE and s.sent() == ["c-1"]
    assert s.file("validator-changes.jsonl") == [result]


def test_a_confirmed_change_the_pool_does_not_show_changes_no_record(seat, monkeypatch):
    s = seat
    other = "-1:" + "9d" * 32
    waits(lambda: change(s))
    s.sign("c-1")

    def changed_again(s):
        s.chain.account(s.pool)["data"] = lib.cell_from_bits(
            elections.address_bits(OWNER) + elections.address_bits(other)
        )

    after_the_send(s, monkeypatch, changed_again)
    for _ in range(2):
        with pytest.raises(lib.OpsError, match="stays as it is: the confirmed change of") as e:
            change(s)
        assert f"get_roles does not show ({OWNER}, {PROBE}) on both validators" in str(e.value)
        assert s.states()["c-1"] == "broadcast" and s.sent() == ["c-1"]
        assert s.file("validator-changes.jsonl") == []
    already_changed(s)
    result = change(s)
    assert s.file("validator-changes.jsonl") == [result] and s.sent() == ["c-1"]


def test_one_validator_that_does_not_show_the_change_keeps_it_open(seat, monkeypatch):
    s = seat
    settles, _ = elections.operator_change_reading(
        s.args, s.ops, dict(plan_of(s), order_args={"pool": SEAT, "new_operator": PROBE})
    )
    assert "get_roles does not show" in settles({})
    already_changed(s)
    assert settles({}) is None
    real = elections.Chain.pool_roles
    seen = []

    def lagging(self, pool):
        seen.append(self.url)
        return (OWNER, s.operator) if len(seen) % 2 == 0 else real(self, pool)

    monkeypatch.setattr(elections.Chain, "pool_roles", lagging)
    assert "get_roles does not show" in settles({})
    other_code(s)
    assert "not the pinned single-nominator code" in settles({})


def test_a_change_whose_result_is_unknown_leaves_the_seats_records_untouched(seat):
    s = seat
    pools = pools_file(s)
    s.edit(lambda state: state.update(on_send="unknown"))
    waits(lambda: change(s))
    s.sign("c-1")
    for _ in range(2):
        assert "cannot say yet what became of generation 1 of c-1" in waits(lambda: change(s))
        assert s.states()["c-1"] == "broadcast"
        assert s.file("validator-changes.jsonl") == [] and pools_file(s) == pools
    assert s.sent() == ["c-1"]
    s.land("c-1")
    result = change(s)
    assert s.file("validator-changes.jsonl") == [result] and s.sent() == ["c-1"]
    assert pools_file(s) == pools


def test_the_change_enters_the_records_once_and_under_the_records_lock(seat, monkeypatch):
    s = seat
    held, written = [], []
    lock = lib.wallet_records_lock

    @contextlib.contextmanager
    def records_lock(ceremony):
        with lock(ceremony):
            held.append(ceremony)
            try:
                yield
            finally:
                held.pop()

    append = elections.append_result_once

    def appended(path, result):
        written.append((path.name, list(held)))
        return append(path, result)

    monkeypatch.setattr(lib, "wallet_records_lock", records_lock)
    monkeypatch.setattr(elections, "append_result_once", appended)
    s.finish(lambda: change(s))
    change(s)
    assert written == [("validator-changes.jsonl", [s.ceremony])] * 2
    assert len(s.file("validator-changes.jsonl")) == 1


def closed_as_executed(s, step) -> None:
    current = s.view(step).current
    unknown = {"result": "unknown", "authority_changed": True, "message_hash": None}
    s.journal.append(
        step,
        {
            "state": "settled",
            "by": "owner-close",
            "generation": current.number,
            "request_hash": current.request_hash,
            "manual": {"verdict": "executed"},
            "result": unknown,
            "result_line": json.dumps(unknown),
        },
    )


def test_a_change_closed_by_the_owner_enters_the_records_only_when_the_pool_shows_it(seat):
    s = seat
    waits(lambda: change(s))
    closed_as_executed(s, "c-1")
    calls = s.calls()
    for _ in range(2):
        with pytest.raises(lib.OpsError, match="the seat's records were not changed") as e:
            change(s)
        assert f"roles are ['{OWNER}', '{s.operator}'], not the owner" in str(e.value)
        assert s.file("validator-changes.jsonl") == []
    already_changed(s)
    result = change(s)
    assert s.file("validator-changes.jsonl") == [result] and s.calls() == calls


def test_no_record_is_made_of_a_change_this_side_did_not_see(seat):
    s = seat
    record = {
        "id": "c-1",
        "state": "settled",
        "name": SEAT,
        "wallet": OWNER,
        "destination": s.pool,
        "order_args": {"pool": SEAT, "new_operator": PROBE},
        "intent": f"replaces {s.operator}",
        "observed": {"roles": [OWNER, "-1:" + "9d" * 32]},
    }
    with pytest.raises(lib.OpsError, match="the seat's records were not changed"):
        elections.record_operator_change(s.ceremony, s.ops, record)
    for changes in ({"state": "broadcast"}, {"intent": "all"}, {"intent": None}):
        with pytest.raises(lib.OpsError, match="is not a settled change of operator"):
            elections.record_operator_change(s.ceremony, s.ops, dict(record, **changes))
    assert s.file("validator-changes.jsonl") == []
    # What this side read when it settled is enough, whatever the pool shows later.
    seen = dict(record, observed={"roles": [OWNER, PROBE]})
    assert elections.record_operator_change(s.ceremony, s.ops, seen)["validator"] == PROBE
    assert len(s.file("validator-changes.jsonl")) == 1


def test_a_failed_change_is_tried_again_only_by_a_person_under_a_new_name(seat):
    s = seat
    fails(s, lambda: change(s), "c-1")
    calls = s.calls()
    for _ in range(2):
        with pytest.raises(lib.OpsError, match="A person may start another attempt"):
            change(s)
    assert s.calls() == calls and s.sent() == ["c-1"]
    assert s.file("validator-changes.jsonl") == [] and s.roles() == (OWNER, s.operator)
    retry(s, "c-1")
    result = s.finish(lambda: change(s))
    assert result["id"] == "c-1.attempt-2" and result["previous"] == s.operator
    assert s.sent() == ["c-1", "c-1.attempt-2"] and s.roles() == (OWNER, PROBE)


def test_after_a_change_the_pool_still_pays_its_owner_and_takes_its_principal_back(seat):
    s = seat
    s.finish(lambda: change(s))
    emptied(s)
    # The principal goes back to a pool whose operator the seat's records name.
    result = s.finish(lambda: back(s))
    assert result["nanotos"] == UNIT + NANO and s.balance(s.pool) == UNIT + 2 * NANO


def test_no_principal_goes_back_to_a_pool_whose_operator_no_record_names(seat):
    s = seat
    emptied(s)
    already_changed(s)
    refused(s, lambda: back(s), "reports roles")


# ---------------------------------------------------------------- a return of principal

RETURN = f"return-{SEAT}-1"
MISSING = UNIT + NANO
# What the pool lacks after 5 TOS reached it meanwhile, as the refusal says it.
LACKS_LESS = (
    f"lacks {(MISSING - 5 * NANO) / NANO:.9f} TOS of its principal, not {MISSING / NANO:.9f}"
)


def test_a_withdrawn_principal_goes_back_through_the_owners_tool(seat, capsys):
    s = seat
    # A pool that has its principal gets nothing, and the tool is not asked.
    assert back(s) == {"name": SEAT, "pool": s.pool, "nanotos": 0}
    assert s.calls() == []
    emptied(s)
    asked = len(s.calls())
    owner = s.balance(OWNER)
    assert f"{RETURN} waits for the owner's signature" in waits(lambda: back(s))
    directory = s.generation(RETURN)
    assert s.calls()[asked:] == [
        [
            "wallet",
            "owner",
            "prepare",
            "--quantum-identity",
            str(s.identity),
            "--owner-config",
            str(s.identity.with_name("owner-online.json")),
            "--operation",
            RETURN,
            "--output",
            str(directory / "request"),
            "deposit",
            "--pool",
            SEAT,
            "--amount-nanotos",
            str(MISSING),
        ]
    ]
    assert s.lines(RETURN)[0] == {
        "state": "planned",
        "kind": "principal",
        "wallet": OWNER,
        "destination": s.pool,
        "name": SEAT,
        "signer": "tosctl",
        "owner_wallet": SEAT,
        "order": "deposit",
        "order_args": {"pool": SEAT, "amount_nanotos": MISSING},
        "intent": f"return with {SEAT}",
        "value": MISSING,
    }
    s.sign(RETURN)
    capsys.readouterr()
    result = back(s)
    assert result == {
        "id": RETURN,
        "name": SEAT,
        "pool": s.pool,
        "nanotos": MISSING,
        "credited_nanotos": MISSING,
        "request_hash": s.view(RETURN).current.request_hash,
        "message_hash": s.journal.record(RETURN)["result"]["message_hash"],
        "pool_nanotos": NANO + MISSING,
    }
    assert json.loads(capsys.readouterr().out) == result
    assert s.balance(s.pool) == NANO + MISSING and s.balance(OWNER) == owner - MISSING - ORDER_FEE
    assert s.sent() == ["w-all", RETURN]
    # Run again it finds nothing missing and asks the tool nothing.
    calls, files = s.calls(), s.journal_files()
    assert back(s)["nanotos"] == 0
    assert s.calls() == calls and s.journal_files() == files
    # Withdrawn once more, it is another return.
    s.finish(lambda: take(s, id="w-again", all=True))
    assert s.finish(lambda: back(s))["id"] == f"return-{SEAT}-2"


def test_a_return_looks_first_then_checks_then_prepares_or_sends(seat, monkeypatch):
    s = seat
    emptied(s)
    order = traced(s, monkeypatch, "offline_return_standing")
    signing = []
    real = elections.joined_seat_may_be_funded
    monkeypatch.setattr(
        elections,
        "joined_seat_may_be_funded",
        lambda *a, **kw: signing.append(kw["signing"]) or real(*a, **kw),
    )
    waits(lambda: back(s))
    # The answer the command goes by, asked again as the check of its run.
    standing = "offline_return_standing"
    assert order == [standing, standing, "prepare"]
    s.sign(RETURN)
    del order[:]
    back(s)
    assert order == ["look", standing, "look", standing, "send"]
    # The plan was checked with the margin of a first check, the sending with that
    # of the last check before the money moves.
    assert signing == [False, True]


def test_a_return_the_look_finds_done_is_reported_and_nothing_more_is_sent(
    seat, monkeypatch, capsys
):
    s = seat
    emptied(s)
    waits(lambda: back(s))
    s.sign(RETURN)
    crash_at(monkeypatch, RETURN, "sent")
    with pytest.raises(Crash):
        back(s)
    monkeypatch.setattr(ops, "crash_point", lambda i, p: None)
    assert s.states()[RETURN] == "broadcast" and s.balance(s.pool) == NANO + MISSING
    # The pool lacks nothing now: the command's own checks would find nothing to do.
    order = traced(s, monkeypatch, "offline_return_standing", "principal_missing")
    capsys.readouterr()
    result = back(s)
    assert order == ["look"]
    assert (result["id"], result["nanotos"], result["credited_nanotos"]) == (
        RETURN,
        MISSING,
        MISSING,
    )
    assert json.loads(capsys.readouterr().out) == result
    assert s.states()[RETURN] == "settled" and s.sent() == ["w-all", RETURN]
    assert back(s)["nanotos"] == 0


def funded_meanwhile(s):
    s.chain.account(s.pool)["balance"] += 5 * NANO


def owner_without_it(s):
    s.chain.account(OWNER)["balance"] = MISSING


def unknown_operator(s):
    s.chain.account(s.pool)["data"] = lib.cell_from_bits(
        elections.address_bits(OWNER) + elections.address_bits(PROBE)
    )


RETURN_CONDITIONS = {
    "the pool lacks another amount": (funded_meanwhile, LACKS_LESS),
    "the owner cannot pay it": (owner_without_it, "it cannot pay"),
    "the pool has another operator": (unknown_operator, "reports roles"),
    "the pool runs other code": (other_code, "not active with the pinned|pinned"),
}


@pytest.mark.parametrize("condition", sorted(RETURN_CONDITIONS))
def test_a_signed_return_is_not_sent_against_a_condition_of_the_command(seat, condition):
    s = seat
    emptied(s)
    spoil, message = RETURN_CONDITIONS[condition]
    waits(lambda: back(s))
    s.sign(RETURN)
    spoil(s)
    text = refused(s, lambda: back(s), message)
    assert f"Nothing was sent: the signed request of {RETURN}" in text
    assert s.sent() == ["w-all"] and s.states()[RETURN] == "prepared"


@pytest.mark.parametrize(
    "condition", sorted(set(RETURN_CONDITIONS) - {"the pool lacks another amount"})
)
def test_a_return_is_not_prepared_against_a_condition_of_the_command(seat, condition):
    s = seat
    emptied(s)
    spoil, message = RETURN_CONDITIONS[condition]
    spoil(s)
    asked = s.calls()
    refused(s, lambda: back(s), message)
    assert s.calls() == asked and s.journal.record(RETURN) is None


def test_a_return_waits_with_its_group_as_one_signed_here_does(seat, monkeypatch):
    s = seat
    emptied(s)

    def wait(*args, **kwargs):
        raise elections.WaitingForSeats("2 seats can stand in the next election")

    monkeypatch.setattr(elections, "joined_seat_may_be_funded", wait)
    asked = s.calls()
    with pytest.raises(elections.WaitingForSeats, match="^2 seats can stand in the next election$"):
        back(s)
    assert s.calls() == asked and s.journal.record(RETURN) is None


def test_a_return_needs_the_seats_first_principal_and_known_seats(seat):
    s = seat
    emptied(s)
    refused(s, lambda: back(s, group=["ext-9"]), "records no pool for ext-9")
    s.journal.append(f"principal-{SEAT}", {"state": "failed"})
    refused(s, lambda: back(s), f"{SEAT} never had its first principal")


NOT_THE_FIRST_PRINCIPAL = {
    "another kind": {"kind": "owner-fund"},
    "another order": {"order": "deploy-pool"},
    "another pool": {"destination": "-1:" + "5e" * 32},
    "another amount": {"value": PRINCIPAL + NANO},
    "another amount ordered": {"order_args": {"pool": SEAT, "amount_nanotos": NANO}},
    "another wallet": {"wallet": "0:" + "5e" * 32},
    "signed here": {"signer": None},
    "no request": {"request_hash": None},
    "no result": {"result": None},
}


@pytest.mark.parametrize("how", sorted(NOT_THE_FIRST_PRINCIPAL))
def test_no_return_is_prepared_on_a_record_that_is_not_the_first_principal(seat, how):
    """The pool is deployed, the owner can pay, and the pool lacks a principal: a
    settled record under the first principal's name that is not that deposit is no
    ground for a return. No request is prepared and none is handed to the owner,
    in a dry run as in a run."""
    s = seat
    emptied(s)
    s.journal.append(f"principal-{SEAT}", dict(NOT_THE_FIRST_PRINCIPAL[how], state="settled"))
    message = f"^operation principal-{SEAT} is settled"
    refused(s, lambda: back(s), message)
    refused(s, lambda: back(s, dry_run=True), message)
    standing = elections.offline_return_standing(s.args, s.ops, SEAT, None)
    assert standing.refusal is not None and standing.from_records and not standing.value
    assert not (s.ceremony / "owner-requests" / RETURN).exists()


def test_the_amount_of_a_return_never_changes_under_its_name(seat):
    s = seat
    emptied(s)
    waits(lambda: back(s))
    s.sign(RETURN)
    funded_meanwhile(s)
    text = refused(s, lambda: back(s), LACKS_LESS)
    assert "close this plan if it was never signed (owner-abandon) and run again" in text
    assert "Nothing was sent" in text and s.sent() == ["w-all"]
    # The request is left to expire. The plan keeps its amount: no request for
    # another amount is ever prepared under this name.
    s.fate(RETURN, "expired")
    assert "expired unused" in waits(lambda: back(s))
    asked = s.calls()
    refused(s, lambda: back(s), LACKS_LESS)
    assert s.calls() == asked and s.states()[RETURN] == "planned"
    # A person gives the plan up; the next return is planned for what the pool
    # lacks now, under the next name.
    s.orders.abandon(RETURN, "the pool was funded meanwhile", "a person", lambda *a: None)
    assert f"return-{SEAT}-2 waits for the owner's signature" in waits(lambda: back(s))
    assert s.lines(f"return-{SEAT}-2")[0]["value"] == MISSING - 5 * NANO
    assert s.sent() == ["w-all"]


def test_an_open_return_keeps_its_group(seat):
    s = seat
    emptied(s)
    pools = json.loads(pools_file(s))
    pools["ext-02"] = {"pool": "-1:" + "bb" * 32}
    (s.ceremony / "pools.json").write_text(json.dumps(pools))
    waits(lambda: back(s))
    refused(
        s,
        lambda: back(s, group=["ext-02"]),
        f"{RETURN} is open with the group {SEAT}: finish it, or give it up .*owner-abandon",
    )
    # Without a group named, the open return goes on with its own.
    s.sign(RETURN)
    assert back(s)["id"] == RETURN


def test_a_return_keeps_the_seats_that_go_back_with_it(seat, monkeypatch):
    s = seat
    emptied(s)
    pools = json.loads(pools_file(s))
    pools["ext-02"] = {"pool": "-1:" + "bb" * 32}
    (s.ceremony / "pools.json").write_text(json.dumps(pools))
    groups = []
    set_ends({"chain": s.chain}, s.ops.clock() + 100_000)
    monkeypatch.setattr(
        elections,
        "joined_seat_may_be_funded",
        lambda *a, **kw: groups.append(kw["returning"]),
    )
    waits(lambda: back(s, group=["ext-02"]))
    record = s.journal.record(RETURN)
    assert record["intent"] == f"return with ext-02,{SEAT}"
    assert elections.return_group(record) == ["ext-02", SEAT]
    s.sign(RETURN)
    back(s)
    assert groups == [["ext-02", SEAT]] * 2
    # A return signed here keeps its group as it always did.
    assert elections.return_group({"group": ["a", "b"], "intent": "return with c"}) == ["a", "b"]
    assert elections.return_group({"intent": "all"}) is None
    assert elections.return_group({}) is None


def test_a_dry_run_of_a_return_checks_and_asks_the_tool_nothing(seat, capsys):
    s = seat
    emptied(s)
    asked, files = s.calls(), s.journal_files()
    capsys.readouterr()
    assert back(s, dry_run=True) == {"dry_run": True}
    assert capsys.readouterr().out == (
        f"dry run: {RETURN}: {MISSING / NANO:.9f} TOS back to {s.pool}; nothing prepared or sent\n"
    )
    assert s.calls() == asked and s.journal_files() == files
    owner_without_it(s)
    refused(s, lambda: back(s, dry_run=True), "it cannot pay")


def test_a_failed_return_is_tried_again_only_by_a_person(seat):
    s = seat
    emptied(s)
    fails(s, lambda: back(s), RETURN)
    assert s.balance(s.pool) == NANO
    asked, files = s.calls(), s.journal_files()
    for _ in range(2):
        text = refused(
            s,
            lambda: back(s),
            f"^{RETURN} failed and the wallet used its request: no other return is planned by "
            "itself",
        )
        assert f"`retry --step {RETURN} --reason TEXT`" in text
    assert s.calls() == asked and s.journal_files() == files
    assert s.journal.record(f"return-{SEAT}-2") is None
    retry(s, RETURN)
    assert f"{RETURN}.attempt-2 waits for the owner's signature" in waits(lambda: back(s))
    s.sign(RETURN)
    result = back(s)
    assert result["id"] == f"{RETURN}.attempt-2" and s.balance(s.pool) == NANO + MISSING
    assert s.sent() == ["w-all", RETURN, f"{RETURN}.attempt-2"]


def test_a_failed_return_does_not_count_for_another_seats_group_before_a_persons_retry(
    seat, monkeypatch
):
    s = seat
    emptied(s)
    # A seat counts only with a deployed wallet that can pay for its stake order.
    s.chain.wallet(s.operator, 10 * NANO)
    set_ends({"chain": s.chain}, s.ops.clock() + 100_000)
    other = "-1:" + "bb" * 32
    group = sorted([SEAT, "ext-02"])
    pools = json.loads(pools_file(s))
    pools["ext-02"] = {"pool": other}
    (s.ceremony / "pools.json").write_text(json.dumps(pools))
    group_check = elections.joined_seat_may_be_funded

    def would_go():
        return elections.can_return_its_principal(s.args, s.ops, SEAT, group)

    def others_group_check() -> str:
        # The check of another seat whose principal goes back in the same gap.
        with pytest.raises(elections.WaitingForSeats) as caught:
            elections.joined_seat_may_be_funded(s.args, s.ops, other, returning=group)
        return str(caught.value)

    assert would_go()
    assert others_group_check().startswith("1 seats can stand in the next election")
    # The seat's own return is planned and sent as if its group were complete.
    monkeypatch.setattr(elections, "joined_seat_may_be_funded", lambda *a, **kw: None)
    fails(s, lambda: back(s, group=["ext-02"]), RETURN)
    # The seat's own command refuses now, so it stands in nobody's group.
    refused(s, lambda: back(s, group=["ext-02"]), f"^{RETURN} failed and the wallet used")
    monkeypatch.setattr(elections, "joined_seat_may_be_funded", group_check)
    assert not would_go()
    assert others_group_check().startswith("0 seats can stand in the next election")
    retry(s, RETURN)
    assert would_go()
    assert others_group_check().startswith("1 seats can stand in the next election")


def test_an_open_return_of_a_key_held_here_does_not_count_for_an_offline_seat(seat):
    s = seat
    emptied(s)
    s.journal.append(
        RETURN,
        {
            "kind": "principal",
            "wallet": OWNER,
            "name": SEAT,
            "value": MISSING,
            "group": [SEAT],
            "state": "planned",
        },
    )
    refused(s, lambda: back(s), f"{RETURN} is open and is not a return of {SEAT}'s offline owner")
    assert not elections.can_return_its_principal(s.args, s.ops, SEAT, [SEAT])


def test_a_return_that_is_not_the_offline_owners_is_not_gone_on_with(seat):
    s = seat
    emptied(s)
    s.journal.append(
        RETURN, {"kind": "principal", "wallet": OWNER, "name": SEAT, "value": 5, "state": "planned"}
    )
    refused(s, lambda: back(s), f"{RETURN} is open and is not a return of {SEAT}'s offline owner")


# -- the reading of a confirmed deposit


def deposit_plan(s, amount=MISSING) -> dict:
    return {
        "kind": "principal",
        "wallet": OWNER,
        "destination": s.pool,
        "name": SEAT,
        "signer": "tosctl",
        "owner_wallet": SEAT,
        "order": "deposit",
        "order_args": {"pool": SEAT, "amount_nanotos": amount},
        "intent": f"return with {SEAT}",
        "value": amount,
    }


def deposit_line(requested=MISSING, credited=MISSING) -> dict:
    return {
        "result": "confirmed",
        "requested_nanotos": str(requested),
        "credited_nanotos": str(credited),
    }


def test_a_confirmed_return_settles_only_with_its_amounts_and_the_recorded_pool(seat):
    s = seat
    settles, observe = elections.offline_pool_reading(s.args, s.ops, deposit_plan(s))
    assert settles(deposit_line()) is None
    assert settles(deposit_line(credited=MISSING - 1)) == (
        f"the tool reports {MISSING - 1} nanotos credited to the pool {s.pool}, not the "
        f"planned {MISSING}"
    )
    assert settles(deposit_line(requested=5, credited=5)) == (
        f"the tool reports a deposit of 5 nanotos, not the planned {MISSING}"
    )
    assert settles(deposit_line(requested=MISSING + 1)) == (
        f"the tool reports a deposit of {MISSING + 1} nanotos, not the planned {MISSING}"
    )
    for key in ("requested_nanotos", "credited_nanotos"):
        for value in (None, MISSING, f"{MISSING}.0", f"0{MISSING}"):
            assert "not the planned" in settles(dict(deposit_line(), **{key: value}))
    assert observe() == {"pool": s.pool, "pool_nanotos": s.balance(s.pool)}
    unknown_operator(s)
    assert "the pool is not the expected one" in settles(deposit_line())


def test_a_confirmed_return_the_pool_does_not_show_as_recorded_stays_open(seat, monkeypatch):
    s = seat
    emptied(s)
    data = s.chain.account(s.pool)["data"]
    waits(lambda: back(s))
    s.sign(RETURN)
    after_the_send(s, monkeypatch, unknown_operator)
    with pytest.raises(lib.OpsError, match="stays as it is: the tool confirmed the deposit"):
        back(s)
    assert s.states()[RETURN] == "broadcast"
    s.chain.account(s.pool)["data"] = data
    assert back(s)["id"] == RETURN and s.sent() == ["w-all", RETURN]


# -- whether a seat's own return would go, for the seats that go back with it


def test_whether_an_offline_seats_return_would_go_is_read_from_its_journal(seat):
    s = seat

    def would_go():
        return elections.can_return_its_principal(s.args, s.ops, SEAT, [SEAT])

    assert not would_go()
    emptied(s)
    assert would_go()
    # A request that is out may never run: it does not count before it is settled,
    # or expired and planned again.
    waits(lambda: back(s))
    assert not would_go()
    s.fate(RETURN, "expired")
    waits(lambda: back(s))
    assert s.states()[RETURN] == "planned" and would_go()
    assert not elections.can_return_its_principal(s.args, s.ops, SEAT, [SEAT, "ext-02"])
    s.orders.abandon(RETURN, "another order first", "a person", lambda *a: None)
    # Another order of the owner that is unfinished stands before any return.
    waits(lambda: change(s))
    assert not would_go()
    s.sign("c-1")
    change(s)
    assert would_go()


# ---------------------------------------------------------------- a run that stops


def drive(s, command, step, expire_first=False):
    """Run `command` to its end as a coordinator would: again and again, the owner
    signing whatever request is handed over, a request that is not to be signed
    left to expire and, for `expire_first`, the first request too."""
    expired = not expire_first
    for _ in range(14):
        try:
            return command()
        except towner.OwnerWaiting:
            pass
        except lib.OpsError as exc:
            if "is not to be signed or sent" not in str(exc):
                raise
            s.fate(step, "expired")
            continue
        view = s.view(step)
        if view.state != "prepared":
            continue
        if not expired:
            expired = True
            s.fate(step, "expired")
        elif not (s.generation(step) / "signed.json").exists():
            s.sign(step)
    raise AssertionError("the command did not finish")


def withdrawal_done(s, step):
    taken = s.file("withdrawals.jsonl")
    assert [(line["id"], line["pool_paid_nanotos"]) for line in taken] == [(step, 5 * NANO)]


def change_done(s, step):
    changes = s.file("validator-changes.jsonl")
    assert [line["id"] for line in changes] == [step]
    assert s.roles() == (OWNER, PROBE)


def return_done(s, step):
    assert s.balance(s.pool) == NANO + MISSING
    assert s.journal.record(f"return-{SEAT}-2") is None


STOPPED = {
    "withdraw": ("w-1", lambda s: take(s), withdrawal_done),
    "change-validator": ("c-1", lambda s: change(s), change_done),
    "return-principal": (RETURN, lambda s: back(s), return_done),
}


@pytest.mark.parametrize("operation", sorted(STOPPED))
@pytest.mark.parametrize("point", towner.CRASH_POINTS)
def test_a_command_stopped_at_any_point_is_finished_by_running_it_again(
    seat, monkeypatch, point, operation
):
    s = seat
    step, command, done = STOPPED[operation]
    if operation == "return-principal":
        emptied(s)
    already = s.sent()
    hit = []
    crash_at(monkeypatch, step, point, hit)
    with pytest.raises(Crash):
        drive(s, lambda: command(s), step, expire_first=point in ("close", "closed"))
    assert (step, point) in hit
    before = s.journal.lines(step)
    monkeypatch.setattr(ops, "crash_point", lambda i, p: None)
    drive(s, lambda: command(s), step)
    lines = s.journal.lines(step)
    # Nothing recorded before the stop was rewritten, and nothing is recorded twice.
    assert lines[: len(before)] == before
    assert [line["state"] for line in lines].count("settled") == 1
    assert lines[-1]["state"] == "settled"
    # Exactly one message was sent, for the request that settled; every other
    # request the tool ever wrote for it was proven expired first.
    assert s.sent() == [*already, step]
    fates = [
        entry["fate"] for entry in s.state()["requests"].values() if entry["operation"] == step
    ]
    assert sorted(fates) == ["confirmed"] + ["expired"] * (len(fates) - 1)
    done(s, step)
    # And the command, asked once more, sends nothing.
    asked = s.calls()
    try:
        command(s)
    except lib.OpsError:
        raise AssertionError("a finished command refused") from None
    assert s.sent() == [*already, step] and s.calls() == asked
    done(s, step)


def test_every_crash_point_is_one_these_commands_stop_at(seat, monkeypatch):
    s, hit = seat, []
    crash_at(monkeypatch, "none", "none", hit)
    drive(s, lambda: take(s), "w-1", expire_first=True)
    assert {point for _, point in hit} == set(towner.CRASH_POINTS)


# ---------------------------------------------------------------- the pool and what an order carries


def test_these_orders_go_only_to_the_recorded_and_derived_pool(seat):
    s = seat
    other = "-1:" + "5e" * 32
    pools = json.loads(pools_file(s))
    pools[SEAT]["pool"] = other
    (s.ceremony / "pools.json").write_text(json.dumps(pools))
    for name in ("genesis-records.json", "genesis-set.json"):
        (s.ceremony / name).write_text(json.dumps([{"validator_id": other.split(":")[1]}]))
    s.chain.accounts[other] = s.chain.account(s.pool)
    # Refused by this side's own derivation, or before it by the owner's tool, which
    # is asked again because the record is not the one it derived the pool for.
    either = "but its owner and operator derive|the owner's tool reports for .* the pools"
    for command in (lambda: take(s), lambda: change(s), lambda: back(s)):
        refused(s, command, either)
    assert s.calls() == []


@pytest.mark.parametrize(
    "command,step,order",
    [
        (
            lambda s: take(s),
            "w-1",
            {"withdraw": {"pool": SEAT, "amount_nanotos": 5 * NANO, "attach_nanotos": NANO}},
        ),
        (
            lambda s: take(s),
            "w-1",
            {"withdraw": {"pool": SEAT, "amount_nanotos": 6 * NANO, "attach_nanotos": NANO // 2}},
        ),
        (
            lambda s: change(s),
            "c-1",
            {
                "change_operator": {
                    "pool": SEAT,
                    "new_operator": PROBE,
                    "attach_nanotos": NANO // 10,
                }
            },
        ),
        (
            lambda s: change(s),
            "c-1",
            {
                "change_operator": {
                    "pool": SEAT,
                    "new_operator": "-1:" + "9d" * 32,
                    "attach_nanotos": NANO // 5,
                }
            },
        ),
    ],
)
def test_a_request_that_is_not_the_planned_order_is_never_signed_or_sent(
    seat, capsys, command, step, order
):
    s = seat
    s.edit(lambda state: state.update(prepare={"order": order}))
    capsys.readouterr()
    with pytest.raises(lib.OpsError, match="is not to be signed or sent: its order is"):
        command(s)
    assert "The owner carries" not in capsys.readouterr().out
    # Also not when a signed order for it turns up.
    s.sign(step)
    with pytest.raises(lib.OpsError, match="is not to be signed or sent"):
        command(s)
    assert s.sent() == []


def test_a_pool_the_tool_derives_otherwise_is_never_handed_to_the_owner(seat):
    s = seat
    s.edit(lambda state: state.update(prepare={"pool": "-1:" + "5e" * 32}))
    with pytest.raises(lib.OpsError, match="is not to be signed or sent: the tool computed"):
        take(s)
    s.sign("w-1")
    with pytest.raises(lib.OpsError, match="is not to be signed or sent"):
        take(s)
    assert s.sent() == []


# ---------------------------------------------------------------- the command line


def argv(s, *command) -> list[str]:
    common = ["--ceremony", str(s.ceremony), "--tos-root", str(s.tos), "--fift", "fift"]
    tool = ["--owner-tosctl", str(s.executable)]
    return [*command, *common, "--rpc", "http://a", "--confirm-rpc", "http://b", *tool]


def test_the_commands_end_waiting_for_the_owner_and_then_done(seat, monkeypatch, capsys):
    s = seat
    monkeypatch.setattr(elections, "operations_for", lambda args, global_id: s.ops)
    withdraw = ["withdraw", "--name", SEAT, "--id", "w-1", "--amount", "5"]
    assert elections.main(argv(s, *withdraw, "--new")) == elections.WAITING_EXIT
    printed = capsys.readouterr()
    assert f"The owner carries {s.generation('w-1') / 'request'}" in printed.out
    assert printed.err == (
        "tos-elections: waiting for the owner: w-1 waits for the owner's signature\n"
    )
    # The same command line again is refused; without --new it goes on.
    assert elections.main(argv(s, *withdraw, "--new")) == 1
    assert "run this command again without --new" in capsys.readouterr().err
    s.sign("w-1")
    assert elections.main(argv(s, *withdraw)) == 0
    assert json.loads(capsys.readouterr().out)["pool_paid_nanotos"] == 5 * NANO
    everything = ["withdraw", "--name", SEAT, "--id", "w-2", "--all", "--valid-for", "900"]
    assert elections.main(argv(s, *everything, "--new")) == elections.WAITING_EXIT
    prepared = s.calls()[-1]
    assert prepared[prepared.index("--output") + 2 : prepared.index("withdraw")] == [
        "--valid-for",
        "900",
    ]
    s.sign("w-2")
    assert elections.main(argv(s, *everything)) == 0
    change_it = ["change-validator", "--name", SEAT, "--id", "c-1", "--to", PROBE]
    assert elections.main(argv(s, *change_it, "--new")) == elections.WAITING_EXIT
    s.sign("c-1")
    assert elections.main(argv(s, *change_it)) == 0
    give_it_back = ["return-principal", "--name", SEAT]
    assert elections.main(argv(s, *give_it_back)) == elections.WAITING_EXIT
    s.sign(RETURN)
    capsys.readouterr()
    assert elections.main(argv(s, *give_it_back)) == 0
    assert json.loads(capsys.readouterr().out)["id"] == RETURN
    assert s.sent() == ["w-1", "w-2", "c-1", RETURN]


def test_a_short_payment_ends_the_command_as_refused(seat, monkeypatch, capsys):
    s = seat
    monkeypatch.setattr(elections, "operations_for", lambda args, global_id: s.ops)
    withdraw = ["withdraw", "--name", SEAT, "--id", "w-1", "--amount", "5"]
    assert elections.main(argv(s, *withdraw, "--new")) == elections.WAITING_EXIT
    s.sign("w-1")
    s.pool_pays("w-1", 3 * NANO)
    capsys.readouterr()
    for _ in range(2):
        assert elections.main(argv(s, *withdraw)) == 1
        printed = capsys.readouterr()
        assert json.loads(printed.out)["short_nanotos"] == 2 * NANO
        assert "the pool paid 3000000000 nanotos, 2000000000 less than" in printed.err
    assert s.sent() == ["w-1"]


@pytest.mark.parametrize(
    "command",
    [
        lambda b: elections.withdraw(withdraw_args(b, owner_tosctl="tosctl"), b["ops"], 2),
        lambda b: elections.change_validator(change_args(b, owner_tosctl="tosctl"), b["ops"], 2),
        lambda b: elections.return_principal(
            argparse.Namespace(**dict(vars(b["args"]), group=None, dry_run=False, valid_for=900)),
            b["ops"],
            2,
        ),
    ],
)
def test_a_seat_whose_key_is_held_here_takes_no_option_of_the_owners_tool(
    boarding,  # noqa: F811
    command,
):
    b = boarding
    sent = list(b["chain"].sent)
    with pytest.raises(lib.OpsError, match="take no option of the owner's tool"):
        command(b)
    assert b["chain"].sent == sent and b["ops"].journal.all() == []


# ---------------------------------------------------------------- what stays refused


@pytest.mark.parametrize("operation", ["promote"])
def test_the_operations_that_have_no_path_stay_refused(seat, operation):
    with pytest.raises(lib.OpsError, match="is not available yet for a seat with an offline"):
        elections.owner_operation(seat.ceremony, SEAT, operation)


def test_an_order_without_a_reading_of_its_result_is_never_prepared(seat, monkeypatch):
    s = seat
    args = {"to": "0:" + "a1" * 32, "amount_nanotos": NANO}
    monkeypatch.delitem(elections.OFFLINE_ORDER_READINGS, "transfer")
    with pytest.raises(lib.OpsError, match="the order transfer is not available yet"):
        elections.offline_owner_order(
            s.args, s.ops, SEAT, "withdraw", "x-1", "transfer", args, args["to"], lambda: None
        )
    assert s.calls() == [] and s.journal.record("x-1") is None


# ---------------------------------------------------------------- what others may rely on
#
# Another seat's group counts this seat while it could send its own return now
# (can_return_its_principal). For a seat with an offline owner that answer and the
# command are one decision; here it is held against the command itself, run right
# after the question, in every state a return can be left in.


def stopped(point, *, signed=False, expire=False, unknown=False):
    """A return run until it stops at `point`."""

    def reach(s, monkeypatch):
        if unknown:
            s.edit(lambda state: state.update(on_send="unknown"))
        if signed or expire:
            waits(lambda: back(s))
        if signed:
            s.sign(RETURN)
        if expire:
            s.fate(RETURN, "expired")
        crash_at(monkeypatch, RETURN, point)
        with pytest.raises(Crash):
            back(s)
        monkeypatch.setattr(ops, "crash_point", lambda i, p: None)

    return reach


def handed_over(s, monkeypatch):
    waits(lambda: back(s))


def signed_order_here(s, monkeypatch):
    waits(lambda: back(s))
    s.sign(RETURN)


def withheld(s, monkeypatch):
    stopped("request")(s, monkeypatch)
    with pytest.raises(lib.OpsError, match="is not to be signed or sent"):
        back(s)


def withheld_and_signed(s, monkeypatch):
    withheld(s, monkeypatch)
    s.sign(RETURN)


def result_unknown(s, monkeypatch):
    s.edit(lambda state: state.update(on_send="unknown"))
    signed_order_here(s, monkeypatch)
    waits(lambda: back(s))


def return_failed(s, monkeypatch):
    fails(s, lambda: back(s), RETURN)


def failed_and_retried(s, monkeypatch):
    return_failed(s, monkeypatch)
    retry(s, RETURN)


def return_settled(s, monkeypatch):
    s.finish(lambda: back(s))


def closed_as_not_executed(s, monkeypatch):
    handed_over(s, monkeypatch)
    current = s.view(RETURN).current
    s.journal.append(
        RETURN,
        {
            "state": "closed-manual",
            "by": "owner-close",
            "generation": current.number,
            "request_hash": current.request_hash,
            "manual": {"verdict": "not-executed"},
        },
    )


def given_up(s, monkeypatch):
    stopped("planned")(s, monkeypatch)
    s.orders.abandon(RETURN, "another amount", "a person", lambda *a: None)


def expired_and_given_up(s, monkeypatch):
    stopped("closed", expire=True)(s, monkeypatch)
    s.orders.abandon(RETURN, "another amount", "a person", lambda *a: None)


# state -> (how it is reached, the journal state of the return it leaves)
RETURN_STATES = {
    "no return yet": (lambda s, monkeypatch: None, None),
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
    "failed": (return_failed, "failed"),
    "failed and retried": (failed_and_retried, "failed"),
    "closed as not executed": (closed_as_not_executed, "closed-manual"),
    "given up": (given_up, "closed-manual"),
    "expired and given up": (expired_and_given_up, "closed-manual"),
    "settled": (return_settled, "settled"),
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


def expire_every_request(s) -> bool:
    """The owner's tool will prove every request of the return that it has not run
    expired. False when there is none."""
    sent = set(s.state()["sent"])
    unsent = [
        digest
        for digest, entry in s.state()["requests"].items()
        if entry["operation"].startswith(RETURN) and digest not in sent
    ]

    def expire_unsent(state):
        for digest in unsent:
            state["requests"][digest]["fate"] = "expired"

    s.edit(expire_unsent)
    return bool(unsent)


def goes_on(s, command) -> bool:
    """Whether the command, run now, asks the owner's tool to prepare a request or
    to send a signed order."""
    before = len(s.calls())
    try:
        command()
    except lib.OpsError:
        pass
    return any(
        "prepare" in argv or ("submit" in argv and "--no-broadcast" not in argv)
        for argv in s.calls()[before:]
    )


def one_nanotos_less(order_args: dict) -> dict:
    return dict(order_args, amount_nanotos=order_args["amount_nanotos"] - 1)


@pytest.mark.parametrize("plan", ["the plan journaled", "another plan now"])
@pytest.mark.parametrize("expired", [False, True], ids=["not expired", "expiry provable"])
@pytest.mark.parametrize("state", sorted(RETURN_STATES))
def test_others_count_a_return_only_where_its_own_command_would_go_on(
    seat, monkeypatch, state, expired, plan
):
    s = seat
    emptied(s)
    reach, journaled = RETURN_STATES[state]
    reach(s, monkeypatch)
    assert s.states().get(RETURN) == journaled
    if expired and not expire_every_request(s):
        pytest.skip("no request of the return could still expire")
    differs = plan == "another plan now"
    if differs:
        # An open return keeps its amount and its group, which the command reads
        # from the journal; the order it builds from them and from the seat's
        # records is not the one that was journaled.
        if journaled not in ops.UNFINISHED_STATES:
            pytest.skip("no return is open whose plan could differ")
        s.journaled_otherwise(RETURN, order_args=one_nanotos_less)
        now = elections.offline_return_standing(s.args, s.ops, SEAT, [SEAT])
        # Where the pool lacks nothing any more, that is refused first.
        text = f"{RETURN} exists with another plan (differing: ['order_args'])"
        assert text in str(now.refusal) or "of its principal, not" in str(now.refusal)
    calls, files = s.calls(), s.journal_files()
    requests = sorted(str(p) for p in (s.ceremony / "owner-requests").rglob("*"))
    answer = elections.can_return_its_principal(s.args, s.ops, SEAT, [SEAT])
    # The question asks the tool nothing and writes nothing.
    assert s.calls() == calls and s.journal_files() == files
    assert requests == sorted(str(p) for p in (s.ceremony / "owner-requests").rglob("*"))
    command = goes_on(s, lambda: back(s))
    if differs:
        # A plan never changes under its name: the command goes on with another
        # one in no state, and no other seat counts on it.
        assert (answer, command) == (False, False)
    elif (state, expired) in ANSWER_NO_COMMAND_GOES_ON:
        assert (answer, command) == (False, True)
    else:
        assert answer == command


# What an open return was journaled with, each field as something else than the
# command builds now from the journaled amount and group and the seat's records.
OTHER_RETURN_FIELDS = {
    "kind": "owner-fund",
    "wallet": "0:" + "ab" * 32,
    "destination": "-1:" + "cd" * 32,
    "name": "node-9",
    "owner_wallet": "another-wallet",
    "order": "withdraw",
    "order_args": one_nanotos_less,
}


@pytest.mark.parametrize("field", sorted(OTHER_RETURN_FIELDS))
def test_a_return_journaled_with_any_other_field_is_refused_as_by_its_command(
    seat, monkeypatch, field
):
    s = seat
    emptied(s)
    stopped("planned")(s, monkeypatch)
    assert elections.can_return_its_principal(s.args, s.ops, SEAT, [SEAT])
    s.journaled_otherwise(RETURN, **{field: OTHER_RETURN_FIELDS[field]})
    now = elections.offline_return_standing(s.args, s.ops, SEAT, [SEAT])
    assert now.refusal is not None or now.held_back is not None
    assert not elections.can_return_its_principal(s.args, s.ops, SEAT, [SEAT])
    with pytest.raises(lib.OpsError) as refused:
        back(s)
    assert not goes_on(s, lambda: back(s))
    if "another plan" in str(refused.value):
        # The command came as far as its comparison: the answer names the same one.
        assert f"exists with another plan (differing: ['{field}'])" in str(now.refusal)
        assert f"exists with another plan (differing: ['{field}'])" in str(refused.value)


@pytest.mark.parametrize("which", ["all requests", "the operation", "the generation"])
def test_a_return_is_not_counted_where_its_request_directory_is_not_private(seat, which):
    """A request directory that is there and open to others, as after a restore:
    the command refuses it before it asks the tool, and the answer for others
    checks the same without creating anything."""
    s = seat
    emptied(s)
    assert elections.can_return_its_principal(s.args, s.ops, SEAT, [SEAT])
    paths = dict(
        zip(["all requests", "the operation", "the generation"], s.orders.request_dirs(RETURN, 1))
    )
    for name, path in paths.items():
        path.mkdir(mode=0o700, exist_ok=True)
        if name == which:
            path.chmod(0o755)
            break
    now = elections.offline_return_standing(s.args, s.ops, SEAT, [SEAT])
    assert now.held_back == f"{paths[which]} is accessible to group or others"
    assert not elections.can_return_its_principal(s.args, s.ops, SEAT, [SEAT])
    # The command plans the return, then refuses the directory: nothing is asked.
    asked = s.calls()
    with pytest.raises(lib.OpsError, match="is accessible to group or others"):
        back(s)
    assert s.calls() == asked and not goes_on(s, lambda: back(s))


def test_the_returns_answer_validates_every_path_its_command_writes(seat, tmp_path):
    """Taken from a run of return-principal itself, stopped where it asks the
    owner's tool to prepare: every path it changes or locks before that is
    validated by the answer others read, through the helper its writer calls; and
    with any entry its writer refuses at such a path the answer is "not now"
    where the command refuses."""
    s = seat
    emptied(s)

    def ask():
        return elections.offline_return_standing(s.args, s.ops, SEAT, [SEAT])

    assert ask().proceeds
    kept = path_trace.keep(s.ceremony, tmp_path)
    asked, ran = path_trace.traces(s, ask, lambda: back(s))
    assert f"owner-requests/{RETURN}/g1" in ran.under(s.ceremony)
    assert path_trace.unvalidated(s.ceremony, asked, ran) == []
    rows = 0
    for path, wrong in path_trace.each_wrong_entry(s.ceremony, kept, ran, tmp_path):
        row = f"{wrong} at {path}"
        rows += 1
        assert not ask().proceeds, row
        assert not elections.can_return_its_principal(s.args, s.ops, SEAT, [SEAT]), row
        calls = s.calls()
        with pytest.raises(lib.OpsError):
            back(s)
        assert not any(path_trace.moves_value(argv) for argv in s.calls()[len(calls) :]), row
    assert rows >= 3 * len(ran.under(s.ceremony))
    print(f"\nrows return-principal: {rows}; paths {len(ran.under(s.ceremony))}")


def test_the_fields_of_a_return_that_are_not_read_from_its_journal_are_all_rows():
    # The amount, the group and the signer of an open return are read from its
    # journal by the command and by the answer alike (next_return, return_group).
    assert set(OTHER_RETURN_FIELDS) == set(towner.PLAN_FIELDS) - {"value", "intent", "signer"}


def test_every_crash_point_and_every_final_state_is_a_row_of_that_table():
    points = {state.split(",")[0].removeprefix("stopped at ") for state in RETURN_STATES}
    assert points >= set(towner.CRASH_POINTS)
    journaled = {state for _, state in RETURN_STATES.values()}
    assert journaled == {None, "planned", "prepared", "broadcast", *towner.FINISHED_STATES}


def test_a_return_does_not_count_while_another_process_holds_the_journal(seat):
    s = seat
    emptied(s)
    assert elections.can_return_its_principal(s.args, s.ops, SEAT, [SEAT])
    other = elections.ops.Journal(s.ceremony)
    lock = other.dir / ".lock"
    fd = os.open(lock, os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert not elections.can_return_its_principal(s.args, s.ops, SEAT, [SEAT])
        assert not goes_on(s, lambda: back(s))
    finally:
        os.close(fd)
    assert elections.can_return_its_principal(s.args, s.ops, SEAT, [SEAT])


def test_a_standby_pool_is_none_an_offline_owner_refills(seat):
    """A standby pool that is recorded with an offline owner is no pool to refill, for its own command and for whoever counts it in a group."""
    s = seat
    emptied(s)
    assert elections.can_return_its_principal(s.args, s.ops, SEAT, [SEAT])
    (s.ceremony / "genesis-set.json").write_text("[]")
    (s.ceremony / elections.STANDBY_SET_FILE).write_text(
        json.dumps([{"validator_id": s.pool.split(":")[1]}])
    )
    with pytest.raises(lib.OpsError, match="only a seat may have one"):
        elections.pool_to_refill(s.args, s.ops, SEAT)
    assert not elections.can_return_its_principal(s.args, s.ops, SEAT, [SEAT])
    assert not goes_on(s, lambda: back(s))


def test_the_answer_is_given_within_a_run_that_holds_the_journal(seat):
    s = seat
    emptied(s)
    with s.ops.journal.lock(OWNER):
        assert elections.can_return_its_principal(s.args, s.ops, SEAT, [SEAT])
    assert ops.Journal.held_here == set()


def test_a_planned_principal_whose_request_may_be_out_counts_as_funded(seat):
    s = seat
    other = "-1:" + "bb" * 32
    pools = json.loads(pools_file(s))
    pools["ext-02"] = {"pool": other}
    (s.ceremony / "pools.json").write_text(json.dumps(pools))
    s.chain.accounts[other] = dict(s.chain.account(s.pool), balance=NANO)
    account, unit = s.pool.split(":")[1], elections.seat_unit(s.args)

    def funded() -> set:
        return elections.other_funded_seats(s.ops, s.ceremony, account, unit)

    assert funded() == set()
    plan = dict(s.lines(f"principal-{SEAT}")[0], name="ext-02", owner_wallet="ext-02")
    plan["order_args"] = dict(plan["order_args"], pool="ext-02")
    s.journal.append("principal-ext-02", dict(plan, destination=other))
    assert funded() == set()
    # A run stopped after the tool wrote the request and before the journal line:
    # the request may be in the owner's hands.
    directory = s.ceremony / "owner-requests" / "principal-ext-02" / "g1"
    directory.mkdir(parents=True)
    assert funded() == set()
    (directory / "request").mkdir()
    assert funded() == {"bb" * 32}


def test_a_request_that_is_out_counts_for_nobody_even_when_its_directory_is_gone(seat):
    s = seat
    emptied(s)
    waits(lambda: back(s))
    directory = s.generation(RETURN)
    directory.rename(directory.with_name("carried-away"))
    why = s.orders.standing(RETURN, OWNER)
    assert why == f"operation {RETURN} is prepared: its own command says what became of its request"
    assert not elections.can_return_its_principal(s.args, s.ops, SEAT, [SEAT])
    assert not goes_on(s, lambda: back(s))


def test_a_planned_return_counts_only_for_the_amount_the_pool_lacks(seat, monkeypatch):
    s = seat
    emptied(s)
    stopped("planned")(s, monkeypatch)
    assert elections.can_return_its_principal(s.args, s.ops, SEAT, [SEAT])
    funded_meanwhile(s)
    assert not elections.can_return_its_principal(s.args, s.ops, SEAT, [SEAT])
    assert not goes_on(s, lambda: back(s))
