"""A ceremony whose one seat, the team's own pool, has an owner that signs on an
offline machine: the fake chain and validator host of test_elections.py, the
stand-in for the owner's tool (fake_owner_tosctl.py) and the owner in person.

What the stand-in reports as sent and confirmed is applied to the fake chain, so
the commands under test read on chain what the owner's order did. Not collected
by pytest; a test file imports the `seat` fixture, and `boarding` and
`pinned_tos` which it builds on.
"""

import json
import re
import shlex
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import testnet_lib as lib
import testnet_owner as towner
from test_elections import AUTH_TAG, elections

NANO = 10**9
TESTS = Path(__file__).resolve().parent
FAKE = TESTS / "fake_owner_tosctl.py"
SEAT = "node-1"
OWNER = "0:" + "c9" * 32
# The AUTH tag of the ceremony's network: the namespace an owner wallet is made for.
NAMESPACE = AUTH_TAG
AUTHORITY = "22" * 32
# What the wallet pays for one order beside the order's amount.
ORDER_FEE = NANO // 20
ops = elections.ops


def stand_in(executable: Path, state: Path) -> Path:
    """The stand-in for the owner's tool as an executable, scripted through `state`."""
    executable.write_text(
        "#!/bin/sh\n"
        f"exec {shlex.quote(sys.executable)} {shlex.quote(str(FAKE))} "
        f'{shlex.quote(str(state))} "$@"\n'
    )
    executable.chmod(executable.stat().st_mode | stat.S_IXUSR)
    return executable


class Seat:
    """The ceremony, the chain, the host, the owner's tool and the owner."""

    def __init__(self, boarding, root: Path, monkeypatch):
        self.chain, self.host, self.tos = boarding["chain"], boarding["host"], boarding["tos"]
        self.operator = self.host.operator
        self.ceremony = root / "offline-ceremony"
        (self.ceremony / "secret").mkdir(parents=True, mode=0o700)
        self.ceremony.chmod(0o700)
        for name in ("genesis.json", "main-wallet.addr", "secret/main-wallet.pk"):
            (self.ceremony / name).write_bytes((boarding["ceremony"] / name).read_bytes())
        self.ops = ops.Operations(
            self.ceremony,
            [self.chain.node("http://a"), self.chain.node("http://b")],
            2,
            clock=lambda: self.chain.now,
            sleep=lambda s: self.chain.tick(),
        )
        self.args = elections.argparse.Namespace(
            **dict(vars(boarding["args"]), name=SEAT, ceremony=str(self.ceremony))
        )
        # Only the bootstrap key ever signs here; no owner key is made.
        sign_with_a_key_held_here = elections.sign_wallet_v3

        def sign(args, global_id, key, *rest, **kwargs):
            assert Path(key).name == "main-wallet.pk", f"signed with {key}"
            return sign_with_a_key_held_here(args, global_id, key, *rest, **kwargs)

        def never(*args, **kwargs):
            raise AssertionError("an owner key was made on the coordinator")

        # For a test that runs a seat with a key held here beside this one.
        self.key_held_here = (elections.ensure_pool_owner, sign_with_a_key_held_here)
        monkeypatch.setattr(elections, "sign_wallet_v3", sign)
        monkeypatch.setattr(elections, "ensure_pool_owner", never)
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
                    "pools": [{"name": SEAT, "initial_operator": self.operator}],
                }
            )
        )
        (wallet / "owner-online.json").write_text(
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
        self.pool = elections.pool_address(
            elections.single_nominator_code(self.tos), OWNER, self.operator
        )
        self.state_path = root / "owner-tool-state.json"
        self.state_path.write_text(
            json.dumps(
                {
                    "wallet": {
                        "address": OWNER,
                        "epoch": 0,
                        "nonce": 0,
                        "authority_hash": AUTHORITY,
                    },
                    "pools": {SEAT: self.pool},
                    "now": 1_800_000_000,
                }
            )
        )
        self.executable = stand_in(root / "tosctl", self.state_path)
        self.args.owner_tosctl = str(self.executable)
        # The registration asks the tool to derive the owner's address.
        staking = elections.stake_pool(
            elections.argparse.Namespace(
                **dict(
                    vars(self.args), operator=self.operator, quantum_owner=OWNER, owner_wallet=SEAT
                )
            ),
            2,
        )
        assert staking["pool"] == self.pool
        self.owner = OWNER
        records = [{"validator_id": staking["validator_id"]}]
        # The team's own pool: it is in the genesis set.
        for name in ("genesis-records.json", "genesis-set.json"):
            (self.ceremony / name).write_text(json.dumps(records))
        (self.ceremony / elections.STANDBY_SET_FILE).write_text("[]")
        self.host.bound = staking["validator_id"]
        self.applied = 0
        make_tool = elections.owner_tool

        def owner_tool(args, seat):
            tool = make_tool(args, seat)
            tool.runner = self.runner
            return tool

        monkeypatch.setattr(elections, "owner_tool", owner_tool)
        self.orders = towner.OwnerOrders(self.ceremony)
        self.journal = self.orders.journal

    # -- the tool and the chain

    def runner(self, command, **options):
        done = subprocess.run(command, **options)
        self.apply()
        return done

    def state(self) -> dict:
        state = json.loads(self.state_path.read_text())
        for key, empty in (("requests", {}), ("prepared", {}), ("calls", []), ("sent", [])):
            state.setdefault(key, empty)
        return state

    def edit(self, change) -> None:
        state = self.state()
        change(state)
        self.state_path.write_text(json.dumps(state))

    def apply(self) -> None:
        """What the messages sent since the last look did on the chain: a request the
        wallet ran moves its sequence on and activates it, and a confirmed order
        credits the pool, which a deployment also creates."""
        state = self.state()
        for digest in state["sent"][self.applied :]:
            request = state["requests"][digest]
            if request["fate"] not in ("confirmed", "failed"):
                continue
            (key, body), wallet = next(iter(request["order"].items())), self.chain.account(OWNER)
            wallet["state"] = "active"
            wallet["balance"] -= ORDER_FEE
            state["wallet"]["nonce"] += 1
            if request["fate"] != "confirmed":
                continue
            amount = request.get("credited", body["amount_nanotos"])
            wallet["balance"] -= body["amount_nanotos"]
            pool = self.chain.account(self.pool)
            pool["balance"] += amount
            if key == "deploy_pool":
                init = elections.pool_state_init(
                    elections.single_nominator_code(self.tos), OWNER, self.operator
                )
                pool.update(state="active", code=init.refs[0], data=init.refs[1])
        self.applied = len(state["sent"])
        self.state_path.write_text(json.dumps(state))

    def calls(self) -> list[list[str]]:
        return [call["argv"] for call in self.state()["calls"]]

    def tool_checks(self) -> int:
        """How often the tool was asked to derive the owner's address."""
        return len(self.state().get("checks") or [])

    def identity_checks(self) -> list[dict]:
        """What this side recorded as established of the owner's address."""
        path = self.ceremony / elections.OWNER_IDENTITY_CHECKS_FILE
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def actions(self) -> list[str]:
        """What the tool was asked, in order: prepare, look or send, each with the
        operation or the request directory it was for."""
        found = []
        for argv in self.calls():
            if argv[2] == "prepare":
                found.append("prepare " + argv[argv.index("--operation") + 1])
            else:
                found.append("look" if "--no-broadcast" in argv else "send")
        return found

    def sent(self) -> list[str]:
        """The operation of every message the tool sent, in order."""
        state = self.state()
        return [state["requests"][digest]["operation"] for digest in state["sent"]]

    # -- the journal and the request directories

    def newest(self, step) -> str:
        """The operation of a step's newest attempt; an operation's own id is itself."""
        return step if ".attempt-" in step else self.journal.newest(step)

    def view(self, step):
        return self.orders.view(self.newest(step))

    def generation(self, step, number=None) -> Path:
        op_id = self.newest(step)
        number = number or self.orders.view(op_id).current.number
        return self.ceremony / "owner-requests" / op_id / f"g{number}"

    def first_funding(self) -> dict:
        """The seat's first funding, settled: the bootstrap wallet pays the owner
        under the step's name, on the check that counts for the identity file as it
        is now. No tool is run."""
        fields = dict(
            to=OWNER,
            amount="1",
            label=f"pool-owner-{SEAT}",
            op_id=f"fund-owner-{SEAT}",
            dry_run=False,
        )
        return elections.fund(
            elections.argparse.Namespace(**dict(vars(self.args), **fields)), self.ops, 2
        )

    def journaled_otherwise(self, step, **fields) -> None:
        """The plan the step's newest attempt was journaled with is not the one its
        command builds now: these fields of its first line are other ones, each a
        value or what makes it from the one that was there."""
        path = self.journal.path(self.newest(step))
        lines = path.read_text().splitlines()
        first = json.loads(lines[0])
        for key, value in fields.items():
            first[key] = value(first.get(key)) if callable(value) else value
        path.write_text("\n".join([json.dumps(first), *lines[1:]]) + "\n")

    def journal_files(self) -> dict:
        if not self.journal.dir.is_dir():
            return {}
        return {p.name: p.read_bytes() for p in sorted(self.journal.dir.glob("*.jsonl"))}

    def states(self) -> dict:
        return {r["id"]: r["state"] for r in self.journal.all() if r}

    # -- the owner

    def sign(self, step, number=None) -> Path:
        """The owner brings back the signed order of the step's open request."""
        directory = self.generation(step, number)
        request = json.loads((directory / "request" / "request.json").read_text())
        signed = {
            "schema": "tos-owner-signed-v1",
            "operation": request["operation"],
            "order": request["order"],
            "terms": request["terms"],
            "message_boc": f"signed:{request['request_boc']}",
        }
        path = directory / "signed.json"
        path.write_text(json.dumps(signed))
        return path

    def fate(self, step, value, **fields) -> None:
        """What the owner's tool will find became of the step's open request."""
        digest = self.view(step).current.request_hash
        self.edit(lambda state: state["requests"][digest].update(fate=value, **fields))

    def land(self, step, fate="confirmed") -> None:
        """The signed order of the step's open request went out and ran, and no run
        of the coordinator has heard of it: a run was stopped right after it sent."""
        digest = self.view(step).current.request_hash

        def sent(state):
            state["requests"][digest]["fate"] = fate
            state["sent"].append(digest)

        self.edit(sent)
        self.apply()

    def finish(self, command, limit=12):
        """Run `command` again and again, as the coordinator does, with the owner
        signing each request handed over and time passing over each request that is
        not to be signed, until it returns or stops for another reason."""
        for _ in range(limit):
            try:
                return command()
            except towner.OwnerWaiting as exc:
                text = str(exc)
                if "waits for the owner's signature" in text:
                    self.sign(text.split()[0])
                elif "expired unused" not in text:
                    raise
            except lib.TestnetError as exc:
                match = re.search(r"generation \d+ of (\S+) is not to be signed or sent", str(exc))
                if not match:
                    raise
                self.fate(match.group(1), "expired")
        raise AssertionError("the command did not finish")


@pytest.fixture
def seat(boarding, tmp_path, monkeypatch):
    # Nothing of this machine's vault may reach the tool.
    monkeypatch.setenv("VAULT_URL", "file:///nowhere?master_key=never")
    return Seat(boarding, tmp_path, monkeypatch)
