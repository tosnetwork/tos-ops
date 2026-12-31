"""The one-file application (apply), the Dec 3 bundle, the Dec 4 final bundle and their intake.

Synthetic inputs only: fake host facts, fake release files, random public keys.
The pool derivation is the real one, with the pinned code from TOS_ROOT.
"""

import argparse
import hashlib
import importlib.util
import io
import json
import math
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
import tos_apply as ta
import tos_bundle as tb
import tos_lib as lib
from ops_support import SCRIPTS, profile_fixture


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


operator = load("testnet_operator_onefile", "tos-operator.py")
coordinator = load("testnet_coordinator_onefile", "tos-coordinator.py")
elections = load("testnet_elections_onefile", "tos-elections.py")

REV = "d" * 40
TOS_ROOT = Path(os.environ.get("TOS_ROOT", "/var/lib/tos-build/tos"))
PROFILE = profile_fixture()
TOS_COMMIT, OPS_COMMIT = "a1" * 20, "b2" * 20
# What every intake-apply call passes: the revisions the seat notices name.
COMMITS = ["--tos-commit", TOS_COMMIT, "--ops-commit", OPS_COMMIT]
REVISIONS = ta.build_revisions(TOS_COMMIT, OPS_COMMIT)
BINARIES = ("lite-client", "tos-pq-consensus-key", "validator-engine")


@pytest.fixture(scope="module")
def code():
    if not (TOS_ROOT / tb.SINGLE_NOMINATOR_CODE).is_file():
        pytest.skip("needs TOS_ROOT with the pinned single-nominator code")
    return tb.pinned_pool_code(TOS_ROOT, PROFILE)


def addr(seed: str) -> str:
    return "-1:" + hashlib.sha256(seed.encode()).hexdigest()


def documented(doc: str, start: str, end: str) -> list[str]:
    """The file names a docstring section lists, one per line at the section's indent."""
    section = doc.split(start, 1)[1].split(end, 1)[0]
    return re.findall(
        r"^ {2,4}([A-Za-z0-9.-]+\.(?:json|txt)|SHA256SUMS|[A-Z-]+-INFO)(?= )", section, re.M
    )


# ---------------------------------------------------------------- docstrings match the code


def test_the_bundle_docstring_lists_exactly_the_allowlist():
    files = documented(tb.__doc__, "WHAT IS COLLECTED", "WHAT IS NEVER COLLECTED")
    assert sorted(files) == sorted(set(tb.BUNDLE_FILES["preparation"]) | {tb.FINAL})
    final_line = re.search(r"The --final bundle holds only (.*)\.", tb.__doc__).group(1)
    assert sorted(re.findall(r"[a-z-]+\.(?:json|txt)", final_line)) == sorted(
        tb.BUNDLE_FILES["final"]
    )


def test_the_operator_docstring_lists_exactly_the_allowlist():
    files = documented(operator.__doc__, "Exactly what is collected", "The --final bundle")
    assert sorted(files) == sorted(tb.BUNDLE_FILES["preparation"])
    shown = re.findall(r"contents: (.*)", operator.__doc__)
    assert [s.split(", ") for s in shown] == [
        list(tb.BUNDLE_FILES["preparation"]),
        list(ta.APPLY_FILES),
    ]
    listed = operator.__doc__.split("Collected (tos_apply.APPLY_FILES): ")[1].split("Never")[0]
    assert re.findall(r"[a-z]+\.json", listed) == list(ta.APPLY_FILES)


def test_the_apply_docstring_lists_exactly_the_allowlist():
    files = documented(ta.__doc__, "WHAT IS COLLECTED", "WHAT IS NEVER COLLECTED")
    assert files == list(ta.APPLY_FILES)
    shown = re.search(r"contents: (.*)", ta.__doc__).group(1)
    assert shown.split(", ") == list(ta.APPLY_FILES)
    section = ta.__doc__.split("WHAT IT ASKS")[1].split("WHAT IS")[0]
    asked = re.findall(r"^  ([a-z_0-9]+) {2,}", section, re.M)
    # The organization's name is asked only of an organization, under `entity`.
    assert asked == [k for k in ta.ANSWER_KEYS if k != "organization"]


# ---------------------------------------------------------------- apply

ANSWERS = {
    "discord_handle": "applicant_1",
    "operator_label": "node-one",
    "entity": "individual",
    "time_zone": "Europe/Berlin",
    "available_dec1_4": "y",
    "available_launch": True,
    "independent": "y",
    "read_terms": "yes",
}
FACTS = (
    "os_id=ubuntu\nos_version=24.04\narch=x86_64\ncpus=8\ncpu_model=Test CPU\n"
    "cpu_flags=fpu sse4_1 sse4_2 ssse3 sha_ni popcnt\nmem_kib=16303000\n"
    "disk_free_kib=220000000\nipv4=1.2.3.4 \nipv4_all=127.0.0.1 1.2.3.4 \ndefault_dev=eth0\n"
    "ntp=yes\nntp_source=ntpd:1\nntp_system_offset_ms=0.2\nufw=Status: inactive|\n"
    "udp_listen=0.0.0.0:30001@users:((validator-engine)) \ntcpdump=\npython3=/usr/bin/python3\n"
)


def fake_run(facts=FACTS, rota="0\n"):
    def run(command):
        if "findmnt" in command:
            return subprocess.CompletedProcess(command, 0, rota, "")
        return subprocess.CompletedProcess(command, 0, facts, "")

    return run


def run_apply(tmp_path, answers=ANSWERS, facts=FACTS, monkeypatch=None, **extra):
    (tmp_path / "answers.json").write_text(json.dumps(answers))
    args = argparse.Namespace(
        profile=lib.PROFILE_PATH,
        answers=tmp_path / "answers.json",
        ipv4_forwarding=extra.get("ipv4_forwarding"),
        out_dir=tmp_path,
    )
    lines = []
    operator.cmd_apply(args, run=fake_run(facts), say=lines.append)
    return (tmp_path / f"apply-{answers['discord_handle']}.tar").read_bytes(), lines


def test_apply_packages_the_answers_and_detected_hardware_only(tmp_path):
    data, lines = run_apply(tmp_path)
    parsed = ta.unpack(data)
    host = parsed[ta.HOST]
    assert host["vcpus"] == 8 and host["public_ipv4"] == "yes" and host["sha256_accel"]
    assert host["disk_type"] == "ssd" and host["disk_free_gib"] == 210  # 209.8, as preflight
    assert "1.2.3.4" not in data.decode("utf-8", "replace")
    assert all(r["check"] != "address" for r in parsed[ta.PREFLIGHT])
    assert parsed[ta.ANSWERS]["available_launch"] is True
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        assert tar.getnames() == list(ta.APPLY_FILES)
    assert lines[0].startswith("apply-applicant_1.tar  sha256=")
    assert lines[1] == "contents: manifest.json, answers.json, host.json, preflight.json"


def test_apply_is_deterministic(tmp_path):
    first, _ = run_apply(tmp_path)
    second, _ = run_apply(tmp_path)
    assert first == second


def test_apply_asks_again_on_a_bad_answer():
    replies = iter(
        [
            "@applicant_1",
            "Bad Label",
            "node-one",
            "company",
            "organization",
            "x",
            "Org Ltd",
            "Mars/Base",
            "UTC+09:00",
            "maybe",
            "y",
            "y",
            "n",
            "n",
            "y",
        ]
    )
    said = []
    answers = ta.ask(lambda prompt: next(replies), said.append)
    assert answers == {
        "discord_handle": "applicant_1",
        "operator_label": "node-one",
        "entity": "organization",
        "organization": "Org Ltd",
        "time_zone": "UTC+09:00",
        "available_dec1_4": True,
        "available_launch": True,
        "independent": False,
        "read_terms": True,
    }
    assert sum("not accepted" in s for s in said) == 6


@pytest.mark.parametrize(
    "change, message",
    [
        ({"operator_label": "Has Spaces"}, "operator_label"),
        ({"read_terms": "n"}, "read_terms"),
        ({"time_zone": "Nowhere/Here"}, "time_zone"),
        ({"organization": "X Corp"}, "only to an organization"),
        ({"extra": 1}, "unexpected"),
    ],
)
def test_apply_refuses_bad_scripted_answers(tmp_path, change, message):
    with pytest.raises(lib.TestnetError, match=message):
        run_apply(tmp_path, answers={**ANSWERS, **change})


def test_apply_refuses_private_material_and_addresses(tmp_path):
    with pytest.raises(tb.BundleRefused, match="private material"):
        run_apply(tmp_path, facts=FACTS.replace("Test CPU", "my mnemonic"))
    with pytest.raises(tb.BundleRefused, match="IPv4"):
        run_apply(
            tmp_path,
            answers={**ANSWERS, "time_zone": "UTC"},
            facts=FACTS.replace("Test CPU", "CPU 10.1.2.3"),
        )
    assert not (tmp_path / "apply-applicant_1.tar").exists()


def test_apply_without_a_public_address_records_only_yes_or_no(tmp_path):
    facts = FACTS.replace("ipv4=1.2.3.4 ", "ipv4=10.0.0.5 ")
    data, _ = run_apply(tmp_path, facts=facts, ipv4_forwarding="yes")
    assert ta.unpack(data)[ta.HOST]["public_ipv4"] == "forwarding"
    assert "10.0.0.5" not in data.decode("utf-8", "replace")


def test_an_application_with_an_extra_file_is_refused(tmp_path):
    data, _ = run_apply(tmp_path)
    files = tb.read_tar(data)
    files["notes.txt"] = b"hello\n"
    with pytest.raises(tb.BundleRefused, match="unexpected"):
        ta.unpack(tb.pack_files(sorted(files), files))


# ---------------------------------------------------------------- intake-apply


def make_application(
    tmp_path, handle, label, cpus=8, machine="m", available="y", mem_kib=None, disk_gib=None
):
    host_dir = tmp_path / f"host-{label}-{machine}"
    host_dir.mkdir()
    facts = FACTS.replace("cpus=8", f"cpus={cpus}")
    if mem_kib is not None:
        facts = facts.replace("mem_kib=16303000", f"mem_kib={mem_kib}")
    if disk_gib is not None:
        facts = facts.replace("disk_free_kib=220000000", f"disk_free_kib={disk_gib * 2**20}")
    answers = {
        **ANSWERS,
        "discord_handle": handle,
        "operator_label": label,
        "available_launch": available,
    }
    host = ta.detect_host(lib_facts(facts), "0", machine.encode())
    return ta.pack(ta.check_answers(answers), host, [], "tos-public-testnet"), host_dir


def lib_facts(text):
    return dict(line.split("=", 1) for line in text.strip().splitlines())


def test_intake_apply_orders_by_receipt_and_dedupes(tmp_path):
    apps = tmp_path / "apps"
    plan = [
        ("ann", "ann", 8, "m1", "2026-12-01T10:00:00Z", "y"),
        ("bob", "bob", 4, "m2", "2026-12-01T09:00:00Z", "y"),  # 4 vCPUs: not eligible
        ("cat", "cat", 8, "m3", "2026-12-01T08:00:00Z", "y"),
        ("ann", "ann", 16, "m1", "2026-12-01T11:00:00Z", "y"),  # ann again: latest is judged
        ("dan", "dan", 8, "m3", "2026-12-01T12:00:00Z", "y"),  # same host as cat
        ("eve", "eve", 8, "m5", "2026-12-01T13:00:00Z", "n"),  # not available
        ("fay", "fay", 8, "m6", "2026-12-02T00:00:00Z", "y"),  # after the deadline
        # Availability is read from the judged package (latest before the deadline):
        ("dave", "dave", 8, "m7", "2026-12-01T14:00:00Z", "n"),
        ("dave", "dave", 8, "m7", "2026-12-02T01:00:00Z", "y"),  # late: not judged
        ("erin", "erin", 8, "m8", "2026-12-01T15:00:00Z", "y"),
        ("erin", "erin", 8, "m8", "2026-12-02T01:00:00Z", "n"),  # late: not judged
    ]
    for i, (handle, label, cpus, machine, received, available) in enumerate(plan):
        # erin's host has the standby (archive) disk floor; the others 210 GiB.
        disk = 400 if handle == "erin" else None
        data, host_dir = make_application(
            tmp_path, handle, f"{label}{i}", cpus, machine, available, disk_gib=disk
        )
        package = host_dir / "apply.tar"
        package.write_bytes(data)
        assert (
            coordinator.main(
                ["apply-file", str(package), "--into", str(apps), "--received", received]
            )
            == 0
        )
    # Filing the same bytes again changes nothing and is not an error.
    filed = sorted(apps.iterdir())
    assert coordinator.main(["apply-file", str(package), "--into", str(apps)]) == 0
    assert sorted(apps.iterdir()) == filed
    out = tmp_path / "out"
    # Exit 1: four qualified independent applicants, below the recruitment gate of five.
    assert (
        coordinator.main(["intake-apply", str(apps), "--out", str(out), "--seats", "3", *COMMITS])
        == 1
    )
    seats = json.loads((out / "seats.json").read_text())
    # cat and dan share a machine id but are different handles: never merged.
    assert [s["name"] for s in seats["seats"]] == ["cat", "ann (2)", "dan"]
    # The qualified applicant after the seats with the archive disk floor takes a
    # standby seat (owner ruling 2026-12-01); nobody waits below the standby cap.
    assert [w["name"] for w in seats["standby"]] == ["erin"]
    assert seats["waiting_list"] == []
    assert seats["host_fingerprint_matches"] == [["cat", "dan"]]
    assert (out / "host-matches.txt").read_text() == "same host fingerprint: cat, dan\n"
    failed = {a["name"]: a["failed"] for a in seats["ineligible"]}
    assert any("vCPU" in f for f in failed["bob"])
    assert any("same operator as ann (2)" in f for f in failed["ann"])
    assert any("not available" in f for f in failed["eve"])
    assert any("not available" in f for f in failed["dave"])
    assert any("after the deadline" in f for f in failed["fay"])
    expected = {
        "not-eligible": ["bob", "dave", "eve", "fay"],
        "seat": ["ann", "cat", "dan"],
        "standby": ["erin"],
    }
    owner_of = {f"{kind}-{ta.file_name(h)}.txt": h for kind, hs in expected.items() for h in hs}
    notices = sorted(p.name for p in (out / "notifications").iterdir())
    assert notices == sorted(owner_of)
    text = (out / "notifications" / f"seat-{ta.file_name('ann')}.txt").read_text()
    assert text.split("\n")[2] == "Hello ann,"
    assert "2026-12-02 18:00 UTC" in text and "<pool owner address>" in text
    assert "<coordinator handle>" in text
    # No notice names another applicant.
    handles = {"ann", "bob", "cat", "dan", "eve", "fay", "dave", "erin"}
    for path in (out / "notifications").iterdir():
        own = owner_of[path.name]
        body = path.read_text()
        assert not [h for h in handles - {own} if re.search(rf"\b{h}\b", body)], path.name
    # Seat and standby notices name both revisions to build; the others do not.
    for path in (out / "notifications").iterdir():
        body = path.read_text()
        builds = path.name.startswith(("seat-", "standby-"))
        assert (REVISIONS in body) is builds, path.name
        assert (TOS_COMMIT in body and OPS_COMMIT in body) is builds, path.name
    # Without the confirmation, the seat goes to standby #1, not to the waiting list.
    assert "the seat goes to the first\nstandby seat in order" in text
    assert "goes to the waiting\nlist." not in text


@pytest.mark.parametrize(
    "commits, message",
    [
        (["--ops-commit", "b2" * 20], None),  # --tos-commit missing: argparse refuses
        (["--tos-commit", "a1" * 20], None),  # --ops-commit missing
        (["--tos-commit", "a1" * 19, "--ops-commit", "b2" * 20], "--tos-commit must be"),
        (["--tos-commit", "a1" * 20, "--ops-commit", "B2" * 20], "--ops-commit must be"),
        (["--tos-commit", "a1" * 20, "--ops-commit", "b2" * 20 + "0"], "--ops-commit must be"),
    ],
)
def test_intake_apply_needs_both_full_commits(tmp_path, capsys, commits, message):
    apps = tmp_path / "apps"
    apps.mkdir()
    out = tmp_path / "out"
    if message is None:
        with pytest.raises(SystemExit):
            coordinator.main(["intake-apply", str(apps), "--out", str(out), *commits])
    else:
        assert coordinator.main(["intake-apply", str(apps), "--out", str(out), *commits]) == 1
        assert message in capsys.readouterr().err
    # Refused before anything is written.
    assert not out.exists()


def test_detected_memory_is_judged_by_the_os_visible_floor_only(tmp_path):
    selection = coordinator.seat_selection_module()
    assert coordinator.PROVISIONED_RAM_GB == selection.MIN_RAM_GB
    apps = tmp_path / "apps"
    # 11.1 GiB visible is a 12 GB plan (11.9 "GB" usable): seated, and so is exactly
    # 11.0. 10.9 and 10.96 GiB are refused: 10.96 is truncated to 10.9, never rounded
    # up to an 11.0 that the unrounded Dec 3 preflight would then fail.
    plan = (
        ("big", 11.1, "08"),
        ("exact", 11.0, "09"),
        ("small", 10.9, "10"),
        ("near", 10.96, "11"),
    )
    for handle, gib, hour in plan:
        mem_kib = math.ceil(gib * 2**20)
        data, host_dir = make_application(tmp_path, handle, handle, mem_kib=mem_kib)
        (host_dir / "p.tar").write_bytes(data)
        args = ["apply-file", str(host_dir / "p.tar"), "--into", str(apps)]
        assert coordinator.main(args + ["--received", f"2026-12-01T{hour}:00:00Z"]) == 0
    out = tmp_path / "out"
    coordinator.main(["intake-apply", str(apps), "--out", str(out), *COMMITS])
    seats = json.loads((out / "seats.json").read_text())
    assert [s["name"] for s in seats["seats"]] == ["big", "exact"]
    failed = {a["name"]: a["failed"] for a in seats["ineligible"]}
    assert failed["small"] == ["10.9 GiB OS-visible memory, need 11"]
    assert failed["near"] == ["10.9 GiB OS-visible memory, need 11"]


def test_one_deadline_for_intake_apply_and_the_manual_csv_path(tmp_path):
    selection = coordinator.seat_selection_module()
    assert selection.DEFAULT_DEADLINE == "2026-12-02T00:00:00Z"  # owner decision 70
    apps = tmp_path / "apps"
    times = (
        ("noon", "2026-12-01T12:00:00Z"),
        ("last", "2026-12-01T23:59:59Z"),
        ("late", "2026-12-02T00:00:00Z"),
    )
    for handle, received in times:
        data, host_dir = make_application(tmp_path, handle, handle)
        (host_dir / "p.tar").write_bytes(data)
        args = ["apply-file", str(host_dir / "p.tar"), "--into", str(apps), "--received", received]
        assert coordinator.main(args) == 0
    out = tmp_path / "out"
    coordinator.main(["intake-apply", str(apps), "--out", str(out), *COMMITS])
    via_intake = json.loads((out / "seats.json").read_text())
    assert via_intake["deadline"] == "2026-12-02T00:00:00Z"
    assert [s["name"] for s in via_intake["seats"]] == ["noon", "last"]
    assert [a["name"] for a in via_intake["ineligible"]] == ["late"]
    # The manual fallback: seat-selection.py on the same table with its default deadline.
    by_hand = selection.select(selection.read_applicants(out / "applicants.csv"))
    assert by_hand["deadline"] == via_intake["deadline"]
    assert [s["name"] for s in by_hand["seats"]] == ["noon", "last"]
    assert [a["name"] for a in by_hand["ineligible"]] == ["late"]


def test_notice_file_names_never_collide(tmp_path):
    handles = ["alice#1234", "alice_1234", "_alice", "alice_", "alice"]
    names = {ta.file_name(h) for h in handles}
    assert len(names) == len(handles)
    assert all(re.fullmatch(r"[A-Za-z0-9_.-]+-[0-9a-f]{8}", n) for n in names)
    apps = tmp_path / "apps"
    for i, handle in enumerate(handles):
        data, host_dir = make_application(tmp_path, handle, f"label{i}", machine=f"m{i}")
        (host_dir / "p.tar").write_bytes(data)
        received = f"2026-12-01T0{i}:00:00Z"
        args = ["apply-file", str(host_dir / "p.tar"), "--into", str(apps), "--received", received]
        assert coordinator.main(args) == 0
    out = tmp_path / "out"
    assert coordinator.main(["intake-apply", str(apps), "--out", str(out), *COMMITS]) == 0
    notices = sorted((out / "notifications").iterdir())
    assert len(notices) == 5
    greeted = sorted(p.read_text().split("\n")[2] for p in notices)
    assert greeted == sorted(f"Hello {h}," for h in handles)


def roster_args(tmp_path, monkeypatch, applicants, **kw):
    owners = iter(addr(f"owner-{i}") for i in range(40))

    class FakeElections:
        @staticmethod
        def previous_wallets(args):
            return []

        @staticmethod
        def ensure_pool_owner(args, node, global_id, previous):
            return next(owners)

    monkeypatch.setattr(coordinator, "elections_module", lambda: FakeElections)
    seats = {"seats": [{"seat": i + 1, "name": n} for i, n in enumerate(applicants)]}
    (tmp_path / "seats.json").write_text(json.dumps(seats))
    values = dict(
        profile=lib.PROFILE_PATH,
        seats=tmp_path / "seats.json",
        labels=None,
        names=None,
        out=tmp_path / "roster.json",
        ceremony=str(tmp_path / "ceremony"),
        tos_root="unused",
        fift="unused",
        prefix="ext",
        vacate=[],
        promote=[],
        previous_ceremony=[],
    )
    for key in ("labels", "names"):
        if key in kw:
            (tmp_path / f"{key}.json").write_text(json.dumps(kw.pop(key)))
            values[key] = tmp_path / f"{key}.json"
    return argparse.Namespace(**{**values, **kw})


def test_roster_names_keep_chosen_node_names(tmp_path, monkeypatch):
    # Returning operators keep their node names and a newcomer is numbered after
    # them, so the names have gaps and do not follow the selection order.
    names = {"anna": "ext-07", "bert": "ext-02", "cleo": "ext-21"}
    labels = {"anna": "anna-ops", "cleo": "cleo-node"}
    args = roster_args(tmp_path, monkeypatch, ["anna", "bert", "cleo"], names=names, labels=labels)
    coordinator.cmd_roster(args)
    nodes = tb.load_roster(tmp_path / "roster.json")
    assert {n: (e["applicant"], e["operator_label"]) for n, e in nodes.items()} == {
        "ext-07": ("anna", "anna-ops"),
        "ext-02": ("bert", "ext-02"),
        "ext-21": ("cleo", "cleo-node"),
    }
    assert all(e["status"] == "seated" and e["pool_owner"] for e in nodes.values())
    # The names are fixed when the roster is created; a later run cannot rename.
    with pytest.raises(lib.TestnetError, match="only when the roster is created"):
        coordinator.cmd_roster(args)
    # Without --names a rerun keeps what was written.
    coordinator.cmd_roster(argparse.Namespace(**{**vars(args), "names": None}))
    assert set(tb.load_roster(tmp_path / "roster.json")) == {"ext-07", "ext-02", "ext-21"}


@pytest.mark.parametrize(
    ("names", "message"),
    [
        ({"anna": "ext-07"}, "no node name for bert"),
        ({"anna": "ext-07", "bert": "ext-02", "dora": "ext-03"}, "dora is not a seated applicant"),
        ({"anna": "ext-07", "bert": "ext-7"}, "ext-7 is not a ext-NN node name"),
        ({"anna": "ext-07", "bert": "sb-02"}, "sb-02 is not a ext-NN node name"),
        ({"anna": "ext-07", "bert": "ext-07"}, "node name ext-07 is given twice"),
        (["ext-07", "ext-02"], "is a JSON object"),
        ({"anna": 7, "bert": "ext-02"}, "is a JSON object"),
    ],
)
def test_roster_names_are_refused_when_wrong(tmp_path, monkeypatch, names, message):
    args = roster_args(tmp_path, monkeypatch, ["anna", "bert"], names=names)
    with pytest.raises(lib.TestnetError, match=message):
        coordinator.cmd_roster(args)
    assert not (tmp_path / "roster.json").exists()


def test_roster_without_names_numbers_the_seats_in_order(tmp_path, monkeypatch):
    coordinator.cmd_roster(roster_args(tmp_path, monkeypatch, ["anna", "bert"]))
    assert set(tb.load_roster(tmp_path / "roster.json")) == {"ext-01", "ext-02"}


def test_a_successful_roster_command_exits_zero(tmp_path, monkeypatch, capsys):
    # cmd_roster returns its nodes to intake-apply; the command line must not
    # turn that result into a failure status.
    args = roster_args(tmp_path, monkeypatch, ["anna"])
    argv = ["roster", "--seats", str(args.seats), "--out", str(args.out)]
    argv += ["--ceremony", args.ceremony, "--tos-root", "unused", "--fift", "unused"]
    assert coordinator.main(argv) == 0
    assert "wrote" in capsys.readouterr().out


def test_seat_list_holds_public_values_only(tmp_path, monkeypatch, capsys):
    names = {"anna": "ext-07", "bert": "ext-02", "cleo": "ext-21"}
    labels = {"anna": "anna-ops"}
    args = roster_args(tmp_path, monkeypatch, ["anna", "bert", "cleo"], names=names, labels=labels)
    coordinator.cmd_roster(args)
    out = tmp_path / "seats-public.json"
    argv = ["seat-list", "--roster", str(args.out), "--out", str(out)]
    argv += ["--selected-utc", "2026-12-19", "--note", "Published seats of a round."]
    assert coordinator.main(argv) == 0
    data = json.loads(out.read_text())
    nodes = tb.load_roster(args.out)
    assert data == {
        "format": "tos-testnet.seat-list.v1",
        "network": PROFILE["network"],
        "note": "Published seats of a round.",
        "selected_utc": "2026-12-19",
        "external_validators": 3,
        "standby": [],
        "seats": [
            {
                "seat": i + 1,
                "node": n,
                "operator_label": label,
                "pool_owner": nodes[n]["pool_owner"],
            }
            for i, (n, label) in enumerate(
                [("ext-02", "ext-02"), ("ext-07", "anna-ops"), ("ext-21", "ext-21")]
            )
        ],
    }
    # No applicant name reaches the public file.
    assert not any(name in out.read_text() for name in ('anna"', "bert", "cleo"))
    # It never overwrites a published list, and a vacated seat is left out.
    assert coordinator.main(argv) == 1
    assert "refused" in capsys.readouterr().err
    coordinator.cmd_roster(
        argparse.Namespace(**{**vars(args), "names": None, "vacate": ["ext-07"]})
    )
    again = tmp_path / "seats-again.json"
    assert coordinator.main([*argv[:4], str(again), *argv[5:]]) == 0
    assert [s["node"] for s in json.loads(again.read_text())["seats"]] == ["ext-02", "ext-21"]
    assert (
        coordinator.main(
            [*argv[:4], str(tmp_path / "x.json"), "--selected-utc", "Dec 19", "--note", "n"]
        )
        == 1
    )


def test_roster_labels_are_unique_even_when_requests_collide(tmp_path, monkeypatch):
    owners = iter(addr(f"owner-{i}") for i in range(10))

    class FakeElections:
        @staticmethod
        def previous_wallets(args):
            return []

        @staticmethod
        def ensure_pool_owner(args, node, global_id, previous):
            return next(owners)

    monkeypatch.setattr(coordinator, "elections_module", lambda: FakeElections)
    seats = {
        "seats": [{"seat": i + 1, "name": n} for i, n in enumerate(["a", "b", "c", "d"])],
        "waiting_list": [{"name": "e", "position": 1}],
    }
    (tmp_path / "seats.json").write_text(json.dumps(seats))
    # a takes "ext-02", the node name b would fall back to; b and c both ask for it.
    labels = {"a": "ext-02", "b": "ext-02", "c": "ext-02", "d": "ext-02-2", "e": "ext-02"}
    (tmp_path / "labels.json").write_text(json.dumps(labels))
    args = argparse.Namespace(
        profile=lib.PROFILE_PATH,
        seats=tmp_path / "seats.json",
        labels=tmp_path / "labels.json",
        out=tmp_path / "roster.json",
        ceremony=str(tmp_path / "ceremony"),
        tos_root="unused",
        fift="unused",
        prefix="ext",
        vacate=[],
        promote=[],
        previous_ceremony=[],
    )
    coordinator.cmd_roster(args)
    coordinator.cmd_roster(
        argparse.Namespace(**{**vars(args), "vacate": ["ext-04"], "promote": ["e"]})
    )
    nodes = tb.load_roster(tmp_path / "roster.json")
    assigned = {n: e["operator_label"] for n, e in nodes.items()}
    assert assigned == {
        "ext-01": "ext-02",
        "ext-02": "ext-02-2",
        "ext-03": "ext-03",
        "ext-04": "ext-04",
        "ext-05": "ext-05",
    }
    # The records these labels go into pass manifest's uniqueness check.
    records = [
        record_for(n, label, addr(f"pool-{n}"), f"1.2.3.{i + 1}")
        for i, (n, label) in enumerate(sorted(assigned.items()))
    ]
    assert len(lib.check_operator_set(records)) == 5


def test_host_matches_compare_handles_case_insensitively(tmp_path):
    apps = tmp_path / "apps"
    plan = [("Alice", "a1", "08"), ("alice", "a2", "09"), ("bob", "b1", "10")]
    for handle, label, hour in plan:
        data, host_dir = make_application(tmp_path, handle, label, machine="shared")
        (host_dir / "p.tar").write_bytes(data)
        received = f"2026-12-01T{hour}:00:00Z"
        args = ["apply-file", str(host_dir / "p.tar"), "--into", str(apps), "--received", received]
        assert coordinator.main(args) == 0
    out = tmp_path / "out"
    coordinator.main(["intake-apply", str(apps), "--out", str(out), *COMMITS])
    # Alice and alice are one handle: one name per handle, not two.
    assert (out / "host-matches.txt").read_text() == "same host fingerprint: Alice, bob\n"


def test_intake_apply_refuses_a_malformed_package_by_name_and_judges_the_rest(tmp_path):
    apps = tmp_path / "apps"
    data, host_dir = make_application(tmp_path, "ann", "ann")
    (host_dir / "a.tar").write_bytes(data)
    assert (
        coordinator.main(
            [
                "apply-file",
                str(host_dir / "a.tar"),
                "--into",
                str(apps),
                "--received",
                "2026-12-01T10:00:00Z",
            ]
        )
        == 0
    )
    files = tb.read_tar(data)
    files[ta.HOST] = b"{}"
    meta = json.loads(files[ta.MANIFEST])
    meta["files"][ta.HOST]["sha256"] = hashlib.sha256(b"{}").hexdigest()
    files[ta.MANIFEST] = tb.json_bytes(meta)
    bad = tb.pack_files(ta.APPLY_FILES, files)
    with pytest.raises(tb.BundleRefused, match="exactly the keys"):
        ta.unpack(bad)
    # A malformed package that got filed anyway (an older tool) is refused by name.
    (apps / "z-bad.tar").write_bytes(bad)
    sidecar = {
        "received_at": "2026-12-01T10:00:00Z",
        "sha256": hashlib.sha256(bad).hexdigest(),
        "file": "z-bad.tar",
    }
    (apps / "z-bad.json").write_text(json.dumps(sidecar))
    out = tmp_path / "out"
    coordinator.main(["intake-apply", str(apps), "--out", str(out), "--seats", "2", *COMMITS])
    assert "z-bad.tar: refused" in (out / "refused.txt").read_text()
    assert [s["name"] for s in json.loads((out / "seats.json").read_text())["seats"]] == ["ann"]


def tar_of(files: dict, symlink: str | None = None) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        if symlink:
            info = tarfile.TarInfo(symlink)
            info.type, info.linkname = tarfile.SYMTYPE, "/etc/shadow"
            tar.addfile(info)
    return out.getvalue()


def app_with_host(host: bytes) -> bytes:
    answers = tb.json_bytes(ta.check_answers(ANSWERS))
    files = {ta.ANSWERS: answers, ta.HOST: host, ta.PREFLIGHT: b"[]"}
    files[ta.MANIFEST] = tb.json_bytes(
        {
            "format": ta.FORMAT,
            "kind": ta.KIND,
            "operator_label": "node-one",
            "network": "tos-public-testnet",
            "files": {n: {"sha256": hashlib.sha256(d).hexdigest()} for n, d in files.items()},
        }
    )
    return tar_of(files)


DEEP = b"[" * 100000 + b"]" * 100000


def manifest_of(**fields) -> bytes:
    return json.dumps({"format": tb.FORMAT, **fields}).encode()


@pytest.mark.parametrize(
    "data",
    [
        tar_of(
            {
                "manifest.json": manifest_of(kind="final", files=["x"]),
                "wallet-address.txt": b"a",
                "final.json": b"{}",
            }
        ),
        tar_of(
            {
                "manifest.json": manifest_of(
                    kind="final", files={"wallet-address.txt": "x", "final.json": "y"}
                ),
                "wallet-address.txt": b"a",
                "final.json": b"{}",
            }
        ),
        tar_of({"manifest.json": manifest_of(kind=["final"])}),
        tar_of({"manifest.json": DEEP}),
        tar_of({}, symlink="manifest.json"),
        tar_of({"../manifest.json": b"{}"}),
    ],
    ids=["files-list", "entry-string", "kind-list", "deep-json", "symlink", "traversal"],
)
def test_a_malformed_bundle_is_refused_not_a_crash(data):
    with pytest.raises(tb.BundleRefused):
        tb.unpack(data)


def test_a_bundle_with_a_non_object_json_file_is_refused(code):
    files = tb.read_tar(make_bundle(code))
    files[tb.POOL] = b"[1, 2]\n"
    meta = json.loads(files[tb.MANIFEST])
    meta["files"][tb.POOL]["sha256"] = hashlib.sha256(files[tb.POOL]).hexdigest()
    files[tb.MANIFEST] = tb.json_bytes(meta)
    with pytest.raises(tb.BundleRefused, match="JSON object"):
        tb.unpack(tb.pack_files(tb.BUNDLE_FILES["preparation"], files))


def good_host(**change) -> bytes:
    return json.dumps(dict(ta.detect_host(lib_facts(FACTS), "0", b"m"), **change)).encode()


@pytest.mark.parametrize(
    "host",
    [b"[1]", b"{}", DEEP, good_host(vcpus="8"), good_host(public_ipv4="maybe")],
    ids=["list", "empty", "deep", "vcpus-string", "ipv4-value"],
)
def test_a_malformed_application_is_refused_not_a_crash(host):
    with pytest.raises(tb.BundleRefused):
        ta.unpack(app_with_host(host))


def test_an_application_for_another_network_is_refused():
    data = app_with_host(good_host())
    assert ta.unpack(data, "tos-public-testnet")[ta.HOST]["vcpus"] == 8
    with pytest.raises(tb.BundleRefused, match="network"):
        ta.unpack(data, "another-network")


def test_redact_removes_every_dotted_ipv4():
    assert ta.redact("1.2.3.4 on eth0, 10.0.0.5:30001 and 192.168.1.1") == (
        "<ipv4> on eth0, <ipv4>:30001 and <ipv4>"
    )
    assert ta.redact("ubuntu 24.04 x86_64, version 1.2.3") == "ubuntu 24.04 x86_64, version 1.2.3"


def test_host_disk_is_rounded_like_the_preflight_line():
    facts = dict(lib_facts(FACTS), disk_free_kib=str(int(209.6 * 2**20)))
    assert ta.detect_host(facts, "0", b"m")["disk_free_gib"] == 210


def test_a_changed_filed_application_is_refused(tmp_path):
    data, host_dir = make_application(tmp_path, "ann", "ann")
    (host_dir / "a.tar").write_bytes(data)
    apps = tmp_path / "apps"
    coordinator.main(["apply-file", str(host_dir / "a.tar"), "--into", str(apps)])
    filed = next(apps.glob("*.tar"))
    filed.write_bytes(data + b"\0" * 512)
    # Every package refused: a complete, empty result and exit 1 (the gate fails).
    out = tmp_path / "o"
    assert coordinator.main(["intake-apply", str(apps), "--out", str(out), *COMMITS]) == 1
    assert "changed after it was filed" in (out / "refused.txt").read_text()
    assert_empty_selection(out, applicants=0)


def assert_empty_selection(out: Path, applicants: int) -> dict:
    seats = json.loads((out / "seats.json").read_text())
    assert seats["seats"] == [] and seats["waiting_list"] == []
    assert seats["applicants"] == applicants
    assert seats["recruitment_gate"]["passes"] is False
    assert "recruitment gate: 0 qualified" in (out / "selection.txt").read_text()
    return seats


def test_intake_apply_with_every_applicant_unavailable(tmp_path):
    apps = tmp_path / "apps"
    for i, handle in enumerate(("ann", "bob")):
        data, host_dir = make_application(tmp_path, handle, handle, machine=handle, available="n")
        (host_dir / "p.tar").write_bytes(data)
        args = ["apply-file", str(host_dir / "p.tar"), "--into", str(apps)]
        assert coordinator.main(args + ["--received", f"2026-12-01T0{i}:00:00Z"]) == 0
    out = tmp_path / "out"
    assert coordinator.main(["intake-apply", str(apps), "--out", str(out), *COMMITS]) == 1
    seats = assert_empty_selection(out, applicants=2)
    assert sorted(a["name"] for a in seats["ineligible"]) == ["ann", "bob"]
    notices = sorted((out / "notifications").iterdir())
    assert [p.name.split("-")[0] for p in notices] == ["not", "not"]
    assert all(" - not available during December 1-4" in p.read_text() for p in notices)


def test_intake_apply_with_no_package_filed(tmp_path, capsys):
    apps = tmp_path / "apps"
    apps.mkdir()
    out = tmp_path / "out"
    assert coordinator.main(["intake-apply", str(apps), "--out", str(out), *COMMITS]) == 1
    assert "no readable filed applications" in capsys.readouterr().out
    assert_empty_selection(out, applicants=0)
    assert list((out / "notifications").iterdir()) == []
    # A mistyped directory is refused, not taken for "nobody applied".
    missing = tmp_path / "typo"
    assert (
        coordinator.main(["intake-apply", str(missing), "--out", str(tmp_path / "o2"), *COMMITS])
        == 1
    )
    assert "not a directory of filed applications" in capsys.readouterr().err
    assert not (tmp_path / "o2").exists()


# ---------------------------------------------------------------- the Dec 3 bundle


def preflight_report(node, ip, **change):
    checks = ["facts", "os", "arch", "cpu", "sha256", "sha256-backend", "memory", "disk", "time"]
    report = {
        "version": "tos-testnet.preflight-local.v1",
        "network": "tos-public-testnet",
        "name": node,
        "public_ip": ip,
        "roles": ["validator"],
        "floor": {"min_cpus": 4, "min_memory_gib": 11, "min_disk_free_gib": 160},
        "waive": {},
        "results": [
            {
                "host": node,
                "check": c,
                "status": "PASS",
                "detail": "ubuntu 24.04 x86_64" if c == "os" else "ok",
            }
            for c in checks
        ],
        "passed": True,
    }
    report.update(change)
    return json.dumps(report, indent=2).encode()


def release(tag=b""):
    digests = {n: hashlib.sha256(n.encode() + tag).hexdigest() for n in BINARIES}
    sums = "".join(f"{d}  {n}\n" for n, d in sorted(digests.items())).encode()
    return digests, sums


BUILD_INFO = f"tos_revision {REV}\nhost h\ncpu c\ncompiler clang\nbuild_os Ubuntu 24.04.3 LTS\nflags F\nbuilt 2026-12-02T00:00:00Z\n"
TOSCTL_INFO = f"tos_revision {REV}\nsha256 {'ab' * 32}\nbuilt 2026-12-02T00:00:00Z\n"
CLOCK = b"clock ok: ntpd with 1 selected source, offset +0.2 ms (local minus NTP, limit 100 ms), NTPSynchronized=yes\n"


def record_for(node_seed, label, pool, ip):
    public = hashlib.shake_256(node_seed.encode()).digest(lib.PQ_PUBLIC_KEY_BYTES)
    return {
        "operator": label,
        "validator_id": pool.removeprefix("-1:"),
        "adnl_id": hashlib.sha256(b"adnl" + node_seed.encode()).hexdigest(),
        "public_key": public.hex(),
        "key_id": lib.pq_key_id(public).hex(),
        "address": f"{ip}:30001",
    }


def make_bundle(
    code,
    node="ext-01",
    label="label-one",
    ip="1.2.3.4",
    owner=None,
    wallet=None,
    identity=None,
    **change,
):
    owner = owner or addr(f"owner-{node}")
    wallet = wallet or addr(f"wallet-{node}")
    pool = tb.pool_address(code, owner, wallet)
    digests, sums = release(change.pop("release_tag", b""))
    inputs = dict(
        profile=PROFILE,
        node=node,
        revision=REV,
        preflight=preflight_report(node, ip),
        clock=CLOCK,
        sums=sums,
        release_digests=digests,
        build_info=BUILD_INFO.encode(),
        tosctl_info=TOSCTL_INFO.encode(),
        wallet=wallet,
        owner=owner,
        code=code,
        record=record_for(identity or node, label, pool, ip),
    )
    inputs.update(change)
    return tb.build_preparation(**inputs)


def test_the_pool_derivation_matches_the_pools_own_init_fif(code):
    # Pinned from crypto/smartcont/single-nominator-pool/init.fif run with fift on the
    # pinned code: owner -1:00..00, validator -1:ff..ff.
    owner, validator = "-1:" + "0" * 64, "-1:" + "f" * 64
    assert tb.pool_address(code, owner, validator) == (
        "-1:8b8fb7f2ca9b35d5d53d56e5a3702ca4d037d7847238e7839411466fff8cbdf0"
    )


def test_the_bundle_derives_the_pool_locally_like_the_ceremony(code):
    owner, wallet = addr("o"), addr("w")
    assert tb.pool_address(code, owner, wallet) == elections.pool_address(code, owner, wallet)
    kind, files = tb.unpack(make_bundle(code, owner=owner, wallet=wallet))
    assert kind == "preparation" and list(files) == list(tb.BUNDLE_FILES["preparation"])
    pool = json.loads(files[tb.POOL])
    assert pool["pool"] == elections.pool_address(code, owner, wallet)
    assert json.loads(files[tb.RECORD])["validator_id"] == pool["pool"][3:]


def test_the_bundle_is_deterministic(code):
    assert make_bundle(code) == make_bundle(code)


@pytest.mark.parametrize(
    "change, message",
    [
        ({"preflight": preflight_report("ext-01", "1.2.3.4", results=[])}, "sha256 is missing"),
        ({"clock": b"clock NOT OK: no selected source\n"}, "clock line"),
        ({"release_digests": {}}, "does not match"),
        ({"tosctl_info": TOSCTL_INFO.replace(REV, "e" * 40).encode()}, "names commit"),
    ],
)
def test_the_bundle_refuses_bad_inputs(code, change, message):
    with pytest.raises(lib.TestnetError, match=message):
        make_bundle(code, **change)


def test_the_bundle_refuses_a_record_for_another_pool(code):
    record = record_for("ext-01", "label-one", addr("elsewhere"), "1.2.3.4")
    with pytest.raises(lib.TestnetError, match="not the pool"):
        make_bundle(code, record=record)


def test_the_bundle_refuses_private_material(code):
    leaked = preflight_report("ext-01", "1.2.3.4").replace(b'"ok"', b'"vault key here"', 1)
    with pytest.raises(tb.BundleRefused, match="private material"):
        make_bundle(code, preflight=leaked)
    phrase = " ".join(["abandon"] * 11 + ["about"])
    with pytest.raises(tb.BundleRefused, match="seed phrase"):
        make_bundle(code, build_info=(BUILD_INFO + f"note {phrase}\n").encode())
    seed = os.urandom(32)
    with pytest.raises(tb.BundleRefused, match="secret of this host"):
        make_bundle(
            code,
            build_info=(BUILD_INFO.replace("host h", f"host {seed.hex()}")).encode(),
            secrets=[seed],
        )


def test_host_secrets_reads_the_seed_and_the_vault_key(tmp_path):
    (tmp_path / "seed").write_bytes(b"\x01" * 32)
    (tmp_path / "env").write_text(
        "VAULT_URL=file:///x/vault.json?master_key=abcdef0123456789abcdef\n"
    )
    assert operator.host_secrets(tmp_path / "seed", tmp_path / "env") == [
        b"\x01" * 32,
        b"abcdef0123456789abcdef",
    ]


# ---------------------------------------------------------------- the Dec 4 final bundle


def final_inputs(**change):
    inputs = dict(
        profile=PROFILE,
        node="ext-01",
        label="label-one",
        revision=REV,
        wallet=addr("wallet-ext-01"),
        head="f" * 40,
        preparation="a" * 40,
        final="f" * 40,
        changed=["ops/network/profile.json", "ops/OPERATOR.md"],
        profile_sha256="1" * 64,
        installed_profile_sha256="1" * 64,
        checkout_profile_sha256="1" * 64,
        global_config_sha256="2" * 64,
        announced_global_config_sha256="2" * 64,
    )
    inputs.update(change)
    return inputs


def test_the_final_bundle_holds_the_revision_checks():
    data = tb.build_final(**final_inputs())
    assert data == tb.build_final(**final_inputs())
    kind, files = tb.unpack(data)
    assert kind == "final" and list(files) == list(tb.BUNDLE_FILES["final"])
    assert json.loads(files[tb.FINAL])["ops_revision"] == "f" * 40


@pytest.mark.parametrize(
    "change, message",
    [
        ({"head": "e" * 40}, "not the final ceremony revision"),
        ({"changed": ["ops/network/profile.json", "ops/scripts/x.py"]}, "besides"),
        ({"installed_profile_sha256": "3" * 64}, "installed"),
        ({"global_config_sha256": "4" * 64}, "do not activate"),
    ],
)
def test_the_final_bundle_refuses(change, message):
    with pytest.raises(lib.TestnetError, match=message):
        tb.build_final(**final_inputs(**change))


def test_the_final_bundle_is_refused_for_the_main_network():
    profile = {**PROFILE, "kind": "mainnet"}
    with pytest.raises(lib.TestnetError, match="only the first bundle") as refused:
        tb.build_final(**final_inputs(profile=profile, installed_profile_sha256="3" * 64))
    assert "/opt/tos" not in str(refused.value)
    args = argparse.Namespace(name="ext-01")
    with pytest.raises(lib.TestnetError, match="only the first bundle"):
        operator.bundle_final(args, None, profile)
    host = argparse.Namespace(naming=operator.vh.host_naming.MAINNET)
    with pytest.raises(lib.TestnetError, match="only the first bundle"):
        operator.bundle_final(args, host, PROFILE)
    with pytest.raises(lib.TestnetError, match="only the first bundle"):
        tb.run_intake(None, {}, profile, None, REV, [], {}, "", final_expect={})


def test_seat_notices_are_refused_for_the_main_network(tmp_path, capsys):
    out, profile = tmp_path / "out", SCRIPTS.parent / "network" / "profile-mainnet.json"
    command = ["--profile", str(profile), "intake-apply", str(tmp_path), "--out", str(out)]
    assert coordinator.main([*command, *COMMITS]) != 0
    assert "no such round" in capsys.readouterr().err
    assert not out.exists()


def test_help_works_without_docstrings():
    command = [sys.executable, "-OO", str(SCRIPTS / "tos-operator.py"), "--help"]
    done = subprocess.run(command, capture_output=True, text=True)
    assert done.returncode == 0 and "bundle" in done.stdout, done.stderr


# ---------------------------------------------------------------- intake of the Dec 3 bundles


def roster(*nodes, owners=None):
    owners = owners or {}
    return {
        n: {
            "seat": i + 1,
            "applicant": f"applicant-{n}",
            "operator_label": f"label-{n}",
            "status": "seated",
            "public_ipv4": "yes",
            "pool_owner": owners.get(n, addr(f"owner-{n}")),
        }
        for i, n in enumerate(nodes)
    }


def reference(tag=b""):
    _digests, sums = release(tag)
    return tb.reference_from_build(sums, BUILD_INFO.encode(), TOSCTL_INFO.encode())


def intake(tmp_path, code, bundles, nodes, references=None, **kw):
    folder = tmp_path / "received"
    folder.mkdir(exist_ok=True)
    for name, data in bundles.items():
        (folder / f"bundle-{name}.tar").write_bytes(data)
    result = tb.run_intake(
        folder,
        nodes,
        PROFILE,
        code,
        REV,
        [reference()] if references is None else references,
        kw.pop("waivers", {}),
        "2026-12-03 12:00 UTC",
        **kw,
    )
    return {row["node"]: row for row in result["rows"]}


def ok_bundle(code, node, ip="1.2.3.4", **kw):
    return make_bundle(code, node=node, label=f"label-{node}", ip=ip, **kw)


def test_intake_accepts_good_bundles_and_lists_the_missing(code, tmp_path):
    rows = intake(
        tmp_path,
        code,
        {"ext-01": ok_bundle(code, "ext-01"), "ext-02": ok_bundle(code, "ext-02", "1.2.3.5")},
        roster("ext-01", "ext-02", "ext-03"),
    )
    assert rows["ext-01"]["status"] == rows["ext-02"]["status"] == "accepted"
    assert rows["ext-01"]["reply"] is None
    assert rows["ext-03"]["status"] == "missing" and "not received" in rows["ext-03"]["reply"]


def failing(rows, node, check):
    row = rows[node]
    assert row["status"] == "failed"
    assert check in {p["check"] for p in row["problems"]}
    assert row["reply"].startswith("Hello,") and "Fix:" in row["reply"]
    assert f"bundle-{node}.tar" in row["reply"] and "2026-12-03 12:00 UTC" in row["reply"]
    return row["reply"]


def test_intake_replies_on_a_checksum_mismatch(code, tmp_path):
    rows = intake(
        tmp_path, code, {"ext-01": ok_bundle(code, "ext-01", release_tag=b"x")}, roster("ext-01")
    )
    reply = failing(rows, "ext-01", "checksums")
    assert "differ from the team's Ubuntu 24.04 reference" in reply and "lite-client" in reply


def test_intake_compares_a_release_without_reference_among_peers(code, tmp_path):
    bundles = {
        "ext-01": ok_bundle(code, "ext-01"),
        "ext-02": ok_bundle(code, "ext-02", "1.2.3.5", release_tag=b"y"),
    }
    rows = intake(tmp_path, code, bundles, roster("ext-01", "ext-02"), references=[])
    failing(rows, "ext-01", "checksums")
    bundles["ext-02"] = ok_bundle(code, "ext-02", "1.2.3.5")
    again = tmp_path / "again"
    again.mkdir()
    rows = intake(again, code, bundles, roster("ext-01", "ext-02"), references=[])
    assert rows["ext-01"]["status"] == "accepted"
    assert "no team reference" in rows["ext-01"]["notes"][0]


def test_intake_replies_when_the_pool_is_not_the_owners(code, tmp_path):
    nodes = roster("ext-01", owners={"ext-01": addr("another-owner")})
    rows = intake(tmp_path, code, {"ext-01": ok_bundle(code, "ext-01")}, nodes)
    reply = failing(rows, "ext-01", "pool")
    assert "pool owner address from your seat notification" in reply


def test_intake_replies_to_a_node_that_is_not_seated(code, tmp_path):
    nodes = roster("ext-01")
    nodes["ext-01"]["status"] = "vacated"
    rows = intake(
        tmp_path,
        code,
        {"ext-01": ok_bundle(code, "ext-01"), "ext-09": ok_bundle(code, "ext-09", "1.2.3.9")},
        nodes,
    )
    assert "not a seated node" in failing(rows, "ext-01", "seat")
    assert "not a seated node" in failing(rows, "ext-09", "seat")


def test_intake_replies_on_preflight_clock_and_waivers(code, tmp_path):
    bad = preflight_report("ext-01", "1.2.3.4", waive={"memory": "small"})
    rows = intake(
        tmp_path, code, {"ext-01": ok_bundle(code, "ext-01", preflight=bad)}, roster("ext-01")
    )
    assert "claims waivers" in failing(rows, "ext-01", "preflight")


def test_intake_replies_on_duplicates_across_bundles(code, tmp_path):
    shared = addr("same-wallet")
    bundles = {
        "ext-01": ok_bundle(code, "ext-01", wallet=shared),
        "ext-02": ok_bundle(code, "ext-02", "1.2.3.4", wallet=shared, identity="ext-01"),
    }
    rows = intake(tmp_path, code, bundles, roster("ext-01", "ext-02"))
    for node in ("ext-01", "ext-02"):
        reply = failing(rows, node, "duplicate")
        for what in ("operator wallet", "ADNL id", "consensus key", "public IPv4"):
            assert what in reply


def test_intake_refuses_a_bundle_with_private_material_or_extra_files(code, tmp_path):
    files = tb.read_tar(ok_bundle(code, "ext-01"))
    files["notes.txt"] = b"x\n"
    extra = tb.pack_files(sorted(files), files)
    files = tb.read_tar(ok_bundle(code, "ext-02", "1.2.3.5"))
    files[tb.CLOCK] = b"clock ok: my seed phrase is below\n"
    meta = json.loads(files[tb.MANIFEST])
    meta["files"][tb.CLOCK]["sha256"] = hashlib.sha256(files[tb.CLOCK]).hexdigest()
    files[tb.MANIFEST] = tb.json_bytes(meta)
    leaked = tb.pack_files(tb.BUNDLE_FILES["preparation"], files)
    rows = intake(tmp_path, code, {"ext-01": extra, "ext-02": leaked}, roster("ext-01", "ext-02"))
    assert "unexpected ['notes.txt']" in failing(rows, "ext-01", "bundle")
    assert "Do not send this file again" in failing(rows, "ext-02", "private")


def test_a_single_bundle_without_reference_is_unverified(code, tmp_path):
    rows = intake(
        tmp_path, code, {"ext-01": ok_bundle(code, "ext-01")}, roster("ext-01"), references=[]
    )
    assert rows["ext-01"]["status"] == "unverified" and rows["ext-01"]["reply"] is None
    assert "unverified" in rows["ext-01"]["notes"][0]
    table = tb.status_markdown({"kind": "preparation", "rows": list(rows.values())})
    assert table.endswith("0 accepted, 1 unverified, 0 failed, 0 missing\n")


def with_file(data: bytes, name: str, content: bytes) -> bytes:
    """A bundle with one file replaced and its manifest digest updated to match."""
    files = tb.read_tar(data)
    files[name] = content
    meta = json.loads(files[tb.MANIFEST])
    meta["files"][name]["sha256"] = hashlib.sha256(content).hexdigest()
    files[tb.MANIFEST] = tb.json_bytes(meta)
    return tb.pack_files(tb.BUNDLE_FILES["preparation"], files)


def test_a_build_info_without_ubuntu_is_refused_and_the_rest_judged(code, tmp_path):
    debian = BUILD_INFO.replace("Ubuntu 24.04.3 LTS", "Debian 12").encode()
    bundles = {
        "ext-01": with_file(ok_bundle(code, "ext-01"), tb.BUILD_INFO, debian),
        "ext-02": ok_bundle(code, "ext-02", "1.2.3.5"),
        "ext-03": ok_bundle(code, "ext-03", "1.2.3.6"),
    }
    # Without a reference, the two good ones are compared with each other only.
    rows = intake(tmp_path, code, bundles, roster("ext-01", "ext-02", "ext-03"), references=[])
    assert "names no Ubuntu release" in failing(rows, "ext-01", "build")
    assert rows["ext-02"]["status"] == rows["ext-03"]["status"] == "accepted"
    assert "compared with 1 other" in rows["ext-02"]["notes"][0]


def test_intake_refuses_build_info_for_another_ubuntu_than_the_host(code, tmp_path):
    other = BUILD_INFO.replace("Ubuntu 24.04.3 LTS", "Ubuntu 26.04 LTS").encode()
    rows = intake(
        tmp_path, code, {"ext-01": ok_bundle(code, "ext-01", build_info=other)}, roster("ext-01")
    )
    assert "says Ubuntu 26.04, but the preflight" in failing(rows, "ext-01", "build")


def test_one_malformed_bundle_does_not_stop_the_intake(code, tmp_path):
    files = tb.read_tar(ok_bundle(code, "ext-01"))
    report = json.loads(files[tb.PREFLIGHT])
    report["floor"] = [160]
    report["results"] = "everything passed"
    files[tb.PREFLIGHT] = tb.json_bytes(report)
    meta = json.loads(files[tb.MANIFEST])
    meta["files"][tb.PREFLIGHT]["sha256"] = hashlib.sha256(files[tb.PREFLIGHT]).hexdigest()
    files[tb.MANIFEST] = tb.json_bytes(meta)
    broken = tb.pack_files(tb.BUNDLE_FILES["preparation"], files)
    bundles = {"ext-01": broken, "ext-02": ok_bundle(code, "ext-02", "1.2.3.5")}
    rows = intake(tmp_path, code, bundles, roster("ext-01", "ext-02"))
    failing(rows, "ext-01", "preflight")
    assert rows["ext-02"]["status"] == "accepted"


def test_an_oversized_bundle_is_refused_before_it_is_read(code, tmp_path):
    rows = intake(tmp_path, code, {"ext-01": b"\0" * (tb.MAX_BUNDLE_BYTES + 1)}, roster("ext-01"))
    assert "above" in failing(rows, "ext-01", "bundle")


def test_bundle_needs_an_existing_out_dir(tmp_path):
    with pytest.raises(lib.TestnetError, match="not a directory"):
        operator.write_bundle(tmp_path / "missing", "bundle-x.tar", b"x")


def fake_checkout(tmp_path, layout="ops", script="tos-operator.py") -> Path:
    checkout = tmp_path / "tos-ops"
    (checkout / layout / "scripts").mkdir(parents=True)
    (checkout / layout / "scripts" / script).write_text("")
    (checkout / ".git").write_text("gitdir: elsewhere\n")  # a worktree's .git is a file
    return checkout


def test_legacy_checkout_refuses_packages(tmp_path):
    checkout = fake_checkout(tmp_path, "testnet", "testnet-operator.py")
    with pytest.raises(lib.TestnetError, match="inside the tos-ops checkout"):
        operator.write_bundle(checkout / "testnet", "bundle-x.tar", b"x")
    assert not list(checkout.rglob("*.tar"))


def test_packages_are_never_written_inside_the_tos_ops_checkout(tmp_path, monkeypatch):
    checkout = fake_checkout(tmp_path)
    inside = checkout / "ops" / "out"
    inside.mkdir()
    for where in (checkout, inside):
        with pytest.raises(lib.TestnetError, match="inside the tos-ops checkout"):
            operator.write_bundle(where, "bundle-x.tar", b"x")
    # The default (the current directory) is held to the same rule, and apply refuses
    # before asking anything or reading the host.
    monkeypatch.chdir(checkout)
    asked = []
    args = argparse.Namespace(
        profile=lib.PROFILE_PATH, answers=None, ipv4_forwarding=None, out_dir=Path(".")
    )
    with pytest.raises(lib.TestnetError, match="inside the tos-ops checkout"):
        operator.cmd_apply(args, run=fake_run(), ask_line=asked.append, say=asked.append)
    assert asked == [] and not list(checkout.rglob("*.tar"))
    outside = tmp_path / "tos-apply"
    outside.mkdir()
    operator.write_bundle(outside, "bundle-x.tar", b"x")
    assert (outside / "bundle-x.tar").read_bytes() == b"x"


def test_bundle_refuses_an_out_dir_inside_the_checkout_before_building(tmp_path):
    checkout = fake_checkout(tmp_path)

    class NoHost:
        def run(self, command, timeout=300):
            raise AssertionError("nothing may be read before the out-dir check")

    args = argparse.Namespace(profile=lib.PROFILE_PATH, out_dir=checkout, final=False)
    with pytest.raises(lib.TestnetError, match="inside the tos-ops checkout"):
        operator.cmd_bundle(args, host=NoHost())


def test_intake_refuses_a_misnamed_file(code, tmp_path):
    folder = tmp_path / "received"
    folder.mkdir()
    (folder / "from-discord.tar").write_bytes(ok_bundle(code, "ext-01"))
    with pytest.raises(lib.TestnetError, match="bundle-<node>"):
        tb.run_intake(folder, roster("ext-01"), PROFILE, code, REV, [], {}, "x")


def test_intake_cli_writes_the_tables_replies_and_intake_json(code, tmp_path):
    received = tmp_path / "received"
    received.mkdir()
    (received / "bundle-ext-01.tar").write_bytes(ok_bundle(code, "ext-01"))
    (received / "bundle-ext-02.tar").write_bytes(
        ok_bundle(code, "ext-02", "1.2.3.5", release_tag=b"z")
    )
    (tmp_path / "roster.json").write_text(
        json.dumps({"format": tb.ROSTER_FORMAT, "nodes": roster("ext-01", "ext-02")})
    )
    (tmp_path / "ref.json").write_text(json.dumps(reference()))
    out = tmp_path / "out"
    status = coordinator.main(
        [
            "intake",
            str(received),
            "--roster",
            str(tmp_path / "roster.json"),
            "--tos-commit",
            REV,
            "--tos-root",
            str(TOS_ROOT),
            "--out",
            str(out),
            "--reference",
            str(tmp_path / "ref.json"),
        ]
    )
    assert status == 1
    intake_json = json.loads((out / "intake.json").read_text())
    assert intake_json["external_validators"] == 1
    assert [a["node"] for a in intake_json["accepted"]] == ["ext-01"]
    assert (out / "replies" / "ext-02.txt").read_text().startswith("Hello,")
    assert "| ext-02 | failed |" in (out / "status.md").read_text()
    assert json.loads((out / "accepted" / "ext-01.json").read_text())["operator"] == "label-ext-01"
    assert coordinator.read_intake(out / "intake.json")["external_validators"] == 1
    assert_owner_only(out)


def assert_owner_only(out: Path) -> None:
    """Every directory 0700 and every file 0600 under `out`, `out` included."""
    entries = [out, *out.rglob("*")]
    assert len(entries) > 1
    for path in entries:
        mode = path.stat().st_mode & 0o777
        assert mode == (0o700 if path.is_dir() else 0o600), f"{path}: {oct(mode)}"


@pytest.fixture
def permissive_umask():
    """The outputs must be private even when the umask would make them readable."""
    old = os.umask(0o022)
    yield
    os.umask(old)


def test_intake_apply_outputs_are_owner_only(tmp_path, permissive_umask):
    apps = tmp_path / "apps"
    for i, handle in enumerate(("ann", "bob")):
        data, host_dir = make_application(tmp_path, handle, handle, machine=handle)
        (host_dir / "p.tar").write_bytes(data)
        args = ["apply-file", str(host_dir / "p.tar"), "--into", str(apps)]
        assert coordinator.main(args + ["--received", f"2026-12-01T0{i}:00:00Z"]) == 0
    assert_owner_only(apps)
    out = tmp_path / "out"
    coordinator.main(["intake-apply", str(apps), "--out", str(out), *COMMITS])
    assert (out / "applicants.csv").is_file() and (out / "notifications").is_dir()
    assert len(list((out / "notifications").iterdir())) == 2
    assert_owner_only(out)


def test_intake_outputs_are_owner_only(code, tmp_path, permissive_umask):
    test_intake_cli_writes_the_tables_replies_and_intake_json(code, tmp_path)


def test_packages_are_owner_only_even_when_written_before(tmp_path, permissive_umask):
    out = tmp_path / "tos-apply"
    out.mkdir()
    operator.write_bundle(out, "apply-x.tar", b"x")
    assert (out / "apply-x.tar").stat().st_mode & 0o777 == 0o600
    # A package an earlier version left 0644 is tightened when written again.
    (out / "apply-x.tar").chmod(0o644)
    operator.write_bundle(out, "apply-x.tar", b"x")
    assert (out / "apply-x.tar").stat().st_mode & 0o777 == 0o600
    host = tmp_path / "host"
    host.mkdir()
    run_apply(host)
    assert (host / "apply-applicant_1.tar").stat().st_mode & 0o777 == 0o600


def test_plan_takes_e_from_the_intake(tmp_path, capsys):
    intake_json = {
        "format": tb.INTAKE_FORMAT,
        "kind": "preparation",
        "external_validators": 2,
        "accepted": [
            {"node": "a", "record": "accepted/a.json"},
            {"node": "b", "record": "accepted/b.json"},
        ],
    }
    (tmp_path / "intake.json").write_text(json.dumps(intake_json))
    assert coordinator.main(["plan", "--intake", str(tmp_path / "intake.json")]) == 0
    assert '"elections.external_validators": 2' in capsys.readouterr().out
    assert (
        coordinator.main(
            ["plan", "--intake", str(tmp_path / "intake.json"), "--external-validators", "2"]
        )
        == 1
    )


# ---------------------------------------------------------------- intake of the Dec 4 bundles


def test_final_intake_checks_every_announced_value(tmp_path):
    accepted = {"ext-01": {"node": "ext-01", "wallet": addr("wallet-ext-01")}}
    expect = {
        "preparation": "a" * 40,
        "final": "f" * 40,
        "profile_sha256": "1" * 64,
        "global_config_sha256": "2" * 64,
    }
    folder = tmp_path / "final"
    folder.mkdir()
    (folder / "bundle-ext-01-final.tar").write_bytes(tb.build_final(**final_inputs()))
    (folder / "bundle-ext-02-final.tar").write_bytes(
        tb.build_final(**final_inputs(node="ext-02", wallet=addr("w2")))
    )
    result = tb.run_intake(folder, {}, PROFILE, None, REV, [], {}, "T + 6 h", expect, accepted)
    rows = {r["node"]: r for r in result["rows"]}
    assert rows["ext-01"]["status"] == "accepted"
    assert (
        rows["ext-02"]["status"] == "failed"
        and "no accepted first bundle" in rows["ext-02"]["reply"]
    )
    stale = dict(expect, global_config_sha256="9" * 64)
    result = tb.run_intake(folder, {}, PROFILE, None, REV, [], {}, "T + 6 h", stale, accepted)
    reply = {r["node"]: r for r in result["rows"]}["ext-01"]["reply"]
    assert "Do not activate" in reply and "bundle-ext-01-final.tar" in reply
