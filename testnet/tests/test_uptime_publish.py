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
