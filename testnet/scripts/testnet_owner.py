"""Orders of a pool owner whose keys stay on an offline machine.

Such an owner signs every order on its own machine with the wallet's command-line
tool. This module runs the two online commands of that tool, `prepare` and
`submit`, and never the one that signs. It keeps, in the operations journal, how
far a piece of business has come and what the tool answered; whether a request
was signed, used, expired or executed is always the tool's answer, never a
conclusion drawn here.

The rules:

* An *operation* is one attempt at a piece of business, under one name, which is
  also the tool's `--operation`. Under that name the tool may be asked for several
  requests one after the other, the *generations*: each has a directory of its own,
  owner-requests/<operation>/g<N>/, which is never changed or removed. The next
  generation exists only after the tool has proven the one before expired. The
  local clock decides nothing.
* Every run looks first at what became of the open generation, with a `submit`
  that sends nothing, and only then, when something would be sent or prepared,
  asks the caller's business check. A check never stands between a run and the
  result of a message that is already out.
* Every `submit` names the request hash of the generation it is for, and its
  result line is accepted only when it names this operation and that hash.
* Results: confirmed settles; failed fails (a person may `retry`, under a new
  name); expired closes the generation and the same name is prepared again; open
  means the request may be sent; anything else leaves the journal as it is and is
  never taken for success.
* While one operation of a wallet is unfinished, no other of that wallet is
  planned or prepared (the fence). It reads the journal only.
* A request whose place in the wallet's sequence is not the one after the last
  order recorded here is not handed to the owner: something used the wallet
  without this journal. A person records what was seen (`seen`), with a reason.
* When the wallet's authority changed under an open generation, the tool cannot
  tell whether the request ran before the change. Only then may a person close the
  operation (`close`), with the evidence of a look at the wallet's whole history.
"""

from __future__ import annotations

import base64
import contextlib
import ctypes
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

import testnet_lib as lib
import testnet_ops as ops

REQUESTS_DIR = "owner-requests"
SEEN_DIR = "owner-seen"
REQUEST_DIR = "request"
REQUEST_FILE = "request.json"
SIGNED_FILE = "signed.json"
REQUEST_SCHEMA = "tos-owner-request-v1"
# The tool's limit on an operation name; a longer one is refused when it is
# planned, never shortened.
TOOL_NAME = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
HASH = re.compile(r"^[0-9a-f]{64}$")
AMOUNT = re.compile(r"^(0|[1-9][0-9]*)$")
MAX_NANOTOS = 2**64 - 1
# What the tool attaches to a withdrawal and to a change of operator when it is not
# told otherwise. Nothing here passes another amount, so a request with another one
# was not made from this plan.
WITHDRAW_ATTACH_NANOTOS = 500_000_000
CHANGE_ATTACH_NANOTOS = 200_000_000
# How long the tool is given: an observation looks once; a sending run waits for
# the result as long as the tool does by default, and a little more.
OBSERVE_TIMEOUT = 180
SEND_TIMEOUT = 420
PREPARE_TIMEOUT = 300

# order -> (its key in a request file, the journal kind, the arguments of its plan,
# the amounts a confirmed result carries).
ORDERS: dict[str, tuple[str, str, tuple[str, ...], tuple[str, ...]]] = {
    "deploy-pool": (
        "deploy_pool",
        "owner-deploy-pool",
        ("pool", "amount_nanotos"),
        ("requested_nanotos", "credited_nanotos"),
    ),
    "deposit": (
        "deposit",
        "principal",
        ("pool", "amount_nanotos"),
        ("requested_nanotos", "credited_nanotos"),
    ),
    "withdraw": (
        "withdraw",
        "withdraw",
        ("pool", "amount_nanotos"),
        ("requested_nanotos", "pool_paid_nanotos", "arrived_nanotos"),
    ),
    "change-operator": ("change_operator", "change-validator", ("pool", "new_operator"), ()),
    "transfer": (
        "transfer",
        "owner-fund",
        ("to", "amount_nanotos"),
        ("requested_nanotos", "credited_nanotos"),
    ),
}
POOL_ORDERS = ("deploy-pool", "deposit", "withdraw", "change-operator")
# What a plan consists of, and all that a new attempt takes over from the one
# before: nothing of a request, a deadline, a place in the wallet's sequence, a
# message or a result.
PLAN_FIELDS = (
    "kind",
    "wallet",
    "destination",
    "name",
    "signer",
    "owner_wallet",
    "order",
    "order_args",
    "intent",
    "value",
)
REQUIRED_PLAN_FIELDS = (
    "kind",
    "wallet",
    "destination",
    "name",
    "signer",
    "owner_wallet",
    "order",
    "order_args",
)
OPEN_STATES = ("prepared", "broadcast")
CLOSED_MANUAL = "closed-manual"
FINISHED_STATES = ("settled", "failed", CLOSED_MANUAL)
# The results of the tool that are acted on. Every other value, also one a later
# version of the tool may add, leaves the journal as it is.
RESULTS = ("confirmed", "failed", "expired", "open", "unknown")
CRASH_POINTS = (
    "planned",
    "prepare",
    "request",
    "prepared",
    "close",
    "closed",
    "send",
    "broadcast",
    "sent",
    "settle",
    "settled",
)


class OwnerWaiting(ops.OperationRefused):
    """Nothing is wrong and nothing more can be done now: the owner has to sign, or
    the tool cannot say yet what became of the request. Run the command again."""


class Generation(NamedTuple):
    number: int
    request_hash: str
    line: dict


class View(NamedTuple):
    """One operation as its journal lines tell it."""

    op_id: str
    plan: dict
    state: str
    closed: list[dict]
    current: Generation | None
    last: dict


def check_name(op_id: str) -> str:
    """An operation id that the tool takes as an operation name, or a refusal."""
    if not ops.SAFE_ID.match(op_id) or not TOOL_NAME.match(op_id):
        raise ops.OperationRefused(
            f"{op_id!r} ({len(op_id)} characters) is not a name the owner's tool takes: at "
            "most 64 letters, digits, dots, underscores and dashes; nothing was recorded"
        )
    return op_id


def check_plan(plan: dict) -> dict:
    """A plan of one order, complete and of a known shape, or a refusal."""
    unknown = sorted(set(plan) - set(PLAN_FIELDS))
    missing = sorted(k for k in REQUIRED_PLAN_FIELDS if plan.get(k) is None)
    if unknown or missing:
        raise ops.OperationRefused(
            f"not a plan of an owner's order: unknown fields {unknown}, missing {missing}"
        )
    if plan["signer"] != ops.OFFLINE_SIGNER:
        raise ops.OperationRefused(f"an owner's order is signed by {ops.OFFLINE_SIGNER}")
    order, args = plan["order"], plan["order_args"]
    if order not in ORDERS:
        raise ops.OperationRefused(f"not an order of a pool owner: {order!r}")
    _, kind, names, _ = ORDERS[order]
    if plan["kind"] != kind:
        raise ops.OperationRefused(f"the order {order} is journaled as {kind}, not {plan['kind']}")
    if not isinstance(args, dict) or sorted(args) != sorted(names):
        raise ops.OperationRefused(f"the order {order} takes exactly {list(names)}")
    wallet, destination = str(plan["wallet"]), str(plan["destination"])
    if not re.match(r"^0:[0-9a-f]{64}$", wallet):
        raise ops.OperationRefused(f"an offline owner's wallet is in workchain 0, not {wallet}")
    if "amount_nanotos" in args:
        amount = args["amount_nanotos"]
        if isinstance(amount, bool) or not isinstance(amount, int) or not 0 < amount <= MAX_NANOTOS:
            raise ops.OperationRefused(f"not an amount of an order: {amount!r} nanotos")
    if order in POOL_ORDERS:
        # One owner wallet owns one pool, and its identity names it as the seat.
        if args["pool"] != plan["name"]:
            raise ops.OperationRefused(
                f"the pool of seat {plan['name']} is named {plan['name']}, not {args['pool']!r}"
            )
        if not re.match(r"^-1:[0-9a-f]{64}$", destination):
            raise ops.OperationRefused(f"a pool is in the masterchain, not {destination}")
    if order == "change-operator" and not re.match(r"^-1:[0-9a-f]{64}$", str(args["new_operator"])):
        raise ops.OperationRefused(
            f"an operator is in the masterchain, not {args['new_operator']!r}"
        )
    if order == "transfer":
        if args["to"] != destination or not re.match(r"^0:[0-9a-f]{64}$", destination):
            raise ops.OperationRefused(
                f"a transfer pays its destination, an account in workchain 0, not {args['to']!r}"
            )
        if destination == wallet:
            raise ops.OperationRefused("a transfer does not pay its own wallet")
    return plan


def expected_order(plan: dict) -> dict:
    """The order of a request file made from this plan, field for field."""
    order, args = plan["order"], plan["order_args"]
    key = ORDERS[order][0]
    if order in ("deploy-pool", "deposit"):
        body = {"pool": args["pool"], "amount_nanotos": args["amount_nanotos"]}
    elif order == "withdraw":
        body = {
            "pool": args["pool"],
            "amount_nanotos": args["amount_nanotos"],
            "attach_nanotos": WITHDRAW_ATTACH_NANOTOS,
        }
    elif order == "change-operator":
        body = {
            "pool": args["pool"],
            "new_operator": args["new_operator"],
            "attach_nanotos": CHANGE_ATTACH_NANOTOS,
        }
    else:
        body = {"recipient": args["to"], "amount_nanotos": args["amount_nanotos"]}
    return {key: body}


def order_arguments(plan: dict) -> list[str]:
    """The last part of the tool's `prepare` command line for this plan."""
    order, args = plan["order"], plan["order_args"]
    if order == "change-operator":
        return [order, "--pool", args["pool"], "--new-operator", args["new_operator"]]
    if order == "transfer":
        return [order, "--to", args["to"], "--amount-nanotos", str(args["amount_nanotos"])]
    return [order, "--pool", args["pool"], "--amount-nanotos", str(args["amount_nanotos"])]


def request_hash(request: dict) -> str:
    """The hash that names a request: the representation hash of the cell the
    request file carries, computed here from the file."""
    try:
        boc = base64.b64decode(request["request_boc"], validate=True)
        return lib.parse_boc(boc).hash().hex()
    except (KeyError, TypeError, ValueError, IndexError, lib.TestnetError) as exc:
        raise ops.OperationRefused(f"the request file carries no readable request: {exc}") from exc


def read_request(text: str, op_id: str) -> tuple[dict, str]:
    """A request file of this operation and its request hash, or a refusal. Only
    the form is checked here, and that the file is of this operation."""
    try:
        request = json.loads(text)
    except ValueError as exc:
        raise ops.OperationRefused("the request file is not JSON") from exc
    keys = ["checkpoint", "operation", "order", "request_boc", "schema", "terms"]
    if not isinstance(request, dict) or sorted(request) != keys:
        raise ops.OperationRefused(f"the request file does not have exactly the fields {keys}")
    if request["schema"] != REQUEST_SCHEMA:
        raise ops.OperationRefused(f"the request file has the schema {request['schema']!r}")
    if request["operation"] != op_id:
        raise ops.OperationRefused(
            f"the request file is of the operation {request['operation']!r}, not {op_id}"
        )
    terms = request["terms"]
    term_keys = ["authority_hash", "deadline", "epoch", "nonce", "rescue"]
    if not isinstance(terms, dict) or sorted(terms) != term_keys:
        raise ops.OperationRefused(f"the request's terms are not exactly {term_keys}")
    numbers = [terms[k] for k in ("deadline", "epoch", "nonce")]
    if (
        not isinstance(terms["rescue"], bool)
        or not isinstance(terms["authority_hash"], str)
        or not HASH.match(terms["authority_hash"])
        or any(isinstance(n, bool) or not isinstance(n, int) or n < 0 for n in numbers)
    ):
        raise ops.OperationRefused("the request's terms are not of the known form")
    return request, request_hash(request)


def plan_mismatch(request: dict, plan: dict) -> str | None:
    """Why a request is not the one this plan asks for, or None."""
    if request["order"] != expected_order(plan):
        return f"its order is {json.dumps(request['order'], sort_keys=True)}, not the planned one"
    if request["terms"]["rescue"]:
        return "it asks for the rescue key's signature, which no order planned here does"
    return None


def die_with(parent: int):
    """What a started tool does before it becomes the tool: ask the system to end it
    when the process that started it dies. Only Linux offers this; elsewhere, and
    when it fails, nothing is done here and the inherited journal lock alone keeps
    every other run out while the tool lives."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        libc = ctypes.CDLL(None, use_errno=True)
    except OSError:
        return None

    def ask() -> None:
        # PR_SET_PDEATHSIG. A parent that died before this line is noticed after it.
        if libc.prctl(1, signal.SIGTERM, 0, 0, 0) == 0 and os.getppid() != parent:
            os._exit(1)

    return ask


class Tool:
    """The owner wallet's command-line tool on this machine, for one wallet: the
    executable, the wallet's public identity file and the online owner
    configuration. Only `prepare` and `submit` are ever run."""

    def __init__(
        self,
        executable: Path,
        identity: Path,
        config: Path,
        *,
        tosctl_config: Path | None = None,
        valid_for: int | None = None,
        new_ledger: bool = False,
        die_with_parent: bool = True,
        runner=subprocess.run,
    ):
        self.executable = Path(executable).resolve()
        self.identity, self.config = Path(identity).resolve(), Path(config).resolve()
        self.tosctl_config = Path(tosctl_config).resolve() if tosctl_config else None
        self.valid_for, self.new_ledger, self.runner = valid_for, new_ledger, runner
        self.die_with_parent = die_with_parent

    def sha256(self) -> str:
        if not self.executable.is_file():
            raise ops.OperationRefused(f"the owner's tool {self.executable} is not a file")
        return lib.sha256_file(self.executable)

    def files(self) -> list[str]:
        return ["--quantum-identity", str(self.identity), "--owner-config", str(self.config)]

    def call(self, argv: list[str], timeout: int, hold: int | None) -> subprocess.CompletedProcess:
        """One run of the tool. `hold` is the descriptor of the journal lock the
        caller holds: the tool inherits it, so the lock stays held until the tool has
        ended, also when this process is killed while the tool still runs. Nothing
        else can then give the operation up, call the wallet idle or start another
        run before a request or a message the tool is about to put out exists."""
        if hold is None:
            raise ops.OperationRefused(
                "the owner's tool is run only under the journal lock; nothing was run"
            )
        # The tool gets no vault and no key from this machine's environment.
        env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TMPDIR") if k in os.environ}
        if self.tosctl_config is not None:
            env["CONFIG_PATH"] = str(self.tosctl_config)
        command = [str(self.executable), "wallet", "owner", *argv]
        try:
            return self.runner(
                command,
                capture_output=True,
                text=True,
                env=env,
                timeout=timeout,
                pass_fds=(hold,),
                # A second line only: where the system offers it, the tool is ended
                # when this process dies.
                preexec_fn=die_with(os.getpid()) if self.die_with_parent else None,
            )
        except subprocess.TimeoutExpired as exc:
            raise OwnerWaiting(
                f"the owner's tool did not answer within {timeout} s ({argv[0]}); nothing was "
                "recorded from this run: run the command again"
            ) from exc
        except OSError as exc:
            raise ops.OperationRefused(f"the owner's tool cannot be run: {exc}") from exc

    def prepare(
        self, op_id: str, output: Path, plan: dict, *, hold: int | None
    ) -> subprocess.CompletedProcess:
        argv = ["prepare", *self.files(), "--operation", op_id, "--output", str(output)]
        if self.valid_for is not None:
            argv += ["--valid-for", str(self.valid_for)]
        if self.new_ledger:
            argv.append("--new-ledger")
        return self.call(argv + order_arguments(plan), PREPARE_TIMEOUT, hold)

    def submit(
        self,
        expected: str,
        *,
        signed: Path | None = None,
        request: Path | None = None,
        send: bool,
        hold: int | None,
    ) -> subprocess.CompletedProcess:
        """One `submit` for the request `expected`. Only a call with `send` may put
        a message on the network, and it needs the signed file."""
        if not HASH.match(expected) or (signed is None) == (request is None):
            raise ops.OperationRefused("a submit names one request and one file")
        if send and signed is None:
            raise ops.OperationRefused("only a signed order can be sent")
        argv = ["submit", *self.files()]
        argv += ["--signed", str(signed)] if signed is not None else ["--request", str(request)]
        argv += ["--expect-request", expected]
        if not send:
            argv.append("--no-broadcast")
        return self.call(argv, SEND_TIMEOUT if send else OBSERVE_TIMEOUT, hold)

    def sign_command(self, request: Path, signed: Path) -> str:
        """What the owner runs on the offline machine. Its two trusted files are the
        owner's own there; only the request and the output are named from here."""
        return (
            f"{self.executable.name} wallet owner sign --quantum-identity wallet-identity.json "
            f"--owner-config owner-offline.json --request {request} --output {signed}"
        )


class Result(NamedTuple):
    """One accepted result line of the tool and what follows from it: `outcome` is
    one of RESULTS, `authority-changed` or `unrecognised`."""

    outcome: str
    line: dict
    raw: str
    why: str


def read_result(
    done: subprocess.CompletedProcess,
    op_id: str,
    generation: Generation,
    plan: dict,
    *,
    signed: bool,
    send: bool,
) -> Result:
    """The tool's result for this operation's open generation, or a refusal that
    leaves the journal as it is: no result line, a line for another operation or
    another request, or one that contradicts itself."""
    lines = [line for line in (done.stdout or "").splitlines() if line.strip()]
    if len(lines) != 1:
        tail = " ".join((done.stderr or "").split())[-300:]
        # Only a look is known to have sent nothing. A sending run may have put the
        # message out before it stopped.
        after = (
            f"whether the message was sent is unknown: generation {generation.number} stays "
            "open and is looked at again by running this command again; nothing was recorded "
            "by this run"
            if send
            else "nothing was sent or recorded by this run"
        )
        raise ops.OperationRefused(
            f"the owner's tool gave no result for {op_id} (exit status {done.returncode}): "
            f"{tail}; {after}"
        )
    raw = lines[0]
    try:
        line = json.loads(raw)
    except ValueError as exc:
        raise ops.OperationRefused(
            f"the result of the owner's tool for {op_id} is not JSON; nothing was recorded"
        ) from exc
    if not isinstance(line, dict):
        raise ops.OperationRefused(f"the result of the owner's tool for {op_id} is not an object")
    # Before anything else is read from it: it is this operation's, and this request's.
    if line.get("operation") != op_id:
        raise ops.OperationRefused(
            f"the result is of the operation {line.get('operation')!r}, not {op_id}; nothing was "
            "recorded"
        )
    if line.get("request_hash") != generation.request_hash:
        raise ops.OperationRefused(
            f"the result is of the request {line.get('request_hash')!r}, not generation "
            f"{generation.number} of {op_id} ({generation.request_hash}); nothing was recorded"
        )
    order = requested_order(generation) or plan["order"]
    if line.get("order") != order:
        raise ops.OperationRefused(
            f"the result is of the order {line.get('order')!r}, not {order}; nothing was recorded"
        )
    changed = line.get("authority_changed", "")
    if changed is not None and not isinstance(changed, bool):
        raise ops.OperationRefused(
            f"the result for {op_id} does not say whether the wallet's authority changed; "
            "nothing was recorded"
        )
    message = line.get("message_hash")
    if (signed and not (isinstance(message, str) and HASH.match(message))) or (
        not signed and message is not None
    ):
        raise ops.OperationRefused(
            f"the result for {op_id} names the message {message!r}, which a run "
            f"{'with' if signed else 'without'} the signed order does not; nothing was recorded"
        )
    result = line.get("result")
    if (done.returncode == 0) != (result == "confirmed"):
        raise ops.OperationRefused(
            f"the owner's tool answered {result!r} with exit status {done.returncode} for "
            f"{op_id}; nothing was recorded"
        )
    if result not in RESULTS:
        return Result("unrecognised", line, raw, f"the result {result!r} is not acted on here")
    if result == "unknown":
        return Result("authority-changed" if changed is True else "unknown", line, raw, "")
    if result in ("open", "expired") and changed is True:
        return Result(
            "unrecognised", line, raw, f"{result} under a changed authority contradicts itself"
        )
    if result == "open" and send:
        return Result("unrecognised", line, raw, "a sending run does not answer open")
    if result == "confirmed":
        why = amounts_mismatch(line, plan)
        if order != plan["order"]:
            why = f"the order {order} ran, which is not the planned {plan['order']}"
        if why:
            return Result("unrecognised", line, raw, why)
    return Result(result, line, raw, "")


def requested_order(generation: Generation) -> str | None:
    """The order of the generation's journaled request, by the name a result line
    gives it. It is the plan's unless the request was withheld for not being so;
    such a request is still looked at under its own order, to see it expire."""
    text = generation.line.get("request_json")
    if text is None:
        return None
    key = next(iter(json.loads(text)["order"]), None)
    names = {entry[0]: name for name, entry in ORDERS.items()}
    return names.get(key, str(key).replace("_", "-"))


def amounts_mismatch(line: dict, plan: dict) -> str | None:
    """Why a confirmed result's amounts are not those of this plan's order."""
    for key in ORDERS[plan["order"]][3]:
        value = line.get(key)
        if not isinstance(value, str) or not AMOUNT.match(value):
            return f"confirmed without the amount {key}"
    requested = plan["order_args"].get("amount_nanotos")
    if requested is not None and line["requested_nanotos"] != str(requested):
        return f"confirmed for {line['requested_nanotos']} nanotos, not the planned {requested}"
    return None


class OwnerOrders:
    """The journal and request directories of one ceremony's offline owners."""

    def __init__(self, ceremony: Path, notify=print):
        self.ceremony = Path(ceremony)
        self.journal = ops.Journal(ceremony)
        self.notify = notify

    # -- reading the journal

    def view(self, op_id: str, lines: list[dict] | None = None) -> View | None:
        """An operation as its lines tell it, or None when it has none. Lines that do
        not follow one another as this module writes them are refused."""
        lines = self.journal.lines(op_id) if lines is None else lines
        if not lines:
            return None
        plan = {k: v for k, v in lines[0].items() if k in PLAN_FIELDS}
        closed = [line for line in lines if "closed_generation" in line]
        numbers = [line["closed_generation"] for line in closed]
        state = lines[-1]["state"]
        current = None
        prepared = [line for line in lines if line["state"] == "prepared"]
        broken = (
            lines[0]["state"] != "planned"
            or plan.get("signer") != ops.OFFLINE_SIGNER
            or numbers != list(range(1, len(numbers) + 1))
            or state not in ("planned", *OPEN_STATES, *FINISHED_STATES)
        )
        if not broken and (state in OPEN_STATES or state in FINISHED_STATES) and prepared:
            newest = prepared[-1]
            if state in OPEN_STATES and newest.get("generation") != len(numbers) + 1:
                broken = True
            elif isinstance(newest.get("request_hash"), str):
                current = Generation(newest["generation"], newest["request_hash"], newest)
        if state in OPEN_STATES and current is None:
            broken = True
        if broken:
            raise ops.OperationRefused(
                f"operation {op_id} is not a journal record of an offline owner's order as it "
                "is written here; reconcile it by hand"
            )
        return View(op_id, plan, state, closed, current, lines[-1])

    def records(self, wallet: str) -> list[dict]:
        return self.journal.for_wallet(wallet)

    def open_generations(self, wallet: str) -> list[dict]:
        """Every operation of the wallet that is not finished: what must be finished,
        or proven expired and given up, before the wallet's authority is changed.
        Call it with the journal lock held.

        A request is out for a prepared or broadcast operation. A planned one counts
        as well: the tool may have written its next request in a run that stopped
        before the journal line (`request_published`), and that request may be in
        the owner's hands; and without one, the next run would write it."""
        found = []
        for record in self.records(wallet):
            state = record.get("state")
            if state in FINISHED_STATES:
                continue
            row = {"id": record["id"], "state": state, "kind": record.get("kind")}
            if state in OPEN_STATES:
                for key in ("generation", "request_hash", "deadline", "directory"):
                    row[key] = record.get(key)
            elif record.get("signer") == ops.OFFLINE_SIGNER:
                number, directory = self.next_generation(record["id"])
                row["generation"] = number
                row["directory"] = self.relative(directory)
                row["request_published"] = self.published(directory)
            found.append(row)
        return found

    def next_generation(self, op_id: str) -> tuple[int, Path]:
        """The number and directory of the generation a planned operation gets next."""
        view = self.view(op_id)
        number = len(view.closed) + 1
        return number, self.generation_dir(op_id, number)

    @staticmethod
    def published(directory: Path) -> bool:
        """Whether the tool wrote a request into this generation's directory."""
        return os.path.lexists(directory / REQUEST_DIR)

    @staticmethod
    def holds_something(directory: Path) -> bool:
        """Whether a generation's directory holds anything at all: a request, or
        what a preparation that did not finish left there."""
        return os.path.lexists(directory) and (
            directory.is_symlink() or not directory.is_dir() or any(directory.iterdir())
        )

    def standing(self, step: str, wallet: str) -> str | None:
        """Why a run of `step` for `wallet` would not go on to prepare a request now,
        or None when it would. `step` resolves to its newest attempt, as in run. It
        reads the journal and the request directories and changes nothing; call it
        with the journal lock held.

        It answers for what can be known without asking the owner's tool. An
        operation with a request out is always a reason: whether that request is
        signed, withheld, expired or used is for the operation's own command to
        find out. So is a planned operation whose next generation holds anything:
        a request the journal does not know is recorded as withheld by the next
        run and is not handed over or sent before its expiry is proven."""
        op_id = check_name(self.journal.newest(step))
        view = self.view(op_id)
        if view is not None:
            if view.state != "planned":
                return (
                    f"operation {op_id} is {view.state}: its own command says what became of "
                    "its request"
                )
            number, directory = self.next_generation(op_id)
            if self.holds_something(directory):
                return (
                    f"{directory} holds something the journal does not know: a request {number} "
                    f"of {op_id} that the next run records and does not hand over or send, "
                    "or what a preparation that did not finish left there"
                )
        try:
            self.fence(wallet, op_id)
        except ops.OperationRefused as exc:
            return str(exc)
        return None

    def fence(self, wallet: str, op_id: str) -> None:
        """Refuse while another operation of the wallet is unfinished: planned, or
        with a request out. Reads the journal only."""
        for record in self.records(wallet):
            if record["id"] != op_id and record.get("state") not in FINISHED_STATES:
                raise ops.OperationRefused(
                    f"operation {record['id']} of {wallet} is unfinished ({record.get('state')}); "
                    f"finish it first, by running its own command again: nothing was prepared "
                    f"for {op_id}"
                )

    # -- the wallet's sequence

    def seen_path(self, wallet: str) -> Path:
        return self.ceremony / SEEN_DIR / f"{wallet.replace(':', '_')}.jsonl"

    def seen_entries(self, wallet: str) -> list[dict]:
        path = self.seen_path(wallet)
        if not path.is_file():
            return []
        text = path.read_text()
        if text and not text.endswith("\n"):
            raise ops.OperationRefused(f"{path} ends in a torn line; reconcile it by hand")
        return [json.loads(line) for line in text.splitlines() if line]

    def used_positions(self, wallet: str) -> list[tuple[str, int, int, str]]:
        """(operation, epoch, nonce, authority hash) of every request of the wallet
        that the journal knows as used: settled or failed."""
        used = []
        for record in self.records(wallet):
            if record.get("state") not in ("settled", "failed"):
                continue
            view = self.view(record["id"])
            terms = view.current.line if view and view.current else {}
            if (
                view is None
                or view.current is None
                or view.current.number != view.last.get("generation")
            ):
                raise ops.OperationRefused(
                    f"operation {record['id']} of {wallet} is finished without the request it "
                    "ran; its place in the wallet's sequence is unknown: reconcile it by hand"
                )
            used.append((record["id"], terms["epoch"], terms["nonce"], terms["authority_hash"]))
        return used

    def expected_position(self, wallet: str) -> tuple[int, int, str | None]:
        """Where the wallet's next request must stand: (epoch, nonce, authority hash).

        One past the newest request the journal knows as used; or, when a person
        recorded a position since (`seen`), that one and whatever was used after
        it. A wallet the journal knows nothing of starts at its first request."""
        entries = self.seen_entries(wallet)
        seen = entries[-1] if entries else None
        skip = set(seen["after"]) if seen else set()
        candidates = [
            (epoch, nonce + 1, authority)
            for op_id, epoch, nonce, authority in self.used_positions(wallet)
            if op_id not in skip
        ]
        if seen:
            candidates.append((seen["epoch"], seen["nonce"], seen["authority_hash"]))
        if not candidates:
            return (0, 0, None)
        return max(candidates, key=lambda c: (c[0], c[1]))

    def out_of_sequence(self, wallet: str, generation: Generation) -> str | None:
        """Why this generation's request does not stand where the journal expects the
        wallet's next request, or None."""
        line = generation.line
        epoch, nonce, authority = self.expected_position(wallet)
        got = (line["epoch"], line["nonce"])
        if got != (epoch, nonce) or (authority is not None and line["authority_hash"] != authority):
            return (
                f"the request stands at epoch {got[0]}, nonce {got[1]} of the wallet's daily "
                f"key (authority {line['authority_hash']}), but the journal expects epoch "
                f"{epoch}, nonce {nonce}"
                + (f" (authority {authority})" if authority else "")
                + ": the wallet was used without this journal"
            )
        return None

    def require_sequence(self, wallet: str, op_id: str, generation: Generation) -> None:
        why = self.out_of_sequence(wallet, generation)
        if why:
            raise ops.OperationRefused(
                f"generation {generation.number} of {op_id} is not handed to the owner: {why}. "
                "A person finds out what used the wallet, then records it with `owner-seen "
                "--owner-wallet NAME --reason ...`; nothing was sent"
            )

    def seen(self, wallet: str, reason: str, confirm) -> dict:
        """A person records that the wallet was used outside this journal: the place
        of its one prepared, unsent request becomes where its sequence goes on.
        Changes no operation."""
        if not reason.strip():
            raise ops.OperationRefused("owner-seen needs a reason")
        with self.journal.lock(wallet):
            held = []
            for record in self.records(wallet):
                view = self.view(record["id"]) if record.get("state") == "prepared" else None
                if view is not None and self.out_of_sequence(wallet, view.current):
                    held.append(view)
            if len(held) != 1:
                raise ops.OperationRefused(
                    f"{wallet} has no prepared request that stands out of sequence; there is "
                    "nothing to record"
                )
            view = held[0]
            line = view.current.line
            entry = {
                "wallet": wallet,
                "epoch": line["epoch"],
                "nonce": line["nonce"],
                "authority_hash": line["authority_hash"],
                "operation": view.op_id,
                "generation": view.current.number,
                "request_hash": view.current.request_hash,
                "expected_before": list(self.expected_position(wallet)),
                "after": sorted(op_id for op_id, *_ in self.used_positions(wallet)),
                "reason": reason,
                "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            confirm(
                f"Record that {wallet} was used outside the journal and goes on at epoch "
                f"{entry['epoch']}, nonce {entry['nonce']}? Type the operation id "
                f"{view.op_id} to confirm: ",
                view.op_id,
            )
            lib.private_dir(self.ceremony / SEEN_DIR)
            ops.append_line(self.seen_path(wallet), entry)
            return entry

    # -- directories

    def generation_dir(self, op_id: str, number: int) -> Path:
        return self.ceremony / REQUESTS_DIR / check_name(op_id) / f"g{number}"

    def relative(self, path: Path) -> str:
        return str(path.relative_to(self.ceremony))

    def signed_file(self, op_id: str, generation: Generation) -> Path | None:
        """The signed order a person placed in the generation's directory, if any."""
        path = self.generation_dir(op_id, generation.number) / SIGNED_FILE
        if not os.path.lexists(path):
            return None
        if path.is_symlink() or not path.is_file():
            raise ops.OperationRefused(f"{path} is not a regular file; nothing was sent")
        return path

    @contextlib.contextmanager
    def request_source(self, op_id: str, generation: Generation):
        """A directory with this generation's request file, for a look without the
        signed order: the one the tool wrote while its request file is still the one
        journaled, otherwise a copy rebuilt from the journal, which holds nothing
        else and is removed afterwards."""
        text = generation.line["request_json"]
        directory = self.generation_dir(op_id, generation.number) / REQUEST_DIR
        path = directory / REQUEST_FILE
        if path.is_file() and not path.is_symlink() and path.read_text() == text:
            yield directory
            return
        with tempfile.TemporaryDirectory(prefix="owner-request-") as rebuilt:
            (Path(rebuilt) / REQUEST_FILE).write_text(text)
            yield Path(rebuilt)

    # -- one run

    def run(
        self, step: str, plan: dict, tool: Tool, business=None, observe=None, settles=None
    ) -> dict:
        """Take one operation as far as it goes now. Returns its record when it is
        settled; raises OwnerWaiting when the owner or the chain has the next move,
        and a refusal otherwise.

        `step` resolves to its newest attempt. `business()` is the caller's check of
        what the order may spend; it is asked when the operation is planned, before
        a request is prepared and before a signed order is sent, and never before a
        look at what became of a request. `settles(line)` is the caller's own reading
        of a confirmed result line against the plan and the target: it returns why
        the operation is not done by it, or None; with a reason the operation stays
        open and is never taken for settled. `observe()` returns what the caller read
        of the target for the record of a finished operation; it decides nothing."""
        check_plan(plan)
        wallet = plan["wallet"]
        with self.journal.lock(wallet):
            op_id = check_name(self.journal.newest(step))
            view, checked = self.view(op_id), False
            if view is None:
                self.fence(wallet, op_id)
                if business:
                    business()
                checked = True
                self.journal.append(op_id, dict(plan, state="planned"))
                ops.crash_point(op_id, "planned")
                view = self.view(op_id)
            if view.plan != plan:
                differing = sorted(
                    k for k in set(view.plan) | set(plan) if view.plan.get(k) != plan.get(k)
                )
                raise ops.OperationRefused(
                    f"operation {op_id} exists with another plan (differing: {differing}); "
                    "nothing was prepared or sent"
                )
            if view.state == "settled":
                return self.journal.record(op_id)
            if view.state == "failed":
                raise ops.OperationRefused(
                    f"operation {op_id} failed: the wallet used its request. A person may start "
                    f"another attempt, under a new name, with `retry --step {step}`"
                )
            if view.state == CLOSED_MANUAL:
                raise ops.OperationRefused(
                    f"operation {op_id} was closed by a person as not executed; this name is "
                    f"never prepared again. Another attempt needs `retry --step {step}`"
                )
            if view.state in OPEN_STATES:
                return self.reconcile(view, tool, business, observe, settles)
            return self.prepare(view, tool, business, checked)

    def prepare(self, view: View, tool: Tool, business, checked: bool) -> dict:
        """The next generation of an operation that has none open."""
        op_id, plan, wallet = view.op_id, view.plan, view.plan["wallet"]
        number = len(view.closed) + 1
        directory = self.generation_dir(op_id, number)
        request_dir = directory / REQUEST_DIR
        withheld = None
        if self.published(directory):
            # A run stopped between the tool's answer and the journal line. The
            # request may be in the owner's hands: it is recorded whatever the
            # business check would say now.
            done = None
            if view.plan["order"] in POOL_ORDERS:
                withheld = (
                    "the tool's own statement of the pool was lost with the run that "
                    "prepared the request"
                )
        else:
            self.fence(wallet, op_id)
            if business and not checked:
                business()
            for path in (self.ceremony / REQUESTS_DIR, directory.parent, directory):
                lib.private_dir(path)
            ops.crash_point(op_id, "prepare")
            done = tool.prepare(op_id, request_dir, plan, hold=self.journal.lock_fd)
            ops.crash_point(op_id, "request")
            if not os.path.lexists(request_dir):
                tail = " ".join((done.stderr or "").split())[-300:]
                raise ops.OperationRefused(
                    f"the owner's tool prepared no request for {op_id} (exit status "
                    f"{done.returncode}): {tail}; nothing was recorded"
                )
        path = request_dir / REQUEST_FILE
        if request_dir.is_symlink() or path.is_symlink() or not path.is_file():
            raise ops.OperationRefused(
                f"{request_dir} is not a request directory of the owner's tool; it is not "
                "handed to the owner: a person looks at it"
            )
        text = path.read_text()
        request, digest = read_request(text, op_id)
        terms = request["terms"]
        withheld = plan_mismatch(request, plan) or withheld
        if done is not None and withheld is None:
            withheld = prepare_output_mismatch(done, plan, digest, terms["deadline"])
        entry = {
            "state": "prepared",
            "generation": number,
            "request_hash": digest,
            "directory": self.relative(directory),
            "deadline": terms["deadline"],
            "epoch": terms["epoch"],
            "nonce": terms["nonce"],
            "rescue": terms["rescue"],
            "authority_hash": terms["authority_hash"],
            "tool_sha256": tool.sha256(),
            "request_json": text,
        }
        if withheld:
            entry["withheld"] = withheld
        self.journal.append(op_id, entry)
        ops.crash_point(op_id, "prepared")
        generation = Generation(number, digest, entry)
        self.hand_over(op_id, wallet, generation, tool)
        raise AssertionError("unreachable")

    def hand_over(self, op_id: str, wallet: str, generation: Generation, tool: Tool) -> None:
        """Tell the owner what to sign, unless the request is not to be signed."""
        self.require_signable(op_id, generation)
        self.require_sequence(wallet, op_id, generation)
        directory = self.generation_dir(op_id, generation.number)
        command = tool.sign_command(directory / REQUEST_DIR, directory / SIGNED_FILE)
        self.notify(
            f"{op_id}: generation {generation.number}, request {generation.request_hash}, "
            f"deadline {generation.line['deadline']}.\n"
            f"The owner carries {directory / REQUEST_DIR} to the offline machine and runs "
            f"there:\n  {command}\n"
            f"then the signed order is placed at {directory / SIGNED_FILE} and this command "
            "is run again."
        )
        raise OwnerWaiting(f"{op_id} waits for the owner's signature")

    def require_signable(self, op_id: str, generation: Generation) -> None:
        why = generation.line.get("withheld")
        if why:
            raise ops.OperationRefused(
                f"generation {generation.number} of {op_id} is not to be signed or sent: {why}. "
                "It stays open until the owner's tool proves it expired; run this command "
                "again after its deadline"
            )

    def observation(self, view: View, tool: Tool) -> tuple[Result, Path | None]:
        """One look at the open generation that sends nothing: with the signed order
        when a person placed it, otherwise with the request file."""
        op_id, generation = view.op_id, view.current
        signed = self.signed_file(op_id, generation)
        if signed is not None:
            done = tool.submit(
                generation.request_hash, signed=signed, send=False, hold=self.journal.lock_fd
            )
        else:
            with self.request_source(op_id, generation) as directory:
                done = tool.submit(
                    generation.request_hash,
                    request=directory,
                    send=False,
                    hold=self.journal.lock_fd,
                )
        result = read_result(
            done, op_id, generation, view.plan, signed=signed is not None, send=False
        )
        return result, signed

    def reconcile(self, view: View, tool: Tool, business, observe, settles=None) -> dict:
        """What became of the open generation; then, only when the request is unused
        and its signed order is here, the business check and the sending run."""
        op_id, generation, wallet = view.op_id, view.current, view.plan["wallet"]
        result, signed = self.observation(view, tool)
        if result.outcome != "open":
            return self.record_result(view, result, observe, sent=False, settles=settles)
        if signed is None:
            self.hand_over(op_id, wallet, generation, tool)
        self.require_signable(op_id, generation)
        self.require_sequence(wallet, op_id, generation)
        if business:
            business()
        ops.crash_point(op_id, "send")
        self.journal.append(
            op_id,
            {
                "state": "broadcast",
                "generation": generation.number,
                "request_hash": generation.request_hash,
                "tool_sha256": tool.sha256(),
            },
        )
        ops.crash_point(op_id, "broadcast")
        done = tool.submit(
            generation.request_hash, signed=signed, send=True, hold=self.journal.lock_fd
        )
        ops.crash_point(op_id, "sent")
        result = read_result(done, op_id, generation, view.plan, signed=True, send=True)
        return self.record_result(view, result, observe, sent=True, settles=settles)

    def record_result(
        self, view: View, result: Result, observe, *, sent: bool, settles=None
    ) -> dict:
        """The journal transition of one accepted result, or none."""
        op_id, generation = view.op_id, view.current
        if result.outcome == "confirmed" and settles is not None:
            # The tool's confirmation alone does not finish the operation: the
            # caller's own reading of its amounts and of the target must agree.
            why = settles(result.line)
            if why:
                result = Result("unrecognised", result.line, result.raw, why)
        base = {"generation": generation.number, "request_hash": generation.request_hash}
        if result.outcome in ("confirmed", "failed"):
            state = "settled" if result.outcome == "confirmed" else "failed"
            entry = dict(base, state=state, result=result.line, result_line=result.raw)
            if observe:
                entry["observed"] = observe()
            ops.crash_point(op_id, "settle")
            self.journal.append(op_id, entry)
            ops.crash_point(op_id, "settled")
            if state == "failed":
                raise ops.OperationRefused(
                    f"operation {op_id} failed: {result.line.get('detail')}. The wallet used "
                    "the request; a person may start another attempt, under a new name, with "
                    "`retry`"
                )
            return self.journal.record(op_id)
        if result.outcome == "expired":
            ops.crash_point(op_id, "close")
            self.journal.append(
                op_id,
                {
                    "state": "planned",
                    "closed_generation": generation.number,
                    "closed_request_hash": generation.request_hash,
                    "closed_result": result.line,
                    "closed_result_line": result.raw,
                },
            )
            ops.crash_point(op_id, "closed")
            raise OwnerWaiting(
                f"generation {generation.number} of {op_id} expired unused "
                f"({result.line.get('detail')}); run this command again to prepare the next "
                "one under the same name"
            )
        if sent:
            # The message may be out; what the tool said about it is kept.
            self.journal.append(
                op_id,
                dict(
                    base,
                    state="broadcast",
                    message_hash=result.line.get("message_hash"),
                    result=result.line,
                    result_line=result.raw,
                ),
            )
        if result.outcome == "unknown":
            raise OwnerWaiting(
                f"the owner's tool cannot say yet what became of generation {generation.number} "
                f"of {op_id} ({result.line.get('detail')}); run this command again. Never "
                "prepare this business under another name"
            )
        if result.outcome == "authority-changed":
            raise ops.OperationRefused(
                f"the wallet's authority changed while generation {generation.number} of "
                f"{op_id} was open, and the owner's tool cannot tell whether the request ran "
                "before that. Running this command again will not change it; nothing is "
                "prepared or renamed. Only the owner can decide, from the wallet's whole "
                "history: see `owner-close`"
            )
        raise ops.OperationRefused(
            f"operation {op_id} stays as it is: {result.why} ({result.raw[:300]}); a person "
            "looks at it"
        )

    # -- a person's commands

    def close(self, op_id: str, tool: Tool, verdict: dict, confirm, observe=None) -> dict:
        """The owner's own judgement of a request that the wallet's changed authority
        made undecidable, recorded with its evidence. For nothing else: the record
        must be an offline owner's with a generation open, and a look made now must
        answer unknown under a changed authority."""
        verdict = check_verdict(verdict)
        with self.journal.lock():
            record = self.journal.record(op_id)
            if record is None:
                raise ops.OperationRefused(f"no operation {op_id}")
            if record.get("signer") != ops.OFFLINE_SIGNER:
                raise ops.OperationRefused(
                    f"operation {op_id} is not an offline owner's order; owner-close is for "
                    "nothing else"
                )
            view = self.view(op_id)
            if view.state == "planned":
                _, directory = self.next_generation(op_id)
                if os.path.lexists(directory / REQUEST_DIR):
                    raise ops.OperationRefused(
                        f"operation {op_id} has a request at {directory / REQUEST_DIR} that "
                        "is not in the journal yet; run the operation's own command again "
                        "so that it is recorded, then decide"
                    )
            if view.state not in OPEN_STATES:
                raise ops.OperationRefused(
                    f"operation {op_id} is {view.state}: it has no open request to close"
                )
            result, _ = self.observation(view, tool)
            if result.outcome != "authority-changed":
                raise ops.OperationRefused(
                    f"the owner's tool answers {result.line.get('result')!r} with "
                    f"authority_changed {result.line.get('authority_changed')!r} for {op_id}: "
                    "only a request left undecidable by a changed authority is closed by a "
                    "person; run the operation's own command again"
                )
            confirm(
                f"Close {op_id} (generation {view.current.number}, request "
                f"{view.current.request_hash}) as {verdict['verdict']}, decided by "
                f"{verdict['decided_by']}? The tool cannot check this. Type the operation id "
                "to confirm: ",
                op_id,
            )
            entry = {
                "state": "settled" if verdict["verdict"] == "executed" else CLOSED_MANUAL,
                "by": "owner-close",
                "generation": view.current.number,
                "request_hash": view.current.request_hash,
                "manual": dict(
                    verdict, decided_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                ),
                "result": result.line,
                "result_line": result.raw,
            }
            if observe:
                entry["observed"] = observe()
            ops.crash_point(op_id, "settle")
            self.journal.append(op_id, entry)
            ops.crash_point(op_id, "settled")
            return self.journal.record(op_id)

    def abandon(self, op_id: str, reason: str, decided_by: str, confirm) -> dict:
        """A person gives up a planned operation of which no request can run any more:
        every request the tool ever wrote for it is journaled as proven expired (or
        there never was one), and nothing of a next one is on disk. Its name is never
        prepared again. Not for an operation with a request open, nor while the
        directory of its next generation holds anything: that may be a request the
        journal does not know yet."""
        for what, value in (("a reason", reason), ("who decided", decided_by)):
            if not isinstance(value, str) or not value.strip():
                raise ops.OperationRefused(f"giving up an operation needs {what}")
        with self.journal.lock():
            lines = self.journal.lines(op_id)
            view = self.view(op_id, lines)
            if view is None:
                raise ops.OperationRefused(f"no operation {op_id}")
            prepared = [line for line in lines if line["state"] == "prepared"]
            if view.state != "planned" or len(prepared) != len(view.closed):
                raise ops.OperationRefused(
                    f"operation {op_id} is {view.state} with {len(prepared)} request(s) written "
                    f"and {len(view.closed)} proven expired: only a planned operation whose "
                    "every request is proven expired is given up. Run its own command again"
                )
            number, directory = self.next_generation(op_id)
            if self.holds_something(directory):
                raise ops.OperationRefused(
                    f"{directory} holds something: the owner's tool may have written request "
                    f"{number} of {op_id}, and it may be in the owner's hands. Run the "
                    "operation's own command again so that it is recorded"
                )
            confirm(
                f"Give up {op_id} ({len(view.closed)} request(s), all proven expired), decided "
                f"by {decided_by}? Its name is never prepared again. Type the operation id to "
                "confirm: ",
                op_id,
            )
            self.journal.append(
                op_id,
                {
                    "state": CLOSED_MANUAL,
                    "by": "owner-abandon",
                    "expired_generations": len(view.closed),
                    "decided_by": decided_by,
                    "reason": reason,
                    "decided_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                },
            )
            return self.journal.record(op_id)

    def retry(self, step: str, reason: str) -> dict:
        """A new attempt, under a new name, of a step whose newest attempt failed or
        was closed by a person as not executed. It takes over the plan and nothing
        else, and starts with its first generation."""
        if not reason.strip():
            raise ops.OperationRefused("a retry needs a reason")
        with self.journal.lock():
            attempts = self.journal.attempts(step)
            if not attempts:
                raise ops.OperationRefused(f"step {step} has no attempt")
            n, newest = attempts[-1]
            view = self.view(newest)
            if view.state not in ("failed", CLOSED_MANUAL):
                raise ops.OperationRefused(
                    f"the newest attempt {newest} is {view.state}; only a failed one, or one a "
                    "person closed as not executed, is retried"
                )
            successor = check_name(ops.attempt_id(step, n + 1))
            plan = {k: v for k, v in self.journal.lines(newest)[0].items() if k in PLAN_FIELDS}
            self.journal.append(
                successor,
                dict(check_plan(plan), state="planned", predecessor=newest, reason=reason),
            )
            return self.journal.record(successor)


def prepare_output_mismatch(
    done: subprocess.CompletedProcess, plan: dict, digest: str, deadline: int
) -> str | None:
    """Why what `prepare` printed does not fit the request it wrote and the plan:
    the pool it computed, the request hash, the deadline. Lines it prints beyond
    these are not read."""
    said: dict[str, list[str]] = {}
    for line in (done.stdout or "").splitlines():
        word, _, rest = line.partition(" ")
        if word in ("pool", "request_hash", "deadline"):
            said.setdefault(word, []).append(rest.strip())
    if done.returncode != 0:
        return f"the tool ended with exit status {done.returncode} after writing the request"
    if said.get("request_hash") != [digest]:
        return (
            f"the tool printed the request hash {said.get('request_hash')}, the file holds {digest}"
        )
    if said.get("deadline") != [str(deadline)]:
        return f"the tool printed the deadline {said.get('deadline')}, the file holds {deadline}"
    if plan["order"] in POOL_ORDERS:
        expected = [f"{plan['order_args']['pool']} {plan['destination']}"]
        if said.get("pool") != expected:
            return (
                f"the tool computed the pool {said.get('pool')}, the seat's recorded pool is "
                f"{expected[0]}"
            )
    elif "pool" in said:
        return f"the tool named a pool {said['pool']} for an order that has none"
    return None


def check_verdict(verdict: dict) -> dict:
    """The owner's judgement and its evidence, complete and of the known form."""
    common = ("verdict", "source", "decided_by", "reason")
    forms = {
        "executed": ("tx", "lt"),
        "not-executed": ("checked_from", "checked_to", "checked_count"),
    }
    kind = verdict.get("verdict")
    if kind not in forms or sorted(verdict) != sorted(common + forms[kind]):
        raise ops.OperationRefused(
            "owner-close records either --executed with the transaction and its logical "
            "time, or --not-executed with the first and last transaction looked at and "
            "their number; and always the source, who decided, and why"
        )
    for key in ("source", "decided_by", "reason"):
        if not isinstance(verdict[key], str) or not verdict[key].strip():
            raise ops.OperationRefused(f"owner-close needs {key.replace('_', ' ')}")
    for key in ("tx", "checked_from", "checked_to"):
        if key in verdict and not (isinstance(verdict[key], str) and HASH.match(verdict[key])):
            raise ops.OperationRefused(
                f"{key.replace('_', ' ')} is a transaction hash: 64 lowercase hex digits"
            )
    for key in ("lt", "checked_count"):
        value = verdict.get(key, 1)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ops.OperationRefused(f"{key.replace('_', ' ')} is a positive number")
    return dict(verdict)


def terminal_confirm(prompt: str, expected: str) -> None:
    """A person at a terminal types `expected`, or the step is refused. There is no
    option that answers in the person's place."""
    if not (sys.stdin.isatty() and sys.stderr.isatty()):
        raise ops.OperationRefused(
            "this step is a person's: it asks at a terminal and has no other way to confirm"
        )
    print(prompt, end="", file=sys.stderr, flush=True)
    answer = sys.stdin.readline().strip()
    if answer != expected:
        raise ops.OperationRefused("not confirmed; nothing was recorded")
