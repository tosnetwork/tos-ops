#!/usr/bin/env python3
"""A stand-in for the owner wallet's command-line tool: `wallet owner prepare` and
`wallet owner submit` with their command lines, files, output lines and exit
statuses, and a wallet and chain that a test scripts through one JSON file.

    fake_owner_tosctl.py STATE wallet owner prepare|submit ...

It refuses `sign` and every option the real commands do not have, so a caller
that passes one fails its test. Every call is appended to STATE["calls"].

STATE:
  wallet    {"address", "epoch", "nonce", "authority_hash"}: where the next
            request of the daily key stands
  pools     {pool name: address}, as the identity file would derive them
  now       the proven time a deadline is counted from
  requests  {request hash: {"operation", "order", "fate", ...}}; "fate" is open,
            confirmed, failed, expired or unknown, "authority_changed" a
            boolean, "line" extra fields laid over the result line
  on_send   the fate a request takes when its signed order is sent (confirmed)
  prepare   one-time changes to the next prepare: "fail" (a message),
            "pool", "print_hash", "print_deadline" (something else to print),
            "order" (another order to write), "rescue", "exit" (an exit status
            after the request is written)
  submit    a one-time answer of the next submit: {"stdout", "stderr", "returncode"}
  silent_send  one time: the next sending run sends and ends without a result line
  delay     {"prepare" or "send": seconds} to stay before the request or the
            message is put out; the process id is then written to "pid_file"
  sent      request hashes in the order their messages were sent
"""

import argparse
import base64
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import testnet_lib as lib  # noqa: E402

REQUEST_SCHEMA = "tos-owner-request-v1"
SIGNED_SCHEMA = "tos-owner-signed-v1"
NAME = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
HASH = re.compile(r"^[0-9a-f]{64}$")
ORDER_NAMES = {
    "deploy_pool": "deploy-pool",
    "deposit": "deposit",
    "withdraw": "withdraw",
    "change_operator": "change-operator",
    "transfer": "transfer",
}


class Refused(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refused(f"error: {message}")


def request_cell(operation: str, order: dict, terms: dict) -> lib.Cell:
    """The request these three produce: one cell, the same for the same input."""
    digest = hashlib.sha256(json.dumps([operation, order, terms], sort_keys=True).encode()).digest()
    return lib.cell_from_bits("".join(f"{byte:08b}" for byte in digest))


def request_parts(operation: str, order: dict, terms: dict) -> tuple[str, str]:
    cell = request_cell(operation, order, terms)
    return cell.hash().hex(), base64.b64encode(lib.serialize_boc(cell)).decode()


def files(parser):
    parser.add_argument("--quantum-identity", required=True)
    parser.add_argument("--owner-config", required=True)


def parse(argv: list[str]) -> argparse.Namespace:
    if argv[:2] != ["wallet", "owner"] or len(argv) < 3:
        raise Refused("error: only `wallet owner` is here")
    if argv[2] not in ("prepare", "submit"):
        raise Refused(f"error: {argv[2]} does not run on this machine")
    parser = Parser(prog="tosctl wallet owner", allow_abbrev=False)
    sub = parser.add_subparsers(dest="action", required=True)
    prepare = sub.add_parser("prepare", allow_abbrev=False)
    files(prepare)
    prepare.add_argument("--operation", required=True)
    prepare.add_argument("--output", required=True)
    prepare.add_argument("--valid-for", type=int, default=1800)
    prepare.add_argument("--rescue", action="store_true")
    prepare.add_argument("--new-ledger", action="store_true")
    orders = prepare.add_subparsers(dest="order", required=True)
    for name in ("deploy-pool", "deposit", "withdraw"):
        order = orders.add_parser(name, allow_abbrev=False)
        order.add_argument("--pool", required=True)
        order.add_argument("--amount-nanotos", type=int, required=True)
        if name == "withdraw":
            order.add_argument("--attach-nanotos", type=int, default=500_000_000)
    change = orders.add_parser("change-operator", allow_abbrev=False)
    change.add_argument("--pool", required=True)
    change.add_argument("--new-operator", required=True)
    change.add_argument("--attach-nanotos", type=int, default=200_000_000)
    transfer = orders.add_parser("transfer", allow_abbrev=False)
    transfer.add_argument("--to", required=True)
    transfer.add_argument("--amount-nanotos", type=int, required=True)
    submit = sub.add_parser("submit", allow_abbrev=False)
    files(submit)
    submit.add_argument("--signed")
    submit.add_argument("--request")
    submit.add_argument("--wait-seconds", type=int, default=180)
    submit.add_argument("--expect-request")
    submit.add_argument("--no-broadcast", action="store_true")
    return parser.parse_args(argv[2:])


def order_of(args: argparse.Namespace) -> dict:
    if args.order in ("deploy-pool", "deposit"):
        body = {"pool": args.pool, "amount_nanotos": args.amount_nanotos}
    elif args.order == "withdraw":
        body = {
            "pool": args.pool,
            "amount_nanotos": args.amount_nanotos,
            "attach_nanotos": args.attach_nanotos,
        }
    elif args.order == "change-operator":
        body = {
            "pool": args.pool,
            "new_operator": args.new_operator,
            "attach_nanotos": args.attach_nanotos,
        }
    else:
        body = {"recipient": args.to, "amount_nanotos": args.amount_nanotos}
    if "amount_nanotos" in body and body["amount_nanotos"] < 1:
        raise Refused("error: the amount is at least 1")
    return {args.order.replace("-", "_"): body}


def trusted(args: argparse.Namespace, state: dict) -> None:
    identity = json.loads(Path(args.quantum_identity).read_text())
    config = json.loads(Path(args.owner_config).read_text())
    if identity.get("address") != state["wallet"]["address"]:
        raise Refused("the identity file is of another wallet")
    if "online" not in config:
        raise Refused("this machine's owner configuration has no online section")


def linger(state: dict, where: str) -> None:
    """Stay for a while before the request or the message is put out, as the real
    tool does while it reads proofs; the process id is left beside the state file."""
    delay = (state.get("delay") or {}).get(where)
    if delay:
        Path(state["pid_file"]).write_text(str(os.getpid()))
        time.sleep(delay)


def prepare(args: argparse.Namespace, state: dict) -> int:
    trusted(args, state)
    if not NAME.match(args.operation):
        raise Refused("the operation id is up to 64 letters, digits, dots, underscores, dashes")
    if not 600 <= args.valid_for <= 3600:
        raise Refused("a signature is valid for 600 to 3600 seconds")
    output = Path(args.output)
    if os.path.lexists(output):
        raise Refused(f"{output} exists already")
    change = state.pop("prepare", None) or {}
    linger(state, "prepare")
    if "fail" in change:
        raise Refused(change["fail"])
    order = change.get("order") or order_of(args)
    wallet = state["wallet"]
    for known in state["requests"].values():
        same_place = (known["terms"]["epoch"], known["terms"]["nonce"]) == (
            wallet["epoch"],
            wallet["nonce"],
        )
        if known["operation"] != args.operation and known["fate"] == "open" and same_place:
            raise Refused("another request for this nonce has not provably expired")
        if known["operation"] == args.operation and known.get("authority_changed"):
            raise Refused("this operation may have executed under the earlier authority")
    terms = {
        "rescue": bool(args.rescue or change.get("rescue")),
        "authority_hash": wallet["authority_hash"],
        "epoch": wallet["epoch"],
        "nonce": wallet["nonce"],
        "deadline": state["now"] + args.valid_for,
    }
    digest, boc = request_parts(args.operation, order, terms)
    request = {
        "schema": REQUEST_SCHEMA,
        "operation": args.operation,
        "order": order,
        "terms": terms,
        "checkpoint": {"seqno": state["now"], "root_hash": "11" * 32, "file_hash": "22" * 32},
        "request_boc": boc,
    }
    # Complete under another name first, as the real command writes it.
    bundle = output.with_name(f".owner-request-{output.name}")
    (bundle / "wallet-proof").mkdir(parents=True)
    (bundle / "wallet-proof" / "account.tl").write_bytes(b"proof")
    (bundle / "request.json").write_text(json.dumps(request, indent=2))
    os.rename(bundle, output)
    state["prepared"][args.operation] = digest
    state["requests"][digest] = {
        "operation": args.operation,
        "order": order,
        "terms": terms,
        "fate": "open",
        "authority_changed": False,
    }
    print(f"request {output}")
    name = next(iter(order))
    if name != "transfer":
        pool = order[name]["pool"]
        print(f"pool {pool} {change.get('pool') or state['pools'][pool]}")
    print(f"request_hash {change.get('print_hash') or digest}")
    print(f"deadline {change.get('print_deadline') or terms['deadline']}")
    # The next request is made from a later proven state.
    state["now"] += 60
    return int(change.get("exit", 0))


def given_request(args: argparse.Namespace) -> tuple[dict, str | None, str]:
    """(the order's fields, the message hash or None, what the file is called)."""
    if (args.signed is None) == (args.request is None):
        raise Refused("give --signed or --request, not both")
    if args.signed is not None:
        signed = json.loads(Path(args.signed).read_text())
        if signed.get("schema") != SIGNED_SCHEMA:
            raise Refused("unsupported signed order format")
        message = hashlib.sha256(signed["message_boc"].encode()).hexdigest()
        return signed, message, "signed file"
    if not args.no_broadcast:
        raise Refused("--request only observes; add --no-broadcast")
    request = json.loads((Path(args.request) / "request.json").read_text())
    keys = ["checkpoint", "operation", "order", "request_boc", "schema", "terms"]
    if sorted(request) != keys or request["schema"] != REQUEST_SCHEMA:
        raise Refused("unsupported request format")
    _, boc = request_parts(request["operation"], request["order"], request["terms"])
    if boc != request["request_boc"]:
        raise Refused("the request file is not the request its terms produce; nothing was recorded")
    return request, None, "request file"


def submit(args: argparse.Namespace, state: dict) -> int:
    trusted(args, state)
    if args.expect_request is not None and not HASH.match(args.expect_request):
        raise Refused("a request hash is 64 lowercase hex digits")
    given, message, file = given_request(args)
    operation, order, terms = given["operation"], given["order"], given["terms"]
    digest, _ = request_parts(operation, order, terms)
    if args.expect_request is not None and digest != args.expect_request:
        raise Refused(
            f"the {file} holds the request {digest}, not the expected {args.expect_request}; "
            "nothing was sent"
        )
    override = state.pop("submit", None)
    if override:
        sys.stdout.write(override.get("stdout", ""))
        sys.stderr.write(override.get("stderr", ""))
        return int(override.get("returncode", 1))
    known = state["requests"].setdefault(
        digest,
        {
            "operation": operation,
            "order": order,
            "terms": terms,
            "fate": "open",
            "authority_changed": False,
        },
    )
    fate = known["fate"]
    if fate == "open" and not args.no_broadcast:
        linger(state, "send")
        state["sent"].append(digest)
        fate = known["fate"] = state.get("on_send", "confirmed")
        if state.pop("silent_send", False):
            raise Refused("the connection was lost")
    result = "open" if fate == "open" else fate
    name = ORDER_NAMES[next(iter(order))]
    body = order[next(iter(order))]
    line = {
        "operation": operation,
        "message_hash": message,
        "result": result,
        "detail": f"the request is {result}",
        "request_hash": digest,
        "order": name,
        "authority_changed": None if result == "expired" else known.get("authority_changed"),
    }
    if result == "confirmed" and "amount_nanotos" in body:
        amount = body["amount_nanotos"]
        line["requested_nanotos"] = str(amount)
        if name == "withdraw":
            paid = known.get("pool_paid", amount)
            line["pool_paid_nanotos"] = str(paid)
            line["arrived_nanotos"] = str(paid + 497_461_500)
        else:
            line["credited_nanotos"] = str(known.get("credited", amount))
    line.update(known.get("line") or {})
    print(json.dumps(line, separators=(",", ":")))
    if line["result"] != "confirmed":
        print(f"command failed: the order is not confirmed: {line['detail']}", file=sys.stderr)
    return 0 if line["result"] == "confirmed" else 1


def main(argv: list[str]) -> int:
    path = Path(argv[0])
    state = json.loads(path.read_text())
    for key, empty in (("requests", {}), ("prepared", {}), ("calls", []), ("sent", [])):
        state.setdefault(key, empty)
    state["calls"].append({"argv": argv[1:], "env": sorted(os.environ)})
    try:
        args = parse(argv[1:])
        status = prepare(args, state) if args.action == "prepare" else submit(args, state)
    except Refused as exc:
        print(f"command failed: {exc}", file=sys.stderr)
        status = 1
    path.write_text(json.dumps(state, indent=1))
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
