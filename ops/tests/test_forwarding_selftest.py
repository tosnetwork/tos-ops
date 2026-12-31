"""Forwarding applicants supply their own external UDP ingress proof."""

import argparse
import hashlib
import json

import pytest
import tos_apply as ta
import tos_bundle as tb
import tos_lib as lib
from test_onefile_submission import (
    ANSWERS,
    COMMITS,
    PROFILE,
    REVISIONS,
    TOS_ROOT,
    addr,
    coordinator,
    good_host,
    intake,
    ok_bundle,
    preflight_report,
    roster,
)
from test_onefile_submission import (
    code as code,
)


def udp_report(node="ext-01", status="PASS", standby=False):
    report = json.loads(preflight_report(node, "1.2.3.4"))
    if standby:
        report["roles"].append("archive")
        report["floor"]["min_disk_free_gib"] = 320
    checks = ("udp:30001", "udp:31001") if status != "missing" else ("udp",)
    report["results"] += [
        {
            "host": node,
            "check": check,
            "status": status if status != "missing" else "WARN",
            "detail": "external probe",
        }
        for check in checks
    ]
    return report


@pytest.mark.parametrize("kind", ["seat", "standby"])
@pytest.mark.parametrize("mode", ["yes", "forwarding", "unknown"])
def test_only_forwarding_notices_include_self_probe_commands(kind, mode):
    entry = {"name": "operator", "seat": 1, "standby": 1, "public_ipv4": mode}
    common = (entry, "ext-01", "validator", addr("owner"), "<coordinator>")
    text = (
        ta.seat_notice(*common, REVISIONS)
        if kind == "seat"
        else ta.standby_notice(*common, PROFILE, REVISIONS)
    )
    assert ("--listen-seconds 120" in text) == (mode == "forwarding")
    if mode == "forwarding":
        for value in (
            "--expect-from <SENDER_NAME>@<SENDER_IPV4>",
            "--send-probes",
            "same tos-ops commit",
            "public IPv4",
            "--preflight",
            "first bundle",
            "udp:30001",
            "udp:31001",
        ):
            assert value in text
        assert ("--role archive" in text) == (kind == "standby")
    assert REVISIONS in text


@pytest.mark.parametrize("mode", ["yes", "forwarding"])
@pytest.mark.parametrize("status", ["PASS", "WARN", "FAIL", "missing"])
@pytest.mark.parametrize("standby", [False, True])
def test_intake_uses_filed_forwarding_answer(code, tmp_path, mode, status, standby):
    # Construct a bundle normally, then replace its public report as an untrusted
    # submitter could; intake must not rely on bundle's own build-time validation.
    report = udp_report(status=status, standby=standby)
    good = udp_report(standby=standby)
    bundle = ok_bundle(code, "ext-01", preflight=tb.json_bytes(good), standby=standby)
    files = tb.read_tar(bundle)
    files[tb.PREFLIGHT] = tb.json_bytes(report)
    meta = json.loads(files[tb.MANIFEST])

    meta["files"][tb.PREFLIGHT]["sha256"] = hashlib.sha256(files[tb.PREFLIGHT]).hexdigest()
    meta["files"][tb.PREFLIGHT]["size"] = len(files[tb.PREFLIGHT])
    files[tb.MANIFEST] = tb.json_bytes(meta)
    nodes = roster("ext-01")
    nodes["ext-01"]["public_ipv4"] = mode
    nodes["ext-01"]["status"] = "standby" if standby else "seated"
    rows = intake(
        tmp_path, code, {"ext-01": tb.pack_files(tb.BUNDLE_FILES["preparation"], files)}, nodes
    )
    row = rows["ext-01"]
    refused = status == "FAIL" or (mode == "forwarding" and status != "PASS")
    assert row["status"] == ("failed" if refused else "accepted"), row
    if mode == "forwarding" and status != "PASS":
        assert "--listen-seconds 120" in row["reply"]
        assert "--expect-from <SENDER_NAME>@<SENDER_IPV4>" in row["reply"]
        assert "--send-probes" in row["reply"]
        assert "--preflight /tmp/preflight-udp-ext-01.json" in row["reply"]


def test_intake_cannot_silently_treat_an_old_roster_as_non_forwarding(code, tmp_path):
    nodes = roster("ext-01")
    nodes["ext-01"].pop("public_ipv4", None)
    row = intake(tmp_path, code, {"ext-01": ok_bundle(code, "ext-01")}, nodes)["ext-01"]
    assert row["status"] == "failed"
    assert "filed application" in row["reply"]


def test_filed_application_answer_reaches_selection_roster_and_notices(tmp_path, monkeypatch):
    class Elections:
        @staticmethod
        def previous_wallets(args):
            return []

        @staticmethod
        def ensure_pool_owner(args, node, global_id, previous):
            return addr(node)

    monkeypatch.setattr(coordinator, "elections_module", lambda: Elections)
    apps = tmp_path / "apps"
    for i, mode in enumerate(("yes", "forwarding")):
        host = json.loads(good_host(public_ipv4=mode, disk_free_gib=400))
        answers = dict(
            ANSWERS,
            discord_handle=f"operator_{i}",
            operator_label=f"operator-{i}",
        )
        data = ta.pack(ta.check_answers(answers), host, [], PROFILE["network"])
        package = tmp_path / f"apply-{i}.tar"
        package.write_bytes(data)
        assert (
            coordinator.main(
                [
                    "apply-file",
                    str(package),
                    "--into",
                    str(apps),
                    "--received",
                    f"2026-12-01T10:0{i}:00Z",
                ]
            )
            == 0
        )
    out = tmp_path / "selection"
    coordinator.main(
        [
            "intake-apply",
            str(apps),
            "--out",
            str(out),
            "--seats",
            "1",
            "--ceremony",
            str(tmp_path / "ceremony"),
            "--tos-root",
            str(TOS_ROOT),
            "--fift",
            "unused",
            *COMMITS,
        ]
    )
    selected = json.loads((out / "seats.json").read_text())
    assert selected["standby"][0]["public_ipv4"] == "forwarding"
    assert "prove ingress yourself" in selected["standby"][0]["notes"][0]
    nodes = tb.load_roster(out / "roster.json")
    assert nodes["ext-01"]["public_ipv4"] == "yes"
    assert nodes["sb-01"]["public_ipv4"] == "forwarding"
    notices = list((out / "notifications").glob("standby-*.txt"))
    assert "--listen-seconds 120" in notices[0].read_text()
    # Existing roster identities are reused when the filed answers are refreshed.
    prior = nodes["sb-01"]["pool_owner"]
    nodes["sb-01"].pop("public_ipv4")
    coordinator.save_roster(out / "roster.json", nodes)
    coordinator.cmd_roster(
        argparse.Namespace(
            profile=lib.PROFILE_PATH,
            seats=out / "seats.json",
            labels=out / "labels.json",
            out=out / "roster.json",
            ceremony=str(tmp_path / "ceremony"),
            tos_root=str(TOS_ROOT),
            fift="unused",
            prefix="ext",
            vacate=[],
            promote=[],
            previous_ceremony=[],
        )
    )
    repaired = tb.load_roster(out / "roster.json")["sb-01"]
    assert repaired["public_ipv4"] == "forwarding" and repaired["pool_owner"] == prior


@pytest.mark.parametrize("port", [30001, 31001])
@pytest.mark.parametrize("shape", ["WARN", "missing", "duplicate"])
def test_each_forwarding_port_requires_one_pass(code, tmp_path, port, shape):
    report = udp_report()
    line = next(r for r in report["results"] if r["check"] == f"udp:{port}")
    if shape == "missing":
        report["results"].remove(line)
    elif shape == "duplicate":
        report["results"].append(dict(line))
    else:
        line["status"] = shape
    bundle = ok_bundle(code, "ext-01", preflight=tb.json_bytes(report))
    nodes = roster("ext-01")
    nodes["ext-01"]["public_ipv4"] = "forwarding"
    row = intake(tmp_path, code, {"ext-01": bundle}, nodes)["ext-01"]
    assert row["status"] == "failed"
    assert f"udp:{port} PASS" in row["reply"]


def test_forwarding_reply_uses_profile_install_root(request, tmp_path, monkeypatch):
    pool_code = request.getfixturevalue("code")
    report = udp_report(status="missing")
    bundle = ok_bundle(pool_code, "ext-01", preflight=tb.json_bytes(report))
    nodes = roster("ext-01")
    nodes["ext-01"]["public_ipv4"] = "forwarding"

    def reply():
        row = intake(tmp_path, pool_code, {"ext-01": bundle}, nodes)["ext-01"]
        assert row["status"] == "failed"
        return row["reply"]

    original = reply()
    assert "sudo python3 /opt/tos-testnet/scripts/preflight.py --local" in original
    monkeypatch.setitem(PROFILE, "kind", "mainnet")
    assert reply() == original.replace("/opt/tos-testnet/", "/opt/tos/")
