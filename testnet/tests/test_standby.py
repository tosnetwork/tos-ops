"""Standby seats (owner ruling 2026-12-01): every participating validator is rewarded.

Applicants after the 20 validator seats take standby seats (up to
elections.max_standby). A standby pool stakes less than a seat, so the Elector's
own ordering (stake, then earliest submission, then the first max_validators)
elects it only for a place no seat takes. Synthetic inputs only.
"""

import argparse
import importlib.util
import json
import math
import subprocess
from pathlib import Path

import pytest
import testnet_apply as ta
import testnet_bundle as tb
import testnet_lib as lib
from test_onefile_submission import make_application, preflight_report
from testnet_support import SCRIPTS

PROFILE = lib.load_profile()
E = PROFILE["elections"]
NANO = lib.NANOTOS
REPO = SCRIPTS.parent


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


coordinator = load("testnet_coordinator_standby", "testnet-coordinator.py")


def limits():
    return lib.genesis_limits(PROFILE)


# ---------------------------------------------------------------- the Elector's rule


def credits():
    surplus = lib.credit_surplus(PROFILE)
    unit = lib.elector_credit(E["stake_tos"] * NANO, surplus)
    standby = lib.elector_credit(E["standby_stake_tos"] * NANO, surplus)
    return unit, standby


def test_k_times_kth_stake_elects_the_standby_into_a_free_place():
    """Re-derived by hand: 20 seats at a unit and one standby, k = 21 must win."""
    unit, standby = credits()
    assert standby >= limits()["min_stake_tos"] * NANO
    assert standby < unit < limits()["max_stake_tos"] * NANO
    with_standby = 21 * standby  # every stake counted at the smallest (max factor 1)
    seats_only = 20 * unit
    assert with_standby > seats_only
    assert (with_standby - seats_only) / NANO == pytest.approx(
        21 * E["standby_stake_tos"] - 20 * E["stake_tos"] + lib.credit_surplus(PROFILE) / NANO
    )


def seat_members(n):
    unit, _ = credits()
    return [("team-0", unit, 3 << 16)] + [(f"external-{i:02d}", unit, 3 << 16) for i in range(n)]


def standby_members(n):
    _, standby = credits()
    return [(f"standby-{i:02d}", standby, 3 << 16) for i in range(n)]


def test_while_every_seat_stakes_no_standby_is_elected():
    elected, _ = lib.simulate_election(seat_members(20) + standby_members(40), limits())
    assert len(elected) == 21
    assert not [m for m in elected if m["label"].startswith("standby-")]
    # Every seat counts its full stake: no cut by the max factor.
    assert all(m["true_stake_nanotos"] == m["stake_nanotos"] for m in elected)


def test_a_seat_that_does_not_stake_is_replaced_by_the_earliest_standby():
    seats = seat_members(20)
    absent = seats[:-1]
    elected, _ = lib.simulate_election(absent + standby_members(40), limits())
    labels = [m["label"] for m in elected]
    assert len(labels) == 21 and labels[-1] == "standby-00"
    # max factor 1: every elected validator counts the smallest stake, so all weigh the same.
    assert len({m["weight"] for m in elected}) == 1
    two_absent, _ = lib.simulate_election(seats[:-2] + standby_members(40), limits())
    assert [m["label"] for m in two_absent][-2:] == ["standby-00", "standby-01"]


def test_the_plan_funds_the_standby_pools_and_checks_the_rule():
    plan = lib.election_plan(PROFILE, external=20, standby=40)
    seats = lib.election_plan(PROFILE, external=20, standby=0)
    # The owner receives the standby second unit with its funding and keeps it until
    # the standby is elected: two bootstrap transfers per standby pool.
    owner = E["standby_pool_tos"] + E["pool_owner_reserve_tos"] + E["pool_deploy_tos"]
    owner += E["standby_second_unit_tos"]
    per_pool = E["operator_funding_tos"] + owner + E["bootstrap_margin_tos_per_pool"]
    fees = math.ceil((3 * 21 + 2 * 40 + 1) * E["bootstrap_transfer_fee_nanotos"] / NANO)
    expected = (
        seats["bootstrap_wallet_tos"] - seats["bootstrap_transfer_fees_tos"] + 40 * per_pool + fees
    )
    assert plan["bootstrap_wallet_tos"] == expected
    assert plan["total_supply_tos"] == expected + 1000
    assert plan["standby_elected_with_every_pool"] == []
    promotion = plan["standby_promotion_one_seat_absent"]
    assert promotion["standby_elected"] == ["standby-00"] and promotion["equal_weights"]
    # Fewer seats than places: standby pools fill them from election 1.
    small = lib.election_plan(PROFILE, external=5, standby=10)
    assert small["standby_elected_with_every_pool"] == [f"standby-{i:02d}" for i in range(10)]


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
        ({"standby_stake_tos": 10_002}, "less than a seat's unit"),
        ({"standby_stake_tos": 9_999}, "below ConfigParam 17's min_stake"),
        ({"standby_second_unit_tos": 9_000}, "standby_second_unit_tos"),
        ({"standby_pool_tos": 20_000}, "rank it with the seats"),
        ({"standby_pool_tos": 10_003}, "rank it with the seats"),
        ({"standby_pool_tos": 10_000}, "cannot fund the standby stake"),
        ({"max_standby": 300}, "registrations per election"),
    ],
)
def test_the_standby_terms_are_checked(change, message):
    profile = json.loads(json.dumps(PROFILE))
    profile["elections"].update(change)
    with pytest.raises(lib.TestnetError, match=message):
        lib.election_plan(profile, external=20, standby=1)


def test_a_standby_pool_cannot_fund_a_stake_that_ranks_with_the_seats():
    """The Elector sorts on the raw stake and caps at max_stake only afterwards. The
    pool keeps 1 TOS for storage, so 10,002 funds at most 10,001: never 10,002 or the
    10,003 a reviewer tried, and 10,001 still loses to every seat."""
    fundable = E["standby_pool_tos"] * NANO - lib.POOL_STORAGE_RESERVE_NANOTOS
    assert E["standby_stake_tos"] * NANO <= fundable < E["stake_tos"] * NANO
    assert fundable < 10_003 * NANO
    surplus = lib.credit_surplus(PROFILE)
    greedy = lib.elector_credit(fundable, surplus)
    standby = [(f"standby-{i:02d}", greedy, 3 << 16) for i in range(40)]
    # Even when every standby stakes all it can, and before any seat: no seat loses.
    elected, _ = lib.simulate_election(standby + seat_members(20), limits())
    assert not [m for m in elected if m["label"].startswith("standby-")]
    # And with one seat absent, the earliest standby still takes only that place
    # (k x k-th: 21 x 10,000.18 or more beats 20 x 10,002.18).
    elected, _ = lib.simulate_election(seat_members(19) + standby, limits())
    assert [m["label"] for m in elected][-1:] == ["standby-00"] and len(elected) == 21


def test_standby_pools_are_funded_with_the_standby_amounts():
    seat = lib.pool_amounts(PROFILE, team=False)
    standby = lib.pool_amounts(PROFILE, team=False, standby=True)
    assert standby["stake"] == E["standby_stake_tos"] * NANO < seat["stake"]
    assert standby["second_unit"] == E["standby_second_unit_tos"] * NANO
    assert standby["principal"] == E["standby_pool_tos"] * NANO
    # The owner holds the second unit from onboarding; it reaches the pool only
    # once the standby is elected (second-unit).
    owner = E["standby_pool_tos"] + E["pool_owner_reserve_tos"] + E["pool_deploy_tos"]
    assert standby["owner_funding"] == (owner + E["standby_second_unit_tos"]) * NANO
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
    unit = REPO / "systemd" / "tos-testnet-validator.service"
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
    assert coordinator.main(["intake-apply", str(apps), "--out", str(out)]) == 0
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
    assert coordinator.main(["intake-apply", str(apps), "--out", str(out)]) == 0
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
        {"name": "ann", "standby": 3}, "sb-03", "ann-node", "-1:" + "a" * 64, "<c>", PROFILE
    )
    for needed in (
        "standby seat 3",
        "1,000 TOS",
        "320 GiB free",
        f"TCP {PROFILE['ports']['liteserver_tcp']}",
        "--role validator --role archive",
        "bundle --standby",
        "2026-12-03 12:00 UTC",
        "2026-12-02 18:00 UTC",
        f"{E['standby_stake_tos']} TOS",
        "earliest standby stake takes the free place",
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
    terms = (REPO / "VALIDATOR-REWARD-TERMS.md").read_text()
    assert "At most 20 participants" not in terms
    assert "Every qualified participant receives the reward" in terms
    assert "standby seat" in terms and "1,000 TOS each" in terms
    rules = (REPO / "REWARD-ACCEPTANCE-20261205.md").read_text()
    assert "at most 20 rewards" not in rules
    section = rules.split("## 8. Standby seats", 1)[1]
    for needed in (
        "S1",
        "S2",
        "S3",
        "S4",
        "S5",
        "S6",
        "85 %",
        "60 s",
        "standby-probe",
        "read-only",
        "standby_not_staking",
        "missed day",
    ):
        assert needed in section, needed
    announcement = (REPO / "ANNOUNCEMENT-20261205.md").read_text()
    assert "At most 20 participants" not in announcement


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


elections = load("testnet_elections_standby", "testnet-elections.py")


def test_ssh_onboarding_enables_a_standby_pool_with_standby():
    standby = lib.pool_amounts(PROFILE, team=False, standby=True)
    seat = lib.pool_amounts(PROFILE, team=False)
    command = elections.enable_elections_command("sb-01", "standby", standby, PROFILE)
    assert command.endswith(f"--name sb-01 --standby --max-factor {standby['max_factor']}")
    assert "--stake-tos" not in command
    seat_command = elections.enable_elections_command("ext-01", "external", seat, PROFILE)
    assert f"--stake-tos {E['stake_tos']} " in seat_command and "--standby" not in seat_command
    # A stake/role mismatch is refused here, which onboard() calls before any funding.
    with pytest.raises(lib.TestnetError, match="standby pool"):
        elections.enable_elections_command("sb-01", "standby", seat, PROFILE)
    with pytest.raises(lib.TestnetError, match="below elections.stake_tos"):
        elections.enable_elections_command("ext-01", "external", standby, PROFILE)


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


operator = load("testnet_operator_standby", "testnet-operator.py")


class PoolReader:
    def __init__(self, balance):
        self.balance = balance

    def account(self, pool):
        return "active", self.balance


POOL = "-1:" + "ab" * 32


@pytest.mark.parametrize(
    "standby, funded, message",
    [
        # A seat pool (pool_tos) onboarded with --standby, and the reverse.
        (True, E["pool_tos"], "enough for a seat's stake"),
        (False, E["standby_pool_tos"], "onboard it with --standby"),
    ],
)
def test_operator_onboard_refuses_a_flag_that_disagrees_with_the_pool(standby, funded, message):
    with pytest.raises(lib.TestnetError, match=message):
        operator.check_standby_role(standby, POOL, PoolReader(funded * NANO), PROFILE)


@pytest.mark.parametrize(
    "standby, funded",
    [
        (True, E["standby_pool_tos"]),
        (False, E["pool_tos"]),
        # After the first stake the funding no longer tells; the stake amounts do
        # (participants flags a mismatch).
        (True, 2),
        (False, 2),
    ],
)
def test_operator_onboard_accepts_a_flag_that_matches_the_pool(standby, funded):
    operator.check_standby_role(standby, POOL, PoolReader(funded * NANO), PROFILE)


def test_operator_onboard_checks_the_role_before_any_change():
    import inspect

    source = inspect.getsource(operator.onboard_host)
    assert source.index("check_standby_role(") < source.index("init-operator.sh")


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
