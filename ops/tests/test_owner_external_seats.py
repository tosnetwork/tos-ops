"""External seats whose pool owner signs on an offline machine: recorded before they
join a running network, paid by another wallet than the bootstrap wallet, onboarded,
and taken back from an operator that is gone."""

import argparse
import json
import re

import fakechain
import pytest
import tos_bundle as tb
import tos_lib as lib
from offline_owner import OWNER, SEAT
from ops_support import profile_fixture
from test_elections import (  # noqa: F401 (the fixtures)
    boarding,
    elections,
    pinned_tos,
)
from test_join import set_ends
from test_onefile_submission import coordinator as coordinator_tool
from test_operator_onboarding import planned_profile
from test_owner_transfers import MASTER, Payer
from test_owner_withdrawals import PoolSeat
from test_staged_funding import ELECTION_1, set_elector

NANO = 10**9
ops = elections.ops
PROFILE = planned_profile(4)
AMOUNTS = lib.pool_amounts(PROFILE, team=False)
TEAM, PEER = "aa" * 32, "bb" * 32
FUND, FUND_SECOND = f"fund-owner-{SEAT}", f"fund-second-{SEAT}"
PRINCIPAL, SECOND = f"principal-{SEAT}", f"principal2-{SEAT}"
STAKE = profile_fixture()["elections"]["stake_tos"] * NANO


class ExternalSeat(Payer):
    """The seat of test_owner_transfers.py as one that joined after genesis, with a
    chain on which every order of its owner has its effect."""

    def __init__(self, base, root, monkeypatch):
        super().__init__(base, root, monkeypatch)
        self.join()
        # The wallets of an earlier epoch, without which the seat is not counted.
        self.earlier(True)
        # This chain makes no blocks by itself to wait for.
        self.ops.wait_blocks = lambda count: None
        # The pool is not deployed and the owner holds nothing yet.
        self.chain.accounts.pop(self.pool, None)
        self.chain.account(OWNER).update(state="uninitialized", balance=0)

    def join(self, standby=False) -> None:
        own = self.pool.split(":")[1]
        for name in ("genesis-records.json", "genesis-set.json"):
            (self.ceremony / name).write_text(json.dumps([{"validator_id": TEAM}]))
        (self.ceremony / lib.JOINED_RECORDS_FILE).write_text(
            json.dumps([{"validator_id": own}, {"validator_id": PEER}])
        )
        if standby:
            (self.ceremony / elections.STANDBY_SET_FILE).write_text(
                json.dumps([{"validator_id": own}])
            )
        for account in (TEAM, PEER):
            self.chain.account(f"-1:{account}").update(state="active")
        set_elector({"chain": self.chain})
        set_ends({"chain": self.chain}, self.chain.now + 100_000)

    def earlier(self, recorded) -> None:
        path = self.ceremony / elections.HISTORY_FILE
        path.unlink(missing_ok=True)
        if recorded:
            path.write_text(json.dumps({"epochs": [{"op-old": "-1:" + "f0" * 32}]}))

    balance = PoolSeat.balance
    roles = PoolSeat.roles
    effect = PoolSeat.effect

    def runner(self, command, **options):
        if "submit" in command and "--no-broadcast" not in command:
            self.edit(lambda state: PoolSeat.cap(self, state))
        return super().runner(command, **options)

    def apply(self) -> None:
        state = self.state()
        for digest in state["sent"][self.applied :]:
            self.applied += 1
            request = state["requests"][digest]
            (key, body), owner = next(iter(request["order"].items())), self.chain.account(OWNER)
            owner["state"] = "active"
            state["wallet"]["nonce"] += 1
            if key in ("withdraw", "change_operator"):
                self.effect(request)
                continue
            owner["balance"] -= NANO // 20 + body["amount_nanotos"]
            if key == "deploy_pool":
                self.deploy_pool(self.operator)
            self.chain.account(self.pool)["balance"] += body["amount_nanotos"]
        self.state_path.write_text(json.dumps(state))

    def paid_by_another_wallet(self, nanotos) -> None:
        """What a transfer of a wallet that is not the bootstrap wallet does."""
        self.chain.emit(MASTER, OWNER, nanotos, False, None)
        self.chain.settle_all()

    def onboard(self, **fields):
        given = dict(no_host=True, team_operator_run=False, host=None, ssh_key=None)
        return elections.onboard_external(
            self.namespace(**dict(given, **fields)), self.ops, 2, PROFILE
        )

    def second_unit(self, **fields):
        return elections.second_unit(self.namespace(**fields), self.ops, 2, PROFILE)

    def vacate(self, now):
        args = self.namespace(reason=None)
        return elections.vacate(args, self.ops, 2, clock=lambda: now)


@pytest.fixture
def external(boarding, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("VAULT_URL", "file:///nowhere?master_key=never")
    return ExternalSeat(boarding, tmp_path, monkeypatch)


def operator_is_ready(s) -> None:
    s.chain.account(s.operator).update(state="active", code=fakechain.WALLET_CODE)


def onboarded(s, **fields) -> dict:
    with pytest.raises(elections.WaitingForOperator):
        s.finish(lambda: s.onboard(**fields))
    operator_is_ready(s)
    return s.onboard(**fields)


def refused(s, message, call) -> None:
    asked, files, signed = s.actions(), s.journal_files(), list(s.signed)
    with pytest.raises(lib.OpsError, match=message):
        call()
    assert (s.actions(), s.journal_files(), s.signed) == (asked, files, signed)


# ---------------------------------------------------------------- onboarding


def test_an_external_seat_is_onboarded_with_an_offline_owner_from_the_bootstrap_wallet(external):
    s = external
    result = onboarded(s)
    assert result["owner"] == OWNER and result["coordinator_steps"] == "settled"
    assert s.journal.record(FUND)["wallet"] == ops.BOOTSTRAP_WALLET
    assert s.journal.record(PRINCIPAL)["signer"] == ops.OFFLINE_SIGNER
    assert {to for _, to, *_ in s.signed} == {s.operator, OWNER}
    assert not elections.pool_owner_paths(s.ceremony, SEAT)["key"].exists()


def test_an_external_seat_is_onboarded_with_money_another_wallet_paid(external):
    s = external
    s.paid_by_another_wallet(AMOUNTS["owner_funding"])
    onboarded(s, owner_funded=True)
    # The bootstrap wallet paid the operator's fee money and nothing else.
    assert [(key, to) for key, to, *_ in s.signed] == [("main-wallet.pk", s.operator)]
    record = s.journal.record(FUND)
    assert record["kind"] == ops.OWNER_FUNDED_KIND and record["state"] == "settled"
    assert record["wallet"] == record["destination"] == OWNER
    assert record["value"] == AMOUNTS["owner_funding"]
    assert record["evidence"]["observed_nanotos"] == AMOUNTS["owner_funding"]
    assert set(record[ops.OWNER_IDENTITY_CHECK_FIELD]) == set(ops.OWNER_IDENTITY_CHECK_HASHES)
    seat = elections.owner_seat_record(s.ceremony, SEAT)
    assert not ops.first_payment_is_due(s.ceremony, seat)
    # A rerun, with the option or without it, pays nothing and records nothing.
    files, signed = s.journal_files(), list(s.signed)
    s.onboard(owner_funded=True)
    s.onboard()
    assert (s.journal_files(), s.signed) == (files, signed)


@pytest.mark.parametrize("short", [1, AMOUNTS["owner_funding"]])
def test_money_that_is_not_there_is_not_recorded(external, short):
    s = external
    if AMOUNTS["owner_funding"] > short:
        s.paid_by_another_wallet(AMOUNTS["owner_funding"] - short)
    with pytest.raises(lib.OpsError, match="--owner-funded: .* less than the"):
        s.onboard(owner_funded=True)
    assert s.journal.record(FUND) is None and s.actions() == []
    assert ops.first_payment_is_due(s.ceremony, elections.owner_seat_record(s.ceremony, SEAT))


def test_the_second_unit_may_come_from_another_wallet_too(external):
    s = external
    s.paid_by_another_wallet(AMOUNTS["owner_funding"])
    onboarded(s, owner_funded=True)
    account = s.pool.split(":")[1]
    set_elector({"chain": s.chain}, past_members={account: (STAKE, False)})
    signed = list(s.signed)
    with pytest.raises(lib.OpsError, match=f"less than the .* of {FUND_SECOND}"):
        s.second_unit(owner_funded=True)
    assert s.journal.record(FUND_SECOND) is None
    # What it asks for covers what the payment's arrival costs the owner.
    with pytest.raises(lib.OpsError) as asked:
        s.second_unit(owner_funded=True)
    missing = re.search(r": (\d+)\.(\d{9}) TOS are missing", str(asked.value))
    needed = (
        AMOUNTS["second_unit"]
        + elections.OWNER_MESSAGE_NANOTOS
        + 2 * (ops.FEE_ALLOWANCE_NANOTOS // 10)
    )
    exact = needed - s.balance(OWNER)
    assert int("".join(missing.groups())) == exact + ops.FEE_ALLOWANCE_NANOTOS // 10
    # The deposit alone would leave nothing for the message of a withdrawal.
    short = AMOUNTS["second_unit"] + NANO // 5 - s.balance(OWNER)
    s.paid_by_another_wallet(short)
    with pytest.raises(lib.OpsError, match=f"less than the .* of {FUND_SECOND}"):
        s.second_unit(owner_funded=True)
    s.paid_by_another_wallet(AMOUNTS["second_unit"] - short)
    s.finish(lambda: s.second_unit(owner_funded=True))
    assert s.signed == signed
    assert s.journal.record(FUND_SECOND)["kind"] == ops.OWNER_FUNDED_KIND
    assert s.journal.record(SECOND)["state"] == "settled"


@pytest.mark.parametrize("state", ["planned", "signed", "broadcast"])
def test_an_open_payment_of_the_bootstrap_wallet_is_not_passed_over(external, state):
    s = external
    # The operator's fee money is settled, the owner's funding not recorded yet.
    with pytest.raises(lib.OpsError, match="less than the"):
        s.onboard(owner_funded=True)
    s.paid_by_another_wallet(AMOUNTS["owner_funding"])
    plan = elections.bootstrap_fund_plan(OWNER, AMOUNTS["owner_funding"], FUND)
    s.journal.append(FUND, dict(plan, state=state))
    signed = list(s.signed)
    with pytest.raises(lib.OpsError, match=f"bootstrap wallet's payment and is {state}"):
        s.onboard(owner_funded=True)
    assert s.signed == signed
    assert s.journal.record(FUND)["state"] == state


def test_a_payment_recorded_meanwhile_is_not_overwritten(external, monkeypatch):
    s = external
    s.paid_by_another_wallet(AMOUNTS["owner_funding"])
    with pytest.raises(elections.owner_orders.OwnerWaiting):
        s.onboard(owner_funded=True)
    s.journal.path(FUND).unlink()
    plan = elections.bootstrap_fund_plan(OWNER, AMOUNTS["owner_funding"], FUND)
    network = s.ops.check_network

    def another_run():
        network()
        s.journal.append(FUND, dict(plan, state="planned"))

    monkeypatch.setattr(s.ops, "check_network", another_run)
    steps = elections.journal_steps(s.args, s.ops, SEAT, PROFILE)
    with pytest.raises(lib.OpsError, match=f"{FUND} is fund and planned by now"):
        elections.observe_owner_funding(s.ops, SEAT, OWNER, FUND, AMOUNTS["owner_funding"], steps)
    assert s.journal.record(FUND)["kind"] == "fund"


def test_the_team_pools_factor_is_no_condition_of_an_external_seat(external):
    s = external
    s.paid_by_another_wallet(AMOUNTS["owner_funding"])
    with pytest.MonkeyPatch.context() as m:
        m.setattr(
            elections,
            "team_operator_run_factors",
            lambda profile: pytest.fail("a condition of the team's pool"),
        )
        onboarded(s, owner_funded=True)


def test_an_owner_whose_address_is_not_established_is_not_recorded_as_funded(external):
    s = external
    s.paid_by_another_wallet(AMOUNTS["owner_funding"])
    (s.ceremony / ops.OWNER_IDENTITY_CHECKS_FILE).unlink()
    steps = elections.journal_steps(s.args, s.ops, SEAT, PROFILE)
    with pytest.raises(lib.OpsError, match="offline owner and is not paid"):
        elections.observe_owner_funding(s.ops, SEAT, OWNER, FUND, AMOUNTS["owner_funding"], steps)
    assert s.journal.record(FUND) is None


@pytest.mark.parametrize(
    "fields",
    [
        {"wallet": "0:" + "d1" * 32},
        {"destination": "0:" + "d1" * 32},
        {"evidence": {}},
        {"state": "planned"},
        {"owner_identity_check": None},
    ],
)
def test_only_a_whole_record_of_seen_money_ends_the_first_payment(external, fields):
    s = external
    s.paid_by_another_wallet(AMOUNTS["owner_funding"])
    with pytest.raises(elections.owner_orders.OwnerWaiting):
        s.onboard(owner_funded=True)
    seat = elections.owner_seat_record(s.ceremony, SEAT)
    assert not ops.first_payment_is_due(s.ceremony, seat)
    s.journal.append(FUND, {"state": "settled", **fields})
    assert ops.first_payment_is_due(s.ceremony, seat)


def test_another_amount_under_the_name_of_a_funding_is_not_taken_as_it(external):
    s = external
    s.paid_by_another_wallet(AMOUNTS["owner_funding"])
    with pytest.raises(elections.owner_orders.OwnerWaiting):
        s.onboard(owner_funded=True)
    # The order that is out is signed: nothing of it is sent on such a record.
    s.sign(f"deploy-pool-{SEAT}")
    s.journal.append(FUND, {"state": "settled", "value": 1})
    with pytest.raises(lib.OpsError, match="is not the step its name says"):
        s.onboard(owner_funded=True)
    assert s.sent() == []


def test_a_seat_whose_key_is_held_here_is_not_owner_funded(boarding):  # noqa: F811
    b = boarding
    args = argparse.Namespace(**dict(vars(b["args"]), name="node-1", owner_funded=True))
    with pytest.raises(lib.OpsError, match="take no option of the owner's tool .owner_funded."):
        elections.second_unit(args, b["ops"], 2, PROFILE)


def test_the_options_reach_their_commands(external, monkeypatch):
    seen = {}
    monkeypatch.setattr(elections, "operations_for", lambda *a: external.ops)
    for name in ("onboard_external", "second_unit", "vacate"):
        monkeypatch.setattr(elections, name, lambda args, *rest: seen.update(vars(args)))
    common = ["--ceremony", "c", "--tos-root", "t", "--fift", "f", "--rpc", "http://a"]
    common += ["--confirm-rpc", "http://b", "--name", SEAT, "--owner-tosctl", "/x"]
    for argv in (["onboard", "--no-host", "--owner-funded"], ["second-unit", "--owner-funded"]):
        seen.clear()
        assert elections.main([argv[0], *common, *argv[1:]]) == 0
        assert seen["owner_funded"] is True and seen["owner_tosctl"] == "/x"
    seen.clear()
    assert elections.main(["vacate", *common]) == 0
    assert seen["owner_tosctl"] == "/x"


def until_principal(s) -> None:
    """Onboarding up to the deployed pool: the principal's request is the next step."""
    with pytest.raises(elections.owner_orders.OwnerWaiting):
        s.onboard()
    s.sign(f"deploy-pool-{SEAT}")
    with pytest.MonkeyPatch.context() as m:
        m.setattr(elections, "send_principal", lambda *a, **k: (_ for _ in ()).throw(StopHere()))
        with pytest.raises(StopHere):
            s.onboard()


class StopHere(Exception):
    pass


def test_only_the_main_network_needs_no_record_of_earlier_epochs(external):
    s = external
    s.earlier(False)
    until_principal(s)
    standing = lambda: elections.offline_onboarding_standing(s.args, s.ops, SEAT, profile=PROFILE)  # noqa: E731
    assert "records no earlier epochs" in standing().held_back
    s.ops.global_id = s.chain.global_id = lib.MAINNET_GLOBAL_ID
    assert standing().proceeds and standing().step == PRINCIPAL


# ---------------------------------------------------------------- recording before joining


def registration(s, **fields):
    given = dict(operator=s.operator, quantum_owner=OWNER, owner_wallet=SEAT)
    return elections.stake_pool(s.namespace(**dict(given, **fields)), 2)


def test_a_seat_is_recorded_before_it_joins_and_gets_nothing_until_then(external):
    s = external
    (s.ceremony / lib.JOINED_RECORDS_FILE).unlink()
    assert registration(s)["pool"] == s.pool
    refused(s, "is not a validator id in the genesis records", s.onboard)
    with pytest.raises(lib.OpsError, match=f"{SEAT} has not joined the network"):
        elections.bootstrap_may_pay(s.ceremony, s.pool)
    registry = s.ceremony / "genesis-records.json"
    text = registry.read_text()
    registry.unlink()
    with pytest.raises(lib.OpsError, match="cannot be told; nothing was paid"):
        elections.bootstrap_may_pay(s.ceremony, s.pool)
    registry.write_text(text)
    s.join()
    with pytest.raises(elections.owner_orders.OwnerWaiting):
        s.onboard()


def test_a_standby_pool_has_no_offline_owner(external):
    s = external
    s.join(standby=True)
    message = "is a standby pool: only a seat may have one"
    refused(s, message, lambda: registration(s))
    refused(s, message, s.onboard)
    refused(s, message, lambda: s.vacate(ELECTION_1))


def test_no_new_owner_key_is_made_on_the_running_main_network(tmp_path, pinned_tos):  # noqa: F811
    ceremony = tmp_path / "ceremony"
    (ceremony / "secret").mkdir(parents=True, mode=0o700)
    ceremony.chmod(0o700)
    args = argparse.Namespace(ceremony=str(ceremony), tos_root=str(pinned_tos), fift="fift")

    class Ran(Exception):
        pass

    def generator(*a, **k):
        raise Ran

    def make(global_id):
        elections.ensure_pool_owner(args, "ext-01", global_id, [], run=generator)

    with pytest.raises(Ran):
        make(lib.MAINNET_GLOBAL_ID)  # the team's own pool, before genesis
    (ceremony / lib.GENESIS_FILE).write_text("{}")
    with pytest.raises(lib.OpsError, match="no owner key is made here for ext-01"):
        make(lib.MAINNET_GLOBAL_ID)
    with pytest.raises(Ran):
        make(2)
    (ceremony / lib.GENESIS_FILE).write_text(json.dumps({"global_id": lib.MAINNET_GLOBAL_ID}))
    with pytest.raises(lib.OpsError, match="is of the network 1, the profile of 2"):
        make(2)
    # A key that exists is still read: the pool it owns must be emptied with it.
    elections.pool_owner_paths(ceremony, "ext-01")["key"].write_bytes(b"k" * 32)
    with pytest.raises(lib.OpsError, match="no owner key is made here for ext-01"):
        make(lib.MAINNET_GLOBAL_ID)  # of no recorded pool: it would be a new one
    elections.record_pool(ceremony, "ext-01", pool="-1:" + "ab" * 32)
    with pytest.raises(Ran):
        make(lib.MAINNET_GLOBAL_ID)


# ---------------------------------------------------------------- the operator is gone


def elect(s, participants=(), election=ELECTION_1) -> None:
    amounts = {account: STAKE for account in participants}
    set_elector({"chain": s.chain}, elect={"election_id": election, "participants": amounts})


def vacant_seat(s) -> str:
    """Onboarded, with a fee wallet, and without a stake in the open election."""
    onboarded(s)
    fee = s.active_fee_wallet()
    elect(s)
    return fee


def test_a_seat_with_an_offline_owner_is_vacated_by_the_fee_wallet_and_the_owner(external):
    s = external
    fee = vacant_seat(s)
    account, now = s.pool.split(":")[1], ELECTION_1 - 9000
    result = s.finish(lambda: s.vacate(now))
    take = f"vacate-take-{SEAT}-{ELECTION_1}"
    assert s.sent()[-2:] == [take, f"vacate-withdraw-{SEAT}-1"]
    assert s.roles() == (OWNER, fee) and s.balance(s.pool) == NANO
    assert result["state"] == "complete" and result["pool"] == s.pool
    assert account in elections.vacated_validator_ids(s.ceremony)
    # The unit the Elector holds comes back by the fee wallet, then to the owner.
    set_elector({"chain": s.chain}, past_members={account: (STAKE, False)})
    unfreeze = ELECTION_1 + 3600
    early = s.vacate(unfreeze - 1)
    assert early["sent"] == [] and early["principal_recovered"] is False
    checked, current = [], elections.owner_identity_is_current
    with pytest.MonkeyPatch.context() as m:
        m.setattr(
            elections,
            "owner_identity_is_current",
            lambda args, seat: (checked.append(seat.name), current(args, seat))[1],
        )
        late = s.vacate(unfreeze)
    assert late["sent"] == [f"vacate-recover-{SEAT}-1"]
    assert checked == [SEAT]
    recovery = s.journal.record(f"vacate-recover-{SEAT}-1")
    assert recovery["wallet"] == fee and recovery["destination"] == s.pool
    assert s.signed[-1][:2] == ["fee-wallet.pk", s.pool]
    set_elector({"chain": s.chain})
    s.chain.account(s.pool)["balance"] += STAKE
    before = s.balance(OWNER)
    s.finish(lambda: s.vacate(unfreeze + 9))
    assert s.balance(OWNER) > before + STAKE - NANO
    done = s.vacate(unfreeze + 9)
    assert done["sent"] == [] and done["principal_recovered"] is True


def test_a_stake_that_lands_meanwhile_gives_the_role_back(external):
    s = external
    fee = vacant_seat(s)
    account, now = s.pool.split(":")[1], ELECTION_1 - 9000
    take = f"vacate-take-{SEAT}-{ELECTION_1}"
    with pytest.raises(elections.owner_orders.OwnerWaiting):
        s.vacate(now)
    s.sign(take)
    elect(s, [account])
    result = s.finish(lambda: s.vacate(now))
    assert result["state"] == "cancelled"
    assert s.sent()[-2:] == [take, f"vacate-back-{SEAT}-{ELECTION_1}"]
    assert s.roles() == (OWNER, s.operator) != (OWNER, fee)
    assert account not in elections.vacated_validator_ids(s.ceremony)


LATER = ELECTION_1 + 3600


def waiting_takeover(s) -> str:
    with pytest.raises(elections.owner_orders.OwnerWaiting):
        s.vacate(ELECTION_1 - 9000)
    return f"vacate-take-{SEAT}-{ELECTION_1}"


def test_a_seat_that_stakes_in_a_later_election_is_not_taken_over(external):
    s = external
    vacant_seat(s)
    account = s.pool.split(":")[1]
    take = waiting_takeover(s)
    s.sign(take)
    sent = s.sent()
    elect(s, [account], LATER)
    with pytest.raises(lib.OpsError, match=f"has a stake in the later election {LATER}"):
        s.vacate(LATER - 9000)
    assert s.sent() == sent and s.roles() == (OWNER, s.operator)


def test_no_takeover_is_handed_out_for_a_seat_that_staked_later(external, capsys):
    s = external
    vacant_seat(s)
    waiting_takeover(s)
    elect(s, [s.pool.split(":")[1]], LATER)
    capsys.readouterr()
    with pytest.raises(lib.OpsError, match="do not sign it"):
        s.vacate(LATER - 9000)
    assert "The owner carries" not in capsys.readouterr().out


def tool_time(s, monkeypatch) -> int:
    """The time of the owner's tool, now also this side's: the margins here are exact."""
    now = s.state()["now"]
    monkeypatch.setattr(s.ops, "clock", lambda: now)
    return now


def test_a_deposit_request_ends_before_the_next_election_may_open(external, monkeypatch, capsys):
    s = external
    s.join()
    until_principal(s)
    step, now = f"principal-{SEAT}", tool_time(s, monkeypatch)
    opens = {"gap": 32_768, "closes": now + 90_000}
    monkeypatch.setattr(elections, "next_election", lambda *a: dict(opens, opens=now + 1500))
    with pytest.raises(elections.WaitingForSeats, match="could still run 360 s into the next"):
        s.onboard()
    assert s.journal.record(step) is None
    with pytest.raises(elections.owner_orders.OwnerWaiting):
        s.onboard(valid_for=1000)
    # Unsigned, it is handed out again under the same condition.
    until = s.journal.record(step)["deadline"]
    capsys.readouterr()
    monkeypatch.setattr(elections, "next_election", lambda *a: dict(opens, opens=until - 1))
    with pytest.raises(elections.WaitingForSeats, match="could still run 1 s into the next"):
        s.onboard()
    assert "The owner carries" not in capsys.readouterr().out
    monkeypatch.setattr(elections, "next_election", lambda *a: dict(opens, opens=now + 1500))
    # Signed, it is sent only while its own deadline comes before the opening.
    s.sign(step)
    until = s.journal.record(step)["deadline"]
    monkeypatch.setattr(elections, "next_election", lambda *a: dict(opens, opens=until - 1))
    sent = s.sent()
    with pytest.raises(elections.WaitingForSeats, match="could still run 1 s into the next"):
        s.onboard()
    assert s.sent() == sent


def test_a_deposit_that_took_long_to_prepare_is_not_handed_out(external, monkeypatch, capsys):
    s = external
    s.join()
    until_principal(s)
    now = tool_time(s, monkeypatch)
    opens = {"gap": 32_768, "closes": now + 90_000, "opens": now + 1500}
    monkeypatch.setattr(elections, "next_election", lambda *a: dict(opens))
    # The tool reads the time of the chain minutes after this side's estimate.
    s.edit(lambda state: state.update(now=state["now"] + 700))
    capsys.readouterr()
    with pytest.raises(elections.WaitingForSeats, match="into the next"):
        s.onboard(valid_for=900)
    assert "The owner carries" not in capsys.readouterr().out
    assert s.journal.record(f"principal-{SEAT}")["deadline"] > now + 1500


def test_a_vacated_seat_keeps_no_second_unit_reserved(external, monkeypatch):
    s = external
    vacant_seat(s)
    s.paid_by_another_wallet(AMOUNTS["second_unit"] + 2 * NANO)
    account = s.pool.split(":")[1]
    set_elector({"chain": s.chain}, past_members={account: (STAKE, False)})
    with pytest.MonkeyPatch.context() as m:
        m.setattr(
            elections, "offline_owner_order", lambda *a, **k: (_ for _ in ()).throw(StopHere())
        )
        m.setattr(elections, "joined_seat_may_be_funded", lambda *a, **k: None)
        with pytest.raises(StopHere):
            s.second_unit(owner_funded=True)
    reserved = lambda: elections.reserved_second_unit(s.args, s.ops, SEAT)  # noqa: E731
    assert reserved() == AMOUNTS["second_unit"]
    elect(s)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(elections, "waits_for_its_second_unit", lambda *a: False)
        s.finish(lambda: s.vacate(ELECTION_1 - 9000))
    assert reserved() == 0
    # A deposit that is out may still run.
    s.journal.append(SECOND, {"kind": "principal", "state": "prepared"})
    assert reserved() == AMOUNTS["second_unit"]


def test_an_unfinished_recovery_comes_before_the_next_withdrawal(external):
    s = external
    fee = vacant_seat(s)
    s.finish(lambda: s.vacate(ELECTION_1 - 9000))
    recover = f"vacate-recover-{SEAT}-1"
    record = {"kind": "recover-stake", "wallet": fee, "destination": s.pool, "name": SEAT}
    s.journal.append(recover, dict(record, state="broadcast"))
    s.chain.account(s.pool)["balance"] += STAKE
    with pytest.raises(ops.OperationRefused):
        s.vacate(ELECTION_1 - 8000)
    assert s.journal.record(f"vacate-withdraw-{SEAT}-2") is None


def test_a_vacancy_without_an_order_ends_when_the_seat_staked_later(external, monkeypatch):
    s = external
    vacant_seat(s)
    account = s.pool.split(":")[1]
    with monkeypatch.context() as m:
        m.setattr(elections, "offline_owner_order", lambda *a, **k: (_ for _ in ()).throw(StopHere))
        with pytest.raises(StopHere):
            s.vacate(ELECTION_1 - 9000)
    elect(s, [account], LATER)
    assert s.vacate(LATER - 9000)["state"] == "cancelled"
    assert s.roles() == (OWNER, s.operator)


def test_a_stake_in_a_later_election_gives_the_role_back(external, monkeypatch):
    s = external
    vacant_seat(s)
    account = s.pool.split(":")[1]
    take = waiting_takeover(s)
    s.sign(take)
    with monkeypatch.context() as m:
        m.setattr(elections, "pool_staked_in", lambda *a: (_ for _ in ()).throw(StopHere))
        with pytest.raises(StopHere):
            s.vacate(ELECTION_1 - 9000)
    elect(s, [account], LATER)
    assert s.finish(lambda: s.vacate(LATER - 9000))["state"] == "cancelled"
    assert s.roles() == (OWNER, s.operator)


def test_a_vacancy_is_not_cancelled_before_the_role_is_back(external, monkeypatch):
    s = external
    fee = vacant_seat(s)
    account, now = s.pool.split(":")[1], ELECTION_1 - 9000
    s.sign(waiting_takeover(s))
    elect(s, [account])
    with pytest.raises(elections.owner_orders.OwnerWaiting):
        s.vacate(now)
    s.sign(f"vacate-back-{SEAT}-{ELECTION_1}")
    with monkeypatch.context() as m:
        m.setattr(elections, "role_holder", lambda *a: fee)
        with pytest.raises(lib.OpsError, match="the vacancy is not cancelled"):
            s.vacate(now)
    assert s.vacate(now)["state"] == "cancelled"


def test_an_open_stake_is_not_recovered_principal(external):
    s = external
    vacant_seat(s)
    account = s.pool.split(":")[1]
    s.finish(lambda: s.vacate(ELECTION_1 - 9000))
    elect(s, [account], LATER)
    held = s.vacate(LATER - 9000)
    assert held["sent"] == [] and held["open_stake_nanotos"] == STAKE
    assert held["principal_recovered"] is False
    elect(s, [], LATER)
    assert s.vacate(LATER - 9000)["principal_recovered"] is True


def test_no_vacancy_is_recorded_over_another_order_of_the_owner(external):
    s = external
    vacant_seat(s)
    order = {"kind": "owner-withdraw", "wallet": OWNER, "name": SEAT, "signer": ops.OFFLINE_SIGNER}
    s.journal.append("return-principal-1", dict(order, state="planned"))
    message = "operation return-principal-1 of the owner .* is unfinished"
    refused(s, message, lambda: s.vacate(ELECTION_1 - 9000))
    assert not (s.ceremony / elections.VACANCIES_FILE).exists()


def test_what_became_of_a_role_change_is_recorded_before_any_condition(external):
    s = external
    vacant_seat(s)
    take = f"vacate-take-{SEAT}-{ELECTION_1}"
    with pytest.raises(elections.owner_orders.OwnerWaiting):
        s.vacate(ELECTION_1 - 9000)
    assert elections.open_vacancy_orders(s.journal, SEAT) == [take]
    assert elections.open_vacancy_orders(s.journal, "node") == []
    s.sign(take)
    digest = s.view(take).current.request_hash

    def ran(state):
        state["requests"][digest]["fate"] = "confirmed"
        state["sent"].append(digest)

    s.edit(ran)
    s.apply()
    with pytest.MonkeyPatch.context() as m:
        m.setattr(elections, "elector_state", lambda *a: pytest.fail("a condition came first"))
        m.setattr(
            elections,
            "fee_wallet_is_active",
            lambda *a: (_ for _ in ()).throw(lib.OpsError("the fee wallet is not active")),
        )
        with pytest.raises(lib.OpsError, match="not active"):
            s.vacate(ELECTION_1 - 9000)
    assert s.journal.record(take)["state"] == "settled"


def test_no_role_moves_to_a_fee_wallet_that_is_not_active(external):
    s = external
    onboarded(s)
    s.fee_wallet()
    elect(s)
    refused(s, "the fee wallet .* is not active yet", lambda: s.vacate(ELECTION_1 - 9000))
    assert not (s.ceremony / elections.VACANCIES_FILE).exists()


def test_a_recovery_that_cannot_go_out_is_not_recorded(external):
    s = external
    onboarded(s)
    fee = s.active_fee_wallet()
    args = s.namespace()
    body = elections.recover_stake_body(args, s.ceremony)

    def no() -> None:
        raise lib.OpsError("cannot pay for the recovery")

    with pytest.raises(lib.OpsError, match="cannot pay for the recovery"):
        elections.fee_wallet_recovers(
            args, s.ops, 2, SEAT, f"vacate-recover-{SEAT}-1", s.pool, fee, body, no
        )
    assert s.journal.record(f"vacate-recover-{SEAT}-1") is None


def test_a_recovery_settles_when_the_answer_of_the_elector_is_back(external, monkeypatch):
    s = external
    onboarded(s)
    fee = s.active_fee_wallet()
    args, step = s.namespace(), f"vacate-recover-{SEAT}-1"
    body = elections.recover_stake_body(args, s.ceremony)
    find, seen = s.ops.find_delivery, []
    s.ops.find_delivery = lambda *a: seen.append(find(*a)) or seen[-1]
    elections.fee_wallet_recovers(args, s.ops, 2, SEAT, step, s.pool, fee, body, lambda: None)
    record = s.journal.record(step)
    assert record["evidence"]["answer"] == "recovered"
    at = record["evidence"]["destination_tx"]
    pool_tx = next(tx for tx in seen if tx and tx["hash"] == at)

    def read(changed=lambda to, tx: tx, tx=pool_tx):
        s.ops.find_delivery = lambda to, *a: changed(to, find(to, *a))
        return s.ops.check_recovery(record, tx, {})

    for missing in (elections.ELECTOR, s.pool):
        state, evidence = read(lambda to, tx, gone=missing: None if to == gone else tx)
        assert state == "pending" and f"not reached {missing}" in evidence["reason"]
    assert read(tx=dict(pool_tx, out=[]))[0] == "failed"
    # The answer came and did not stay.
    lost = read(lambda to, tx: dict(tx, credit=5) if to == s.pool else tx)
    assert lost[0] == "failed" and "did not stay" in lost[1]["reason"]
    # An answer without a stake.
    monkeypatch.setattr(ops, "out_message_op", lambda *a: 0xFFFFFFFE)
    assert read()[1]["answer"] == "nothing to recover"
    for op in (None, 0x12345678):
        monkeypatch.setattr(ops, "out_message_op", lambda *a, op=op: op)
        with pytest.raises(ops.Unknown, match="is not understood"):
            read()


def test_a_seat_that_waits_for_the_coordinators_money_is_not_vacant(external):
    s = external
    onboarded(s)
    s.active_fee_wallet()
    account, now = s.pool.split(":")[1], ELECTION_1 - 9000
    message = "waits for principal that the coordinator has not supplied"
    # Its first unit is frozen and the second was not sent.
    elected = {"election_id": LATER, "participants": {}}
    set_elector({"chain": s.chain}, elect=elected, past_members={account: (STAKE, False)})
    refused(s, message, lambda: s.vacate(now))
    # Another operation that has the name of the second unit's.
    other = {"kind": "fund", "wallet": MASTER, "destination": MASTER, "value": 1, "name": SEAT}
    s.journal.append(SECOND, dict(other, state="settled"))
    refused(s, message, lambda: s.vacate(now))
    # Both were supplied, and the one that is free was taken back.
    with pytest.MonkeyPatch.context() as m:
        m.setattr(elections, "waits_for_its_second_unit", lambda *a: False)
        close = elections.elector_state(s.ops)["open"]["elect_close"]
        m.setattr(
            elections,
            "_elector_holdings",
            lambda *a: {
                "credit_nanotos": 0,
                "open_nanotos": 0,
                "frozen": [{"stake_nanotos": STAKE, "unfreeze_at": close + 1}],
            },
        )
        s.chain.account(s.pool)["balance"] = NANO
        refused(s, message, lambda: s.vacate(now))
        seats = elections.participants(s.namespace(), s.ops, clock=lambda: now)
        assert SEAT in seats["seats_waiting_for_principal"]
        assert SEAT not in seats["seats_without_stake"]
    # Its first principal has not reached the pool.
    elect(s)
    s.chain.account(s.pool)["balance"] = NANO
    refused(s, message, lambda: s.vacate(now))
    assert not (s.ceremony / elections.VACANCIES_FILE).exists()


def test_a_payment_that_is_under_way_is_not_asked_for_again(external):
    s = external
    order = {"kind": "owner-fund", "wallet": "0:" + "e7" * 32, "destination": OWNER, "value": 1}
    s.journal.append("first-money", dict(order, state="broadcast"))
    with pytest.raises(lib.OpsError, match="first-money of .* is unfinished .*Pay nothing more"):
        s.onboard(owner_funded=True)


def test_only_the_orders_that_vacate_names_are_its_own(external):
    s = external
    onboarded(s)
    order = {"wallet": OWNER, "name": SEAT, "signer": ops.OFFLINE_SIGNER, "state": "planned"}
    s.journal.append("vacate-refund", dict(order, kind="owner-fund", order="transfer"))
    s.journal.append("vacate-take-x-7", dict(order, kind="owner-fund", order="transfer"))
    s.journal.append("vacate-withdraw-x-1", dict(order, kind="withdraw", order="withdraw"))
    assert elections.open_vacancy_orders(s.journal, SEAT) == ["vacate-withdraw-x-1"]


def test_a_balance_without_a_transaction_asks_for_no_second_payment(external):
    s = external
    s.paid_by_another_wallet(AMOUNTS["owner_funding"])
    s.ops.holdings = lambda owner: (None, AMOUNTS["owner_funding"])
    with pytest.raises(lib.OpsError, match="pay nothing more"):
        s.onboard(owner_funded=True)


def test_a_refused_registration_reserves_no_operator_wallet(external, monkeypatch):
    s = external
    monkeypatch.setattr(lib, "MAINNET_GLOBAL_ID", 2)
    (s.ceremony / lib.GENESIS_FILE).write_text(json.dumps({"global_id": 2}))
    args = s.namespace(name="ext-07", operator="-1:" + "7e" * 32)
    args.quantum_owner = args.owner_wallet = None
    refused(s, "no owner key is made here for ext-07", lambda: elections.stake_pool(args, 2))
    assert "7e" * 32 not in (s.ceremony / lib.WALLETS_FILE).read_text()


def test_a_refused_recovery_is_not_paid_for_again(external):
    s = external
    vacant_seat(s)
    account = s.pool.split(":")[1]
    s.finish(lambda: s.vacate(ELECTION_1 - 9000))
    set_elector({"chain": s.chain}, past_members={account: (STAKE, False)})
    unfreeze = ELECTION_1 + 3600
    with pytest.MonkeyPatch.context() as m:
        m.setattr(ops, "out_message_op", lambda *a: ops.ELECTOR_REFUSES)
        assert s.vacate(unfreeze)["sent"] == [f"vacate-recover-{SEAT}-1"]
    s.chain.account(s.pool)["balance"] = NANO
    again = s.vacate(unfreeze + 9)
    assert again["sent"] == [] and again["principal_recovered"] is False
    set_elector({"chain": s.chain}, credits={account: STAKE})
    assert s.vacate(unfreeze + 99)["sent"] == [f"vacate-recover-{SEAT}-2"]


def test_no_vacancy_is_recorded_without_the_owners_tool(external):
    s = external
    vacant_seat(s)
    args = s.namespace(reason=None, owner_tosctl=None)
    with pytest.raises(lib.OpsError, match="--owner-tosctl PATH"):
        elections.vacate(args, s.ops, 2, clock=lambda: ELECTION_1 - 9000)
    args = s.namespace(reason=None, owner_tosctl=str(s.ceremony / "nowhere"))
    with pytest.raises(lib.OpsError, match="nowhere is not a file"):
        elections.vacate(args, s.ops, 2, clock=lambda: ELECTION_1 - 9000)
    assert not (s.ceremony / elections.VACANCIES_FILE).exists()


def test_an_owner_funding_that_is_not_settled_is_no_standing(external):
    s = external
    s.paid_by_another_wallet(AMOUNTS["owner_funding"])
    with pytest.raises(elections.owner_orders.OwnerWaiting):
        s.onboard(owner_funded=True)
    record = s.journal.record(f"fund-owner-{SEAT}")
    real = ops.Journal.record

    def open_again(journal, op_id):
        found = real(journal, op_id)
        return dict(record, state="planned") if op_id == record["id"] else found

    with pytest.MonkeyPatch.context() as m:
        m.setattr(ops.Journal, "record", open_again)
        standing = elections.offline_onboarding_standing(s.namespace(), s.ops, SEAT)
    assert "is recorded only as settled" in str(standing.refusal)


def test_an_unsigned_recovery_plan_is_given_up(external):
    s = external
    onboarded(s)
    fee = s.active_fee_wallet()
    body = elections.recover_stake_body(s.namespace(), s.ceremony)
    step = f"vacate-recover-{SEAT}-1"
    with pytest.MonkeyPatch.context() as m:
        m.setattr(elections, "sign_wallet_v3", lambda *a, **k: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            elections.fee_wallet_recovers(
                s.namespace(), s.ops, 2, SEAT, step, s.pool, fee, body, lambda: None
            )
    record = s.journal.record(step)
    assert record["state"] == "planned" and record["plan_head"] == s.ops.head(fee)
    # A later run keeps the plan, although the wallet's history went on.
    kept = s.ops.with_plan_head(dict(record, plan_head={"lt": "1"}), dict(kind="recover-stake"))
    assert kept["plan_head"] == {"lt": "1"}
    s.chain.tick()
    assert s.ops.record_abandoned(step)["state"] == "failed"


def excuse(s) -> None:
    fields = dict(election_id=ELECTION_1, exception="X1", reason="the team's own failure")
    elections.excuse(s.namespace(**fields))


def test_an_exception_recorded_meanwhile_stops_the_takeover(external, capsys):
    s = external
    vacant_seat(s)
    take = waiting_takeover(s)
    s.sign(take)
    excuse(s)
    sent = s.sent()
    with pytest.raises(lib.OpsError, match="has the recorded exception X1 .* is unfinished"):
        s.vacate(ELECTION_1 - 9000)
    assert s.sent() == sent and s.roles() == (OWNER, s.operator)


def test_an_exception_recorded_during_the_takeover_gives_the_role_back(external, monkeypatch):
    s = external
    vacant_seat(s)
    role, recorded = elections.pool_roles_both, []

    def both(operations, pool):
        found = role(operations, pool)
        if found[1] != s.operator and not recorded:
            recorded.append(1)
            excuse(s)
        return found

    monkeypatch.setattr(elections, "pool_roles_both", both)
    result = s.finish(lambda: s.vacate(ELECTION_1 - 9000))
    assert recorded and result["state"] == "cancelled"
    assert s.roles() == (OWNER, s.operator)


def test_an_exception_counts_also_when_the_election_had_no_result(external, monkeypatch):
    s = external
    vacant_seat(s)
    with monkeypatch.context() as m:
        m.setattr(elections, "pool_staked_in", lambda *a: None)
        with pytest.raises(lib.OpsError, match="neither open nor recorded"):
            s.finish(lambda: s.vacate(ELECTION_1 - 9000))
        excuse(s)
        result = s.finish(lambda: s.vacate(ELECTION_1 - 9000))
    assert result["state"] == "cancelled" and s.roles() == (OWNER, s.operator)


def test_an_exception_recorded_as_a_vacancy_lapses_gives_the_role_back(external, monkeypatch):
    s = external
    vacant_seat(s)
    asked = []

    def staked_in(*a) -> None:
        # The intent's election failed, and another one is open.
        elect(s, [], LATER)
        if not asked:
            asked.append(excuse(s))

    monkeypatch.setattr(elections, "pool_staked_in", staked_in)
    result = s.finish(lambda: s.vacate(ELECTION_1 - 9000))
    assert asked and result["state"] == "cancelled" and s.roles() == (OWNER, s.operator)


def test_a_payout_on_its_way_is_waited_for(external, monkeypatch):
    s = external
    vacant_seat(s)
    s.finish(lambda: s.vacate(ELECTION_1 - 9000))
    waited = []

    def arrives(count) -> None:
        waited.append(count)
        s.chain.account(s.pool)["balance"] += STAKE

    monkeypatch.setattr(s.ops, "wait_blocks", arrives)
    result = s.vacate(ELECTION_1 + 9000)
    assert waited == [elections.PAYOUT_ARRIVAL_BLOCKS] and result["principal_recovered"] is False


def test_a_recovery_is_sent_again_only_while_its_conditions_hold(external, monkeypatch):
    s = external
    fee = vacant_seat(s)
    record = {"id": "vacate-recover-x", "kind": "recover-stake", "wallet": fee}
    record.update(destination=s.pool, name=SEAT, state="signed")
    asked = []
    monkeypatch.setattr(s.ops, "resubmit", lambda op, check, expect: asked.append(check()) or {})
    monkeypatch.setattr(ops.Journal, "record", lambda self, op: record)
    args = s.namespace(command="resubmit", id=record["id"])
    with pytest.raises(lib.OpsError, match="does not hold .* validator role any more"):
        elections.manual(args, s.ops)
    record["wallet"] = s.operator
    set_elector({"chain": s.chain})
    with pytest.raises(lib.OpsError, match="nothing to give back"):
        elections.manual(args, s.ops)
    set_elector({"chain": s.chain}, credits={s.pool.split(":")[1]: STAKE})
    elections.manual(args, s.ops)
    assert asked == [None]


def test_a_takeover_is_not_sent_again_over_an_exception(external):
    s = external
    record = {"id": f"vacate-validator-{SEAT}-{ELECTION_1}.attempt-2", "name": SEAT}
    record["destination"] = s.pool
    elect(s)
    elections.takeover_may_be_sent_again(s.args, s.ops, record)
    excuse(s)
    asked = []
    with pytest.MonkeyPatch.context() as m:
        m.setattr(ops.Journal, "record", lambda self, op: dict(record, kind="change-validator"))
        m.setattr(s.ops, "resubmit", lambda op, check, expect: asked.append(check()) or {})
        with pytest.raises(lib.OpsError, match="keeps its seat"):
            elections.manual(s.namespace(command="resubmit", id=record["id"]), s.ops)
    assert asked == []


def test_the_fee_wallet_is_no_seats_operator(external):
    s = external
    (s.ceremony / "pools.json").unlink()
    (s.ceremony / lib.WALLETS_FILE).unlink()
    for label in (elections.FEE_WALLET_LABEL, "op-ext-55"):
        (s.ceremony / lib.WALLETS_FILE).unlink(missing_ok=True)
        lib.record_wallets(s.ceremony, {label: s.operator})
        with pytest.raises(lib.OpsError, match=f"{label} .* an operator has a wallet of its own"):
            registration(s)
    assert elections.read_pools(s.ceremony) == {}


def test_a_recovery_that_was_given_up_keeps_no_vacancy_waiting(external):
    s = external
    fee = vacant_seat(s)
    s.finish(lambda: s.vacate(ELECTION_1 - 9000))
    step = f"vacate-recover-{SEAT}-1"
    body = elections.recover_stake_body(s.namespace(), s.ceremony)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(elections, "sign_wallet_v3", lambda *a, **k: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            elections.fee_wallet_recovers(
                s.namespace(), s.ops, 2, SEAT, step, s.pool, fee, body, lambda: None
            )
    # Another recovery was faster: the stake is back in the pool.
    s.chain.account(s.pool)["balance"] += STAKE
    with pytest.raises(lib.OpsError, match=f"record --id {step} --abandoned"):
        s.vacate(ELECTION_1 + 9000)
    s.chain.tick()
    s.ops.record_abandoned(step)
    s.finish(lambda: s.vacate(ELECTION_1 + 9000))
    assert s.vacate(ELECTION_1 + 9000)["principal_recovered"] is True
    assert s.balance(s.pool) == NANO and s.journal.record(f"vacate-recover-{SEAT}-2") is None


def test_an_exception_recorded_during_the_last_reads_gives_the_role_back(external, monkeypatch):
    s = external
    vacant_seat(s)
    read, recorded = elections.pool_staked_after, []

    def after(operations, account, intent):
        if s.roles()[1] != s.operator and not recorded:
            recorded.append(1)
            excuse(s)
        return read(operations, account, intent)

    monkeypatch.setattr(elections, "pool_staked_after", after)
    result = s.finish(lambda: s.vacate(ELECTION_1 - 9000))
    assert recorded and result["state"] == "cancelled"
    assert s.roles() == (OWNER, s.operator)


def test_no_exception_is_recorded_for_a_complete_vacancy(external):
    s = external
    vacant_seat(s)
    s.finish(lambda: s.vacate(ELECTION_1 - 9000))
    with pytest.raises(lib.OpsError, match="is complete: an exception no longer keeps its seat"):
        excuse(s)
    assert elections.excused(s.ceremony, SEAT, ELECTION_1) is None


def test_a_first_units_request_is_not_handed_out_in_an_open_election(external, capsys):
    s = external
    s.join()
    until_principal(s)
    with pytest.raises(elections.owner_orders.OwnerWaiting):
        s.onboard()
    elect(s)
    capsys.readouterr()
    with pytest.raises(elections.WaitingForSeats, match="not handed out for signing"):
        s.onboard()
    assert "The owner carries" not in capsys.readouterr().out


def test_a_resumed_recovery_is_signed_only_while_something_is_due(external):
    s = external
    onboarded(s)
    fee = s.active_fee_wallet()
    args, step = s.namespace(), f"vacate-recover-{SEAT}-1"
    body = elections.recover_stake_body(args, s.ceremony)
    asked = []

    def due() -> None:
        asked.append(1)
        if len(asked) > 1:
            raise lib.OpsError("nothing is due")

    signed = list(s.signed)
    with pytest.raises(lib.OpsError, match="nothing is due"):
        elections.fee_wallet_recovers(
            args, s.ops, 2, SEAT, step, s.pool, fee, body, lambda: None, due
        )
    assert s.journal.record(step)["state"] == "planned" and s.signed == signed


def test_a_recovery_that_another_run_finished_is_not_paid_again(external, monkeypatch):
    s = external
    vacant_seat(s)
    account = s.pool.split(":")[1]
    s.finish(lambda: s.vacate(ELECTION_1 - 9000))
    set_elector({"chain": s.chain}, credits={account: STAKE})
    read, sent = elections._elector_holdings, s.sent()

    def once(operations, pool):
        found = read(operations, pool)
        set_elector({"chain": s.chain}, credits={})
        return found

    monkeypatch.setattr(elections, "_elector_holdings", once)
    with pytest.raises(lib.OpsError, match="another run recovered it"):
        s.vacate(ELECTION_1 + 9000)
    assert s.sent() == sent and s.journal.record(f"vacate-recover-{SEAT}-1") is None


def test_an_owner_that_a_roster_reserved_is_not_paid_before_it_is_registered(external):
    s = external
    reserved = "0:" + "ab" * 32
    wallets = s.ceremony / lib.WALLETS_FILE
    known = json.loads(wallets.read_text())
    wallets.write_text(json.dumps(dict(known, **{"pool-owner-ext-44": reserved})))
    with pytest.raises(ops.OperationRefused, match="is ext-44's offline owner, reserved for it"):
        s.ops.offline_owner_guard({"destination": reserved.upper().replace("X", "x")})
    assert "reserved for it" in elections.not_a_payee(s.ceremony)[reserved]


def test_the_longest_node_name_leaves_room_for_a_retry():
    for name in ("vacate-take", "vacate-back"):
        step = f"{name}-{'n' * 31}-{ELECTION_1}.attempt-2"
        assert elections.owner_orders.check_name(step) == step


# ---------------------------------------------------------------- the coordinator's files


def test_a_bundle_names_an_owner_of_either_workchain():
    assert tb.pool_owner_address("0:" + "ab" * 32, "x") == "0:" + "ab" * 32
    assert tb.pool_owner_address("-1:" + "ab" * 32, "x") == "-1:" + "ab" * 32
    with pytest.raises(lib.OpsError, match="neither in the masterchain nor in workchain 0"):
        tb.pool_owner_address("1:" + "ab" * 32, "x")


def owners(tmp_path, given, nodes):
    path = tmp_path / "owners.json"
    path.write_text(json.dumps(given))
    return coordinator_tool.offline_pool_owners(path, nodes, tmp_path)


def test_the_roster_takes_one_offline_owner_for_each_node(tmp_path):
    a, b = "0:" + "a1" * 32, "0:" + "b1" * 32
    nodes = {"ext-01": {}, "ext-02": {"pool_owner": b}, "ext-03": {}}
    nodes["sb-01"] = {"status": "standby"}
    with pytest.raises(lib.OpsError, match="for seats that join after genesis"):
        owners(tmp_path, {"ext-01": a}, nodes)
    (tmp_path / lib.GENESIS_FILE).write_text("{}")
    assert owners(tmp_path, {"ext-01": a, "ext-02": b}, nodes) == {"ext-01": a, "ext-02": b}
    for given, message in (
        ({"ext-09": a}, "ext-09 is no node of the roster"),
        ({"ext-01": "-1:" + "a1" * 32}, "is not in workchain 0"),
        ({"ext-01": None}, "is not in workchain 0"),
        ({"sb-01": a}, "sb-01 is a standby"),
        ({"ext-02": a}, "it never changes"),
        ({"ext-01": b}, "owns more than one node's pool"),
        ({"ext-01": a, "ext-03": a}, "owns more than one node's pool"),
        ([a], "is a JSON object"),
    ):
        with pytest.raises(lib.OpsError, match=message):
            owners(tmp_path, given, nodes)
    # A seat that another roster of this ceremony registered.
    (tmp_path / elections.POOLS_FILE).write_text(json.dumps({"ext-08": {"owner": a}}))
    for given, names, message in (
        ({"ext-01": a}, nodes, "is already ext-08's owner"),
        ({"ext-08": b}, {"ext-08": {}}, "as the owner of ext-08's pool"),
    ):
        with pytest.raises(lib.OpsError, match=message):
            owners(tmp_path, given, names)
    # A team pool whose owner wallet has the name of the new seat.
    team = {"team": {"owner": "0:" + "e1" * 32, "owner_wallet": "ext-01"}}
    registered = (tmp_path / elections.POOLS_FILE).read_text()
    (tmp_path / elections.POOLS_FILE).write_text(json.dumps(team))
    with pytest.raises(lib.OpsError, match="the owner wallet ext-01 is already team's"):
        owners(tmp_path, {"ext-01": "0:" + "e2" * 32}, nodes)
    (tmp_path / elections.POOLS_FILE).write_text(registered)
    assert owners(tmp_path, {"ext-08": a}, {"ext-08": {}}) == {"ext-08": a}
    # Given out by another roster that is not registered yet.
    g = "0:" + "a9" * 32
    lib.record_wallets(tmp_path, {"pool-owner-ext-11": g})
    with pytest.raises(lib.OpsError, match="is recorded as pool-owner-ext-11"):
        owners(tmp_path, {"ext-03": g}, nodes)
    # What registration would refuse only after the operator built its bundle.
    c = "0:" + "c1" * 32
    (tmp_path / elections.HISTORY_FILE).write_text(json.dumps({"epochs": [{"op-old": c}]}))
    with pytest.raises(lib.OpsError, match="c1c1"):
        owners(tmp_path, {"ext-03": c}, nodes)
    f, path = "0:" + "f1" * 32, tmp_path / "owners.json"
    path.write_text(json.dumps({"ext-03": f}))
    with pytest.raises(lib.OpsError, match="f1f1"):
        coordinator_tool.offline_pool_owners(path, nodes, tmp_path, [{"op-old": f}])
    (tmp_path / "secret").mkdir()
    elections.pool_owner_paths(tmp_path, "ext-03")["key"].write_bytes(b"k")
    with pytest.raises(lib.OpsError, match="ext-03 has an owner key held on this machine"):
        owners(tmp_path, {"ext-03": "0:" + "d1" * 32}, nodes)


def test_intake_registers_an_offline_owner_with_its_wallet(external, tmp_path):
    s = external
    (s.ceremony / "pools.json").unlink()
    (s.ceremony / lib.WALLETS_FILE).unlink()
    (s.ceremony / ops.OWNER_IDENTITY_CHECKS_FILE).unlink()
    (s.ceremony / lib.JOINED_RECORDS_FILE).unlink()
    args = s.namespace(previous_ceremony=[], owner_tosctl=None)
    accepted = [{"node": SEAT, "wallet": s.operator, "owner": OWNER, "pool": s.pool}]
    profile = dict(json.loads(s.profile.read_text()))
    with pytest.raises(lib.OpsError, match=f"needs --owner-tosctl for the offline owner of {SEAT}"):
        coordinator_tool.register_pools(args, profile, accepted)
    assert elections.read_pools(s.ceremony) == {}
    args.owner_tosctl = s.args.owner_tosctl
    genesis = s.ceremony / lib.GENESIS_FILE
    text = genesis.read_text()
    genesis.unlink()
    with pytest.raises(lib.OpsError, match="joins after genesis. Nothing was registered"):
        coordinator_tool.register_pools(args, profile, accepted)
    genesis.write_text(text)
    with pytest.raises(lib.OpsError, match=f"{SEAT} is a standby"):
        coordinator_tool.register_pools(args, profile, [dict(accepted[0], kind="standby")])
    assert elections.read_pools(s.ceremony) == {}
    coordinator_tool.register_pools(args, profile, accepted)
    entry = elections.read_pools(s.ceremony)[SEAT]
    assert entry["owner_kind"] == ops.OWNER_KIND_OFFLINE and entry["pool"] == s.pool


def test_no_seat_is_registered_with_a_wallet_of_a_recorded_earlier_epoch(external):
    s = external
    (s.ceremony / "pools.json").unlink()
    (s.ceremony / lib.WALLETS_FILE).unlink()
    (s.ceremony / elections.HISTORY_FILE).write_text(
        json.dumps({"epochs": [{"op-old": s.operator}]})
    )
    with pytest.raises(lib.OpsError, match=s.operator.split(":")[1][:16]):
        registration(s)
    assert elections.read_pools(s.ceremony) == {}


def test_no_seat_is_registered_with_an_owner_that_a_roster_gave_to_another(external):
    s = external
    (s.ceremony / "pools.json").unlink()
    (s.ceremony / lib.WALLETS_FILE).unlink()
    lib.record_wallets(s.ceremony, {"pool-owner-ext-77": OWNER})
    with pytest.raises(lib.OpsError, match=f"is recorded as pool-owner-ext-77 .* not as {SEAT}'s"):
        registration(s)
    assert elections.read_pools(s.ceremony) == {}


def test_a_roster_records_no_owner_in_the_ceremony_of_another_network(tmp_path):
    ceremony = tmp_path / "ceremony"
    ceremony.mkdir(mode=0o700)
    profile = lib.load_profile(lib.PROFILE_PATH)
    genesis = {"global_id": lib.confirmed_global_id(profile) + 1}
    (ceremony / lib.GENESIS_FILE).write_text(json.dumps(genesis))
    (tmp_path / "seats.json").write_text(json.dumps({"seats": [{"seat": 1, "name": "anna"}]}))
    (tmp_path / "owners.json").write_text(json.dumps({"ext-01": "0:" + "a7" * 32}))
    args = argparse.Namespace(
        profile=lib.PROFILE_PATH,
        seats=tmp_path / "seats.json",
        labels=None,
        names=None,
        out=tmp_path / "roster.json",
        ceremony=str(ceremony),
        pool_owners=tmp_path / "owners.json",
        prefix="ext",
        tos_root="unused",
        fift="unused",
        vacate=[],
        promote=[],
        previous_ceremony=[],
    )
    with pytest.raises(lib.OpsError, match="no pool owner is recorded: .* is of the network"):
        coordinator_tool.cmd_roster(args)
    assert not (ceremony / lib.WALLETS_FILE).exists() and not args.out.exists()
    # On the main network each new node needs its owner before any is recorded.
    (tmp_path / "seats.json").write_text(
        json.dumps({"seats": [{"seat": 1, "name": "anna"}, {"seat": 2, "name": "bert"}]})
    )
    genesis["global_id"] -= 1
    (ceremony / lib.GENESIS_FILE).write_text(json.dumps(genesis))
    with pytest.MonkeyPatch.context() as m:
        module, refuse = (
            coordinator_tool.elections_module(),
            elections.refuse_new_main_network_owner_key,
        )
        m.setattr(coordinator_tool, "elections_module", lambda: module)
        m.setattr(
            module,
            "refuse_new_main_network_owner_key",
            lambda c, name, _: (
                m.setattr(module, "ceremony_is_of_network", lambda *a: None),
                refuse(c, name, lib.MAINNET_GLOBAL_ID),
            ),
        )
        with pytest.raises(lib.OpsError, match="no owner key is made here for ext-02"):
            coordinator_tool.cmd_roster(args)
    assert not (ceremony / lib.WALLETS_FILE).exists()
    (tmp_path / "seats.json").write_text(json.dumps({"seats": [{"seat": 1, "name": "anna"}]}))
    (ceremony / lib.GENESIS_FILE).write_text(json.dumps(genesis))
    coordinator_tool.cmd_roster(args)
    assert "pool-owner-ext-01" in (ceremony / lib.WALLETS_FILE).read_text()


def test_an_operator_that_came_by_a_change_of_role_is_no_other_seats(external):
    s = external
    (s.ceremony / "pools.json").unlink()
    (s.ceremony / lib.WALLETS_FILE).unlink()
    change = dict(name="ext-55", pool=f"-1:{'7a' * 32}", previous=MASTER, validator=s.operator)
    change.update(id="change-1", utc=1)
    (s.ceremony / lib.VALIDATOR_CHANGES_FILE).write_text(json.dumps(change) + "\n")
    with pytest.raises(lib.OpsError, match="an operator of ext-55 .* a wallet of its own"):
        registration(s)
    # Not recorded yet: signed here, or an order of an offline owner.
    (s.ceremony / lib.VALIDATOR_CHANGES_FILE).unlink()
    base = dict(kind="change-validator", name="ext-55", wallet=MASTER, state="planned")
    args = {"new_operator": s.operator}
    for op_id, more in (("c-1", {"validator": s.operator}), ("c-2", {"order_args": args})):
        s.journal.append(op_id, dict(base, **more))
        with pytest.raises(lib.OpsError, match=f"the operator that {op_id} gives ext-55"):
            registration(s)
        s.journal.append(op_id, {"state": "failed"})
    assert elections.read_pools(s.ceremony) == {}
    assert registration(s)["operator"] == s.operator


def handed_out(s, step, intent=None, deadline=None) -> None:
    plan = {"destination": s.pool, "intent": intent}
    seat = elections.seat_owner(s.ceremony, SEAT)
    until = deadline or s.ops.clock() + 600
    elections.deposit_may_be_handed_out(s.namespace(), s.ops, seat, plan, step, until)


def test_a_second_unit_is_handed_out_only_into_an_election_it_may_join(external):
    s = external
    onboarded(s)
    s.join()
    elect(s, [PEER])
    with pytest.raises(elections.WaitingForSeats, match="with 1 other seats"):
        handed_out(s, f"principal2-{SEAT}")
    elect(s, [PEER, TEAM])
    handed_out(s, f"principal2-{SEAT}")


def test_the_return_of_the_only_validator_waits_for_no_election(external, monkeypatch):
    s = external
    onboarded(s)
    monkeypatch.setattr(elections, "joined_validator_ids", lambda ceremony: set())
    now, step = tool_time(s, monkeypatch), f"return-{SEAT}-1"
    opens = {"gap": 32_768, "closes": now + 90_000, "opens": now + 300}
    monkeypatch.setattr(elections, "next_election", lambda *a: dict(opens))
    monkeypatch.setattr(elections, "other_funded_seats", lambda *a: set())
    set_elector({"chain": s.chain})
    handed_out(s, step, f"return with {SEAT}")
    monkeypatch.setattr(elections, "other_funded_seats", lambda *a: {PEER})
    with pytest.raises(elections.WaitingForSeats, match="into the next election"):
        handed_out(s, step, f"return with {SEAT}")


def test_a_later_vacancy_knows_whose_role_a_lapsed_one_took(external, monkeypatch):
    s = external
    fee = vacant_seat(s)
    monkeypatch.setattr(elections, "pool_staked_in", lambda *a: elect(s, [], LATER))
    with pytest.raises(lib.OpsError, match=f"lapsed, its validator role stays with {fee}"):
        s.finish(lambda: s.vacate(ELECTION_1 - 9000))
    assert s.roles() == (OWNER, fee)

    def excused_now(*a) -> None:
        fields = dict(election_id=LATER, exception="X1", reason="the team's own failure")
        elections.excuse(s.namespace(**fields))
        elect(s, [], LATER + 1000)

    monkeypatch.setattr(elections, "pool_staked_in", excused_now)
    result = s.finish(lambda: s.vacate(LATER - 9000))
    assert result["state"] == "cancelled" and s.roles() == (OWNER, s.operator)
