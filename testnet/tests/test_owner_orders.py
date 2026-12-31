"""Orders of an offline pool owner: the journal, the request generations and the
two commands of the owner's own tool, against a stand-in for that tool and against
request files and result lines the tool itself wrote."""

import json
import os
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import fake_owner_tosctl as stand_in
import pytest
import testnet_lib as lib
import testnet_ops as ops
import testnet_owner as towner
from test_elections import AUTH_TAG, elections

NANO = 10**9
TESTS = Path(__file__).resolve().parent
DATA = TESTS / "data" / "owner-orders"
FAKE = TESTS / "fake_owner_tosctl.py"
OWNER = "0:c9014d93b4fb883ad89e1897530433190dcd52afc84c98cbbb45cc5f1857b682"
OPERATOR = "-1:1241605000de254aa136f2a20cc46ea86513b4eafc7cc30fc8646cd9a2d6c34d"
POOL = "-1:b50db61ecd365af6f7efafaced60524fd3fa11378fd1a33782ead616d1ed988e"
# The AUTH tag of the network the ceremony is for: the namespace of its owner wallet.
NAMESPACE = AUTH_TAG
RECIPIENT = "0:" + "d5" * 32
NEW_OPERATOR = "-1:" + "9a" * 32
AUTHORITY = "22" * 32
SEAT = "main"
STEP = f"principal-{SEAT}"


class World:
    """A ceremony with one offline owner's public files, the stand-in tool and its
    scripted wallet."""

    def __init__(self, root: Path):
        self.ceremony = lib.private_dir(root / "ceremony")
        wallet = self.ceremony / "owner-wallets" / SEAT
        wallet.mkdir(parents=True)
        self.identity = wallet / "wallet-identity.json"
        self.identity.write_text(
            json.dumps(
                {
                    "schema": "tos-quantum-self-pay-identity-v2",
                    "name": "owner-wallet",
                    "address": OWNER,
                    "global_id": 2,
                    "namespace": NAMESPACE,
                    "wallet_id": 42,
                    "pools": [{"name": SEAT, "initial_operator": OPERATOR}],
                }
            )
        )
        self.config = wallet / "owner-online.json"
        self.config.write_text(
            json.dumps(
                {
                    "schema": "tos-owner-config-v1",
                    "global_id": 2,
                    "namespace": NAMESPACE,
                    "ledger": "online-ledger.json",
                    "online": {"liteserver_config": "global.config.json"},
                }
            )
        )
        self.state_path = root / "tool-state.json"
        self.state_path.write_text(
            json.dumps(
                {
                    "wallet": {
                        "address": OWNER,
                        "epoch": 0,
                        "nonce": 0,
                        "authority_hash": AUTHORITY,
                    },
                    "pools": {SEAT: POOL},
                    "now": 1_800_000_000,
                }
            )
        )
        self.executable = root / "tosctl"
        self.executable.write_text(
            "#!/bin/sh\n"
            f"exec {shlex.quote(sys.executable)} {shlex.quote(str(FAKE))} "
            f'{shlex.quote(str(self.state_path))} "$@"\n'
        )
        self.executable.chmod(self.executable.stat().st_mode | stat.S_IXUSR)
        self.notes: list[str] = []
        self.orders = towner.OwnerOrders(self.ceremony, notify=self.notes.append)
        self.journal = self.orders.journal

    def tool(self, **options) -> towner.Tool:
        return towner.Tool(self.executable, self.identity, self.config, **options)

    def state(self) -> dict:
        state = json.loads(self.state_path.read_text())
        for key, empty in (("requests", {}), ("prepared", {}), ("calls", []), ("sent", [])):
            state.setdefault(key, empty)
        return state

    def edit(self, change) -> None:
        state = self.state()
        change(state)
        self.state_path.write_text(json.dumps(state))

    def calls(self) -> list[list[str]]:
        return [call["argv"] for call in self.state()["calls"]]

    def actions(self) -> list[str]:
        """What the tool was asked, in order: prepare, look (a submit that sends
        nothing) or send."""
        found = []
        for argv in self.calls():
            if argv[2] == "prepare":
                found.append("prepare")
            else:
                found.append("look" if "--no-broadcast" in argv else "send")
        return found

    def journal_files(self) -> dict:
        if not self.journal.dir.is_dir():
            return {}
        return {p.name: p.read_bytes() for p in sorted(self.journal.dir.glob("*.jsonl"))}

    def generation(self, op_id=STEP, number=1) -> Path:
        return self.ceremony / "owner-requests" / op_id / f"g{number}"

    def request(self, op_id=STEP, number=1) -> dict:
        return json.loads((self.generation(op_id, number) / "request" / "request.json").read_text())

    def request_hash(self, op_id=STEP, number=1) -> str:
        return towner.request_hash(self.request(op_id, number))

    def sign(self, op_id=STEP, number=1, into=None) -> Path:
        """What the owner brings back: the signed order of a generation's request,
        placed in that generation's directory (or `into`, another one's)."""
        request = self.request(op_id, number)
        signed = {
            "schema": "tos-owner-signed-v1",
            "operation": request["operation"],
            "order": request["order"],
            "terms": request["terms"],
            "message_boc": f"signed:{request['request_boc']}",
        }
        path = (into or self.generation(op_id, number)) / "signed.json"
        path.write_text(json.dumps(signed))
        return path

    def fate(self, value, op_id=STEP, number=1, **fields) -> None:
        digest = self.request_hash(op_id, number)

        def change(state):
            state["requests"][digest].update(fate=value, **fields)

        self.edit(change)

    def wallet(self, **fields) -> None:
        self.edit(lambda state: state["wallet"].update(fields))

    def used(self) -> None:
        """The wallet ran a request: its daily key's nonce moves on."""
        self.edit(lambda state: state["wallet"].update(nonce=state["wallet"]["nonce"] + 1))

    def view(self, op_id=STEP):
        return self.orders.view(op_id)


@pytest.fixture
def world(tmp_path, monkeypatch):
    # Nothing of this machine's vault may reach the tool.
    monkeypatch.setenv("VAULT_URL", "file:///nowhere?master_key=never")
    return World(tmp_path)


def plan(order="deposit", amount=5 * NANO, **changes) -> dict:
    kinds = {name: entry[1] for name, entry in towner.ORDERS.items()}
    args = {"pool": SEAT, "amount_nanotos": amount}
    destination = POOL
    if order == "change-operator":
        args = {"pool": SEAT, "new_operator": NEW_OPERATOR}
    if order == "transfer":
        args, destination = {"to": RECIPIENT, "amount_nanotos": amount}, RECIPIENT
    made = {
        "kind": kinds.get(order, "principal"),
        "wallet": OWNER,
        "destination": destination,
        "name": SEAT,
        "signer": "tosctl",
        "owner_wallet": SEAT,
        "order": order,
        "order_args": args,
    }
    made.update(changes)
    return made


def run(world, step=STEP, p=None, **kw):
    return world.orders.run(step, p or plan(), world.tool(), **kw)


def waits(world, step=STEP, p=None, **kw) -> str:
    with pytest.raises(towner.OwnerWaiting) as caught:
        run(world, step, p, **kw)
    return str(caught.value)


def refuses(world, message, step=STEP, p=None, **kw) -> str:
    with pytest.raises(ops.OperationRefused, match=message) as caught:
        run(world, step, p, **kw)
    assert not isinstance(caught.value, towner.OwnerWaiting)
    return str(caught.value)


def unchanged(world, call):
    """`call` leaves the journal as it is and sends nothing."""
    files, sent = world.journal_files(), world.state()["sent"]
    call()
    assert world.journal_files() == files
    assert world.state()["sent"] == sent


def prepared(world, step=STEP, p=None) -> str:
    """Plan and prepare; returns the request hash of the generation now open."""
    waits(world, step, p)
    return world.view(world.journal.newest(step)).current.request_hash


def settled(world, step=STEP, p=None) -> dict:
    """One operation from its plan to its settlement."""
    prepared(world, step, p)
    op_id = world.journal.newest(step)
    world.sign(op_id, world.view(op_id).current.number)
    record = run(world, step, p)
    world.used()
    return record


# ---------------------------------------------------------------- the command lines


def files(world) -> list[str]:
    return ["--quantum-identity", str(world.identity), "--owner-config", str(world.config)]


ORDER_LINES = {
    "deploy-pool": ["deploy-pool", "--pool", SEAT, "--amount-nanotos", str(5 * NANO)],
    "deposit": ["deposit", "--pool", SEAT, "--amount-nanotos", str(5 * NANO)],
    "withdraw": ["withdraw", "--pool", SEAT, "--amount-nanotos", str(5 * NANO)],
    "change-operator": ["change-operator", "--pool", SEAT, "--new-operator", NEW_OPERATOR],
    "transfer": ["transfer", "--to", RECIPIENT, "--amount-nanotos", str(5 * NANO)],
}


@pytest.mark.parametrize("order", sorted(ORDER_LINES))
def test_each_order_reaches_the_tool_with_exactly_these_arguments(world, order):
    step = f"op-{order}"
    waits(world, step, plan(order))
    directory = world.generation(step)
    assert world.calls() == [
        [
            "wallet",
            "owner",
            "prepare",
            *files(world),
            "--operation",
            step,
            "--output",
            str(directory / "request"),
            *ORDER_LINES[order],
        ]
    ]
    world.sign(step)
    record = run(world, step, plan(order))
    assert record["state"] == "settled"
    digest = world.request_hash(step)
    signed = ["--signed", str(directory / "signed.json"), "--expect-request", digest]
    assert world.calls()[1:] == [
        ["wallet", "owner", "submit", *files(world), *signed, "--no-broadcast"],
        ["wallet", "owner", "submit", *files(world), *signed],
    ]


def test_every_submit_names_its_request_and_nothing_ever_signs(world):
    settled(world)
    waits(world, "second", plan("transfer"))
    waits(world, "second", plan("transfer"))
    calls = world.calls()
    assert [argv[2] for argv in calls] == ["prepare", "submit", "submit", "prepare", "submit"]
    for argv in calls:
        assert "sign" not in argv and "--rescue" not in argv and "--new-ledger" not in argv
        assert "--attach-nanotos" not in argv and "--valid-for" not in argv
        if argv[2] == "submit":
            name = "second" if "/second/" in " ".join(argv) else STEP
            assert argv[argv.index("--expect-request") + 1] == world.request_hash(name)
    # The look without a signed order names the request directory and sends nothing.
    assert calls[-1][7:] == [
        "--request",
        str(world.generation("second") / "request"),
        "--expect-request",
        world.request_hash("second"),
        "--no-broadcast",
    ]


def test_the_tool_gets_no_vault_from_this_machines_environment(world):
    prepared(world)
    assert "PATH" in world.state()["calls"][0]["env"]
    assert "VAULT_URL" not in world.state()["calls"][0]["env"]


def test_a_new_ledger_and_a_validity_are_passed_only_when_given(world):
    tool = world.tool(new_ledger=True, valid_for=900)
    with pytest.raises(towner.OwnerWaiting):
        world.orders.run(STEP, plan(), tool)
    argv = world.calls()[0]
    assert argv[argv.index("--output") + 2 : argv.index("deposit")] == [
        "--valid-for",
        "900",
        "--new-ledger",
    ]
    assert world.request()["terms"]["deadline"] == 1_800_000_900


def test_the_tools_general_configuration_goes_by_its_environment(world, tmp_path):
    general = tmp_path / "tosctl-config.json"
    general.write_text("{}")
    seen = []

    def runner(command, **kw):
        seen.append(kw["env"])
        return towner.subprocess.run(command, **kw)

    with pytest.raises(towner.OwnerWaiting):
        world.orders.run(STEP, plan(), world.tool(tosctl_config=general, runner=runner))
    assert seen[0]["CONFIG_PATH"] == str(general)
    assert set(seen[0]) <= {"PATH", "HOME", "LANG", "TMPDIR", "CONFIG_PATH"}


def test_the_owner_is_told_what_to_sign_and_where_to_put_it(world):
    message = waits(world)
    assert message == f"{STEP} waits for the owner's signature"
    directory = world.generation()
    note = world.notes[-1]
    assert note.startswith(
        f"{STEP}: generation 1, request {world.request_hash()}, "
        "deadline 1800001800 (2027-01-15 08:30:00 UTC).\n"
    )
    # One line says what is carried; the command names files as they are on the
    # offline machine, and no path of this machine.
    assert (
        f"The owner carries {directory / 'request'} to the offline machine and runs there, "
        "in the directory that now holds `request`:\n"
        "  tosctl wallet owner sign --quantum-identity wallet-identity.json "
        "--owner-config owner-offline.json --request request --output signed.json\n"
        "The tool writes `signed.json` there. It is carried back, "
        f"the signed order is placed at {directory / 'signed.json'} and this command is run "
        "again.\n"
    ) in note
    command = next(line for line in note.splitlines() if "wallet owner sign" in line)
    assert str(world.ceremony) not in command and "/" not in command
    assert "compares the signing screen with these lines, name by name" in note
    assert "means: do not sign" in note


def screen(note: str) -> list[str]:
    """The lines of a hand-over text that are written as the signing screen writes
    them: from `operation` to `request hash`."""
    lines = note.splitlines()
    first = next(i for i, line in enumerate(lines) if line.strip().startswith("operation  "))
    last = next(i for i, line in enumerate(lines) if line.strip().startswith("request hash  "))
    return lines[first : last + 1]


# What every order's screen ends with here: the owner's wallet, the key, the place in
# the wallet's sequence, the deadline, the request.
def tail(world, step) -> list[str]:
    return [
        f"              wallet  {OWNER}",
        "                 key  daily",
        "     epoch and nonce  0 0",
        "            deadline  2027-01-15 08:30:00 UTC",
        f"        request hash  {world.request_hash(step)}",
    ]


SCREENS = {
    "deploy-pool": [
        "               order  deploy a pool with its first deposit",
        f"                pool  {SEAT} {POOL}",
        f"       initial owner  {OWNER} (this wallet)",
        f"        wallet sends  5.000000000 TOS (5000000000 nanotos) to {POOL}, mode 3, "
        "not bounceable",
    ],
    "deposit": [
        "               order  deposit into the pool",
        f"                pool  {SEAT} {POOL}",
        f"        wallet sends  5.000000000 TOS (5000000000 nanotos) to {POOL}, mode 3, bounceable",
    ],
    "withdraw": [
        "               order  withdraw from the pool",
        f"                pool  {SEAT} {POOL}",
        "    requested amount  5.000000000 TOS (5000000000 nanotos)",
        f"             paid to  {OWNER} (this wallet)",
        f"        wallet sends  0.500000000 TOS (500000000 nanotos) to {POOL}, mode 3, bounceable",
    ],
    "change-operator": [
        "               order  change the pool's operator",
        f"                pool  {SEAT} {POOL}",
        f"        new operator  {NEW_OPERATOR}",
        f"        wallet sends  0.200000000 TOS (200000000 nanotos) to {POOL}, mode 3, bounceable",
    ],
    "transfer": [
        "               order  transfer in workchain 0",
        f"           recipient  {RECIPIENT}",
        f"        wallet sends  5.000000000 TOS (5000000000 nanotos) to {RECIPIENT}, mode 3, "
        "bounceable",
    ],
}


@pytest.mark.parametrize("order", sorted(SCREENS))
def test_the_owner_is_given_the_lines_of_the_signing_screen_for_each_order(world, order):
    step = f"op-{order}"
    waits(world, step, plan(order))
    note = world.notes[-1]
    expected = [f"           operation  {step}", *SCREENS[order], *tail(world, step)]
    assert screen(note) == expected
    # Every later run that hands this request over says the same, word for word.
    waits(world, step, plan(order))
    assert world.notes == [note, note]


def test_a_withdrawal_of_all_is_named_in_words_and_never_as_an_amount(world):
    assert towner.WITHDRAW_ALL_NANOTOS == elections.WITHDRAW_ALL_NANOTOS
    p = plan("withdraw", amount=towner.WITHDRAW_ALL_NANOTOS, intent="all")
    waits(world, "all-1", p)
    note = world.notes[-1]
    assert (
        "    requested amount  all the pool can pay (the screen shows one billion TOS, the "
        "amount that stands for all)"
    ) in screen(note)
    assert str(towner.WITHDRAW_ALL_NANOTOS) not in note and "1000000000." not in note


def test_one_nanotos_less_than_all_is_an_amount_like_any_other(world):
    waits(world, "most-1", plan("withdraw", amount=towner.WITHDRAW_ALL_NANOTOS - 1))
    assert (
        "    requested amount  999999999.999999999 TOS (999999999999999999 nanotos)"
        in world.notes[-1]
    )


def test_a_transfer_to_the_masterchain_is_named_as_the_screen_names_it(world):
    waits(world, "pay-master", to_master())
    assert screen(world.notes[-1])[1:4] == [
        "               order  transfer to the masterchain (workchain -1)",
        f"           recipient  {MASTER}",
        f"        wallet sends  2.000000000 TOS (2000000000 nanotos) to {MASTER}, mode 3, "
        "bounceable",
    ]


def test_amounts_and_times_are_written_as_the_screen_writes_them(monkeypatch):
    assert towner.screen_tos(0) == "0.000000000 TOS (0 nanotos)"
    assert towner.screen_tos(1) == "0.000000001 TOS (1 nanotos)"
    assert towner.screen_tos(12 * NANO + 30) == "12.000000030 TOS (12000000030 nanotos)"
    # The deadline is in UTC wherever this machine's clock is set to.
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    try:
        assert towner.screen_utc(0) == "1970-01-01 00:00:00 UTC"
        assert towner.screen_utc(1_800_001_860) == "2027-01-15 08:31:00 UTC"
    finally:
        monkeypatch.undo()
        time.tzset()


def test_the_lines_are_those_of_a_screen_the_tool_itself_printed():
    """A screen the owner's tool printed for a transfer by identity, line for line:
    every line that follows from the plan and the request is written here as there."""
    recorded = (TRANSFERS / "results" / "screen-to-identity-with-reference.txt").read_text()
    shown = [line for line in recorded.splitlines() if line.strip()]
    wallet = "0:e2a408ac5b9857421f02806af34dbd0261c069a5faf9a78938823c2078d5a0e9"
    paid = "0:cee10ddf18be88fe60ad8088911a183e91cb1b92993dc53cca8d72bf91c2c927"
    p = by_identity(wallet=wallet, destination=paid)
    birth = towner.expected_order(p)[towner.IDENTITY_ORDER]["recipient"]
    request = {
        "order": {towner.IDENTITY_ORDER: {"recipient": birth, "amount_nanotos": 5 * NANO}},
        "terms": {"rescue": False, "epoch": 0, "nonce": 0, "deadline": 1_800_001_860},
    }
    ours = [
        f"{name:>{towner.SCREEN_NAME_WIDTH}}  {value}"
        for name, value in towner.screen_lines("first", p, request, "hash")
    ]
    names = [name for name, _ in towner.screen_lines("first", p, request, "hash")]
    assert names == [
        "operation",
        "order",
        "recipient",
        "recipient birth daily key (SHA-256)",
        "recipient birth rescue key",
        "wallet sends",
        "wallet",
        "key",
        "epoch and nonce",
        "deadline",
        "request hash",
    ]
    # The same lines in the same order as on the recorded screen, which has others
    # between them.
    found = []
    for line in shown:
        name = line.partition("  ")[0] if line.startswith("recipient birth") else None
        name = name or line.strip().partition("  ")[0]
        if name in names:
            found.append(line)
    assert [line.strip().partition("  ")[0] for line in found] == names
    keys = ("recipient birth daily key (SHA-256)", "recipient birth rescue key")
    for line, mine in zip(found, ours, strict=True):
        if line.startswith(keys):
            # The recorded wallet's keys are not this test's; the name and the two
            # spaces after it are.
            assert mine.startswith(line.partition("  ")[0] + "  ")
        elif line.strip().startswith("deadline"):
            assert line == mine + " (in 1800 s)"
        else:
            assert line == mine


def test_the_text_follows_the_journaled_request_not_the_file_beside_it(world):
    waits(world)
    note = world.notes[-1]
    # The request file on this machine is replaced after it was journaled: the owner
    # is still told what the journal holds, which is what was compared with the plan.
    path = world.generation() / "request" / "request.json"
    other = json.loads(path.read_text())
    other["terms"]["nonce"] = 9
    other["order"]["deposit"]["amount_nanotos"] = 6 * NANO
    path.write_text(json.dumps(other))
    waits(world)
    assert world.notes[-1] == note


# ---------------------------------------------------------------- the journal lines


def test_the_journal_tells_the_plan_the_request_and_the_result(world):
    record = settled(world)
    lines = world.journal.lines(STEP)
    assert [line["state"] for line in lines] == ["planned", "prepared", "broadcast", "settled"]
    assert {k: v for k, v in lines[0].items() if k not in ("state", "utc")} == plan()
    request_text = (world.generation() / "request" / "request.json").read_text()
    terms = world.request()["terms"]
    assert {k: v for k, v in lines[1].items() if k != "utc"} == {
        "state": "prepared",
        "generation": 1,
        "request_hash": world.request_hash(),
        "directory": f"owner-requests/{STEP}/g1",
        "deadline": terms["deadline"],
        "epoch": 0,
        "nonce": 0,
        "rescue": False,
        "authority_hash": AUTHORITY,
        "tool_sha256": lib.sha256_file(world.executable),
        "request_json": request_text,
    }
    assert lines[3]["result"]["result"] == "confirmed"
    assert json.loads(lines[3]["result_line"]) == lines[3]["result"]
    assert lines[3]["result"]["credited_nanotos"] == str(5 * NANO)
    # Nothing of a message signed on this machine.
    for gone in ("boc", "seqno", "valid_until", "external_hash", "boundary", "gate_witness"):
        assert gone not in record
    assert run(world)["state"] == "settled"
    assert world.actions() == ["prepare", "look", "send"]


def test_what_the_caller_read_of_the_target_is_kept_as_an_observation(world):
    prepared(world)
    world.sign()
    record = run(world, observe=lambda: {"pool_balance": 7})
    assert record["observed"] == {"pool_balance": 7} and record["state"] == "settled"


# ---------------------------------------------------------------- the plan


def test_a_name_the_tool_would_not_take_is_refused_when_planned(world):
    long = "w" * 65
    unchanged(
        world, lambda: refuses(world, "65 characters\\) is not a name the owner's tool", long)
    )
    assert world.calls() == [] and not world.journal_files()
    waits(world, "w" * 64)


@pytest.mark.parametrize(
    "changes, message",
    [
        (dict(signer="coordinator"), "is signed by tosctl"),
        (dict(order="pause"), "not an order of a pool owner"),
        (dict(order="migrate"), "not an order of a pool owner"),
        (dict(kind="withdraw"), "is journaled as principal"),
        (dict(wallet="-1:" + "0e" * 32), "is in workchain 0"),
        (dict(destination="0:" + "0e" * 32), "a pool is in the masterchain"),
        (dict(order_args={"pool": "other", "amount_nanotos": 1}), "is named main"),
        (dict(order_args={"pool": SEAT, "amount_nanotos": 0}), "not an amount"),
        (dict(order_args={"pool": SEAT, "amount_nanotos": -5}), "not an amount"),
        (dict(order_args={"pool": SEAT, "amount_nanotos": 2**64}), "not an amount"),
        (dict(order_args={"pool": SEAT, "amount_nanotos": True}), "not an amount"),
        (dict(order_args={"pool": SEAT, "amount_nanotos": "5"}), "not an amount"),
        (dict(order_args={"pool": SEAT}), "takes exactly"),
        (
            dict(order_args={"pool": SEAT, "amount_nanotos": 1, "rescue": True}),
            "takes exactly",
        ),
        (dict(boc="AAAA"), "unknown fields \\['boc'\\]"),
        (dict(owner_wallet=None), "missing \\['owner_wallet'\\]"),
    ],
)
def test_a_plan_that_is_not_one_order_of_the_owner_is_refused(world, changes, message):
    unchanged(world, lambda: refuses(world, message, p=plan(**changes)))
    assert world.calls() == [] and not world.journal_files()


@pytest.mark.parametrize(
    "p, message",
    [
        (
            plan("transfer", destination=OWNER, order_args={"to": OWNER, "amount_nanotos": 1}),
            "own wallet",
        ),
        (
            plan(
                "transfer",
                destination="1:" + "aa" * 32,
                order_args={"to": "1:" + "aa" * 32, "amount_nanotos": 1},
            ),
            "workchain 0 or in the masterchain",
        ),
        (plan("transfer", destination="0:" + "aa" * 32), "pays its destination"),
        (
            plan("change-operator", order_args={"pool": SEAT, "new_operator": "0:" + "9a" * 32}),
            "an operator is in the masterchain",
        ),
    ],
)
def test_a_transfer_or_an_operator_outside_what_the_tool_takes_is_refused(world, p, message):
    unchanged(world, lambda: refuses(world, message, "op-1", p))
    assert world.calls() == []


def test_an_operation_keeps_its_plan(world):
    prepared(world)
    unchanged(
        world,
        lambda: refuses(
            world, "another plan \\(differing: \\['order_args'\\]\\)", p=plan(amount=6 * NANO)
        ),
    )
    assert world.actions() == ["prepare"]


def test_a_business_check_that_refuses_the_plan_leaves_no_record(world):
    def business():
        raise ops.OperationRefused("the owner would keep too little")

    refuses(world, "would keep too little", business=business)
    assert world.calls() == [] and not world.journal_files()


# ---------------------------------------------------------------- what a result does


def open_with_signed(world):
    prepared(world)
    world.sign()


def test_confirmed_settles(world):
    open_with_signed(world)
    assert run(world)["state"] == "settled"
    assert world.state()["sent"] == [world.request_hash()]


def test_failed_fails_and_only_a_person_starts_another_attempt(world):
    open_with_signed(world)
    world.edit(lambda state: state.update(on_send="failed"))
    refuses(world, "failed: .* a person may start another attempt, under a new name")
    assert world.view().state == "failed"
    unchanged(world, lambda: refuses(world, f"retry --step {STEP}"))
    assert world.actions() == ["prepare", "look", "send"]


def test_expired_closes_the_generation_and_the_same_name_is_prepared_again(world):
    first = prepared(world)
    world.fate("expired")
    message = waits(world)
    assert "expired unused" in message and "prepare the next one under the same name" in message
    lines = world.journal.lines(STEP)
    assert [line["state"] for line in lines] == ["planned", "prepared", "planned"]
    assert lines[2]["closed_generation"] == 1 and lines[2]["closed_request_hash"] == first
    assert lines[2]["closed_result"]["result"] == "expired"
    assert world.view().state == "planned" and world.view().current is None
    second = prepared(world)
    assert second != first and world.view().current.number == 2
    assert world.generation(number=2).is_dir() and world.journal.newest(STEP) == STEP
    assert world.calls()[-1][world.calls()[-1].index("--operation") + 1] == STEP
    # The first generation's directory is as the tool left it.
    assert world.request_hash(number=1) == first
    world.sign(number=2)
    assert run(world)["state"] == "settled"
    assert world.state()["sent"] == [second]


def test_open_without_the_signed_order_only_repeats_the_instructions(world):
    prepared(world)
    unchanged(world, lambda: waits(world))
    assert world.actions() == ["prepare", "look"]
    assert len(world.notes) == 2 and world.notes[0] == world.notes[1]


def test_unknown_changes_nothing_and_waits(world):
    open_with_signed(world)
    world.fate("unknown")
    unchanged(world, lambda: waits(world))
    assert "cannot say yet" in waits(world)
    assert world.view().state == "prepared" and world.actions() == ["prepare", "look", "look"]


def test_unknown_after_sending_stays_broadcast_with_the_tools_answer(world):
    open_with_signed(world)
    world.edit(lambda state: state.update(on_send="unknown"))
    assert "Never prepare this business under another name" in waits(world)
    lines = world.journal.lines(STEP)
    assert [line["state"] for line in lines] == ["planned", "prepared", "broadcast", "broadcast"]
    assert "message_hash" not in lines[2]
    assert lines[3]["result"]["result"] == "unknown"
    assert lines[3]["message_hash"] == lines[3]["result"]["message_hash"]
    unchanged(world, lambda: waits(world))
    world.fate("confirmed")
    assert run(world)["state"] == "settled"
    # One message, however often the command ran.
    assert world.state()["sent"] == [world.request_hash()]
    assert world.actions() == ["prepare", "look", "send", "look", "look"]


def test_unknown_under_a_changed_authority_points_to_the_owner_and_changes_nothing(world):
    open_with_signed(world)
    world.fate("unknown", authority_changed=True)
    for _ in range(2):
        unchanged(
            world, lambda: refuses(world, "authority changed while generation 1 .*owner-close")
        )
    assert world.view().state == "prepared"
    assert world.actions() == ["prepare", "look", "look"]
    assert not world.generation(number=2).exists()


@pytest.mark.parametrize("value", ["already", "superseded", "done", None, 7])
def test_a_result_that_is_not_acted_on_changes_nothing_and_is_never_success(world, value):
    open_with_signed(world)
    world.fate("unknown", line={"result": value})
    unchanged(world, lambda: refuses(world, "stays as it is: the result .* is not acted on here"))
    assert world.view().state == "prepared" and "send" not in world.actions()


@pytest.mark.parametrize("value", ["open", "expired"])
def test_a_result_that_contradicts_a_changed_authority_changes_nothing(world, value):
    open_with_signed(world)
    world.fate(value, line={"authority_changed": True})
    unchanged(world, lambda: refuses(world, "under a changed authority contradicts itself"))
    assert "send" not in world.actions()


def test_a_sending_run_that_answers_open_is_not_understood(world):
    open_with_signed(world)
    world.edit(lambda state: state.update(on_send="open"))
    refuses(world, "a sending run does not answer open")
    assert world.view().state == "broadcast"
    assert world.journal.lines(STEP)[-1]["result"]["result"] == "open"


@pytest.mark.parametrize(
    "line, message",
    [
        ({"operation": "principal-other"}, "is of the operation 'principal-other', not"),
        ({"request_hash": "ab" * 32}, "is of the request 'abab.*', not generation 1"),
        ({"request_hash": None}, "is of the request None"),
        ({"order": "withdraw"}, "is of the order 'withdraw', not deposit"),
        ({"authority_changed": "no"}, "does not say whether the wallet's authority changed"),
        ({"authority_changed": 0}, "does not say whether the wallet's authority changed"),
        ({"authority_changed": 1}, "does not say whether the wallet's authority changed"),
        ({"message_hash": None}, "names the message None, which a run with the signed order"),
    ],
)
def test_a_result_line_of_another_operation_or_request_changes_nothing(world, line, message):
    open_with_signed(world)
    world.fate("confirmed", line=line)
    unchanged(world, lambda: refuses(world, message))
    assert world.view().state == "prepared" and "send" not in world.actions()


def test_a_result_line_without_the_changed_authority_field_changes_nothing(world):
    open_with_signed(world)
    digest = world.request_hash()
    line = {
        "operation": STEP,
        "message_hash": "ab" * 32,
        "result": "confirmed",
        "detail": "x",
        "request_hash": digest,
        "order": "deposit",
        "requested_nanotos": str(5 * NANO),
        "credited_nanotos": str(5 * NANO),
    }
    world.edit(lambda s: s.update(submit={"stdout": json.dumps(line) + "\n", "returncode": 0}))
    unchanged(world, lambda: refuses(world, "does not say whether the wallet's authority changed"))


@pytest.mark.parametrize(
    "stdout, returncode, message",
    [
        ("", 1, "gave no result for principal-main \\(exit status 1\\)"),
        ("", 0, "gave no result"),
        ("not json\n", 1, "is not JSON"),
        ("[]\n", 1, "is not an object"),
        ('{"a":1}\n{"b":2}\n', 1, "gave no result"),
    ],
)
def test_without_one_result_line_nothing_is_recorded(world, stdout, returncode, message):
    open_with_signed(world)
    world.edit(lambda s: s.update(submit={"stdout": stdout, "returncode": returncode}))
    unchanged(world, lambda: refuses(world, message))
    assert world.view().state == "prepared"


@pytest.mark.parametrize("result, status", [("confirmed", 1), ("unknown", 0), ("open", 0)])
def test_a_result_that_disagrees_with_the_exit_status_is_not_taken(world, result, status):
    open_with_signed(world)
    digest = world.request_hash()
    line = {
        "operation": STEP,
        "message_hash": "ab" * 32,
        "result": result,
        "detail": "x",
        "request_hash": digest,
        "order": "deposit",
        "authority_changed": False,
        "requested_nanotos": str(5 * NANO),
        "credited_nanotos": str(5 * NANO),
    }
    world.edit(lambda s: s.update(submit={"stdout": json.dumps(line) + "\n", "returncode": status}))
    unchanged(world, lambda: refuses(world, f"answered '{result}' with exit status {status}"))


@pytest.mark.parametrize(
    "line, message",
    [
        ({"credited_nanotos": None}, "confirmed without the amount credited_nanotos"),
        ({"credited_nanotos": 5 * NANO}, "confirmed without the amount credited_nanotos"),
        ({"credited_nanotos": "5.0"}, "confirmed without the amount credited_nanotos"),
        ({"requested_nanotos": str(6 * NANO)}, "confirmed for 6000000000 nanotos, not the planned"),
    ],
)
def test_a_confirmation_without_this_orders_amounts_is_not_success(world, line, message):
    open_with_signed(world)
    world.fate("confirmed", line=line)
    unchanged(world, lambda: refuses(world, message))
    assert world.view().state == "prepared"


def test_a_withdrawal_settles_with_what_the_pool_paid_and_what_arrived(world):
    step = "w-1"
    prepared(world, step, plan("withdraw"))
    world.sign(step)
    world.fate("open", step, pool_paid=3 * NANO)
    record = run(world, step, plan("withdraw"))
    assert record["state"] == "settled"
    assert record["result"]["requested_nanotos"] == str(5 * NANO)
    assert record["result"]["pool_paid_nanotos"] == str(3 * NANO)
    assert record["result"]["arrived_nanotos"] == str(3 * NANO + 497_461_500)


def test_a_change_of_operator_settles_without_amounts(world):
    step = "c-1"
    prepared(world, step, plan("change-operator"))
    world.sign(step)
    record = run(world, step, plan("change-operator"))
    assert record["state"] == "settled" and "requested_nanotos" not in record["result"]


def test_a_tool_that_does_not_answer_in_time_leaves_the_journal_as_it_is(world):
    prepared(world)

    def runner(command, **kw):
        raise towner.subprocess.TimeoutExpired(command, kw["timeout"])

    files_before = world.journal_files()
    with pytest.raises(towner.OwnerWaiting, match="did not answer within 180 s"):
        world.orders.run(STEP, plan(), world.tool(runner=runner))
    assert world.journal_files() == files_before


# ---------------------------------------------------------------- a file in the wrong place


def test_another_operations_signed_order_is_not_sent_or_recorded(world):
    settled(world, "first", plan("transfer"))
    prepared(world)
    # The signed order of the finished transfer, put where this deposit's belongs.
    world.sign("first", into=world.generation())
    sent = world.state()["sent"]
    unchanged(
        world, lambda: refuses(world, "gave no result .* holds the request .* not the expected")
    )
    assert world.state()["sent"] == sent and world.view().state == "prepared"


def test_an_earlier_generations_signed_order_is_not_sent_or_recorded(world):
    prepared(world)
    world.fate("expired")
    waits(world)
    prepared(world)
    world.sign(number=1, into=world.generation(number=2))
    # Open again for the tool, as an order signed before the expiry was proven would be.
    world.fate("open", number=1)
    unchanged(world, lambda: refuses(world, "not the expected"))
    assert world.state()["sent"] == [] and world.view().current.number == 2


def test_a_signed_order_that_is_not_a_plain_file_is_not_used(world, tmp_path):
    prepared(world)
    elsewhere = world.sign(into=tmp_path)
    os.symlink(elsewhere, world.generation() / "signed.json")
    unchanged(world, lambda: refuses(world, "signed.json is not a regular file; nothing was sent"))
    assert world.actions() == ["prepare"]


# ---------------------------------------------------------------- reconcile, then the business check


def test_an_order_that_already_ran_is_recorded_whatever_the_business_check_says_now(world):
    open_with_signed(world)
    asked = []

    def business():
        asked.append(1)
        raise ops.OperationRefused("the pool lacks nothing any more")

    # The deposit ran, and the run that sent it stopped before its journal line.
    world.fate("confirmed")
    assert run(world, business=business)["state"] == "settled"
    assert asked == [] and world.actions() == ["prepare", "look"]


def test_a_withdrawal_that_was_sent_is_read_although_an_election_began(world):
    step = "w-1"
    p = plan("withdraw")
    prepared(world, step, p)
    world.sign(step)
    world.edit(lambda state: state.update(on_send="unknown"))
    waits(world, step, p)

    def business():
        raise ops.OperationRefused("an election is open")

    world.fate("confirmed", step)
    assert run(world, step, p, business=business)["state"] == "settled"


def test_nothing_is_sent_when_the_business_check_refuses(world):
    open_with_signed(world)

    def business():
        raise ops.OperationRefused("the pool lacks nothing any more")

    unchanged(world, lambda: refuses(world, "lacks nothing any more", business=business))
    assert world.actions() == ["prepare", "look"] and world.view().state == "prepared"
    # The signed order stays valid until its deadline; the tool then proves it expired.
    world.fate("expired")
    waits(world, business=business)
    assert world.view().state == "planned"


def test_nothing_is_prepared_when_the_business_check_refuses(world):
    prepared(world)
    world.fate("expired")
    waits(world)

    def business():
        raise ops.OperationRefused("the pool lacks nothing any more")

    unchanged(world, lambda: refuses(world, "lacks nothing any more", business=business))
    assert world.actions() == ["prepare", "look"]


def test_the_business_check_is_asked_at_the_plan_before_a_request_and_before_sending(world):
    asked = []
    waits(world, business=lambda: asked.append("plan and prepare"))
    waits(world, business=lambda: asked.append("no signed order"))
    world.sign()
    run(world, business=lambda: asked.append("send"))
    assert asked == ["plan and prepare", "send"]


# ---------------------------------------------------------------- generations


def test_the_local_clock_closes_no_generation(world, monkeypatch):
    open_with_signed(world)
    # Long past the deadline here; the tool, which reads proven time, says otherwise.
    monkeypatch.setattr(towner.time, "time", lambda: 4_000_000_000)
    world.fate("unknown")
    unchanged(world, lambda: waits(world))
    assert world.view().current.number == 1 and not world.generation(number=2).exists()
    world.fate("open")
    assert run(world)["state"] == "settled"


def test_after_unknown_no_path_gives_the_business_another_name(world):
    open_with_signed(world)
    world.fate("unknown")
    waits(world)
    with pytest.raises(ops.OperationRefused, match="is prepared; only a failed one"):
        world.orders.retry(STEP, "impatient")
    assert world.journal.newest(STEP) == STEP
    assert [name for name in world.journal_files()] == [f"{STEP}.jsonl"]


@pytest.mark.parametrize("state", ["planned", "prepared", "broadcast", "settled"])
def test_only_a_failed_or_manually_closed_attempt_is_retried(world, state):
    if state == "planned":
        prepared(world)
        world.fate("expired")
        waits(world)
    elif state == "prepared":
        prepared(world)
    elif state == "broadcast":
        open_with_signed(world)
        world.edit(lambda s: s.update(on_send="unknown"))
        waits(world)
    else:
        settled(world)
    assert world.view().state == state
    with pytest.raises(ops.OperationRefused, match=f"is {state}; only a failed one"):
        world.orders.retry(STEP, "again")
    assert list(world.journal_files()) == [f"{STEP}.jsonl"]


def failed(world, step=STEP, p=None):
    prepared(world, step, p)
    world.sign(step)
    world.edit(lambda state: state.update(on_send="failed"))
    with pytest.raises(ops.OperationRefused, match="failed"):
        run(world, step, p)
    world.edit(lambda state: state.update(on_send="confirmed"))
    world.used()


def test_a_retry_takes_over_the_plan_and_nothing_of_the_request_before(world):
    p = plan(intent="amount", value=5 * NANO)
    failed(world, p=p)
    successor = world.orders.retry(STEP, "the pool was not deployed yet")
    assert successor["id"] == f"{STEP}.attempt-2"
    line = world.journal.lines(successor["id"])[0]
    assert {k: v for k, v in line.items() if k != "utc"} == dict(
        p, state="planned", predecessor=STEP, reason="the pool was not deployed yet"
    )
    # The new attempt starts with its own first generation, under its own name.
    waits(world, p=p)
    argv = world.calls()[-1]
    assert argv[argv.index("--operation") + 1] == f"{STEP}.attempt-2"
    assert world.view(f"{STEP}.attempt-2").current.number == 1
    assert world.generation(f"{STEP}.attempt-2").is_dir()
    assert world.view(f"{STEP}.attempt-2").current.line["nonce"] == 1


def test_a_retry_needs_a_reason_and_a_name_the_tool_takes(world):
    step = "w" * 60
    failed(world, step)
    with pytest.raises(ops.OperationRefused, match="a retry needs a reason"):
        world.orders.retry(step, " ")
    with pytest.raises(ops.OperationRefused, match="70 characters\\) is not a name"):
        world.orders.retry(step, "again")
    assert list(world.journal_files()) == [f"{step}.jsonl"]


# ---------------------------------------------------------------- lost files


def test_a_lost_signed_order_is_made_again_from_the_same_request(world):
    open_with_signed(world)
    (world.generation() / "signed.json").unlink()
    unchanged(world, lambda: waits(world))
    assert world.calls()[-1][7] == "--request"
    world.sign()
    assert run(world)["state"] == "settled"


def test_a_lost_request_directory_is_not_needed_once_the_order_is_signed(world):
    open_with_signed(world)
    request = world.generation() / "request"
    request.rename(world.generation() / "lost")
    digest = world.view().current.request_hash
    assert run(world)["state"] == "settled"
    assert world.state()["sent"] == [digest]
    assert all("--request" not in argv for argv in world.calls())


def test_with_both_lost_the_request_is_rebuilt_from_the_journal_only_to_look(world):
    digest = prepared(world)
    text = (world.generation() / "request" / "request.json").read_text()
    seen = []
    real = towner.subprocess.run

    def runner(command, **kw):
        if "--request" in command:
            directory = Path(command[command.index("--request") + 1])
            seen.append((directory, sorted(p.name for p in directory.iterdir())))
            assert (directory / "request.json").read_text() == text
        return real(command, **kw)

    shutil.rmtree(world.generation() / "request")
    tool = world.tool(runner=runner)
    files_before = world.journal_files()
    with pytest.raises(towner.OwnerWaiting):
        world.orders.run(STEP, plan(), tool)
    assert world.journal_files() == files_before
    directory, names = seen[0]
    # Only the request file, somewhere else, and gone afterwards.
    assert names == ["request.json"] and not directory.exists()
    assert world.ceremony not in directory.parents
    assert not (world.generation() / "request").exists()
    argv = world.calls()[-1]
    assert argv[7:] == ["--request", str(directory), "--expect-request", digest, "--no-broadcast"]
    world.edit(lambda state: state["requests"][digest].update(fate="expired"))
    with pytest.raises(towner.OwnerWaiting, match="expired unused"):
        world.orders.run(STEP, plan(), tool)
    assert world.view().state == "planned"


def test_a_request_file_changed_on_disk_is_not_what_the_tool_is_shown(world):
    digest = prepared(world)
    path = world.generation() / "request" / "request.json"
    edited = json.loads(path.read_text())
    edited["terms"]["deadline"] = 1
    path.write_text(json.dumps(edited))
    unchanged(world, lambda: waits(world))
    argv = world.calls()[-1]
    shown = argv[argv.index("--request") + 1]
    assert shown != str(world.generation() / "request")
    assert argv[argv.index("--expect-request") + 1] == digest


def test_a_request_file_the_tool_refuses_gives_no_result_and_changes_nothing(world):
    prepared(world)
    # The journaled copy itself no longer rebuilds to its request.
    path = world.journal.path(STEP)
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    request = json.loads(lines[1]["request_json"])
    request["terms"]["deadline"] += 1
    lines[1]["request_json"] = json.dumps(request)
    path.write_text("".join(json.dumps(line) + "\n" for line in lines))
    unchanged(
        world,
        lambda: refuses(world, "gave no result .* is not the request its terms produce"),
    )
    assert world.view().state == "prepared"


# ---------------------------------------------------------------- an expiry seen without the signed order


class Crash(BaseException):
    pass


def crash_at(monkeypatch, op_id, point, hit=None):
    def hook(i, p):
        if hit is not None:
            hit.append((i, p))
        if (i, p) == (op_id, point):
            raise Crash(f"{i}:{point}")

    monkeypatch.setattr(ops, "crash_point", hook)


def test_an_expiry_the_tool_noted_is_read_again_and_closes_the_generation_once(world, monkeypatch):
    prepared(world)
    world.fate("expired")
    crash_at(monkeypatch, STEP, "close")
    with pytest.raises(Crash):
        run(world)
    assert world.view().state == "prepared"
    monkeypatch.setattr(ops, "crash_point", lambda i, p: None)
    # Another request has used the nonce since; the answer for this one is the same.
    world.used()
    waits(world)
    closing = [line for line in world.journal.lines(STEP) if "closed_generation" in line]
    assert len(closing) == 1 and world.view().state == "planned"
    assert world.actions() == ["prepare", "look", "look"]


# ---------------------------------------------------------------- a run that stops at each point


def drive(world, step, p, expire_first):
    """Run the operation to its settlement as a coordinator would: the same command
    again and again, the owner signing whatever generation is handed over, and for
    `expire_first` the first generation left to expire."""
    expired = not expire_first
    for _ in range(12):
        try:
            return run(world, step, p)
        except towner.OwnerWaiting:
            pass
        except ops.OperationRefused as exc:
            # A request recorded after its run was lost is never signed.
            assert "is not to be signed or sent" in str(exc)
            world.fate("expired", step, world.view(step).current.number)
            continue
        view = world.view(step)
        if view.state != "prepared":
            continue
        if not expired:
            expired = True
            world.fate("expired", step, view.current.number)
        elif not (world.generation(step, view.current.number) / "signed.json").exists():
            world.sign(step, view.current.number)
    raise AssertionError("the operation did not settle")


@pytest.mark.parametrize("order", ["transfer", "deposit"])
@pytest.mark.parametrize("point", towner.CRASH_POINTS)
def test_a_run_stopped_at_any_point_is_finished_by_running_again(world, monkeypatch, point, order):
    step, p = "op-1", plan(order)
    hit = []
    crash_at(monkeypatch, step, point, hit)
    with pytest.raises(Crash):
        drive(world, step, p, expire_first=point in ("close", "closed"))
    assert (step, point) in hit
    before = world.journal.lines(step)
    monkeypatch.setattr(ops, "crash_point", lambda i, p: None)
    record = drive(world, step, p, expire_first=False)
    lines = world.journal.lines(step)
    # Nothing recorded before the stop was rewritten, and nothing is recorded twice.
    assert lines[: len(before)] == before
    assert record["state"] == "settled"
    assert [line["state"] for line in lines].count("settled") == 1
    closed = [line["closed_generation"] for line in lines if "closed_generation" in line]
    assert closed == list(range(1, len(closed) + 1))
    assert [line["generation"] for line in lines if line["state"] == "prepared"] == list(
        range(1, len(closed) + 2)
    )
    state = world.state()
    # One message was sent, for the request that settled; every other request the
    # tool ever wrote was proven expired before the next one was asked for.
    assert state["sent"] == [record["request_hash"]]
    fates = [entry["fate"] for entry in state["requests"].values()]
    assert sorted(fates) == ["confirmed"] + ["expired"] * (len(fates) - 1)
    assert len(fates) == len(closed) + 1


def test_every_crash_point_is_one_the_tests_stop_at(world, monkeypatch):
    hit = []
    crash_at(monkeypatch, "none", "none", hit)
    drive(world, "op-1", plan("transfer"), expire_first=True)
    assert {point for _, point in hit} == set(towner.CRASH_POINTS)


def test_the_crash_hook_is_the_journals_own(world, monkeypatch):
    # The same environment variable as every other operation: the process exits.
    monkeypatch.setenv(ops.CRASH_ENV, f"{STEP}:prepared")
    exits = []
    monkeypatch.setattr(
        ops.os, "_exit", lambda code: exits.append(code) or (_ for _ in ()).throw(Crash())
    )
    with pytest.raises(Crash):
        run(world)
    assert exits == [70] and world.view().state == "prepared"


def test_a_request_found_after_a_stopped_run_is_recorded_whatever_the_check_says(
    world, monkeypatch
):
    step, p = "op-1", plan("transfer")
    crash_at(monkeypatch, step, "request")
    with pytest.raises(Crash):
        run(world, step, p)
    assert world.view(step).state == "planned" and world.generation(step).is_dir()
    monkeypatch.setattr(ops, "crash_point", lambda i, p: None)

    def business():
        raise AssertionError("asked about a request that is already out")

    waits(world, step, p, business=business)
    assert world.view(step).state == "prepared"
    # Recorded from the directory: the tool was not asked for a second request.
    assert world.actions() == ["prepare"]
    assert "wallet owner sign" in world.notes[-1]


def test_a_pool_order_found_after_a_stopped_run_is_recorded_but_never_signed(world, monkeypatch):
    crash_at(monkeypatch, STEP, "request")
    with pytest.raises(Crash):
        run(world)
    monkeypatch.setattr(ops, "crash_point", lambda i, p: None)
    refuses(world, "is not to be signed or sent: the tool's own statement of the pool was lost")
    assert world.view().state == "prepared" and world.notes == []
    world.sign()
    unchanged(world, lambda: refuses(world, "is not to be signed or sent"))
    assert world.actions() == ["prepare", "look"]
    assert world.orders.open_generations(OWNER)[0]["id"] == STEP
    world.fate("expired")
    waits(world)
    assert world.view().state == "planned"


def test_a_directory_left_without_a_request_is_used_for_the_same_generation(world, monkeypatch):
    crash_at(monkeypatch, STEP, "prepare")
    with pytest.raises(Crash):
        run(world)
    assert world.generation().is_dir() and not (world.generation() / "request").exists()
    monkeypatch.setattr(ops, "crash_point", lambda i, p: None)
    prepared(world)
    assert world.view().current.number == 1 and world.actions() == ["prepare"]


# ---------------------------------------------------------------- a request that is not the plan's


def test_a_pool_the_tool_computes_differently_is_not_handed_to_the_owner(world):
    other = "-1:" + "77" * 32
    world.edit(lambda state: state.update(prepare={"pool": other}))
    refuses(world, f"is not to be signed or sent: the tool computed the pool \\['main {other}'\\]")
    assert world.notes == []
    line = world.view().current.line
    assert line["withheld"].startswith("the tool computed the pool")
    world.sign()
    unchanged(world, lambda: refuses(world, "is not to be signed or sent"))
    assert world.state()["sent"] == []


@pytest.mark.parametrize(
    "change, message",
    [
        (
            {"order": {"deposit": {"pool": SEAT, "amount_nanotos": 6 * NANO}}},
            "its order is .* not the planned one",
        ),
        (
            {
                "order": {
                    "withdraw": {"pool": SEAT, "amount_nanotos": 5 * NANO, "attach_nanotos": 1}
                }
            },
            "its order is .* not the planned one",
        ),
        ({"rescue": True}, "asks for the rescue key's signature"),
        ({"exit": 1}, "ended with exit status 1 after writing the request"),
        ({"print_hash": "ab" * 32}, "printed the request hash .* the file holds"),
        ({"print_deadline": 5}, "printed the deadline .* the file holds"),
    ],
)
def test_a_request_that_is_not_the_planned_one_is_recorded_but_never_signed(world, change, message):
    world.edit(lambda state: state.update(prepare=change))
    refuses(world, f"is not to be signed or sent: .*{message}")
    assert world.view().state == "prepared" and world.notes == []
    world.sign()
    unchanged(world, lambda: refuses(world, "is not to be signed or sent"))
    assert world.state()["sent"] == []


def test_a_request_of_another_order_is_seen_to_expire_and_never_settles_the_plan(world):
    other = {"withdraw": {"pool": SEAT, "amount_nanotos": 5 * NANO, "attach_nanotos": 5 * 10**8}}
    world.edit(lambda state: state.update(prepare={"order": other}))
    refuses(world, "is not to be signed or sent")
    # Signed and sent by someone all the same: the plan was a deposit, and is not settled.
    world.fate("confirmed")
    unchanged(
        world, lambda: refuses(world, "the order withdraw ran, which is not the planned deposit")
    )
    assert world.view().state == "prepared"
    world.fate("expired")
    waits(world)
    assert world.view().state == "planned"


def test_the_attachments_expected_in_a_request_are_the_tools_own():
    p = plan("withdraw")
    expected = towner.expected_order(p)
    assert expected == {
        "withdraw": {"pool": SEAT, "amount_nanotos": 5 * NANO, "attach_nanotos": 500_000_000}
    }
    assert towner.expected_order(plan("change-operator")) == {
        "change_operator": {
            "pool": SEAT,
            "new_operator": NEW_OPERATOR,
            "attach_nanotos": 200_000_000,
        }
    }


def test_a_tool_that_writes_no_request_leaves_nothing_recorded(world):
    world.edit(lambda state: state.update(prepare={"fail": "the wallet has no funds"}))
    refuses(world, "prepared no request .* the wallet has no funds; nothing was recorded")
    assert world.view().state == "planned"
    assert not (world.generation() / "request").exists()
    prepared(world)


def test_a_directory_that_holds_another_operations_request_is_left_to_a_person(world):
    settled(world, "other", plan("transfer"))
    directory = world.generation()
    directory.mkdir(parents=True)
    shutil.copytree(world.generation("other") / "request", directory / "request")
    refuses(world, "the request file is of the operation 'other', not principal-main")


def test_only_a_signed_order_is_sent_and_a_submit_names_one_file(world, tmp_path):
    tool = world.tool()
    for kw in (
        dict(request=tmp_path, send=True),
        dict(send=False),
        dict(signed=tmp_path / "s", request=tmp_path, send=False),
    ):
        with world.journal.lock(), pytest.raises(ops.OperationRefused):
            tool.submit("ab" * 32, hold=world.journal.lock_fd, **kw)
    with world.journal.lock(), pytest.raises(ops.OperationRefused):
        tool.submit("AB" * 32, signed=tmp_path / "s", send=False, hold=world.journal.lock_fd)
    assert world.calls() == []


# ---------------------------------------------------------------- a tool that outlives its run


def test_the_tool_is_run_only_under_the_journal_lock(world, tmp_path):
    tool = world.tool()
    with pytest.raises(ops.OperationRefused, match="only under the journal lock"):
        tool.prepare(STEP, tmp_path / "request", plan(), hold=None)
    with pytest.raises(ops.OperationRefused, match="only under the journal lock"):
        tool.submit("ab" * 32, request=tmp_path, send=False, hold=world.journal.lock_fd)
    assert world.calls() == [] and world.journal.lock_fd is None


PARENT = """
import json, sys
sys.path.insert(0, {scripts!r})
import testnet_ops as ops
import testnet_owner as towner
orders = towner.OwnerOrders({ceremony!r}, notify=lambda text: None)
tool = towner.Tool({executable!r}, {identity!r}, {config!r}, die_with_parent={die!r})
try:
    orders.run({step!r}, json.loads({plan!r}), tool)
except ops.OperationRefused:
    pass
"""


def alive(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def until(condition, seconds=20.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.05)
    return condition()


def killed_run(world, tmp_path, where, delay, die_with_parent, step=STEP, p=None) -> int:
    """Another process runs the operation, its tool stays `delay` seconds before
    it puts out the request (or the message), and the process is killed while the
    tool is there. Returns the tool's process id."""
    pid_file = tmp_path / "tool.pid"
    world.edit(lambda state: state.update(delay={where: delay}, pid_file=str(pid_file)))
    script = PARENT.format(
        scripts=str(Path(towner.__file__).parent),
        ceremony=str(world.ceremony),
        executable=str(world.executable),
        identity=str(world.identity),
        config=str(world.config),
        die=die_with_parent,
        step=step,
        plan=json.dumps(p or plan()),
    )
    parent = subprocess.Popen([sys.executable, "-c", script])
    try:
        assert until(pid_file.is_file) and until(lambda: pid_file.read_text() != "")
    finally:
        parent.kill()
        parent.wait()
    return int(pid_file.read_text())


def no_delay(world) -> None:
    world.edit(lambda state: state.pop("delay", None))


STILL_RUNNING = "a signing tool that a run started and that is still running"


def test_a_prepare_that_outlives_its_killed_run_keeps_the_journal_lock(world, tmp_path, capsys):
    register(world)
    step, p = "op-1", plan("transfer")
    child = killed_run(world, tmp_path, "prepare", 3, False, step, p)
    # The run is dead, its tool is not: the request directory is still empty, and
    # nothing may conclude from that.
    assert alive(child) and world.view(step).state == "planned"
    assert list(world.generation(step).iterdir()) == []
    files_before = world.journal_files()
    with pytest.raises(ops.OperationRefused, match=STILL_RUNNING):
        abandon(world, step)
    with pytest.raises(ops.OperationRefused, match=STILL_RUNNING):
        run(world, step, p)
    with pytest.raises(ops.OperationRefused, match=STILL_RUNNING):
        close(world, NOT_EXECUTED, step)
    assert command(world, "owner-idle", "--owner-wallet", SEAT) == 1
    assert STILL_RUNNING in capsys.readouterr().err
    assert alive(child) and world.journal_files() == files_before
    # The tool ends and has put the request out: it is found, not given up.
    assert until(lambda: not alive(child))
    assert (world.generation(step) / "request" / "request.json").is_file()
    with pytest.raises(ops.OperationRefused, match="g1 holds something"):
        abandon(world, step)
    assert world.orders.open_generations(OWNER)[0]["request_published"] is True
    no_delay(world)
    waits(world, step, p)
    assert world.view(step).state == "prepared"


def test_a_prepare_that_is_killed_with_its_run_leaves_an_operation_that_may_be_given_up(
    world, tmp_path
):
    child = killed_run(world, tmp_path, "prepare", 60, False)
    with pytest.raises(ops.OperationRefused, match=STILL_RUNNING):
        abandon(world)
    os.kill(child, signal.SIGKILL)
    assert until(lambda: not alive(child))
    assert list(world.generation().iterdir()) == []
    assert abandon(world)["state"] == "closed-manual"
    assert world.orders.open_generations(OWNER) == []


def test_the_tool_is_ended_when_its_run_dies(world, tmp_path):
    if not sys.platform.startswith("linux"):
        pytest.skip("only Linux ends a program with the one that started it")
    child = killed_run(world, tmp_path, "prepare", 60, True)
    assert until(lambda: not alive(child), 10)
    assert list(world.generation().iterdir()) == []
    assert abandon(world)["state"] == "closed-manual"


def test_a_sending_run_that_outlives_its_killed_run_keeps_the_journal_lock(world, tmp_path):
    open_with_signed(world)
    child = killed_run(world, tmp_path, "send", 3, False)
    assert alive(child) and world.state()["sent"] == []
    files_before = world.journal_files()
    with pytest.raises(ops.OperationRefused, match=STILL_RUNNING):
        run(world)
    assert world.journal_files() == files_before
    assert until(lambda: not alive(child))
    no_delay(world)
    # It sent; the next run looks first and sends nothing again.
    assert world.state()["sent"] == [world.request_hash()]
    assert run(world)["state"] == "settled"
    assert world.state()["sent"] == [world.request_hash()]


# ---------------------------------------------------------------- a plan given up


def abandon(world, op_id=STEP, reason="not wanted any more", by="the operator", confirm=None):
    return world.orders.abandon(op_id, reason, by, confirm or confirmed)


def test_a_plan_that_never_had_a_request_may_be_given_up(world):
    world.edit(lambda state: state.update(prepare={"fail": "the wallet has no funds"}))
    refuses(world, "prepared no request")
    refuses(world, "is unfinished \\(planned\\)", "second", plan("transfer"))
    with pytest.raises(ops.OperationRefused, match="needs a reason"):
        abandon(world, reason=" ")
    with pytest.raises(ops.OperationRefused, match="needs who decided"):
        abandon(world, by="")
    asked = []
    record = abandon(
        world, reason="the owner will fund the wallet first", confirm=lambda *a: asked.append(a)
    )
    assert asked[0][1] == STEP and "decided by the operator" in asked[0][0]
    assert record["state"] == "closed-manual" and record["by"] == "owner-abandon"
    assert record["expired_generations"] == 0 and record["decided_by"] == "the operator"
    assert record["reason"] == "the owner will fund the wallet first" and record["decided_utc"]
    unchanged(world, lambda: refuses(world, "this name is never prepared again"))
    with pytest.raises(ops.OperationRefused, match="is closed-manual with 0 request"):
        abandon(world)
    # It used no place in the wallet's sequence, and the wallet goes on.
    assert settled(world, "second", plan("transfer"))["state"] == "settled"
    assert world.orders.retry(STEP, "funded now")["id"] == f"{STEP}.attempt-2"


def test_an_operation_whose_requests_all_expired_and_is_not_wanted_any_more_is_given_up(
    world, capsys
):
    register(world)
    prepared(world)
    world.fate("expired")
    waits(world)

    def business():
        raise ops.OperationRefused("the pool was funded otherwise")

    # For good: every run refuses before it prepares anything, and the wallet is
    # neither idle nor free for another operation.
    for _ in range(2):
        unchanged(world, lambda: refuses(world, "funded otherwise", business=business))
    assert command(world, "owner-idle", "--owner-wallet", SEAT) == 1
    refuses(world, "is unfinished \\(planned\\)", "second", plan("transfer"))
    capsys.readouterr()
    files_before = world.journal_files()
    args = ("owner-abandon", "--id", STEP, "--decided-by", "the operator", "--reason", "funded")
    assert command(world, *args) == 1
    assert "this step is a person's" in capsys.readouterr().err
    assert world.journal_files() == files_before
    parsed = elections.argparse.Namespace(
        ceremony=str(world.ceremony), id=STEP, decided_by="the operator", reason="funded"
    )
    record = elections.owner_abandon(parsed, confirm=confirmed)
    assert record["state"] == "closed-manual" and record["expired_generations"] == 1
    capsys.readouterr()
    assert command(world, "owner-idle", "--owner-wallet", SEAT) == 0
    assert json.loads(capsys.readouterr().out)["open"] == []
    unchanged(world, lambda: refuses(world, "this name is never prepared again"))
    # Nothing was asked of the tool for it, and the wallet goes on.
    assert world.actions() == ["prepare", "look"]
    assert settled(world, "second", plan("transfer"))["state"] == "settled"


def test_an_operation_with_a_request_that_may_still_run_is_never_given_up(world, monkeypatch):
    prepared(world)
    with pytest.raises(
        ops.OperationRefused, match="is prepared with 1 request\\(s\\) written and 0"
    ):
        abandon(world)
    world.sign()
    world.edit(lambda state: state.update(on_send="unknown"))
    waits(world)
    with pytest.raises(ops.OperationRefused, match="is broadcast with 1 request"):
        abandon(world)
    world.fate("expired")
    waits(world)
    # A second request the tool wrote in a run that stopped before its journal line.
    crash_at(monkeypatch, STEP, "request")
    with pytest.raises(Crash):
        run(world)
    monkeypatch.setattr(ops, "crash_point", lambda i, p: None)
    assert world.view().state == "planned" and (world.generation(number=2) / "request").is_dir()
    files_before = world.journal_files()
    with pytest.raises(ops.OperationRefused, match="g2 holds something: .* request 2 of"):
        abandon(world)
    assert world.journal_files() == files_before
    with pytest.raises(ops.OperationRefused, match="no operation none"):
        abandon(world, "none")


def test_a_next_directory_that_holds_anything_keeps_an_operation_from_being_given_up(
    world, monkeypatch
):
    crash_at(monkeypatch, STEP, "prepare")
    with pytest.raises(Crash):
        run(world)
    monkeypatch.setattr(ops, "crash_point", lambda i, p: None)
    directory = world.generation()
    # What the tool writes first, before the request directory has its name.
    (directory / ".owner-request-request").mkdir()
    with pytest.raises(ops.OperationRefused, match="g1 holds something"):
        abandon(world)
    (directory / ".owner-request-request").rmdir()
    assert abandon(world)["state"] == "closed-manual"


def test_a_closing_line_that_is_not_of_the_newest_request_does_not_count(world):
    prepared(world)
    world.fate("expired")
    waits(world)
    prepared(world)
    # The journal as a stopped or foreign writer could leave it: two requests
    # written, one proven expired, and the state planned.
    world.journal.append(STEP, {"state": "planned"})
    with pytest.raises(
        ops.OperationRefused, match="is planned with 2 request\\(s\\) written and 1"
    ):
        abandon(world)


def test_owner_abandon_is_for_an_offline_owners_record(world):
    world.journal.append(
        "fund-a", {"kind": "fund", "wallet": "-1:" + "11" * 32, "state": "planned"}
    )
    for op_id, message in (
        ("fund-a", "is not an offline owner's order"),
        ("w-9", "no operation w-9"),
    ):
        parsed = elections.argparse.Namespace(
            ceremony=str(world.ceremony), id=op_id, decided_by="x", reason="y"
        )
        with pytest.raises(lib.TestnetError, match=message):
            elections.owner_abandon(parsed, confirm=confirmed)
    assert world.journal.record("fund-a")["state"] == "planned"


# ---------------------------------------------------------------- the fence


def test_an_unfinished_operation_of_the_wallet_keeps_every_other_out(world):
    prepared(world)

    def second(state):
        message = f"operation {STEP} of {OWNER} is unfinished \\({state}\\)"
        unchanged(world, lambda: refuses(world, message, "second", plan("transfer")))
        assert "second.jsonl" not in world.journal_files()

    second("prepared")
    world.fate("expired")
    waits(world)
    # Planned again, with no request out: still this operation's turn.
    second("planned")
    assert world.actions() == ["prepare", "look"]


def test_the_fence_holds_for_an_operation_already_planned(world):
    prepared(world, "second", plan("transfer"))
    world.fate("expired", "second")
    waits(world, "second", plan("transfer"))
    # Both planned, neither with a request: the first to be prepared keeps the other out.
    world.journal.append(STEP, dict(plan(), state="planned"))
    unchanged(world, lambda: refuses(world, "operation second of .* is unfinished \\(planned\\)"))


def test_the_fence_reads_the_journal_only_and_lets_a_finished_wallet_go_on(world):
    settled(world)
    failed(world, "second", plan("transfer"))
    assert settled(world, "third", plan("withdraw"))["state"] == "settled"


def test_another_wallets_operations_do_not_fence_this_one(world):
    world.journal.append(
        "foreign", {"kind": "fund", "wallet": "-1:" + "11" * 32, "state": "broadcast"}
    )
    prepared(world)


# ---------------------------------------------------------------- the wallet's sequence


def test_each_request_stands_one_past_the_last_one_used(world):
    settled(world, "a", plan("transfer"))
    failed(world, "b", plan("transfer"))
    settled(world, "c", plan("transfer"))
    assert world.orders.expected_position(OWNER) == (0, 3, AUTHORITY)
    assert [world.view(op).current.line["nonce"] for op in "abc"] == [0, 1, 2]


def test_a_wallet_used_without_the_journal_is_noticed_before_the_owner_signs(world):
    settled(world, "a", plan("transfer"))
    # A request the journal knows nothing of ran: the nonce is one further.
    world.used()
    refuses(
        world,
        "is not handed to the owner: the request stands at epoch 0, nonce 2 .* expects epoch 0, nonce 1",
    )
    assert world.view().state == "prepared" and world.notes[-1].startswith("a:")
    world.sign()
    unchanged(world, lambda: refuses(world, "is not handed to the owner"))
    assert world.state()["sent"] == [world.request_hash("a")]


def test_a_first_request_that_is_not_the_wallets_first_is_noticed(world):
    world.wallet(nonce=4)
    refuses(world, "nonce 4 .* expects epoch 0, nonce 0")
    assert world.notes == []


def test_another_authority_at_the_expected_place_is_noticed(world):
    settled(world, "a", plan("transfer"))
    world.wallet(authority_hash="33" * 32)
    refuses(world, "is not handed to the owner")


def confirmed(prompt, expected):
    return None


def test_a_person_records_what_was_seen_and_the_sequence_goes_on_from_there(world):
    settled(world, "a", plan("transfer"))
    world.wallet(epoch=1, nonce=0, authority_hash="33" * 32)
    refuses(world, "is not handed to the owner")
    files_before = world.journal_files()
    asked = []
    entry = world.orders.seen(OWNER, "paused and resumed on 12-29", lambda *a: asked.append(a))
    assert asked[0][1] == STEP
    assert world.journal_files() == files_before
    assert {k: v for k, v in entry.items() if k != "utc"} == {
        "wallet": OWNER,
        "epoch": 1,
        "nonce": 0,
        "authority_hash": "33" * 32,
        "operation": STEP,
        "generation": 1,
        "request_hash": world.request_hash(),
        "expected_before": [0, 1, AUTHORITY],
        "after": ["a"],
        "reason": "paused and resumed on 12-29",
    }
    path = world.ceremony / "owner-seen" / f"{OWNER.replace(':', '_')}.jsonl"
    assert [json.loads(line) for line in path.read_text().splitlines()] == [entry]
    assert "wallet owner sign" not in "".join(world.notes[1:])
    waits(world)
    assert "wallet owner sign" in world.notes[-1]
    world.sign()
    assert run(world)["state"] == "settled"
    world.used()
    assert world.orders.expected_position(OWNER) == (1, 1, "33" * 32)
    settled(world, "c", plan("transfer"))


def test_a_recorded_position_also_stands_when_it_is_behind_what_the_journal_expected(world):
    settled(world, "a", plan("transfer"))
    settled(world, "b", plan("transfer"))
    world.wallet(nonce=1)
    refuses(world, "nonce 1 .* expects epoch 0, nonce 2")
    world.orders.seen(OWNER, "the journal was restored from an older copy", confirmed)
    assert world.orders.expected_position(OWNER) == (0, 1, AUTHORITY)
    waits(world)


def test_seen_records_only_a_request_that_stands_out_of_sequence(world):
    with pytest.raises(
        ops.OperationRefused, match="no prepared request that stands out of sequence"
    ):
        world.orders.seen(OWNER, "nothing happened", confirmed)
    prepared(world)
    with pytest.raises(
        ops.OperationRefused, match="no prepared request that stands out of sequence"
    ):
        world.orders.seen(OWNER, "nothing happened", confirmed)
    assert not (world.ceremony / "owner-seen").exists()


def test_seen_needs_a_reason_and_a_person(world):
    world.wallet(nonce=3)
    refuses(world, "is not handed to the owner")
    with pytest.raises(ops.OperationRefused, match="owner-seen needs a reason"):
        world.orders.seen(OWNER, "  ", confirmed)
    with pytest.raises(ops.OperationRefused, match="this step is a person's"):
        world.orders.seen(OWNER, "the rescue key paid a bill", towner.terminal_confirm)
    assert not (world.ceremony / "owner-seen").exists()
    unchanged(world, lambda: refuses(world, "is not handed to the owner"))


def test_a_finished_record_without_its_request_stops_the_sequence_check(world):
    world.journal.append("old", dict(plan("transfer"), state="planned"))
    world.journal.append("old", {"state": "failed"})
    refuses(world, "operation old .* is finished without the request it ran")
    assert world.notes == []


# ---------------------------------------------------------------- idle


def test_idle_lists_exactly_the_requests_that_may_still_run(world):
    assert world.orders.open_generations(OWNER) == []
    digest = prepared(world)
    line = world.view().current.line
    assert world.orders.open_generations(OWNER) == [
        {
            "id": STEP,
            "state": "prepared",
            "kind": "principal",
            "generation": 1,
            "request_hash": digest,
            "deadline": line["deadline"],
            "directory": f"owner-requests/{STEP}/g1",
        }
    ]
    world.sign()
    world.edit(lambda state: state.update(on_send="unknown"))
    waits(world)
    assert [row["state"] for row in world.orders.open_generations(OWNER)] == ["broadcast"]
    world.fate("expired")
    waits(world)
    # Planned again: no request of it is out, but its next run writes one.
    assert world.orders.open_generations(OWNER) == [
        {
            "id": STEP,
            "state": "planned",
            "kind": "principal",
            "generation": 2,
            "directory": f"owner-requests/{STEP}/g2",
            "request_published": False,
        }
    ]
    assert world.calls() and all(argv[2] != "sign" for argv in world.calls())
    settled_now = prepared(world)
    world.sign(number=2)
    world.edit(lambda state: state.update(on_send="confirmed"))
    assert run(world)["request_hash"] == settled_now
    assert world.orders.open_generations(OWNER) == []


def test_a_request_written_by_a_stopped_run_keeps_the_wallet_from_being_idle(
    world, monkeypatch, capsys
):
    register(world)
    step, p = "op-1", plan("transfer")
    crash_at(monkeypatch, step, "request")
    with pytest.raises(Crash):
        run(world, step, p)
    monkeypatch.setattr(ops, "crash_point", lambda i, p: None)
    # The tool wrote the request; the journal still says planned.
    assert world.view(step).state == "planned"
    assert (world.generation(step) / "request" / "request.json").is_file()
    files_before = world.journal_files()
    assert command(world, "owner-idle", "--owner-wallet", SEAT) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out)["open"] == [
        {
            "id": step,
            "state": "planned",
            "kind": "owner-fund",
            "generation": 1,
            "directory": f"owner-requests/{step}/g1",
            "request_published": True,
        }
    ]
    assert "is not idle: 1 unfinished operation(s) (op-1)" in captured.err
    assert "Run each one's own command again" in captured.err
    assert world.journal_files() == files_before
    # The two other commands of a person do not take it for anything else either.
    with pytest.raises(ops.OperationRefused, match="no prepared request that stands out of"):
        world.orders.seen(OWNER, "x", confirmed)
    with pytest.raises(ops.OperationRefused, match="is not in the journal yet; run the operation"):
        close(world, NOT_EXECUTED, step)
    assert world.journal_files() == files_before and world.actions() == ["prepare"]
    waits(world, step, p)
    assert world.view(step).state == "prepared"
    assert command(world, "owner-idle", "--owner-wallet", SEAT) == 1


def test_a_plan_without_any_request_keeps_the_wallet_from_being_idle_too(world, monkeypatch):
    crash_at(monkeypatch, STEP, "planned")
    with pytest.raises(Crash):
        run(world)
    rows = world.orders.open_generations(OWNER)
    assert [(row["id"], row["state"], row["request_published"]) for row in rows] == [
        (STEP, "planned", False)
    ]
    world.orders.abandon(STEP, "not wanted any more", "the operator", confirmed)
    assert world.orders.open_generations(OWNER) == []


def test_a_sending_run_without_a_result_says_that_delivery_is_unknown(world):
    open_with_signed(world)
    # The tool sent the message and stopped before it printed anything.
    world.edit(lambda state: state.update(on_send="confirmed", silent_send=True))
    said = refuses(world, "gave no result")
    assert world.state()["sent"] == [world.request_hash()]
    assert "whether the message was sent is unknown" in said
    assert "looked at again by running this command again" in said
    assert "nothing was sent" not in said
    assert world.view().state == "broadcast"
    assert [row["state"] for row in world.orders.open_generations(OWNER)] == ["broadcast"]
    assert run(world)["state"] == "settled"
    assert world.state()["sent"] == [world.request_hash()]


def test_a_look_without_a_result_says_that_nothing_was_sent(world):
    open_with_signed(world)
    world.edit(lambda s: s.update(submit={"stdout": "", "returncode": 1}))
    said = refuses(world, "gave no result")
    assert "nothing was sent or recorded by this run" in said and "unknown" not in said


# ---------------------------------------------------------------- the authority changed


def undecidable(world, step=STEP, p=None, signed=True):
    prepared(world, step, p)
    if signed:
        world.sign(step)
    world.fate("unknown", step, authority_changed=True)
    world.wallet(epoch=1, nonce=0, authority_hash="33" * 32)


EXECUTED = {
    "verdict": "executed",
    "tx": "ab" * 32,
    "lt": 4_100_000_000_003,
    "source": "the archive node of the team, read on 12-29",
    "decided_by": "the owner",
    "reason": "the wallet was paused after the deposit ran",
}
NOT_EXECUTED = {
    "verdict": "not-executed",
    "checked_from": "c1" * 32,
    "checked_to": "c2" * 32,
    "checked_count": 7,
    "source": "the archive node of the team, read on 12-29",
    "decided_by": "the owner",
    "reason": "paused in an emergency before the deposit was sent",
}


def close(world, verdict, op_id=STEP, confirm=confirmed, **kw):
    return world.orders.close(op_id, world.tool(), dict(verdict), confirm, **kw)


def test_the_owner_closes_an_undecidable_request_as_executed(world):
    undecidable(world)
    asked = []
    record = close(world, EXECUTED, confirm=lambda *a: asked.append(a), observe=lambda: {"pool": 1})
    assert asked[0][1] == STEP and "as executed, decided by the owner" in asked[0][0]
    assert record["state"] == "settled" and record["by"] == "owner-close"
    manual = dict(record["manual"])
    assert manual.pop("decided_utc")
    assert manual == EXECUTED
    assert record["result"]["result"] == "unknown" and record["result"]["authority_changed"] is True
    assert record["observed"] == {"pool": 1}
    assert "credited_nanotos" not in record["result"]
    assert run(world)["state"] == "settled"
    assert world.state()["sent"] == [] and world.actions() == ["prepare", "look"]
    # It used its place in the old epoch; the next request needs a person's record.
    assert world.orders.expected_position(OWNER) == (0, 1, AUTHORITY)


def test_closed_as_not_executed_the_name_is_never_prepared_again(world):
    undecidable(world)
    record = close(world, NOT_EXECUTED)
    assert record["state"] == "closed-manual"
    manual = dict(record["manual"])
    manual.pop("decided_utc")
    assert manual == NOT_EXECUTED
    unchanged(
        world, lambda: refuses(world, "closed by a person as not executed; this name is never")
    )
    assert world.actions() == ["prepare", "look"]
    assert world.orders.open_generations(OWNER) == []
    successor = world.orders.retry(STEP, "the owner still wants the deposit")
    assert successor["id"] == f"{STEP}.attempt-2"
    assert set(successor) - {"utc"} == set(plan()) | {"id", "state", "predecessor", "reason"}
    # The new name starts in the new epoch, which a person records first.
    refuses(world, "is not handed to the owner")
    world.orders.seen(OWNER, "the emergency pause of 12-29", confirmed)
    waits(world)
    argv = world.calls()[-1]
    assert world.view(f"{STEP}.attempt-2").current.number == 1
    assert [a[a.index("--operation") + 1] for a in world.calls() if a[2] == "prepare"] == [
        STEP,
        f"{STEP}.attempt-2",
    ]
    assert argv[2] == "submit"


def test_closing_is_refused_for_everything_but_an_undecidable_open_request(world):
    prepared(world)
    world.sign()
    world.fate("unknown")
    # An ordinary unknown.
    with pytest.raises(
        ops.OperationRefused, match="answers 'unknown' with authority_changed False"
    ):
        close(world, NOT_EXECUTED)
    world.fate("open")
    with pytest.raises(ops.OperationRefused, match="answers 'open' with authority_changed False"):
        close(world, NOT_EXECUTED)
    world.fate("unknown", authority_changed=None)
    with pytest.raises(ops.OperationRefused, match="with authority_changed None"):
        close(world, EXECUTED)
    assert world.view().state == "prepared"
    # A finished one.
    world.fate("confirmed", authority_changed=False)
    run(world)
    with pytest.raises(ops.OperationRefused, match="is settled: it has no open request"):
        close(world, EXECUTED)
    # One that never had a request, and one that does not exist.
    with pytest.raises(ops.OperationRefused, match="no operation nothing"):
        close(world, EXECUTED, "nothing")
    assert world.state()["sent"] == []


def test_closing_is_refused_for_a_planned_operation(world):
    prepared(world)
    world.fate("expired")
    waits(world)
    with pytest.raises(ops.OperationRefused, match="is planned: it has no open request"):
        close(world, NOT_EXECUTED)


def test_closing_is_refused_for_a_record_of_a_key_held_here(world):
    world.journal.append(
        "fund-a", {"kind": "fund", "wallet": "-1:" + "11" * 32, "state": "planned"}
    )
    world.journal.append("fund-a", {"state": "broadcast"})
    files_before = world.journal_files()
    with pytest.raises(ops.OperationRefused, match="is not an offline owner's order"):
        close(world, NOT_EXECUTED, "fund-a")
    assert world.journal_files() == files_before and world.calls() == []


def test_closing_needs_a_person_at_a_terminal(world):
    undecidable(world)
    files_before = world.journal_files()
    with pytest.raises(
        ops.OperationRefused, match="this step is a person's: it asks at a terminal"
    ):
        close(world, NOT_EXECUTED, confirm=towner.terminal_confirm)
    assert world.journal_files() == files_before


def test_a_person_who_types_something_else_closes_nothing(world, monkeypatch):
    undecidable(world)

    class Terminal:
        def __init__(self, answer=""):
            self.answer = answer

        def isatty(self):
            return True

        def readline(self):
            return self.answer

        def write(self, text):
            return len(text)

        def flush(self):
            pass

    monkeypatch.setattr(towner.sys, "stderr", Terminal())
    monkeypatch.setattr(towner.sys, "stdin", Terminal("yes\n"))
    files_before = world.journal_files()
    with pytest.raises(ops.OperationRefused, match="not confirmed; nothing was recorded"):
        close(world, NOT_EXECUTED, confirm=towner.terminal_confirm)
    assert world.journal_files() == files_before
    monkeypatch.setattr(towner.sys, "stdin", Terminal(f"{STEP}\n"))
    assert close(world, NOT_EXECUTED, confirm=towner.terminal_confirm)["state"] == "closed-manual"


@pytest.mark.parametrize(
    "change, message",
    [
        ({"verdict": "abandoned"}, "records either --executed"),
        ({"tx": "c1" * 32}, "records either --executed"),
        ({"checked_count": None}, "checked count is a positive number"),
        ({"checked_count": 0}, "checked count is a positive number"),
        ({"checked_from": "C1" * 32}, "checked from is a transaction hash"),
        ({"checked_to": "c2"}, "checked to is a transaction hash"),
        ({"source": " "}, "owner-close needs source"),
        ({"decided_by": ""}, "owner-close needs decided by"),
        ({"reason": ""}, "owner-close needs reason"),
    ],
)
def test_a_judgement_without_its_evidence_is_not_recorded(world, change, message):
    undecidable(world)
    files_before = world.journal_files()
    with pytest.raises(ops.OperationRefused, match=message):
        close(world, dict(NOT_EXECUTED, **change))
    assert world.journal_files() == files_before and world.actions() == ["prepare"]


@pytest.mark.parametrize(
    "change, message",
    [({"lt": 0}, "lt is a positive number"), ({"tx": "zz" * 32}, "tx is a transaction hash")],
)
def test_an_executed_judgement_names_its_transaction(world, change, message):
    undecidable(world)
    with pytest.raises(ops.OperationRefused, match=message):
        close(world, dict(EXECUTED, **change))
    assert world.view().state == "prepared"


def test_closing_looks_without_the_signed_order_when_there_is_none(world):
    undecidable(world, signed=False)
    assert close(world, NOT_EXECUTED)["state"] == "closed-manual"
    assert world.calls()[-1][7] == "--request" and world.actions() == ["prepare", "look"]


def test_a_close_stopped_before_its_line_closes_nothing(world, monkeypatch):
    undecidable(world)
    crash_at(monkeypatch, STEP, "settle")
    with pytest.raises(Crash):
        close(world, NOT_EXECUTED)
    assert world.view().state == "prepared"
    monkeypatch.setattr(ops, "crash_point", lambda i, p: None)
    assert close(world, NOT_EXECUTED)["state"] == "closed-manual"
    assert [line["state"] for line in world.journal.lines(STEP)].count("closed-manual") == 1


# ---------------------------------------------------------------- the journal's other paths


def test_the_coordinators_signing_run_refuses_a_state_it_does_not_know(world, tmp_path):
    # A record of a wallet no seat names, in a state only an offline owner's has.
    wallet = "-1:" + "11" * 32
    params = {"kind": "fund", "wallet": wallet, "destination": "-1:" + "22" * 32}
    world.journal.append("fund-a", dict(params, state="planned"))
    world.journal.append("fund-a", {"state": "prepared"})
    operations = ops.Operations(
        world.ceremony, [ops.Node("http://a", None), ops.Node("http://b", None)], 2
    )

    def sign(seqno):
        raise AssertionError("signed")

    with pytest.raises(
        ops.OperationRefused, match="is prepared, which is not a state of a message"
    ):
        operations.run("fund-a", params, sign, lambda decoded: None)


def test_reconcile_lists_the_tools_newest_answer_and_reads_no_chain(world, monkeypatch):
    open_with_signed(world)
    world.edit(lambda state: state.update(on_send="unknown"))
    waits(world)
    operations = ops.Operations(
        world.ceremony, [ops.Node("http://a", None), ops.Node("http://b", None)], 2
    )

    def never(*args, **kwargs):
        raise AssertionError("the chain was read for an offline owner")

    monkeypatch.setattr(operations, "settle", never)
    monkeypatch.setattr(operations, "history", never)
    report = operations.reconcile([OWNER])
    assert report["operations"] == [
        {
            "id": STEP,
            "kind": "principal",
            "wallet": OWNER,
            "state": "broadcast",
            "external_hash": None,
            "predecessor": None,
            "signer": "tosctl",
            "generation": 1,
            "request_hash": world.request_hash(),
            "result": "unknown",
        }
    ]
    assert report["offline_owners"] == [{"wallet": OWNER, "seat": None}]


def test_a_record_that_is_not_written_as_this_module_writes_it_is_left_to_a_person(world):
    world.journal.append(STEP, dict(plan(), state="planned"))
    world.journal.append(STEP, {"state": "broadcast"})
    unchanged(world, lambda: refuses(world, "is not a journal record of an offline owner's order"))
    assert world.calls() == []
    with pytest.raises(ops.OperationRefused, match="is not a journal record of an offline owner"):
        world.orders.retry(STEP, "again")


# ---------------------------------------------------------------- the tool's own files and lines


WALK_HASHES = {
    "deploy": "54af503a72bbdba32f25a2a5a1099f6fb5bff3415614633d936808a73c0929b7",
    "deposit": "1bd99af7938bf1abc574c23a3dae6066330ca973cb69378dca4e6464a6b6410d",
    "change": "445bc098e4444d57d369ca2c05e6344f1d0a10375b21dec3e4b9ebcc5c2dbcd3",
    "withdraw": "ca123c596d805c5d13cd6bb94bb61e173fb8740a7019a367882094899a2e6fa7",
    "transfer": "39843a96b62ae6f1a0bc1b31c851698608ee9399b70f647cb375f5ddeb2bad9b",
    "expire": "48f6123b50cd8460a12851acf688699a9ae2e3a248bda898d980e422eca81f0e",
}
WALK_PLANS = {
    "deploy": plan("deploy-pool", 100 * NANO),
    "deposit": plan("deposit", 50 * NANO),
    "withdraw": plan("withdraw", 20 * NANO),
    "change": plan(
        "change-operator",
        order_args={
            "pool": SEAT,
            "new_operator": "-1:9a71108d354e999da60b632b9ecc8dc8e5e9429526e72b2d020af9b7731c17f1",
        },
    ),
    "transfer": plan(
        "transfer",
        NANO,
        destination="0:d532dc29889867d8104fc9bc771cc52c18a77a5f4c52c79c6fc99fe501015855",
        order_args={
            "to": "0:d532dc29889867d8104fc9bc771cc52c18a77a5f4c52c79c6fc99fe501015855",
            "amount_nanotos": NANO,
        },
    ),
    "expire": plan("deposit", NANO),
}


def test_the_samples_are_the_recorded_ones():
    source = json.loads((DATA / "SOURCE.json").read_text())
    found = {
        str(p.relative_to(DATA)): lib.sha256_file(p)
        for p in sorted(DATA.rglob("*"))
        if p.is_file() and p.name != "SOURCE.json"
    }
    assert found == source["sha256"]


@pytest.mark.parametrize("name", sorted(WALK_HASHES))
def test_a_request_file_of_the_tool_is_read_and_hashed_as_the_tool_does(name):
    text = (DATA / "requests" / f"{name}.json").read_text()
    operation = json.loads(text)["operation"]
    request, digest = towner.read_request(text, operation)
    # The hash the tool printed for this request when it wrote the file.
    assert digest == WALK_HASHES[name]
    assert towner.plan_mismatch(request, towner.check_plan(WALK_PLANS[name])) is None
    with pytest.raises(ops.OperationRefused, match="is of the operation"):
        towner.read_request(text, "another-name")


def test_a_request_file_with_one_field_more_or_less_is_refused():
    request = json.loads((DATA / "requests" / "deposit.json").read_text())
    operation = request["operation"]
    for change in (
        lambda r: r.update(extra=1),
        lambda r: r.pop("checkpoint"),
        lambda r: r.update(schema="tos-owner-request-v2"),
        lambda r: r["terms"].update(authority_hash=r["terms"]["authority_hash"].upper()),
        lambda r: r["terms"].update(nonce=-1),
        lambda r: r["terms"].update(epoch="0"),
        lambda r: r["terms"].update(rescue=0),
        lambda r: r["terms"].pop("deadline"),
        lambda r: r.update(request_boc="not base64"),
        lambda r: r.update(request_boc="AAAA"),
    ):
        changed = json.loads(json.dumps(request))
        change(changed)
        with pytest.raises(ops.OperationRefused):
            towner.read_request(json.dumps(changed), operation)
    with pytest.raises(ops.OperationRefused, match="not JSON"):
        towner.read_request("{", operation)


def done(line: dict | str, returncode=None):
    text = line if isinstance(line, str) else json.dumps(line)
    result = json.loads(text)["result"]
    code = (0 if result == "confirmed" else 1) if returncode is None else returncode
    return towner.subprocess.CompletedProcess([], code, text + "\n", "")


def read(line: dict | str, order: str, **kw):
    parsed = json.loads(line) if isinstance(line, str) else line
    amount = int(parsed.get("requested_nanotos", NANO))
    p = plan(order, amount)
    generation = towner.Generation(1, parsed["request_hash"], {})
    signed = parsed["message_hash"] is not None
    return towner.read_result(
        done(line), parsed["operation"], generation, p, signed=signed, send=kw.get("send", False)
    )


PRINTED = {
    "confirmed-deploy-pool": ("deploy-pool", "confirmed"),
    "confirmed-deposit": ("deposit", "confirmed"),
    "confirmed-transfer": ("transfer", "confirmed"),
    "confirmed-withdraw": ("withdraw", "confirmed"),
    "confirmed-withdraw-partial": ("withdraw", "confirmed"),
    "confirmed-withdraw-all": ("withdraw", "confirmed"),
    "confirmed-change-operator": ("change-operator", "confirmed"),
    "expired": ("transfer", "expired"),
    "failed": ("deposit", "failed"),
    "open": ("transfer", "open"),
    "unknown": ("transfer", "unknown"),
    "unknown-authority-changed": ("deposit", "authority-changed"),
}


@pytest.mark.parametrize("name", sorted(PRINTED))
def test_a_result_line_the_tool_printed_is_read_as_what_it_says(name):
    order, outcome = PRINTED[name]
    text = (DATA / "results" / f"{name}.json").read_text().strip()
    result = read(text, order)
    assert result.outcome == outcome and result.raw == text


@pytest.mark.parametrize("name", ["confirmed-pause", "confirmed-lock", "confirmed-migrate"])
def test_a_printed_line_of_an_order_that_is_never_planned_here_settles_nothing(name):
    line = json.loads((DATA / "results" / f"{name}.json").read_text())
    generation = towner.Generation(1, line["request_hash"], {})
    with pytest.raises(ops.OperationRefused, match="is of the order"):
        towner.read_result(
            done(line), line["operation"], generation, plan(), signed=True, send=True
        )


def test_an_all_withdrawal_repeats_the_ordered_amount_and_the_plan_keeps_the_intent():
    line = json.loads((DATA / "results" / "confirmed-withdraw-all.json").read_text())
    assert line["requested_nanotos"] == str(10**18)
    p = plan("withdraw", 10**18, intent="all")
    generation = towner.Generation(1, line["request_hash"], {})
    read_line = towner.read_result(
        done(line), line["operation"], generation, p, signed=True, send=True
    )
    assert read_line.outcome == "confirmed" and towner.check_plan(p)["intent"] == "all"


def test_a_transcript_of_the_current_tool_is_read_as_this_side_reads_the_tool():
    """One prepare and one sending submit of the tool at the revision the real-tool
    job builds (data/owner-orders/SOURCE.json), through the readers the commands
    use: the request file and its hash, the result line with its settlement
    fields, and the exit status a settled order needs."""
    script = json.loads((DATA / "transcript-return.json").read_text())
    op_id, made, sent = script["operation"], script["prepare"], script["submit"]
    request, request_hash = towner.read_request(made["request_json"], op_id)
    assert made["exit_status"] == 0 and request_hash == made["request_hash"]
    assert request["order"] == {"deposit": script["plan"]["order_args"]}
    generation = towner.Generation(1, request_hash, {"request_json": made["request_json"]})

    def read(returncode=sent["exit_status"], stdout=sent["stdout"], plan=script["plan"]):
        answer = towner.subprocess.CompletedProcess([], returncode, stdout, "")
        return towner.read_result(answer, op_id, generation, plan, signed=True, send=True)

    result = read()
    line = json.loads(sent["stdout"])
    assert result.outcome == "confirmed" and result.raw == sent["stdout"].strip()
    assert result.line == line and line["request_hash"] == request_hash
    assert line["requested_nanotos"] == line["credited_nanotos"] == str(script["plan"]["value"])
    # The fields of a confirmed deposit, in the order of the earlier samples.
    earlier = json.loads((DATA / "results" / "confirmed-deposit.json").read_text())
    assert list(line) == list(earlier)
    # The same line with another exit status, or for another amount, settles nothing.
    with pytest.raises(ops.OperationRefused, match="with exit status 1"):
        read(returncode=1)
    other = dict(script["plan"], order_args=dict(script["plan"]["order_args"], amount_nanotos=1))
    assert read(plan=other).outcome == "unrecognised"


def test_a_look_the_tool_refuses_to_conclude_from_changes_nothing_and_shows_why(world):
    open_with_signed(world)
    text = (DATA / "results" / "refused-state-behind-the-ledger.stderr").read_text()
    answer = {"stdout": "", "stderr": f"command failed: {text}\n", "returncode": 1}
    world.edit(lambda state: state.update(submit=answer))
    said = []
    unchanged(world, lambda: said.append(refuses(world, "gave no result")))
    assert "the proven state is older than one this ledger has seen" in said[0]
    assert world.view().state == "prepared" and world.actions() == ["prepare", "look"]
    assert run(world)["state"] == "settled"


def test_a_result_line_from_before_the_request_was_reported_is_not_taken():
    for line in json.loads((DATA / "results-walk.json").read_text()):
        generation = towner.Generation(1, "ab" * 32, {})
        with pytest.raises(ops.OperationRefused, match="is of the request None"):
            towner.read_result(
                done(line), line["operation"], generation, plan(), signed=True, send=True
            )


def test_the_stand_in_prints_the_fields_the_tool_prints(world):
    """Field for field, for every result the samples hold; and the two refusals
    the wrapper relies on, word for word."""
    samples = {
        name: json.loads((DATA / "results" / f"{name}.json").read_text()) for name in PRINTED
    }
    made = {}
    prepared(world, "t-1", plan("transfer"))
    world.sign("t-1")

    def look() -> dict:
        with world.journal.lock():
            return json.loads(world.orders.observation(world.view("t-1"), world.tool())[0].raw)

    made["open"] = look()
    for fate in ("unknown", "failed", "expired"):
        world.fate(fate, "t-1")
        made[fate] = look()
    world.fate("confirmed", "t-1")
    made["confirmed-transfer"] = look()
    for name, line in made.items():
        assert list(line) == list(samples[name]), name
        assert [type(v) for v in line.values()] == [type(v) for v in samples[name].values()], name
    # Without the signed order the tool names no message.
    world.fate("expired", "t-1")
    (world.generation("t-1") / "signed.json").unlink()
    assert look()["message_hash"] is None
    assert samples["unknown-authority-changed"]["message_hash"] is None
    source = FAKE.read_text()
    for name, phrases in {
        "refused-another-request": ("holds the request", "not the expected", "nothing was sent"),
        "refused-edited-request": (
            "the request file is not the request its terms produce; nothing was recorded",
        ),
        "refused-request-without-no-broadcast": ("--request only observes; add --no-broadcast",),
    }.items():
        printed = (DATA / "results" / f"{name}.stderr").read_text()
        for phrase in phrases:
            assert phrase in printed and phrase in source, (name, phrase)


# ---------------------------------------------------------------- the three commands


def register(world):
    """The seat's record in pools.json, as `pool --quantum-owner` writes it."""
    (world.ceremony / "pools.json").write_text(
        json.dumps(
            {
                SEAT: {
                    "pool": POOL,
                    "owner": OWNER,
                    "operator": OPERATOR,
                    "owner_kind": "quantum-offline",
                    "owner_wallet": SEAT,
                }
            }
        )
    )


def command(world, *argv) -> int:
    return elections.main([argv[0], "--ceremony", str(world.ceremony), *argv[1:]])


def test_owner_idle_exits_by_what_is_open_and_writes_nothing(world, capsys):
    register(world)
    before = sorted(p.name for p in world.ceremony.iterdir())
    assert command(world, "owner-idle", "--owner-wallet", SEAT) == 0
    assert json.loads(capsys.readouterr().out) == {"seat": SEAT, "owner": OWNER, "open": []}
    assert sorted(p.name for p in world.ceremony.iterdir()) == before
    digest = prepared(world)
    files_before, calls = world.journal_files(), world.calls()
    assert command(world, "owner-idle", "--owner-wallet", SEAT) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out)["open"][0]["request_hash"] == digest
    assert "is not idle: 1 unfinished operation(s)" in captured.err
    assert "Do not change the wallet's authority before" in captured.err
    assert world.journal_files() == files_before and world.calls() == calls
    world.sign()
    run(world)
    capsys.readouterr()
    assert command(world, "owner-idle", "--owner-wallet", SEAT) == 0


def test_owner_idle_is_for_a_registered_offline_owner(world, capsys):
    register(world)
    assert command(world, "owner-idle", "--owner-wallet", "other") == 1
    assert "records no seat with the offline owner wallet other" in capsys.readouterr().err
    assert command(world, "owner-idle", "--owner-wallet", "../main") == 1
    assert "not an owner wallet name" in capsys.readouterr().err


def test_owner_seen_from_the_command_line_needs_a_terminal(world, capsys):
    register(world)
    world.wallet(nonce=2)
    refuses(world, "is not handed to the owner")
    args = ("owner-seen", "--owner-wallet", SEAT, "--reason", "the rescue key paid a bill")
    assert command(world, *args) == 1
    assert "this step is a person's" in capsys.readouterr().err
    assert not (world.ceremony / "owner-seen").exists()
    parsed = elections.argparse.Namespace(
        ceremony=str(world.ceremony), owner_wallet=SEAT, reason="the rescue key paid a bill"
    )
    entry = elections.owner_seen(parsed, confirm=confirmed)
    assert (entry["epoch"], entry["nonce"]) == (0, 2)
    waits(world)


CLOSE_ARGS = (
    "--id",
    STEP,
    "--not-executed",
    "--checked-from",
    "c1" * 32,
    "--checked-to",
    "c2" * 32,
    "--checked-count",
    "7",
    "--source",
    NOT_EXECUTED["source"],
    "--decided-by",
    "the owner",
    "--reason",
    NOT_EXECUTED["reason"],
)


def close_namespace(world, **changes):
    fields = dict(
        ceremony=str(world.ceremony),
        owner_tosctl=str(world.executable),
        owner_tosctl_config=None,
        id=STEP,
        executed=False,
        not_executed=True,
        tx=None,
        lt=None,
        checked_from="c1" * 32,
        checked_to="c2" * 32,
        checked_count=7,
        source=NOT_EXECUTED["source"],
        decided_by="the owner",
        reason=NOT_EXECUTED["reason"],
    )
    fields.update(changes)
    return elections.argparse.Namespace(**fields)


def test_owner_close_from_the_command_line_needs_a_terminal(world, capsys):
    register(world)
    undecidable(world)
    files_before = world.journal_files()
    assert command(world, "owner-close", "--owner-tosctl", str(world.executable), *CLOSE_ARGS) == 1
    assert "this step is a person's" in capsys.readouterr().err
    assert world.journal_files() == files_before
    record = elections.owner_close(close_namespace(world), confirm=confirmed)
    assert record["state"] == "closed-manual"
    assert {k: v for k, v in record["manual"].items() if k != "decided_utc"} == NOT_EXECUTED


def test_owner_close_takes_one_judgement_with_its_own_evidence(world):
    register(world)
    undecidable(world)
    for changes in (
        dict(tx="ab" * 32),
        dict(checked_count=None),
        dict(executed=True, not_executed=False),
        dict(executed=True, not_executed=False, tx="ab" * 32, lt=5),
    ):
        with pytest.raises(
            lib.TestnetError, match="owner-close takes --executed with --tx and --lt"
        ):
            elections.owner_close(close_namespace(world, **changes), confirm=confirmed)
    assert world.view().state == "prepared" and world.actions() == ["prepare"]
    executed = close_namespace(
        world,
        executed=True,
        not_executed=False,
        tx="ab" * 32,
        lt=5,
        checked_from=None,
        checked_to=None,
        checked_count=None,
    )
    assert elections.owner_close(executed, confirm=confirmed)["state"] == "settled"


def test_owner_close_is_for_the_seats_registered_offline_owner(world):
    register(world)
    undecidable(world)
    with pytest.raises(lib.TestnetError, match="no operation w-9"):
        elections.owner_close(close_namespace(world, id="w-9"), confirm=confirmed)
    with pytest.raises(lib.TestnetError, match="needs the owner's tool: --owner-tosctl"):
        elections.owner_close(close_namespace(world, owner_tosctl=None), confirm=confirmed)
    world.journal.append(
        "fund-a", {"kind": "fund", "wallet": "-1:" + "11" * 32, "state": "planned"}
    )
    with pytest.raises(lib.TestnetError, match="is not an offline owner's order"):
        elections.owner_close(close_namespace(world, id="fund-a"), confirm=confirmed)
    # The record's wallet is no longer the seat's registered owner.
    pools = json.loads((world.ceremony / "pools.json").read_text())
    pools[SEAT]["owner"] = RECIPIENT
    (world.ceremony / "pools.json").write_text(json.dumps(pools))
    with pytest.raises(lib.TestnetError):
        elections.owner_close(close_namespace(world), confirm=confirmed)
    assert world.view().state == "prepared"


def test_only_these_operations_are_available_through_the_library():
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
        }
    )
    assert sorted(elections.OFFLINE_ORDER_READINGS) == [
        "change-operator",
        "deploy-pool",
        "deposit",
        "transfer",
        "withdraw",
    ]


# ---------------------------------------------------------------- the two forms of a transfer

TRANSFERS = TESTS / "data" / "owner-transfers"
MASTER = "-1:" + "3c" * 32


def identity_file(seed=7, **fields) -> dict:
    file = stand_in.recipient_identity(seed, 2, NAMESPACE)
    file.update(fields)
    return file


def by_identity(file=None, amount=5 * NANO, **changes) -> dict:
    """The plan of a transfer to a wallet named by its public identity file."""
    file = file if file is not None else identity_file()
    text = file if isinstance(file, str) else json.dumps(file, indent=1)
    address = file["address"] if isinstance(file, dict) else RECIPIENT
    made = plan(
        "transfer",
        destination=address,
        order_args={"to_identity": text, "amount_nanotos": amount},
    )
    made.update(changes)
    return made


def to_master(amount=2 * NANO) -> dict:
    return plan("transfer", destination=MASTER, order_args={"to": MASTER, "amount_nanotos": amount})


def test_the_transfer_samples_are_the_recorded_ones():
    source = json.loads((TRANSFERS / "SOURCE.json").read_text())
    found = {
        str(p.relative_to(TRANSFERS)): lib.sha256_file(p)
        for p in sorted(TRANSFERS.rglob("*"))
        if p.is_file() and p.name != "SOURCE.json"
    }
    assert found == source["sha256"]


def transfer_sample(name: str) -> dict:
    return json.loads((TRANSFERS / "results" / name).read_text())


def test_a_masterchain_account_is_a_transfers_typed_recipient(world):
    step, p = "pay-master", to_master()
    waits(world, step, p)
    assert world.calls()[0][-5:] == ["transfer", "--to", MASTER, "--amount-nanotos", str(2 * NANO)]
    assert world.request(step)["order"] == {
        "transfer": {"recipient": MASTER, "amount_nanotos": 2 * NANO}
    }
    assert not (world.generation(step) / towner.RECIPIENT_FILE).exists()
    world.sign(step)
    record = run(world, step, p)
    assert record["state"] == "settled" and "settlement" not in record["result"]
    # The amounts the tool itself reports for such a transfer are the ones required.
    line = transfer_sample("confirmed-transfer-masterchain.json")
    assert towner.amounts_mismatch(line, towner.check_plan(to_master())) is None
    assert towner.amounts_mismatch(dict(line, settlement="credit-only"), to_master())


def test_a_transfer_by_identity_gives_the_tool_a_copy_of_the_identity_file(world):
    step, p = "pay-new", by_identity()
    text = p["order_args"]["to_identity"]
    waits(world, step, p)
    directory = world.generation(step)
    copy = directory / towner.RECIPIENT_FILE
    assert world.calls() == [
        [
            "wallet",
            "owner",
            "prepare",
            *files(world),
            "--operation",
            step,
            "--output",
            str(directory / "request"),
            "transfer",
            "--to-identity",
            str(copy),
            "--amount-nanotos",
            str(5 * NANO),
        ]
    ]
    assert copy.read_text() == text and stat.S_IMODE(copy.stat().st_mode) == 0o600
    request = world.request(step)
    file = json.loads(text)
    assert request["recipient_reported"] == "not_active"
    assert request["order"] == {
        "transfer_to_identity": {
            "recipient": {
                "version": 3,
                "global_id": 2,
                "namespace": NAMESPACE,
                "wallet_id": 7,
                "primary_key": file["primary_key"],
                "rescue_key": file["rescue_key"],
            },
            "amount_nanotos": 5 * NANO,
        }
    }
    # What the owner compares on the signing screen, and with what.
    daily = towner.hashlib.sha256(bytes.fromhex(file["primary_key"])).hexdigest()
    note = world.notes[-1]
    assert screen(note) == [
        f"           operation  {step}",
        "               order  transfer to a wallet named by its birth identity (workchain 0)",
        f"           recipient  {file['address']}",
        f"recipient birth daily key (SHA-256)  {daily}",
        f"recipient birth rescue key  {file['rescue_key']}",
        f"        wallet sends  5.000000000 TOS (5000000000 nanotos) to {file['address']}, "
        "mode 3, not bounceable",
        *tail(world, step),
    ]
    # The recipient's lines are printed in that one place only.
    assert note.count(daily) == 1 and note.count(file["rescue_key"]) == 1
    for shown in (
        "The three lines of the recipient above are the exception",
        "a reference obtained independently of this machine",
        "not with this printout or the copied file",
        "`--recipient-identity FILE`",
        "not bounceable and does not come back",
        f"gave the tool {copy} and reports the recipient as not active yet",
    ):
        assert shown in note, shown
    # A later run hands the same request over with the same words.
    waits(world, step, p)
    assert len(world.notes) == 2 and world.notes[-1] == note
    world.sign(step)
    record = run(world, step, p)
    assert record["state"] == "settled"
    assert record["result"]["settlement"] == "credit-only"
    assert world.state()["sent"] == [record["request_hash"]]


def test_a_typed_transfer_is_handed_over_without_the_words_for_an_identity(world):
    waits(world, "op-1", plan("transfer"))
    note = world.notes[-1]
    assert f"           recipient  {RECIPIENT}" in screen(note)
    assert note.count("recipient") == 1
    for words in ("identity file", "--recipient-identity", "does not come back"):
        assert words not in note, words


@pytest.mark.parametrize(
    "schema, version, size", [("v1", 1, 1312), ("v2", 2, 2592), ("v3", 3, 1952)]
)
def test_an_identity_file_gives_its_wallet_version_and_birth_identity(schema, version, size):
    file = stand_in.recipient_identity(5, 2, NAMESPACE, f"tos-quantum-self-pay-identity-{schema}")
    file.update(pools=[], current={"x": 1}, candidate=None)
    address, birth = towner.read_recipient_identity(json.dumps(file))
    assert address == file["address"] and birth["version"] == version
    assert len(birth["primary_key"]) == 2 * size
    assert list(birth) == [
        "version",
        "global_id",
        "namespace",
        "wallet_id",
        "primary_key",
        "rescue_key",
    ]


def bad_identities() -> dict:
    file = identity_file()
    without = dict(file)
    del without["primary_key"]
    text = json.dumps(file)
    return {
        "not text": (file, "is text of at most 1 MiB"),
        "too large": (json.dumps(dict(file, name="x" * (1 << 20))), "is text of at most 1 MiB"),
        "not JSON": ("{", "is not JSON with each key once"),
        "a key twice": (text[:-1] + ', "wallet_id": 7}', "is not JSON with each key once"),
        "a list": ("[]", "is not a JSON object"),
        "an unknown field": (json.dumps(dict(file, key="00")), "unknown fields \\['key'\\]"),
        "a missing field": (json.dumps(without), "missing \\['primary_key'\\]"),
        "another format": (
            json.dumps(dict(file, schema="tos-owner-config-v1")),
            "not a\\s+wallet's",
        ),
        "a format that is no text": (json.dumps(dict(file, schema=["x"])), "not a\\s+wallet's"),
        "the masterchain": (json.dumps(dict(file, address=POOL)), "is in workchain 0"),
        "an upper-case address": (
            json.dumps(dict(file, address=file["address"].upper())),
            "is in workchain 0",
        ),
        "a global id out of range": (json.dumps(dict(file, global_id=2**31)), "global_id is not"),
        "a wallet id below zero": (json.dumps(dict(file, wallet_id=-1)), "wallet_id is not"),
        "a wallet id that is true": (json.dumps(dict(file, wallet_id=True)), "wallet_id is not"),
        "a short namespace": (json.dumps(dict(file, namespace="81" * 31)), "namespace is not 32"),
        "an upper-case rescue key": (
            json.dumps(dict(file, rescue_key="AB" * 32)),
            "rescue_key is not 32 bytes",
        ),
        "a key of another version": (
            json.dumps(dict(file, primary_key="ab" * 2592)),
            "primary_key is not 1952 bytes",
        ),
        "a key with a line end": (
            json.dumps(dict(file, rescue_key="ab" * 32 + "\n")),
            "rescue_key is not 32 bytes",
        ),
    }


BAD_IDENTITIES = (
    "not text",
    "too large",
    "not JSON",
    "a key twice",
    "a list",
    "an unknown field",
    "a missing field",
    "another format",
    "a format that is no text",
    "the masterchain",
    "an upper-case address",
    "a global id out of range",
    "a wallet id below zero",
    "a wallet id that is true",
    "a short namespace",
    "an upper-case rescue key",
    "a key of another version",
    "a key with a line end",
)


@pytest.mark.parametrize("what", BAD_IDENTITIES)
def test_a_plan_with_a_file_that_is_no_wallets_identity_is_refused(world, what):
    cases = bad_identities()
    assert sorted(cases) == sorted(BAD_IDENTITIES)
    text, message = cases[what]
    p = by_identity()
    p["order_args"]["to_identity"] = text
    unchanged(world, lambda: refuses(world, message, "op-1", p))
    assert world.calls() == [] and not (world.ceremony / "owner-requests").exists()


@pytest.mark.parametrize(
    "p, message",
    [
        (by_identity(destination=RECIPIENT), "pays the wallet its identity file names"),
        (by_identity(identity_file(address=OWNER)), "own wallet"),
        (
            dict(
                by_identity(),
                order_args={"to_identity": "{}", "to": RECIPIENT, "amount_nanotos": 1},
            ),
            "takes exactly \\['to', 'amount_nanotos'\\]",
        ),
        (dict(by_identity(), order_args={"amount_nanotos": 1}), "takes exactly"),
        (by_identity(amount=0), "amount"),
        (by_identity(amount=True), "amount"),
        (by_identity(amount="5"), "amount"),
    ],
)
def test_a_plan_by_identity_names_one_wallet_that_is_not_the_owners(world, p, message):
    unchanged(world, lambda: refuses(world, message, "op-1", p))
    assert world.calls() == []


def test_a_transfer_by_identity_never_reaches_the_tool_without_its_file():
    with pytest.raises(ops.OperationRefused, match="names the recipient's identity file"):
        towner.order_arguments(by_identity())
    assert "--to" not in towner.order_arguments(by_identity(), Path("/x/recipient-identity.json"))


@pytest.mark.parametrize("found", ["other content", "a link", "a directory"])
def test_a_file_found_where_the_copy_goes_is_never_given_to_the_tool(world, found):
    step, p = "pay-new", by_identity()
    directory = world.generation(step)
    directory.mkdir(parents=True, mode=0o700)
    (world.ceremony / "owner-requests").chmod(0o700)
    directory.parent.chmod(0o700)
    copy = directory / towner.RECIPIENT_FILE
    other = json.dumps(identity_file(8))
    if found == "other content":
        copy.write_text(other)
    elif found == "a link":
        target = world.ceremony / "elsewhere.json"
        target.write_text(p["order_args"]["to_identity"])
        copy.symlink_to(target)
    else:
        copy.mkdir()
    refuses(world, "is not the recipient's identity file of this plan", step, p)
    assert world.calls() == [] and world.view(step).state == "planned"


def test_the_copy_of_a_run_that_stopped_is_used_again(world, monkeypatch):
    step, p = "pay-new", by_identity()
    crash_at(monkeypatch, step, "prepare")
    with pytest.raises(Crash):
        run(world, step, p)
    copy = world.generation(step) / towner.RECIPIENT_FILE
    assert copy.read_text() == p["order_args"]["to_identity"] and world.calls() == []
    monkeypatch.setattr(ops, "crash_point", lambda i, p: None)
    waits(world, step, p)
    assert world.actions() == ["prepare"]


@pytest.mark.parametrize(
    "change, message",
    [
        ({"reported": "frozen"}, "reports the recipient as 'frozen'"),
        ({"reported": 1}, "reports the recipient as 1"),
    ],
)
def test_a_request_by_identity_with_another_report_is_not_handed_over(world, change, message):
    step, p = "pay-new", by_identity()
    world.edit(lambda s: s.update(prepare=change))
    refuses(world, message, step, p)
    assert not world.notes


def test_a_request_reads_its_report_only_for_a_transfer_by_identity():
    typed = json.loads((DATA / "requests" / "transfer.json").read_text())
    operation = typed["operation"]
    with pytest.raises(ops.OperationRefused, match="does not have exactly the fields"):
        towner.read_request(json.dumps(dict(typed, recipient_reported="active")), operation)
    birth = towner.read_recipient_identity(json.dumps(identity_file()))[1]
    order = {"transfer_to_identity": {"recipient": birth, "amount_nanotos": 5}}
    named = dict(typed, order=order)
    with pytest.raises(ops.OperationRefused, match="does not have exactly the fields"):
        towner.read_request(json.dumps(named), operation)
    for value in ("active", "not_active"):
        towner.read_request(json.dumps(dict(named, recipient_reported=value)), operation)
    with pytest.raises(ops.OperationRefused, match="reports the recipient as"):
        towner.read_request(json.dumps(dict(named, recipient_reported="uninit")), operation)


def test_a_request_for_another_recipient_than_the_plans_is_not_handed_over(world):
    step, p = "pay-new", by_identity()
    birth = towner.read_recipient_identity(json.dumps(identity_file(8)))[1]
    swapped = {"transfer_to_identity": {"recipient": birth, "amount_nanotos": 5 * NANO}}
    world.edit(lambda s: s.update(prepare={"order": swapped}))
    refuses(world, ".", step, p)
    assert not world.notes
    for form in (
        {"transfer": {"recipient": identity_file()["address"], "amount_nanotos": 5 * NANO}},
        {"transfer_to_identity": {"recipient": identity_file()["address"], "amount_nanotos": 1}},
    ):
        request = {"order": form}
        assert towner.plan_mismatch(request, towner.check_plan(by_identity())) is not None


CREDIT_SAMPLES = (
    "credit-only-confirmed-active.json",
    "credit-only-confirmed-no-account.json",
    "credit-only-confirmed-storage-debt.json",
    "credit-only-confirmed-uninitialized.json",
)


@pytest.mark.parametrize("name", CREDIT_SAMPLES)
def test_a_credit_the_tool_confirmed_is_the_settlement_of_a_transfer_by_identity(name):
    line = transfer_sample(name)
    p = towner.check_plan(by_identity(amount=int(line["requested_nanotos"])))
    assert towner.amounts_mismatch(line, p) is None
    # The same line does not settle a transfer to a typed address.
    typed = plan("transfer", amount=int(line["requested_nanotos"]))
    assert "does not have" in towner.amounts_mismatch(line, towner.check_plan(typed))
    for key in (
        "settlement",
        "sent_nanotos",
        "storage_charged_nanotos",
        "recipient_executed",
        "recipient_status",
        "credited_nanotos",
        "requested_nanotos",
    ):
        assert towner.amounts_mismatch({k: v for k, v in line.items() if k != key}, p), key


@pytest.mark.parametrize(
    "line, message",
    [
        ({"settlement": "bounce"}, "confirmed with the settlement 'bounce'"),
        ({"sent_nanotos": "4999999999"}, "sent 4999999999 nanotos, not the planned"),
        ({"sent_nanotos": 5 * NANO}, "confirmed without the amount sent_nanotos"),
        ({"storage_charged_nanotos": "1.5"}, "confirmed without the amount storage_charged"),
        ({"recipient_executed": 0}, "without saying whether the recipient ran"),
        ({"recipient_status": "frozen"}, "confirmed with the recipient 'frozen'"),
        ({"recipient_status": "nonexist"}, "confirmed with the recipient 'nonexist'"),
        ({"recipient_executed": True}, "ran its code and is 'uninit'"),
        ({"credited_nanotos": "0"}, "a credit of 0 nanotos of the 5000000000 sent"),
        ({"credited_nanotos": "5000000001"}, "a credit of 5000000001 nanotos"),
    ],
)
def test_a_credit_that_is_not_the_planned_payment_is_not_success(world, line, message):
    step, p = "pay-new", by_identity()
    prepared(world, step, p)
    world.sign(step)
    world.fate("confirmed", step, line=line)
    unchanged(world, lambda: refuses(world, message, step, p))
    assert world.view(step).state == "prepared" and world.state()["sent"] == []


def failed_payment(world, credited=None, status="frozen"):
    step, p = "pay-new", by_identity()
    prepared(world, step, p)
    world.sign(step)
    address = p["destination"]
    world.edit(lambda s: s.update(on_send="failed", accounts={address: status}))
    if credited is not None:
        world.fate("open", step, credited=credited)
    return step, p


def test_a_failed_payment_with_a_credit_is_recorded_and_never_retried(world):
    sample = transfer_sample("credit-only-failed-frozen.json")
    assert (sample["result"], sample["credited_nanotos"], sample["recipient_status"]) == (
        "failed",
        "4000000000",
        "frozen",
    )
    step, p = failed_payment(world, credited=5 * NANO)
    text = refuses(world, "failed", step, p)
    for said in (
        "the recipient was credited 5000000000 nanotos (recipient 'frozen')",
        f"A person looks at the recipient's account {p['destination']} before anything else",
        "nothing is paid again by itself",
        "`retry` is not available for it",
    ):
        assert said in text, said
    assert "may start another attempt" not in text
    record = world.journal.record(step)
    assert record["state"] == "failed"
    assert {k: record["result"][k] for k in ("credited_nanotos", "recipient_status")} == {
        "credited_nanotos": "5000000000",
        "recipient_status": "frozen",
    }
    again = refuses(world, "failed", step, p)
    assert "`retry` is not available for it" in again and "may start another" not in again
    unchanged(
        world,
        lambda: _refused(lambda: world.orders.retry(step, "pay it again"), "it is not retried"),
    )
    assert world.journal.attempts(step) == [(1, step)]
    assert len(world.state()["sent"]) == 1 and world.actions().count("prepare") == 1


def _refused(call, message):
    with pytest.raises(ops.OperationRefused, match=message):
        call()


def test_a_failed_payment_without_a_credit_sends_a_person_to_look_first(world):
    sample = transfer_sample("credit-only-failed-not-sent.json")
    assert sample["result"] == "failed" and "credited_nanotos" not in sample
    step, p = failed_payment(world)
    text = refuses(world, "failed", step, p)
    assert f"A person looks at the recipient's account {p['destination']}" in text
    assert "only after that look may a person `retry`" in text
    assert "`retry` is not available" not in text
    # Nothing was credited: a person who has looked may start another attempt.
    world.used()
    successor = world.orders.retry(step, "the wallet had no funds; nothing arrived")
    assert successor["id"] == f"{step}.attempt-2"


def test_a_failed_pool_order_keeps_its_way_to_another_attempt(world):
    open_with_signed(world)
    world.edit(lambda s: s.update(on_send="failed"))
    text = refuses(world, "failed")
    assert "a person may start another attempt, under a new name, with `retry`" in text
    assert "looks at the recipient" not in text


@pytest.mark.parametrize(
    "name",
    [
        "credit-only-unknown-account-deleted.json",
        "credit-only-unknown-all-taken-by-debt.json",
        "credit-only-unknown-balance-grew-without-receipt.json",
        "credit-only-unknown-receipt-missing.json",
    ],
)
def test_an_unknown_payment_by_identity_stays_open_and_is_not_sent_again(world, name):
    sample = transfer_sample(name)
    assert sample["result"] == "unknown" and "credited_nanotos" not in sample
    step, p = "pay-new", by_identity()
    prepared(world, step, p)
    world.sign(step)
    world.edit(lambda s: s.update(on_send="unknown"))
    world.fate("open", step, line={"detail": sample["detail"]})
    text = waits(world, step, p)
    assert sample["detail"] in text
    assert f"a person looks at the recipient's account {p['destination']}" in text
    assert "Nothing is paid again by itself" in text
    for _ in range(3):
        waits(world, step, p)
    assert world.view(step).state == "broadcast"
    assert world.actions().count("send") == 1 and world.actions().count("prepare") == 1
    _refused(lambda: world.orders.retry(step, "again"), ".")


def test_an_unknown_pool_order_is_told_nothing_about_a_recipient(world):
    open_with_signed(world)
    world.edit(lambda s: s.update(on_send="unknown"))
    assert "recipient" not in waits(world)


@pytest.mark.parametrize(
    "state, text",
    [
        ({"debts": 500_000_000}, "refused-payment-below-storage-debt.stderr"),
        ({"accounts": "frozen"}, "refused-recipient-frozen.stderr"),
    ],
)
def test_the_tools_refusal_of_a_recipient_is_passed_on_unchanged(world, state, text):
    amount = 250_000_000 if "debts" in state else 5 * NANO
    step, p = "pay-new", by_identity(amount=amount)
    address = p["destination"]
    world.edit(lambda s: s.update({k: {address: v} for k, v in state.items()}))
    said = refuses(world, ".", step, p)
    assert (TRANSFERS / "results" / text).read_text().strip() in said
    assert world.view(step).state == "planned" and world.actions() == ["prepare"]


def test_a_typed_recipient_that_is_not_active_is_not_asked_for_in_another_form(world):
    world.edit(lambda s: s.update(accounts={RECIPIENT: "uninit"}))
    said = refuses(world, ".", "op-1", plan("transfer"))
    words = (TRANSFERS / "results" / "refused-typed-recipient-not-active.stderr").read_text()
    assert words.strip() in said
    assert [argv[-4:-2] for argv in world.calls()] == [["--to", RECIPIENT]]


@pytest.mark.parametrize("p", [by_identity(), to_master()], ids=["identity", "masterchain"])
@pytest.mark.parametrize("point", towner.CRASH_POINTS)
def test_a_transfer_of_either_form_stopped_at_any_point_is_finished_by_running_again(
    world, monkeypatch, point, p
):
    step = "op-1"
    hit = []
    crash_at(monkeypatch, step, point, hit)
    with pytest.raises(Crash):
        drive(world, step, p, expire_first=point in ("close", "closed"))
    assert (step, point) in hit
    before = world.journal.lines(step)
    monkeypatch.setattr(ops, "crash_point", lambda i, p: None)
    record = drive(world, step, p, expire_first=False)
    lines = world.journal.lines(step)
    assert lines[: len(before)] == before and record["state"] == "settled"
    assert [line["state"] for line in lines].count("settled") == 1
    state = world.state()
    assert state["sent"] == [record["request_hash"]]
    fates = [entry["fate"] for entry in state["requests"].values()]
    assert sorted(fates) == ["confirmed"] + ["expired"] * (len(fates) - 1)
    if "to_identity" in p["order_args"]:
        # Every generation the tool was asked for holds the same copy.
        copies = sorted(
            (world.ceremony / "owner-requests" / step).glob("g*/recipient-identity.json")
        )
        assert copies and {c.read_text() for c in copies} == {p["order_args"]["to_identity"]}


def refused_by_the_tool(world):
    """A transfer by identity that was planned and that the tool would not prepare:
    the copy of the identity file is all its first generation holds."""
    step, p = "pay-new", by_identity()
    address = p["destination"]
    world.edit(lambda s: s.update(accounts={address: "frozen"}))
    refuses(world, "frozen", step, p)
    copy = world.generation(step) / towner.RECIPIENT_FILE
    assert [entry.name for entry in world.generation(step).iterdir()] == [copy.name]
    return step, copy


def test_a_planned_transfer_by_identity_the_tool_refused_can_be_given_up(world):
    step, copy = refused_by_the_tool(world)
    record = world.orders.abandon(step, "the recipient is frozen", "the owner", lambda q, a: None)
    assert record["state"] == towner.CLOSED_MANUAL and world.actions() == ["prepare"]


@pytest.mark.parametrize("found", ["a changed copy", "another file", "a linked copy"])
def test_anything_else_in_the_generation_keeps_it_from_being_given_up(world, found):
    step, copy = refused_by_the_tool(world)
    if found == "a changed copy":
        copy.write_text(json.dumps(identity_file(8)))
    elif found == "another file":
        (copy.parent / "request").mkdir()
    else:
        kept = world.ceremony / "kept.json"
        copy.rename(kept)
        copy.symlink_to(kept)
    with pytest.raises(ops.OperationRefused, match="holds something"):
        world.orders.abandon(step, "the recipient is frozen", "the owner", lambda q, a: None)
    assert world.view(step).state == "planned"
