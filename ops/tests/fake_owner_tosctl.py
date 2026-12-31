#!/usr/bin/env python3
"""A stand-in for the owner wallet's command-line tool: `wallet owner prepare`,
`wallet owner submit` and `wallet owner check-identity` with their command lines,
files, output lines and exit statuses, and a wallet and chain that a test scripts
through one JSON file.

    fake_owner_tosctl.py STATE wallet owner prepare|submit|check-identity ...

It refuses `sign` and every option the real commands do not have, so a caller
that passes one fails its test. Every `prepare` and `submit` is appended to
STATE["calls"], every `check-identity` to STATE["checks"].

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
  accounts  {address: "active", "uninit", "frozen" or "none"} as the proofs show
            a transfer's recipient; one not named is active when its address is
            typed and has no account when it is named by its identity
  debts     {address: nanotos of storage the recipient is proven to owe}

  identity_check  how `check-identity` answers. This stand-in derives nothing: it
            is told. Untold, the address the file states is the derived one, and a
            pool's address is STATE["pools"][name] or, without that, the one the
            pinned pool code under STATE["tos_root"] gives for the stated address and
            the pool's operator. Told: "derived" (the derived address; status 3 when
            the file states another), "exit" with "stderr" (a refusal with that
            status), "signal" (the process ends itself with it), "stdout" (printed
            as it is, with status 0), "line" (fields laid over the report), "drop"
            (fields left out), "more" (printed after the report), "delay" (seconds
            to stay first)
  identity_check_once  the same, for the next `check-identity` only

A transfer names its recipient with `--to ADDRESS` or `--to-identity FILE`. The
address a birth identity produces is, here, recipient_address() of this file.
"""

import argparse
import base64
import hashlib
import importlib.util
import json
import os
import re
import signal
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
    "transfer_to_identity": "transfer",
}
IDENTITY_VERSIONS = {
    "tos-quantum-self-pay-identity-v1": (1, 1312),
    "tos-quantum-self-pay-identity-v2": (2, 2592),
    "tos-quantum-self-pay-identity-v3": (3, 1952),
}
BIRTH = ("global_id", "namespace", "wallet_id", "primary_key", "rescue_key")
PASSED_OVER = ("name", "pools", "current", "candidate")
RECIPIENT_STATUS = {"active": "active", "uninit": "uninit", "none": "uninit", "frozen": "frozen"}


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


def recipient_address(birth: dict) -> str:
    """The workchain-0 address this stand-in gives a wallet of that birth identity."""
    fixed = json.dumps({key: birth[key] for key in ("version", *BIRTH)}, sort_keys=True)
    return "0:" + hashlib.sha256(fixed.encode()).hexdigest()


def recipient_identity(seed: int, global_id: int, namespace: str, schema: str = "") -> dict:
    """The public identity file of a wallet this stand-in would pay: for a test."""
    schema = schema or "tos-quantum-self-pay-identity-v3"
    version, key_bytes = IDENTITY_VERSIONS[schema]
    birth = {
        "version": version,
        "global_id": global_id,
        "namespace": namespace,
        "wallet_id": seed,
        "primary_key": hashlib.sha256(f"daily {seed}".encode()).hexdigest() * (key_bytes // 32),
        "rescue_key": hashlib.sha256(f"rescue {seed}".encode()).hexdigest(),
    }
    file = {"schema": schema, "name": f"wallet-{seed}", "address": recipient_address(birth)}
    file.update({key: birth[key] for key in BIRTH})
    return file


def read_recipient(path: str) -> dict:
    """The birth identity in a wallet's public identity file, as a request carries it."""
    try:
        file = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        raise Refused(f"cannot read {path}: {exc}") from exc
    known = ("schema", "address", *BIRTH)
    if not isinstance(file, dict) or set(file) - set(known) - set(PASSED_OVER):
        raise Refused(f"{path}: unknown field")
    if any(key not in file for key in known):
        raise Refused(f"{path}: missing field")
    if file["schema"] not in IDENTITY_VERSIONS:
        raise Refused(f"unsupported identity format {file['schema']}")
    version, key_bytes = IDENTITY_VERSIONS[file["schema"]]
    for key, size in (("namespace", 32), ("rescue_key", 32), ("primary_key", key_bytes)):
        if not re.fullmatch(rf"[0-9a-f]{{{2 * size}}}", str(file[key])):
            raise Refused(f"{path} is not the identity file of a wallet")
    birth = dict({"version": version}, **{key: file[key] for key in BIRTH})
    if recipient_address(birth) != file["address"]:
        raise Refused("the identity file does not give the address its birth identity produces")
    return birth


def files(parser):
    parser.add_argument("--quantum-identity", required=True)
    parser.add_argument("--owner-config", required=True)


def parse(argv: list[str]) -> argparse.Namespace:
    if argv[:2] != ["wallet", "owner"] or len(argv) < 3:
        raise Refused("error: only `wallet owner` is here")
    if argv[2] not in ("prepare", "submit", "check-identity"):
        raise Refused(f"error: {argv[2]} does not run on this machine")
    parser = Parser(prog="tosctl wallet owner", allow_abbrev=False)
    sub = parser.add_subparsers(dest="action", required=True)
    # It reads the identity file and nothing else: it takes no other option.
    check = sub.add_parser("check-identity", allow_abbrev=False)
    check.add_argument("--quantum-identity", required=True)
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
    recipient = transfer.add_mutually_exclusive_group(required=True)
    recipient.add_argument("--to")
    recipient.add_argument("--to-identity")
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
    elif args.to_identity is not None:
        body = {
            "recipient": read_recipient(args.to_identity),
            "amount_nanotos": args.amount_nanotos,
        }
    else:
        body = {"recipient": args.to, "amount_nanotos": args.amount_nanotos}
    if "amount_nanotos" in body and body["amount_nanotos"] < 1:
        raise Refused("error: the amount is at least 1")
    if args.order == "transfer" and args.to_identity is not None:
        return {"transfer_to_identity": body}
    return {args.order.replace("-", "_"): body}


def proven_recipient(args: argparse.Namespace, state: dict, order: dict) -> str | None:
    """What the proofs show of a transfer's recipient, or the refusal the real
    command makes; None for an order that is not a transfer. The value is what a
    request by identity reports of the recipient."""
    key, body = next(iter(order.items()))
    if key not in ("transfer", "transfer_to_identity"):
        return None
    accounts, own = state.get("accounts") or {}, state["wallet"]["address"]
    if key == "transfer":
        if body["recipient"] == own:
            raise Refused("the wallet cannot pay itself")
        if accounts.get(body["recipient"], "active") != "active":
            raise Refused(
                "the recipient is not proven to be an active account; a wallet that is not "
                "active yet is paid by --to-identity: proven account is not active"
            )
        return "active"
    address, mine = (
        recipient_address(body["recipient"]),
        json.loads(Path(args.quantum_identity).read_text()),
    )
    theirs = body["recipient"]
    if (theirs["global_id"], theirs["namespace"]) != (mine["global_id"], mine["namespace"]):
        raise Refused("the identity file belongs to another network")
    if address == own:
        raise Refused("the wallet cannot pay itself")
    found = accounts.get(address, "none")
    if found == "frozen":
        raise Refused(
            "the recipient's account is frozen: a payment would be credited to it and stay "
            "out of reach. Nothing was prepared; have the recipient's owner restore the account"
        )
    debt, amount = (state.get("debts") or {}).get(address, 0), body["amount_nanotos"]
    if debt and amount < debt + 10**9:
        raise Refused(
            f"the recipient owes {debt} nanotos of storage; a payment of {amount} nanotos "
            "would be consumed by that debt and the account could be deleted. Send at least "
            f"{debt + 10**9} nanotos. Nothing was prepared"
        )
    return "active" if found == "active" else "not_active"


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
    reported = proven_recipient(args, state, order)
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
    if "transfer_to_identity" in order:
        # Not part of what is signed: what this side saw of the recipient.
        request["recipient_reported"] = change.get("reported") or reported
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
    if name not in ("transfer", "transfer_to_identity"):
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
    by_identity = (
        isinstance(request.get("order"), dict) and "transfer_to_identity" in request["order"]
    )
    if by_identity:
        keys = sorted([*keys, "recipient_reported"])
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
    if "transfer_to_identity" in order and (
        result == "confirmed" or (result == "failed" and "credited" in known)
    ):
        # Settled by the recipient's credit alone, which a failed payment to an
        # account frozen meanwhile also has.
        amount = body["amount_nanotos"]
        found = (state.get("accounts") or {}).get(recipient_address(body["recipient"]), "none")
        line.update(
            requested_nanotos=str(amount),
            credited_nanotos=str(known.get("credited", amount)),
            settlement="credit-only",
            sent_nanotos=str(amount),
            storage_charged_nanotos=str(known.get("storage", 0)),
            recipient_executed=found == "active",
            recipient_status=RECIPIENT_STATUS[found],
        )
    line.update(known.get("line") or {})
    print(json.dumps(line, separators=(",", ":")))
    if line["result"] != "confirmed":
        print(f"command failed: the order is not confirmed: {line['detail']}", file=sys.stderr)
    return 0 if line["result"] == "confirmed" else 1


ALGORITHMS = {1: "ML-DSA-44", 2: "ML-DSA-87", 3: "ML-DSA-65"}


def pinned_pool_address(tos_root: str, owner: str, operator: str) -> str:
    """The pool address the operations scripts derive from the pinned pool code."""
    script = Path(__file__).resolve().parents[1] / "scripts" / "testnet-elections.py"
    spec = importlib.util.spec_from_file_location("testnet_elections_for_the_stand_in", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.pool_address(module.single_nominator_code(tos_root), owner, operator)


def check_identity(args: argparse.Namespace, state: dict, told: dict) -> int:
    """`check-identity`: status 0 and the one line of the report, status 3 for a
    stated address that is not the derived one, status 1 for any other refusal."""
    if told.get("delay"):
        time.sleep(told["delay"])
    path = Path(args.quantum_identity)
    refused = f'the identity file "{path}" is refused'
    if not path.is_file():
        raise Refused(f"{refused}: No such file or directory (os error 2)")
    if "signal" in told:
        sys.stdout.flush()
        os.kill(os.getpid(), getattr(signal, told["signal"]))
    if "exit" in told:
        print(told.get("stderr", f"command failed: {refused}: told so"), file=sys.stderr)
        sys.stdout.write(told.get("stdout", ""))
        return told["exit"]
    if "stdout" in told:
        sys.stdout.write(told["stdout"])
        return 0
    try:
        file = json.loads(path.read_text())
    except ValueError as exc:
        raise Refused(f"{refused}: cannot read the identity file: it is not JSON: {exc}") from exc
    if not isinstance(file, dict) or file.get("schema") not in IDENTITY_VERSIONS:
        raise Refused(f"{refused}: unsupported Quantum identity format")
    stated = file.get("address")
    derived = told.get("derived", stated)
    if derived != stated:
        print(
            f'command failed: the identity file states the address "{str(stated)[:128]}" but '
            f"its wallet id, network and birth keys give {derived}",
            file=sys.stderr,
        )
        return 3
    version = IDENTITY_VERSIONS[file["schema"]][0]
    keys = {
        "primary_key_sha256": hashlib.sha256(str(file.get("primary_key")).encode()).hexdigest(),
        "rescue_key_sha256": hashlib.sha256(str(file.get("rescue_key")).encode()).hexdigest(),
    }
    known = state.get("pools") or {}
    pools = [
        {
            "name": pool.get("name"),
            "initial_operator": pool.get("initial_operator"),
            "address": known.get(pool.get("name"))
            or pinned_pool_address(state["tos_root"], derived, pool.get("initial_operator")),
        }
        for pool in file.get("pools") or []
    ]
    report = {
        "report": "tos-owner-identity-check-v1",
        "result": "ok",
        "schema": file["schema"],
        "wallet_version": version,
        "algorithm": ALGORITHMS[version],
        "rescue_algorithm": "SLH-DSA-SHA2-128s",
        "global_id": file.get("global_id"),
        "namespace": str(file.get("namespace")).lower(),
        "workchain": 0,
        "wallet_id": file.get("wallet_id"),
        "derived_address": derived,
        "stated_address": stated,
        **keys,
        "initial_authority": "current" not in file,
        "current_authority": dict(keys, policy=1),
        "candidate": "candidate" in file,
        "pools": pools,
    }
    report.update(told.get("line") or {})
    for key in told.get("drop") or []:
        report.pop(key, None)
    print(json.dumps(report, separators=(",", ":")))
    sys.stdout.write(told.get("more", ""))
    return 0


def main(argv: list[str]) -> int:
    path = Path(argv[0])
    state = json.loads(path.read_text())
    for key, empty in (("requests", {}), ("prepared", {}), ("calls", []), ("sent", [])):
        state.setdefault(key, empty)
    checking = argv[1:4] == ["wallet", "owner", "check-identity"]
    called = {"argv": argv[1:], "env": sorted(os.environ)}
    state.setdefault("checks", []).append(called) if checking else state["calls"].append(called)
    try:
        args = parse(argv[1:])
        if args.action == "check-identity":
            told = dict(state.get("identity_check") or {})
            told.update(state.pop("identity_check_once", None) or {})
            # Recorded before the answer: also a run that ends itself was made.
            path.write_text(json.dumps(state, indent=1))
            status = check_identity(args, state, told)
        else:
            status = prepare(args, state) if args.action == "prepare" else submit(args, state)
    except Refused as exc:
        print(f"command failed: {exc}", file=sys.stderr)
        status = 1
    path.write_text(json.dumps(state, indent=1))
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
