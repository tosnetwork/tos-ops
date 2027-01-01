"""Seats and their pool owners: who signs for an owner, and what a seat whose owner
signs on an offline machine may do."""

import base64
import hashlib
import json
import re
from pathlib import Path
from threading import Barrier, Event, Thread
from types import SimpleNamespace

import offline_owner
import pytest
import tos_lib as lib
import validator_host as vh
from ops_support import unplanned_profile
from test_elections import (  # noqa: F401 (the fixtures)
    AUTH_TAG,
    REAL_ENSURE_POOL_OWNER,
    boarding,
    change_args,
    change_body_stub,
    change_pool_behaviour,
    elections,
    elector_idle,
    onboard,
    pinned_tos,
    pool_behaviour,
    withdraw_args,
    withdraw_body_stub,
)
from test_onefile_submission import (  # noqa: F401 (code is a fixture)
    code,
    intake,
    make_bundle,
    ok_bundle,
    roster,
)

NANO = 10**9
ops = elections.ops


# ---------------------------------------------------------------- a seat without the marker


def journal_trace(b) -> list:
    """Every journal record without its wall-clock stamp: the signed bytes, the
    parameters and the settlement evidence of every operation."""
    return [
        {k: v for k, v in record.items() if k != "utc"}
        for record in b["ops"].journal.all()
        if record
    ]


# The digest of everything a seat with a coordinator-held owner key signs, sends and
# records through onboarding, a withdrawal, a top-up, a transfer and a validator
# change, taken on the tree before a seat could be recorded any other way.
COORDINATOR_OWNER_TRACE = "0dffea2665c8ae896c6e5c58642216121b7fe71da06c6da341c9efd9f55fbce4"


def test_a_seat_without_the_marker_signs_sends_and_records_the_same_bytes(
    boarding,  # noqa: F811
    withdraw_body_stub,  # noqa: F811
    change_body_stub,  # noqa: F811
    monkeypatch,
):
    b = boarding
    # This chain has no Elector to ask what a pool must keep.
    monkeypatch.setattr(elections, "keeps_its_principal", lambda *a: None)
    chain, owner = b["chain"], b["owner"]
    onboard(b)
    pool = elections.read_pools(b["ceremony"])["node-1"]["pool"]
    elector_idle(chain)
    chain.behaviour[pool] = pool_behaviour(owner)
    elections.withdraw(withdraw_args(b), b["ops"], 2)
    top_up = dict(vars(b["args"]), id="top-up-1", new=True, amount="1", dry_run=False)
    elections.top_up(elections.argparse.Namespace(**top_up), b["ops"], 2)
    transfer = dict(
        vars(b["args"]),
        id="transfer-1",
        new=True,
        to="0:" + "a1" * 32,
        amount="1",
        purpose="a test",
        dry_run=False,
    )
    elections.owner_fund(elections.argparse.Namespace(**transfer), b["ops"], 2)
    chain.behaviour[pool] = change_pool_behaviour(owner)
    elections.change_validator(change_args(b), b["ops"], 2)
    journal = journal_trace(b)
    # Since that tree a role change also keeps where the wallet's history stood at its
    # plan. Nothing else of the trace may differ.
    changes = [r for r in journal if r["kind"] == "change-validator"]
    assert len(changes) == 1 and changes[0].pop("plan_head")
    trace = {
        "pools": (b["ceremony"] / "pools.json").read_text(),
        "wallets": (b["ceremony"] / "wallets.json").read_text(),
        "sent": chain.sent,
        "journal": journal,
    }
    assert len(chain.sent) == 10
    digest = hashlib.sha256(json.dumps(trace, sort_keys=True).encode()).hexdigest()
    assert digest == COORDINATOR_OWNER_TRACE


# ---------------------------------------------------------------- a seat with an offline owner

# From a walk of the wallet's own command-line tool on a local chain: the owner
# wallet, the operator its identity file names for the pool "main", and the pool
# that tool derived and deployed for the two.
WALK_OWNER = "0:c9014d93b4fb883ad89e1897530433190dcd52afc84c98cbbb45cc5f1857b682"
WALK_OPERATOR = "-1:1241605000de254aa136f2a20cc46ea86513b4eafc7cc30fc8646cd9a2d6c34d"
WALK_POOL = "-1:b50db61ecd365af6f7efafaced60524fd3fa11378fd1a33782ead616d1ed988e"
# Not the walk's: the AUTH tag of the network these ceremonies are for, which an
# owner wallet must be made for.
WALK_NAMESPACE = AUTH_TAG
OTHER_OWNER = "0:" + "d5" * 32
SEAT = "main"


def walk_identity(**changes) -> dict:
    """That wallet's identity file, without its two public keys (nothing here reads
    them)."""
    identity = {
        "schema": "tos-quantum-self-pay-identity-v2",
        "name": "owner-walk-wallet",
        "address": WALK_OWNER,
        "global_id": 2,
        "namespace": WALK_NAMESPACE,
        "wallet_id": 42,
        "pools": [{"name": SEAT, "initial_operator": WALK_OPERATOR}],
    }
    identity.update(changes)
    return identity


def online_config(**changes) -> dict:
    config = {
        "schema": "tos-owner-config-v1",
        "global_id": 2,
        "namespace": WALK_NAMESPACE,
        "ledger": "online-ledger.json",
        "online": {"liteserver_config": "global.config.json"},
    }
    config.update(changes)
    return config


def place_owner_wallet(ceremony, wallet=SEAT, identity=None, config=None):
    """What a person does before `pool --quantum-owner`: the two public files."""
    directory = Path(ceremony) / "owner-wallets" / wallet
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "wallet-identity.json").write_text(json.dumps(identity or walk_identity()))
    (directory / "owner-online.json").write_text(json.dumps(config or online_config()))
    return directory


def write_pool_record(ceremony, name, **fields):
    """A pools.json record written directly, as an earlier run left it."""
    path = Path(ceremony) / "pools.json"
    pools = json.loads(path.read_text()) if path.is_file() else {}
    pools[name] = {**pools.get(name, {}), **fields}
    pools[name] = {k: v for k, v in pools[name].items() if v is not None}
    path.write_text(json.dumps(pools))


def files_of(ceremony) -> dict:
    """Every file of the ceremony but the lock files, by relative path."""
    return {
        str(p.relative_to(ceremony)): p.read_bytes()
        for p in sorted(Path(ceremony).rglob("*"))
        if p.is_file() and not p.name.endswith(".lock")
    }


def refused(b, message, call):
    """`call` is refused with `message`, and nothing was sent, journaled or written."""
    sent, files = list(b["chain"].sent), files_of(b["ceremony"])
    with pytest.raises(lib.OpsError, match=message):
        call()
    assert b["chain"].sent == sent
    assert files_of(b["ceremony"]) == files


def set_role(b, role):
    """Make the offline seat's pool the team's own, an external seat's or a standby's."""
    ceremony, account = b["ceremony"], b["offline_pool"].split(":")[1]
    node = b["pool"].split(":")[1]
    records = [{"validator_id": node}, {"validator_id": account}]
    (ceremony / "genesis-records.json").write_text(json.dumps(records))
    (ceremony / "genesis-set.json").write_text(json.dumps(records[1:] if role == "team" else []))
    (ceremony / elections.STANDBY_SET_FILE).write_text(
        json.dumps(records[1:] if role == "standby" else [])
    )


@pytest.fixture
def offline(boarding, monkeypatch):  # noqa: F811
    """The boarding ceremony (node-1, an owner key held here) with a second seat, the
    team's own pool, recorded with an offline owner. Any signing with a key held
    here, and any owner key made here, fails the test."""
    b = boarding
    place_owner_wallet(b["ceremony"])
    pool = elections.pool_address(
        elections.single_nominator_code(b["tos"]), WALK_OWNER, WALK_OPERATOR
    )
    write_pool_record(
        b["ceremony"],
        SEAT,
        pool=pool,
        owner=WALK_OWNER,
        operator=WALK_OPERATOR,
        owner_kind="quantum-offline",
        owner_wallet=SEAT,
    )
    b["offline_pool"] = pool
    set_role(b, "team")

    def never(*args, **kwargs):
        raise AssertionError("a key held on the coordinator was used or made")

    monkeypatch.setattr(elections, "sign_wallet_v3", never)
    monkeypatch.setattr(elections, "ensure_pool_owner", never)
    b["args"] = elections.argparse.Namespace(**dict(vars(b["args"]), name=SEAT))
    return b


def namespace(b, **fields):
    return elections.argparse.Namespace(**dict(vars(b["args"]), **fields))


def not_yet(operation: str) -> str:
    return (
        f"^{re.escape(operation)} is not available yet for a seat with an offline owner: "
        f"{SEAT} \\(owner {WALK_OWNER}\\); nothing was signed, sent or recorded$"
    )


# ---------------------------------------------------------------- the journal's own paths


def offline_journal_record(b, op_id, state="broadcast", **fields):
    """A journal record of the offline owner's, as a later version writes them."""
    record = {
        "kind": "withdraw",
        "wallet": WALK_OWNER,
        "destination": b["offline_pool"],
        "name": SEAT,
        "value": NANO,
        "signer": "tosctl",
    }
    record.update(fields)
    journal = b["ops"].journal
    journal.append(op_id, dict(record, state="planned"))
    if state != "planned":
        journal.append(op_id, {"state": state})
    return journal.record(op_id)


def manual_args(b, command, **fields):
    base = dict(
        command=command,
        settled=False,
        failed=None,
        abandoned=False,
        checkpoint=False,
        dry_run=False,
        hint="ab" * 32,
        block_boc=None,
    )
    base.update(fields)
    return namespace(b, **base)


MANUAL = {
    "record --settled": ("broadcast", dict(command="record", settled=True)),
    "record --failed": ("broadcast", dict(command="record", failed="c")),
    "record --abandoned": ("planned", dict(command="record", abandoned=True)),
    "resubmit": ("broadcast", dict(command="resubmit")),
    "retry": ("failed", dict(command="retry", reason="again")),
}
# The owner's address alone marks a record, and so does the signer alone: a record
# of that tool whose wallet no seat names is still not one of a key held here.
MARKS = {
    "wallet": dict(signer=None),
    "signer": dict(wallet=OTHER_OWNER),
}


@pytest.mark.parametrize("mark", sorted(MARKS))
@pytest.mark.parametrize("what", sorted(MANUAL))
def test_manual_commands_refuse_an_offline_owners_record(offline, what, mark):
    b = offline
    state, fields = MANUAL[what]
    fields = dict(fields, step="w-1") if what == "retry" else dict(fields, id="w-1")
    record = {k: v for k, v in MARKS[mark].items() if v is not None}
    offline_journal_record(b, "w-1", state, **record)
    if MARKS[mark].get("signer", "") is None:
        # Written without the signer field at all.
        path = b["ops"].journal.path("w-1")
        lines = [json.loads(line) for line in path.read_text().splitlines()]
        lines[0].pop("signer")
        path.write_text("".join(json.dumps(line) + "\n" for line in lines))
    wallet = record.get("wallet", WALK_OWNER)
    refused(
        b,
        f"^{what} is not available for a seat with an offline owner: operation w-1 of seat "
        f"{SEAT} \\(owner {wallet}\\); nothing was signed, sent or recorded$",
        lambda: elections.manual(manual_args(b, **fields), b["ops"]),
    )


def test_no_baseline_for_an_offline_owners_wallet(offline):
    b = offline
    refused(
        b,
        f"^baseline is not available for a seat with an offline owner: wallet {WALK_OWNER} of "
        f"seat {SEAT}",
        lambda: elections.manual(
            manual_args(b, "baseline", wallet=WALK_OWNER, reason="a test"), b["ops"]
        ),
    )


def owner_params(b, **fields):
    params = {
        "kind": "principal",
        "wallet": WALK_OWNER,
        "destination": b["offline_pool"],
        "value": NANO,
        "bounce": True,
        "body_hash": ops.EMPTY_BODY_HASH,
        "state_init_hash": None,
        "name": SEAT,
        "subwallet": 0,
    }
    params.update(fields)
    return params


@pytest.mark.parametrize(
    "params", [{}, {"wallet": OTHER_OWNER, "signer": "tosctl"}], ids=["wallet", "signer"]
)
def test_the_coordinators_signing_run_refuses_an_offline_owner(offline, params):
    b = offline

    def sign(seqno):
        raise AssertionError("signed")

    params = owner_params(b, **params)
    refused(
        b,
        f"^signing principal-{SEAT} on the coordinator is not available for a seat with an "
        f"offline owner: operation principal-{SEAT} of seat {SEAT}",
        lambda: b["ops"].run(f"principal-{SEAT}", params, sign, lambda decoded: None),
    )


def test_no_successor_attempt_is_planned_for_an_offline_owner(offline):
    b = offline
    step = f"deploy-pool-{SEAT}"
    journal = b["ops"].journal
    journal.append(step, {"kind": "deploy-pool", "wallet": WALK_OPERATOR, "state": "planned"})
    journal.append(step, {"state": "failed"})
    refused(
        b,
        f"^a new attempt of {step} is not available for a seat with an offline owner",
        lambda: b["ops"].successor_with(
            step, owner_params(b, kind="owner-deploy-pool"), "a test", ("deploy-pool",)
        ),
    )


def test_reconcile_lists_an_offline_owners_record_and_reads_no_chain_for_it(offline, monkeypatch):
    b = offline
    offline_journal_record(b, "w-1")
    offline_journal_record(b, "w-2", signer=None)
    # A record the signing tool made for a wallet the registry does not name.
    offline_journal_record(b, "w-3", wallet=OTHER_OWNER)
    offline_journal_record(b, "w-4", wallet=OTHER_OWNER, signer=None)

    def never(*args, **kwargs):
        raise AssertionError("the chain was read for an offline owner")

    monkeypatch.setattr(b["ops"], "settle", never)
    monkeypatch.setattr(b["ops"], "history", never)
    report = b["ops"].reconcile([WALK_OWNER, OTHER_OWNER])
    rows = {row["id"]: row for row in report["operations"]}
    assert rows["w-1"]["state"] == "broadcast" and rows["w-1"]["signer"] == "tosctl"
    assert rows["w-3"]["signer"] == "tosctl"
    assert not any("chain" in rows[op_id] for op_id in ("w-1", "w-2", "w-3", "w-4"))
    assert report["offline_owners"] == [
        {"wallet": WALK_OWNER, "seat": SEAT},
        {"wallet": OTHER_OWNER, "seat": None},
    ]
    assert report["unexplained"] == []


def test_an_unknown_owner_kind_stops_the_manual_paths(offline):
    b = offline
    write_pool_record(b["ceremony"], SEAT, owner_kind="ledger")
    with pytest.raises(lib.OpsError, match="unknown owner kind 'ledger'"):
        elections.manual(manual_args(b, "baseline", wallet=b["owner"], reason="a test"), b["ops"])


# ---------------------------------------------------------------- every owner operation


def test_only_these_operations_are_enabled_for_an_offline_owner():
    assert elections.OFFLINE_OWNER_OPERATIONS == frozenset(
        {
            "onboard",
            "onboard --no-host",
            "second-unit",
            "withdraw",
            "return-principal",
            "change-validator",
            "owner-fund",
            "top-up",
            "vacate",
        }
    )


def owner_commands(b):
    """Every command that acts for a pool owner, by the operation it names."""
    o, profile = b["ops"], unplanned_profile()
    steps = elections.journal_steps(b["args"], o, SEAT, profile)
    driver = SimpleNamespace(args=namespace(b, funding_owner=SEAT))
    return {
        "withdraw": lambda: elections.withdraw(withdraw_args(b), o, 2),
        "change-validator": lambda: elections.change_validator(change_args(b), o, 2),
        "top-up": lambda: elections.top_up(
            namespace(b, id="top-up-1", new=True, amount="1", dry_run=False), o, 2
        ),
        "owner-fund": lambda: elections.owner_fund(
            namespace(
                b,
                id="transfer-1",
                new=True,
                to="0:" + "a1" * 32,
                amount="1",
                purpose="a test",
                dry_run=False,
            ),
            o,
            2,
        ),
        "return-principal": lambda: elections.return_principal(
            namespace(b, group=None, dry_run=False), o, 2
        ),
        "vacate": lambda: elections.vacate(namespace(b, reason=None), o, 2),
        "promote": lambda: elections.promote(
            namespace(b, vacated="node-1", cancel=False, summary=None, probes=None), o, 2, profile
        ),
        f"activate-owner-{SEAT}": lambda: elections.fund_and_activate_owner(
            b["args"], o, 2, SEAT, WALK_OWNER, [], {"principal": NANO}, steps
        ),
        "load funding": lambda: elections.LoadDriver.funding_owner(driver),
    }


OWNER_COMMANDS = (
    "withdraw",
    "change-validator",
    "top-up",
    "owner-fund",
    "return-principal",
    "vacate",
    "promote",
    f"activate-owner-{SEAT}",
    "load funding",
)


@pytest.mark.parametrize(
    "operation", [c for c in OWNER_COMMANDS if c not in elections.OFFLINE_OWNER_OPERATIONS]
)
def test_every_owner_operation_is_refused_for_an_offline_owner(offline, operation):
    commands = owner_commands(offline)
    assert sorted(commands) == sorted(OWNER_COMMANDS)
    refused(offline, not_yet(operation), commands[operation])


@pytest.mark.parametrize(
    "operation,message",
    [
        ("withdraw", f"^the principal of {SEAT} is not settled; nothing to withdraw yet$"),
        ("return-principal", f"^{SEAT} never had its first principal: onboard sends it$"),
    ],
)
def test_an_enabled_operation_goes_by_its_own_conditions_and_no_key_held_here(
    offline, operation, message
):
    # The fixture fails on any use of a key held on the coordinator.
    refused(offline, message, owner_commands(offline)[operation])


def test_a_seat_vacated_for_a_standby_must_not_have_an_offline_owner(offline):
    b = offline
    promote = elections.argparse.Namespace(
        **dict(vars(b["args"]), name="node-1", vacated=SEAT, cancel=False, summary=None)
    )
    refused(b, not_yet("promote"), lambda: elections.promote(promote, b["ops"], 2, {}))


def test_the_pool_of_an_offline_owner_is_refilled_without_a_key_held_here(offline, monkeypatch):
    b = offline
    checked = []
    monkeypatch.setattr(elections, "seat_validator", lambda *a: "the seat's validator")
    monkeypatch.setattr(elections, "verify_pool_both", lambda *a: checked.append(a[2:]))
    assert not elections.pool_owner_paths(b["ceremony"], SEAT)["key"].exists()
    assert elections.pool_to_refill(b["args"], b["ops"], SEAT) == (b["offline_pool"], WALK_OWNER)
    assert checked == [(b["offline_pool"], WALK_OWNER, WALK_OPERATOR, "the seat's validator")]


def test_an_offline_owner_is_refused_before_genesis_too(offline):
    (offline["ceremony"] / "genesis-records.json").unlink()
    refused(offline, not_yet("promote"), owner_commands(offline)["promote"])


def test_a_standby_pool_has_no_offline_owner(offline):
    set_role(offline, "standby")
    for operation, command in owner_commands(offline).items():
        refused(
            offline,
            f"^{SEAT} has an offline owner but is a standby pool: only a seat may have one, "
            f"so {re.escape(operation)} is refused$",
            command,
        )


def test_an_external_seat_has_an_offline_owner_as_the_team_pool_has(offline):
    set_role(offline, "external")
    commands = owner_commands(offline)
    for operation in ("withdraw", "return-principal"):
        refused(offline, "first principal|principal of .* is not settled", commands[operation])
    refused(offline, not_yet("promote"), commands["promote"])


def test_a_pool_the_genesis_records_do_not_name_has_no_offline_owner(offline):
    (offline["ceremony"] / "genesis-set.json").write_text("[]")
    (offline["ceremony"] / "genesis-records.json").write_text(
        json.dumps([{"validator_id": offline["pool"].split(":")[1]}])
    )
    refused(
        offline, "is not a validator id in the genesis records", owner_commands(offline)["withdraw"]
    )


# -- the key held here is never made or used for it


def test_no_owner_key_is_made_for_a_seat_with_an_offline_owner(offline):
    def run(*args, **kwargs):
        raise AssertionError("the wallet generator ran")

    refused(
        offline,
        f"^an owner key for {SEAT} is not available for a seat with an offline owner: {SEAT} "
        "has no owner key on this machine; nothing was made, signed, sent or recorded$",
        lambda: REAL_ENSURE_POOL_OWNER(offline["args"], SEAT, 2, [], run=run),
    )
    assert not (offline["ceremony"] / "secret" / f"pool-owner-{SEAT}.pk").exists()
    assert not (offline["ceremony"] / "pool-owners" / f"{SEAT}.addr").exists()


def test_the_owner_key_path_never_signs_for_an_offline_owner(offline):
    b = offline
    refused(
        b,
        f"^signing principal-{SEAT} with the owner key is not available for a seat with an "
        f"offline owner: {SEAT} has no owner key on this machine",
        lambda: elections.owner_transfer(
            b["args"],
            b["ops"],
            2,
            SEAT,
            f"principal-{SEAT}",
            "principal",
            b["offline_pool"],
            NANO,
            None,
            lambda: None,
        ),
    )


# -- seat_owner


def test_seat_owner_answers_both_kinds(offline):
    b = offline
    assert elections.seat_owner(b["ceremony"], "node-1") == (
        "node-1",
        b["owner"],
        "ed25519-coordinator",
        None,
    )
    assert elections.seat_owner(b["ceremony"], SEAT) == (SEAT, WALK_OWNER, "quantum-offline", SEAT)
    assert ops.OWNER_KINDS == ("ed25519-coordinator", "quantum-offline")


def test_a_seat_without_the_marker_reads_its_owner_from_the_address_file(boarding, monkeypatch):  # noqa: F811
    b = boarding
    read = []
    real = elections.address_from_file

    def address_from_file(path):
        read.append(path)
        return real(path)

    monkeypatch.setattr(elections, "address_from_file", address_from_file)
    assert elections.seat_owner(b["ceremony"], "node-1").address == b["owner"]
    assert read == [b["ceremony"] / "pool-owners" / "node-1.addr"]
    assert elections.owner_operation(b["ceremony"], "node-1", "withdraw") == "ed25519-coordinator"
    # The dispatch itself reads no owner file for such a seat.
    assert len(read) == 1


def offline_record(**changes):
    record = dict(
        pool=WALK_POOL,
        owner=WALK_OWNER,
        operator=WALK_OPERATOR,
        owner_kind="quantum-offline",
        owner_wallet=SEAT,
    )
    record.update(changes)
    return record


@pytest.mark.parametrize(
    "record, identity, config, message",
    [
        ({"owner_kind": "ledger"}, None, None, "unknown owner kind 'ledger'"),
        ({"owner": "-1:" + "c9" * 32}, None, None, f"not {SEAT}'s owner -1:c9c9"),
        ({"owner_wallet": None}, None, None, "without its owner, operator or owner wallet"),
        ({"owner_wallet": "../x"}, None, None, "not an owner wallet name"),
        ({"owner_wallet": "elsewhere"}, None, None, "identity .* is missing"),
        ({"operator": "-1:" + "77" * 32}, None, None, "not the recorded -1:7777"),
        ({}, {"address": OTHER_OWNER}, None, f"is the wallet {OTHER_OWNER}, not {SEAT}'s owner"),
        ({}, {"address": "-1:" + "c9" * 32}, None, "is not in workchain 0"),
        ({}, {"schema": "another-identity-v1"}, None, "has the schema 'another-identity-v1'"),
        ({}, {"pools": []}, None, "names 0 pools"),
        (
            {},
            {
                "pools": [
                    {"name": SEAT, "initial_operator": WALK_OPERATOR},
                    {"name": "second", "initial_operator": WALK_OPERATOR},
                ]
            },
            None,
            "names 2 pools: an owner wallet owns exactly one pool",
        ),
        (
            {},
            {"pools": [{"name": "other", "initial_operator": WALK_OPERATOR}]},
            None,
            f"names the pool 'other', not the seat {SEAT}",
        ),
        ({}, None, {"schema": "another-config"}, "not an owner configuration of the online side"),
        ({}, None, {"online": None}, "not an owner configuration of the online side"),
        ({}, None, {"namespace": "00" * 32}, "namespace .* not one network's"),
        ({}, None, {"global_id": 3}, "global_id 3, the identity 2: not one network's"),
    ],
)
def test_seat_owner_refuses_an_offline_owner_it_cannot_check(
    tmp_path, record, identity, config, message
):
    place_owner_wallet(
        tmp_path, identity=walk_identity(**(identity or {})), config=online_config(**(config or {}))
    )
    write_pool_record(tmp_path, SEAT, **offline_record(**record))
    with pytest.raises(lib.OpsError, match=message):
        elections.seat_owner(tmp_path, SEAT)
    with pytest.raises(lib.OpsError, match=message):
        elections.owner_operation(tmp_path, SEAT, "withdraw")


@pytest.mark.parametrize("missing", ["wallet-identity.json", "owner-online.json"])
def test_an_offline_owner_needs_both_public_files(tmp_path, missing):
    path = place_owner_wallet(tmp_path) / missing
    content = path.read_text()
    path.unlink()
    write_pool_record(tmp_path, SEAT, **offline_record())
    with pytest.raises(lib.OpsError, match=f"{missing} is missing"):
        elections.seat_owner(tmp_path, SEAT)
    # A link to a file elsewhere is not the file a person placed here.
    (tmp_path / "elsewhere.json").write_text(content)
    path.symlink_to(tmp_path / "elsewhere.json")
    with pytest.raises(lib.OpsError, match=f"{missing} is missing"):
        elections.seat_owner(tmp_path, SEAT)
    path.unlink()
    path.write_text("[]")
    with pytest.raises(lib.OpsError, match=f"{missing} is not a JSON object"):
        elections.seat_owner(tmp_path, SEAT)
    path.write_text("{")
    with pytest.raises(lib.OpsError, match=f"{missing} is not JSON"):
        elections.seat_owner(tmp_path, SEAT)


def test_a_seat_has_one_kind_of_owner(tmp_path, boarding):  # noqa: F811
    place_owner_wallet(tmp_path)
    write_pool_record(tmp_path, SEAT, **offline_record())
    (tmp_path / "pool-owners").mkdir()
    (tmp_path / "pool-owners" / f"{SEAT}.addr").write_bytes(b"\x00" * 36)
    with pytest.raises(lib.OpsError, match="a seat has one owner"):
        elections.seat_owner(tmp_path, SEAT)
    # An owner key held here has no owner wallet files.
    b = boarding
    write_pool_record(b["ceremony"], "node-1", owner_wallet=SEAT)
    with pytest.raises(lib.OpsError, match="but not as an offline owner"):
        elections.seat_owner(b["ceremony"], "node-1")


# ---------------------------------------------------------------- the entries for other seats


def test_a_bundle_names_an_owner_in_workchain_0_and_in_no_other(code):  # noqa: F811
    make_bundle(code, owner=WALK_OWNER)
    for workchain in ("1", "-2"):
        elsewhere = f"{workchain}:{WALK_OWNER.split(':')[1]}"
        with pytest.raises(lib.OpsError, match="pool owner .* neither in the masterchain nor"):
            make_bundle(code, owner=elsewhere)


def test_intake_checks_a_bundle_against_a_roster_owner_in_workchain_0(code, tmp_path):  # noqa: F811
    nodes = roster("ext-01", owners={"ext-01": WALK_OWNER})
    bundle = ok_bundle(code, "ext-01", owner=WALK_OWNER)
    for folder in ("same", "other"):
        (tmp_path / folder).mkdir()
    rows = intake(tmp_path / "same", code, {"ext-01": bundle}, nodes)
    assert rows["ext-01"]["status"] == "accepted", rows
    other = intake(tmp_path / "other", code, {"ext-01": ok_bundle(code, "ext-01")}, nodes)
    assert other["ext-01"]["status"] == "failed"


def get_roles_answer(owner: str, validator: str) -> dict:
    def entry(address):
        cell = lib.cell_from_bits(elections.address_bits(address))
        return ["slice", {"bytes": base64.b64encode(lib.serialize_boc(cell)).decode()}]

    # Top of the stack first: the validator, then the owner.
    return {"exit_code": 0, "stack": [entry(validator), entry(owner)]}


def test_a_pools_roles_decode_with_a_workchain_0_owner():
    answer = get_roles_answer(WALK_OWNER, WALK_OPERATOR)
    assert vh.decode_pool_roles(answer, WALK_POOL) == (WALK_OWNER, WALK_OPERATOR)
    # A workchain number above 127 is a negative one, never read as a positive.
    assert vh.decode_pool_roles(get_roles_answer(WALK_OPERATOR, WALK_OWNER), WALK_POOL) == (
        WALK_OPERATOR,
        WALK_OWNER,
    )


# ---------------------------------------------------------------- recording an offline owner


CHECKS = "owner-identity-checks.jsonl"


def tool_state(ceremony) -> Path:
    """The file through which the stand-in for the owner's tool is scripted."""
    return Path(ceremony).parent / "owner-tool-state.json"


def owner_tool(ceremony, tos, **told) -> str:
    """The stand-in for the owner's tool, beside the ceremony. Untold, it derives
    the address an identity file states and the pool the pinned code gives; `told`
    is how its next `check-identity` answers instead."""
    state = tool_state(ceremony)
    scripted = json.loads(state.read_text()) if state.exists() else {"tos_root": str(tos)}
    if told:
        scripted["identity_check_once"] = told
    state.write_text(json.dumps(scripted))
    executable = Path(ceremony).parent / "tosctl"
    return str(executable if executable.exists() else offline_owner.stand_in(executable, state))


def tool_checks(ceremony) -> int:
    """How often the stand-in was asked to derive an address."""
    state = tool_state(ceremony)
    return len(json.loads(state.read_text()).get("checks") or []) if state.exists() else 0


def identity_checks(ceremony) -> list[dict]:
    """What the ceremony records as established of its owners' addresses."""
    path = Path(ceremony) / CHECKS
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def record_identity_check(ceremony, name=SEAT) -> None:
    """The line a registration leaves for the seat's identity file as it is now."""
    seat = elections.owner_seat_record(ceremony, name)
    digest = elections.owner_identity_sha256(ceremony, seat["owner_wallet"])
    report = {
        "derived_address": seat["owner"],
        "stated_address": seat["owner"],
        "initial_authority": True,
        "candidate": False,
    }
    elections.record_owner_identity(
        ceremony, dict(seat, identity_sha256=digest, tool_sha256="00" * 32, report=report)
    )


def pool_args(ceremony, tos, **fields):
    base = dict(
        name=SEAT,
        operator=WALK_OPERATOR,
        ceremony=str(ceremony),
        tos_root=str(tos),
        fift="fift",
        previous_ceremony=[],
        quantum_owner=WALK_OWNER,
        owner_wallet=SEAT,
    )
    base.update(fields)
    if base["quantum_owner"] and "owner_tosctl" not in base:
        base["owner_tosctl"] = owner_tool(ceremony, tos)
    return elections.argparse.Namespace(**base)


@pytest.fixture
def ceremony(tmp_path, monkeypatch):
    def never(*args, **kwargs):
        raise AssertionError("a key held on the coordinator was used or made")

    monkeypatch.setattr(elections, "ensure_pool_owner", never)
    monkeypatch.setattr(elections.subprocess, "run", never)
    path = tmp_path / "ceremony"
    path.mkdir(mode=0o700)
    place_owner_wallet(path)
    return path


def test_the_pool_of_an_offline_owner_is_the_one_its_own_tool_deploys(pinned_tos):  # noqa: F811
    pinned = elections.single_nominator_code(pinned_tos)
    assert elections.pool_address(pinned, WALK_OWNER, WALK_OPERATOR) == WALK_POOL
    # A workchain-0 owner changes one byte of the pool's data, not its workchain.
    assert elections.address_bits(WALK_OWNER)[:11] == "100" + "00000000"
    assert elections.address_bits(WALK_OPERATOR)[:11] == "100" + "11111111"


def test_pool_records_an_offline_owner_and_makes_no_key(ceremony, pinned_tos, capsys):  # noqa: F811
    result = elections.stake_pool(pool_args(ceremony, pinned_tos), 2)
    expected = {
        "pool": WALK_POOL,
        "owner": WALK_OWNER,
        "operator": WALK_OPERATOR,
        "owner_kind": "quantum-offline",
        "owner_wallet": SEAT,
    }
    assert result == dict(expected, name=SEAT, validator_id=WALK_POOL.split(":")[1])
    assert json.loads(capsys.readouterr().out) == result
    assert elections.read_pools(ceremony) == {SEAT: expected}
    assert json.loads((ceremony / "wallets.json").read_text()) == {
        f"op-{SEAT}": WALK_OPERATOR,
        f"pool-owner-{SEAT}": WALK_OWNER,
    }
    # Only public records: no key, no owner address file, the placed files untouched.
    assert sorted(files_of(ceremony)) == [
        CHECKS,
        f"owner-wallets/{SEAT}/owner-online.json",
        f"owner-wallets/{SEAT}/wallet-identity.json",
        "pools.json",
        "wallets.json",
    ]
    # And that the owner's tool derived the owner's address and the pool from the
    # identity file as it is, with the tool that did it.
    (check,) = identity_checks(ceremony)
    digest = hashlib.sha256((ceremony / f"owner-wallets/{SEAT}/wallet-identity.json").read_bytes())
    tool = hashlib.sha256((ceremony.parent / "tosctl").read_bytes()).hexdigest()
    assert {k: v for k, v in check.items() if k != "report"} == {
        "seat": SEAT,
        "owner_wallet": SEAT,
        "owner": WALK_OWNER,
        "operator": WALK_OPERATOR,
        "pool": WALK_POOL,
        "identity_sha256": digest.hexdigest(),
        "tool_sha256": tool,
    }
    assert check["report"]["derived_address"] == WALK_OWNER
    assert check["report"]["pools"] == [
        {"name": SEAT, "initial_operator": WALK_OPERATOR, "address": WALK_POOL}
    ]
    assert tool_checks(ceremony) == 1
    assert json.loads(files_of(ceremony)[f"owner-wallets/{SEAT}/wallet-identity.json"]) == (
        walk_identity()
    )
    assert elections.seat_owner(ceremony, SEAT) == (SEAT, WALK_OWNER, "quantum-offline", SEAT)
    # A rerun records nothing new.
    files = files_of(ceremony)
    assert elections.stake_pool(pool_args(ceremony, pinned_tos), 2) == result
    assert files_of(ceremony) == files


def refused_pool(ceremony, tos, message, **fields):
    files = files_of(ceremony)
    with pytest.raises(lib.OpsError, match=message):
        elections.stake_pool(pool_args(ceremony, tos, **fields), 2)
    assert files_of(ceremony) == files


@pytest.mark.parametrize(
    "fields, message",
    [
        ({"owner_wallet": None}, "--quantum-owner and --owner-wallet go together"),
        ({"quantum_owner": None}, "--quantum-owner and --owner-wallet go together"),
        ({"quantum_owner": "-1:" + "c9" * 32}, "is not in workchain 0"),
        ({"quantum_owner": OTHER_OWNER}, f"is the wallet {WALK_OWNER}, not {SEAT}'s owner"),
        ({"quantum_owner": "c901"}, "address"),
        ({"owner_wallet": "elsewhere"}, "identity .* is missing"),
        ({"owner_wallet": "../main"}, "not an owner wallet name"),
        ({"name": "validator-1"}, f"names the pool '{SEAT}', not the seat validator-1"),
        ({"operator": "-1:" + "77" * 32}, f"from the operator {WALK_OPERATOR}, not the recorded"),
        ({"operator": "0:" + "77" * 32}, "is not in the masterchain"),
    ],
)
def test_pool_refuses_an_offline_owner_that_is_not_the_seats(ceremony, pinned_tos, fields, message):  # noqa: F811
    refused_pool(ceremony, pinned_tos, message, **fields)


def test_pool_refuses_an_owner_wallet_of_another_network(ceremony, pinned_tos):  # noqa: F811
    files = files_of(ceremony)
    with pytest.raises(lib.OpsError, match="is of the network 2, not 3"):
        elections.stake_pool(pool_args(ceremony, pinned_tos), 3)
    assert files_of(ceremony) == files


# The namespace a real wallet was made for with the owner's tool, for no network of
# these tests. Its files agree with each other, as the tool writes them.
OTHER_NAMESPACE = "00" * 31 + "01"


def of_another_namespace(ceremony, wallet=SEAT, **changes):
    """Replace the two public files by the same wallet's, made for another namespace
    (or with other `changes`), each file consistent with the other."""
    changes = changes or {"namespace": OTHER_NAMESPACE}
    place_owner_wallet(
        ceremony, wallet, identity=walk_identity(**changes), config=online_config(**changes)
    )


def other_namespace_refused(source) -> str:
    return (
        f"wallet-identity.json is a wallet of the namespace '{OTHER_NAMESPACE}', not of this "
        f"network's AUTH tag {AUTH_TAG} \\({re.escape(str(source))}\\): it was made for "
        "another network or another epoch and cannot sign here; nothing is paid to it"
    )


def test_pool_refuses_an_owner_wallet_made_for_another_namespace(ceremony, pinned_tos):  # noqa: F811
    of_another_namespace(ceremony)
    # Before genesis the network's tag is the profile's; the refusal names both values.
    refused_pool(ceremony, pinned_tos, other_namespace_refused(lib.PROFILE_PATH))
    assert not (ceremony / "pools.json").exists() and not (ceremony / "wallets.json").exists()
    # The same wallet made for this network is registered.
    place_owner_wallet(ceremony)
    assert elections.stake_pool(pool_args(ceremony, pinned_tos), 2)["owner"] == WALK_OWNER


def next_epoch_profile(tmp_path) -> tuple[Path, str]:
    """A profile of the same network and global id whose AUTH tag is the next
    epoch's, and that tag."""
    profile = lib.load_profile()
    entry = profile["genesis"]["auth_network_tag"]
    epoch = entry["campaign_epoch"] + 1
    global_id = profile["global_id"]["value"]
    tag = lib.derive_auth_network_tag(profile["network"], global_id, epoch).hex()
    entry.update(
        campaign_epoch=epoch,
        rule=lib.auth_network_tag_rule(profile["network"], global_id, epoch),
        value=tag,
    )
    path = tmp_path / "next-epoch-profile.json"
    path.write_text(json.dumps(profile))
    assert tag != AUTH_TAG
    return path, tag


def test_pool_compares_the_namespace_with_the_profile_it_was_given(ceremony, pinned_tos, tmp_path):  # noqa: F811
    profile, tag = next_epoch_profile(tmp_path)
    # A wallet of the epoch before, with the shared global id, is not this network's.
    refused_pool(
        ceremony,
        pinned_tos,
        f"of the namespace '{AUTH_TAG}', not of this network's AUTH tag {tag}",
        profile=profile,
    )
    of_another_namespace(ceremony, namespace=tag)
    result = elections.stake_pool(pool_args(ceremony, pinned_tos, profile=profile), 2)
    assert result["owner"] == WALK_OWNER
    # Every later check before genesis goes by the profile it is given, as the
    # manifest and the genesis step give theirs.
    assert elections.seat_owner(ceremony, SEAT, profile).address == WALK_OWNER
    with pytest.raises(lib.OpsError, match=f"not of this network's AUTH tag {AUTH_TAG}"):
        elections.seat_owner(ceremony, SEAT)


def test_a_public_file_swapped_after_registration_is_refused_on_every_later_check(
    ceremony,
    pinned_tos,  # noqa: F811
):
    elections.stake_pool(pool_args(ceremony, pinned_tos), 2)
    assert elections.seat_owner(ceremony, SEAT).address == WALK_OWNER
    of_another_namespace(ceremony)
    message = other_namespace_refused(lib.PROFILE_PATH)
    with pytest.raises(lib.OpsError, match=message):
        elections.seat_owner(ceremony, SEAT)
    with pytest.raises(lib.OpsError, match=message):
        elections.owner_operation(ceremony, SEAT, "onboard")
    # One file alone is refused as before: the two are not of one network.
    place_owner_wallet(ceremony, identity=walk_identity(namespace=OTHER_NAMESPACE))
    with pytest.raises(lib.OpsError, match="not one network's"):
        elections.seat_owner(ceremony, SEAT)
    # Hex of another case is another text: the comparison is exact.
    of_another_namespace(ceremony, namespace=AUTH_TAG.upper())
    assert AUTH_TAG.upper() != AUTH_TAG
    with pytest.raises(lib.OpsError, match="not of this network's AUTH tag"):
        elections.seat_owner(ceremony, SEAT)


def test_after_genesis_the_namespace_is_the_one_the_genesis_recorded(ceremony, pinned_tos):  # noqa: F811
    elections.stake_pool(pool_args(ceremony, pinned_tos), 2)
    genesis = ceremony / "genesis.json"
    # The chain was created with another tag than the profile announces now.
    created = "5a" * 31 + "17"
    genesis.write_text(json.dumps({"global_id": 2, "auth_policy": {"network_tag_hex": created}}))
    with pytest.raises(
        lib.OpsError,
        match=f"of the namespace '{AUTH_TAG}', not of this network's AUTH tag {created} "
        f"\\({re.escape(str(genesis))}\\)",
    ):
        elections.seat_owner(ceremony, SEAT)
    of_another_namespace(ceremony, namespace=created)
    assert elections.seat_owner(ceremony, SEAT).address == WALK_OWNER
    # Its global id is compared as well, also where no caller names one.
    genesis.write_text(json.dumps({"global_id": 5, "auth_policy": {"network_tag_hex": created}}))
    with pytest.raises(lib.OpsError, match="is of the network 2, not 5"):
        elections.seat_owner(ceremony, SEAT)
    # A genesis record without the tag tells nothing: refused, not passed.
    for record in ({"global_id": 2}, {"auth_policy": {"network_tag_hex": created}}, []):
        genesis.write_text(json.dumps(record))
        with pytest.raises(lib.OpsError, match="records no global id and AUTH network tag"):
            elections.seat_owner(ceremony, SEAT)


def test_an_identity_with_two_pools_is_refused(ceremony, pinned_tos):  # noqa: F811
    pools = [
        {"name": SEAT, "initial_operator": WALK_OPERATOR},
        {"name": "second", "initial_operator": "-1:" + "77" * 32},
    ]
    place_owner_wallet(ceremony, identity=walk_identity(pools=pools))
    refused_pool(ceremony, pinned_tos, "names 2 pools: an owner wallet owns exactly one pool")


def test_an_owner_wallet_owns_one_seat(ceremony, pinned_tos):  # noqa: F811
    elections.stake_pool(pool_args(ceremony, pinned_tos), 2)
    other = "-1:" + "77" * 32
    second = walk_identity(pools=[{"name": "second", "initial_operator": other}])
    # The same owner address, from another directory.
    place_owner_wallet(ceremony, "copy", identity=second)
    refused_pool(
        ceremony,
        pinned_tos,
        f"{WALK_OWNER} is already {SEAT}'s owner: an owner wallet owns one seat's pool",
        name="second",
        operator=other,
        owner_wallet="copy",
    )
    # The same directory, whose identity file was changed to another wallet.
    place_owner_wallet(ceremony, identity=dict(second, address=OTHER_OWNER))
    refused_pool(
        ceremony,
        pinned_tos,
        f"the owner wallet {SEAT} is already {SEAT}'s: an owner wallet owns one seat's pool",
        name="second",
        operator=other,
        quantum_owner=OTHER_OWNER,
    )


def test_the_record_itself_refuses_a_second_seat_and_a_changed_kind(ceremony, pinned_tos):  # noqa: F811
    elections.stake_pool(pool_args(ceremony, pinned_tos), 2)
    offline_fields = dict(owner_kind="quantum-offline", owner_wallet="copy")
    with pytest.raises(lib.OpsError, match=f"is already {SEAT}'s owner"):
        elections.record_pool(
            ceremony, "second", WALK_POOL, WALK_OWNER, WALK_OPERATOR, **offline_fields
        )
    with pytest.raises(lib.OpsError, match=f"the owner wallet {SEAT} is already {SEAT}'s"):
        elections.record_pool(
            ceremony,
            "second",
            WALK_POOL,
            OTHER_OWNER,
            WALK_OPERATOR,
            owner_kind="quantum-offline",
            owner_wallet=SEAT,
        )
    with pytest.raises(lib.OpsError, match=f"records {SEAT} owner_wallet {SEAT}, not copy"):
        elections.record_pool(
            ceremony, SEAT, WALK_POOL, WALK_OWNER, WALK_OPERATOR, **offline_fields
        )
    with pytest.raises(lib.OpsError, match="only for an offline owner and its wallet"):
        elections.record_pool(ceremony, "third", owner_kind="ed25519-coordinator")
    with pytest.raises(lib.OpsError, match="only for an offline owner"):
        elections.record_pool(ceremony, "third", owner_wallet="copy")
    assert list(elections.read_pools(ceremony)) == [SEAT]
    # What every other step records leaves the two fields as they are.
    elections.record_pool(ceremony, SEAT, principal_sent=True)
    assert elections.read_pools(ceremony)[SEAT]["owner_kind"] == "quantum-offline"


def test_who_signs_for_a_seats_owner_never_changes(boarding, pinned_tos):  # noqa: F811
    b = boarding
    place_owner_wallet(
        b["ceremony"],
        identity=walk_identity(pools=[{"name": "node-1", "initial_operator": b["host"].operator}]),
    )
    refused(
        b,
        "node-1 is recorded with an owner key held on this machine; who signs for a seat's "
        "owner never changes",
        lambda: elections.stake_pool(
            pool_args(b["ceremony"], pinned_tos, name="node-1", operator=b["host"].operator), 2
        ),
    )
    # And a seat recorded with an offline owner gets no owner key by a plain `pool`.
    place_owner_wallet(b["ceremony"])
    (b["ceremony"] / "genesis-records.json").unlink()
    elections.stake_pool(pool_args(b["ceremony"], pinned_tos), 2)
    plain = pool_args(b["ceremony"], pinned_tos, quantum_owner=None, owner_wallet=None)
    b["args"] = plain
    refused(
        b,
        f"^an owner key for {SEAT} is not available for a seat with an offline owner",
        lambda: REAL_ENSURE_POOL_OWNER(plain, SEAT, 2, []),
    )


@pytest.mark.parametrize("registered", ["team", "external", "not yet"])
def test_after_genesis_a_seat_is_recorded_with_an_offline_owner_and_a_standby_is_not(
    ceremony,
    pinned_tos,  # noqa: F811
    registered,
):
    record = json.dumps([{"validator_id": WALK_POOL.split(":")[1]}])
    (ceremony / "genesis-records.json").write_text(record)
    (ceremony / "genesis-set.json").write_text("[]")
    (ceremony / elections.STANDBY_SET_FILE).write_text(record)
    refused_pool(
        ceremony,
        pinned_tos,
        f"{SEAT} has an offline owner but is a standby pool: only a seat may have one, so "
        "recording it is refused",
    )
    (ceremony / elections.STANDBY_SET_FILE).write_text("[]")
    (ceremony / "genesis-set.json").write_text(record if registered == "team" else "[]")
    # A seat that is to join the running network is recorded before `join` registers it.
    (ceremony / "genesis-records.json").write_text("[]" if registered == "not yet" else record)
    assert elections.stake_pool(pool_args(ceremony, pinned_tos), 2)["pool"] == WALK_POOL


def test_the_pool_command_takes_the_offline_owner_options(ceremony, pinned_tos, capsys):  # noqa: F811
    argv = ["pool", "--name", SEAT, "--operator", WALK_OPERATOR, "--ceremony", str(ceremony)]
    argv += ["--tos-root", str(pinned_tos), "--fift", "fift"]
    assert elections.main(argv + ["--quantum-owner", WALK_OWNER]) == 1
    assert "--quantum-owner and --owner-wallet go together" in capsys.readouterr().err
    offline = argv + ["--quantum-owner", WALK_OWNER, "--owner-wallet", SEAT]
    # Without the owner's tool nobody derived the address: nothing is recorded.
    files = files_of(ceremony)
    assert elections.main(offline) == 1
    assert "needs the owner's tool, which derives" in capsys.readouterr().err
    assert files_of(ceremony) == files
    assert elections.main(offline + ["--owner-tosctl", owner_tool(ceremony, pinned_tos)]) == 0
    assert json.loads(capsys.readouterr().out)["owner_kind"] == "quantum-offline"


# ---------------------------------------------------------------- an interrupted or racing registration


class Interrupted(BaseException):
    """The process stopping at a point of the registration."""


KEY_OWNER = "-1:" + "ef" * 32


def with_key_generator(monkeypatch, generated):
    """Let a plain `pool` reach the real owner-key path, with a generator that
    records that it ran and writes what the real one would."""

    def generate(command, cwd, **kwargs):
        work = Path(cwd)
        generated.append(command)
        if not (work / "owner.pk").exists():
            (work / "owner.pk").write_bytes(b"\x07" * 32)
        (work / "owner.addr").write_bytes(
            bytes.fromhex(KEY_OWNER.split(":")[1]) + (-1).to_bytes(4, "big", signed=True)
        )
        (work / "owner-query.boc").write_bytes(b"init")
        return elections.subprocess.CompletedProcess(command, 0, "", "")

    def ensure(args, name, global_id, previous):
        return REAL_ENSURE_POOL_OWNER(args, name, global_id, previous, run=generate)

    monkeypatch.setattr(elections, "ensure_pool_owner", ensure)


def no_owner_key(ceremony):
    """No file of a coordinator-held owner: no key, no address, no init message."""
    assert not any(
        "pool-owner" in path or path.startswith("secret/") for path in files_of(ceremony)
    )


def interrupt_registration(ceremony, tos, monkeypatch, point):
    """Stop `pool --quantum-owner` at `point`; returns the ceremony's files there."""
    if point == "wallets without the marker":
        # What an interruption left when the wallets were written first.
        lib.record_wallets(
            ceremony, {f"op-{SEAT}": WALK_OPERATOR, f"pool-owner-{SEAT}": WALK_OWNER}
        )
        return files_of(ceremony)
    real = {name: getattr(elections, name) for name in ("record_pool", "record_fresh_wallets")}

    def stop(*args, **kwargs):
        raise Interrupted

    def stop_after(*args, **kwargs):
        real["record_fresh_wallets"](*args, **kwargs)
        raise Interrupted

    patch = {
        "before the marker": ("record_pool", stop),
        "between the marker and the wallets": ("record_fresh_wallets", stop),
        "after the wallets": ("record_fresh_wallets", stop_after),
    }[point]
    monkeypatch.setattr(elections, *patch)
    with pytest.raises(Interrupted):
        elections.stake_pool(pool_args(ceremony, tos), 2)
    for name, function in real.items():
        monkeypatch.setattr(elections, name, function)
    return files_of(ceremony)


def registered(ceremony):
    """Exactly what an uninterrupted registration of the walk's owner leaves."""
    assert elections.read_pools(ceremony) == {
        SEAT: {
            "pool": WALK_POOL,
            "owner": WALK_OWNER,
            "operator": WALK_OPERATOR,
            "owner_kind": "quantum-offline",
            "owner_wallet": SEAT,
        }
    }
    assert json.loads((ceremony / "wallets.json").read_text()) == {
        f"op-{SEAT}": WALK_OPERATOR,
        f"pool-owner-{SEAT}": WALK_OWNER,
    }
    no_owner_key(ceremony)


INTERRUPTIONS = [
    "before the marker",
    "between the marker and the wallets",
    "after the wallets",
    "wallets without the marker",
]


def test_an_interruption_writes_the_marker_before_the_wallets(ceremony, pinned_tos, monkeypatch):  # noqa: F811
    files = files_of(ceremony)
    assert interrupt_registration(ceremony, pinned_tos, monkeypatch, "before the marker") == files
    left = interrupt_registration(
        ceremony, pinned_tos, monkeypatch, "between the marker and the wallets"
    )
    assert sorted(set(left) - set(files)) == ["pools.json"]
    assert elections.read_pools(ceremony)[SEAT]["owner_kind"] == "quantum-offline"


@pytest.mark.parametrize("point", INTERRUPTIONS)
def test_the_same_command_finishes_an_interrupted_registration(
    ceremony,
    pinned_tos,  # noqa: F811
    monkeypatch,
    point,
):
    interrupt_registration(ceremony, pinned_tos, monkeypatch, point)
    no_owner_key(ceremony)
    assert elections.stake_pool(pool_args(ceremony, pinned_tos), 2)["pool"] == WALK_POOL
    registered(ceremony)


@pytest.mark.parametrize("point", INTERRUPTIONS[1:])
def test_a_plain_pool_after_an_interrupted_registration_makes_no_key(
    ceremony,
    pinned_tos,  # noqa: F811
    monkeypatch,
    point,
):
    left = interrupt_registration(ceremony, pinned_tos, monkeypatch, point)
    generated = []
    with_key_generator(monkeypatch, generated)
    plain = pool_args(ceremony, pinned_tos, quantum_owner=None, owner_wallet=None)
    message = (
        f"wallets.json reserves {SEAT}'s pool owner as {WALK_OWNER}, which is not an owner key "
        "held on this machine; no owner key is made or used for the seat"
        if point == "wallets without the marker"
        else f"^pool without --quantum-owner for {SEAT} is not available for a seat with an "
        "offline owner"
    )
    with pytest.raises(lib.OpsError, match=message):
        elections.stake_pool(plain, 2)
    assert files_of(ceremony) == left and generated == []
    no_owner_key(ceremony)
    # And the registration it interrupted still finishes.
    elections.stake_pool(pool_args(ceremony, pinned_tos), 2)
    registered(ceremony)


def test_a_plain_pool_writes_nothing_for_a_seat_whose_owner_is_reserved(
    ceremony,
    pinned_tos,  # noqa: F811
    monkeypatch,
):
    """Not even the operator's wallet record, here not yet written."""
    lib.record_wallets(ceremony, {f"pool-owner-{SEAT}": WALK_OWNER})
    left, generated = files_of(ceremony), []
    with_key_generator(monkeypatch, generated)
    plain = pool_args(ceremony, pinned_tos, quantum_owner=None, owner_wallet=None)
    with pytest.raises(lib.OpsError, match=f"reserves {SEAT}'s pool owner as {WALK_OWNER}"):
        elections.stake_pool(plain, 2)
    assert files_of(ceremony) == left and generated == []


def test_no_owner_key_is_made_beside_another_owners_reservation(ceremony, pinned_tos):  # noqa: F811
    lib.record_wallets(ceremony, {f"op-{SEAT}": WALK_OPERATOR, f"pool-owner-{SEAT}": WALK_OWNER})
    left = files_of(ceremony)
    plain = pool_args(ceremony, pinned_tos, quantum_owner=None, owner_wallet=None)

    def run(*args, **kwargs):
        raise AssertionError("the wallet generator ran")

    with pytest.raises(lib.OpsError, match="no owner key is made or used for the seat"):
        REAL_ENSURE_POOL_OWNER(plain, SEAT, 2, [], run=run)
    assert files_of(ceremony) == left


def test_a_seat_with_an_owner_key_keeps_its_own_reservation(ceremony, pinned_tos, monkeypatch):  # noqa: F811
    """A plain `pool` and its rerun: the reservation is this machine's own owner."""
    for wallet in ("wallet-identity.json", "owner-online.json"):
        (ceremony / "owner-wallets" / SEAT / wallet).unlink()
    generated = []
    with_key_generator(monkeypatch, generated)
    plain = pool_args(ceremony, pinned_tos, quantum_owner=None, owner_wallet=None)
    first = elections.stake_pool(plain, 2)
    assert first["owner"] == KEY_OWNER and "owner_kind" not in first
    files = files_of(ceremony)
    assert elections.stake_pool(plain, 2) == first
    assert files_of(ceremony) == files and len(generated) == 2


def test_no_marker_is_written_for_wallets_that_cannot_be_recorded(ceremony, pinned_tos):  # noqa: F811
    lib.record_wallets(ceremony, {f"op-{SEAT}": "-1:" + "0b" * 32})
    refused_pool(
        ceremony,
        pinned_tos,
        f"wallets.json records wallet op-{SEAT} as -1:{'0b' * 32}, not {WALK_OPERATOR}; a "
        "recorded wallet identity is never changed",
    )
    assert not (ceremony / "pools.json").exists()


def test_an_offline_owner_is_not_recorded_beside_a_key_without_its_address(
    ceremony,
    pinned_tos,  # noqa: F811
):
    """A plain `pool` stopped between writing its key and the key's address."""
    secret = ceremony / "secret"
    secret.mkdir(mode=0o700)
    (secret / f"pool-owner-{SEAT}.pk").write_bytes(b"\x07" * 32)
    refused_pool(ceremony, pinned_tos, "who signs for a seat's owner never changes")


def race(*calls):
    """Run the calls at once; what each returned or raised."""
    results = [None] * len(calls)

    def runner(index, call):
        try:
            results[index] = call()
        except BaseException as exc:  # noqa: BLE001 (reported to the test)
            results[index] = exc

    threads = [Thread(target=runner, args=item) for item in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not any(thread.is_alive() for thread in threads)
    return results


def test_a_plain_pool_racing_a_registration_waits_and_makes_no_key(
    ceremony,
    pinned_tos,  # noqa: F811
    monkeypatch,
):
    """The registration stops after its last check, before its first write, until the
    plain `pool` for the same seat is done or is seen to wait for it."""
    checked, plain_done = Event(), Event()
    generated = []
    with_key_generator(monkeypatch, generated)
    real = elections.wallets_recordable

    def last_check(*args, **kwargs):
        answer = real(*args, **kwargs)
        checked.set()
        plain_done.wait(2)
        return answer

    monkeypatch.setattr(elections, "wallets_recordable", last_check)

    def plain():
        assert checked.wait(60)
        try:
            args = pool_args(ceremony, pinned_tos, quantum_owner=None, owner_wallet=None)
            return elections.stake_pool(args, 2)
        finally:
            plain_done.set()

    registration, other = race(
        lambda: elections.stake_pool(pool_args(ceremony, pinned_tos), 2), plain
    )
    assert isinstance(registration, dict) and registration["owner"] == WALK_OWNER
    assert isinstance(other, lib.OpsError)
    assert "is not available for a seat with an offline owner" in str(other)
    assert generated == []
    registered(ceremony)


def test_two_registrations_racing_leave_one_owner_and_only_its_wallets(
    ceremony,
    pinned_tos,  # noqa: F811
):
    place_owner_wallet(ceremony, wallet="other", identity=walk_identity(address=OTHER_OWNER))
    start = Barrier(2)
    tool = owner_tool(ceremony, pinned_tos)

    def register(**fields):
        def call():
            start.wait(60)
            args = pool_args(ceremony, pinned_tos, owner_tosctl=tool, **fields)
            return elections.stake_pool(args, 2)

        return call

    for _ in range(5):
        for name in ("pools.json", "wallets.json", CHECKS):
            (ceremony / name).unlink(missing_ok=True)
        start.reset()
        results = race(register(), register(quantum_owner=OTHER_OWNER, owner_wallet="other"))
        won = [r for r in results if isinstance(r, dict)]
        lost = [r for r in results if isinstance(r, lib.OpsError)]
        assert len(won) == 1 and len(lost) == 1
        owner = won[0]["owner"]
        assert elections.read_pools(ceremony)[SEAT]["owner"] == owner
        assert json.loads((ceremony / "wallets.json").read_text()) == {
            f"op-{SEAT}": WALK_OPERATOR,
            f"pool-owner-{SEAT}": owner,
        }
        # Only the owner that was recorded counts as established.
        assert [check["owner"] for check in identity_checks(ceremony)] == [owner]
        no_owner_key(ceremony)


def test_the_records_lock_is_taken_again_by_its_holder_only(tmp_path):
    entered = Event()
    with lib.wallet_records_lock(tmp_path), lib.wallet_records_lock(tmp_path):

        def other():
            with lib.wallet_records_lock(tmp_path):
                entered.set()

        thread = Thread(target=other)
        thread.start()
        assert not entered.wait(0.3)
    thread.join(60)
    assert entered.is_set()


def test_a_key_held_here_is_not_used_for_a_seat_reserved_for_another_owner(
    ceremony,
    pinned_tos,  # noqa: F811
    monkeypatch,
):
    """The key's address is derived, compared with the reservation, and nothing of
    the owner is written."""
    lib.record_wallets(ceremony, {f"op-{SEAT}": WALK_OPERATOR, f"pool-owner-{SEAT}": WALK_OWNER})
    secret = ceremony / "secret"
    secret.mkdir(mode=0o700)
    (secret / f"pool-owner-{SEAT}.pk").write_bytes(b"\x07" * 32)
    left, generated = files_of(ceremony), []
    with_key_generator(monkeypatch, generated)
    plain = pool_args(ceremony, pinned_tos, quantum_owner=None, owner_wallet=None)
    with pytest.raises(lib.OpsError, match=f"reserves {SEAT}'s pool owner as {WALK_OWNER}"):
        elections.stake_pool(plain, 2)
    assert files_of(ceremony) == left and len(generated) == 1


def test_an_offline_owner_is_not_recorded_beside_an_owner_address_file(ceremony, pinned_tos):  # noqa: F811
    """The public half of an owner key held here, alone."""
    directory = ceremony / "pool-owners"
    directory.mkdir()
    (directory / f"{SEAT}.addr").write_bytes(bytes(32) + (-1).to_bytes(4, "big", signed=True))
    refused_pool(ceremony, pinned_tos, "who signs for a seat's owner never changes")


def test_an_offline_owner_is_not_recorded_over_a_record_without_the_marker(ceremony, pinned_tos):  # noqa: F811
    """A seat recorded with an owner whose key is not on this machine either."""
    write_pool_record(
        ceremony, SEAT, pool=WALK_POOL, owner="-1:" + "ab" * 32, operator=WALK_OPERATOR
    )
    refused_pool(
        ceremony,
        pinned_tos,
        f"^{SEAT} is recorded with an owner key held on this machine; who signs for a seat's "
        "owner never changes$",
    )


def test_a_registration_cannot_write_between_a_plain_pools_checks_and_its_records(
    ceremony,
    pinned_tos,  # noqa: F811
    monkeypatch,
):
    """A plain `pool` with another operator stops after its last check; a
    registration of an offline owner for the seat then runs and is interrupted
    between its marker and its wallets. The registration has to wait for the plain
    command, which then owns the seat whole: otherwise the seat is left marked with
    the other operator's wallet recorded, and no rerun of either command finishes."""
    other_operator = "-1:" + "0b" * 32
    checked, registration_done = Event(), Event()
    generated = []
    with_key_generator(monkeypatch, generated)
    real_check, real_record = (
        elections.owner_reservation_is_this_key,
        elections.record_fresh_wallets,
    )

    def last_check(*args, **kwargs):
        real_check(*args, **kwargs)
        if not checked.is_set():
            checked.set()
            registration_done.wait(2)

    def record(ceremony, wallets, previous):
        if len(wallets) == 2:
            raise Interrupted  # the registration's wallets, after its marker
        return real_record(ceremony, wallets, previous)

    monkeypatch.setattr(elections, "owner_reservation_is_this_key", last_check)
    monkeypatch.setattr(elections, "record_fresh_wallets", record)

    def plain():
        fields = dict(quantum_owner=None, owner_wallet=None, operator=other_operator)
        return elections.stake_pool(pool_args(ceremony, pinned_tos, **fields), 2)

    def registration():
        assert checked.wait(60)
        try:
            return elections.stake_pool(pool_args(ceremony, pinned_tos), 2)
        finally:
            registration_done.set()

    mine, theirs = race(plain, registration)
    assert isinstance(mine, dict) and mine["operator"] == other_operator
    assert isinstance(theirs, lib.OpsError)
    assert "who signs for a seat's owner never changes" in str(theirs)
    assert elections.read_pools(ceremony)[SEAT] == {
        "pool": mine["pool"],
        "owner": KEY_OWNER,
        "operator": other_operator,
    }
    assert json.loads((ceremony / "wallets.json").read_text()) == {
        f"op-{SEAT}": other_operator,
        f"pool-owner-{SEAT}": KEY_OWNER,
    }
