"""Tests for the bootstrap wallet's sweep and the owner-funded paths of
testnet-elections.py (sweep, top-up, record --block-boc, load --funding-owner), on
the fake chain with ConfigParam 5, the validator sets and the Elector's data in their
real layouts (chainbuild.py)."""

import argparse
import base64
import importlib.util
import json
from pathlib import Path

import chainbuild
import fakechain
import pytest
import testnet_lib as lib
from fakechain import NANO
from testnet_support import SCRIPTS

spec = importlib.util.spec_from_file_location(
    "testnet_elections_sweep", SCRIPTS / "testnet-elections.py"
)
elections = importlib.util.module_from_spec(spec)
spec.loader.exec_module(elections)
ops = elections.ops
PROFILE = lib.load_profile()

BOOT = elections.BOOTSTRAP_WALLET
BLACK = ops.BLACKHOLE
NAMES = ("node-1", "node-2", "node-3", "node-4")
GENESIS_T = 1_799_000_000


def pool_of(name):
    return "-1:" + bytes([0x50 + NAMES.index(name)]).hex() * 32


def operator_of(name):
    return "-1:" + bytes([0x60 + NAMES.index(name)]).hex() * 32


def owner_key(name):
    return bytes([0x70 + NAMES.index(name)]).hex() * 32


def owner_of(name):
    return fakechain.wallet_address(owner_key(name))


def pool_ids():
    return [pool_of(n).split(":")[1] for n in NAMES]


class Sweep:
    """A ceremony after onboarding and two elections, on a fake chain."""

    def __init__(self, tmp_path, monkeypatch):
        self.chain = chain = fakechain.Chain()
        chain.blackhole = BLACK
        chain.head_bounds_lt = True
        chain.config[5] = chainbuild.burning_config()
        self.ceremony = ceremony = tmp_path / "ceremony"
        (ceremony / "secret").mkdir(parents=True, mode=0o700)
        (ceremony / "pool-owners").mkdir()
        (ceremony / "genesis.json").write_text(
            json.dumps(
                {
                    "zero_state": chain.zero_state,
                    "main_wallet_public_key": "b0" * 32,
                    "source_date_epoch": GENESIS_T,
                }
            )
        )
        (ceremony / "secret" / "main-wallet.pk").write_bytes(b"\x01" * 32)
        (ceremony / "main-wallet.addr").write_bytes(
            bytes.fromhex("11" * 32) + (-1).to_bytes(4, "big", signed=True)
        )
        monkeypatch.setattr(ops, "BOOTSTRAP_CODE_HASH", fakechain.WALLET_CODE.hash().hex())
        monkeypatch.setattr(ops, "SETTLE_SECONDS", 60)
        chain.wallet(BOOT, 80_151 * NANO, public_key="b0" * 32, seqno=0)
        pools = {}
        for name in NAMES:
            pools[name] = {
                "pool": pool_of(name),
                "owner": owner_of(name),
                "operator": operator_of(name),
                "principal_sent": True,
            }
            chain.wallet(operator_of(name), 10 * NANO, public_key="6" + "0" * 63, subwallet=7)
            chain.wallet(owner_of(name), 5 * NANO, public_key=owner_key(name), subwallet=0x504F4F4C)
            # get_roles of the pool: its owner, and the operator in the validator role.
            chain.account(pool_of(name))["data"] = lib.cell_from_bits(
                elections.address_bits(owner_of(name)) + elections.address_bits(operator_of(name))
            )
            paths = elections.pool_owner_paths(ceremony, name)
            paths["key"].write_bytes(b"\x02" * 32)
            paths["addr"].write_bytes(
                bytes.fromhex(owner_of(name).split(":")[1]) + (-1).to_bytes(4, "big", signed=True)
            )
        (ceremony / "pools.json").write_text(json.dumps(pools))
        # Every pool is a registered validator; the first two are the genesis set.
        records = [{"validator_id": pool_of(name).split(":")[1]} for name in NAMES]
        (ceremony / "genesis-records.json").write_text(json.dumps(records))
        (ceremony / "genesis-set.json").write_text(json.dumps(records[:2]))
        # The manifest always writes the standby set; none by default.
        (ceremony / elections.STANDBY_SET_FILE).write_text("[]")
        self.operations = ops.Operations(
            ceremony,
            [chain.node("http://a"), chain.node("http://b")],
            2,
            clock=lambda: chain.now,
            sleep=lambda s: chain.tick(),
        )
        # The onboarding payments of this world are journaled, not sent (settle).
        monkeypatch.setattr(ops, "settlement_unproven", lambda record: [])
        for name in NAMES:
            # Staged funding: the second unit, after election 1.
            settle(self, name, *elections.ONBOARDING_STEPS)
        self.first = chainbuild.validator_set(pool_ids(), GENESIS_T + 21600, GENESIS_T + 28800)
        self.second = chainbuild.validator_set(pool_ids(), GENESIS_T + 28800, GENESIS_T + 36000)
        self.members = {pid: (10_002 * NANO, False) for pid in pool_ids()}
        self.install()
        self.signed = []

        def sign(
            args,
            global_id,
            key,
            address_file,
            to,
            subwallet,
            seqno,
            amount,
            bounce,
            init=None,
            body=None,
            run=None,
            mode=3,
        ):
            self.signed.append({"to": to, "amount": amount, "bounce": bounce, "mode": mode})
            wallet = (
                f"{int.from_bytes(address_file[32:], 'big', signed=True)}:{address_file[:32].hex()}"
            )
            init_cell = lib.parse_boc(Path(init).read_bytes()) if init else None
            return fakechain.build_external(
                wallet,
                global_id,
                seqno,
                chain.now + 300,
                fakechain.internal_message(
                    to, elections.parse_tos(amount, "a") if amount != "0" else 0, bounce, init_cell
                ),
                mode=mode,
                subwallet=subwallet,
            )

        monkeypatch.setattr(elections, "sign_wallet_v3", sign)
        self.args = argparse.Namespace(
            ceremony=str(ceremony),
            tos_root=str(tmp_path / "tos"),
            fift="fift",
            rpc="http://a",
            id=elections.SWEEP_ID,
            dry_run=False,
        )

    def install(self, first=None, second=None, members=None, extra_past=None):
        """ConfigParam 32 and 34 and the Elector's results for them."""
        first = self.first if first is None else first
        second = self.second if second is None else second
        members = self.members if members is None else members
        self.chain.config[32] = first or None
        self.chain.config[34] = second
        past = [
            {"election_id": GENESIS_T + 21600, "set": self.first, "members": dict(members)},
            {"election_id": GENESIS_T + 28800, "set": self.second, "members": dict(members)},
        ] + (extra_past or [])
        elector = self.chain.account(elections.ELECTOR)
        elector.update(
            state="active", code=fakechain.WALLET_CODE, data=chainbuild.elector_data(past)
        )

    def burn_block(self, evidence):
        seqno = int(evidence["destination_block"]["seqno"])
        tx = next(
            t for t in self.chain.account(BLACK)["txs"] if int(t["transaction_id"]["lt"]) == seqno
        )
        boc = chainbuild.block(
            2,
            seqno,
            seqno,
            seqno,
            chainbuild.balanced_flow(evidence["burned_nanotos"]),
            {BLACK.split(":")[1]: {seqno: chainbuild.tx_cell(tx)}},
        )
        self.chain.blocks[seqno] = boc
        return boc


def settle(w, name, *steps):
    """NAME's onboarding steps, settled with what their own commands journal of
    who pays whom how much, for the seat as the ceremony records it now
    (onboarding_step_plans). Called again after a seat's role changed, it journals
    the step as that role's.

    This world sends none of these payments, so the records name no transactions:
    it reads a settled step by its plan alone (Sweep.__init__), and the
    transactions are the matter of test_step_records.py."""
    journal = w.operations.journal
    for step in steps:
        plan = elections.onboarding_step_plans(w.ceremony, PROFILE, name, step)[-1]
        journal.append(f"{step}-{name}", dict(plan, state="planned"))
        journal.append(f"{step}-{name}", {"state": "settled"})


def states(w):
    """What sweep_standing reads a step's state with."""
    return elections.step_states(w.args, w.operations, PROFILE)


@pytest.fixture
def world(tmp_path, monkeypatch):
    return Sweep(tmp_path, monkeypatch)


def forget(w, name, steps=elections.ONBOARDING_STEPS):
    """Remove onboarding operations of `name` from the journal, as if never run."""
    for step in steps:
        w.operations.journal.path(f"{step}-{name}").unlink()


def without(w, name):
    """Both elected sets and the Elector's results without `name`'s pool."""
    keep = [pid for pid in pool_ids() if pid != pool_of(name).split(":")[1]]
    w.first = chainbuild.validator_set(keep, GENESIS_T + 21600, GENESIS_T + 28800)
    w.second = chainbuild.validator_set(keep, GENESIS_T + 28800, GENESIS_T + 36000)
    w.members = {pid: v for pid, v in w.members.items() if pid in keep}
    w.install()


def run_sweep(world, **changes):
    args = argparse.Namespace(**dict(vars(world.args), **changes))
    return elections.sweep(args, world.operations, 2)


# ---------------------------------------------------------------- prerequisites


def test_the_sweep_prerequisites_hold_after_two_elections(world):
    found = elections.sweep_prerequisites(world.args, world.operations)
    assert found["config_param_5"] == {"blackhole": BLACK, "fee_burn": [0, 1]}
    sets = found["elected_sets"]
    assert sets["config_param_32"]["set_hash"] == world.first.hash().hex()
    assert sets["config_param_34"]["set_hash"] == world.second.hash().hex()
    assert set(sets["config_param_34"]["stakes_nanotos"]) == set(pool_ids())
    assert found["operator_floor_nanotos"] == elections.FIRST_RECOVERY_NANOTOS + NANO


def test_an_unpromoted_standby_needs_only_its_onboarding_funding(world):
    """node-4 is a standby never promoted: no principal, no second unit, never in an
    elected set. The sweep needs only its fund-op- and fund-owner-."""
    w = world
    standby = pool_of("node-4").split(":")[1]
    (w.ceremony / elections.STANDBY_SET_FILE).write_text(json.dumps([{"validator_id": standby}]))
    # A standby was funded without a principal.
    settle(w, "node-4", "fund-op", "fund-owner")
    forget(w, "node-4", ("principal", "fund-second", "principal2"))
    without(w, "node-4")
    standing = elections.sweep_standing(w.ceremony, w.operations.journal, states(w))
    assert "node-4" not in standing["wanted"] and standing["standby"] == {
        "node-4": pool_of("node-4")
    }
    elections.sweep_prerequisites(w.args, w.operations)
    # Without its onboarding funding it is refused.
    forget(w, "node-4", ("fund-owner",))
    with pytest.raises(lib.TestnetError, match="standby node-4: operation fund-owner-node-4"):
        elections.sweep_standing(w.ceremony, w.operations.journal, states(w))


def test_a_promoted_standby_follows_the_seat_prerequisites(world):
    w = world
    standby = pool_of("node-4").split(":")[1]
    (w.ceremony / elections.STANDBY_SET_FILE).write_text(json.dumps([{"validator_id": standby}]))
    # A standby was funded without a principal.
    settle(w, "node-4", "fund-op", "fund-owner")
    promotion = {"name": "node-4", "validator_id": standby, "vacated": "node-3"}
    elections._append_jsonl(w.ceremony, elections.PROMOTIONS_FILE, dict(promotion, state="intent"))
    # An unfinished promotion stops the sweep.
    with pytest.raises(lib.TestnetError, match=r"promotion of \['node-4'\] is not complete"):
        elections.sweep_standing(w.ceremony, w.operations.journal, states(w))
    elections._append_jsonl(
        w.ceremony, elections.PROMOTIONS_FILE, dict(promotion, state="complete")
    )
    settle(w, "node-4", "fund-promote")
    standing = elections.sweep_standing(w.ceremony, w.operations.journal, states(w))
    assert "node-4" in standing["wanted"] and standing["standby"] == {}
    # The last standby was just promoted and has no second unit yet: the sweep is
    # refused (it would burn that unit) and names the command to run.
    forget(w, "node-4", ("fund-second", "principal2"))
    with pytest.raises(lib.TestnetError, match="second-unit --name node-4"):
        run_sweep(w, dry_run=True)
    # After the test, a promoted standby without its second unit is excluded.
    without(w, "node-4")
    standing = elections.sweep_standing(
        w.ceremony, w.operations.journal, states(w), test_ended=True
    )
    assert standing["exclusions"]["node-4"].startswith("promoted late")
    # second-unit runs: the sweep is allowed again, with node-4 standing as a seat.
    w.first, w.second = (
        chainbuild.validator_set(pool_ids(), GENESIS_T + 21600, GENESIS_T + 28800),
        chainbuild.validator_set(pool_ids(), GENESIS_T + 28800, GENESIS_T + 36000),
    )
    w.members = {pid: (10_002 * NANO, False) for pid in pool_ids()}
    w.install()
    settle(w, "node-4", "fund-second", "principal2")
    assert (
        "node-4" in elections.sweep_standing(w.ceremony, w.operations.journal, states(w))["wanted"]
    )
    run_sweep(w, dry_run=True)


def test_a_promoted_standby_vacated_before_its_second_unit_does_not_block(world):
    """second-unit refuses a vacated pool, so a promoted standby that was vacated in
    its turn before its second unit is excluded by the vacancy, not waited for."""
    w = world
    standby = pool_of("node-4").split(":")[1]
    (w.ceremony / elections.STANDBY_SET_FILE).write_text(json.dumps([{"validator_id": standby}]))
    # A standby was funded without a principal.
    settle(w, "node-4", "fund-op", "fund-owner")
    promotion = {"name": "node-4", "validator_id": standby, "vacated": "node-3"}
    elections._append_jsonl(
        w.ceremony, elections.PROMOTIONS_FILE, dict(promotion, state="complete")
    )
    settle(w, "node-4", "fund-promote")
    forget(w, "node-4", ("fund-second", "principal2"))
    without(w, "node-4")
    with pytest.raises(lib.TestnetError, match="second-unit --name node-4"):
        run_sweep(w, dry_run=True)
    elections._append_jsonl(
        w.ceremony,
        elections.VACANCIES_FILE,
        {"name": "node-4", "validator_id": standby, "state": "complete"},
    )
    standing = elections.sweep_standing(w.ceremony, w.operations.journal, states(w))
    assert standing["exclusions"]["node-4"].startswith("vacated")
    run_sweep(w, dry_run=True)


def test_the_sweep_waits_while_a_standby_may_still_be_promoted(world):
    """The sweep burns the whole bootstrap wallet, which holds the promotion funding:
    it is refused while a standby is waiting, unless the test has ended."""
    w = world
    standby = pool_of("node-4").split(":")[1]
    (w.ceremony / elections.STANDBY_SET_FILE).write_text(json.dumps([{"validator_id": standby}]))
    # A standby was funded without a principal.
    settle(w, "node-4", "fund-op", "fund-owner")
    forget(w, "node-4", ("principal", "fund-second", "principal2"))
    without(w, "node-4")
    with pytest.raises(lib.TestnetError, match="may still be promoted"):
        run_sweep(w, dry_run=True)
    run_sweep(w, dry_run=True, test_ended=True)
    # Passed over (skip-standby): nothing is waiting any more.
    elections._append_jsonl(
        w.ceremony,
        elections.STANDBY_SKIPS_FILE,
        {"name": "node-4", "validator_id": standby, "reason": "not-ready"},
    )
    run_sweep(w, dry_run=True)


def test_the_main_networks_bootstrap_wallet_is_never_swept(world):
    """Decided by the network itself, whatever the profile says: dry or not, nothing
    is signed or journaled."""
    for dry_run in (True, False):
        args = argparse.Namespace(**dict(vars(world.args), dry_run=dry_run))
        with pytest.raises(lib.TestnetError, match="never swept"):
            elections.sweep(args, world.operations, lib.MAINNET_GLOBAL_ID)
    assert world.signed == []
    assert world.operations.journal.record(elections.SWEEP_ID) is None


def test_a_signed_sweep_is_not_resubmitted_on_the_main_network(world, monkeypatch):
    with pytest.raises(ops.OperationRefused, match="fetch block"):
        run_sweep(world)
    monkeypatch.setattr(world.operations, "global_id", lib.MAINNET_GLOBAL_ID)
    ran = []

    def resubmit(op_id, prerequisites=None, expect=None):
        ran.append(prerequisites)
        return {}

    monkeypatch.setattr(world.operations, "resubmit", resubmit)
    args = argparse.Namespace(
        **dict(vars(world.args), command="resubmit", id=elections.SWEEP_ID, block_boc=None)
    )
    elections.manual(args, world.operations)
    with pytest.raises(lib.TestnetError, match="never swept"):
        ran[0]()


def test_a_vacated_seat_is_excluded_by_its_vacancy(world):
    w = world
    vacated = pool_of("node-3").split(":")[1]
    elections._append_jsonl(
        w.ceremony,
        elections.VACANCIES_FILE,
        {"name": "node-3", "validator_id": vacated, "state": "complete"},
    )
    standing = elections.sweep_standing(w.ceremony, w.operations.journal, states(w))
    assert "node-3" in standing["excluded"]
    assert standing["exclusions"]["node-3"].startswith("vacated")


def damage_config5_absent(w):
    w.chain.config[5] = None


def damage_blackhole_elsewhere(w):
    w.chain.config[5] = chainbuild.burning_config(blackhole="ee" * 32)


def damage_no_blackhole(w):
    w.chain.config[5] = chainbuild.burning_config(blackhole=None)


def damage_fee_burn(w):
    w.chain.config[5] = chainbuild.burning_config(num=1, denom=2)


def damage_second_set_missing(w):
    # Only the first election has installed its set: ConfigParam 32 is empty.
    w.install(first=False, second=w.first)


def damage_previous_is_the_genesis_set(w):
    genesis = chainbuild.validator_set(pool_ids(), GENESIS_T, GENESIS_T + 21600)
    w.install(first=genesis)


def damage_set_misses_a_pool(w):
    other = chainbuild.validator_set(
        pool_ids()[:3] + ["99" * 32], GENESIS_T + 28800, GENESIS_T + 36000
    )
    w.second = other
    w.install()


def damage_stake_missing(w):
    w.install(members={pid: v for pid, v in w.members.items() if pid != pool_ids()[2]})


def damage_stake_banned(w):
    w.install(members=dict(w.members, **{pool_ids()[1]: (10_002 * NANO, True)}))


def damage_two_results_for_one_set(w):
    # Two Elector results committing to the same set: which election it was is unknown.
    w.install(extra_past=[{"election_id": GENESIS_T + 99, "set": w.second, "members": w.members}])


def damage_sets_out_of_order(w):
    w.install(first=w.second, second=w.first)


def damage_operator_below_floor(w):
    w.chain.account(operator_of("node-3"))["balance"] = elections.FIRST_RECOVERY_NANOTOS + NANO - 1


def damage_onboarding_open(w):
    w.operations.journal.append(
        "principal-node-2.attempt-2",
        {"state": "planned", "kind": "fund", "wallet": owner_of("node-2")},
    )


def damage_bootstrap_operation_open(w):
    w.operations.journal.append("fund-extra", {"state": "signed", "kind": "fund", "wallet": BOOT})


def damage_owner_request_to_bootstrap_open(w):
    # A request an offline owner may still sign would pay the wallet after it is gone.
    plan = {"kind": "owner-fund", "wallet": "0:" + "c9" * 32, "destination": BOOT}
    w.operations.journal.append("pay-back", dict(plan, signer="tosctl", state="planned"))
    w.operations.journal.append("pay-back", {"state": "prepared"})


def damage_three_pools(w):
    pools = json.loads((w.ceremony / "pools.json").read_text())
    del pools["node-4"]
    (w.ceremony / "pools.json").write_text(json.dumps(pools))


def damage_an_unregistered_pool(w):
    # The same count, but one pool is no registered validator.
    pools = json.loads((w.ceremony / "pools.json").read_text())
    pools["node-4"]["pool"] = "-1:" + "cd" * 32
    (w.ceremony / "pools.json").write_text(json.dumps(pools))


def damage_a_team_pool_unrecorded(w):
    pools = json.loads((w.ceremony / "pools.json").read_text())
    del pools["node-1"]
    (w.ceremony / "pools.json").write_text(json.dumps(pools))


def damage_a_foreign_validator(w):
    # Every funded pool stands, and one more validator no registered pool names.
    w.second = chainbuild.validator_set(
        pool_ids() + ["99" * 32], GENESIS_T + 28800, GENESIS_T + 36000
    )
    w.install()


def damage_external_half_onboarded(w):
    # An external pool was funded but its principal never reached the pool.
    forget(w, "node-4", ("principal",))


@pytest.mark.parametrize(
    "damage, message",
    [
        (damage_config5_absent, "ConfigParam 5"),
        (damage_blackhole_elsewhere, "names blackhole"),
        (damage_no_blackhole, "names blackhole None"),
        (damage_fee_burn, "burns 1/2"),
        (damage_second_set_missing, "ConfigParam 32 is not an installed validator set"),
        (damage_previous_is_the_genesis_set, "no single Elector result"),
        (damage_set_misses_a_pool, r"lacks the pools of \['node-4'\].*sweep --exclude"),
        (damage_stake_missing, "no frozen, unbanned stake"),
        (damage_stake_banned, "no frozen, unbanned stake"),
        (damage_two_results_for_one_set, "no single Elector result"),
        (damage_sets_out_of_order, "not older"),
        (damage_operator_below_floor, "first recovery"),
        (damage_onboarding_open, "principal-node-2.attempt-2 is not settled"),
        (damage_bootstrap_operation_open, "fund-extra is open"),
        (damage_owner_request_to_bootstrap_open, "pay-back is open"),
        (damage_three_pools, "holds validators no funded registered pool names"),
        (damage_an_unregistered_pool, "which genesis-records.json does not register"),
        (damage_a_team_pool_unrecorded, "records no pool for genesis validators"),
        (damage_a_foreign_validator, "holds validators no funded registered pool names"),
        (damage_external_half_onboarded, "principal-node-4 is not settled.*sweep --exclude node-4"),
    ],
)
def test_a_sweep_waits_for_every_prerequisite(world, damage, message):
    damage(world)
    with pytest.raises(lib.TestnetError, match=message):
        elections.sweep_prerequisites(world.args, world.operations)
    for dry_run in (True, False):
        with pytest.raises(lib.TestnetError):
            run_sweep(world, dry_run=dry_run)
    assert world.signed == [] and world.chain.sent == []


def test_each_prerequisite_is_read_on_both_validators(world, monkeypatch):
    # One validator serves other Elector results: the two disagree.
    real = world.operations.nodes[1].rpc
    other = chainbuild.elector_data(
        [
            {"election_id": GENESIS_T + 21600, "set": world.first, "members": world.members},
            {
                "election_id": GENESIS_T + 28800,
                "set": world.second,
                "members": {pid: (10_003 * NANO, False) for pid in pool_ids()},
            },
        ]
    )

    def lagging(url, method, /, **params):
        answer = real(url, method, **params)
        if method == "getAddressInformation" and params["address"] == elections.ELECTOR:
            answer = dict(answer, data=base64.b64encode(lib.serialize_boc(other)).decode())
        return answer

    monkeypatch.setattr(world.operations.nodes[1], "rpc", lagging)
    with pytest.raises(ops.Unknown, match="disagree"):
        elections.sweep_prerequisites(world.args, world.operations)


# ---------------------------------------------------------------- dry run, sweep, record


def test_the_dry_run_checks_everything_and_signs_nothing(world, capsys):
    report = run_sweep(world, dry_run=True)
    assert report["signed"] is False and world.signed == [] and world.chain.sent == []
    assert not world.operations.journal.path(elections.SWEEP_ID).exists()
    transfer = report["transfer"]
    assert (transfer["mode"], transfer["value"], transfer["bounce"]) == (160, 0, False)
    assert transfer["destination"] == BLACK and transfer["seqno"] == 0
    assert report["burns_at_most_nanotos"] == 80_151 * NANO
    assert "only by the coordinator" in report["assumption"]
    assert json.loads(capsys.readouterr().out)["dry_run"] is True


def test_the_sweep_signs_mode_160_and_settles_with_its_burn_block(world, tmp_path):
    with pytest.raises(ops.OperationRefused, match="fetch block"):
        run_sweep(world)
    assert world.signed == [{"to": BLACK, "amount": "0", "bounce": False, "mode": 160}]
    record = world.operations.journal.record(elections.SWEEP_ID)
    _, evidence = world.operations.settle(record)
    block = tmp_path / "burn-block.boc"
    block.write_bytes(world.burn_block(evidence))
    record_args = argparse.Namespace(
        **dict(
            vars(world.args),
            command="record",
            id=elections.SWEEP_ID,
            settled=True,
            failed=None,
            abandoned=False,
            checkpoint=False,
            hint=evidence["wallet_tx"],
            block_boc=block,
        )
    )
    elections.manual(record_args, world.operations)
    settled = world.operations.journal.record(elections.SWEEP_ID)
    assert settled["state"] == "settled"
    assert settled["evidence"]["burn"]["value_flow"]["burned"] == evidence["burned_nanotos"]
    assert world.chain.account(BOOT)["deleted"]
    # Asking again reports the settled sweep; another id is refused.
    assert run_sweep(world)["state"] == "settled"
    with pytest.raises(lib.TestnetError, match="already swept"):
        run_sweep(world, id="sweep-two")


def test_record_without_the_block_leaves_the_sweep_open(world):
    with pytest.raises(ops.OperationRefused):
        run_sweep(world)
    record = world.operations.journal.record(elections.SWEEP_ID)
    _, evidence = world.operations.settle(record)
    with pytest.raises(ops.OperationRefused, match="not settled"):
        world.operations.record_settled(elections.SWEEP_ID, evidence["wallet_tx"])
    assert world.operations.journal.record(elections.SWEEP_ID)["state"] == "broadcast"


def test_a_block_file_is_only_for_a_sweep(world, tmp_path):
    world.operations.journal.append("fund-x", {"state": "signed", "kind": "fund", "wallet": BOOT})
    args = argparse.Namespace(
        **dict(
            vars(world.args),
            command="record",
            id="fund-x",
            settled=True,
            failed=None,
            abandoned=False,
            checkpoint=False,
            hint="00",
            block_boc=tmp_path / "x",
        )
    )
    with pytest.raises(lib.TestnetError, match="not a sweep"):
        elections.manual(args, world.operations)


def swept(world, tmp_path):
    with pytest.raises(ops.OperationRefused):
        run_sweep(world)
    record = world.operations.journal.record(elections.SWEEP_ID)
    _, evidence = world.operations.settle(record)
    world.operations.record_settled(
        elections.SWEEP_ID, evidence["wallet_tx"], ops.burn_expect(world.burn_block(evidence))
    )


@pytest.mark.parametrize("dry_run", [True, False])
def test_fund_is_refused_after_the_sweep_even_as_a_dry_run(world, tmp_path, dry_run):
    swept(world, tmp_path)
    signed = len(world.signed)
    args = argparse.Namespace(
        **dict(
            vars(world.args),
            to=operator_of("node-1"),
            amount="1",
            label="late",
            op_id=None,
            dry_run=dry_run,
        )
    )
    with pytest.raises(lib.TestnetError, match="has been swept"):
        elections.fund(args, world.operations, 2)
    assert len(world.signed) == signed


# ---------------------------------------------------------------- owner-funded paths


def top_up_args(world, **changes):
    base = dict(
        vars(world.args), name="node-1", id="top-up-node-1-1", new=True, amount="2", dry_run=False
    )
    base.update(changes)
    return argparse.Namespace(**base)


def test_a_top_up_after_the_sweep_comes_from_the_pool_owner(world, tmp_path, capsys):
    swept(world, tmp_path)
    before = world.chain.account(operator_of("node-1"))["balance"]
    capsys.readouterr()
    assert elections.top_up(top_up_args(world, dry_run=True), world.operations, 2) == {
        "dry_run": True
    }
    # An active wallet: the one line, and no word about deployment.
    assert capsys.readouterr().out == (
        f"dry run: top-up-node-1-1: 2.000000000 TOS from {owner_of('node-1')} to "
        f"{operator_of('node-1')}; nothing signed\n"
    )
    assert not world.operations.journal.path("top-up-node-1-1").exists()
    result = elections.top_up(top_up_args(world), world.operations, 2)
    assert set(result) == {"id", "name", "owner", "operator", "nanotos", "owner_tx", "operator_tx"}
    record = world.operations.journal.record("top-up-node-1-1")
    assert record["kind"] == "owner-fund" and record["wallet"] == owner_of("node-1")
    assert record["bounce"] is False and record["state"] == "settled"
    assert world.signed[-1] == {
        "to": operator_of("node-1"),
        "amount": "2.000000000",
        "bounce": False,
        "mode": 3,
    }
    assert world.chain.account(operator_of("node-1"))["balance"] == before + 2 * NANO
    assert result["operator_tx"] == record["evidence"]["destination_tx"]
    # The same id reports, never funds twice; --new on it is refused.
    elections.top_up(top_up_args(world, new=False), world.operations, 2)
    assert world.chain.account(operator_of("node-1"))["balance"] == before + 2 * NANO
    with pytest.raises(lib.TestnetError, match="exists"):
        elections.top_up(top_up_args(world), world.operations, 2)


@pytest.mark.parametrize(
    "change, message",
    [
        ({"amount": "0"}, "positive"),
        ({"amount": "4"}, "cannot pay"),  # 5 TOS: 4 + a 1 TOS withdrawal message + fee
        ({"name": "node-9"}, "records no pool"),
        ({"new": False}, "create a top-up with --new"),
    ],
)
def test_a_top_up_is_refused_before_signing(world, change, message):
    for dry_run in (True, False):
        with pytest.raises(lib.TestnetError, match=message):
            elections.top_up(top_up_args(world, dry_run=dry_run, **change), world.operations, 2)
    assert world.signed == []


def test_a_top_up_is_refused_for_a_frozen_operator_wallet(world):
    # Frozen: the node reports the state and a state hash, no code and no data.
    world.chain.account(operator_of("node-1")).update(state="frozen", code=None, data=None)
    for dry_run in (True, False):
        with pytest.raises(lib.TestnetError, match="is frozen, neither active nor uninitialized"):
            elections.top_up(top_up_args(world, dry_run=dry_run), world.operations, 2)
    assert world.signed == [] and world.chain.sent == []


def test_a_top_up_is_refused_for_an_active_account_that_is_no_wallet(world):
    world.chain.account(operator_of("node-1")).update(code=None, data=None)
    for dry_run in (True, False):
        with pytest.raises(lib.TestnetError, match="active but holds no wallet code"):
            elections.top_up(top_up_args(world, dry_run=dry_run), world.operations, 2)
    assert world.signed == [] and world.chain.sent == []


def test_load_is_funded_by_the_owner_never_the_bootstrap_wallet(world, monkeypatch):
    calls = []
    monkeypatch.setattr(elections, "owner_transfer", lambda *a, **kw: calls.append((a, kw)))
    args = argparse.Namespace(
        **dict(vars(world.args), state=str(world.ceremony / "state"), funding_owner="node-2")
    )
    driver = object.__new__(elections.LoadDriver)
    driver.args, driver.operations, driver.global_id = args, world.operations, 2
    driver.fund_from_owner("0:" + "46" * 32, 4 * NANO, "load-wallet", None)
    ((a, kw),) = calls
    assert a[3] == "node-2" and a[5] == "owner-fund" and a[7] == 4 * NANO
    assert kw["bounce"] is False
    assert BOOT not in json.dumps([list(map(str, a)), {k: str(v) for k, v in kw.items()}])
    # Its prerequisite keeps the owner's withdrawal money: 5 TOS cannot pay 5 more.
    with pytest.raises(lib.TestnetError, match="cannot pay"):
        a[9]()
    calls.clear()
    driver.fund_from_owner("0:" + "46" * 32, 2 * NANO, "load-wallet", None)
    calls[0][0][9]()


def test_load_stops_when_the_funding_owner_runs_low(world, monkeypatch):
    args = argparse.Namespace(
        **dict(
            vars(world.args),
            state=str(world.ceremony / "state"),
            funding_owner="node-2",
            owner_floor="100",
            watch_rpc=[],
            wallet_floor="0.000000001",
            relayer_floor="0.000000001",
        )
    )
    driver = object.__new__(elections.LoadDriver)
    driver.args, driver.operations, driver.global_id = args, world.operations, 2
    driver.refill_error = None
    driver.chain = elections.Chain("http://a", world.chain.node("http://a").rpc)
    monkeypatch.setattr(elections, "head_age", lambda chain: 0)
    reason = driver.check_safety(operator_of("node-1"), [])
    assert reason and "funding owner" in reason
    args.owner_floor = "1"
    assert driver.check_safety(operator_of("node-1"), []) is None


def test_the_sweep_mode_reaches_the_wallet_script(tmp_path):
    seen = []

    def fake_run(argv, cwd, capture_output, text):
        seen.append(argv)
        (Path(cwd) / "query.boc").write_bytes(b"boc")
        return argparse.Namespace(returncode=0, stdout="", stderr="")

    key = tmp_path / "k.pk"
    key.write_bytes(b"\x01" * 32)
    args = argparse.Namespace(tos_root=str(tmp_path), fift="fift")
    import importlib

    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    fresh.sign_wallet_v3(args, 2, key, b"a" * 36, BLACK, 0, 3, "0", False, run=fake_run, mode=160)
    fresh.sign_wallet_v3(args, 2, key, b"a" * 36, BLACK, 0, 3, "1", False, run=fake_run)
    sweep_argv, plain_argv = seen
    assert sweep_argv[sweep_argv.index("-m") + 1] == "160" and "-n" in sweep_argv
    assert sweep_argv[sweep_argv.index("signer") + 4] == "0"
    assert "-m" not in plain_argv


# ---------------------------------------------------------------- owner-fund to a named destination

PRI = "0:" + "a1" * 32


def owner_fund_args(world, **changes):
    base = dict(
        vars(world.args),
        name="node-1",
        id="pri-e6-sender-b",
        new=True,
        to=PRI,
        amount="2",
        purpose="pri e6 sender-b",
        dry_run=False,
    )
    base.update(changes)
    return argparse.Namespace(**base)


def test_an_owner_funds_a_named_undeployed_wallet(world):
    before = world.chain.account(owner_of("node-1"))["balance"]
    assert elections.owner_fund(owner_fund_args(world, dry_run=True), world.operations, 2) == {
        "dry_run": True
    }
    assert not world.operations.journal.path("pri-e6-sender-b").exists()
    assert world.signed == []
    result = elections.owner_fund(owner_fund_args(world), world.operations, 2)
    record = world.operations.journal.record("pri-e6-sender-b")
    assert record["kind"] == "owner-fund" and record["wallet"] == owner_of("node-1")
    assert record["destination"] == PRI and record["value"] == 2 * NANO
    assert record["purpose"] == "pri e6 sender-b" and record["label"] == "owner-fund-node-1"
    assert record["bounce"] is False and record["state"] == "settled"
    assert world.signed == [{"to": PRI, "amount": "2.000000000", "bounce": False, "mode": 3}]
    assert world.chain.account(PRI)["balance"] == 2 * NANO
    assert world.chain.account(owner_of("node-1"))["balance"] < before - 2 * NANO
    assert result["destination_tx"] == record["evidence"]["destination_tx"]
    # The same id reports and never funds twice; --new on it is refused.
    elections.owner_fund(owner_fund_args(world, new=False), world.operations, 2)
    assert world.chain.account(PRI)["balance"] == 2 * NANO and len(world.signed) == 1
    with pytest.raises(lib.TestnetError, match="exists"):
        elections.owner_fund(owner_fund_args(world), world.operations, 2)
    # Another transfer under the same id is refused, not merged.
    with pytest.raises(lib.TestnetError, match="another transfer"):
        elections.owner_fund(owner_fund_args(world, new=False, amount="3"), world.operations, 2)


@pytest.mark.parametrize(
    "change, message",
    [
        ({"amount": "0"}, "positive"),
        ({"amount": "-1"}, "TOS|positive|amount"),
        ({"amount": "4"}, "cannot pay"),  # 5 TOS: 4 + a 1 TOS withdrawal message + fee
        # 3.9 + this transfer's 0.1 fee + the 1.1 TOS withdrawal reserve > 5 TOS.
        ({"amount": "3.9"}, "cannot pay"),
        ({"to": PRI + "\n"}, "not a raw"),
        ({"to": owner_of("node-1")}, "node-1's owner"),
        ({"to": owner_of("node-2")}, "node-2's owner"),
        ({"to": pool_of("node-1")}, "node-1's pool"),
        ({"to": BLACK}, "the blackhole"),
        ({"to": elections.ELECTOR}, "the Elector"),
        ({"to": operator_of("node-1")}, "not a workchain-0 address"),
        ({"to": "0:12"}, "not a raw"),
        ({"purpose": ""}, "--purpose"),
        ({"purpose": "Bad\nlabel"}, "--purpose"),
        ({"name": "node-9"}, "records no pool"),
        ({"id": "../x"}, "not an operation id"),
        ({"new": False}, "create a transfer with --new"),
    ],
)
def test_an_owner_fund_is_refused_before_signing_and_leaves_no_record(world, change, message):
    for dry_run in (True, False):
        with pytest.raises(lib.TestnetError, match=message):
            elections.owner_fund(
                owner_fund_args(world, dry_run=dry_run, **change), world.operations, 2
            )
    assert world.signed == []
    assert not world.operations.journal.path("pri-e6-sender-b").exists()
    # Nothing is left open: the owner's other operations still run.
    elections.top_up(top_up_args(world), world.operations, 2)
    assert world.operations.journal.record("top-up-node-1-1")["state"] == "settled"


def test_rewards_go_back_to_a_bootstrap_wallet_that_still_funds(world, monkeypatch):
    before = world.chain.account(BOOT)["balance"]
    elections.owner_fund(owner_fund_args(world, to=BOOT), world.operations, 2)
    assert world.chain.account(BOOT)["balance"] == before + 2 * NANO
    signed = len(world.signed)
    # Swept, it funds nothing any more: money sent there would be stuck.
    swept = {BOOT: "sweep-bootstrap"}
    monkeypatch.setattr(world.operations, "bootstrap_retired", swept.get)
    with pytest.raises(lib.TestnetError, match="funds nothing any more"):
        elections.owner_fund(owner_fund_args(world, to=BOOT, id="again"), world.operations, 2)
    assert len(world.signed) == signed
    assert not world.operations.journal.path("again").exists()


def test_a_transfer_to_a_swept_bootstrap_wallet_is_not_sent_again(world, monkeypatch):
    def stop(op_id, point):
        if point == "signed":
            raise RuntimeError("stopped")

    monkeypatch.setattr(ops, "crash_point", stop)
    with pytest.raises(RuntimeError, match="stopped"):
        elections.owner_fund(owner_fund_args(world, to=BOOT), world.operations, 2)
    # The sweep waits for it, and it is not sent again once a sweep began.
    with pytest.raises(lib.TestnetError, match="pri-e6-sender-b is open"):
        elections.sweep_prerequisites(
            argparse.Namespace(**dict(vars(world.args), id="sweep-bootstrap")), world.operations
        )
    world.operations.journal.append(
        "sweep-bootstrap", {"state": "signed", "kind": "sweep", "wallet": BOOT}
    )
    args = argparse.Namespace(**dict(vars(world.args), command="resubmit", id="pri-e6-sender-b"))
    with pytest.raises(lib.TestnetError, match="funds nothing any more"):
        elections.manual(args, world.operations)


def test_an_owner_fund_leaves_a_second_unit_that_waits(world):
    world.operations.journal.append("principal2-node-1", {"state": "failed"})
    with pytest.raises(lib.TestnetError, match="cannot pay"):
        elections.owner_fund(owner_fund_args(world, to=BOOT), world.operations, 2)
    assert world.signed == []


def test_an_owner_fund_is_refused_while_another_operation_of_the_owner_is_open(world):
    world.operations.journal.append(
        "withdraw-node-1-x", {"state": "signed", "kind": "withdraw", "wallet": owner_of("node-1")}
    )
    with pytest.raises(lib.TestnetError, match="withdraw-node-1-x"):
        elections.owner_fund(owner_fund_args(world), world.operations, 2)
    assert world.signed == []
    assert not world.operations.journal.path("pri-e6-sender-b").exists()


def test_an_owner_fund_with_an_unknown_outcome_is_reconciled_never_resent(world, monkeypatch):
    def lost(boc):
        raise lib.TestnetError("connection reset after the request was written")

    monkeypatch.setattr(world.chain, "send", lost)
    with pytest.raises(lib.TestnetError):
        elections.owner_fund(owner_fund_args(world), world.operations, 2)
    record = world.operations.journal.record("pri-e6-sender-b")
    assert record["state"] == "signed" and record.get("external_hash")
    assert len(world.signed) == 1
    # Running it again neither signs nor sends: the open record sends the operator to reconcile.
    with pytest.raises(lib.TestnetError, match="reconcile"):
        elections.owner_fund(owner_fund_args(world, new=False), world.operations, 2)
    assert len(world.signed) == 1
    # It also fences every other operation of the owner.
    with pytest.raises(lib.TestnetError, match="pri-e6-sender-b"):
        elections.top_up(top_up_args(world), world.operations, 2)
    # And it cannot be abandoned: a signed copy exists.
    with pytest.raises(lib.TestnetError, match="unsigned planned"):
        world.operations.record_abandoned("pri-e6-sender-b")
    assert world.chain.account(PRI)["balance"] == 0


# ---------------------------------------------------------------- external validators that did not stand


def test_a_registered_external_never_funded_is_listed_and_its_allocation_burned(world):
    # node-4 registered at genesis, was never onboarded and never stood.
    forget(world, "node-4")
    without(world, "node-4")
    found = elections.sweep_prerequisites(world.args, world.operations)
    assert found["stood"] == ["node-1", "node-2", "node-3"]
    assert found["not_onboarded"] == ["node-4"] and found["excluded"] == {}
    report = run_sweep(world, dry_run=True)
    assert report["prerequisites"]["not_onboarded"] == ["node-4"]
    # The whole remaining balance, node-4's allocation with it, is burned.
    assert report["burns_at_most_nanotos"] == world.chain.account(BOOT)["balance"]
    with pytest.raises(ops.OperationRefused, match="fetch block"):
        run_sweep(world)
    assert world.signed == [{"to": BLACK, "amount": "0", "bounce": False, "mode": 160}]


def test_a_registered_validator_without_a_pool_is_not_onboarded(world):
    path = world.ceremony / "genesis-records.json"
    path.write_text(json.dumps(json.loads(path.read_text()) + [{"validator_id": "ce" * 32}]))
    found = elections.sweep_prerequisites(world.args, world.operations)
    assert found["not_onboarded"] == ["validator id " + "ce" * 8 + " (no pool recorded)"]


def test_a_funded_external_that_never_stood_refuses_until_excluded(world):
    without(world, "node-4")
    with pytest.raises(lib.TestnetError, match=r"lacks the pools of \['node-4'\]"):
        run_sweep(world)
    assert world.signed == []
    # A dry run checks the exclusion and records nothing.
    report = run_sweep(world, dry_run=True, exclude=["node-4"], reason="host never came up")
    assert report["prerequisites"]["excluded"] == {"node-4": "host never came up"}
    assert not world.operations.journal.path("sweep-exclude-node-4").exists()
    with pytest.raises(ops.OperationRefused, match="fetch block"):
        run_sweep(world, exclude=["node-4"], reason="host never came up")
    record = world.operations.journal.record("sweep-exclude-node-4")
    assert record["state"] == "settled" and record["kind"] == elections.SWEEP_EXCLUSION_KIND
    assert record["pool"] == pool_of("node-4") and record["reason"] == "host never came up"
    assert "withdrawn later" in record["note"]
    assert world.signed == [{"to": BLACK, "amount": "0", "bounce": False, "mode": 160}]
    # Later checks honor the recorded exclusion without --exclude.
    found = elections.sweep_prerequisites(world.args, world.operations)
    assert found["excluded"] == {"node-4": "host never came up"}


@pytest.mark.parametrize("name", ["node-1", "node-4"])
def test_the_sweep_waits_for_the_second_unit(world, name):
    """Staged funding: a pool's second unit (fund-second-, principal2-, after
    election 1) is part of its onboarding; the sweep refuses until it settled."""
    forget(world, name, ("principal2",))
    with pytest.raises(lib.TestnetError, match=f"principal2-{name} is not settled"):
        elections.sweep_prerequisites(world.args, world.operations)


def test_a_half_onboarded_external_can_be_excluded(world):
    forget(world, "node-4", ("principal",))
    without(world, "node-4")
    found = elections.sweep_prerequisites(world.args, world.operations, {"node-4": "no principal"})
    assert found["stood"] == ["node-1", "node-2", "node-3"]
    assert found["excluded"] == {"node-4": "no principal"}


def test_an_excluded_pool_may_still_be_in_a_set(world):
    found = elections.sweep_prerequisites(world.args, world.operations, {"node-4": "late"})
    assert "node-4" not in found["stood"] and found["excluded"] == {"node-4": "late"}


@pytest.mark.parametrize(
    "exclude, reason, message",
    [
        (["node-1"], "down", "team pool: a genesis validator is never excluded"),
        (["node-4"], None, "--exclude needs --reason"),
        (["node-4"], "  ", "--exclude needs --reason"),
        ([], "why", "--reason goes with --exclude"),
        (["node 4"], "why", "not a node name"),
    ],
)
def test_an_exclusion_is_refused_unless_it_is_well_formed(world, exclude, reason, message):
    without(world, "node-1")
    with pytest.raises(lib.TestnetError, match=message):
        run_sweep(world, exclude=exclude, reason=reason)
    assert world.signed == []
    assert not world.operations.journal.path("sweep-exclude-node-1").exists()


def test_a_never_funded_external_needs_no_exclusion(world):
    forget(world, "node-4")
    without(world, "node-4")
    with pytest.raises(lib.TestnetError, match="never funded: it needs no exclusion"):
        run_sweep(world, exclude=["node-4"], reason="gone")
    assert not world.operations.journal.path("sweep-exclude-node-4").exists()


def test_an_exclusion_is_not_recorded_while_another_prerequisite_fails(world):
    without(world, "node-4")
    world.chain.config[5] = None
    with pytest.raises(lib.TestnetError, match="ConfigParam 5"):
        run_sweep(world, exclude=["node-4"], reason="host never came up")
    assert not world.operations.journal.path("sweep-exclude-node-4").exists()
    assert world.signed == []


@pytest.mark.parametrize("dry_run", [True, False])
def test_an_exclusion_of_a_name_without_a_pool_is_refused_up_front(world, dry_run):
    without(world, "node-4")
    with pytest.raises(lib.TestnetError, match="node-9 has no pool in pools.json"):
        run_sweep(world, dry_run=dry_run, exclude=["node-9"], reason="unknown")
    assert world.signed == [] and world.chain.sent == []
    assert not world.operations.journal.path("sweep-exclude-node-9").exists()


# ---------------------------------------------------------------- a seat moved to a new wallet

MOVED = "-1:" + "6a" * 32


def hold_role(world, name, wallet):
    """NAME's pool on the fake chain, with `wallet` in its validator role (get_roles)."""
    world.chain.account(pool_of(name))["data"] = lib.cell_from_bits(
        elections.address_bits(owner_of(name)) + elections.address_bits(wallet)
    )


def record_change(world, name, previous, wallet, pool=None):
    """One line of validator-changes.jsonl, as change-validator appends it."""
    entry = {
        "id": f"change-{name}-{wallet[3:7]}",
        "name": name,
        "pool": pool or pool_of(name),
        "previous": previous,
        "validator": wallet,
    }
    with (world.ceremony / lib.VALIDATOR_CHANGES_FILE).open("a") as out:
        out.write(json.dumps(entry) + "\n")


@pytest.fixture
def roles(world):
    """The world, whose pools answer get_roles with their recorded roles."""
    return world


def test_a_top_up_pays_the_wallet_holding_the_role_on_chain(roles, tmp_path):
    world = roles
    swept(world, tmp_path)
    hold_role(world, "node-1", MOVED)
    world.chain.wallet(MOVED, NANO)
    old = world.chain.account(operator_of("node-1"))["balance"]
    # No validator-changes.jsonl at all (a crash lost the line): the chain decides.
    assert not (world.ceremony / lib.VALIDATOR_CHANGES_FILE).exists()
    elections.top_up(top_up_args(world), world.operations, 2)
    assert world.signed[-1]["to"] == MOVED
    assert world.chain.account(MOVED)["balance"] == 3 * NANO
    assert world.chain.account(operator_of("node-1"))["balance"] == old


def test_a_top_up_after_a_move_back_pays_the_first_wallet(roles, tmp_path):
    world = roles
    swept(world, tmp_path)
    record_change(world, "node-1", operator_of("node-1"), MOVED)
    record_change(world, "node-1", MOVED, operator_of("node-1"))
    old = world.chain.account(operator_of("node-1"))["balance"]
    elections.top_up(top_up_args(world), world.operations, 2)
    assert world.signed[-1]["to"] == operator_of("node-1")
    assert world.chain.account(operator_of("node-1"))["balance"] == old + 2 * NANO


def test_no_top_up_while_the_owner_holds_the_role(roles, tmp_path):
    world = roles
    swept(world, tmp_path)
    hold_role(world, "node-1", owner_of("node-1"))
    signed = len(world.signed)
    for dry_run in (True, False):
        with pytest.raises(lib.TestnetError, match="held by its owner"):
            elections.top_up(top_up_args(world, dry_run=dry_run), world.operations, 2)
    assert len(world.signed) == signed


def answering(world, nodes, address, **changes):
    """The given validators answer getAddressInformation of `address` with `changes`."""
    for index in nodes:
        node = world.operations.nodes[index]

        def changed(url, method, /, _real=node.rpc, **params):
            answer = _real(url, method, **params)
            if method == "getAddressInformation" and params["address"] == address:
                answer = dict(answer, **changes)
            return answer

        node.rpc = changed


def test_a_top_up_reaches_an_undeployed_wallet_holding_the_role(roles, capsys):
    world = roles
    hold_role(world, "node-1", MOVED)
    # The new host's wallet is only an address: nothing was ever sent to it.
    assert MOVED not in world.chain.accounts
    assert world.operations.state(MOVED) == "uninitialized"
    assert world.operations.identity(MOVED) is None
    note = elections.NOT_DEPLOYED_NOTE
    capsys.readouterr()
    assert elections.top_up(top_up_args(world, dry_run=True), world.operations, 2) == {
        "dry_run": True,
        "operator_state": "uninitialized",
        "note": note,
    }
    out = capsys.readouterr().out
    assert f"to {MOVED}; nothing signed" in out and "not deployed yet (uninitialized)" in out
    assert world.signed == [] and world.chain.sent == []
    assert not world.operations.journal.path("top-up-node-1-1").exists()

    owner_before = world.chain.account(owner_of("node-1"))["balance"]
    old = world.chain.account(operator_of("node-1"))["balance"]
    result = elections.top_up(top_up_args(world), world.operations, 2)
    record = world.operations.journal.record("top-up-node-1-1")
    assert record["kind"] == "owner-fund" and record["wallet"] == owner_of("node-1")
    assert record["destination"] == MOVED and record["value"] == 2 * NANO
    assert record["bounce"] is False and record["state"] == "settled"
    assert world.signed == [{"to": MOVED, "amount": "2.000000000", "bounce": False, "mode": 3}]
    assert result["operator"] == MOVED and result["operator_state"] == "uninitialized"
    assert result["note"] == note
    assert result["operator_tx"] == record["evidence"]["destination_tx"]
    # The credit is a transaction of the undeployed account: compute skipped,
    # aborted, nothing sent back, the whole value kept. It stays undeployed.
    (credit,) = world.operations.history(MOVED, None)
    assert credit["hash"] == result["operator_tx"]
    assert credit["in_source"] == owner_of("node-1") and credit["credit"] == 2 * NANO
    assert credit["compute_success"] is False and credit["aborted"] is True
    assert credit["out"] == [] and credit["end_status"] == "uninit"
    assert world.chain.account(MOVED)["balance"] == 2 * NANO
    assert world.operations.state(MOVED) == "uninitialized"
    assert world.chain.account(operator_of("node-1"))["balance"] == old
    assert world.chain.account(owner_of("node-1"))["balance"] < owner_before - 2 * NANO

    # The same id reports and never funds twice; --new on it is refused.
    again = elections.top_up(top_up_args(world, new=False), world.operations, 2)
    assert again == result and len(world.signed) == 1
    assert world.chain.account(MOVED)["balance"] == 2 * NANO
    with pytest.raises(lib.TestnetError, match="exists"):
        elections.top_up(top_up_args(world), world.operations, 2)
    # Once the wallet has activated itself, the report is the one of an active wallet.
    world.chain.wallet(MOVED, 2 * NANO)
    later = elections.top_up(top_up_args(world, new=False), world.operations, 2)
    assert later == {k: v for k, v in result.items() if k not in ("operator_state", "note")}
    assert len(world.signed) == 1


def test_a_top_up_adds_to_an_undeployed_wallet_that_already_holds_money(roles):
    world = roles
    hold_role(world, "node-1", MOVED)
    world.chain.account(MOVED)["balance"] = NANO // 2
    result = elections.top_up(top_up_args(world), world.operations, 2)
    assert result["operator_state"] == "uninitialized"
    assert world.chain.account(MOVED)["balance"] == NANO // 2 + 2 * NANO


@pytest.mark.parametrize("amount", ["4", "3.9"])
def test_the_owner_keeps_its_reserve_when_the_wallet_is_undeployed(roles, amount):
    world = roles
    hold_role(world, "node-1", MOVED)
    for dry_run in (True, False):
        with pytest.raises(lib.TestnetError, match="cannot pay"):
            elections.top_up(
                top_up_args(world, dry_run=dry_run, amount=amount), world.operations, 2
            )
    assert world.signed == [] and world.chain.sent == []
    assert world.chain.account(MOVED)["balance"] == 0


def test_a_frozen_wallet_holding_the_role_is_refused(roles):
    world = roles
    hold_role(world, "node-1", MOVED)
    world.chain.account(MOVED).update(state="frozen", balance=NANO)
    for dry_run in (True, False):
        with pytest.raises(lib.TestnetError, match=f"{MOVED} is frozen"):
            elections.top_up(top_up_args(world, dry_run=dry_run), world.operations, 2)
    assert world.signed == [] and world.chain.sent == []


@pytest.mark.parametrize(
    "changes",
    [{"state": "frozen"}, {"state": "active"}, {"code": "te6cckEBAQEAAgAAAEysuc0="}],
    ids=["frozen", "active", "code"],
)
def test_the_validators_must_agree_on_the_state_of_the_operator_wallet(roles, changes):
    world = roles
    hold_role(world, "node-1", MOVED)
    answering(world, [1], MOVED, **changes)
    for dry_run in (True, False):
        with pytest.raises(ops.Unknown, match="disagree"):
            elections.top_up(top_up_args(world, dry_run=dry_run), world.operations, 2)
    assert world.signed == [] and world.chain.sent == []


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"code": "te6cckEBAQEAAgAAAEysuc0="}, "uninitialized with code or data"),
        ({"data": "te6cckEBAQEAAgAAAEysuc0="}, "uninitialized with code or data"),
        ({"state": "nonexist"}, "is nonexist, neither active nor uninitialized"),
    ],
)
def test_an_answer_that_is_not_an_undeployed_account_is_refused(roles, changes, message):
    world = roles
    hold_role(world, "node-1", MOVED)
    answering(world, [0, 1], MOVED, **changes)
    for dry_run in (True, False):
        with pytest.raises(lib.TestnetError, match=message):
            elections.top_up(top_up_args(world, dry_run=dry_run), world.operations, 2)
    assert world.signed == [] and world.chain.sent == []


def test_the_sweep_checks_the_recovery_fee_of_the_wallet_holding_the_role(roles):
    world = roles
    hold_role(world, "node-1", MOVED)
    world.chain.wallet(MOVED, NANO)
    with pytest.raises(lib.TestnetError, match="op-node-1 holds 1.000000000 TOS"):
        elections.sweep_prerequisites(world.args, world.operations)
    world.chain.wallet(MOVED, elections.FIRST_RECOVERY_NANOTOS + NANO)
    found = elections.sweep_prerequisites(world.args, world.operations)
    assert found["operator_balances_nanotos"]["node-1"] == elections.FIRST_RECOVERY_NANOTOS + NANO


def test_the_change_history_of_a_pool(world):
    ceremony = world.ceremony
    assert lib.change_wallets(ceremony, "node-1", pool_of("node-1")) == []
    record_change(world, "node-2", operator_of("node-2"), MOVED)  # not node-1's
    record_change(world, "node-1", operator_of("node-1"), MOVED)
    record_change(world, "node-1", MOVED, operator_of("node-1"))
    # A vacancy's owner takeover is not in the file: a later change from the owner
    # is still history, not an inconsistency.
    record_change(world, "node-1", owner_of("node-1"), MOVED)
    assert lib.change_wallets(ceremony, "node-1", pool_of("node-1")) == [
        operator_of("node-1"),
        MOVED,
        owner_of("node-1"),
    ]


def test_a_change_of_another_pool_is_refused(world):
    record_change(world, "node-1", operator_of("node-1"), MOVED, pool="-1:" + "99" * 32)
    with pytest.raises(lib.TestnetError, match="names pool"):
        lib.change_wallets(world.ceremony, "node-1", pool_of("node-1"))


@pytest.mark.parametrize(
    "line, message",
    [
        ("{not json", "is not JSON"),
        (json.dumps({"name": "node-1", "pool": "p", "previous": "a"}), "needs name, pool"),
    ],
)
def test_an_unreadable_change_file_is_refused(world, line, message):
    (world.ceremony / lib.VALIDATOR_CHANGES_FILE).write_text(line + "\n")
    with pytest.raises(lib.TestnetError, match=message):
        lib.change_wallets(world.ceremony, "node-1", pool_of("node-1"))


# ---------------------------------------------------------------- a settled step is that step

OTHER = "-1:" + "5e" * 32


def paid_elsewhere(w, label):
    """A bootstrap payment to another account, settled under `label`, as `fund --id`
    journals it."""
    plan = {"kind": "fund", "wallet": BOOT, "destination": OTHER, "value": NANO, "label": "x"}
    w.operations.journal.append(label, dict(plan, state="planned"))
    w.operations.journal.append(label, {"state": "settled"})


def an_unfunded_standby(w):
    """node-4 as a standby that was never promoted and never funded."""
    standby = pool_of("node-4").split(":")[1]
    (w.ceremony / elections.STANDBY_SET_FILE).write_text(json.dumps([{"validator_id": standby}]))
    forget(w, "node-4")
    without(w, "node-4")
    return standby


@pytest.mark.parametrize("squatted", ["fund-op", "fund-owner"])
def test_the_sweep_waits_for_a_standbys_funding_whatever_is_named_like_it(world, squatted):
    """The sweep burns what the bootstrap wallet still holds, a standby's funding
    included. Two payments to other accounts under the names of that funding are not
    the funding: nothing is signed, with --test-ended as without."""
    w = world
    an_unfunded_standby(w)
    for step in ("fund-op", "fund-owner"):
        if step == squatted:
            paid_elsewhere(w, f"{step}-node-4")
        else:
            settle(w, "node-4", step)
    message = f"^operation {squatted}-node-4 is settled and is not the step its name says"
    for dry in (True, False):
        with pytest.raises(ops.OperationRefused, match=message) as refused:
            run_sweep(w, dry_run=dry, test_ended=True)
        assert "'destination'" in str(refused.value)
    # Without --test-ended the sweep waits for the standby itself.
    with pytest.raises(lib.TestnetError, match="may still be promoted"):
        run_sweep(w, dry_run=True)
    assert w.signed == [] and w.chain.sent == []
    assert w.operations.journal.record("sweep-bootstrap")["state"] == "planned"
    # The same standby with its funding as its own commands journal it.
    settle(w, "node-4", squatted)
    run_sweep(w, dry_run=True, test_ended=True)


@pytest.mark.parametrize("squatted", ["fund-op", "fund-owner", "fund-promote", "principal"])
def test_the_sweep_holds_a_late_promoted_standby_to_its_own_steps(world, squatted):
    """After the test a promoted standby without its second unit is excluded, once
    its funding, its promotion's funding and its principal are settled: each as
    that step."""
    w = world
    standby = an_unfunded_standby(w)
    promotion = {"name": "node-4", "validator_id": standby, "vacated": "node-3"}
    elections._append_jsonl(
        w.ceremony, elections.PROMOTIONS_FILE, dict(promotion, state="complete")
    )
    for step in ("fund-op", "fund-owner", "fund-promote", "principal"):
        if step == squatted:
            paid_elsewhere(w, f"{step}-node-4")
        else:
            settle(w, "node-4", step)
    message = f"^operation {squatted}-node-4 is settled and is not the step its name says"
    with pytest.raises(ops.OperationRefused, match=message):
        run_sweep(w, dry_run=True, test_ended=True)
    settle(w, "node-4", squatted)
    standing = elections.sweep_standing(
        w.ceremony, w.operations.journal, states(w), test_ended=True
    )
    assert standing["exclusions"]["node-4"].startswith("promoted late")


@pytest.mark.parametrize("step", elections.ONBOARDING_STEPS)
def test_the_sweep_holds_a_seat_to_its_own_steps_and_can_still_exclude_it(world, step):
    w = world
    paid_elsewhere(w, f"{step}-node-4")
    message = f"^operation {step}-node-4 is settled and is not the step its name says"
    with pytest.raises(ops.OperationRefused, match=message):
        run_sweep(w, dry_run=True)
    assert w.signed == []
    # The exclusion is the way on for a pool whose records are not its steps: it
    # asks only whether anything was journaled for the pool.
    without(w, "node-4")
    report = run_sweep(w, dry_run=True, exclude=["node-4"], reason="its records are not its steps")
    assert report["prerequisites"]["excluded"] == {"node-4": "its records are not its steps"}


def test_a_pool_with_a_record_under_a_steps_name_is_not_listed_as_never_funded(world):
    w = world
    forget(w, "node-4")
    without(w, "node-4")
    assert elections.sweep_prerequisites(w.args, w.operations)["not_onboarded"] == ["node-4"]
    paid_elsewhere(w, "fund-op-node-4")
    with pytest.raises(ops.OperationRefused, match="^operation fund-op-node-4 is settled and is"):
        elections.sweep_prerequisites(w.args, w.operations)


def test_the_second_unit_stays_reserved_until_its_own_principal_settled(world):
    """A payment under the name of the second principal does not release what
    waits in the owner's wallet for second-unit."""
    w = world
    forget(w, "node-1", ("principal2",))
    paid_elsewhere(w, "principal2-node-1")
    message = "^operation principal2-node-1 is settled and is not the step its name says"
    with pytest.raises(ops.OperationRefused, match=message):
        elections.owner_fund(owner_fund_args(w, to=BOOT), w.operations, 2)
    with pytest.raises(ops.OperationRefused, match=message):
        elections.reserved_second_unit(w.args, w.operations, "node-1")
    assert w.signed == []
    forget(w, "node-1", ("principal2",))
    amounts = lib.pool_amounts(PROFILE, True)
    assert elections.reserved_second_unit(w.args, w.operations, "node-1") == amounts["second_unit"]
    settle(w, "node-1", "principal2")
    assert elections.reserved_second_unit(w.args, w.operations, "node-1") == 0
    # Nor is what waits sized by a payment under the name of its funding.
    forget(w, "node-1", ("fund-second", "principal2"))
    assert elections.reserved_second_unit(w.args, w.operations, "node-1") == 0
    paid_elsewhere(w, "fund-second-node-1")
    with pytest.raises(ops.OperationRefused, match="^operation fund-second-node-1 is settled"):
        elections.reserved_second_unit(w.args, w.operations, "node-1")
