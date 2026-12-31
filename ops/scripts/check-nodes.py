#!/usr/bin/env python3
"""Check that independent nodes agree on one live public testnet.

  check-testnet.py --genesis genesis.json --rpc URL --rpc URL [--rpc URL ...]
                   [--max-age 120]
                   [--genesis-set genesis-set.json | --elected-set RECORDS.json]

Each URL is a JSON-RPC endpoint of a node the checker trusts to answer for
itself (a validator's loopback listener through an SSH tunnel, or a full
node's read-only listener). At least two are required: one node agreeing with
itself proves nothing. The check refuses unless:

  * every node's zero state is the ceremony's (getMasterchainInfo.init);
  * at the lowest head among them, every node returns the same full block id
    (workchain, shard, seqno, root hash, file hash), not merely the same height;
  * that block carries the testnet global id;
  * every node's own head is younger than --max-age. When none is, the
    network has stalled; when only some are, those nodes are behind, and the
    refusal names them with their lag;
  * with --genesis-set (the ceremony's genesis-set.json),
    live ConfigParam 34 is exactly the genesis set's identities. Use it only
    before the first ordinary election replaces the genesis set;
  * with --elected-set (a list of operator records, such as the ceremony's
    genesis-records.json once every registered validator is elected; repeat the option
    with joined-records.json when seats joined after genesis), after a rotation:
    live ConfigParam 34 has as many members as the records, all of them main
    validators, and its validator ids (staking accounts) are exactly the
    records'. The consensus keys are not compared: an election may register
    new ones. The
    summary reports the set's term (utime_since, utime_until) so a run record
    can tie it to an election;
  * when genesis.json records an auth_policy (version-16 genesis), live
    ConfigParam 48 at that block carries the genesis AUTH network tag and is
    in ConfigParam 9 and 10, and ConfigParam 8 is at least the genesis
    version. The summary says whether ConfigParam 48 is still the genesis
    cell (a governance replacement may legitimately move its sequence on). A
    genesis.json of version 16 or later without auth_policy is refused, not
    skipped;
  * with an auth_policy, live ConfigParam 49 (the consensus suite policy)
    agrees with what genesis.json recorded: absent and not critical when the
    genesis wrote none, present, well formed and critical (ConfigParam 10) when
    it did. A suite mask other than the genesis one is reported
    (unchanged_since_genesis false), not refused: governance may admit or,
    with the Elector's acknowledgement, retire a suite;
  * when genesis.json records gas_credits, the live gas_credit of ConfigParam
    20 (masterchain) and 21 (basechain) is not below the recorded one: wallets
    that verify a signature before accepting need the genesis credit. A higher
    live credit is reported (unchanged_since_genesis false), not refused. A
    genesis.json from before the record was written is not compared.

Agreement among observers is detection, not a consensus proof: the nodes are
trusted to report what they hold. Prints a JSON summary; exits 1 on refusal.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import testnet_lib as lib  # noqa: E402

SHARD = str(lib.MASTERCHAIN_SHARD)


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "production"))
import network_check as shared  # noqa: E402

full_id = shared.full_id
decode_config34 = shared.decode_config34
config_cell = shared.config_cell
check_auth_policy = shared.check_auth_policy
# The node's typed answer for a parameter the configuration does not hold.
CONFIG_PARAM_ABSENT = ("CONFIG_PARAM_ABSENT", -32004)


def optional_config_cell(rpc, url: str, param: int, height: int) -> lib.Cell | None:
    """A ConfigParam at `height`, or None when the node answers that it is absent."""
    try:
        return config_cell(rpc, url, param, height)
    except lib.RpcError as exc:
        if (exc.reason, exc.code) == CONFIG_PARAM_ABSENT:
            return None
        raise


def check_consensus_policy(rpc, url: str, height: int, genesis: dict) -> dict:
    """Live ConfigParam 49 and its ConfigParam 10 membership against genesis.json."""
    recorded = genesis["auth_policy"]
    suites = recorded.get("pq_consensus_suites")
    cell = optional_config_cell(rpc, url, 49, height)
    critical = 49 in lib.hashmap_items(config_cell(rpc, url, 10, height), 32)
    if suites is None:
        if cell is not None:
            raise lib.TestnetError(
                "live ConfigParam 49 is present, but genesis.json records no consensus policy"
            )
        if critical:
            raise lib.TestnetError(
                "live ConfigParam 49 is critical (ConfigParam 10), but genesis.json records "
                "no consensus policy"
            )
        return {"present": False, "critical": False}
    if cell is None:
        raise lib.TestnetError(
            f"live ConfigParam 49 is absent, but genesis.json records consensus policy {suites:#x}"
        )
    live = lib.pq_consensus_policy(cell)
    if recorded.get("config_param_49_critical") and not critical:
        raise lib.TestnetError("live ConfigParam 49 is not critical (ConfigParam 10)")
    return {
        "present": True,
        "suites": live,
        "genesis_suites": suites,
        "hash_hex": cell.hash().hex(),
        "unchanged_since_genesis": cell.hash().hex()
        == str(recorded.get("config_param_49_hash_hex", "")).lower(),
        "critical": critical,
    }


def check_gas_credits(rpc, url: str, height: int, genesis: dict) -> dict:
    """Live ConfigParam 20 and 21 gas_credit against genesis.json's gas_credits."""
    recorded = genesis["gas_credits"]
    found = {}
    for number, chain in sorted(lib.GAS_PRICES_PARAMS.items()):
        expected = recorded.get(chain) if isinstance(recorded, dict) else None
        if type(expected) is not int:
            raise lib.TestnetError(f"genesis.json gas_credits names no {chain} credit")
        live = lib.gas_prices(config_cell(rpc, url, number, height), number)["gas_credit"]
        if live < expected:
            raise lib.TestnetError(
                f"live ConfigParam {number} gas_credit is {live}, below the genesis {expected}"
            )
        found[chain] = {
            "gas_credit": live,
            "genesis_gas_credit": expected,
            "unchanged_since_genesis": live == expected,
        }
    return found


def check(args: argparse.Namespace, rpc=lib.rpc, now=time.time, decode=decode_config34) -> dict:
    genesis = json.loads(Path(args.genesis).read_text())
    # A genesis record written before the kind was recorded is a testnet's.
    kind = lib.check_network_kind(genesis.get("kind", lib.KIND_TESTNET))
    lib.check_global_id(genesis["global_id"], kind)
    summary = shared.check_agreement(args, genesis, rpc=rpc, now=now)
    height = summary["height"]
    if "auth_policy" in genesis:
        summary["config48"] = check_auth_policy(rpc, args.rpc[0], height, genesis)
        summary["config49"] = check_consensus_policy(rpc, args.rpc[0], height, genesis)
    elif int(genesis.get("global_version", 0)) >= 16:
        # Every version-16 genesis carries ConfigParam 48; a genesis.json that does
        # not record it is not one the ceremony wrote, so the check is not skipped.
        raise lib.TestnetError(
            f"genesis.json is version {genesis['global_version']} but records no auth_policy"
        )
    if "gas_credits" in genesis:
        summary["gas_credits"] = check_gas_credits(rpc, args.rpc[0], height, genesis)
    if args.genesis_set:
        records = lib.check_operator_set(json.loads(Path(args.genesis_set).read_text()))
        param = rpc(args.rpc[0], "getConfigParam", param=34, seqno=height)
        decoded = decode(param["config"]["bytes"])
        actual = {(v["validator_id_hex"], v["consensus_key_id_hex"]) for v in decoded["validators"]}
        expected = {(r["validator_id"], r["key_id"]) for r in records}
        if decoded["total"] != len(records) or actual != expected:
            raise lib.TestnetError(
                f"live ConfigParam 34 is not the {len(records)} genesis identities"
            )
        summary["config34"] = f"the {len(records)} genesis identities"
    if args.elected_set:
        records = lib.check_operator_set(
            [r for path in args.elected_set for r in json.loads(Path(path).read_text())]
        )
        param = rpc(args.rpc[0], "getConfigParam", param=34, seqno=height)
        decoded = decode(param["config"]["bytes"])
        actual = {v["validator_id_hex"] for v in decoded["validators"]}
        expected = {r["validator_id"] for r in records}
        if decoded["total"] != len(records) or decoded["main"] != decoded["total"]:
            raise lib.TestnetError(
                f"live ConfigParam 34 has {decoded['total']} members ({decoded['main']} main), "
                f"expected {len(records)}, all main"
            )
        if actual != expected:
            missing = sorted(c[:16] for c in expected - actual)
            foreign = sorted(c[:16] for c in actual - expected)
            raise lib.TestnetError(
                f"live ConfigParam 34 validator ids differ: missing {missing}, unexpected {foreign}"
            )
        summary["config34"] = {
            "utime_since": decoded["utime_since"],
            "utime_until": decoded["utime_until"],
            "total": decoded["total"],
            "main": decoded["main"],
            "validator_ids": "exactly the records' staking accounts",
        }
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--genesis", type=Path, required=True)
    parser.add_argument("--rpc", action="append", required=True)
    parser.add_argument("--max-age", type=int, default=120)
    sets = parser.add_mutually_exclusive_group()
    sets.add_argument("--genesis-set", type=Path)
    sets.add_argument(
        "--elected-set",
        type=Path,
        action="append",
        help="a list of operator records; repeat it to add joined-records.json",
    )
    args = parser.parse_args(argv)
    try:
        summary = check(args)
    except (lib.TestnetError, OSError, KeyError, ValueError) as exc:
        print(json.dumps({"ok": False, "refused": str(exc)}))
        return 1
    print(json.dumps({"ok": True, **summary}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
