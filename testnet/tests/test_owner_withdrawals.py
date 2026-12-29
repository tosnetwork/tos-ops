"""Taking stake out of a pool, putting a withdrawn principal back and naming
another operator, for a seat whose owner signs on an offline machine: through the
owner's own tool, with every condition the same commands have for a seat whose
owner key is held here, which must not change."""

import hashlib
import json
from pathlib import Path

import fakechain
import testnet_lib as lib
from test_elections import (  # noqa: F401 (the fixtures)
    boarded,
    boarding,
    change_args,
    change_pool_behaviour,
    elections,
    elector_idle,
    pinned_tos,
    withdraw_args,
)
from test_join import give_back, taken_back  # noqa: F401 (taken_back is a fixture)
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
