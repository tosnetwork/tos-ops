"""Transfers of a pool owner that signs on an offline machine (owner-fund with its
three kinds of recipient), the fee wallet that pays the operator's fee money for
such a seat (top-up), and the same two commands for a seat whose owner key is
held here, which must not change."""

import hashlib
import json
import stat
import sys
from pathlib import Path

import fake_owner_tosctl as stand_in
import fakechain
import pytest
import tos_lib as lib
import tos_owner as towner
from offline_owner import NAMESPACE, ORDER_FEE, OWNER, SEAT, Seat
from test_elections import (  # noqa: F401 (the fixtures)
    boarding,
    elections,
    onboard,
    pinned_tos,
)

NANO = 10**9
ops = elections.ops


# ---------------------------------------------------------------- a seat whose key is held here


def namespace(b, **fields):
    return elections.argparse.Namespace(**dict(vars(b["args"]), **fields))


def ordinary_trace(b, capsys, monkeypatch) -> dict:
    """A top-up and two transfers of a seat whose owner key is held here, each as a
    dry run, a run and a second run: what the signer was given, every journal line
    without its wall-clock stamp, every message sent and what was printed."""
    onboard(b)
    capsys.readouterr()
    signed = []
    sign = elections.sign_wallet_v3

    def recording(args, global_id, key, address_file, to, subwallet, seqno, amount, **kwargs):
        signed.append(
            [Path(key).name, address_file.hex(), to, subwallet, seqno, amount, sorted(kwargs)]
            + [str(kwargs[k]) for k in sorted(kwargs)]
        )
        return sign(args, global_id, key, address_file, to, subwallet, seqno, amount, **kwargs)

    monkeypatch.setattr(elections, "sign_wallet_v3", recording)
    returned = []
    top_up = dict(id="top-up-1", amount="1")
    transfer = dict(id="transfer-1", to="0:" + "a1" * 32, amount="1.5", purpose="a test")
    back = dict(id="transfer-2", to=elections.BOOTSTRAP_WALLET, amount="2", purpose="next seats")
    for command, fields in (
        (elections.top_up, top_up),
        (elections.owner_fund, transfer),
        (elections.owner_fund, back),
    ):
        for new, dry_run in ((True, True), (True, False), (False, False)):
            returned.append(command(namespace(b, new=new, dry_run=dry_run, **fields), b["ops"], 2))
    journal = b["ops"].journal
    lines = {
        op_id: [
            {k: v for k, v in json.loads(line).items() if k != "utc"}
            for line in journal.path(op_id).read_text().splitlines()
        ]
        for op_id in ("top-up-1", "transfer-1", "transfer-2")
    }
    printed = capsys.readouterr()
    return {
        "signed": signed,
        "journal": lines,
        "sent": b["chain"].sent,
        "returned": returned,
        "stdout": printed.out,
        "stderr": printed.err,
    }


def digest(trace: dict) -> str:
    return hashlib.sha256(json.dumps(trace, sort_keys=True).encode()).hexdigest()


# Taken on the tree before a transfer or a top-up of a seat with an offline owner
# had a path of its own.
ORDINARY_TRACE = "595eebbd81ae365e8aa9c90b9ae4f8463c8731dc14976336f1afd93246589f7f"


def test_an_ordinary_top_up_and_transfer_sign_record_and_print_what_they_always_did(
    boarding,  # noqa: F811
    capsys,
    monkeypatch,
):
    trace = ordinary_trace(boarding, capsys, monkeypatch)
    assert len(trace["signed"]) == 3 and len(trace["sent"]) == 9
    assert [len(lines) for lines in trace["journal"].values()] == [4, 4, 4]
    assert digest(trace) == ORDINARY_TRACE


# ---------------------------------------------------------------- a seat with an offline owner

TESTS = Path(__file__).resolve().parent
DATA = TESTS / "data" / "owner-transfers"
CAP_TOS = 50
ACTIVE = "0:" + "a1" * 32
MASTER = "-1:" + "a2" * 32
FIFT = """#!{python}
# A stand-in for new-wallet-v3.fif: a key (kept when it is there), the address it
# derives for the fake chain and the wallet's self-deploy message.
import hashlib, json, sys
from pathlib import Path
sys.path[:0] = [{tests!r}, {scripts!r}]
import fakechain
import tos_ops as ops
with open({log!r}, "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
workchain, subwallet, name = int(sys.argv[-3]), int(sys.argv[-2]), sys.argv[-1]
key = Path(name + ".pk")
if not key.exists():
    salt = Path({salt!r})
    key.write_bytes(hashlib.sha256(b"a new key" + (salt.read_bytes() if salt.exists() else b"")).digest())
public = hashlib.sha256(key.read_bytes()).hexdigest()
address = fakechain.wallet_address(public, subwallet)
Path(name + ".addr").write_bytes(
    bytes.fromhex(address.split(":")[1]) + workchain.to_bytes(4, "big", signed=True)
)
Path(name + "-query.boc").write_bytes(
    fakechain.build_external(
        address,
        2,
        0,
        ops.ACTIVATION_VALID_UNTIL,
        init=fakechain.wallet_state_init(public, subwallet),
        subwallet=subwallet,
    )
)
"""


class Crash(BaseException):
    pass


class Payer(Seat):
    """The seat with an offline owner whose wallet holds money, a chain on which a
    confirmed transfer credits its recipient, a key generator for the fee wallet
    and a profile that caps what the fee wallet may hold."""

    def __init__(self, base, root: Path, monkeypatch):
        held_here = elections.sign_wallet_v3
        super().__init__(base, root, monkeypatch)
        self.signed = []

        def sign(args, global_id, key, address_file, to, subwallet, seqno, amount, **kwargs):
            # The bootstrap key and the fee wallet's key sign here, never an owner's.
            assert Path(key).name in ("main-wallet.pk", "fee-wallet.pk"), f"signed with {key}"
            self.signed.append([Path(key).name, to, subwallet, amount, kwargs.get("bounce")])
            return held_here(
                args, global_id, key, address_file, to, subwallet, seqno, amount, **kwargs
            )

        monkeypatch.setattr(elections, "sign_wallet_v3", sign)
        self.fift_log = root / "fift-calls.jsonl"
        fift = root / "fift"
        fift.write_text(
            FIFT.format(
                python=sys.executable,
                tests=str(TESTS),
                scripts=str(TESTS.parent / "scripts"),
                log=str(self.fift_log),
                salt=str(root / "fift-next-key"),
            )
        )
        fift.chmod(fift.stat().st_mode | stat.S_IXUSR)
        self.args.fift = str(fift)
        self.profile = root / "profile.json"
        self.cap(CAP_TOS)
        self.args.profile = self.profile
        # As operations_for gives it: the profile the command line names.
        self.ops.profile_path = self.profile
        self.chain.account(OWNER).update(state="active", balance=1_000 * NANO)
        self.chain.wallet(ACTIVE, 0)
        self.chain.wallet(MASTER, 0)
        self.deploy_pool(self.operator)

    def cap(self, tos) -> None:
        profile = json.loads(lib.PROFILE_PATH.read_text())
        if tos is None:
            profile["elections"].pop("fee_wallet_max_tos", None)
        else:
            profile["elections"]["fee_wallet_max_tos"] = tos
        self.profile.write_text(json.dumps(profile))

    def deploy_pool(self, validator) -> None:
        """The seat's pool on chain, with `validator` in its validator role."""
        init = elections.pool_state_init(
            elections.single_nominator_code(self.tos), OWNER, validator
        )
        self.chain.account(self.pool).update(state="active", code=init.refs[0], data=init.refs[1])

    def apply(self) -> None:
        """What the messages sent since the last look did on the chain: a request the
        wallet ran moves its sequence on, and what the tool reports as credited is
        credited to the transfer's recipient."""
        state = self.state()
        for digest in state["sent"][self.applied :]:
            request = state["requests"][digest]
            if request["fate"] not in ("confirmed", "failed"):
                continue
            (key, body), wallet = next(iter(request["order"].items())), self.chain.account(OWNER)
            wallet["balance"] -= ORDER_FEE
            state["wallet"]["nonce"] += 1
            credited = request.get("credited")
            if credited is None and request["fate"] == "confirmed":
                credited = body["amount_nanotos"]
            if credited is None:
                continue
            wallet["balance"] -= body["amount_nanotos"]
            to = body["recipient"]
            if key == "transfer_to_identity":
                to = stand_in.recipient_address(to)
            self.chain.account(to)["balance"] += credited
        self.applied = len(state["sent"])
        self.state_path.write_text(json.dumps(state))

    # -- the commands

    def namespace(self, **fields):
        return elections.argparse.Namespace(**dict(vars(self.args), **fields))

    def fund_args(self, **fields):
        given = dict(
            id="transfer-1",
            new=True,
            to=None,
            to_wallet=None,
            to_fee_wallet=False,
            amount="5",
            purpose="a test",
            dry_run=False,
        )
        given.update(fields)
        return self.namespace(**given)

    def fund(self, **fields) -> dict:
        """owner-fund once, as typed."""
        return elections.owner_fund(self.fund_args(**fields), self.ops, 2)

    def pay(self, **fields) -> dict:
        """owner-fund run again and again, the owner signing, until it has settled."""
        first = [fields.pop("new", True)]

        def command():
            return self.fund(new=first.pop() if first else False, **fields)

        return self.finish(command)

    def top_up(self, **fields) -> dict:
        given = dict(id="top-up-1", new=True, amount="1", dry_run=False)
        given.update(fields)
        return elections.top_up(self.namespace(**given), self.ops, 2)

    def fee_wallet(self, **fields) -> dict:
        given = dict(activate=False, amount=None)
        given.update(fields)
        return elections.fee_wallet(self.namespace(**given), self.ops, 2)

    def active_fee_wallet(self, tos="10") -> str:
        return self.fee_wallet(activate=True, amount=tos)["fee_wallet"]

    # -- what is looked at

    def balance(self, address) -> int:
        return self.chain.account(address)["balance"]

    def recipient(self, seed=7, **fields) -> tuple[Path, dict]:
        """The public identity file of another wallet, placed outside the ceremony."""
        file = stand_in.recipient_identity(seed, 2, NAMESPACE)
        file.update(fields)
        path = self.ceremony.parent / f"recipient-{seed}.json"
        path.write_text(json.dumps(file, indent=1))
        return path, file

    def prepares(self) -> list[list[str]]:
        """The order part of every `prepare` command line the tool was given."""
        found = []
        for argv in self.calls():
            if argv[2] == "prepare":
                at = argv.index("transfer")
                found.append(argv[at:])
        return found

    def lines(self, op_id) -> list[dict]:
        return [{k: v for k, v in line.items() if k != "utc"} for line in self.journal.lines(op_id)]

    def nothing_happened(self) -> bool:
        return self.calls() == [] and not self.journal_files() and self.signed == []


@pytest.fixture
def payer(boarding, tmp_path, monkeypatch):  # noqa: F811
    # Nothing of this machine's vault may reach the tool.
    monkeypatch.setenv("VAULT_URL", "file:///nowhere?master_key=never")
    return Payer(boarding, tmp_path, monkeypatch)


def refused(payer, message, call) -> str:
    with pytest.raises(lib.OpsError, match=message or None) as caught:
        call()
    assert not isinstance(caught.value, towner.OwnerWaiting), caught.value
    return str(caught.value)


# ---------------------------------------------------------------- the three kinds of recipient


def test_a_typed_address_of_an_active_account_is_paid_by_one_order(payer, capsys):
    result = payer.pay(to=ACTIVE, amount="5.5")
    # The tool was given the address as it was typed, and one message went out.
    assert payer.prepares() == [["transfer", "--to", ACTIVE, "--amount-nanotos", "5500000000"]]
    assert payer.actions() == ["prepare transfer-1", "look", "look", "send"]
    assert payer.sent() == ["transfer-1"] and payer.signed == []
    assert payer.balance(ACTIVE) == 5_500_000_000
    planned, prepared, broadcast, settled = payer.lines("transfer-1")
    assert {k: planned[k] for k in ("kind", "wallet", "destination", "intent", "value")} == {
        "kind": "owner-fund",
        "wallet": OWNER,
        "destination": ACTIVE,
        "intent": "a test",
        "value": 5_500_000_000,
    }
    assert planned["order_args"] == {"to": ACTIVE, "amount_nanotos": 5_500_000_000}
    assert [prepared["state"], broadcast["state"], settled["state"]] == [
        "prepared",
        "broadcast",
        "settled",
    ]
    assert settled["result"]["credited_nanotos"] == "5500000000"
    assert "settlement" not in settled["result"]
    # What was read of the chain for the record; it decides nothing.
    assert settled["observed"] == {
        "destination": ACTIVE,
        "destination_state": "active",
        "destination_nanotos": 5_500_000_000,
        "owner_nanotos": 1_000 * NANO - 5_500_000_000 - ORDER_FEE,
    }
    assert result["credited_nanotos"] == "5500000000" and result["destination"] == ACTIVE
    # Again: the settled record is returned and the tool is not asked.
    calls = len(payer.calls())
    assert payer.fund(to=ACTIVE, amount="5.5", new=False)["request_hash"] == result["request_hash"]
    assert len(payer.calls()) == calls and payer.sent() == ["transfer-1"]


def test_a_masterchain_account_is_paid_by_its_typed_address(payer):
    payer.pay(to=MASTER)
    assert payer.prepares() == [["transfer", "--to", MASTER, "--amount-nanotos", "5000000000"]]
    assert payer.balance(MASTER) == 5 * NANO and payer.sent() == ["transfer-1"]
    assert payer.view("transfer-1").state == "settled"


def test_the_bootstrap_wallet_is_paid_while_it_still_funds(payer, monkeypatch):
    before = payer.balance(elections.BOOTSTRAP_WALLET)
    payer.pay(to=elections.BOOTSTRAP_WALLET)
    assert payer.balance(elections.BOOTSTRAP_WALLET) == before + 5 * NANO
    monkeypatch.setattr(payer.ops, "bootstrap_retired", lambda wallet: "sweep-1")
    calls = len(payer.calls())
    refused(
        payer,
        "funds nothing any more",
        lambda: payer.fund(id="transfer-2", to=elections.BOOTSTRAP_WALLET),
    )
    assert len(payer.calls()) == calls and payer.journal.record("transfer-2") is None


def test_a_wallet_that_is_not_active_yet_is_paid_by_its_identity_file(payer, capsys):
    path, file = payer.recipient()
    text = path.read_text()
    with pytest.raises(towner.OwnerWaiting):
        payer.fund(to_wallet=str(path))
    directory = payer.generation("transfer-1")
    copy = directory / "recipient-identity.json"
    # The tool was given the copy in the request's own generation, never an address.
    assert payer.prepares() == [
        ["transfer", "--to-identity", str(copy), "--amount-nanotos", "5000000000"]
    ]
    assert copy.read_text() == text and stat.S_IMODE(copy.stat().st_mode) == 0o600
    request = json.loads((directory / "request" / "request.json").read_text())
    assert request["recipient_reported"] == "not_active"
    assert request["order"]["transfer_to_identity"]["recipient"]["version"] == 3
    printed = capsys.readouterr().out
    daily = hashlib.sha256(bytes.fromhex(file["primary_key"])).hexdigest()
    for shown in (
        "               order  transfer to a wallet named by its birth identity (workchain 0)\n",
        f"           recipient  {file['address']}\n",
        f"recipient birth daily key (SHA-256)  {daily}\n",
        f"recipient birth rescue key  {file['rescue_key']}\n",
        f"        wallet sends  5.000000000 TOS (5000000000 nanotos) to {file['address']}, "
        "mode 3, not bounceable\n",
        "a reference obtained independently of this machine",
        "--recipient-identity FILE",
        "not bounceable",
        f"{copy} and reports the recipient as not active yet",
    ):
        assert shown in printed, shown
    # The source may change afterwards: the request and its copy do not.
    path.write_text("{}")
    payer.sign("transfer-1")
    path.write_text(text)
    result = payer.fund(to_wallet=str(path), new=False)
    assert copy.read_text() == text
    assert payer.balance(file["address"]) == 5 * NANO and payer.sent() == ["transfer-1"]
    settled = payer.lines("transfer-1")[-1]
    assert settled["state"] == "settled"
    credit = {
        "requested_nanotos": "5000000000",
        "credited_nanotos": "5000000000",
        "settlement": "credit-only",
        "sent_nanotos": "5000000000",
        "storage_charged_nanotos": "0",
        "recipient_executed": False,
        "recipient_status": "uninit",
    }
    assert {k: settled["result"][k] for k in credit} == credit
    assert {k: result[k] for k in credit if k != "requested_nanotos"} == {
        k: v for k, v in credit.items() if k != "requested_nanotos"
    }
    assert result["destination"] == file["address"]


def test_an_active_wallet_named_by_its_identity_is_reported_as_active(payer, capsys):
    path, file = payer.recipient()
    payer.edit(lambda state: state.update(accounts={file["address"]: "active"}))
    result = payer.pay(to_wallet=str(path))
    assert "reports the recipient as active;" in capsys.readouterr().out
    assert (result["recipient_executed"], result["recipient_status"]) == (True, "active")


def second_seat(payer, wallet="other", seed=9) -> dict:
    """Another seat recorded with an offline owner, its public files in place."""
    file = stand_in.recipient_identity(seed, 2, NAMESPACE, "tos-quantum-self-pay-identity-v2")
    operator = "-1:" + "0b" * 32
    file["pools"] = [{"name": "node-2", "initial_operator": operator}]
    directory = payer.ceremony / "owner-wallets" / wallet
    directory.mkdir()
    (directory / "wallet-identity.json").write_text(json.dumps(file))
    (directory / "owner-online.json").write_text(
        (payer.ceremony / "owner-wallets" / SEAT / "owner-online.json").read_text()
    )
    pools = json.loads((payer.ceremony / "pools.json").read_text())
    pools["node-2"] = {
        "pool": "-1:" + "0c" * 32,
        "owner": file["address"],
        "operator": operator,
        "owner_kind": "quantum-offline",
        "owner_wallet": wallet,
    }
    (payer.ceremony / "pools.json").write_text(json.dumps(pools))
    return file


def test_a_recorded_owner_wallet_is_paid_by_its_name(payer):
    file = second_seat(payer)
    result = payer.pay(to_wallet="other")
    source = payer.ceremony / "owner-wallets" / "other" / "wallet-identity.json"
    copy = payer.generation("transfer-1") / "recipient-identity.json"
    assert copy.read_bytes() == source.read_bytes()
    assert result["destination"] == file["address"] and payer.balance(file["address"]) == 5 * NANO
    # Its typed address is not taken: an owner's wallet is paid by its identity.
    refused(
        payer,
        "is node-2's owner, not a destination; another owner's wallet is paid by its identity",
        lambda: payer.fund(id="transfer-2", to=file["address"]),
    )
    refused(
        payer,
        "records no seat with the offline owner wallet nobody",
        lambda: payer.fund(id="transfer-2", to_wallet="nobody"),
    )
    assert payer.journal.record("transfer-2") is None


def test_the_seats_own_owner_wallet_is_not_a_recipient(payer):
    refused(payer, "is node-1's own owner wallet", lambda: payer.fund(to_wallet=SEAT))
    assert payer.nothing_happened()


def test_the_file_read_for_a_named_wallet_is_the_recorded_owners(payer, monkeypatch):
    file = second_seat(payer)
    seat = elections.offline_owner_seat(payer.ceremony, "other")
    assert seat.address == file["address"]
    # The registry answers with another owner than the file that is then read.
    other = seat._replace(address="0:" + "5e" * 32)
    monkeypatch.setattr(elections, "offline_owner_seat", lambda ceremony, wallet: other)
    refused(
        payer,
        f"names {file['address']}, not node-2's recorded owner",
        lambda: payer.fund(to_wallet="other"),
    )
    assert payer.nothing_happened()


def test_the_file_of_a_recorded_owner_wallet_must_be_that_owners(payer):
    file = second_seat(payer)
    pools = json.loads((payer.ceremony / "pools.json").read_text())
    other = stand_in.recipient_identity(11, 2, NAMESPACE, "tos-quantum-self-pay-identity-v2")
    other["pools"] = file["pools"]
    (payer.ceremony / "owner-wallets" / "other" / "wallet-identity.json").write_text(
        json.dumps(other)
    )
    assert pools["node-2"]["owner"] == file["address"]
    refused(payer, "not node-2's owner", lambda: payer.fund(to_wallet="other"))
    assert payer.nothing_happened()


# ---------------------------------------------------------------- recipients that are refused


def typed_refusals(payer) -> dict:
    return {
        "the pool": (payer.pool, "is node-1's pool, not a destination"),
        "the owner itself": (OWNER, "is the owner itself"),
        "the blackhole": (ops.BLACKHOLE, "is the blackhole, not a destination"),
        "the Elector": (elections.ELECTOR, "is the Elector, not a destination"),
        "another workchain": ("1:" + "a1" * 32, "neither a workchain-0 nor a masterchain"),
        "no address": ("somewhere", ""),
    }


@pytest.mark.parametrize(
    "what",
    [
        "the pool",
        "the owner itself",
        "the blackhole",
        "the Elector",
        "another workchain",
        "no address",
    ],
)
def test_a_typed_destination_that_is_never_paid_is_refused_before_the_tool(payer, what):
    to, message = typed_refusals(payer)[what]
    refused(payer, message, lambda: payer.fund(to=to))
    assert payer.nothing_happened()


def test_another_seats_pool_and_owner_are_never_a_typed_destination(payer, boarding):  # noqa: F811
    pools = json.loads((payer.ceremony / "pools.json").read_text())
    pools["node-3"] = {"pool": MASTER, "owner": ACTIVE, "operator": "-1:" + "0d" * 32}
    (payer.ceremony / "pools.json").write_text(json.dumps(pools))
    refused(payer, "is node-3's pool, not a destination", lambda: payer.fund(to=MASTER))
    refused(payer, "is node-3's owner, not a destination", lambda: payer.fund(to=ACTIVE))
    assert payer.nothing_happened()


@pytest.mark.parametrize(
    "fields, message",
    [
        (dict(), "names one recipient"),
        (dict(to=ACTIVE, to_fee_wallet=True), "names one recipient"),
        (dict(to=ACTIVE, to_wallet="other"), "names one recipient"),
        (dict(to_wallet="other", to_fee_wallet=True), "names one recipient"),
        (dict(to=ACTIVE, amount="0"), "must be positive"),
        (dict(to=ACTIVE, amount="-1"), "positive number of TOS"),
        (dict(to=ACTIVE, amount="1.0000000001"), "positive number of TOS"),
        (dict(to=ACTIVE, amount="1e3"), "positive number of TOS"),
        (dict(to=ACTIVE, purpose="A Test"), "--purpose must be"),
        (dict(to=ACTIVE, purpose=""), "--purpose must be"),
        (dict(to=ACTIVE, id="Transfer"), "not an operation id"),
        (dict(to=ACTIVE, id="a.attempt-2"), "not an operation id"),
        (dict(to=ACTIVE, id=None), "not an operation id"),
        (dict(to=ACTIVE, new=False), "no operation transfer-1; create a transfer with --new"),
        (dict(to=ACTIVE, amount="2000"), "cannot pay"),
    ],
)
def test_a_transfer_that_is_not_well_formed_is_refused_before_the_tool(payer, fields, message):
    refused(payer, message, lambda: payer.fund(**fields))
    assert payer.nothing_happened()


def test_the_owner_keeps_a_withdrawal_and_the_second_unit_that_waits(payer, monkeypatch):
    payer.chain.account(OWNER)["balance"] = 100 * NANO
    refused(payer, "cannot pay", lambda: payer.fund(to=ACTIVE, amount="99.9"))
    monkeypatch.setattr(elections, "reserved_second_unit", lambda args, operations, name: 96 * NANO)
    refused(payer, "cannot pay 101.000000000 TOS", lambda: payer.fund(to=ACTIVE, amount="5"))
    assert payer.nothing_happened()
    payer.pay(to=ACTIVE, amount="2")
    assert payer.balance(ACTIVE) == 2 * NANO


def test_an_operation_keeps_its_transfer(payer):
    with pytest.raises(towner.OwnerWaiting):
        payer.fund(to=ACTIVE)
    others = (dict(to=MASTER), dict(to=ACTIVE, amount="6"), dict(to=ACTIVE, purpose="other"))
    # While the request waits for the owner: a command that names another transfer
    # is told what is out, and how to pay something else. It is not handed the
    # request as if that were what it asked for.
    calls = len(payer.calls())
    for other, differing in zip(others, ("destination", "value", "intent")):
        text = refused(payer, "exists with another plan", lambda: payer.fund(new=False, **other))
        assert f"'{differing}'" in text and "another operation, under a name of its own" in text
        assert f"owner-fund of {5 * NANO} nanotos to {ACTIVE} ('a test')" in text
    text = refused(payer, "exists; --new needs a new id", lambda: payer.fund(to=ACTIVE))
    assert "run this command again without --new" in text
    # The look still came first, and nothing else was asked of the tool.
    assert all(argv[2] == "submit" for argv in payer.calls()[calls:])
    with pytest.raises(towner.OwnerWaiting, match="waits for the owner's signature"):
        payer.fund(to=ACTIVE, new=False)
    payer.sign("transfer-1")
    refused(payer, "exists; --new needs a new id", lambda: payer.fund(to=ACTIVE))
    for other in others:
        refused(payer, "exists with another plan", lambda: payer.fund(new=False, **other))
    # The signed request is sent by the command it was made for, and by no other.
    assert payer.sent() == [] and len(payer.prepares()) == 1
    payer.fund(to=ACTIVE, new=False)
    assert payer.sent() == ["transfer-1"] and payer.balance(ACTIVE) == 5 * NANO
    assert payer.balance(MASTER) == 0


def identity_refusals(payer) -> dict:
    path, file = payer.recipient()

    made = []

    def changed(**fields) -> str:
        made.append(fields)
        other = payer.ceremony.parent / f"changed-{len(made)}.json"
        other.write_text(json.dumps(dict(file, **fields)))
        return str(other)

    link = payer.ceremony.parent / "link.json"
    link.symlink_to(path)
    large = payer.ceremony.parent / "large.json"
    large.write_text(json.dumps(dict(file, name="x" * (1 << 20))))
    twice = payer.ceremony.parent / "twice.json"
    twice.write_text(path.read_text().replace('{\n "schema"', '{\n "wallet_id": 7,\n "schema"'))
    missing = dict(file)
    del missing["rescue_key"]
    without = payer.ceremony.parent / "without.json"
    without.write_text(json.dumps(missing))
    return {
        "the owner itself": (changed(address=OWNER), "is the identity of the owner itself"),
        "the seat's pool": (changed(address=payer.pool), "is in workchain 0, not"),
        "another network's id": (changed(global_id=3), "is of another network"),
        "another network's namespace": (changed(namespace="82" * 32), "is of another network"),
        "an unknown field": (changed(secret_key="00"), "unknown fields \\['secret_key'\\]"),
        "a missing field": (str(without), "missing \\['rescue_key'\\]"),
        "another format": (changed(schema="tos-owner-config-v1"), "which is not a wallet's"),
        "a key of another size": (
            changed(primary_key="ab" * 1312),
            "primary_key is not 1952 bytes",
        ),
        "upper case": (changed(rescue_key="AB" * 32), "rescue_key is not 32 bytes in lowercase"),
        "a wallet id out of range": (changed(wallet_id=2**32), "wallet_id is not a number"),
        "a wallet id that is no number": (changed(wallet_id=True), "wallet_id is not a number"),
        "a linked file": (str(link), "is missing \\(a regular file"),
        "a file that is not there": (str(payer.ceremony.parent / "none.json"), "is missing"),
        "a file too large": (str(large), "is larger than"),
        "a key given twice": (str(twice), "not JSON with each key once"),
        "a relative path": ("recipient-7.json", "the absolute path"),
        "a name nobody recorded": ("recipient-7", "records no seat with the offline owner wallet"),
    }


IDENTITY_REFUSALS = (
    "the owner itself",
    "the seat's pool",
    "another network's id",
    "another network's namespace",
    "an unknown field",
    "a missing field",
    "another format",
    "a key of another size",
    "upper case",
    "a wallet id out of range",
    "a wallet id that is no number",
    "a linked file",
    "a file that is not there",
    "a file too large",
    "a key given twice",
    "a relative path",
    "a name nobody recorded",
)


@pytest.mark.parametrize("what", IDENTITY_REFUSALS)
def test_an_identity_file_that_is_not_another_wallets_is_refused_before_the_tool(payer, what):
    cases = identity_refusals(payer)
    assert sorted(cases) == sorted(IDENTITY_REFUSALS)
    to_wallet, message = cases[what]
    refused(payer, message, lambda: payer.fund(to_wallet=to_wallet))
    assert payer.nothing_happened()
    assert not (payer.ceremony / "owner-requests").exists()


def test_a_seat_whose_key_is_held_here_takes_no_other_recipient(boarding):  # noqa: F811
    onboard(boarding)
    b, before = boarding, len(boarding["chain"].sent)
    files = sorted(p.name for p in b["ops"].journal.dir.glob("*.jsonl"))
    for fields in (
        dict(to=None, to_wallet="other", to_fee_wallet=False),
        dict(to=None, to_wallet=None, to_fee_wallet=True),
        dict(to="0:" + "a1" * 32, to_wallet=None, to_fee_wallet=True),
        dict(to=None, to_wallet=None, to_fee_wallet=False),
    ):
        args = namespace(b, id="transfer-1", new=True, amount="1", purpose="a test", dry_run=False)
        args = elections.argparse.Namespace(**dict(vars(args), **fields))
        with pytest.raises(lib.OpsError, match="takes --to ADDRESS, and neither"):
            elections.owner_fund(args, b["ops"], 2)
    assert len(b["chain"].sent) == before
    assert sorted(p.name for p in b["ops"].journal.dir.glob("*.jsonl")) == files
    assert not (b["ceremony"] / "fee-wallet").exists()
    with pytest.raises(lib.OpsError, match="take no option of the owner's tool"):
        elections.owner_fund(
            namespace(
                b,
                id="transfer-1",
                new=True,
                to="0:" + "a1" * 32,
                amount="1",
                purpose="a test",
                dry_run=False,
                owner_tosctl="/usr/bin/true",
            ),
            b["ops"],
            2,
        )


def standby_seat(payer) -> None:
    """The pool is a standby's in the genesis records."""
    (payer.ceremony / "genesis-set.json").write_text("[]")
    (payer.ceremony / elections.STANDBY_SET_FILE).write_text(
        json.dumps([{"validator_id": payer.pool.split(":")[1]}])
    )


def test_a_standby_pool_neither_transfers_nor_is_topped_up_with_an_offline_owner(payer):
    payer.active_fee_wallet()
    signed, files = list(payer.signed), payer.journal_files()
    standby_seat(payer)
    refused(payer, "only a seat may have one", lambda: payer.fund(to=ACTIVE))
    refused(payer, "only a seat may have one", lambda: payer.top_up())
    assert payer.calls() == [] and payer.signed == signed and payer.journal_files() == files


# ---------------------------------------------------------------- what the tool refuses


def sample(name: str) -> str:
    return (DATA / "results" / name).read_text().strip()


def test_the_samples_are_the_recorded_ones():
    source = json.loads((DATA / "SOURCE.json").read_text())
    found = {
        str(p.relative_to(DATA)): lib.sha256_file(p)
        for p in sorted(DATA.rglob("*"))
        if p.is_file() and p.name != "SOURCE.json"
    }
    assert found == source["sha256"]


def test_a_typed_address_that_is_not_active_stays_a_typed_address(payer):
    payer.edit(lambda state: state.update(accounts={ACTIVE: "uninit"}))
    text = refused(payer, "not proven to be an active account", lambda: payer.fund(to=ACTIVE))
    # The tool's own words, unchanged, and no second question in another form.
    assert sample("refused-typed-recipient-not-active.stderr") in text
    assert payer.prepares() == [["transfer", "--to", ACTIVE, "--amount-nanotos", "5000000000"]]
    assert payer.sent() == [] and payer.view("transfer-1").state == "planned"
    text = refused(
        payer, "not proven to be an active account", lambda: payer.fund(to=ACTIVE, new=False)
    )
    assert all("--to-identity" not in argv for argv in payer.calls())
    assert not list(payer.ceremony.glob("owner-requests/*/*/recipient-identity.json"))


@pytest.mark.parametrize(
    "state, amount, name",
    [
        ({"debts": 500_000_000}, "0.25", "refused-payment-below-storage-debt.stderr"),
        ({"accounts": "frozen"}, "5", "refused-recipient-frozen.stderr"),
    ],
)
def test_what_the_tool_refuses_of_a_recipient_is_shown_in_its_own_words(payer, state, amount, name):
    path, file = payer.recipient()
    payer.edit(lambda s: s.update({k: {file["address"]: v} for k, v in state.items()}))
    text = refused(payer, "", lambda: payer.fund(to_wallet=str(path), amount=amount))
    assert sample(name) in text
    assert payer.sent() == [] and payer.view("transfer-1").state == "planned"
    assert len(payer.prepares()) == 1 and "--to-identity" in payer.prepares()[0]


def test_an_identity_file_the_tool_derives_another_address_from_is_not_paid(payer):
    path, file = payer.recipient(address="0:" + "77" * 32)
    text = refused(payer, "", lambda: payer.fund(to_wallet=str(path)))
    assert sample("refused-identity-file-address.stderr") in text
    assert payer.sent() == [] and payer.balance("0:" + "77" * 32) == 0


def test_a_request_for_another_wallet_than_the_file_names_is_not_handed_over(payer, capsys):
    path, file = payer.recipient()
    other = stand_in.recipient_identity(8, 2, NAMESPACE)
    birth = dict({"version": 3}, **{key: other[key] for key in stand_in.BIRTH})
    swapped = {"transfer_to_identity": {"recipient": birth, "amount_nanotos": 5 * NANO}}
    payer.edit(lambda state: state.update(prepare={"order": swapped}))
    refused(payer, "", lambda: payer.fund(to_wallet=str(path)))
    assert "The owner carries" not in capsys.readouterr().out
    payer.finish(lambda: payer.fund(to_wallet=str(path), new=False))
    assert payer.balance(other["address"]) == 0 and payer.balance(file["address"]) == 5 * NANO


@pytest.mark.parametrize("reported", ["frozen", None])
def test_a_request_by_identity_says_what_was_seen_of_the_recipient(payer, reported, capsys):
    path, file = payer.recipient()
    payer.edit(lambda state: state.update(prepare={"reported": reported or "gone"}))
    refused(payer, "reports the recipient as", lambda: payer.fund(to_wallet=str(path)))
    assert "The owner carries" not in capsys.readouterr().out and payer.sent() == []


# ---------------------------------------------------------------- what became of a payment


def open_payment(payer, **fields) -> dict:
    """A transfer by identity, prepared and signed, not sent yet."""
    path, file = payer.recipient()
    with pytest.raises(towner.OwnerWaiting):
        payer.fund(to_wallet=str(path), **fields)
    payer.sign("transfer-1")
    return dict(file, path=str(path))


@pytest.mark.parametrize(
    "line, message",
    [
        ({"settlement": None}, "confirmed with the settlement None"),
        ({"settlement": "bounce"}, "confirmed with the settlement 'bounce'"),
        ({"sent_nanotos": None}, "confirmed without the amount sent_nanotos"),
        ({"sent_nanotos": 5 * NANO}, "confirmed without the amount sent_nanotos"),
        ({"storage_charged_nanotos": None}, "confirmed without the amount storage_charged"),
        ({"storage_charged_nanotos": "-1"}, "confirmed without the amount storage_charged"),
        ({"recipient_executed": None}, "without saying whether the recipient ran"),
        ({"recipient_executed": "false"}, "without saying whether the recipient ran"),
        ({"recipient_status": None}, "confirmed with the recipient None"),
        ({"recipient_status": "frozen"}, "confirmed with the recipient 'frozen'"),
        ({"recipient_executed": True}, "ran its code and is 'uninit'"),
        ({"sent_nanotos": "4000000000"}, "sent 4000000000 nanotos, not the planned"),
        ({"credited_nanotos": "0"}, "a credit of 0 nanotos"),
        ({"credited_nanotos": "5000000001"}, "a credit of 5000000001 nanotos"),
        ({"requested_nanotos": "6000000000"}, "confirmed for 6000000000 nanotos"),
        ({"credited_nanotos": None}, "confirmed without the amount credited_nanotos"),
    ],
)
def test_a_payment_by_identity_settles_only_as_credited_and_as_planned(payer, line, message):
    file = open_payment(payer)
    payer.fate("transfer-1", "open", line=line)
    refused(payer, message, lambda: payer.fund(to_wallet=file["path"], new=False))
    # The message is out; the record stays open for a person and nothing is sent again.
    assert payer.view("transfer-1").state == "broadcast"
    refused(payer, message, lambda: payer.fund(to_wallet=file["path"], new=False))
    assert payer.sent() == ["transfer-1"]


def test_a_typed_transfer_is_not_settled_by_a_credit_alone(payer):
    with pytest.raises(towner.OwnerWaiting):
        payer.fund(to=ACTIVE)
    payer.sign("transfer-1")
    payer.fate("transfer-1", "open", line={"settlement": "credit-only"})
    refused(
        payer,
        "which a transfer to a typed address does not have",
        lambda: payer.fund(to=ACTIVE, new=False),
    )
    assert payer.view("transfer-1").state == "broadcast" and payer.sent() == ["transfer-1"]


@pytest.mark.parametrize("credited", ["0", "5000000001"])
def test_a_typed_transfer_settles_only_with_a_credit_of_what_was_ordered(payer, credited):
    with pytest.raises(towner.OwnerWaiting):
        payer.fund(to=ACTIVE)
    payer.sign("transfer-1")
    payer.fate("transfer-1", "open", line={"credited_nanotos": credited})
    for _ in range(2):
        refused(
            payer,
            f"was credited {credited} nanotos of the 5000000000 ordered",
            lambda: payer.fund(to=ACTIVE, new=False),
        )
    assert payer.view("transfer-1").state == "broadcast" and payer.sent() == ["transfer-1"]


def test_a_smaller_credit_settles_and_is_reported(payer, capsys):
    file = open_payment(payer)
    payer.fate("transfer-1", "open", credited=4 * NANO, storage=7)
    result = payer.fund(to_wallet=file["path"], new=False)
    assert result["credited_nanotos"] == "4000000000" and result["storage_charged_nanotos"] == "7"
    assert "was credited 4000000000 nanotos of the 5000000000 sent" in capsys.readouterr().err
    assert payer.view("transfer-1").state == "settled" and payer.sent() == ["transfer-1"]


def test_a_failed_payment_that_credited_a_frozen_account_is_never_paid_again(payer, capsys):
    file = open_payment(payer)
    payer.edit(lambda state: state.update(on_send="failed", accounts={file["address"]: "frozen"}))
    payer.fate("transfer-1", "open", credited=5 * NANO)
    text = refused(payer, "failed", lambda: payer.fund(to_wallet=file["path"], new=False))
    for said in (
        "was credited 5000000000 nanotos (recipient 'frozen') although the order failed",
        f"A person looks at the recipient's account {file['address']} before anything else",
        "`retry` is not available for it",
    ):
        assert said in text, said
    record = payer.journal.record("transfer-1")
    # The journal holds the tool's line as it came.
    assert record["state"] == "failed"
    assert record["result"]["credited_nanotos"] == "5000000000"
    assert record["result"]["recipient_status"] == "frozen"
    assert record["result"]["settlement"] == "credit-only"
    assert payer.balance(file["address"]) == 5 * NANO
    # Again, and by `retry`: the same words, no second request, no second message.
    calls = len(payer.calls())
    text = refused(payer, "A person looks", lambda: payer.fund(to_wallet=file["path"], new=False))
    assert "`retry` is not available" in text
    refused(payer, "it is not retried", lambda: payer.orders.retry("transfer-1", "again"))
    refused(payer, "exists; --new needs a new id", lambda: payer.fund(to_wallet=file["path"]))
    assert len(payer.calls()) == calls and payer.sent() == ["transfer-1"]
    assert sorted(payer.states()) == ["transfer-1"]


def test_a_failed_payment_that_sent_nothing_tells_a_person_to_look_first(payer):
    file = open_payment(payer)
    payer.edit(lambda state: state.update(on_send="failed"))
    text = refused(payer, "failed", lambda: payer.fund(to_wallet=file["path"], new=False))
    assert f"A person looks at the recipient's account {file['address']} before anything" in text
    assert "only after that look may a person `retry`" in text
    assert payer.balance(file["address"]) == 0
    calls = len(payer.calls())
    refused(payer, "A person looks", lambda: payer.fund(to_wallet=file["path"], new=False))
    assert len(payer.calls()) == calls and payer.sent() == ["transfer-1"]


UNKNOWN_SAMPLES = (
    "credit-only-unknown-account-deleted.json",
    "credit-only-unknown-all-taken-by-debt.json",
    "credit-only-unknown-balance-grew-without-receipt.json",
    "credit-only-unknown-receipt-missing.json",
)


@pytest.mark.parametrize("name", UNKNOWN_SAMPLES)
def test_an_unknown_payment_stays_open_for_a_person_and_is_never_sent_again(payer, name):
    file = open_payment(payer)
    detail = json.loads(sample(name))["detail"]
    payer.edit(lambda state: state.update(on_send="unknown"))
    payer.fate("transfer-1", "open", line={"detail": detail})
    with pytest.raises(towner.OwnerWaiting) as caught:
        payer.fund(to_wallet=file["path"], new=False)
    assert detail in str(caught.value)
    assert f"a person looks at the recipient's account {file['address']}" in str(caught.value)
    assert "Nothing is paid again by itself" in str(caught.value)
    for _ in range(3):
        with pytest.raises(towner.OwnerWaiting):
            payer.fund(to_wallet=file["path"], new=False)
    assert payer.sent() == ["transfer-1"] and payer.view("transfer-1").state == "broadcast"
    assert payer.actions().count("send") == 1 and len(payer.prepares()) == 1
    # No other transfer of this wallet starts meanwhile.
    refused(payer, "", lambda: payer.fund(id="transfer-2", to=ACTIVE))
    assert payer.journal.record("transfer-2") is None


def test_nothing_is_sent_that_the_owner_may_no_longer_pay(payer, capsys):
    file = open_payment(payer)
    payer.chain.account(OWNER)["balance"] = 4 * NANO
    text = refused(payer, "cannot pay", lambda: payer.fund(to_wallet=file["path"], new=False))
    assert "Nothing was sent" in text and payer.sent() == []
    payer.chain.account(OWNER)["balance"] = 1_000 * NANO
    payer.fund(to_wallet=file["path"], new=False)
    assert payer.sent() == ["transfer-1"]


def test_a_result_is_recorded_before_any_condition_of_the_command(payer):
    file = open_payment(payer)
    # The message goes out and the run that sent it is lost before the answer.
    payer.edit(lambda state: state.update(silent_send=True))
    with pytest.raises(lib.OpsError):
        payer.fund(to_wallet=file["path"], new=False)
    assert payer.sent() == ["transfer-1"]
    # Typed badly afterwards: the look still records what became of the request.
    refused(
        payer, "must be positive", lambda: payer.fund(to_wallet=file["path"], amount="0", new=False)
    )
    assert payer.view("transfer-1").state == "settled" and payer.sent() == ["transfer-1"]


def test_one_request_of_the_owner_wallet_is_open_at_a_time(payer):
    with pytest.raises(towner.OwnerWaiting):
        payer.fund(to=ACTIVE)
    text = refused(payer, "transfer-1", lambda: payer.fund(id="transfer-2", to=MASTER))
    assert payer.journal.record("transfer-2") is None and len(payer.prepares()) == 1
    assert text


def test_a_dry_run_asks_and_prepares_nothing(payer, capsys):
    assert payer.fund(to=ACTIVE, dry_run=True) == {"dry_run": True}
    assert "nothing prepared" in capsys.readouterr().out
    refused(payer, "cannot pay", lambda: payer.fund(to=ACTIVE, amount="2000", dry_run=True))
    assert payer.nothing_happened()
    refused(
        payer, "there is no fee wallet yet", lambda: payer.fund(to_fee_wallet=True, dry_run=True)
    )
    assert not (payer.ceremony / "fee-wallet").exists() and payer.nothing_happened()


# ---------------------------------------------------------------- a run that stops


def crash_at(monkeypatch, op_id, point, hit):
    def hook(i, p):
        hit.append((i, p))
        if (i, p) == (op_id, point):
            raise Crash(f"{i}:{p}")

    monkeypatch.setattr(ops, "crash_point", hook)


def recipient_kinds(payer) -> dict:
    path, file = payer.recipient()
    return {
        "typed": (dict(to=ACTIVE), ACTIVE),
        "masterchain": (dict(to=MASTER), MASTER),
        "identity": (dict(to_wallet=str(path)), file["address"]),
        "fee wallet": (dict(to_fee_wallet=True), None),
    }


@pytest.mark.parametrize("kind", ["typed", "masterchain", "identity", "fee wallet"])
@pytest.mark.parametrize("point", towner.CRASH_POINTS)
def test_a_transfer_stopped_at_any_point_is_finished_by_the_same_command(
    payer, monkeypatch, point, kind
):
    fee = payer.active_fee_wallet() if kind == "fee wallet" else None
    fields, destination = recipient_kinds(payer)[kind]
    destination = destination or fee
    before, hit, first = payer.balance(destination), [], [True]

    def command():
        return payer.fund(new=first.pop() if first else False, **fields)

    def finish():
        # A request of a run that was lost is left to expire; the next is signed.
        return payer.finish(command)

    crash_at(monkeypatch, "transfer-1", point, hit)
    if point in ("close", "closed"):
        with pytest.raises(towner.OwnerWaiting):
            command()
        payer.fate("transfer-1", "expired")
    with pytest.raises(Crash):
        finish()
    assert ("transfer-1", point) in hit
    lines = payer.journal.lines("transfer-1")
    monkeypatch.setattr(ops, "crash_point", lambda i, p: None)
    if not lines:
        first.append(True)
    finish()
    after = payer.journal.lines("transfer-1")
    assert after[: len(lines)] == lines
    assert [line["state"] for line in after].count("settled") == 1
    # Exactly one message, and the recipient was credited once.
    assert payer.sent() == ["transfer-1"]
    assert payer.balance(destination) == before + 5 * NANO
    fates = sorted(entry["fate"] for entry in payer.state()["requests"].values())
    assert fates == ["confirmed"] + ["expired"] * (len(fates) - 1)


# ---------------------------------------------------------------- the fee wallet


def waiting_key(payer) -> Path:
    """Where the fee wallet's key is kept until its address is recorded."""
    return payer.ceremony / "secret" / "fee-wallet.pk.new"


def fee_files(payer) -> dict:
    paths = dict(elections.fee_wallet_paths(payer.ceremony), waiting=waiting_key(payer))
    return {key: path.read_bytes() for key, path in paths.items() if path.exists()}


def recorded_fee_wallet(payer):
    wallets = json.loads((payer.ceremony / "wallets.json").read_text())
    return wallets.get("fee-wallet")


def test_the_fee_wallet_is_made_once_and_its_address_is_derived(payer, capsys):
    first = payer.fee_wallet()
    files = fee_files(payer)
    assert sorted(files) == ["addr", "init", "key"]
    paths = elections.fee_wallet_paths(payer.ceremony)
    assert stat.S_IMODE(paths["key"].stat().st_mode) == 0o600
    assert paths["key"].parent == payer.ceremony / "secret"
    address = first["fee_wallet"]
    assert address.startswith("-1:") and recorded_fee_wallet(payer) == address
    assert first == {
        "fee_wallet": address,
        "state": "uninitialized",
        "nanotos": 0,
        "max_nanotos": CAP_TOS * NANO,
    }
    # A wallet of its own kind in the masterchain, made by the wallet generator.
    made = [json.loads(line) for line in payer.fift_log.read_text().splitlines()]
    assert made[0][-5:] == [
        "-s",
        f"{payer.tos}/crypto/smartcont/new-wallet-v3.fif",
        "-1",
        str(0x46454557),
        "fee",
    ]
    # Again: the same wallet, the address derived from the key again, nothing new.
    assert payer.fee_wallet() == first and fee_files(payer) == files
    assert len(payer.fift_log.read_text().splitlines()) == 2
    assert payer.nothing_happened()
    assert elections.ensure_fee_wallet(payer.args, 2) == address


FEE_WALLET_STEPS = ("key", "derived", "address", "record", "renamed")
# The steps after which the fee wallet's address is recorded.
ADDRESS_RECORDED = ("address", "record", "renamed")


def unrelated_payment(payer, label) -> tuple[list, list]:
    """A payment of the bootstrap wallet to an account that is no fee wallet: what
    was signed for it, and its record without what differs between two payments
    of one wallet (their names, sequence numbers, times and hashes)."""
    signed = len(payer.signed)
    bootstrap_fund(payer, ACTIVE, "1", label)
    lines = payer.lines(label)
    plan = {k: v for k, v in lines[0].items() if k not in ("id", "label")}
    return payer.signed[signed:], [plan] + [(line["state"], sorted(line)) for line in lines[1:]]


@pytest.fixture
def without_fee_wallet(payer):
    """What an unrelated payment signs and records while the ceremony has nothing
    of a fee wallet."""
    assert fee_files(payer) == {} and payer.ops.fee_wallet_addresses() == set()
    return unrelated_payment(payer, "unrelated-before")


@pytest.mark.parametrize("step", FEE_WALLET_STEPS)
def test_a_fee_wallet_stopped_at_any_step_keeps_nothing_else_waiting(
    payer, monkeypatch, without_fee_wallet, step
):
    with monkeypatch.context() as stopped:
        crash_at(stopped, "fee-wallet", step, [])
        with pytest.raises(Crash):
            payer.fee_wallet()
    left = fee_files(payer)
    # The key has its name only once the address is in both records.
    assert ("key" in left) == (step == "renamed") and ("waiting" in left) == (step != "renamed")
    assert ("addr" in left) == (step in ADDRESS_RECORDED)
    assert (recorded_fee_wallet(payer) is not None) == (step in ("record", "renamed"))
    known = payer.ops.fee_wallet_addresses()
    assert len(known) == (1 if step in ADDRESS_RECORDED else 0)
    # Whatever is left: a payment to another account runs as if there were no fee wallet.
    assert unrelated_payment(payer, "unrelated") == without_fee_wallet
    files = payer.journal_files()
    for address in known:
        # An address that is recorded is held to the cap already.
        refused(payer, "more than its cap", lambda: bootstrap_fund(payer, address, "50.5"))
    assert payer.journal_files() == files and fee_files(payer) == left
    # The same command again finishes the wallet.
    (payer.ceremony.parent / "fift-next-key").write_bytes(b"another")
    address = payer.fee_wallet()["fee_wallet"]
    made = fee_files(payer)
    assert sorted(made) == ["addr", "init", "key"] and recorded_fee_wallet(payer) == address
    assert elections.ensure_fee_wallet(payer.args, 2) == address
    if step in ADDRESS_RECORDED:
        # With the address that was recorded, and the key that derives it.
        assert {address} == known and made["key"] == left["waiting" if "waiting" in left else "key"]
        assert made["addr"] == left["addr"]
    else:
        # A key whose address nobody knew is not kept: the wallet is made anew.
        assert made["key"] != left["waiting"]
    assert payer.journal_files() == files


def test_a_key_that_waits_and_is_not_the_recorded_wallets_is_not_given_its_name(payer, monkeypatch):
    with monkeypatch.context() as stopped:
        crash_at(stopped, "fee-wallet", "record", [])
        with pytest.raises(Crash):
            payer.fee_wallet()
    waiting_key(payer).write_bytes(b"\x07" * 32)
    left, wallets = fee_files(payer), (payer.ceremony / "wallets.json").read_bytes()
    for call in (
        lambda: payer.fee_wallet(),
        lambda: payer.fund(to_fee_wallet=True),
        lambda: payer.top_up(),
    ):
        refused(payer, "does not derive the recorded fee wallet .* nothing was changed", call)
    assert fee_files(payer) == left and (payer.ceremony / "wallets.json").read_bytes() == wallets
    assert payer.nothing_happened()


def test_a_key_put_under_the_fee_wallets_name_by_hand_is_not_a_fee_wallet(
    payer, without_fee_wallet
):
    """No run leaves a key under its final name without its recorded address. One
    that is there pays nothing and is paid nothing by the commands that name the
    fee wallet; every other operation goes on."""
    key = elections.fee_wallet_paths(payer.ceremony)["key"]
    key.write_bytes(b"\x07" * 32)
    key.chmod(0o600)
    wallets = (payer.ceremony / "wallets.json").read_bytes()
    signed, files = list(payer.signed), payer.journal_files()
    for call in (
        lambda: payer.fee_wallet(),
        lambda: payer.fee_wallet(activate=True, amount="1"),
        lambda: payer.fund(to_fee_wallet=True),
        lambda: payer.top_up(),
    ):
        refused(payer, "put here by hand", call)
    assert fee_files(payer) == {"key": b"\x07" * 32}
    assert (payer.ceremony / "wallets.json").read_bytes() == wallets
    assert payer.signed == signed and payer.journal_files() == files and payer.calls() == []
    assert payer.ops.fee_wallet_addresses() == set()
    assert unrelated_payment(payer, "unrelated") == without_fee_wallet


@pytest.mark.parametrize(
    "damage, message",
    [
        ("no key", "key .* is missing"),
        ("no key and no files", "key .* is missing"),
        ("another key", "does not derive the recorded fee wallet"),
        ("another record", "records the fee wallet as"),
        ("another message", "is not the self-deploy message"),
        ("a linked key", "is not a regular file"),
        ("a seat's operator", "is node-1's operator: it is a wallet of its own"),
        ("before genesis", "the fee wallet is made after genesis"),
    ],
)
def test_a_fee_wallet_that_is_not_the_one_of_its_key_pays_and_receives_nothing(
    payer, damage, message
):
    address = payer.active_fee_wallet()
    paths = elections.fee_wallet_paths(payer.ceremony)
    wallets = payer.ceremony / "wallets.json"
    if damage == "no key":
        paths["key"].unlink()
    elif damage == "no key and no files":
        for path in paths.values():
            path.unlink()
    elif damage == "another key":
        paths["key"].write_bytes(b"\x07" * 32)
    elif damage == "another record":
        recorded = json.loads(wallets.read_text())
        recorded["fee-wallet"] = MASTER
        wallets.write_text(json.dumps(recorded))
    elif damage == "another message":
        paths["init"].write_bytes(b"other")
    elif damage == "a linked key":
        kept = payer.ceremony.parent / "kept.pk"
        paths["key"].rename(kept)
        paths["key"].symlink_to(kept)
    elif damage == "a seat's operator":
        pools = json.loads((payer.ceremony / "pools.json").read_text())
        pools[SEAT]["operator"] = address
        (payer.ceremony / "pools.json").write_text(json.dumps(pools))
    else:
        (payer.ceremony / "genesis.json").unlink()
    signed, files = list(payer.signed), payer.journal_files()
    with pytest.raises(lib.OpsError, match=message):
        elections.ensure_fee_wallet(payer.args, 2, create=True)
    if damage not in ("a seat's operator", "before genesis"):
        refused(payer, message, lambda: payer.top_up())
        refused(payer, message, lambda: payer.fund(to_fee_wallet=True))
        refused(payer, message, lambda: payer.fee_wallet(activate=True, amount="1"))
    assert payer.signed == signed and payer.journal_files() == files and payer.calls() == []


def test_the_fee_wallet_is_a_masterchain_wallet(payer, monkeypatch):
    derive = elections.derive_fee_wallet

    def basechain(*given):
        key, addr, init = derive(*given)
        return key, addr[:32] + (0).to_bytes(4, "big"), init

    monkeypatch.setattr(elections, "derive_fee_wallet", basechain)
    refused(payer, "is not in the masterchain", lambda: payer.fee_wallet())
    assert not fee_files(payer) and payer.nothing_happened()


def test_a_fee_wallet_of_an_earlier_epoch_does_not_come_back(payer):
    address = payer.fee_wallet()["fee_wallet"]
    for path in elections.fee_wallet_paths(payer.ceremony).values():
        path.unlink()
    wallets = payer.ceremony / "wallets.json"
    recorded = json.loads(wallets.read_text())
    recorded.pop("fee-wallet")
    wallets.write_text(json.dumps(recorded))
    earlier = payer.ceremony.parent / "earlier"
    earlier.mkdir()
    (earlier / "wallets.json").write_text(json.dumps({"fee-wallet": address}))
    payer.args.previous_ceremony = [str(earlier)]
    refused(payer, "earlier", lambda: payer.fee_wallet())
    refused(payer, "earlier", lambda: payer.fund(to_fee_wallet=True))
    assert not fee_files(payer) and recorded_fee_wallet(payer) is None
    assert payer.nothing_happened()


def test_the_fee_wallet_gets_its_first_money_and_its_code_once(payer, capsys):
    result = payer.fee_wallet(activate=True, amount="10")
    fee = result["fee_wallet"]
    assert result["state"] == "active" and result["nanotos"] == 10 * NANO
    assert payer.signed == [["main-wallet.pk", fee, 0, "10.000000000", False]]
    assert payer.states() == {"fund-fee-wallet": "settled", "activate-fee-wallet": "settled"}
    fund = payer.journal.record("fund-fee-wallet")
    assert (fund["kind"], fund["wallet"], fund["destination"], fund["value"]) == (
        "fund",
        elections.BOOTSTRAP_WALLET,
        fee,
        10 * NANO,
    )
    activation = payer.journal.record("activate-fee-wallet")
    assert (activation["kind"], activation["wallet"], activation["value"]) == (
        "activate-owner",
        fee,
        0,
    )
    assert payer.ops.wallet_data(fee)[2] == 0x46454557
    sent, files = len(payer.chain.sent), payer.journal_files()
    # Again: nothing is signed or sent. Another amount is not what was paid.
    payer.fee_wallet(activate=True, amount="10")
    refused(
        payer,
        f"first money as planned, {10 * NANO} nanotos, not {20 * NANO}",
        lambda: payer.fee_wallet(activate=True, amount="20"),
    )
    assert len(payer.chain.sent) == sent and payer.journal_files() == files
    assert len(payer.signed) == 1 and payer.balance(fee) == 10 * NANO
    # Also once the bootstrap wallet funds nothing any more: its settled step is
    # not asked of it again.
    with pytest.MonkeyPatch.context() as later:
        later.setattr(payer.ops, "bootstrap_retired", lambda wallet: "sweep-1")
        refused(payer, "has been swept", lambda: bootstrap_fund(payer, fee, "1"))
        assert payer.fee_wallet(activate=True, amount="10")["nanotos"] == 10 * NANO
    assert len(payer.chain.sent) == sent and payer.journal_files() == files
    refused(payer, "needs --amount", lambda: payer.fee_wallet(activate=True))
    refused(payer, "only with --activate", lambda: payer.fee_wallet(amount="1"))
    assert payer.calls() == []


@pytest.mark.parametrize("cap", [None, 0, -5, "50", 2.5, True])
def test_nothing_is_paid_into_the_fee_wallet_without_its_cap(payer, cap):
    fee = payer.active_fee_wallet()
    payer.cap(cap)
    signed, files = list(payer.signed), payer.journal_files()
    refused(payer, "elections.fee_wallet_max_tos", lambda: payer.fund(to_fee_wallet=True))
    refused(payer, "elections.fee_wallet_max_tos", lambda: payer.fee_wallet())
    assert payer.signed == signed and payer.journal_files() == files and payer.calls() == []
    assert payer.balance(fee) == 10 * NANO


def test_the_first_money_of_the_fee_wallet_is_within_its_cap(payer):
    refused(
        payer,
        "within the fee wallet's cap",
        lambda: payer.fee_wallet(activate=True, amount="50.000000001"),
    )
    assert payer.signed == [] and not payer.journal_files() and fee_files(payer) == {}
    # What the wallet holds already counts, where the first money is signed.
    fee = payer.fee_wallet()["fee_wallet"]
    payer.chain.account(fee)["balance"] = 1
    refused(payer, "more than its cap", lambda: payer.fee_wallet(activate=True, amount="50"))
    assert payer.signed == [] and not payer.journal_files()
    payer.chain.account(fee)["balance"] = 0
    assert payer.fee_wallet(activate=True, amount="50")["nanotos"] == CAP_TOS * NANO


@pytest.mark.parametrize("cap", [None, 0, -5, 1.5, "50", True])
@pytest.mark.parametrize("command", ["fee-wallet", "fee-wallet --activate", "owner-fund"])
def test_no_fee_wallet_is_made_without_its_cap(payer, cap, command):
    payer.cap(cap)
    wallets = (payer.ceremony / "wallets.json").read_bytes()
    made = payer.fift_log.read_text() if payer.fift_log.exists() else ""
    call = {
        "fee-wallet": lambda: payer.fee_wallet(),
        "fee-wallet --activate": lambda: payer.fee_wallet(activate=True, amount="1"),
        "owner-fund": lambda: payer.fund(to_fee_wallet=True),
    }[command]
    refused(payer, "elections.fee_wallet_max_tos", call)
    # No key, no file, no record: nothing to finish and nothing to pay.
    assert fee_files(payer) == {} and not (payer.ceremony / "fee-wallet").exists()
    assert (payer.ceremony / "wallets.json").read_bytes() == wallets
    assert (payer.fift_log.read_text() if payer.fift_log.exists() else "") == made
    assert payer.nothing_happened()


def test_a_fee_wallet_is_not_made_for_a_command_it_refuses(payer):
    for fields, message in (
        (dict(activate=True), "needs --amount"),
        (dict(activate=True, amount="0"), "positive"),
        (dict(amount="1"), "only with --activate"),
    ):
        refused(payer, message, lambda: payer.fee_wallet(**fields))
        assert fee_files(payer) == {} and payer.nothing_happened()


# ---------------------------------------------------------------- the cap, whoever pays


def bootstrap_fund(payer, to, amount, label="extra", dry_run=False):
    """`fund`: the bootstrap wallet pays a typed address."""
    return elections.fund(
        payer.namespace(to=to, amount=amount, label=label, op_id=None, dry_run=dry_run),
        payer.ops,
        2,
    )


def test_the_bootstrap_wallet_pays_a_typed_fee_wallet_only_within_its_cap(payer):
    fee = payer.active_fee_wallet("10")
    signed, files, sent = list(payer.signed), payer.journal_files(), len(payer.chain.sent)
    text = refused(payer, "more than its cap", lambda: bootstrap_fund(payer, fee, "40.000000001"))
    assert "at most 40000000000 nanotos fit now" in text
    # Refused before a record exists: nothing is left to count or to abandon.
    assert payer.signed == signed and payer.journal_files() == files
    assert len(payer.chain.sent) == sent and payer.journal.record("extra") is None
    bootstrap_fund(payer, fee, "40")
    assert payer.balance(fee) == CAP_TOS * NANO
    refused(payer, "more than its cap", lambda: bootstrap_fund(payer, fee, "0.000000001", "more"))
    assert payer.balance(fee) == CAP_TOS * NANO and payer.journal.record("more") is None


def test_the_mainnet_profiles_cap_holds_to_the_nanotos(payer, monkeypatch):
    """Against network/profile-mainnet.json as it is: what the fee wallet holds,
    what an unfinished operation may still pay into it and the proposed payment
    pass when they are the cap together, and are refused one nanotos above it."""
    monkeypatch.delenv(lib.REHEARSAL_ENV, raising=False)
    fee = payer.active_fee_wallet("10")
    mainnet = lib.PROFILE_PATH.with_name("profile-mainnet.json")
    payer.ops.profile_path = mainnet
    cap = ops.fee_wallet_cap(mainnet)
    assert cap == lib.load_profile(mainnet)["elections"]["fee_wallet_max_tos"] * NANO
    paying = {"kind": "fund", "wallet": elections.BOOTSTRAP_WALLET, "destination": fee}
    payer.journal.append("on-its-way", dict(paying, value=20 * NANO, state="signed"))
    held, coming = payer.balance(fee), 20 * NANO
    assert held == 10 * NANO
    room = cap - held - coming

    def guard(value):
        with payer.journal.lock():
            payer.ops.fee_wallet_guard("proposed", dict(paying, value=value))

    guard(room)
    with pytest.raises(ops.OperationRefused, match="more than its cap") as refusal:
        guard(room + 1)
    assert f"its cap of {cap} nanotos" in str(refusal.value)
    assert f"at most {room} nanotos fit now" in str(refusal.value)
    # Without the operation on its way, that much more fits, and not a nanotos more.
    payer.journal.append("on-its-way", {"state": "failed"})
    guard(room + coming)
    with pytest.raises(ops.OperationRefused, match="more than its cap"):
        guard(room + coming + 1)


@pytest.mark.parametrize("cap", [None, 0, "50"])
def test_the_bootstrap_wallet_pays_no_fee_wallet_without_its_cap(payer, cap):
    fee = payer.active_fee_wallet("10")
    payer.cap(cap)
    signed, files = list(payer.signed), payer.journal_files()
    refused(payer, "elections.fee_wallet_max_tos", lambda: bootstrap_fund(payer, fee, "1"))
    refused(
        payer,
        "elections.fee_wallet_max_tos",
        lambda: bootstrap_fund(payer, fee, "1", dry_run=True),
    )
    assert payer.signed == signed and payer.journal_files() == files
    # Any other address is paid as it always was.
    bootstrap_fund(payer, ACTIVE, "1", "another")
    assert payer.balance(ACTIVE) == NANO and payer.balance(fee) == 10 * NANO


def test_a_dry_run_of_the_bootstrap_wallet_signs_nothing_above_the_cap(payer):
    fee = payer.active_fee_wallet("10")
    signed = list(payer.signed)
    refused(payer, "more than its cap", lambda: bootstrap_fund(payer, fee, "41", dry_run=True))
    assert payer.signed == signed
    assert bootstrap_fund(payer, fee, "40", dry_run=True) is None
    assert len(payer.signed) == len(signed) + 1 and payer.balance(fee) == 10 * NANO


def test_an_owners_order_that_is_out_counts_for_the_bootstrap_wallet(payer):
    fee = payer.active_fee_wallet("10")
    with pytest.raises(towner.OwnerWaiting):
        payer.fund(to_fee_wallet=True, amount="30")
    # The owner may sign and the order may be sent at any time: it counts.
    text = refused(payer, "more than its cap", lambda: bootstrap_fund(payer, fee, "10.5"))
    assert "30000000000 more may be on their way" in text
    assert payer.journal.record("extra") is None
    bootstrap_fund(payer, fee, "10")
    payer.pay(to_fee_wallet=True, amount="30", new=False)
    assert payer.balance(fee) == CAP_TOS * NANO


def test_a_payment_planned_between_the_check_and_the_signature_is_counted(payer, monkeypatch):
    """A second payment into the fee wallet that enters the journal after this run
    began and before it signs: the cap is asked with the lock held, after it."""
    fee = payer.active_fee_wallet("10")
    signed, gate, raced = list(payer.signed), payer.ops.gate, []

    def gated(*given):
        if not raced:
            # What another run plans in the meantime, from another wallet.
            raced.append(True)
            payer.journal.append(
                "fund-raced",
                {
                    "kind": "owner-fund",
                    "wallet": MASTER,
                    "destination": fee,
                    "value": 35 * NANO,
                    "state": "planned",
                },
            )
        return gate(*given)

    monkeypatch.setattr(payer.ops, "gate", gated)
    text = refused(payer, "more than its cap", lambda: bootstrap_fund(payer, fee, "10"))
    assert "35000000000 more may be on their way" in text and raced
    assert payer.signed == signed and payer.journal.record("extra") is None
    assert payer.balance(fee) == 10 * NANO


def test_the_cap_is_asked_under_the_journal_lock_before_the_record(payer, monkeypatch):
    fee = payer.active_fee_wallet("10")
    seen, guard = [], payer.ops.fee_wallet_guard

    def watched(op_id, params):
        seen.append((payer.ops.journal.lock_fd is not None, payer.journal.record(op_id)))
        return guard(op_id, params)

    monkeypatch.setattr(payer.ops, "fee_wallet_guard", watched)
    bootstrap_fund(payer, fee, "1")
    assert seen == [(True, None)]


def test_an_owner_whose_key_is_held_here_pays_the_fee_wallet_only_within_its_cap(payer):
    """Every message signed here passes the same check, whatever command made it."""
    fee = payer.active_fee_wallet("10")
    signed, files = list(payer.signed), payer.journal_files()
    for kind in ("owner-fund", "principal", "fund"):
        params = {
            "kind": kind,
            "wallet": MASTER,
            "destination": fee,
            "value": 41 * NANO,
            "bounce": False,
            "body_hash": None,
            "state_init_hash": None,
            "subwallet": 0,
        }
        with pytest.raises(lib.OpsError, match="more than its cap"):
            payer.ops.run(f"held-here-{kind}", params, lambda seqno: b"", lambda decoded: None)
    assert payer.signed == signed and payer.journal_files() == files
    with pytest.raises(lib.OpsError, match="a sweep carries all"):
        payer.ops.fee_wallet_guard(
            "sweep-1", {"kind": "sweep", "wallet": elections.BOOTSTRAP_WALLET, "destination": fee}
        )


def test_the_fee_wallet_is_known_by_its_record_and_by_its_file(payer):
    fee = payer.active_fee_wallet("10")
    assert payer.ops.fee_wallet_addresses() == {fee}
    wallets = payer.ceremony / "wallets.json"
    kept = wallets.read_text()
    recorded = json.loads(kept)
    del recorded["fee-wallet"]
    wallets.write_text(json.dumps(recorded))
    # Without its record: still known by its address file.
    refused(payer, "more than its cap", lambda: bootstrap_fund(payer, fee, "41"))
    wallets.write_text(kept)
    paths = elections.fee_wallet_paths(payer.ceremony)
    address = paths["addr"].read_bytes()
    paths["addr"].unlink()
    refused(payer, "more than its cap", lambda: bootstrap_fund(payer, fee, "41"))
    # Without its key the recorded address is still held to the cap.
    paths["key"].unlink()
    refused(payer, "more than its cap", lambda: bootstrap_fund(payer, fee, "41"))
    assert payer.journal.record("extra") is None
    # Records that name no address keep no other payment waiting: the journal
    # only reads them.
    wallets.write_text(json.dumps(recorded))
    paths["addr"].write_bytes(address[:-1])
    assert payer.ops.fee_wallet_addresses() == set()
    bootstrap_fund(payer, ACTIVE, "1", "another")
    wallets.write_text("{")
    assert payer.ops.fee_wallet_addresses() == set()
    assert payer.balance(ACTIVE) == NANO


def test_the_fee_wallets_own_messages_are_not_payments_into_it(payer):
    fee = payer.active_fee_wallet("50")
    # At its cap: its activation ran, and it pays a top-up.
    assert payer.balance(fee) == CAP_TOS * NANO
    payer.top_up()
    assert payer.balance(payer.operator) == NANO
    # Also when it holds more than its cap, paid from outside this tooling.
    payer.chain.account(fee)["balance"] = (CAP_TOS + 1) * NANO
    own = {"kind": "activate-owner", "wallet": fee, "destination": fee, "value": 0}
    assert payer.ops.fee_wallet_guard("activate-fee-wallet", own) is None
    with pytest.raises(lib.OpsError, match="more than its cap"):
        payer.ops.fee_wallet_guard("fund-1", dict(own, kind="fund", wallet=MASTER))


def test_a_planned_payment_is_held_to_the_cap_when_it_is_signed(payer, monkeypatch):
    """A run that stopped after its record was written: what the fee wallet got in
    the meantime counts when the same command comes back to sign."""
    fee = payer.active_fee_wallet("10")
    signed = list(payer.signed)
    with monkeypatch.context() as stopped:
        crash_at(stopped, "extra", "planned", [])
        with pytest.raises(Crash):
            bootstrap_fund(payer, fee, "40")
    assert payer.journal.record("extra")["state"] == "planned" and payer.signed == signed
    payer.chain.account(fee)["balance"] += 1
    refused(payer, "more than its cap", lambda: bootstrap_fund(payer, fee, "40"))
    assert payer.signed == signed
    payer.chain.account(fee)["balance"] -= 1
    bootstrap_fund(payer, fee, "40")
    assert payer.balance(fee) == CAP_TOS * NANO


def test_the_fee_wallet_never_holds_more_than_its_cap(payer):
    fee = payer.active_fee_wallet("10")
    text = refused(
        payer, "more than its cap", lambda: payer.fund(to_fee_wallet=True, amount="40.000000001")
    )
    assert "at most 40000000000 nanotos fit now" in text and payer.calls() == []
    assert payer.journal.record("transfer-1") is None
    # Exactly up to the cap, by the address its key derives and no typed one.
    payer.pay(to_fee_wallet=True, amount="40")
    assert payer.prepares() == [["transfer", "--to", fee, "--amount-nanotos", "40000000000"]]
    assert payer.balance(fee) == CAP_TOS * NANO
    calls = len(payer.calls())
    refused(
        payer,
        "more than its cap",
        lambda: payer.fund(id="transfer-2", to_fee_wallet=True, amount="0.000000001"),
    )
    assert len(payer.calls()) == calls and payer.journal.record("transfer-2") is None


def test_what_is_on_its_way_to_the_fee_wallet_counts_against_its_cap(payer):
    fee = payer.active_fee_wallet("10")
    payer.journal.append(
        "fund-other",
        {
            "kind": "fund",
            "wallet": MASTER,
            "destination": fee,
            "value": 30 * NANO,
            "state": "planned",
        },
    )
    text = refused(
        payer,
        "30000000000 more may be on their way",
        lambda: payer.fund(to_fee_wallet=True, amount="10.5"),
    )
    assert "at most 10000000000 nanotos fit now" in text and payer.calls() == []
    payer.pay(to_fee_wallet=True, amount="10")
    assert payer.balance(fee) == 20 * NANO


def test_a_fee_wallet_balance_that_cannot_be_read_refuses_the_payment(payer, monkeypatch):
    fee = payer.active_fee_wallet("10")
    balance = payer.ops.balance

    def unread(address):
        if address == fee:
            raise ops.Unknown("the validators disagree")
        return balance(address)

    monkeypatch.setattr(payer.ops, "balance", unread)
    refused(payer, "the validators disagree", lambda: payer.fund(to_fee_wallet=True))
    assert payer.calls() == [] and payer.journal.record("transfer-1") is None


def test_the_cap_is_asked_again_before_the_signed_order_is_sent(payer):
    fee = payer.active_fee_wallet("10")
    with pytest.raises(towner.OwnerWaiting):
        payer.fund(to_fee_wallet=True, amount="40")
    payer.sign("transfer-1")
    # Somebody else paid the fee wallet meanwhile.
    payer.chain.account(fee)["balance"] += NANO
    text = refused(
        payer, "more than its cap", lambda: payer.fund(to_fee_wallet=True, amount="40", new=False)
    )
    assert "Nothing was sent" in text and payer.sent() == []
    payer.chain.account(fee)["balance"] -= NANO
    payer.fund(to_fee_wallet=True, amount="40", new=False)
    assert payer.sent() == ["transfer-1"] and payer.balance(fee) == CAP_TOS * NANO


def test_a_fee_wallet_that_is_not_active_is_not_paid_by_the_owner(payer):
    fee = payer.fee_wallet()["fee_wallet"]
    text = refused(payer, "is not active yet", lambda: payer.fund(to_fee_wallet=True))
    assert "fee-wallet --activate --amount TOS" in text
    assert payer.calls() == [] and payer.journal.record("transfer-1") is None
    # An account with other code at that address is not the fee wallet either.
    payer.chain.wallet(fee, NANO, public_key="cd" * 32, subwallet=0x46454557)
    refused(
        payer, "is not the wallet of the fee wallet's key", lambda: payer.fund(to_fee_wallet=True)
    )
    refused(payer, "is not the wallet of the fee wallet's key", lambda: payer.top_up())
    assert payer.calls() == [] and payer.signed == []


def test_the_fee_wallets_address_is_never_typed(payer):
    fee = payer.active_fee_wallet()
    refused(
        payer,
        "its address is never typed, name it with --to-fee-wallet",
        lambda: payer.fund(to=fee),
    )
    assert payer.calls() == [] and payer.journal.record("transfer-1") is None


def test_the_first_transfer_to_the_fee_wallet_makes_it(payer):
    refused(payer, "is not active yet", lambda: payer.fund(to_fee_wallet=True))
    assert sorted(fee_files(payer)) == ["addr", "init", "key"]
    assert recorded_fee_wallet(payer) == elections.ensure_fee_wallet(payer.args, 2)
    assert payer.calls() == []


# ---------------------------------------------------------------- top-up from the fee wallet


def test_a_top_up_of_an_offline_owners_seat_is_paid_by_the_fee_wallet(payer, capsys):
    fee = payer.active_fee_wallet("10")
    signed = len(payer.signed)
    capsys.readouterr()
    result = payer.top_up(amount="1.5")
    # Signed here with the fee wallet's key, to the holder of the validator role.
    assert payer.signed[signed:] == [
        ["fee-wallet.pk", payer.operator, 0x46454557, "1.500000000", False]
    ]
    assert payer.calls() == [] and payer.balance(payer.operator) == 1_500_000_000
    assert payer.balance(fee) < 10 * NANO - 1_500_000_000 + 1
    planned = payer.lines("top-up-1")[0]
    assert planned == {
        "kind": "fund",
        "wallet": fee,
        "destination": payer.operator,
        "value": 1_500_000_000,
        "bounce": False,
        "body_hash": elections.EMPTY_BODY_HASH,
        "state_init_hash": None,
        "name": SEAT,
        "subwallet": 0x46454557,
        "label": f"top-up-{SEAT}",
        "purpose": "operator fee money",
        "state": "planned",
    }
    assert [line["state"] for line in payer.lines("top-up-1")] == [
        "planned",
        "signed",
        "broadcast",
        "settled",
    ]
    assert {k: result[k] for k in ("id", "name", "owner", "fee_wallet", "operator", "nanotos")} == {
        "id": "top-up-1",
        "name": SEAT,
        "owner": OWNER,
        "fee_wallet": fee,
        "operator": payer.operator,
        "nanotos": 1_500_000_000,
    }
    # The owner's wallet paid nothing and was not asked.
    assert payer.balance(OWNER) == 1_000 * NANO
    sent = len(payer.chain.sent)
    again = payer.top_up(amount="1.5", new=False)
    assert again["operator_tx"] == result["operator_tx"] and len(payer.chain.sent) == sent
    assert len(payer.signed) == signed + 1


def test_the_fee_wallet_pays_the_wallet_that_holds_the_role_now(payer):
    payer.active_fee_wallet()
    moved = fakechain.wallet_address("0f" * 32, 698983191)
    payer.deploy_pool(moved)
    payer.top_up()
    assert payer.signed[-1][:2] == ["fee-wallet.pk", moved]
    assert payer.balance(moved) == NANO and payer.balance(payer.operator) == 0


def role_holders(payer, fee) -> dict:
    pools = json.loads((payer.ceremony / "pools.json").read_text())
    pools["node-3"] = {"pool": MASTER, "owner": ACTIVE, "operator": "-1:" + "0d" * 32}
    (payer.ceremony / "pools.json").write_text(json.dumps(pools))
    return {
        "the owner (a vacancy)": (OWNER, "held by its owner \\(a vacancy\\)"),
        "the seat's pool": (payer.pool, "which is node-1's pool"),
        "another pool": (MASTER, "which is node-3's pool"),
        "another owner": (ACTIVE, "which is node-3's owner"),
        "the blackhole": (ops.BLACKHOLE, "which is the blackhole"),
        "the Elector": (elections.ELECTOR, "which is the Elector"),
        "the bootstrap wallet": (elections.BOOTSTRAP_WALLET, "which is the bootstrap wallet"),
        "the fee wallet": (fee, "which is the fee wallet itself"),
    }


ROLE_HOLDERS = (
    "the owner (a vacancy)",
    "the seat's pool",
    "another pool",
    "another owner",
    "the blackhole",
    "the Elector",
    "the bootstrap wallet",
    "the fee wallet",
)


@pytest.mark.parametrize("what", ROLE_HOLDERS)
def test_the_fee_wallet_pays_an_operator_wallet_and_nothing_else(payer, what):
    fee = payer.active_fee_wallet()
    cases = role_holders(payer, fee)
    assert sorted(cases) == sorted(ROLE_HOLDERS)
    holder, message = cases[what]
    payer.deploy_pool(holder)
    signed, files = list(payer.signed), payer.journal_files()
    refused(payer, message, lambda: payer.top_up())
    refused(payer, message, lambda: payer.top_up(dry_run=True))
    assert payer.signed == signed and payer.journal_files() == files and payer.calls() == []


def test_the_fee_wallet_takes_no_destination_from_its_caller(payer):
    fee = payer.active_fee_wallet()
    # Whatever a command line carries, the payee is the holder of the role.
    payer.top_up(to=ACTIVE, operator=ACTIVE, destination=ACTIVE)
    assert payer.signed[-1][:2] == ["fee-wallet.pk", payer.operator]
    assert payer.balance(ACTIVE) == 0 and payer.balance(fee) < 9 * NANO + 1


def test_the_fee_wallet_does_not_pay_for_a_seat_whose_owner_key_is_held_here(payer, boarding):  # noqa: F811
    fee = payer.active_fee_wallet()
    pools = json.loads((payer.ceremony / "pools.json").read_text())
    pools["node-3"] = {"pool": MASTER, "owner": ACTIVE, "operator": "-1:" + "0d" * 32}
    (payer.ceremony / "pools.json").write_text(json.dumps(pools))
    for name, message in (
        ("node-3", "owner key is held on this machine"),
        ("node-9", "records no pool"),
    ):
        with pytest.raises(lib.OpsError, match=message):
            elections.fee_wallet_payee(payer.ceremony, payer.ops, name, fee)
        with pytest.raises(lib.OpsError, match=message):
            elections.fee_wallet_top_up(
                payer.namespace(name=name, id="top-up-1", new=True, amount="1", dry_run=False),
                payer.ops,
                2,
            )
    assert len(payer.signed) == 1 and sorted(payer.states()) == [
        "activate-fee-wallet",
        "fund-fee-wallet",
    ]


def test_a_role_that_moves_before_the_signature_is_not_paid(payer, monkeypatch):
    payer.active_fee_wallet()
    state = elections.operator_wallet_state

    def moves(operations, operator):
        found = state(operations, operator)
        payer.deploy_pool(ACTIVE)
        return found

    monkeypatch.setattr(elections, "operator_wallet_state", moves)
    signed = list(payer.signed)
    refused(payer, "which is|moved; nothing was signed", lambda: payer.top_up())
    assert payer.signed == signed and payer.balance(payer.operator) == 0


@pytest.mark.parametrize(
    "fields, message",
    [
        (dict(amount="0"), "must be positive"),
        (dict(amount="x"), "positive number of TOS"),
        (dict(id="Top"), "not an operation id"),
        (dict(new=False), "no operation top-up-1; create a top-up with --new"),
        (dict(amount="9.5"), "cannot pay 9.500000000 TOS and its fee"),
    ],
)
def test_a_top_up_from_the_fee_wallet_keeps_the_limits_of_every_top_up(payer, fields, message):
    payer.active_fee_wallet("10")
    signed, files = list(payer.signed), payer.journal_files()
    text = refused(payer, message, lambda: payer.top_up(**fields))
    assert payer.signed == signed and payer.journal_files() == files
    if "amount" in fields and fields["amount"] == "9.5":
        assert "owner-fund --to-fee-wallet" in text


def test_a_top_up_from_the_fee_wallet_is_refused_for_a_frozen_operator(payer):
    payer.active_fee_wallet()
    payer.chain.account(payer.operator)["state"] = "frozen"
    signed = list(payer.signed)
    refused(payer, "frozen", lambda: payer.top_up())
    assert payer.signed == signed and payer.journal.record("top-up-1") is None


def test_a_top_up_from_the_fee_wallet_runs_one_at_a_time_under_one_name(payer, capsys):
    payer.active_fee_wallet()
    capsys.readouterr()
    assert payer.top_up(dry_run=True)["dry_run"] is True
    assert "nothing signed" in capsys.readouterr().out and len(payer.signed) == 1
    payer.top_up()
    refused(payer, "exists; --new needs a new id", lambda: payer.top_up())
    payer.journal.append(
        "top-up-open",
        {
            "kind": "fund",
            "wallet": payer.signed[0][1],
            "destination": payer.operator,
            "value": NANO,
            "state": "planned",
        },
    )
    refused(payer, "operation top-up-open of .* is open", lambda: payer.top_up(id="top-up-2"))
    assert payer.journal.record("top-up-2") is None and len(payer.signed) == 2


def finish_by_hand(payer, op_id) -> None:
    """What a person does for a message signed here whose run was lost, as for
    every such message: it is sent once more if it never arrived, and watched."""
    try:
        payer.ops.resubmit(op_id)
    except ops.OperationRefused as exc:
        assert "the message was accepted; record it instead" in str(exc)
        payer.chain.tick(3)
        payer.ops.watch(op_id)


POINTS = ("planned", "signed", "broadcast", "delivered")


@pytest.mark.parametrize("point", POINTS)
def test_a_top_up_stopped_at_any_point_is_never_signed_twice(payer, monkeypatch, point):
    fee = payer.active_fee_wallet()
    hit = []
    crash_at(monkeypatch, "top-up-1", point, hit)
    with pytest.raises(Crash):
        payer.top_up()
    assert ("top-up-1", point) in hit
    monkeypatch.setattr(ops, "crash_point", lambda i, p: None)
    if point != "planned":
        # As every message signed here: the same command signs nothing over it.
        refused(payer, "is open .*run reconcile", lambda: payer.top_up(new=False))
        finish_by_hand(payer, "top-up-1")
    payer.top_up(new=False)
    assert payer.balance(payer.operator) == NANO
    assert [entry[0] for entry in payer.signed].count("fee-wallet.pk") == 1
    assert payer.states()["top-up-1"] == "settled" and payer.balance(fee) > 8 * NANO


@pytest.mark.parametrize("step", ["fund-fee-wallet", "activate-fee-wallet"])
@pytest.mark.parametrize("point", POINTS)
def test_the_fee_wallets_first_steps_stopped_at_any_point_are_never_signed_twice(
    payer, monkeypatch, step, point
):
    hit = []
    crash_at(monkeypatch, step, point, hit)
    with pytest.raises(Crash):
        payer.fee_wallet(activate=True, amount="10")
    assert (step, point) in hit
    monkeypatch.setattr(ops, "crash_point", lambda i, p: None)
    if point != "planned":
        refused(
            payer, "is open .*run reconcile", lambda: payer.fee_wallet(activate=True, amount="10")
        )
        finish_by_hand(payer, step)
    result = payer.fee_wallet(activate=True, amount="10")
    assert result["state"] == "active" and result["nanotos"] == 10 * NANO
    # One signature; the same bytes sent twice execute once.
    assert len(payer.signed) == 1 and len(set(payer.chain.sent)) == 2


# ---------------------------------------------------------------- the commands as they are typed


def typed(payer, *argv) -> int:
    common = ["--ceremony", str(payer.ceremony), "--tos-root", str(payer.tos)]
    common += ["--fift", payer.args.fift, "--rpc", "http://a", "--confirm-rpc", "http://b"]
    return elections.main(["--profile", str(payer.profile), argv[0], *common, *argv[1:]])


def test_the_commands_as_typed_wait_for_the_owner_and_finish(payer, monkeypatch, capsys):
    monkeypatch.setattr(elections, "operations_for", lambda args, global_id: payer.ops)
    path, file = payer.recipient()
    fund = ["owner-fund", "--name", SEAT, "--id", "transfer-1", "--amount", "5"]
    fund += ["--purpose", "a test", "--owner-tosctl", str(payer.executable)]
    assert typed(payer, *fund, "--new", "--to-wallet", str(path)) == elections.WAITING_EXIT
    printed = capsys.readouterr()
    assert "waiting for the owner" in printed.err and file["address"] in printed.out
    payer.sign("transfer-1")
    assert typed(payer, *fund, "--to-wallet", str(path)) == 0
    assert payer.balance(file["address"]) == 5 * NANO
    # One recipient, and the tool for a seat whose owner signs elsewhere.
    assert typed(payer, *fund[:-2], "--id", "transfer-2", "--new", "--to", ACTIVE) == 1
    assert "needs the owner's tool: --owner-tosctl PATH" in capsys.readouterr().err
    other = [*fund, "--id", "transfer-2", "--new"]
    assert typed(payer, *other) == 1
    assert "names one recipient" in capsys.readouterr().err
    assert typed(payer, *other, "--to", ACTIVE, "--to-fee-wallet") == 1
    assert "names one recipient" in capsys.readouterr().err
    assert payer.journal.record("transfer-2") is None
    assert typed(payer, "fee-wallet", "--activate", "--amount", "10") == 0
    fee = json.loads(capsys.readouterr().out.split("settled", 1)[1].split("\n", 1)[1])
    assert fee["state"] == "active" and fee["max_nanotos"] == CAP_TOS * NANO
    assert typed(payer, *other, "--to-fee-wallet") == elections.WAITING_EXIT
    payer.sign("transfer-2")
    assert typed(payer, *fund, "--id", "transfer-2", "--to-fee-wallet") == 0
    assert payer.balance(fee["fee_wallet"]) == 15 * NANO
    capsys.readouterr()
    top_up = ["top-up", "--name", SEAT, "--id", "top-up-1", "--new", "--amount", "1"]
    assert typed(payer, *top_up) == 0
    assert json.loads(capsys.readouterr().out)["fee_wallet"] == fee["fee_wallet"]
    assert payer.balance(payer.operator) == NANO and payer.sent() == ["transfer-1", "transfer-2"]


def test_the_manual_names_what_an_offline_owners_transfer_and_top_up_do():
    manual = elections.__doc__
    for said in (
        "--to-wallet WALLET",
        "--to-fee-wallet",
        "fee-wallet [--activate --amount TOS]",
        "elections.fee_wallet_max_tos",
        "a person looks at\n                            the recipient first",
    ):
        assert said in manual, said
