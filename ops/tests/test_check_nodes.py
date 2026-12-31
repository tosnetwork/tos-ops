import argparse
import base64
import importlib.util
import json

import pytest
import testnet_lib as lib
from testnet_support import DATA, SCRIPTS, one_key_list, serialize_boc

spec = importlib.util.spec_from_file_location("check_testnet", SCRIPTS / "check-testnet.py")
check_testnet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_testnet)

ZERO = lib.zero_state_entry(b"\x01" * 32, b"\x02" * 32)
NOW = 1_800_000_000
SHARD = str(lib.MASTERCHAIN_SHARD)


def block(seqno, root=b"\x0a"):
    return {
        "workchain": -1,
        "shard": SHARD,
        "seqno": seqno,
        "root_hash": lib.b64(root * 32),
        "file_hash": lib.b64(b"\x0b" * 32),
    }


class FakeNodes:
    """Each node: its zero state, head height and the block it holds at each height."""

    def __init__(self, nodes):
        self.nodes = nodes

    def __call__(self, url, method, **params):
        node = self.nodes[url]
        if method == "getMasterchainInfo":
            return {"init": node.get("init", {**ZERO, "shard": SHARD}), "last": block(node["head"])}
        if method == "getBlockHeader":
            seqno = params["seqno"]
            return {
                "id": node.get("blocks", {}).get(seqno, block(seqno)),
                "global_id": node.get("global_id", 2),
                "gen_utime": node.get("times", {}).get(seqno, node.get("gen_utime", NOW - 5)),
            }
        raise AssertionError(method)


def args(tmp_path, urls, max_age=120):
    genesis = tmp_path / "genesis.json"
    genesis.write_text(json.dumps({"global_id": 2, "zero_state": ZERO}))
    return argparse.Namespace(
        genesis=genesis, rpc=urls, max_age=max_age, genesis_set=None, elected_set=None
    )


def run(tmp_path, nodes, **kwargs):
    return check_testnet.check(
        args(tmp_path, list(nodes), **kwargs), rpc=FakeNodes(nodes), now=lambda: NOW
    )


def test_agreeing_nodes_pass_at_the_common_head(tmp_path):
    summary = run(tmp_path, {"a": {"head": 50}, "b": {"head": 47}})
    assert summary["height"] == 47
    assert summary["global_id"] == 2


def test_one_node_is_not_enough(tmp_path):
    with pytest.raises(lib.TestnetError, match="at least two"):
        run(tmp_path, {"a": {"head": 50}})


def test_same_height_different_block_is_a_disagreement(tmp_path):
    nodes = {"a": {"head": 50}, "b": {"head": 50, "blocks": {50: block(50, root=b"\x0c")}}}
    with pytest.raises(lib.TestnetError, match="disagree"):
        run(tmp_path, nodes)


def test_foreign_zero_state_is_refused(tmp_path):
    foreign = {**lib.zero_state_entry(b"\x09" * 32, b"\x02" * 32), "shard": SHARD}
    with pytest.raises(lib.TestnetError, match="another network"):
        run(tmp_path, {"a": {"head": 5}, "b": {"head": 5, "init": foreign}})


def test_wrong_global_id_is_refused(tmp_path):
    nodes = {"a": {"head": 5, "global_id": 1}, "b": {"head": 5, "global_id": 1}}
    with pytest.raises(lib.TestnetError, match="global id"):
        run(tmp_path, nodes)


def run_recorded(tmp_path, recorded, live_global_id):
    """check() against a genesis record holding `recorded` beside the zero state."""
    nodes = {name: {"head": 5, "global_id": live_global_id} for name in ("a", "b")}
    arguments = args(tmp_path, list(nodes))
    arguments.genesis.write_text(json.dumps({**recorded, "zero_state": ZERO}))
    return check_testnet.check(arguments, rpc=FakeNodes(nodes), now=lambda: NOW)


def test_the_recorded_kind_decides_which_global_id_a_genesis_record_may_name(tmp_path):
    assert run_recorded(tmp_path, {"kind": "mainnet", "global_id": 1}, 1)["global_id"] == 1
    assert run_recorded(tmp_path, {"kind": "testnet", "global_id": 2}, 2)["global_id"] == 2
    with pytest.raises(lib.TestnetError, match="not mainnet's replay domain"):
        run_recorded(tmp_path, {"kind": "mainnet", "global_id": 2}, 2)
    # A record that names no kind is a testnet's, as before the kind was recorded.
    for recorded in ({"global_id": 1}, {"kind": "testnet", "global_id": 1}):
        with pytest.raises(lib.TestnetError, match="global id 1 is mainnet's replay domain"):
            run_recorded(tmp_path, recorded, 1)
    with pytest.raises(lib.TestnetError, match="network kind must be one of"):
        run_recorded(tmp_path, {"kind": "devnet", "global_id": 2}, 2)


def test_stale_head_is_refused(tmp_path):
    nodes = {"a": {"head": 5, "gen_utime": NOW - 600}, "b": {"head": 5, "gen_utime": NOW - 600}}
    with pytest.raises(lib.TestnetError, match="stalled"):
        run(tmp_path, nodes)


def test_one_node_behind_is_named_not_called_a_stall(tmp_path):
    # Epoch 1: one validator lagged, and the checker called the whole network stalled.
    nodes = {
        "a": {"head": 2000, "gen_utime": NOW - 3},
        "b": {"head": 2000, "gen_utime": NOW - 3},
        "lagging": {"head": 1340, "times": {1340: NOW - 660}, "gen_utime": NOW - 3},
    }
    with pytest.raises(lib.TestnetError) as refused:
        run(tmp_path, nodes)
    message = str(refused.value)
    assert "stalled" not in message
    assert "lagging at 1340 (660 blocks behind, head 660 s old)" in message
    assert "a at" not in message and "b at" not in message


def test_a_fresh_node_slightly_behind_passes(tmp_path):
    nodes = {
        "a": {"head": 2000, "gen_utime": NOW - 2},
        "b": {"head": 1998, "times": {1998: NOW - 6}, "gen_utime": NOW - 2},
    }
    summary = run(tmp_path, nodes)
    assert summary["heads"] == {"a": 2000, "b": 1998}
    assert summary["head_ages"] == {"a": 2, "b": 6}


def test_no_block_after_zero_state_is_refused(tmp_path):
    with pytest.raises(lib.TestnetError, match="no masterchain block"):
        run(tmp_path, {"a": {"head": 0}, "b": {"head": 3}})


# ---------------------------------------------------------------- ConfigParam 34 after a rotation


def records(n=4):
    from test_testnet_lib import public_record

    return [public_record(i + 1) for i in range(n)]


def decoded_set(validator_ids, main=None, since=1_800_000_000, until=1_800_014_400):
    return {
        "utime_since": since,
        "utime_until": until,
        "total": len(validator_ids),
        "main": len(validator_ids) if main is None else main,
        "validators": [
            {"validator_id_hex": c, "consensus_key_id_hex": f"{i:064x}"}
            for i, c in enumerate(validator_ids)
        ],
    }


class FakeNodesWithConfig(FakeNodes):
    def __call__(self, url, method, **params):
        if method == "getConfigParam":
            return {"config": {"bytes": "unused"}}
        return super().__call__(url, method, **params)


def run_elected(tmp_path, decoded, recs=None):
    recs = records() if recs is None else recs
    path = tmp_path / "records.json"
    path.write_text(json.dumps(recs))
    a = args(tmp_path, ["a", "b"])
    a.elected_set = [path]
    nodes = {"a": {"head": 50}, "b": {"head": 50}}
    return check_testnet.check(
        a, rpc=FakeNodesWithConfig(nodes), now=lambda: NOW, decode=lambda _boc: decoded
    )


def test_elected_set_with_the_records_validator_ids_passes_and_reports_its_term(tmp_path):
    recs = records()
    summary = run_elected(tmp_path, decoded_set([r["validator_id"] for r in recs]), recs)
    assert summary["config34"]["utime_since"] == 1_800_000_000
    assert summary["config34"]["utime_until"] == 1_800_014_400
    assert summary["config34"]["total"] == 4


def test_elected_set_missing_a_validator_is_refused(tmp_path):
    recs = records()
    validator_ids = [r["validator_id"] for r in recs[:3]] + ["ab" * 32]
    with pytest.raises(lib.TestnetError, match="validator ids differ"):
        run_elected(tmp_path, decoded_set(validator_ids), recs)


def test_elected_set_of_three_is_refused(tmp_path):
    recs = records()
    with pytest.raises(lib.TestnetError, match="has 3 members"):
        run_elected(tmp_path, decoded_set([r["validator_id"] for r in recs[:3]]), recs)


def test_elected_set_with_a_non_main_member_is_refused(tmp_path):
    recs = records()
    with pytest.raises(lib.TestnetError, match="3 main"):
        run_elected(tmp_path, decoded_set([r["validator_id"] for r in recs], main=3), recs)


def test_genesis_and_elected_set_are_exclusive(capsys):
    with pytest.raises(SystemExit):
        check_testnet.main(
            [
                "--genesis",
                "g",
                "--rpc",
                "a",
                "--rpc",
                "b",
                "--genesis-set",
                "x",
                "--elected-set",
                "y",
            ]
        )


# ---------------------------------------------------------------- ConfigParam 48 (version 16)

ZERO_STATE_PARAMS = lib.zero_state_config((DATA / "zerostate-v16-auth.boc").read_bytes())[2]
TAG_HEX = "e36440a2e7704d9e26c79c5d9ba462507783b18404e876da9a232d38722e28fd"


class FakeNodesWithParams(FakeNodes):
    """getConfigParam answers each number with a cell, as the node does: a BOC in config.bytes."""

    def __init__(self, nodes, params):
        super().__init__(nodes)
        self.params, self.asked = params, []

    def __call__(self, url, method, **params):
        if method == "getConfigParam":
            self.asked.append((params["param"], params["seqno"]))
            if params["param"] not in self.params:
                # The node's typed answer for an absent parameter.
                raise lib.RpcError(
                    url,
                    method,
                    -32004,
                    "CONFIG_PARAM_ABSENT",
                    f"config param {params['param']} not found",
                    False,
                )
            boc = serialize_boc(self.params[params["param"]])
            return {"@type": "configInfo", "config": {"bytes": base64.b64encode(boc).decode()}}
        return super().__call__(url, method, **params)


def run_auth(tmp_path, params, recorded_hash=None, policy=None):
    a = args(tmp_path, ["a", "b"])
    genesis = json.loads(a.genesis.read_text())
    genesis["global_version"] = 16
    genesis["auth_policy"] = {
        "network_tag_hex": TAG_HEX,
        "config_param_48_hash_hex": recorded_hash or ZERO_STATE_PARAMS[48].hash().hex(),
        **(policy or {}),
    }
    a.genesis.write_text(json.dumps(genesis))
    nodes = FakeNodesWithParams({"a": {"head": 50}, "b": {"head": 51}}, params)
    return check_testnet.check(a, rpc=nodes, now=lambda: NOW), nodes


def test_live_auth_policy_is_checked_at_the_common_block(tmp_path):
    summary, nodes = run_auth(tmp_path, ZERO_STATE_PARAMS)
    assert summary["config48"] == {
        "version": 16,
        "network_tag_hex": TAG_HEX,
        "sequence": 0,
        "hash_hex": ZERO_STATE_PARAMS[48].hash().hex(),
        "unchanged_since_genesis": True,
        "mandatory_and_critical": True,
    }
    assert sorted(nodes.asked) == [(8, 50), (9, 50), (10, 50), (10, 50), (48, 50), (49, 50)]
    # A version-16 genesis wrote no consensus policy; the live chain has none.
    assert summary["config49"] == {"present": False, "critical": False}


def test_live_auth_policy_reports_a_replaced_record(tmp_path):
    summary, _ = run_auth(tmp_path, ZERO_STATE_PARAMS, recorded_hash="00" * 32)
    assert summary["config48"]["unchanged_since_genesis"] is False


def test_live_auth_policy_with_another_tag_is_refused(tmp_path):
    cell = ZERO_STATE_PARAMS[48]
    data = bytearray(cell.data)
    data[1] ^= 0x01  # inside the network tag
    other = lib.Cell(bytes(data), cell.bits, list(cell.refs))
    with pytest.raises(lib.TestnetError, match="carries tag"):
        run_auth(tmp_path, {**ZERO_STATE_PARAMS, 48: other})


@pytest.mark.parametrize("number,name", [(9, "mandatory"), (10, "critical")])
def test_live_auth_policy_outside_a_list_is_refused(tmp_path, number, name):
    with pytest.raises(lib.TestnetError, match=f"not {name}"):
        run_auth(tmp_path, {**ZERO_STATE_PARAMS, number: one_key_list(47)})


def test_live_version_below_the_genesis_is_refused(tmp_path):
    cell = ZERO_STATE_PARAMS[8]
    data = bytearray(cell.data)
    data[4] ^= 0x10  # version 16 -> 0
    with pytest.raises(lib.TestnetError, match="version 0"):
        run_auth(tmp_path, {**ZERO_STATE_PARAMS, 8: lib.Cell(bytes(data), cell.bits, [])})


def test_a_version_16_genesis_without_auth_policy_is_refused(tmp_path):
    # Not skipped: every version-16 genesis the ceremony writes records it.
    a = args(tmp_path, ["a", "b"])
    genesis = json.loads(a.genesis.read_text())
    genesis["global_version"] = 16
    a.genesis.write_text(json.dumps(genesis))
    nodes = FakeNodesWithParams({"a": {"head": 50}, "b": {"head": 50}}, ZERO_STATE_PARAMS)
    with pytest.raises(lib.TestnetError, match="records no auth_policy"):
        check_testnet.check(a, rpc=nodes, now=lambda: NOW)
    assert nodes.asked == []


def test_an_older_genesis_is_checked_without_config48(tmp_path):
    a = args(tmp_path, ["a", "b"])
    genesis = json.loads(a.genesis.read_text())
    genesis["global_version"] = 15
    a.genesis.write_text(json.dumps(genesis))
    summary = check_testnet.check(
        a, rpc=FakeNodes({"a": {"head": 50}, "b": {"head": 50}}), now=lambda: NOW
    )
    assert "config48" not in summary


# ---------------------------------------------------------------- ConfigParam 49 (version 17)

POLICY_1 = lib.cell_from_bits("1010001000000001")
POLICY_3 = lib.cell_from_bits("1010001000000011")


def critical_with_49():
    """ConfigParam 10 with 48 and 49, for the ConfigParam 48 and 49 checks."""
    return hashmap_of([48, 49])


def hashmap_of(keys):
    """A Hashmap 32 True of `keys` (each leaf an empty value), built edge by edge."""

    # Every edge uses hml_long: 1 0, the label length in ceil(log2(left + 1))
    # bits, then the label.
    def build(prefix_keys, left):
        if len(prefix_keys) == 1:
            k = prefix_keys[0]
            width = left.bit_length()
            bits = "10" + format(left, f"0{width}b") + (format(k, f"0{left}b") if left else "")
            return lib.cell_from_bits(bits)
        # Common prefix of the remaining keys.
        strings = [format(k, f"0{left}b") for k in prefix_keys]
        common = 0
        while all(s[common] == strings[0][common] for s in strings):
            common += 1
        width = left.bit_length()
        head = "10" + format(common, f"0{width}b") + strings[0][:common]
        rest = left - common - 1
        zero = [int(s[common + 1 :] or "0", 2) for s in strings if s[common] == "0"]
        one = [int(s[common + 1 :] or "0", 2) for s in strings if s[common] == "1"]
        return lib.cell_from_bits(head, [build(zero, rest), build(one, rest)])

    return build(sorted(keys), 32)


def run_policy(tmp_path, live, recorded):
    return run_auth(tmp_path, {**ZERO_STATE_PARAMS, **live}, policy=recorded)


RECORDED_1 = {
    "pq_consensus_suites": 1,
    "config_param_49_critical": True,
    "config_param_49_hash_hex": POLICY_1.hash().hex(),
}


def test_hashmap_builder_lists_exactly_its_keys():
    assert sorted(lib.hashmap_items(hashmap_of([48, 49]), 32)) == [48, 49]
    assert sorted(lib.hashmap_items(hashmap_of([9, 10, 48, 49, 84]), 32)) == [9, 10, 48, 49, 84]


def test_live_policy_equal_to_the_genesis_one(tmp_path):
    summary, _ = run_policy(tmp_path, {49: POLICY_1, 10: critical_with_49()}, RECORDED_1)
    assert summary["config49"] == {
        "present": True,
        "suites": 1,
        "genesis_suites": 1,
        "hash_hex": POLICY_1.hash().hex(),
        "unchanged_since_genesis": True,
        "critical": True,
    }


def test_a_changed_live_mask_is_reported_not_refused(tmp_path):
    summary, _ = run_policy(tmp_path, {49: POLICY_3, 10: critical_with_49()}, RECORDED_1)
    assert summary["config49"]["suites"] == 3
    assert summary["config49"]["unchanged_since_genesis"] is False


def test_a_recorded_policy_absent_live_is_refused(tmp_path):
    with pytest.raises(lib.TestnetError, match="49 is absent, but genesis.json records"):
        run_policy(tmp_path, {10: critical_with_49()}, RECORDED_1)


def test_a_recorded_policy_not_critical_live_is_refused(tmp_path):
    # The fixture's ConfigParam 10 lists 48 but not 49.
    with pytest.raises(lib.TestnetError, match="49 is not critical"):
        run_policy(tmp_path, {49: POLICY_1}, RECORDED_1)


def test_a_malformed_live_policy_is_refused(tmp_path):
    with pytest.raises(lib.TestnetError, match="pq_consensus_policy_v1"):
        run_policy(
            tmp_path,
            {49: lib.cell_from_bits("10100010000000010"), 10: critical_with_49()},
            RECORDED_1,
        )


def test_a_live_policy_genesis_did_not_write_is_refused(tmp_path):
    with pytest.raises(lib.TestnetError, match="49 is present, but genesis.json records no"):
        run_policy(tmp_path, {49: POLICY_1}, None)


def test_49_critical_without_a_genesis_policy_is_refused(tmp_path):
    with pytest.raises(lib.TestnetError, match="49 is critical .ConfigParam 10., but"):
        run_policy(tmp_path, {10: critical_with_49()}, None)


def test_another_rpc_error_for_49_is_not_taken_as_absent(tmp_path):
    class Failing(FakeNodesWithParams):
        def __call__(self, url, method, **params):
            if method == "getConfigParam" and params["param"] == 49:
                raise lib.RpcError(url, method, -32603, "INTERNAL", "boom", True)
            return super().__call__(url, method, **params)

    a = args(tmp_path, ["a", "b"])
    genesis = json.loads(a.genesis.read_text())
    genesis["global_version"] = 16
    genesis["auth_policy"] = {
        "network_tag_hex": TAG_HEX,
        "config_param_48_hash_hex": ZERO_STATE_PARAMS[48].hash().hex(),
    }
    a.genesis.write_text(json.dumps(genesis))
    nodes = Failing({"a": {"head": 50}, "b": {"head": 50}}, ZERO_STATE_PARAMS)
    with pytest.raises(lib.RpcError, match="INTERNAL"):
        check_testnet.check(a, rpc=nodes, now=lambda: NOW)


# ---------------------------------------------------------------- ConfigParam 20 and 21 gas credit


def gas_cell(credit, tag=0xDE):
    """ConfigParam 20 or 21 as the template writes it: a flat prefix, then the prices."""
    fields = [436907, 2000000] + ([2000000] if tag == 0xDE else [])
    fields += [credit, 20000000, 100000000, 1000000000]
    data = bytes([0xD1]) + (100).to_bytes(8, "big") + (667).to_bytes(8, "big")
    data += bytes([tag]) + b"".join(value.to_bytes(8, "big") for value in fields)
    return lib.Cell(data, len(data) * 8, [])


def run_gas(tmp_path, live, recorded):
    a = args(tmp_path, ["a", "b"])
    genesis = json.loads(a.genesis.read_text())
    genesis["global_version"] = 16
    genesis["auth_policy"] = {
        "network_tag_hex": TAG_HEX,
        "config_param_48_hash_hex": ZERO_STATE_PARAMS[48].hash().hex(),
    }
    if recorded is not None:
        genesis["gas_credits"] = recorded
    a.genesis.write_text(json.dumps(genesis))
    nodes = FakeNodesWithParams(
        {"a": {"head": 50}, "b": {"head": 51}}, {**ZERO_STATE_PARAMS, **live}
    )
    return check_testnet.check(a, rpc=nodes, now=lambda: NOW), nodes


RECORDED_GAS = {"masterchain": 10000, "basechain": 32000}


def test_live_gas_credits_equal_to_the_genesis_ones(tmp_path):
    summary, nodes = run_gas(tmp_path, {20: gas_cell(10000), 21: gas_cell(32000)}, RECORDED_GAS)
    assert summary["gas_credits"] == {
        "masterchain": {
            "gas_credit": 10000,
            "genesis_gas_credit": 10000,
            "unchanged_since_genesis": True,
        },
        "basechain": {
            "gas_credit": 32000,
            "genesis_gas_credit": 32000,
            "unchanged_since_genesis": True,
        },
    }
    assert (20, 50) in nodes.asked and (21, 50) in nodes.asked


def test_a_live_basechain_credit_of_the_template_is_refused(tmp_path):
    with pytest.raises(
        lib.TestnetError, match="live ConfigParam 21 gas_credit is 20000, below the genesis 32000"
    ):
        run_gas(tmp_path, {20: gas_cell(10000), 21: gas_cell(20000)}, RECORDED_GAS)


def test_a_live_masterchain_credit_below_the_genesis_one_is_refused(tmp_path):
    with pytest.raises(lib.TestnetError, match="live ConfigParam 20 gas_credit is 9999, below"):
        run_gas(tmp_path, {20: gas_cell(9999), 21: gas_cell(32000)}, RECORDED_GAS)


def test_a_raised_live_credit_is_reported_not_refused(tmp_path):
    summary, _ = run_gas(tmp_path, {20: gas_cell(10000), 21: gas_cell(40000)}, RECORDED_GAS)
    assert summary["gas_credits"]["basechain"] == {
        "gas_credit": 40000,
        "genesis_gas_credit": 32000,
        "unchanged_since_genesis": False,
    }


def test_a_malformed_live_gas_price_record_is_refused(tmp_path):
    cell = gas_cell(32000)
    short = lib.Cell(cell.data[:-8], cell.bits - 64, [])
    with pytest.raises(lib.TestnetError, match="ConfigParam 21 is malformed"):
        run_gas(tmp_path, {20: gas_cell(10000), 21: short}, RECORDED_GAS)


@pytest.mark.parametrize("recorded", [{}, {"masterchain": 10000}, {"basechain": "32000"}, []])
def test_an_incomplete_gas_credit_record_is_refused(tmp_path, recorded):
    with pytest.raises(lib.TestnetError, match="gas_credits names no"):
        run_gas(tmp_path, {20: gas_cell(10000), 21: gas_cell(32000)}, recorded)


def test_a_genesis_without_the_gas_credit_record_is_not_compared(tmp_path):
    # Records from before the ceremony wrote gas_credits: the parameters are not read.
    summary, nodes = run_gas(tmp_path, {}, None)
    assert "gas_credits" not in summary
    assert not {20, 21} & {number for number, _ in nodes.asked}
