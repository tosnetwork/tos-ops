"""Synthetic ledger to public projection; no hosts, keys or applications."""

import base64
import copy
import json
from pathlib import Path

import pytest
import uptime_publish as pub
from test_signer_tally import st

START = st.parse_time("2026-12-06T00:00:00Z")
ZERO = (
    "-1",
    "-9223372036854775808",
    "0",
    base64.b64encode(bytes.fromhex("a" * 64)).decode(),
    base64.b64encode(bytes.fromhex("b" * 64)).decode(),
)


def synthetic(tmp_path):
    ids = [str(i) * 64 for i in range(1, 4)]
    roster = {
        "schema": st.ROSTER_SCHEMA,
        "validators": [
            {"name": name, "pool": "-1:" + vid, "discord": "PRIVATE-CANARY"}
            for name, vid in zip(["ext-01", "ext-02", "sb-03"], ids, strict=True)
        ],
    }
    samples = st.schedule(START, START + 3 * st.GRID_SECONDS, [START])
    records = []
    for sample in samples[:2]:
        records.append(
            {
                "schema": st.RECORD_SCHEMA,
                "sample": sample,
                "global_id": 2,
                "zero_state": list(ZERO),
                "validators": {
                    vid: {
                        "in_set": i == 0 or sample["kind"] == "scheduled",
                        "signed_any": i == 0,
                        "key_ids": ["c" * 64],
                        "adnl": ["d" * 64],
                    }
                    for i, vid in enumerate(ids[:2])
                },
            }
        )
    (tmp_path / "standby-set.json").write_text(json.dumps([{"validator_id": ids[2]}]))
    (tmp_path / "genesis-set.json").write_text("[]")
    probes = [
        {
            "sample_utc": st.ch.utc(START),
            "scheduled_sample": True,
            "rows": [{"node": "sb-03", "address": "PRIVATE-CANARY", "status": "synced"}],
        }
    ]
    return records, samples, roster, probes


def project(tmp_path, **kw):
    records, samples, roster, probes = synthetic(tmp_path)
    args = dict(
        st=st,
        records=records,
        expected=samples,
        roster=roster,
        excuses={
            "schema": st.EXCUSES_SCHEMA,
            "excuses": [
                {
                    "sample": samples[-1]["id"],
                    "exception": "X2",
                    "validators": ["ext-02"],
                    "reason": "PRIVATE-CANARY",
                    "evidence": "PRIVATE-CANARY",
                }
            ],
        },
        ceremony=tmp_path,
        probes=probes,
        zero=ZERO,
        global_id=2,
        now=START + 2 * st.GRID_SECONDS,
    )
    args.update(kw)
    return pub.project(**args)


def test_public_projection_and_fixture(tmp_path):
    value = project(tmp_path)
    assert value["validators"][0]["samples"][0]["state"] == "signed"
    assert value["validators"][1]["samples"][0]["state"] == "not-elected"
    standby = value["validators"][2]
    assert standby["samples"][0]["state"] == "signed"  # same-time handover probe
    assert standby["samples"][1]["probe"] == "synced"
    assert standby["samples"][1]["state"] == "signed"
    assert value["samples"][-1]["status"] == "PENDING"
    assert "PRIVATE-CANARY" not in json.dumps(value)
    assert value["validators"][0]["uptime"]["percent"] == 50
    fixture = Path(__file__).parent / "data/validators-uptime.v1.json"
    assert value == json.loads(fixture.read_text())


@pytest.mark.parametrize("level", ["root", "network", "validator", "sample", "cell", "uptime"])
def test_serializer_refuses_extra_fields(tmp_path, level):
    value = project(tmp_path)
    target = {
        "root": value,
        "network": value["network"],
        "validator": value["validators"][0],
        "sample": value["samples"][0],
        "cell": value["validators"][0]["samples"][0],
        "uptime": value["validators"][0]["uptime"],
    }[level]
    target["discord_handle"] = "PRIVATE-CANARY"
    with pytest.raises(ValueError, match="extra field"):
        pub.write_public(tmp_path / "public.json", value)
    assert not (tmp_path / "public.json").exists()


def test_network_mismatch_refused(tmp_path):
    with pytest.raises(ValueError, match="network identity"):
        project(tmp_path, global_id=3)


def test_excuse_prose_never_published(tmp_path):
    value = project(
        tmp_path,
        excuses={
            "schema": st.EXCUSES_SCHEMA,
            "excuses": [
                {
                    "sample": st.sample_id("scheduled", START),
                    "exception": "X2",
                    "validators": ["ext-01"],
                    "reason": "PRIVATE-CANARY",
                    "evidence": "PRIVATE-CANARY",
                }
            ],
        },
    )
    assert value["validators"][0]["samples"][1]["state"] == "excused"
    assert "PRIVATE-CANARY" not in json.dumps(value)


def test_promotion_first_term_and_vacancy(tmp_path):
    synthetic(tmp_path)
    (tmp_path / "promotions.jsonl").write_text(
        json.dumps(
            {
                "validator_id": "3" * 64,
                "state": "complete",
                "utc": START + 1,
                "election_id": START + st.GRID_SECONDS,
            }
        )
        + "\n"
    )
    (tmp_path / "vacancies.jsonl").write_text(
        json.dumps(
            {
                "validator_id": "1" * 64,
                "state": "complete",
                "utc": START + st.GRID_SECONDS,
                "election_id": START + st.GRID_SECONDS,
                "reason": "PRIVATE-CANARY",
            }
        )
        + "\n"
    )
    value = project(tmp_path)
    assert value["validators"][2]["role"] == "seat"
    assert value["validators"][2]["samples"][1]["state"] == "signed"
    assert value["validators"][2]["samples"][2]["state"] == "pending"
    assert not value["validators"][0]["samples"][2]["assessed"]
    assert "PRIVATE-CANARY" not in json.dumps(value)


def test_not_elected_is_assessed_miss_and_stall_ruling(tmp_path):
    records, samples, roster, probes = synthetic(tmp_path)
    records[0]["validators"].pop("1" * 64)
    value = pub.project(st, records, samples, roster, None, tmp_path, probes, ZERO, 2, START)
    assert value["validators"][0]["samples"][0]["state"] == "not-elected"
    assert value["validators"][0]["uptime"]["missed"] == 1
    value = project(
        tmp_path,
        excuses={
            "schema": st.EXCUSES_SCHEMA,
            "excuses": [
                {
                    "sample": samples[-1]["id"],
                    "exception": "X1",
                    "validators": ["sb-03"],
                    "effect": "missed",
                    "reason": "private",
                    "evidence": "private",
                }
            ],
        },
    )
    assert value["validators"][2]["samples"][-1]["state"] == "missed"


def test_future_samples_and_duplicate_probes(tmp_path):
    value = project(tmp_path, now=START - 1)
    assert not value["samples"]
    assert all(v["uptime"]["percent"] is None for v in value["validators"])
    _, _, _, probes = synthetic(tmp_path)
    with pytest.raises(ValueError, match="duplicate standby probe"):
        project(tmp_path, probes=probes * 2)


def test_deterministic_atomic_publication(tmp_path):
    value = project(tmp_path)
    target = tmp_path / "validators-uptime.v1.json"
    pub.write_public(target, value)
    first = target.read_bytes()
    pub.write_public(target, copy.deepcopy(value))
    assert target.read_bytes() == first == st.canonical(value) + b"\n"
    assert target.stat().st_mode & 0o777 == 0o644
    assert not list(tmp_path.glob(".uptime-*"))


def test_cli_publish_uses_the_same_projection(tmp_path, monkeypatch, capsys):
    records, samples, roster, probes = synthetic(tmp_path)
    ledger, roster_path, genesis, probe_path = [
        tmp_path / n for n in ("ledger", "roster", "genesis", "probes")
    ]
    ledger.write_text("".join(json.dumps(r) + "\n" for r in records))
    roster_path.write_text(json.dumps(roster))
    genesis.write_text(
        json.dumps(
            {
                "validator": {
                    "zero_state": dict(
                        zip(
                            ("workchain", "shard", "seqno", "root_hash", "file_hash"),
                            ZERO,
                            strict=True,
                        )
                    )
                }
            }
        )
    )
    config = json.loads(genesis.read_text())
    config["validator"]["zero_state"]["seqno"] = 0
    config["validator"]["zero_state"]["workchain"] = -1
    genesis.write_text(json.dumps(config))
    probe_path.write_text("".join(json.dumps(p) + "\n" for p in probes))
    output = tmp_path / "validators-uptime.v1.json"
    monkeypatch.setattr(st.time, "time", lambda: START + 2 * st.GRID_SECONDS)
    assert (
        st.main(
            [
                "publish",
                "--ledger",
                str(ledger),
                "--roster",
                str(roster_path),
                "--ceremony",
                str(tmp_path),
                "--genesis-config",
                str(genesis),
                "--global-id",
                "2",
                "--standby-probes",
                str(probe_path),
                "--from",
                str(START),
                "--to",
                str(START + 3 * st.GRID_SECONDS),
                "--handover",
                str(START),
                "--out",
                str(output),
            ]
        )
        == 0
    )
    assert json.loads(output.read_text()) == project(tmp_path, excuses=None)
    assert json.loads(capsys.readouterr().out)["ok"]


def test_publication_failure_keeps_previous_generation(tmp_path, monkeypatch):
    value = project(tmp_path)
    target = tmp_path / "public.json"
    target.write_text("previous")

    def fail(*_):
        raise OSError("simulated publication failure")

    monkeypatch.setattr(pub.os, "replace", fail)
    with pytest.raises(OSError, match="simulated"):
        pub.write_public(target, value)
    assert target.read_text() == "previous"
    assert not list(tmp_path.glob(".uptime-*"))


def test_promotion_probe_until_elected_term(tmp_path):
    records, samples, roster, probes = synthetic(tmp_path)
    election = START + 2 * st.GRID_SECONDS
    (tmp_path / "promotions.jsonl").write_text(
        json.dumps(
            {
                "validator_id": "3" * 64,
                "state": "complete",
                "utc": START + 1,
                "election_id": election,
            }
        )
        + "\n"
    )
    probes.append(
        {
            "sample_utc": st.ch.utc(START + st.GRID_SECONDS),
            "scheduled_sample": True,
            "rows": [{"node": "sb-03", "status": "synced"}],
        }
    )
    value = pub.project(st, records, samples, roster, None, tmp_path, probes, ZERO, 2, election)
    assert value["validators"][2]["samples"][2]["state"] == "signed"
    assert value["validators"][2]["samples"][3]["state"] == "pending"


def test_late_probe_and_private_operator_label_refused(tmp_path):
    _, _, roster, probes = synthetic(tmp_path)
    probes[0]["rows"][0]["probed_utc"] = st.ch.utc(START + 1900)
    with pytest.raises(ValueError, match="capture window"):
        project(tmp_path, probes=probes)
    roster["validators"][0]["operator_label"] = "Private Organization"
    with pytest.raises(ValueError, match="identifier"):
        project(tmp_path, roster=roster)


def test_omitted_ledger_validator_refused(tmp_path):
    records, samples, roster, probes = synthetic(tmp_path)
    roster["validators"] = roster["validators"][1:]
    with pytest.raises(ValueError, match="roster omits"):
        pub.project(st, records, samples, roster, None, tmp_path, probes, ZERO, 2, START)


def test_public_file_bound_before_writing(tmp_path, monkeypatch):
    value = project(tmp_path)
    monkeypatch.setattr(pub, "MAX_PUBLIC_BYTES", 10)
    with pytest.raises(ValueError, match="8 MiB"):
        pub.write_public(tmp_path / "public.json", value)
    assert not (tmp_path / "public.json").exists()
    assert not list(tmp_path.glob(".uptime-*"))


def test_unscheduled_handover_probe_never_borrowed_from_another_time(tmp_path):
    records, _, roster, probes = synthetic(tmp_path)
    samples = st.schedule(START, START + 3 * st.GRID_SECONDS, [START, START + 3600])
    value = pub.project(st, records, samples, roster, None, tmp_path, probes, ZERO, 2, START + 3600)
    assert value["validators"][2]["samples"][0]["state"] == "signed"
    assert value["validators"][2]["samples"][2]["state"] == "pending"
    probes.append(
        {
            "sample_utc": st.ch.utc(START + 3600),
            "scheduled_sample": False,
            "rows": [{"node": "sb-03", "status": "synced"}],
        }
    )
    value = pub.project(st, records, samples, roster, None, tmp_path, probes, ZERO, 2, START + 3600)
    assert value["validators"][2]["samples"][2]["state"] == "signed"


def test_ambiguous_probe_time_refused(tmp_path):
    records, _, roster, _ = synthetic(tmp_path)
    samples = st.schedule(START, START + st.GRID_SECONDS, [START + 600])
    probes = [
        {
            "sample_utc": st.ch.utc(START + 900),
            "scheduled_sample": True,
            "rows": [{"node": "sb-03", "status": "synced"}],
        }
    ]
    with pytest.raises(ValueError, match="ambiguously"):
        pub.project(st, records, samples, roster, None, tmp_path, probes, ZERO, 2, START + 900)


def test_term_history_signing_delinq_and_unprovided_profile(tmp_path):
    value = project(tmp_path, now=START)
    first, second, standby = value["validators"]
    assert first["signing"] == {
        "credits": 2,
        "ratio_to_best": 100.0,
        "delinquent": False,
        "last_signed_sample": st.sample_id("handover", START),
        "last_signed_at": START,
    }
    assert second["signing"]["delinquent"] is True
    assert standby["signing"]["delinquent"] is None
    assert standby["signing"]["credits"] == 0  # a probe is never signing credit
    assert first["term_history"][0]["uptime"] == first["uptime"]
    assert first["public_profile"] == dict(website=None, description=None, icon=None)
    assert (
        project(tmp_path)["validators"][0]["signing"]["delinquent"] is None
    )  # latest window pending


def test_terminal_sort_filter_and_json_passthrough(tmp_path, capsys):
    value = project(tmp_path)
    text = pub.terminal(value, "standby", "name")
    assert "sb-03" in text and "ext-01" not in text
    assert "not chain authority" in text
    target = tmp_path / "public.json"
    pub.write_public(target, value)
    assert st.main(["view", "--file", str(target), "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == value
    assert st.main(["view", "--file", str(target), "--sort", "credits"]) == 0
    assert "CREDITS" in capsys.readouterr().out


def test_thirteen_term_history_and_chain_console_identity(tmp_path):
    records, _, roster, probes = synthetic(tmp_path)
    expected = st.schedule(START, START + 13 * 86400, [START + i * 86400 for i in range(13)])
    value = pub.project(st, records, expected, roster, None, tmp_path, probes, ZERO, 2, START)
    assert len(value["terms"]) == len(value["validators"][0]["term_history"]) == 13
    assert value["validators"][0]["term_history"][0]["signing_credits"] == 2
    assert value["validators"][2]["term_history"][0]["signing_assessed"] == 0
    assert value["validators"][0]["term_history"][-1]["uptime"]["percent"] is None
    chain = {
        "result": {
            "version": 1,
            "network": value["network"],
            "observed_mc_seqno": 42,
            "elected_count": 1,
            "total_weight": "100",
            "halting": {"coefficient": 1},
            "control": {"coefficient": 1},
            "validators": [
                {
                    "validator_id": "1" * 64,
                    "weight": "100",
                    "active_stake": "1000000000",
                    "held_stake": "2000000000",
                    "returned_credit": "0",
                    "production": {"ratio": None},
                    "protocol_reports": [{"version": 16, "capabilities": "9223372036854775808"}],
                    "rewards": [{"realized_reward": "500000000"}],
                    "location": {"public_address": ".".join(map(str, [8, 8, 4, 4]))},
                }
            ],
        }
    }
    text = pub.terminal(value, chain=chain)
    assert "Chain block 42" in text and "1 TOS" in text and "score" in text
    assert "v16/caps 9223372036854775808" in text
    assert "realized rewards: 0.5 TOS" in text and "client release: not broadcast" in text
    assert "observed public address: " + ".".join(map(str, [8, 8, 4, 4])) in text
    chain["result"]["validators"][0]["location"]["public_address"] = "127.0.0.1"
    with pytest.raises(ValueError, match="not public"):
        pub.terminal(value, chain=chain)
    chain["result"]["network"] = dict(value["network"], global_id=3)
    with pytest.raises(ValueError, match="different networks"):
        pub.terminal(value, chain=chain)


def test_profile_and_funding_never_copy_private_fields(tmp_path):
    (tmp_path / "pools.json").write_text(
        json.dumps(
            {
                "ext-01": {
                    "principal_sent": True,
                    "organization": "PRIVATE-CANARY",
                    "contact": "PRIVATE-CANARY",
                }
            }
        )
    )
    value = project(tmp_path)
    assert value["validators"][0]["funding_state"] == "funded"
    assert "PRIVATE-CANARY" not in json.dumps(value)
    value["validators"][0]["public_profile"]["description"] = "PRIVATE-CANARY"
    with pytest.raises(ValueError):
        pub.write_public(tmp_path / "public.json", value)


def test_half_up_percent_and_missing_signatures_do_not_become_healthy():
    cells = [{"state": "signed" if i == 0 else "missed", "assessed": True} for i in range(32)]
    assert pub.totals(cells)["percent"] == 3.13


def judged_ledger(tmp_path, signed, total=42, handovers=()):
    """One validator, `total` judged scheduled samples (plus any handover
    samples), the first `signed` signed."""
    vid = "7" * 64
    roster = {"schema": st.ROSTER_SCHEMA, "validators": [{"name": "ext-07", "pool": "-1:" + vid}]}
    samples = st.schedule(START, START + total * st.GRID_SECONDS, list(handovers))
    assert len(samples) == total + len(handovers)
    records = [
        {
            "schema": st.RECORD_SCHEMA,
            "sample": sample,
            "global_id": 2,
            "zero_state": list(ZERO),
            "validators": {
                vid: {
                    "in_set": True,
                    "signed_any": i < signed,
                    "key_ids": ["c" * 64],
                    "adnl": ["d" * 64],
                }
            },
        }
        for i, sample in enumerate(samples)
    ]
    (tmp_path / "standby-set.json").write_text("[]")
    (tmp_path / "genesis-set.json").write_text("[]")
    return dict(
        st=st,
        records=records,
        expected=samples,
        roster=roster,
        excuses=None,
        ceremony=tmp_path,
        probes=[],
        zero=ZERO,
        global_id=2,
        now=START + total * st.GRID_SECONDS,
    )


def published(tmp_path, signed, total=42, handovers=(), **kw):
    args = judged_ledger(tmp_path, signed, total, handovers)
    args.update(kw)
    value = pub.project(**args)
    summary = st.summarize(
        args["records"],
        args["expected"],
        args["roster"],
        None,
        value["threshold_percent"],
    )
    row = value["validators"][0]
    # The public verdict never disagrees with the tally's own decision.
    assert row["uptime"]["result"] == summary["validators"][row["validator_id"]]["uptime_a2"]
    return value, row["uptime"]


def test_threshold_decides_the_published_verdict(tmp_path):
    at80, uptime80 = published(tmp_path, 35, threshold_percent=80)
    at85, uptime85 = published(tmp_path, 35, threshold_percent=85)
    assert (uptime80["signed"], uptime80["assessed"]) == (35, 42)
    assert uptime80["result"] == "PASS"
    assert uptime85["result"] == "FAIL"
    assert at80["threshold_percent"] == 80 and at85["threshold_percent"] == 85
    pub.validate(at80)
    history = at80["validators"][0]["term_history"]
    assert all(h["uptime"]["result"] in ("PASS", "FAIL", "PENDING") for h in history)


@pytest.mark.parametrize(
    "threshold,required", [(80, 34), (85, 36), (1, 1), (100, 42), (79, 34), (81, 35)]
)
def test_threshold_boundary_is_the_ceiling(tmp_path, threshold, required):
    assert required == -(-threshold * 42 // 100)
    _, exact = published(tmp_path, required, threshold_percent=threshold)
    assert exact["result"] == "PASS"
    _, short = published(tmp_path, required - 1, threshold_percent=threshold)
    assert short["result"] == "FAIL"


def test_threshold_defaults_to_the_december_5_figure(tmp_path):
    value, uptime = published(tmp_path, 35)
    assert value["threshold_percent"] == st.DEFAULT_THRESHOLD == 85
    assert uptime["result"] == "FAIL"
    assert project(tmp_path)["threshold_percent"] == 85


@pytest.mark.parametrize("bad", [0, 101, -1, True, False, 80.0, "80"])
def test_threshold_out_of_range_or_not_an_integer_refused(tmp_path, bad):
    with pytest.raises(st.TallyError, match="must be an integer from 1 to 100"):
        project(tmp_path, threshold_percent=bad)


def test_schema_accepts_any_integer_threshold_from_1_to_100(tmp_path):
    value = project(tmp_path, threshold_percent=80)
    for good in (1, 80, 85, 100):
        value["threshold_percent"] = good
        pub.validate(value)
    for bad in (0, 101, -5):
        value["threshold_percent"] = bad
        with pytest.raises(ValueError, match="out of range"):
            pub.validate(value)
    for bad in (80.0, "80", True, None):
        value["threshold_percent"] = bad
        with pytest.raises(ValueError, match="wrong type"):
            pub.validate(value)
    rule = json.loads(pub.SCHEMA_PATH.read_text())["properties"]["threshold_percent"]
    assert rule == {"type": "integer", "minimum": 1, "maximum": 100}


def test_terminal_prints_the_published_threshold(tmp_path, capsys):
    value = project(tmp_path, threshold_percent=80)
    text = pub.terminal(value)
    assert "| threshold 80%" in text and "85%" not in text
    target = tmp_path / "public.json"
    pub.write_public(target, value)
    assert st.main(["view", "--file", str(target)]) == 0
    assert "| threshold 80%" in capsys.readouterr().out


def cli_publish(tmp_path, *extra):
    args = judged_ledger(tmp_path, 35)
    ledger, roster_path, genesis = [tmp_path / n for n in ("ledger", "roster", "genesis")]
    ledger.write_text("".join(json.dumps(r) + "\n" for r in args["records"]))
    roster_path.write_text(json.dumps(args["roster"]))
    zero = dict(zip(("workchain", "shard", "seqno", "root_hash", "file_hash"), ZERO, strict=True))
    zero.update(workchain=-1, seqno=0)
    genesis.write_text(json.dumps({"validator": {"zero_state": zero}}))
    output = tmp_path / "out.json"
    code = st.main(
        [
            "publish",
            "--ledger",
            str(ledger),
            "--roster",
            str(roster_path),
            "--ceremony",
            str(tmp_path),
            "--genesis-config",
            str(genesis),
            "--global-id",
            "2",
            "--from",
            str(START),
            "--to",
            str(START + 42 * st.GRID_SECONDS),
            "--out",
            str(output),
            *extra,
        ]
    )
    return code, output


def test_cli_publish_threshold_option(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(st.time, "time", lambda: START + 42 * st.GRID_SECONDS)
    code, output = cli_publish(tmp_path, "--threshold-percent", "80")
    assert code == 0
    value = json.loads(output.read_text())
    assert value["threshold_percent"] == 80
    assert value["validators"][0]["uptime"]["result"] == "PASS"
    capsys.readouterr()
    output.unlink()
    code, output = cli_publish(tmp_path)
    assert code == 0
    value = json.loads(output.read_text())
    assert value["threshold_percent"] == 85
    assert value["validators"][0]["uptime"]["result"] == "FAIL"
    capsys.readouterr()
    output.unlink()
    for bad in ("0", "101"):
        code, output = cli_publish(tmp_path, "--threshold-percent", bad)
        assert code == 2
        assert json.loads(capsys.readouterr().out) == {
            "ok": False,
            "refused": "--threshold-percent must be an integer from 1 to 100",
        }
        assert not output.exists()
    with pytest.raises(SystemExit):
        cli_publish(tmp_path, "--threshold-percent", "eighty")


def test_per_term_verdicts_follow_the_threshold(tmp_path):
    # Two terms, each a handover sample plus 21 scheduled samples (22). The
    # validator signs the first 40 samples: term 1 has 22/22, term 2 has 18/22.
    second = START + 21 * st.GRID_SECONDS
    verdicts = {}
    for threshold in (80, 85):
        value, overall = published(
            tmp_path, 40, handovers=(START, second), threshold_percent=threshold
        )
        terms = value["validators"][0]["term_history"]
        assert [t["term_id"] for t in terms] == [1, 2]
        for term in terms:
            uptime = term["uptime"]
            required = -(-threshold * uptime["assessed"] // 100)
            assert uptime["result"] == ("PASS" if uptime["signed"] >= required else "FAIL")
        verdicts[threshold] = (overall["result"], [t["uptime"] for t in terms])
    term2_80, term2_85 = verdicts[80][1][1], verdicts[85][1][1]
    assert (term2_80["signed"], term2_80["assessed"]) == (18, 22)
    assert term2_80["result"] == "PASS"  # ceil(0.80 * 22) = 18
    assert term2_85["result"] == "FAIL"  # ceil(0.85 * 22) = 19
    assert verdicts[80][1][0]["result"] == verdicts[85][1][0]["result"] == "PASS"


def test_a_judged_sample_names_the_block_range_it_was_read_from(tmp_path):
    records, _, _, _ = synthetic(tmp_path)
    records[0]["range"] = [1200, 1799]
    value = project(tmp_path, records=records)
    first, second, pending = value["samples"][0], value["samples"][1], value["samples"][-1]
    assert (first["status"], first["first_seqno"], first["last_seqno"]) == ("judged", 1200, 1799)
    # A record written before the range was kept, and a sample not judged yet,
    # carry no range: nothing is inferred.
    assert second["status"] == "judged" and "first_seqno" not in second
    assert "last_seqno" not in second
    assert pending["status"] == "PENDING" and "first_seqno" not in pending
    pub.validate(value)


def test_a_one_block_range_is_published(tmp_path):
    records, _, _, _ = synthetic(tmp_path)
    records[0]["range"] = [7, 7]
    sample = project(tmp_path, records=records)["samples"][0]
    assert (sample["first_seqno"], sample["last_seqno"]) == (7, 7)


@pytest.mark.parametrize(
    "bad",
    [
        [1799, 1200],
        [0, 5],
        [1200],
        [1200, 1799, 1800],
        [1200, "1799"],
        [True, 5],
        "1200-1799",
        None,
    ],
)
def test_a_malformed_block_range_refuses_publication(tmp_path, bad):
    records, _, _, _ = synthetic(tmp_path)
    records[0]["range"] = bad
    with pytest.raises(ValueError, match="block range"):
        project(tmp_path, records=records)


def test_the_schema_refuses_a_block_height_that_is_not_a_positive_integer(tmp_path):
    value = project(tmp_path)
    for bad in (0, -1, "12", 1.5, None):
        broken = copy.deepcopy(value)
        broken["samples"][0]["first_seqno"] = bad
        with pytest.raises(ValueError):
            pub.validate(broken)
