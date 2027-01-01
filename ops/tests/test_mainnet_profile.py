"""network/profile-mainnet.json: what the main network's genesis is generated from."""

import re
import sys
from pathlib import Path

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS / "scripts"))

import preflight  # noqa: E402
import pytest  # noqa: E402
import tos_lib as lib  # noqa: E402

PROFILE = OPS / "network" / "profile-mainnet.json"


@pytest.fixture(autouse=True)
def no_rehearsal(monkeypatch):
    """A mainnet profile is never loaded in a rehearsal environment."""
    monkeypatch.delenv(lib.REHEARSAL_ENV, raising=False)


def test_the_mainnet_profile_loads_as_a_main_network():
    profile = lib.load_profile(PROFILE)
    assert lib.network_kind(profile) == lib.KIND_MAINNET
    assert profile["genesis"]["source_date_epoch"] == 1798761600  # 2027-01-01 00:00 UTC


def test_the_fee_wallet_cap_is_the_decided_one_and_follows_from_its_basis():
    """70 TOS: one team seat, about 1.44 TOS per seat and election, a month of
    elections at this profile's term, 20 % margin, rounded up to ten."""
    profile = lib.load_profile(PROFILE)
    elections = profile["elections"]
    assert elections["fee_wallet_max_tos"] == 70
    assert "2026-12-30" in elections["fee_wallet_max_note"]
    term = lib.validator_schedule(profile)["elected_for"]
    month = 30 * 86_400 // term + 1  # elections in a month, rounded up
    assert month == 40
    needed_millitos = 1_440 * month * 12 // 10  # 1.44 TOS each, with 20 %
    assert needed_millitos == 69_120
    assert -(-needed_millitos // 10_000) * 10 == elections["fee_wallet_max_tos"]


def test_the_fee_wallet_cap_is_what_the_commands_read():
    import tos_ops as ops

    assert ops.fee_wallet_cap(PROFILE) == 70 * 10**9


def test_no_other_profile_sets_a_fee_wallet_cap():
    others = sorted(p for p in PROFILE.parent.glob("profile*.json") if p != PROFILE)
    assert others
    for path in others:
        import json

        assert "fee_wallet_max_tos" not in json.loads(path.read_text())["elections"], path


def test_the_schedule_is_the_decided_one():
    assert lib.validator_schedule(lib.load_profile(PROFILE)) == {
        "initial_set_valid_for": 65536,
        "elected_for": 65536,
        "elections_start_before": 32768,
        "elections_end_before": 8192,
        "stake_held_for": 32768,
    }


def test_the_supply_is_one_team_validator_and_the_reserve():
    profile = lib.load_profile(PROFILE)
    plan = lib.election_plan(profile)
    assert (plan["team_validators"], plan["external_validators"]) == (1, 0)
    assert plan["bootstrap_wallet_tos"] == 100_000
    assert plan["bootstrap_wallet_tos"] - plan["bootstrap_reserve_tos"] == 20_131
    assert plan["total_supply_tos"] == profile["genesis"]["total_supply_tos"] == 101_000
    assert plan["total_supply_tos"] == lib.MAINNET_TOTAL_SUPPLY_TOS


def test_the_reserve_funds_three_external_validators():
    profile = lib.load_profile(PROFILE)
    del profile["elections"]["bootstrap_reserve_tos"]
    alone = lib.election_plan(profile, external=0)["bootstrap_wallet_tos"]
    assert lib.election_plan(profile, external=3)["bootstrap_wallet_tos"] - alone <= 79_869
    assert lib.election_plan(profile, external=4)["bootstrap_wallet_tos"] - alone > 79_869


@pytest.mark.parametrize("value", [79_868, 0, None, -1, True, "79869"])
def test_a_supply_the_reserve_does_not_explain_is_refused(value):
    profile = lib.load_profile(PROFILE)
    profile["elections"]["bootstrap_reserve_tos"] = value
    with pytest.raises(lib.OpsError):
        lib.election_plan(profile)


def test_a_test_network_has_no_reserve():
    profile = lib.load_profile()
    profile["elections"]["bootstrap_reserve_tos"] = 1
    with pytest.raises(lib.OpsError, match="mainnet profile only"):
        lib.election_plan(profile, external=0)


def test_the_signing_domain_tag_is_derived_from_the_network():
    tag = lib.load_profile(PROFILE)["genesis"]["auth_network_tag"]
    assert tag["value"] == lib.derive_auth_network_tag("tos-mainnet", 1, 1).hex()


def test_the_node_commit_is_the_chosen_one():
    profile = lib.load_profile(PROFILE)
    assert profile["genesis"]["tos_revision"]["status"] == "CONFIRMED"
    assert lib.profile_tos_revision(profile) == "e03a7fc1b1cdbf620e2fadc93314a0d35a3cbb07"


@pytest.mark.parametrize(
    "roles, mem_kib, passes",
    [
        (["dht"], 983180, True),  # what Linux reports on a 1 GB virtual machine
        (["dht"], 512 * 1024, False),
        (["dht", "fullnode"], 983180, False),
        (["fullnode"], 983180, False),
        (["validator"], 983180, False),
    ],
)
def test_only_a_dht_host_may_have_one_gigabyte(roles, mem_kib, passes):
    floor = preflight.role_floor(roles, lib.load_profile(PROFILE))
    assert (mem_kib / 1048576 >= floor["min_memory_gib"]) is passes


def test_ci_runs_against_the_node_revision_operators_build():
    """The profile names the revision that made the genesis; that one never changes."""
    guide = (OPS / "MAINNET-OPERATOR.md").read_text()
    (built,) = re.findall(r"^\| `tos` commit \| `([0-9a-f]{40})` \|$", guide, re.M)
    for name in ("tos-revision", "owner-tool-revision"):
        assert (OPS.parent / ".github" / name).read_text().strip() == built, name
