"""Seats and their pool owners: who signs for an owner, and what a seat whose owner
signs on an offline machine may do."""

import hashlib
import json
import re
from pathlib import Path

import pytest
import testnet_lib as lib
from test_elections import (  # noqa: F401 (the fixtures)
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
    trace = {
        "pools": (b["ceremony"] / "pools.json").read_text(),
        "wallets": (b["ceremony"] / "wallets.json").read_text(),
        "sent": chain.sent,
        "journal": journal_trace(b),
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
WALK_NAMESPACE = "81d99d74405e7919206d474764c3b90c1c52068d568ed2ed165d6b41e98c14ed"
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
    with pytest.raises(lib.TestnetError, match=message):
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

    def never(*args, **kwargs):
        raise AssertionError("the chain was read for an offline owner")

    monkeypatch.setattr(b["ops"], "settle", never)
    monkeypatch.setattr(b["ops"], "history", never)
    report = b["ops"].reconcile([WALK_OWNER])
    rows = {row["id"]: row for row in report["operations"]}
    assert rows["w-1"]["state"] == "broadcast" and rows["w-1"]["signer"] == "tosctl"
    assert "chain" not in rows["w-1"] and "chain" not in rows["w-2"]
    assert report["offline_owners"] == [{"wallet": WALK_OWNER, "seat": SEAT}]
    assert report["unexplained"] == []


def test_an_unknown_owner_kind_stops_the_manual_paths(offline):
    b = offline
    write_pool_record(b["ceremony"], SEAT, owner_kind="ledger")
    with pytest.raises(lib.TestnetError, match="unknown owner kind 'ledger'"):
        elections.manual(manual_args(b, "baseline", wallet=b["owner"], reason="a test"), b["ops"])
