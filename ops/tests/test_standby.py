"""Standby seats (owner ruling 2026-12-01): every participating validator is rewarded.

Applicants after the 20 validator seats take standby seats (up to
elections.max_standby). A standby pool holds no principal until the coordinator
promotes it into a vacated seat, so it can never stake; once promoted it stakes a
seat's unit. Synthetic inputs only.
"""

import argparse
import importlib.util
import json
import math
import subprocess
from pathlib import Path

import pytest
import tos_apply as ta
import tos_bundle as tb
import tos_lib as lib
from ops_support import SCRIPTS, profile_fixture
from test_onefile_submission import (
    COMMITS,
    OPS_COMMIT,
    REVISIONS,
    TOS_COMMIT,
    make_application,
    preflight_report,
)

PROFILE = profile_fixture()
E = PROFILE["elections"]
NANO = lib.NANOTOS
REPO = SCRIPTS.parent


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


coordinator = load("testnet_coordinator_standby", "tos-coordinator.py")


def limits():
    return lib.genesis_limits(PROFILE)


# ---------------------------------------------------------------- the Elector's rule


def unit_credit():
    return lib.elector_credit(E["stake_tos"] * NANO, lib.credit_surplus(PROFILE))


def seat_members(n):
    unit = unit_credit()
    return [("team-0", unit, 3 << 16)] + [(f"external-{i:02d}", unit, 3 << 16) for i in range(n)]


def test_an_unfunded_standby_pool_cannot_stake_at_all():
    """No participant reaches min_stake: an operator wallet holds operator_funding_tos,
    and an unpromoted standby pool at most its deployment credit."""
    assert E["operator_funding_tos"] < limits()["min_stake_tos"]
    assert lib.standby_pool_cap_nanotos(PROFILE) < limits()["min_stake_tos"] * NANO
    for key in lib.REMOVED_STANDBY_KEYS:
        assert key not in E


def test_with_a_seat_absent_and_no_promotion_the_election_holds_only_the_seats():
    """k x k-th with the standby pools absent (they cannot stake): the election
    elects the 20 seats that stake, and no one else."""
    elected, _ = lib.simulate_election(seat_members(19), limits())
    assert len(elected) == 20
    assert not [m for m in elected if not m["label"].startswith(("team-", "external-"))]


def test_a_promoted_standby_stakes_a_seat_unit_and_weighs_the_same():
    promoted = ("standby-00", unit_credit(), 3 << 16)
    elected, _ = lib.simulate_election(seat_members(19) + [promoted], limits())
    assert len(elected) == 21 and "standby-00" in [m["label"] for m in elected]
    assert len({m["weight"] for m in elected}) == 1


def test_the_plan_funds_every_standby_for_onboarding_and_promotion():
    """E = 20, S = 40: each standby gets its onboarding (operator funding, the
    owner's reserve and deployment) and, since any may be promoted, a seat's
    principal and second unit; four bootstrap transfers each. The plan balances."""
    plan = lib.election_plan(PROFILE, external=20, standby=40)
    seats = lib.election_plan(PROFILE, external=20, standby=0)
    per_standby = (
        E["operator_funding_tos"]
        + E["pool_owner_reserve_tos"]
        + E["pool_deploy_tos"]
        + E["pool_tos"]
        + E["second_unit_tos"]
        + E["bootstrap_margin_tos_per_pool"]
    )
    fees = math.ceil((3 * 21 + 4 * 40 + 1) * E["bootstrap_transfer_fee_nanotos"] / NANO)
    expected = (
        seats["bootstrap_wallet_tos"]
        - seats["bootstrap_transfer_fees_tos"]
        + 40 * per_standby
        + fees
    )
    assert plan["bootstrap_wallet_tos"] == expected
    assert plan["total_supply_tos"] == expected + 1000
    # A standby costs exactly what a seat does (with one more transfer).
    per_seat = (
        E["operator_funding_tos"]
        + E["pool_tos"]
        + E["pool_owner_reserve_tos"]
        + E["pool_deploy_tos"]
        + E["stake_tos"]
        + E["bootstrap_margin_tos_per_pool"]
    )
    assert per_standby == per_seat
    assert plan["standby_promotion_principal_tos"] == E["pool_tos"]
    promotion = plan["standby_promotion_one_seat_absent"]
    assert promotion == {
        "without_promotion_elected": 20,
        "with_promotion_elected": 21,
        "equal_weights": True,
    }


def test_the_standby_cap_boundary():
    assert lib.election_plan(PROFILE, external=20, standby=E["max_standby"])
    with pytest.raises(lib.TestnetError, match="exceed elections.max_standby"):
        lib.election_plan(PROFILE, external=20, standby=E["max_standby"] + 1)
    # With every seat and standby registering, an election stays far below the
    # Elector's participant limit.
    assert limits()["max_validators"] + E["max_standby"] <= lib.ELECTOR_PARTICIPANT_LIMIT


@pytest.mark.parametrize(
    "change, message",
    [
        ({"standby_stake_tos": 10_000}, "earlier standby-stake design"),
        ({"standby_pool_tos": 10_002}, "earlier standby-stake design"),
        ({"max_standby": 300}, "registrations per election"),
        ({"operator_funding_tos": 10_000}, "reaches ConfigParam 17's min_stake"),
    ],
)
def test_the_standby_terms_are_checked(change, message):
    profile = json.loads(json.dumps(PROFILE))
    profile["elections"].update(change)
    with pytest.raises(lib.TestnetError, match=message):
        lib.election_plan(profile, external=20, standby=1)


def test_an_unpromoted_standby_gets_no_principal():
    seat = lib.pool_amounts(PROFILE, team=False)
    standby = lib.pool_amounts(PROFILE, team=False, standby=True)
    assert standby["principal"] == 0
    assert standby["owner_funding"] == (E["pool_owner_reserve_tos"] + E["pool_deploy_tos"]) * NANO
    # Its task is set to a seat's stake: once promoted it stakes like a seat.
    assert standby["stake"] == seat["stake"] and standby["second_unit"] == seat["second_unit"]
    with pytest.raises(lib.TestnetError, match="never a standby"):
        lib.pool_amounts(PROFILE, team=True, standby=True)


# ---------------------------------------------------------------- the archive host


def test_the_archive_disk_floor_follows_the_growth_model():
    """The packet's model at N = 21 (k = 14), with the archive kept for 15 days."""
    consensus, archive = 2.8, 0.45  # GB/h at k = 14
    size_gb = 30 * consensus + 360 * archive + 4 * 4 * 1.0 + 12
    need_gib = size_gb * 1.15 * 1e9 / 2**30 + 20
    floor = math.ceil(need_gib / 10) * 10
    assert (round(size_gb), floor) == (274, 320)
    assert PROFILE["host_requirements"]["roles"]["archive"]["min_disk_free_gib"] == floor
    # The seat floor is unchanged, and a standby keeps the archive for longer than the test.
    assert PROFILE["host_requirements"]["roles"]["validator"]["min_disk_free_gib"] == 160
    assert PROFILE["retention"]["standby"]["archive_ttl"] >= 15 * 86400
    assert (
        PROFILE["retention"]["standby"]["archive_ttl"]
        == PROFILE["retention"]["fullnode"]["archive_ttl"]
    )


def test_the_standby_drop_in_changes_only_the_archive_retention():
    """install-node.sh derives 60-standby.conf from the unit; replay its derivation."""
    script = (SCRIPTS / "install-node.sh").read_text()
    # After the `<<'PY' \` line comes the `|| { ...; }` line, then the program.
    code = script.split("<<'PY'", 1)[1].split("\nPY\n", 1)[0].split("\n", 2)[2]
    unit = REPO / "systemd" / "testnet" / "tos-testnet-validator.service"
    seat_ttl = PROFILE["retention"]["validator"]["archive_ttl"]
    standby_ttl = PROFILE["retention"]["standby"]["archive_ttl"]
    out = subprocess.run(
        ["python3", "-c", code, str(unit), str(seat_ttl), str(standby_ttl)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    lines = out.splitlines()
    assert lines[:2] == ["[Service]", "ExecStart="]
    original = unit.read_text()
    assert (
        out.split("ExecStart=\n", 1)[1].replace(
            f"--archive-ttl {standby_ttl} ", f"--archive-ttl {seat_ttl} "
        )
        in original
    )
    assert f"--archive-ttl {standby_ttl} " in out and f"--archive-ttl {seat_ttl} " not in out


def test_a_standby_bundle_needs_the_archive_preflight():
    seat_report = json.loads(preflight_report("sb-01", "1.2.3.4"))
    assert tb.preflight_problems(seat_report, "sb-01", PROFILE) == []
    problems = tb.preflight_problems(seat_report, "sb-01", PROFILE, standby=True)
    assert any("--role validator --role archive" in p for p in problems)
    assert any("not the profile's 320 GiB" in p for p in problems)
    archive = dict(
        seat_report,
        roles=["validator", "archive"],
        floor={"min_cpus": 6, "min_memory_gib": 11, "min_disk_free_gib": 320},
    )
    assert tb.preflight_problems(archive, "sb-01", PROFILE, standby=True) == []


# ---------------------------------------------------------------- selection and notices


def test_seats_standby_and_overflow_at_the_cap(tmp_path):
    apps = tmp_path / "apps"
    total = 20 + E["max_standby"] + 2
    for i in range(total):
        handle = f"op{i:03d}"
        data, host_dir = make_application(
            tmp_path, handle, f"l{i:03d}", machine=f"m{i}", disk_gib=400
        )
        (host_dir / "p.tar").write_bytes(data)
        received = f"2026-12-01T{i // 60:02d}:{i % 60:02d}:00Z"
        assert (
            coordinator.main(
                ["apply-file", str(host_dir / "p.tar"), "--into", str(apps), "--received", received]
            )
            == 0
        )
    out = tmp_path / "out"
    assert coordinator.main(["intake-apply", str(apps), "--out", str(out), *COMMITS]) == 0
    seats = json.loads((out / "seats.json").read_text())
    assert [s["name"] for s in seats["seats"]] == [f"op{i:03d}" for i in range(20)]
    assert [s["name"] for s in seats["standby"]] == [f"op{i:03d}" for i in range(20, 60)]
    assert [s["standby"] for s in seats["standby"]] == list(range(1, 41))
    assert [w["name"] for w in seats["waiting_list"]] == ["op060", "op061"]
    assert [w["position"] for w in seats["waiting_list"]] == [1, 2]
    kinds = sorted(p.name.split("-")[0] for p in (out / "notifications").iterdir())
    assert kinds.count("seat") == 20 and kinds.count("standby") == 40
    assert kinds.count("waiting") == 2
    assert "STANDBY (40 of at most 40" in (out / "selection.txt").read_text()


def test_standby_needs_the_archive_floor_from_the_application(tmp_path):
    """160 to 319 GiB free: eligible for a seat, not for a standby seat; such an
    applicant stays on the overflow list, in order, promotable into a seat."""
    apps = tmp_path / "apps"
    disks = [400] * 20 + [200, 400, 319, 320]
    for i, disk in enumerate(disks):
        data, host_dir = make_application(
            tmp_path, f"op{i:03d}", f"l{i:03d}", machine=f"m{i}", disk_gib=disk
        )
        (host_dir / "p.tar").write_bytes(data)
        received = f"2026-12-01T00:{i:02d}:00Z"
        argv = ["apply-file", str(host_dir / "p.tar"), "--into", str(apps), "--received", received]
        assert coordinator.main(argv) == 0
    out = tmp_path / "out"
    assert coordinator.main(["intake-apply", str(apps), "--out", str(out), *COMMITS]) == 0
    seats = json.loads((out / "seats.json").read_text())
    assert [s["name"] for s in seats["standby"]] == ["op021", "op023"]
    assert [s["standby"] for s in seats["standby"]] == [1, 2]
    overflow = seats["waiting_list"]
    assert [(w["name"], w["position"], w["standby_eligible"]) for w in overflow] == [
        ("op020", 1, False),
        ("op022", 2, False),
    ]
    assert seats["standby_disk_floor_gib"] == 320


def test_split_standby_caps_and_refills_in_order():
    profile = json.loads(json.dumps(PROFILE))
    profile["elections"]["max_standby"] = 1
    qualified = [{"name": n, "position": i + 1} for i, n in enumerate("abc")]
    out = coordinator.split_standby(qualified, {"a": "200", "b": "330", "c": "500"}, profile)
    assert [s["name"] for s in out["standby"]] == ["b"]
    assert [(w["name"], w["standby_eligible"]) for w in out["waiting_list"]] == [
        ("a", False),
        ("c", True),
    ]
    # An unreadable disk figure is never standby-eligible.
    out = coordinator.split_standby(qualified[:1], {"a": "lots"}, profile)
    assert out["standby"] == [] and out["waiting_list"][0]["standby_eligible"] is False


def test_the_standby_notice_says_what_to_run_and_how_promotion_works():
    text = ta.standby_notice(
        {"name": "ann", "standby": 3},
        "sb-03",
        "ann-node",
        "-1:" + "a" * 64,
        "<c>",
        PROFILE,
        REVISIONS,
    )
    assert REVISIONS in text and TOS_COMMIT in text and OPS_COMMIT in text
    for needed in (
        "standby seat 3",
        "1,000 TOS",
        "320 GiB free",
        f"TCP {PROFILE['ports']['liteserver_tcp']}",
        "--role validator --role archive",
        "bundle --standby",
        "2026-12-03 12:00 UTC",
        "2026-12-02 18:00 UTC",
        f"a seat's stake ({E['stake_tos']} TOS), idle",
        "standby seat 1 first",
        "no stake in it",
        "sb-03",
        "-1:" + "a" * 64,
    ):
        assert needed in text, needed


def test_roster_gives_standby_seats_nodes_labels_and_owners(tmp_path, monkeypatch):
    owners = iter(f"-1:{i:064x}" for i in range(1, 10))

    class FakeElections:
        @staticmethod
        def previous_wallets(args):
            return []

        @staticmethod
        def ensure_pool_owner(args, node, global_id, previous):
            return next(owners)

    monkeypatch.setattr(coordinator, "elections_module", lambda: FakeElections)
    (tmp_path / "seats.json").write_text(
        json.dumps(
            {
                "seats": [{"seat": 1, "name": "a"}],
                "standby": [{"standby": 1, "name": "b"}, {"standby": 2, "name": "c"}],
                "waiting_list": [],
            }
        )
    )
    args = argparse.Namespace(
        profile=lib.PROFILE_PATH,
        seats=tmp_path / "seats.json",
        labels=None,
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
    nodes = tb.load_roster(tmp_path / "roster.json")
    assert {n: e["status"] for n, e in nodes.items()} == {
        "ext-01": "seated",
        "sb-01": "standby",
        "sb-02": "standby",
    }
    assert len({e["pool_owner"] for e in nodes.values()}) == 3


def roster_world(tmp_path, monkeypatch):
    owners = iter(f"-1:{i:064x}" for i in range(1, 50))

    class FakeElections:
        @staticmethod
        def previous_wallets(args):
            return []

        @staticmethod
        def ensure_pool_owner(args, node, global_id, previous):
            return next(owners)

    monkeypatch.setattr(coordinator, "elections_module", lambda: FakeElections)
    (tmp_path / "seats.json").write_text(
        json.dumps(
            {
                "seats": [{"seat": 1, "name": "a"}, {"seat": 2, "name": "b"}],
                "standby": [{"standby": 1, "name": "c"}, {"standby": 2, "name": "d"}],
                "waiting_list": [
                    {"name": "e", "position": 1, "standby_eligible": False},
                    {"name": "f", "position": 2, "standby_eligible": True},
                    {"name": "g", "position": 3, "standby_eligible": True},
                ],
            }
        )
    )

    def roster(vacate=(), promote=()):
        args = argparse.Namespace(
            profile=lib.PROFILE_PATH,
            seats=tmp_path / "seats.json",
            labels=None,
            out=tmp_path / "roster.json",
            ceremony=str(tmp_path / "ceremony"),
            tos_root="unused",
            fift="unused",
            prefix="ext",
            vacate=list(vacate),
            promote=list(promote),
            previous_ceremony=[],
        )
        coordinator.cmd_roster(args)
        nodes = tb.load_roster(tmp_path / "roster.json")
        return {n: (e["applicant"], e["status"]) for n, e in nodes.items()}

    return roster


def test_a_vacated_seat_goes_to_standby_one_and_overflow_refills_the_standby(tmp_path, monkeypatch):
    roster = roster_world(tmp_path, monkeypatch)
    roster()
    # Only standby #1 may take the seat, and no overflow applicant before it.
    with pytest.raises(lib.TestnetError, match="not standby #1"):
        roster(vacate=["ext-02"], promote=["d"])
    with pytest.raises(lib.TestnetError, match="before any overflow applicant"):
        roster(vacate=["ext-02"], promote=["e"])
    nodes = roster(vacate=["ext-02"], promote=["c"])
    # c keeps its node and now holds a seat; its standby slot goes to f, the first
    # standby-eligible overflow applicant (e has less than the archive floor).
    assert nodes["sb-01"] == ("c", "seated")
    assert nodes["sb-03"] == ("f", "standby")
    assert "e" not in {a for a, _ in nodes.values()}
    # A vacated standby slot is refilled the same way, in order.
    nodes = roster(vacate=["sb-02"])
    assert nodes["sb-02"] == ("d", "vacated") and nodes["sb-04"] == ("g", "standby")


def test_overflow_may_take_a_seat_once_no_standby_is_left(tmp_path, monkeypatch):
    roster = roster_world(tmp_path, monkeypatch)
    roster()
    roster(vacate=["sb-01", "sb-02"])  # f and g refill both slots
    nodes = roster(vacate=["sb-03", "sb-04"])  # no eligible overflow left
    assert sum(s == "standby" for _, s in nodes.values()) == 0
    nodes = roster(vacate=["ext-01"], promote=["e"])
    assert ("e", "seated") in nodes.values()


# ---------------------------------------------------------------- the reward and its measurement


def test_the_reward_terms_reward_every_qualified_participant():
    terms = (REPO.parent / "testnet" / "VALIDATOR-REWARD-TERMS.md").read_text()
    assert "At most 20 participants" not in terms
    assert "Every qualified participant receives the reward" in terms
    assert "standby seat" in terms and "1,000 TOS each" in terms
    rules = (REPO.parent / "testnet" / "REWARD-ACCEPTANCE-20261205.md").read_text()
    assert "at most 20 rewards" not in rules
    section = rules.split("## 8. Standby seats", 1)[1]
    for needed in (
        "S1",
        "S2",
        "S3",
        "S4",
        "S5",
        "85 %",
        "60 s",
        "standby-probe",
        "read-only",
        "**Promotion.**",
        "pro-rata payment for the vacated operator",
        "standby #1 permanently",
        "no recorded exception",
    ):
        assert needed in section, needed
    # December allocates no standbys: a missed election does not vacate a seat.
    flat = " ".join(section.split())
    assert "December has S = 0: a missed election does not vacate the seat" in flat
    # The earlier design's stake-in-every-election criterion is gone.
    assert "S6" not in section and "standby_not_staking" not in section
    announcement = (REPO.parent / "testnet" / "ANNOUNCEMENT-20261205.md").read_text()
    assert "At most 20 participants" not in announcement
    # The seat-loss rule is in the prevailing policy and announced.
    assert "**Losing a seat.**" in terms and "permanently" in terms.split("**Losing a seat.**")[1]
    assert "goes to standby seat #1 permanently" in announcement


LAST = (
    "latest masterchain block known to server is "
    "(-1,8000000000000000,4242):ABCD:EF01 created at {created} (3 seconds ago)\n"
)


def probe(tmp_path, outputs, now=1_800_000_000):
    targets = [
        {"node": f"sb-0{i}", "address": "1.2.3.4:30003", "liteserver_public_key": "A" * 43 + "="}
        for i in range(1, len(outputs) + 1)
    ]
    (tmp_path / "targets.json").write_text(json.dumps(targets))
    (tmp_path / "gc.json").write_text(json.dumps({"validator": {}, "liteservers": [{"x": 1}]}))
    seen = []
    replies = iter(outputs)

    def run(argv, **kwargs):
        config = json.loads(Path(argv[argv.index("-C") + 1]).read_text())
        seen.append((argv, config))
        reply = next(replies)
        if reply is None:
            raise subprocess.TimeoutExpired(argv, 40)
        return subprocess.CompletedProcess(argv, 0, reply, "")

    args = argparse.Namespace(
        targets=tmp_path / "targets.json",
        global_config=tmp_path / "gc.json",
        lite_client="lite-client",
        out=tmp_path / "samples.jsonl",
    )
    status = coordinator.cmd_standby_probe(args, run=run, clock=lambda: now)
    return status, json.loads((tmp_path / "samples.jsonl").read_text().splitlines()[-1]), seen


def test_standby_probe_records_synced_behind_and_unreachable(tmp_path):
    now = 1_800_000_000
    status, sample, seen = probe(
        tmp_path, [LAST.format(created=now - 3), LAST.format(created=now - 600), None], now
    )
    assert status == 1
    assert [r["status"] for r in sample["rows"]] == ["synced", "behind", "unreachable"]
    assert sample["rows"][0]["seqno"] == 4242 and sample["rows"][1]["age"] == 600
    # Read-only and through the standby's own lite server only.
    argv, config = seen[0]
    assert argv[argv.index("-c") + 1] == "last"
    assert config["liteservers"] == [
        {
            "ip": lib.ip_to_tl("1.2.3.4"),
            "port": 30003,
            "id": {"@type": "pub.ed25519", "key": "A" * 43 + "="},
        }
    ]
    assert (tmp_path / "samples.jsonl").stat().st_mode & 0o777 == 0o600


def test_standby_probe_passes_when_every_host_is_synced(tmp_path):
    now = 1_800_000_000
    status, sample, _ = probe(tmp_path, [LAST.format(created=now - 1)], now)
    assert status == 0 and sample["rows"][0]["status"] == "synced"


def test_each_probe_is_aged_against_the_clock_when_it_returns(tmp_path):
    """Three slow probes (40 s each), then a server 90 s behind: it must be behind,
    although its block is newer than the clock read before the batch."""
    start = 1_800_000_000
    clock = {"now": start}
    replies = []
    targets = []
    for i in range(4):
        returns_at = start + 40 * (i + 1)
        lag = 90 if i == 3 else 2
        replies.append(LAST.format(created=returns_at - lag))
        targets.append(
            {
                "node": f"sb-0{i}",
                "address": "1.2.3.4:30003",
                "liteserver_public_key": "A" * 43 + "=",
            }
        )
    (tmp_path / "targets.json").write_text(json.dumps(targets))
    (tmp_path / "gc.json").write_text(json.dumps({"validator": {}}))
    answers = iter(replies)

    def run(argv, **kwargs):
        clock["now"] += 40  # each probe takes 40 s
        return subprocess.CompletedProcess(argv, 0, next(answers), "")

    args = argparse.Namespace(
        targets=tmp_path / "targets.json",
        global_config=tmp_path / "gc.json",
        lite_client="lite-client",
        out=tmp_path / "samples.jsonl",
    )
    assert coordinator.cmd_standby_probe(args, run=run, clock=lambda: clock["now"]) == 1
    rows = json.loads((tmp_path / "samples.jsonl").read_text())["rows"]
    assert [r["status"] for r in rows] == ["synced", "synced", "synced", "behind"]
    assert rows[3]["age"] == 90


# ---------------------------------------------------------------- the team-host onboarding


elections = load("testnet_elections_standby", "tos-elections.py")


def test_ssh_onboarding_enables_a_standby_pool_with_standby():
    standby = lib.pool_amounts(PROFILE, team=False, standby=True)
    seat = lib.pool_amounts(PROFILE, team=False)
    command = elections.enable_elections_command("sb-01", "standby", standby, PROFILE)
    assert command.endswith(f"--name sb-01 --standby --max-factor {standby['max_factor']}")
    assert "--stake-tos" not in command
    seat_command = elections.enable_elections_command("ext-01", "external", seat, PROFILE)
    assert f"--stake-tos {E['stake_tos']} " in seat_command and "--standby" not in seat_command
    # A role/funding mismatch is refused here, which onboard() calls before any funding.
    with pytest.raises(lib.TestnetError, match="standby pool: it gets no principal"):
        elections.enable_elections_command("sb-01", "standby", seat, PROFILE)
    too_low = dict(seat, stake=(E["stake_tos"] - 1) * NANO)
    with pytest.raises(lib.TestnetError, match="below elections.stake_tos"):
        elections.enable_elections_command("ext-01", "external", too_low, PROFILE)


def test_a_ceremony_without_the_standby_set_is_refused(tmp_path):
    """A missing standby-set.json would make every standby pool look like a seat."""
    (tmp_path / "genesis-records.json").write_text(json.dumps([{"validator_id": "ab" * 32}]))
    (tmp_path / "genesis-set.json").write_text("[]")
    with pytest.raises(lib.TestnetError, match="standby-set.json is missing"):
        elections.standby_validator_ids(tmp_path)
    with pytest.raises(lib.TestnetError, match="standby-set.json is missing"):
        elections.genesis_staking_account(tmp_path, "-1:" + "ab" * 32)
    (tmp_path / "standby-set.json").write_text(json.dumps([{"validator_id": "ab" * 32}]))
    assert elections.genesis_staking_account(tmp_path, "-1:" + "ab" * 32) == "standby"
    (tmp_path / "standby-set.json").write_text("[]")
    assert elections.genesis_staking_account(tmp_path, "-1:" + "ab" * 32) == "external"


operator = load("testnet_operator_standby", "tos-operator.py")


class PoolReader:
    def __init__(self, balance):
        self.balance = balance

    def account(self, pool):
        return "active", self.balance


POOL = "-1:" + "ab" * 32


DEPLOY = E["pool_deploy_tos"] * NANO


@pytest.mark.parametrize(
    "standby, funded, message",
    [
        # --standby on a funded pool (a seat's, or a standby someone funded).
        (True, E["pool_tos"] * NANO, "an unpromoted standby holds no principal"),
        (True, DEPLOY + 1, "an unpromoted standby holds no principal"),
    ],
)
def test_operator_onboard_refuses_a_flag_that_disagrees_with_the_pool(standby, funded, message):
    with pytest.raises(lib.TestnetError, match=message):
        operator.check_standby_role(standby, POOL, PoolReader(funded), PROFILE)


@pytest.mark.parametrize(
    "standby, funded",
    [
        (True, DEPLOY),
        (True, NANO),
        (False, E["pool_tos"] * NANO),
        # A seat after its first stake: a little left, more than the deploy credit
        # is not needed; its stake is in the Elector.
        (False, DEPLOY + 1),
    ],
)
def test_operator_onboard_accepts_a_flag_that_matches_the_pool(standby, funded):
    operator.check_standby_role(standby, POOL, PoolReader(funded), PROFILE)


def test_operator_onboard_checks_the_role_before_any_change():
    import inspect

    source = inspect.getsource(operator.onboard_host)
    assert source.index("check_standby_role(") < source.index("init-operator.sh")
    # A seat's onboarding on an unfunded pool stops before the pool is configured.
    funding = source.index("has not sent the principal yet")
    assert funding < source.index("vh.configure_pool(") < source.index("enable-elections.sh")
    assert "onboards with --standby" in source[funding : funding + 200]


def test_enable_elections_needs_the_standby_lite_server_for_standby():
    text = (SCRIPTS / "enable-elections.sh").read_text()
    assert "console-client/liteserver.pub" in text
    assert text.index('[ -f "$STANDBY_LITESERVER" ]') < text.index("stake-policy")


def test_the_standby_drop_in_is_replaced_only_by_its_named_hash():
    text = (SCRIPTS / "install-node.sh").read_text()
    body = text.split("install_standby() {", 1)[1].split("\n}\n", 1)[0]
    assert '[ "$REPLACE_STANDBY" != "$have" ]' in body
    assert "--replace-standby-drop-in $have" in body
    assert ".replaced-" in body  # the old drop-in is kept, never deleted
    for doc in ("OPERATOR.md", "CEREMONY.md"):
        assert "--replace-standby-drop-in" in (REPO / doc).read_text(), doc


def test_ssh_onboarding_checks_the_election_command_before_moving_value():
    import inspect

    source = inspect.getsource(elections.onboard)
    assert source.index("enable_elections_command(") < source.index("fund_from_bootstrap(")
    assert "host.run(enable_command)" in source
