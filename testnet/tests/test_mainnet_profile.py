"""network/profile-mainnet.json: what the main network's genesis is generated from."""

import sys
from pathlib import Path

TESTNET = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TESTNET / "scripts"))

import pytest  # noqa: E402
import testnet_lib as lib  # noqa: E402

PROFILE = TESTNET / "network" / "profile-mainnet.json"


@pytest.fixture(autouse=True)
def no_rehearsal(monkeypatch):
    """A mainnet profile is never loaded in a rehearsal environment."""
    monkeypatch.delenv(lib.REHEARSAL_ENV, raising=False)


def test_the_mainnet_profile_loads_as_a_main_network():
    profile = lib.load_profile(PROFILE)
    assert lib.network_kind(profile) == lib.KIND_MAINNET
    assert profile["genesis"]["source_date_epoch"] == 1798761600  # 2027-01-01 00:00 UTC


def test_the_schedule_is_the_decided_one():
    assert lib.validator_schedule(lib.load_profile(PROFILE)) == {
        "initial_set_valid_for": 65536,
        "elected_for": 65536,
        "elections_start_before": 32768,
        "elections_end_before": 8192,
        "stake_held_for": 32768,
    }


def test_the_supply_follows_from_one_team_validator():
    profile = lib.load_profile(PROFILE)
    plan = lib.election_plan(profile)
    assert (plan["team_validators"], plan["external_validators"]) == (1, 0)
    assert plan["bootstrap_wallet_tos"] == 20131
    assert plan["total_supply_tos"] == profile["genesis"]["total_supply_tos"] == 21131


def test_the_signing_domain_tag_is_derived_from_the_network():
    tag = lib.load_profile(PROFILE)["genesis"]["auth_network_tag"]
    assert tag["value"] == lib.derive_auth_network_tag("tos-mainnet", 1, 1).hex()


def test_the_node_commit_is_the_chosen_one():
    profile = lib.load_profile(PROFILE)
    assert profile["genesis"]["tos_revision"]["status"] == "CONFIRMED"
    assert lib.profile_tos_revision(profile) == "3e98ab58541868c2ca6d89a8d5d973d2890e294d"
