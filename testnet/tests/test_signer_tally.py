"""signer-tally.py against the recorded epoch-5 handover fixture of check-handover.

The fixture (data/handover/epoch5-handovers.json, see test_check_handover.py) holds
two four-node captures of seven blocks each, re-cut here into this tool's own
sample collections. In `normal`, three validators sign every certificate and the
fourth (prefix Fe3qhN, RARE below) signs only block 230378: the key block, the
outgoing set's last block, which installs the incoming set at 1792933200. Both
sets have the same members. The recorded verifier accepts exactly the signatures
ML-DSA-44 accepted; the `mldsa` tests run the real verifier and are skipped when
dilithium-py is not installed.
"""

import argparse
import base64
import copy
import importlib.util
import json
from functools import partial

import pytest
from test_check_handover import (
    FIXTURE,
    GLOBAL_ID,
    HAS_MLDSA,
    SCRIPTS,
    Clock,
    FakeNodes,
    collection,
    flip,
    recorded,
)

spec = importlib.util.spec_from_file_location("signer_tally", SCRIPTS / "signer-tally.py")
st = importlib.util.module_from_spec(spec)
spec.loader.exec_module(st)

mldsa = pytest.mark.skipif(not HAS_MLDSA, reason="dilithium-py (ML-DSA-44) is not installed")
NODES = ["node-1", "node-2", "node-3", "node-4"]
GENESIS = FIXTURE["global_config"]
INCOMING_SINCE = 1792933200  # utime_since of the incoming set in `normal`
KEY_BLOCK = 230378


def vid(prefix):
    """The hex validator id whose base64 starts with `prefix`."""
    c = collection("normal")
    for s in c["blocks"]["node-1"].values():
        for x in s["signatures"]["answer"]["result"]["signatures"]:
            if x["validator_id"].startswith(prefix):
                return base64.b64decode(x["validator_id"]).hex()
    raise AssertionError(prefix)


RARE = vid("Fe3qhN")  # signs only block 230378 in `normal`
OTHERS = sorted({vid("5e7lGX"), vid("H9Ldhs"), vid("elDtOD")})
ALL = sorted(OTHERS + [RARE])


def judge(c, verify_fn=recorded):
    return st.judge(c, GENESIS, verify_fn, GLOBAL_ID)


def cert(c, node, seqno):
    return c["blocks"][node][str(seqno)]["signatures"]["answer"]["result"]


def sample(name="normal", kind="scheduled", first=None, start=None):
    """A fixture capture re-cut as this tool's own collection: blocks first..end
    (default: from the second block, so the first is the block before the window),
    the start lookup made at `start` (default: the first block's gen_utime)."""
    c = collection(name)
    lo, hi = c["range"]
    first = lo + 1 if first is None else first
    if start is None:
        start = c["blocks"]["node-1"][str(first)]["header"]["answer"]["result"]["gen_utime"]
    lookups = {}
    for n in c["nodes"]:
        entry = copy.deepcopy(c["blocks"][n][str(first)]["lookup"])
        entry["params"] = {"workchain": -1, "shard": st.ch.SHARD, "unixtime": start}
        lookups[n] = entry
    return {
        "schema": st.SCHEMA,
        "sample": st.make_sample(kind, start),
        "window_blocks": hi - first + 1,
        "range": [first, hi],
        "nodes": c["nodes"],
        "rpc": c["rpc"],
        "heads": c["heads"],
        "start_lookups": lookups,
        "previous_headers": {n: c["blocks"][n][str(first - 1)]["header"] for n in c["nodes"]},
        "blocks": {
            n: {
                str(s): {
                    "signatures": c["blocks"][n][str(s)]["signatures"],
                    "header": c["blocks"][n][str(s)]["header"],
                }
                for s in range(first, hi + 1)
            }
            for n in c["nodes"]
        },
        "config34": c["config34"],
        "substitutions": c["substitutions"],
    }


def handover():
    return sample(kind="handover", first=KEY_BLOCK, start=INCOMING_SINCE)


def incoming_only():
    """A scheduled window of the incoming set alone, where RARE signs nothing."""
    return sample(first=KEY_BLOCK + 1)


def error_answer(entry):
    entry["answer"] = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32004, "message": "gone"}}


def forge_rare_into(c, node, seqno):
    """Replace one signer of `seqno` on `node` with RARE, carrying RARE's genuine
    signature over another block (230378): a forged credit for RARE."""
    donor = next(
        x
        for x in cert(collection("normal"), node, KEY_BLOCK)["signatures"]
        if x["validator_id"].startswith("Fe3qhN")
    )
    sigs = cert(c, node, seqno)["signatures"]
    target = next(x for x in sigs if x["validator_id"].startswith("H9Ldhs"))
    target.update(copy.deepcopy(donor))


# ---------------------------------------------------------------- judged samples


def test_scheduled_window_across_two_sets_counts_either_set():
    record, failures = judge(sample())
    assert failures == []
    assert record["sample"]["kind"] == "scheduled"
    assert record["range"] == [230376, 230381] and record["blocks"] == 6
    assert record["assessed_blocks"] == 6
    assert sorted(record["validators"]) == ALL
    assert all(v["counted"] for v in record["validators"].values())
    assert record["validators"][RARE]["signed_blocks"] == 1
    assert record["validators"][vid("5e7lGX")]["signed_blocks"] == 6
    assert record["validators"][vid("H9Ldhs")]["signed_blocks"] == 5
    assert record["validators"][RARE]["pool"] == f"-1:{RARE}"
    assert len(record["validators"][RARE]["key_ids"]) == 1
    assert [
        (r["source"], r["first"], r["last"], r["assessed"]) for r in record["elected_sets"]
    ] == [
        (228172, 230376, 230378, True),
        (230378, 230379, 230381, True),
    ]
    assert record["elected_set_hash"] is None  # two terms in the window
    assert record["certificates"] == {"expected": 24, "verified": 24, "missing": 0, "rejected": []}
    assert record["global_id"] == GLOBAL_ID
    assert record["zero_state"] == list(st.ch.zero_state(GENESIS))


def test_handover_sample_assesses_only_the_incoming_set():
    """RARE signed only the outgoing set's key block: no credit for the new term."""
    record, failures = judge(handover())
    assert failures == []
    assert record["sample"]["id"] == "handover-20261025T130000Z"
    assert [
        (r["source"], r["first"], r["last"], r["assessed"]) for r in record["elected_sets"]
    ] == [
        (228172, 230378, 230378, False),
        (230378, 230379, 230381, True),
    ]
    assert record["assessed_blocks"] == 3
    assert record["elected_set_hash"] == record["elected_sets"][1]["set_hash"]
    rare = record["validators"][RARE]
    assert (rare["in_set"], rare["signed_any"], rare["counted"]) == (True, False, False)
    assert all(record["validators"][v]["counted"] for v in OTHERS)


def test_handover_sample_without_the_incoming_set_is_unjudgeable():
    c = handover()
    c["range"], c["window_blocks"] = [KEY_BLOCK, KEY_BLOCK], 1
    for n in NODES:
        for s in ("230379", "230380", "230381"):
            del c["blocks"][n][s]
    record, failures = judge(c)
    assert record is None and "incoming set did not take over" in failures[0]


def test_extended_term_window_is_judged():
    record, failures = judge(sample("extended_term"))
    assert failures == [], failures
    assert record["collection_schema"] == st.SCHEMA
    assert all(v["counted"] for v in record["validators"].values())
    assert len(record["elected_sets"]) == 2


def test_absent_from_every_verified_certificate_is_missed():
    """Every block has a verified certificate and RARE is in none: missed."""
    record, failures = judge(incoming_only())
    assert failures == []
    assert record["elected_set_hash"] == record["elected_sets"][0]["set_hash"]
    rare = record["validators"][RARE]
    assert (rare["in_set"], rare["signed_any"], rare["counted"]) == (True, False, False)


@mldsa
def test_real_mldsa_verifier_agrees():
    record, failures = judge(sample(), st.ch.mldsa44_verifier())
    assert failures == [] and all(v["counted"] for v in record["validators"].values())
    record, _ = judge(handover(), st.ch.mldsa44_verifier())
    assert record["validators"][RARE]["counted"] is False


# ---------------------------------------------------------------- red controls


def test_forged_signature_is_not_counted():
    c = incoming_only()
    forge_rare_into(c, "node-2", 230380)
    record, failures = judge(c)
    assert failures == []
    assert record["validators"][RARE]["counted"] is False
    assert [r[:2] for r in record["certificates"]["rejected"]] == [["node-2", 230380]]
    assert "does not verify" in record["certificates"]["rejected"][0][2]
    assert all(record["validators"][v]["counted"] for v in OTHERS)


@mldsa
def test_forged_signature_is_not_counted_with_real_mldsa():
    c = incoming_only()
    forge_rare_into(c, "node-2", 230380)
    record, _ = judge(c, st.ch.mldsa44_verifier())
    assert record["validators"][RARE]["counted"] is False


def test_forged_certificate_on_one_node_leaves_the_others():
    c = sample()
    flip(cert(c, "node-2", KEY_BLOCK), 1)
    record, _ = judge(c)
    assert record["validators"][RARE]["counted"] is True
    assert [r[:2] for r in record["certificates"]["rejected"]] == [["node-2", KEY_BLOCK]]


def test_block_whose_certificates_are_all_forged_is_unjudgeable():
    c = sample()
    for n in NODES:
        flip(cert(c, n, KEY_BLOCK), 1)
    record, failures = judge(c)
    assert record is None and "1 of 6 blocks have no verified certificate" in failures[0]


def test_signer_outside_the_set_is_not_counted():
    c = incoming_only()
    foreign = base64.b64encode(b"\x07" * 32).decode()
    target = next(
        x for x in cert(c, "node-3", 230379)["signatures"] if x["validator_id"].startswith("H9Ldhs")
    )
    target["validator_id"] = foreign
    record, failures = judge(c)
    assert failures == []
    assert "0707070707070707" not in "".join(record["validators"])
    assert record["certificates"]["rejected"] == [
        ["node-3", 230379, "signer not in the validator set"]
    ]


def test_certificate_judged_against_the_header_selected_set_only():
    c = sample()
    cert(c, "node-4", KEY_BLOCK)["verification"]["validator_set_source"]["seqno"] = KEY_BLOCK
    record, _ = judge(c)
    assert record["certificates"]["rejected"][0][:2] == ["node-4", KEY_BLOCK]
    assert "differs from the header-selected set" in record["certificates"]["rejected"][0][2]


def test_certificate_with_inconsistent_unsigned_fields_is_not_counted():
    c = sample()
    cert(c, "node-1", 230379)["cc_seqno"] += 1
    record, _ = judge(c)
    assert record["certificates"]["rejected"][0][:2] == ["node-1", 230379]


def test_two_session_ids_for_one_catchain_seqno_are_unjudgeable():
    c = sample()
    raw = bytearray(base64.b64decode(cert(c, "node-2", 230380)["session_id"]))
    raw[0] ^= 1
    cert(c, "node-2", 230380)["session_id"] = base64.b64encode(bytes(raw)).decode()
    record, failures = judge(c, lambda pk, msg, sig: True)
    assert record is None and "more than one session id" in failures[0]


def test_missing_certificate_on_every_node_is_pending_not_missed():
    """Certificates carry a quorum subset: a block without one cannot show absence."""
    c = sample()
    for n in NODES:
        error_answer(c["blocks"][n][str(KEY_BLOCK)]["signatures"])
    record, failures = judge(c)
    assert record is None
    assert "1 of 6 blocks have no verified certificate from any node (230378)" in failures[0]


def test_sparse_certificates_are_pending():
    c = sample()
    for n in NODES:
        for s, b in c["blocks"][n].items():
            if s != "230379":
                error_answer(b["signatures"])
    record, failures = judge(c)
    assert record is None and "5 of 6 blocks" in failures[0]


def test_missing_certificate_on_some_nodes_is_judged():
    c = sample()
    for n in NODES[1:]:
        error_answer(c["blocks"][n][str(KEY_BLOCK)]["signatures"])
    record, failures = judge(c)
    assert failures == []
    assert record["certificates"]["missing"] == 3
    assert record["validators"][RARE]["counted"] is True


def test_window_without_any_certificate_is_unjudgeable():
    c = sample()
    for n in NODES:
        for s in c["blocks"][n].values():
            error_answer(s["signatures"])
    record, failures = judge(c)
    assert record is None and "cannot be judged" in failures[0]


def test_a_verifier_that_rejects_everything_counts_nobody():
    record, failures = judge(sample(), lambda pk, msg, sig: False)
    assert record is None and "6 of 6 blocks" in failures[0]


# ---------------------------------------------------------------- unjudgeable samples


def test_nodes_disagreeing_on_a_header_are_unjudgeable():
    c = sample()
    c["blocks"]["node-3"]["230376"]["header"]["answer"]["result"]["gen_utime"] += 1
    record, failures = judge(c)
    assert record is None
    assert "block 230376: headers differ across nodes or name another block" in failures


def test_missing_header_is_unjudgeable():
    c = sample()
    error_answer(c["blocks"]["node-4"]["230377"]["header"])
    record, failures = judge(c)
    assert record is None and any("node-4/230377" in f for f in failures)


def null_result(entry):
    entry["answer"] = {"jsonrpc": "2.0", "id": 1, "result": None}


def test_null_results_from_one_node_are_pending():
    """One node's head, previous header and every window header answered with
    `result: null`: the other nodes alone must not satisfy the agreement checks."""
    c = sample()
    null_result(c["heads"]["node-4"])
    null_result(c["previous_headers"]["node-4"])
    for b in c["blocks"]["node-4"].values():
        null_result(b["header"])
    record, failures = judge(c)
    assert record is None
    for what in ("node-4 getMasterchainInfo", "node-4/230375 getBlockHeader"):
        assert f"{what}: the result is NoneType, not an object" in failures, what
    assert all(f"node-4/{s} getBlockHeader" in "".join(failures) for s in range(230376, 230382))


@pytest.mark.parametrize("read", ["start lookup", "ConfigParam 34"])
def test_null_identity_reads_are_pending(read):
    c = sample()
    if read == "start lookup":
        null_result(c["start_lookups"]["node-2"])
    else:
        null_result(c["config34"]["node-2"]["230378"])
    record, failures = judge(c)
    assert record is None and any("NoneType, not an object" in f for f in failures)


def test_null_certificate_counts_as_missing_for_that_node():
    c = sample()
    null_result(c["blocks"]["node-2"][str(KEY_BLOCK)]["signatures"])
    record, failures = judge(c)
    assert failures == [] and record["certificates"]["missing"] == 1
    c = sample()
    for n in NODES:
        null_result(c["blocks"][n][str(KEY_BLOCK)]["signatures"])
    record, failures = judge(c)
    assert record is None and "(230378)" in failures[0]


def test_other_zero_state_is_unjudgeable():
    genesis = copy.deepcopy(GENESIS)
    genesis["validator"]["zero_state"]["root_hash"] = base64.b64encode(b"\x01" * 32).decode()
    record, failures = st.judge(sample(), genesis, recorded, GLOBAL_ID)
    assert record is None and any("zero state differs" in f for f in failures)


def test_other_global_id_is_unjudgeable():
    record, failures = st.judge(sample(), GENESIS, recorded, GLOBAL_ID + 1)
    assert record is None and any("global id" in f for f in failures)


def test_differing_set_bytes_are_unjudgeable():
    c = sample()
    entry = c["config34"]["node-2"]["230378"]["answer"]["result"]["config"]
    entry["bytes"] = c["config34"]["node-2"]["228172"]["answer"]["result"]["config"]["bytes"]
    record, failures = judge(c)
    assert record is None
    assert any("ConfigParam 34 at source 230378 differs" in f for f in failures)


def test_start_lookup_disagreement_is_unjudgeable():
    c = sample()
    c["start_lookups"]["node-2"] = copy.deepcopy(
        collection("normal")["blocks"]["node-2"]["230377"]["lookup"]
    )
    c["start_lookups"]["node-2"]["params"] = {"unixtime": c["sample"]["start"]}
    record, failures = judge(c)
    assert record is None and "nodes disagree on the block at the sample start time" in failures


def test_relabelled_sample_is_unjudgeable():
    """A capture relabelled to another start time: its lookups were made elsewhere."""
    c = handover()
    c["sample"] = st.make_sample("handover", INCOMING_SINCE + 4 * 3600)
    record, failures = judge(c)
    assert record is None
    assert any("not made at the sample start time" in f for f in failures)


@pytest.mark.parametrize("hours", [4, -4])
def test_relabel_with_rewritten_lookups_is_bound_by_chain_time(hours):
    """Relabel the sample and every start lookup's unixtime: the chain's own
    gen_utime of the window's first block (and the one before) still refuses it."""
    for c in (handover(), sample()):
        start = c["sample"]["start"] + hours * 3600
        c["sample"] = st.make_sample(c["sample"]["kind"], start)
        for n in NODES:
            c["start_lookups"][n]["params"]["unixtime"] = start
        record, failures = judge(c)
        assert record is None
        assert any("does not start at the sample start" in f for f in failures), failures


def test_start_inside_the_second_of_the_first_block_is_judged():
    """gen_utime has whole seconds: the start may equal both neighbours' second."""
    c = sample()  # blocks 230375 and 230376 were both generated at the same second
    record, failures = judge(c)
    assert failures == [] and record["first_gen_utime"] == c["sample"]["start"]


def test_block_before_the_window_must_be_agreed_and_linked():
    c = sample()
    error_answer(c["previous_headers"]["node-3"])
    record, failures = judge(c)
    assert record is None and any("node-3/230375 getBlockHeader" in f for f in failures)
    c = sample()
    del c["previous_headers"]
    record, failures = judge(c)
    assert record is None and any("block before the window" in f for f in failures)
    c = sample()
    other = collection("normal")["blocks"]["node-1"]["230377"]["header"]
    for n in NODES:
        c["previous_headers"][n] = copy.deepcopy(other)
    record, failures = judge(c)
    assert record is None and any("block before the window" in f for f in failures)
    c = sample()
    for n in NODES:
        header = c["blocks"][n]["230376"]["header"]["answer"]["result"]
        header["prev_blocks"][0]["root_hash"] = base64.b64encode(b"\x02" * 32).decode()
    record, failures = judge(c)
    assert record is None and any("does not name block 230375" in f for f in failures)


def test_malformed_collections_are_refused():
    c = sample()
    c["window_blocks"] = 600
    with pytest.raises(st.TallyError, match="window size"):
        judge(c)
    c = sample()
    c["sample"]["id"] = "scheduled-forged"
    with pytest.raises(st.TallyError, match="not well formed"):
        judge(c)
    c = sample()
    c["nodes"] = ["node-1"]
    with pytest.raises(st.TallyError, match="two distinct nodes"):
        judge(c)
    c = sample()
    c["rpc"] = {n: "http://same.invalid/" for n in NODES}
    with pytest.raises(st.TallyError, match="distinct RPC URLs"):
        judge(c)
    with pytest.raises(st.TallyError, match="check-handover collection"):
        judge(collection("normal"))
    with pytest.raises(st.TallyError, match="collection"):
        judge({"schema": "other", "range": [1, 2]})


# ---------------------------------------------------------------- the ledger


def write_sample(tmp_path, name, c):
    d = tmp_path / name
    d.mkdir()
    (d / "collection.json").write_text(json.dumps(c))
    return d


def test_ledger_rerun_is_identical_and_altered_data_is_refused(tmp_path):
    ledger = tmp_path / "tally.jsonl"
    d = write_sample(tmp_path, "a", incoming_only())
    first = st.tally([d], ledger, GENESIS, recorded, GLOBAL_ID)
    assert first[0]["result"] == "appended"
    before = ledger.read_bytes()
    assert st.tally([d], ledger, GENESIS, recorded, GLOBAL_ID)[0]["result"] == "unchanged"
    assert ledger.read_bytes() == before
    # The same sample with altered data: a different result is never written.
    altered = incoming_only()
    forge_rare_into(altered, "node-2", 230380)
    d2 = write_sample(tmp_path, "b", altered)
    with pytest.raises(st.TallyError, match="already recorded with a different result"):
        st.tally([d2], ledger, GENESIS, recorded, GLOBAL_ID)
    # Altered bytes that do not change the signer outcome are refused as well.
    subtle = incoming_only()
    subtle["finished_utc"] = "2099-01-01T00:00:00Z"
    d3 = write_sample(tmp_path, "c", subtle)
    with pytest.raises(st.TallyError, match="append-only"):
        st.tally([d3], ledger, GENESIS, recorded, GLOBAL_ID)
    assert ledger.read_bytes() == before
    assert len(st.read_ledger(ledger)) == 1


def test_ledger_refuses_one_collection_under_two_sample_ids(tmp_path):
    ledger = tmp_path / "tally.jsonl"
    record, _ = judge(handover())
    assert st.append_record(ledger, record) == "appended"
    other = copy.deepcopy(record)
    other["sample"] = st.make_sample("scheduled", record["sample"]["start"])
    with pytest.raises(st.TallyError, match="already recorded as sample"):
        st.append_record(ledger, other)


def test_unjudgeable_sample_writes_nothing(tmp_path):
    ledger = tmp_path / "tally.jsonl"
    c = sample()
    c["blocks"]["node-3"]["230376"]["header"]["answer"]["result"]["gen_utime"] += 1
    d = write_sample(tmp_path, "a", c)
    out = st.tally([d], ledger, GENESIS, recorded, GLOBAL_ID)
    assert out[0]["result"] == "unjudgeable" and not ledger.exists()


def test_corrupt_ledger_is_refused(tmp_path):
    ledger = tmp_path / "tally.jsonl"
    record, _ = judge(sample())
    st.append_record(ledger, record)
    ledger.write_text(ledger.read_text().rstrip("\n"))
    with pytest.raises(st.TallyError, match="incomplete"):
        st.read_ledger(ledger)
    ledger.write_text("{}\n")
    with pytest.raises(st.TallyError, match="not a"):
        st.read_ledger(ledger)


# ---------------------------------------------------------------- schedule


def test_schedule_grid_and_handovers():
    t0 = st.parse_time("2026-12-06T00:00:00Z")
    samples = st.schedule(t0 - 1, t0 + 24 * 3600, [t0 + 7200])
    assert [s["id"] for s in samples][:3] == [
        "scheduled-20261206T000000Z",
        "handover-20261206T020000Z",
        "scheduled-20261206T040000Z",
    ]
    assert sum(s["kind"] == "scheduled" for s in samples) == 6
    assert st.parse_time(str(t0)) == t0
    with pytest.raises(st.TallyError, match="outside"):
        st.schedule(t0, t0 + 3600, [t0 + 7200])
    with pytest.raises(st.TallyError, match="twice"):
        st.schedule(t0, t0 + 9000, [t0 + 1, t0 + 1])
    with pytest.raises(st.TallyError):
        st.schedule(t0, t0, [])
    with pytest.raises(st.TallyError, match="UTC offset"):
        st.parse_time("2026-12-06T00:00:00")


# ---------------------------------------------------------------- summary


def synthetic(sid_start, rows, kind="scheduled"):
    """A minimal ledger record: rows maps validator id -> (in_set, signed_any)."""
    return {
        "schema": st.RECORD_SCHEMA,
        "sample": st.make_sample(kind, sid_start),
        "collection_sha256": f"{sid_start:064x}",
        "validators": {
            v: {"in_set": a, "signed_any": b, "counted": a and b} for v, (a, b) in rows.items()
        },
    }


T0 = st.parse_time("2026-12-06T00:00:00Z")
GRID = st.GRID_SECONDS
A, B, C = "a" * 64, "b" * 64, "c" * 64


def grid(n):
    return st.schedule(T0, T0 + n * GRID, [])


def test_summary_counts_threshold_and_pending():
    # 20 samples: A signs all, B misses 3 (17/20 = 85 %: PASS), C misses 4 (80 %: FAIL).
    records = [
        synthetic(T0 + i * GRID, {A: (True, True), B: (True, i >= 3), C: (True, i >= 4)})
        for i in range(20)
    ]
    out = st.summarize(records, grid(20))
    assert out["decision"] is True
    v = out["validators"]
    assert (v[A]["counted"], v[A]["assessed"], v[A]["uptime_a2"]) == (20, 20, "PASS")
    assert (v[B]["counted"], v[B]["missed"], v[B]["required"], v[B]["uptime_a2"]) == (
        17,
        3,
        17,
        "PASS",
    )
    assert v[B]["percent"] == 85.0
    assert (v[C]["counted"], v[C]["uptime_a2"]) == (16, "FAIL")
    # Two more expected samples with no record: pending, never PASS.
    longer = grid(22)
    out = st.summarize(records, longer)
    assert out["pending_samples"] == [s["id"] for s in longer[20:]]
    assert out["validators"][A]["uptime_a2"] == "PENDING"
    assert out["validators"][A]["pending"] == 2
    # C cannot reach 85 % of 22 (19) even if both pending samples count.
    assert out["validators"][C]["uptime_a2"] == "FAIL"


def test_summary_without_a_schedule_is_not_a_decision():
    records = [synthetic(T0, {A: (True, True)})]
    out = st.summarize(records)
    assert out["decision"] is False
    assert out["validators"][A]["uptime_a2"] == "NO_SCHEDULE"
    assert out["validators"][A]["counted"] == 1


def test_summary_not_elected_is_missed_and_roster_adds_never_elected_pools():
    records = [
        synthetic(T0, {A: (True, True)}),
        synthetic(T0 + GRID, {A: (True, True), B: (False, False)}),
    ]
    roster = {"schema": st.ROSTER_SCHEMA, "validators": [{"name": "op-c", "pool": f"-1:{C}"}]}
    out = st.summarize(records, grid(2), roster=roster)
    v = out["validators"]
    assert v[C]["name"] == "op-c" and v[C]["missed"] == 2 and v[C]["uptime_a2"] == "FAIL"
    assert v[B]["detail"]["missed"][0]["why"] == "not in the elected set"
    assert v[B]["missed"] == 2


def test_summary_excuses_come_from_the_file_only():
    records = [synthetic(T0 + i * GRID, {A: (True, i != 0), B: (True, i != 1)}) for i in range(4)]
    excuses = {
        "schema": st.EXCUSES_SCHEMA,
        "excuses": [
            {
                "sample": records[0]["sample"]["id"],
                "exception": "X1",
                "validators": "all",
                "reason": "network-wide stall",
                "evidence": "coordinator announcement",
            },
            {
                "sample": records[1]["sample"]["id"],
                "exception": "X3",
                "validators": [f"-1:{B}"],
                "reason": "scheduled upgrade slot",
                "evidence": "slot schedule",
            },
        ],
    }
    out = st.summarize(records, grid(4), excuses=excuses)
    v = out["validators"]
    assert (v[A]["assessed"], v[A]["counted"], v[A]["excused"]) == (3, 3, 1)
    assert (v[B]["assessed"], v[B]["counted"], v[B]["excused"]) == (2, 2, 2)
    assert v[B]["detail"]["excused"][1]["exception"] == "X3"
    # Without the file nothing is excused.
    assert st.summarize(records, grid(4))["validators"][A]["missed"] == 1


def test_a_stall_records_the_validators_it_does_not_excuse_as_missed():
    """Samples in a network-wide stall have no judged record. The coordinator's
    X1 entries excuse the validators that were online when it began and record
    the stalled samples as missed for one that was offline then."""
    records = [synthetic(T0 + i * GRID, {A: (True, True), B: (True, i != 1)}) for i in range(2)]
    schedule = grid(4)
    stalled = [s["id"] for s in schedule[2:]]
    excuses = {"schema": st.EXCUSES_SCHEMA, "excuses": []}
    for sid in stalled:
        excuses["excuses"].append(
            {
                "sample": sid,
                "exception": "X1",
                "validators": [A],
                "reason": "network-wide stall",
                "evidence": "announcement; last certificates before the halt",
            }
        )
        excuses["excuses"].append(
            {
                "sample": sid,
                "exception": "X1",
                "validators": [B],
                "effect": "missed",
                "reason": "offline when the stall began",
                "evidence": "no signature in the hour before the halt",
            }
        )
    out = st.summarize(records, schedule, excuses=excuses)
    v = out["validators"]
    assert (v[A]["counted"], v[A]["excused"], v[A]["pending"], v[A]["uptime_a2"]) == (
        2,
        2,
        0,
        "PASS",
    )
    assert (v[B]["counted"], v[B]["missed"], v[B]["pending"], v[B]["uptime_a2"]) == (
        1,
        3,
        0,
        "FAIL",
    )
    assert v[B]["detail"]["missed"][1]["why"] == "X1: offline when the stall began"
    assert "hour before the halt" in v[B]["detail"]["missed"][1]["evidence"]
    # Without the entries the stalled samples stay pending for both.
    plain = st.summarize(records, schedule)["validators"]
    assert plain[A]["pending"] == plain[B]["pending"] == 2


@pytest.mark.parametrize(
    "change, match",
    [
        ({"sample": "scheduled-20991231T000000Z"}, "unknown sample"),
        ({"exception": "X7"}, "X1-X6"),
        ({"reason": ""}, "reason is required"),
        ({"evidence": None}, "evidence is required"),
        ({"validators": ["-1:" + "d" * 64]}, "unknown validator"),
        ({"validators": []}, "non-empty list"),
        ({"validators": [A, A]}, "excused twice"),
        ({"effect": "counted"}, "effect must be"),
        ({"effect": "missed"}, "only a stall exception"),
        ({"exception": "X1", "effect": "missed"}, "the ledger judged this sample"),
        (
            {"exception": "X1", "effect": "missed", "validators": "all"},
            'must name its validators, not "all"',
        ),
        ({"exception": "X5", "effect": "missed", "validators": "all"}, 'not "all"'),
    ],
)
def test_summary_refuses_bad_excuses(change, match):
    records = [synthetic(T0, {A: (True, True)})]
    row = {
        "sample": records[0]["sample"]["id"],
        "exception": "X2",
        "validators": [A],
        "reason": "team node down",
        "evidence": "incident log",
    }
    row.update(change)
    with pytest.raises(st.TallyError, match=match):
        st.summarize(records, grid(1), excuses={"schema": st.EXCUSES_SCHEMA, "excuses": [row]})


def test_summary_refuses_bad_roster_and_threshold():
    records = [synthetic(T0, {A: (True, True)})]
    for rows in (
        [],
        [{"name": "x", "pool": "0:" + "a" * 64}],
        [{"name": "x", "pool": A}, {"name": "x", "pool": B}],
    ):
        with pytest.raises(st.TallyError):
            st.summarize(records, roster={"schema": st.ROSTER_SCHEMA, "validators": rows})
    with pytest.raises(st.TallyError, match="threshold"):
        st.summarize(records, threshold_percent=0)


# ---------------------------------------------------------------- collection, with fakes


def collect_args(tmp_path, fake, kind):
    config = tmp_path / "global.config.json"
    config.write_text(json.dumps(GENESIS))
    return argparse.Namespace(
        start=[fake.c["boundary"]],
        kind=kind,
        from_=None,
        to=None,
        handover=None,
        rpc=list(fake.urls),
        genesis_config=config,
        root=tmp_path / "samples",
        blocks=4,
        interval=0.6,
        max_wait=900,
        lock_dir=None,
    )


@pytest.mark.parametrize("kind, rare_counted", [("scheduled", True), ("handover", False)])
def test_collect_then_tally(tmp_path, kind, rare_counted):
    fake = FakeNodes()
    args = collect_args(tmp_path, fake, kind)
    wall = Clock(fake.c["boundary"] + 60.0)
    kwargs = dict(transport=fake, clock=wall, sleep=wall.sleep, now=wall, pacer_factory=fake.pacer)
    done = st.collect(args, **kwargs)
    assert done[0]["range"] == [KEY_BLOCK, 230381]
    assert {m for _, m, _ in fake.calls} <= st.ch.READ_ONLY_METHODS
    sample_dir = args.root / done[0]["sample"]
    lines = (sample_dir / "journal.jsonl").read_text().splitlines()
    assert len(lines) == len(fake.calls)
    # A second run skips the collected sample and asks nothing.
    calls = len(fake.calls)
    assert st.collect(args, **kwargs)[0]["skipped"] == "already collected"
    assert len(fake.calls) == calls
    ledger = tmp_path / "tally.jsonl"
    out = st.tally([sample_dir], ledger, GENESIS, recorded, GLOBAL_ID)
    assert out[0]["result"] == "appended"
    assert (RARE in out[0]["counted"]) is rare_counted
    assert sorted(out[0]["counted"] + out[0]["not_counted"]) == ALL


NODE_TIMEOUT = {
    "http": 200,
    "answer": {
        "jsonrpc": "2.0",
        "id": 1,
        "error": {"code": -32603, "message": "lookupBlock: [Error : -503 : timeout]"},
    },
}


def failing_block_transport(fake, node, method, seqno, times):
    """`node` answers `method` for block `seqno` with a node-side timeout the
    first `times` times it is asked, and normally afterwards."""
    asked = []

    def transport(url, m, params):
        if fake.urls[url] == node and m == method and params.get("seqno") == seqno:
            asked.append(params)
            if len(asked) <= times:
                return copy.deepcopy(NODE_TIMEOUT)
        return fake(url, m, params)

    return transport, asked


def test_collect_retries_a_block_request_that_fails_once(tmp_path):
    fake = FakeNodes()
    args = collect_args(tmp_path, fake, "scheduled")
    wall = Clock(fake.c["boundary"] + 60.0)
    transport, asked = failing_block_transport(fake, "node-2", "getBlockHeader", 230380, 1)
    done = st.collect(
        args, transport=transport, clock=wall, sleep=wall.sleep, now=wall, pacer_factory=fake.pacer
    )
    assert len(asked) == 2
    sample_dir = args.root / done[0]["sample"]
    journal = [json.loads(x) for x in (sample_dir / "journal.jsonl").read_text().splitlines()]
    failed = [x for x in journal if x["outcome"] != "result"]
    assert [(x["node"], x["method"], x["params"]["seqno"]) for x in failed] == [
        ("node-2", "getBlockHeader", 230380)
    ]
    out = st.tally([sample_dir], tmp_path / "tally.jsonl", GENESIS, recorded, GLOBAL_ID)
    assert out[0]["result"] == "appended"
    assert sorted(out[0]["counted"] + out[0]["not_counted"]) == ALL


@pytest.mark.parametrize("failing", [0, 2])
def test_collect_asks_only_the_chosen_node_for_certificates(tmp_path, failing):
    fake = FakeNodes()
    args = collect_args(tmp_path, fake, "scheduled")
    chosen = next(u for u, n in fake.urls.items() if n == "node-2")
    args.certificates_from = chosen
    wall = Clock(fake.c["boundary"] + 60.0)
    # The chosen node fails the certificate of one block on both attempts when failing=2.
    transport, asked = failing_block_transport(
        fake, "node-2", "getMasterchainBlockSignatures", 230380, failing
    )
    done = st.collect(
        args, transport=transport, clock=wall, sleep=wall.sleep, now=wall, pacer_factory=fake.pacer
    )
    sample_dir = args.root / done[0]["sample"]
    collection = json.loads((sample_dir / "collection.json").read_text())
    assert collection["certificates_from"] == "node-2"
    certificate_calls = [
        (n, p.get("seqno")) for n, m, p in fake.calls if m == "getMasterchainBlockSignatures"
    ]
    others = [(n, s) for n, s in certificate_calls if n != "node-2"]
    if failing:
        # Every other node is asked for exactly that one block, nothing else.
        assert sorted({s for _, s in others}) == [230380]
        assert len(others) == len(fake.urls) - 1
    else:
        assert others == []
    for name in collection["nodes"]:
        assert all("header" in e for e in collection["blocks"][name].values())
    out = st.tally([sample_dir], tmp_path / "tally.jsonl", GENESIS, recorded, GLOBAL_ID)
    assert out[0]["result"] == "appended"
    assert sorted(out[0]["counted"] + out[0]["not_counted"]) == ALL


def test_collect_refuses_a_certificate_source_that_is_not_an_rpc(tmp_path):
    fake = FakeNodes()
    args = collect_args(tmp_path, fake, "scheduled")
    args.certificates_from = "http://localhost:1/other"
    wall = Clock(fake.c["boundary"] + 60.0)
    with pytest.raises(st.TallyError, match="must be one of the --rpc"):
        st.collect(
            args, transport=fake, clock=wall, sleep=wall.sleep, now=wall, pacer_factory=fake.pacer
        )


def test_collect_keeps_a_block_error_that_repeats_and_tally_refuses_it(tmp_path):
    fake = FakeNodes()
    args = collect_args(tmp_path, fake, "scheduled")
    wall = Clock(fake.c["boundary"] + 60.0)
    transport, asked = failing_block_transport(fake, "node-2", "getBlockHeader", 230380, times=10)
    done = st.collect(
        args, transport=transport, clock=wall, sleep=wall.sleep, now=wall, pacer_factory=fake.pacer
    )
    assert len(asked) == 2  # one retry, never more
    ledger = tmp_path / "tally.jsonl"
    out = st.tally([args.root / done[0]["sample"]], ledger, GENESIS, recorded, GLOBAL_ID)
    assert out[0]["result"] == "unjudgeable"
    assert any("node-2/230380" in f for f in out[0]["failures"])
    assert not ledger.exists() or not ledger.read_text().strip()


@pytest.mark.parametrize("flags, expected", [([], 0), (["--max-wait", "900"], 2)])
def test_cli_collect_slow_window(tmp_path, monkeypatch, capsys, flags, expected):
    fake = FakeNodes()
    args = collect_args(tmp_path, fake, "scheduled")
    start = args.start[0]
    wall = Clock(start + 30)  # The example timer fires 30 seconds into the slot.
    ready = start + 1200
    last_block = fake.c["range"][1]

    def transport(url, method, params):
        reply = fake(url, method, params)
        if fake.urls[url] == "node-2" and method == "getMasterchainInfo" and wall() < ready:
            reply = copy.deepcopy(reply)
            reply["answer"]["result"]["last"]["seqno"] = last_block + st.ch.HEAD_MARGIN - 1
        return reply

    monkeypatch.setattr(
        st,
        "collect",
        partial(
            st.collect,
            transport=transport,
            clock=wall,
            now=wall,
            sleep=wall.sleep,
            pacer_factory=fake.pacer,
        ),
    )
    argv = [
        "collect",
        "--start",
        str(start),
        "--blocks",
        str(args.blocks),
        "--root",
        str(args.root),
        "--genesis-config",
        str(args.genesis_config),
    ]
    for url in args.rpc[:2]:
        argv += ["--rpc", url]
    assert st.main(argv + flags) == expected
    result = json.loads(capsys.readouterr().out)
    capture = args.root / st.make_sample("scheduled", start)["id"] / "collection.json"
    if expected == 0:
        assert wall() >= ready
        assert json.loads(capture.read_text())["range"] == [KEY_BLOCK, last_block]
    else:
        assert "heads did not reach" in result["refused"]
        assert wall() < ready
        assert not capture.exists()


def test_collect_refuses_partial_directory_and_bad_arguments(tmp_path):
    fake = FakeNodes()
    one = st.make_sample("scheduled", fake.c["boundary"])
    out = tmp_path / one["id"]
    out.mkdir()
    (out / "journal.jsonl").write_text("")
    args = argparse.Namespace(rpc=list(fake.urls), blocks=4, genesis_config=None, lock_dir=None)
    with pytest.raises(st.TallyError, match="not empty"):
        st.collect_sample(args, one, out)
    args.blocks = st.MAX_WINDOW + 1
    with pytest.raises(st.TallyError, match="--blocks"):
        st.collect_sample(args, one, tmp_path / "new")
    args.blocks, args.rpc = 4, [args.rpc[0]]
    with pytest.raises(st.TallyError, match="two distinct"):
        st.collect_sample(args, one, tmp_path / "new")


# ---------------------------------------------------------------- command line


def test_cli_tally_and_summary(tmp_path, capsys):
    config = tmp_path / "global.config.json"
    config.write_text(json.dumps(GENESIS))
    d = write_sample(tmp_path, "handover", handover())
    ledger = tmp_path / "tally.jsonl"
    argv = ["tally", "--sample", str(d), "--ledger", str(ledger), "--genesis-config", str(config)]
    assert st.main(argv + ["--global-id", str(GLOBAL_ID)], verify_fn=recorded) == 0
    assert json.loads(capsys.readouterr().out)[0]["result"] == "appended"
    # 13:00 UTC is off the 4-hour grid: [13:00, 16:00] holds the handover sample
    # and the 16:00 scheduled sample, which has no record.
    for end, others in ((INCOMING_SINCE + 1, "PASS"), (INCOMING_SINCE + 3 * 3600 + 1, "PENDING")):
        window = ["--from", str(INCOMING_SINCE), "--to", str(end)]
        window += ["--handover", str(INCOMING_SINCE)]
        assert st.main(["summary", "--ledger", str(ledger)] + window) == 0
        summary = json.loads(capsys.readouterr().out)
        assert summary["decision"] is True
        assert sorted(summary["validators"]) == ALL
        status = {v: row["uptime_a2"] for v, row in summary["validators"].items()}
        # RARE signed only the outgoing key block: missed, and cannot reach 85 %.
        assert status == {**{v: others for v in OTHERS}, RARE: "FAIL"}
    assert st.main(["summary", "--ledger", str(ledger)]) == 0
    assert json.loads(capsys.readouterr().out)["decision"] is False
    assert st.main(["summary", "--ledger", str(ledger), "--from", "1"]) == 2
    assert "go together" in json.loads(capsys.readouterr().out)["refused"]
    assert st.main(argv + ["--global-id", "0"], verify_fn=recorded) == 2
    assert "--global-id" in json.loads(capsys.readouterr().out)["refused"]
    assert (
        st.main(["schedule", "--from", "2026-12-06T00:00:00Z", "--to", "2026-12-07T00:00:00Z"]) == 0
    )
    assert len(json.loads(capsys.readouterr().out)) == 6
