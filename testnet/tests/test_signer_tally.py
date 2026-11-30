"""signer-tally.py against the recorded epoch-5 handover fixture of check-handover.

The fixture (data/handover/epoch5-handovers.json, see test_check_handover.py) holds
two four-node captures of seven blocks each. In `normal`, three validators sign
every certificate and the fourth (prefix Fe3qhN) signs only block 230378, so a
change to that one block decides whether that validator counts. The recorded
verifier accepts exactly the signatures ML-DSA-44 accepted; the `mldsa` test runs
the real verifier and is skipped when dilithium-py is not installed.
"""

import argparse
import base64
import copy
import importlib.util
import json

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


def as_sample(c, kind="scheduled"):
    """A check-handover collection re-cut as this tool's own sample collection,
    starting at the first block of its range."""
    lo, hi = c["range"]
    start = c["blocks"]["node-1"][str(lo)]["header"]["answer"]["result"]["gen_utime"]
    lookups = {}
    for n in c["nodes"]:
        entry = copy.deepcopy(c["blocks"][n][str(lo)]["lookup"])
        entry["params"] = {"workchain": -1, "shard": st.ch.SHARD, "unixtime": start}
        lookups[n] = entry
    return {
        "schema": st.SCHEMA,
        "sample": st.make_sample(kind, start),
        "window_blocks": hi - lo + 1,
        "range": [lo, hi],
        "nodes": c["nodes"],
        "rpc": c["rpc"],
        "heads": c["heads"],
        "start_lookups": lookups,
        "blocks": {
            n: {
                s: {"signatures": b["signatures"], "header": b["header"]}
                for s, b in c["blocks"][n].items()
            }
            for n in c["nodes"]
        },
        "config34": c["config34"],
        "substitutions": c["substitutions"],
    }


def error_answer(entry):
    entry["answer"] = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32004, "message": "gone"}}


# ---------------------------------------------------------------- judged samples


def test_handover_collection_is_a_handover_sample():
    record, failures = judge(collection("normal"))
    assert failures == []
    assert record["sample"]["kind"] == "handover"
    assert record["sample"]["id"].startswith("handover-")
    assert record["range"] == [230375, 230381] and record["blocks"] == 7
    assert sorted(record["validators"]) == ALL
    assert all(
        v["in_set"] and v["signed_any"] and v["counted"] for v in record["validators"].values()
    )
    assert record["validators"][RARE]["signed_blocks"] == 1
    assert record["validators"][vid("5e7lGX")]["signed_blocks"] == 7
    assert record["validators"][vid("H9Ldhs")]["signed_blocks"] == 6
    assert record["validators"][RARE]["pool"] == f"-1:{RARE}"
    assert len(record["validators"][RARE]["key_ids"]) == 1
    assert [(r["source"], r["first"], r["last"]) for r in record["elected_sets"]] == [
        (228172, 230375, 230378),
        (230378, 230379, 230381),
    ]
    # Two terms in the window: no single elected-set hash.
    assert record["elected_set_hash"] is None
    assert record["certificates"] == {"expected": 28, "verified": 28, "missing": 0, "rejected": []}


def test_own_sample_collection_is_judged():
    c = as_sample(collection("extended_term"))
    record, failures = judge(c)
    assert failures == [], failures
    assert record["sample"]["kind"] == "scheduled"
    assert record["collection_schema"] == st.SCHEMA
    assert all(v["counted"] for v in record["validators"].values())
    assert len(record["elected_sets"]) == 2


def test_single_set_window_has_one_elected_set_hash():
    c = as_sample(collection("normal"))
    c["range"] = [230379, 230381]
    c["window_blocks"] = 3
    for n in NODES:
        c["start_lookups"][n] = copy.deepcopy(collection("normal")["blocks"][n]["230379"]["lookup"])
        c["start_lookups"][n]["params"] = {"unixtime": c["sample"]["start"]}
    record, failures = judge(c)
    assert failures == []
    assert record["elected_set_hash"] == record["elected_sets"][0]["set_hash"]
    assert record["validators"][RARE]["in_set"] is True
    assert record["validators"][RARE]["signed_any"] is False
    assert record["validators"][RARE]["counted"] is False


@mldsa
def test_real_mldsa_verifier_agrees():
    record, failures = judge(collection("normal"), st.ch.mldsa44_verifier())
    assert failures == [] and all(v["counted"] for v in record["validators"].values())


# ---------------------------------------------------------------- red controls


def test_forged_signature_is_not_counted():
    c = collection("normal")
    for n in NODES:
        sigs = cert(c, n, 230378)["signatures"]
        flip(
            cert(c, n, 230378),
            next(i for i, x in enumerate(sigs) if x["validator_id"].startswith("Fe3qhN")),
        )
    record, failures = judge(c)
    assert failures == []
    assert record["validators"][RARE]["in_set"] is True
    assert record["validators"][RARE]["signed_any"] is False
    assert record["validators"][RARE]["counted"] is False
    assert all(record["validators"][v]["counted"] for v in OTHERS)
    assert len(record["certificates"]["rejected"]) == 4
    assert all("does not verify" in r[2] for r in record["certificates"]["rejected"])


@mldsa
def test_forged_signature_is_not_counted_with_real_mldsa():
    c = collection("normal")
    for n in NODES:
        flip(cert(c, n, 230378), 1)
    record, _ = judge(c, st.ch.mldsa44_verifier())
    assert record["validators"][RARE]["counted"] is False


def test_forged_certificate_on_one_node_leaves_the_others():
    c = collection("normal")
    flip(cert(c, "node-2", 230378), 1)
    record, _ = judge(c)
    assert record["validators"][RARE]["counted"] is True
    assert [r[:2] for r in record["certificates"]["rejected"]] == [["node-2", 230378]]


def test_a_verifier_that_rejects_everything_counts_nobody():
    record, failures = judge(collection("normal"), lambda pk, msg, sig: False)
    assert record is None and "no verified certificate" in failures[0]


def test_signer_outside_the_set_is_not_counted():
    c = collection("normal")
    foreign = base64.b64encode(b"\x07" * 32).decode()
    for n in NODES:
        sigs = cert(c, n, 230378)["signatures"]
        rare = next(x for x in sigs if x["validator_id"].startswith("Fe3qhN"))
        rare["validator_id"] = foreign
    record, failures = judge(c)
    assert failures == []
    assert "0707070707070707" not in "".join(record["validators"])
    assert record["validators"][RARE]["counted"] is False
    assert all(
        "signer not in the validator set" in r[2] for r in record["certificates"]["rejected"]
    )


def test_certificate_judged_against_the_header_selected_set_only():
    """A certificate whose own set source names another set is not counted."""
    c = collection("normal")
    for n in NODES:
        cert(c, n, 230378)["verification"]["validator_set_source"]["seqno"] = 230378
    record, _ = judge(c)
    assert record["validators"][RARE]["counted"] is False
    assert all(
        "differs from the header-selected set" in r[2] for r in record["certificates"]["rejected"]
    )


def test_certificate_with_another_session_commitment_is_not_counted():
    c = collection("normal")
    for n in NODES:
        cert(c, n, 230378)["cc_seqno"] += 1
    record, _ = judge(c)
    assert record["validators"][RARE]["counted"] is False


def test_missing_certificate_counts_as_not_signed():
    c = collection("normal")
    for n in NODES:
        error_answer(c["blocks"][n]["230378"]["signatures"])
    record, failures = judge(c)
    assert failures == []
    assert record["validators"][RARE]["in_set"] is True
    assert record["validators"][RARE]["counted"] is False
    assert record["certificates"]["missing"] == 4
    assert all(record["validators"][v]["counted"] for v in OTHERS)


def test_window_without_any_certificate_is_unjudgeable():
    c = collection("normal")
    for n in NODES:
        for s in c["blocks"][n].values():
            error_answer(s["signatures"])
    record, failures = judge(c)
    assert record is None and "cannot be judged" in failures[0]


# ---------------------------------------------------------------- unjudgeable samples


def test_nodes_disagreeing_on_a_header_are_unjudgeable():
    c = collection("normal")
    c["blocks"]["node-3"]["230376"]["header"]["answer"]["result"]["gen_utime"] += 1
    record, failures = judge(c)
    assert record is None
    assert "block 230376: headers differ across nodes or name another block" in failures


def test_missing_header_is_unjudgeable():
    c = collection("normal")
    error_answer(c["blocks"]["node-4"]["230377"]["header"])
    record, failures = judge(c)
    assert record is None and any("node-4/230377" in f for f in failures)


def test_other_zero_state_is_unjudgeable():
    c = collection("normal")
    genesis = copy.deepcopy(GENESIS)
    genesis["validator"]["zero_state"]["root_hash"] = base64.b64encode(b"\x01" * 32).decode()
    record, failures = st.judge(c, genesis, recorded, GLOBAL_ID)
    assert record is None and any("zero state differs" in f for f in failures)


def test_other_global_id_is_unjudgeable():
    record, failures = st.judge(collection("normal"), GENESIS, recorded, GLOBAL_ID + 1)
    assert record is None and any("global id" in f for f in failures)


def test_differing_set_bytes_are_unjudgeable():
    c = collection("normal")
    entry = c["config34"]["node-2"]["230378"]["answer"]["result"]["config"]
    entry["bytes"] = c["config34"]["node-2"]["228172"]["answer"]["result"]["config"]["bytes"]
    record, failures = judge(c)
    assert record is None
    assert any("ConfigParam 34 at source 230378 differs" in f for f in failures)


def test_start_lookup_disagreement_is_unjudgeable():
    c = as_sample(collection("normal"))
    c["start_lookups"]["node-2"] = copy.deepcopy(
        collection("normal")["blocks"]["node-2"]["230376"]["lookup"]
    )
    c["start_lookups"]["node-2"]["params"] = {"unixtime": c["sample"]["start"]}
    record, failures = judge(c)
    assert record is None and "nodes disagree on the block at the sample start time" in failures


def test_malformed_collections_are_refused():
    c = as_sample(collection("normal"))
    c["window_blocks"] = 600
    with pytest.raises(st.TallyError, match="window size"):
        judge(c)
    c = as_sample(collection("normal"))
    c["sample"]["id"] = "scheduled-forged"
    with pytest.raises(st.TallyError, match="not well formed"):
        judge(c)
    c = collection("normal")
    c["nodes"] = ["node-1"]
    with pytest.raises(st.TallyError, match="two distinct nodes"):
        judge(c)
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
    d = write_sample(tmp_path, "a", collection("normal"))
    first = st.tally([d], ledger, GENESIS, recorded, GLOBAL_ID)
    assert first[0]["result"] == "appended"
    before = ledger.read_bytes()
    assert st.tally([d], ledger, GENESIS, recorded, GLOBAL_ID)[0]["result"] == "unchanged"
    assert ledger.read_bytes() == before
    # The same sample with altered data: a different result is never written.
    altered = collection("normal")
    for n in NODES:
        flip(cert(altered, n, 230378), 1)
    d2 = write_sample(tmp_path, "b", altered)
    with pytest.raises(st.TallyError, match="already recorded with a different result"):
        st.tally([d2], ledger, GENESIS, recorded, GLOBAL_ID)
    # Altered bytes that do not change the signer outcome are refused as well.
    subtle = collection("normal")
    subtle["finished_utc"] = "2099-01-01T00:00:00Z"
    d3 = write_sample(tmp_path, "c", subtle)
    with pytest.raises(st.TallyError, match="append-only"):
        st.tally([d3], ledger, GENESIS, recorded, GLOBAL_ID)
    assert ledger.read_bytes() == before
    assert len(st.read_ledger(ledger)) == 1


def test_ledger_refuses_one_collection_under_two_sample_ids(tmp_path):
    ledger = tmp_path / "tally.jsonl"
    record, _ = judge(collection("normal"))
    assert st.append_record(ledger, record) == "appended"
    other = copy.deepcopy(record)
    other["sample"] = st.make_sample("scheduled", record["sample"]["start"])
    with pytest.raises(st.TallyError, match="already recorded as sample"):
        st.append_record(ledger, other)


def test_unjudgeable_sample_writes_nothing(tmp_path):
    ledger = tmp_path / "tally.jsonl"
    c = collection("normal")
    c["blocks"]["node-3"]["230376"]["header"]["answer"]["result"]["gen_utime"] += 1
    d = write_sample(tmp_path, "a", c)
    out = st.tally([d], ledger, GENESIS, recorded, GLOBAL_ID)
    assert out[0]["result"] == "unjudgeable" and not ledger.exists()


def test_corrupt_ledger_is_refused(tmp_path):
    ledger = tmp_path / "tally.jsonl"
    record, _ = judge(collection("normal"))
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


def test_summary_counts_threshold_and_pending():
    # 20 samples: A signs all, B misses 3 (17/20 = 85 %: PASS), C misses 4 (80 %: FAIL).
    records = [
        synthetic(T0 + i * GRID, {A: (True, True), B: (True, i >= 3), C: (True, i >= 4)})
        for i in range(20)
    ]
    expected = st.schedule(T0, T0 + 20 * GRID, [])
    out = st.summarize(records, expected)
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
    longer = st.schedule(T0, T0 + 22 * GRID, [])
    out = st.summarize(records, longer)
    assert out["pending_samples"] == [s["id"] for s in longer[20:]]
    assert out["validators"][A]["uptime_a2"] == "PENDING"
    assert out["validators"][A]["pending"] == 2
    # C cannot reach 85 % of 22 (19) even if both pending samples count.
    assert out["validators"][C]["uptime_a2"] == "FAIL"


def test_summary_not_elected_is_missed_and_roster_adds_never_elected_pools():
    records = [
        synthetic(T0, {A: (True, True)}),
        synthetic(T0 + GRID, {A: (True, True), B: (False, False)}),
    ]
    roster = {"schema": st.ROSTER_SCHEMA, "validators": [{"name": "op-c", "pool": f"-1:{C}"}]}
    out = st.summarize(records, roster=roster)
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
    out = st.summarize(records, excuses=excuses)
    v = out["validators"]
    assert (v[A]["assessed"], v[A]["counted"], v[A]["excused"]) == (3, 3, 1)
    assert (v[B]["assessed"], v[B]["counted"], v[B]["excused"]) == (2, 2, 2)
    assert v[B]["detail"]["excused"][1]["exception"] == "X3"
    # Without the file nothing is excused.
    assert st.summarize(records)["validators"][A]["missed"] == 1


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
        st.summarize(records, excuses={"schema": st.EXCUSES_SCHEMA, "excuses": [row]})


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


def test_collect_then_tally(tmp_path):
    fake = FakeNodes()
    config = tmp_path / "global.config.json"
    config.write_text(json.dumps(GENESIS))
    boundary = fake.c["boundary"]
    args = argparse.Namespace(
        start=[boundary],
        kind="scheduled",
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
    wall = Clock(boundary + 60.0)
    kwargs = dict(transport=fake, clock=wall, sleep=wall.sleep, now=wall, pacer_factory=fake.pacer)
    done = st.collect(args, **kwargs)
    assert done[0]["range"] == [230378, 230381]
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
    assert out[0]["counted"] == ALL
    record = st.read_ledger(ledger)[0]
    assert record["validators"][RARE]["signed_blocks"] == 1
    assert record["elected_set_hash"] is None


def test_collect_refuses_partial_directory_and_bad_arguments(tmp_path):
    fake = FakeNodes()
    sample = st.make_sample("scheduled", fake.c["boundary"])
    out = tmp_path / sample["id"]
    out.mkdir()
    (out / "journal.jsonl").write_text("")
    args = argparse.Namespace(rpc=list(fake.urls), blocks=4, genesis_config=None, lock_dir=None)
    with pytest.raises(st.TallyError, match="not empty"):
        st.collect_sample(args, sample, out)
    args.blocks = st.MAX_WINDOW + 1
    with pytest.raises(st.TallyError, match="--blocks"):
        st.collect_sample(args, sample, tmp_path / "new")
    args.blocks, args.rpc = 4, [args.rpc[0]]
    with pytest.raises(st.TallyError, match="two distinct"):
        st.collect_sample(args, sample, tmp_path / "new")


# ---------------------------------------------------------------- command line


def test_cli_tally_and_summary(tmp_path, capsys):
    config = tmp_path / "global.config.json"
    config.write_text(json.dumps(GENESIS))
    d = write_sample(tmp_path, "handover", collection("normal"))
    ledger = tmp_path / "tally.jsonl"
    argv = ["tally", "--sample", str(d), "--ledger", str(ledger), "--genesis-config", str(config)]
    assert st.main(argv + ["--global-id", str(GLOBAL_ID)], verify_fn=recorded) == 0
    assert json.loads(capsys.readouterr().out)[0]["result"] == "appended"
    assert st.main(["summary", "--ledger", str(ledger)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert sorted(summary["validators"]) == ALL
    assert all(v["uptime_a2"] == "PASS" for v in summary["validators"].values())
    assert st.main(["summary", "--ledger", str(ledger), "--from", "1"]) == 2
    assert "go together" in json.loads(capsys.readouterr().out)["refused"]
    assert (
        st.main(["schedule", "--from", "2026-12-06T00:00:00Z", "--to", "2026-12-07T00:00:00Z"]) == 0
    )
    assert len(json.loads(capsys.readouterr().out)) == 6
