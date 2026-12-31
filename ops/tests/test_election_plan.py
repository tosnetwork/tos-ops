"""Tests for the December 5 network configuration: a genesis set of the team's one
validator, up to 20 external validators from the first election, every pool
staking the same one unit, and the funding and liveness plan
testnet_lib.election_plan derives from the number of external validators (E).

The Elector arithmetic is checked against a direct reading of elector-code.fc
(process_new_stake keeps 1 TOS of what arrives; try_elect caps each stake at
max_factor x the smallest elected stake and weighs it by (stake << 60) / total)
and against the onboarding rehearsal of 2026-11-24 (memo
public-testnet/DEC5-REHEARSAL-20261124.md): what arrives is the stake plus what
is left of tosctl's 1.2 TOS stake order after the pool's fees.
"""

import copy
import json
import os
from pathlib import Path

import pytest
import testnet_lib as lib
from testnet_support import SCRIPTS, unplanned_profile

NANO = 10**9
PROFILE_PATH = SCRIPTS.parent / "network" / "profile.json"
PRODUCTION = SCRIPTS.parent / "network" / "profile-production-timing.json"


def profile():
    """The repository profile before its ceremony values were set."""
    return unplanned_profile()


def planned(external, base=None):
    """The repository profile with the ceremony's values for `external` set."""
    p = copy.deepcopy(base or unplanned_profile())
    plan = lib.election_plan(p, external=external)
    p["elections"]["external_validators"] = external
    p["elections"]["bootstrap_wallet_tos"] = plan["bootstrap_wallet_tos"]
    p["genesis"]["total_supply_tos"] = plan["total_supply_tos"]
    return p


def credit(p, stake_tos):
    """The Elector's record of a pool stake order, computed here from the profile:
    the stake, plus the stake order's value less the pool's fees, less the
    Elector's 1 TOS."""
    e = p["elections"]
    return stake_tos * NANO + e["stake_order_nanotos"] - e["pool_new_stake_cost_nanotos"] - NANO


def expected_bootstrap(p, external):
    """The bootstrap wallet, summed here independently of election_plan: one team
    pool and `external` external pools, every one funded alike: at onboarding one
    stake (pool_tos) with the reserve and the deployment, and after election 1 the
    second unit (staged funding)."""
    e = p["elections"]
    pools = 1 + external
    owner = e["pool_tos"] + e["pool_owner_reserve_tos"] + e["pool_deploy_tos"]
    # fund-op-, fund-owner- and fund-second- per pool, and the sweep.
    transfers = 3 * pools + 1
    fees = -(-transfers * e["bootstrap_transfer_fee_nanotos"] // NANO)
    margin = e["bootstrap_margin_tos_per_pool"] * pools
    second = e["second_unit_tos"]
    return pools * (e["operator_funding_tos"] + owner + second) + margin + fees


def online_needed(validators):
    """The fewest of `validators` equal-weight validators that reach two thirds."""
    return next(k for k in range(1, validators + 1) if 3 * k >= 2 * validators)


# ---------------------------------------------------------------- the repository profile


def test_the_repository_profile_is_the_decided_configuration():
    p = lib.load_profile()
    g, e = p["genesis"], p["elections"]
    assert g["validators"] == 1
    assert g["validator_num"] == {
        "max_validators": 21,
        "max_main_validators": 21,
        "min_validators": 1,
    }
    assert g["stake_limits"] == {
        "min_stake_tos": 10000,
        "max_stake_tos": 10003,
        "min_total_stake_tos": 10000,
        "max_factor": 1,
    }
    assert e["max_external_validators"] == 20
    assert e["max_factor"] == "3.0" and e["external_max_factor"] == "3.0"
    assert e["stake_tos"] == 10002 and e["bootstrap_margin_tos_per_pool"] == 13
    for key in lib.REMOVED_ELECTION_KEYS:
        assert key not in e
    # The December 20 ceremony set these once registration closed: E = 16
    # external validators, no standby seats, and what `plan` derives for E.
    assert e["external_validators"] == 16 and e["standby_validators"] == 0
    assert e["bootstrap_wallet_tos"] == 340681 and g["total_supply_tos"] == 341681
    assert g["source_date_epoch"] == 1797811200  # T = 2026-12-21 00:00:00 UTC
    assert lib.election_plan(p) == lib.election_plan(unplanned_profile(), external=16)
    assert lib.genesis_supply_targets(p) == (340681 * NANO, 341681 * NANO)
    # Before a ceremony sets them, the plan and the genesis refuse.
    before = unplanned_profile()
    assert lib.election_plan(before, required=False) is None
    with pytest.raises(lib.TestnetError, match="external_validators is not set"):
        lib.election_plan(before)
    with pytest.raises(lib.TestnetError, match="positive whole number"):
        lib.genesis_supply_targets(before)
    note = p["status_note"]
    assert "two validator hosts" not in note and "half of the weight" not in note
    assert "Up to 20 external seats" in note and "new genesis" in note


def test_the_production_timing_profile_differs_only_in_its_schedule():
    a, b = json.loads(PROFILE_PATH.read_text()), json.loads(PRODUCTION.read_text())
    for p in (a, b):
        for key in ("status", "status_note"):
            p.pop(key)
        for key in ("election_params", "initial_set_valid_for_seconds", "schedule_note"):
            p["genesis"].pop(key)
    assert a == b
    lib.load_profile(PRODUCTION)


@pytest.mark.parametrize("key, value", [("team_stake_multiple", "10"), ("team_weight_percent", 50)])
def test_a_profile_with_the_team_multiple_model_is_refused(key, value):
    p = profile()
    p["elections"][key] = value
    with pytest.raises(lib.TestnetError, match="earlier team-multiple model"):
        lib.election_plan(p, required=False)


# ---------------------------------------------------------------- the plan, E = 0, 1, 5, 20


def test_no_external_validator_leaves_the_team_alone():
    plan = lib.election_plan(profile(), external=0)
    assert plan["team_validators"] == 1 and plan["unit_stake_tos"] == 10002
    # Staged funding: one stake (10,002 and 6 TOS of headroom) at onboarding, the
    # second unit after election 1; the totals are those of two units up front.
    assert plan["pool_principal_tos"] == 10008 and plan["owner_funding_tos"] == 10015
    assert plan["second_unit_tos"] == 10002
    assert plan["bootstrap_transfers"] == 4 and plan["bootstrap_transfer_fees_tos"] == 1
    assert plan["bootstrap_wallet_tos"] == expected_bootstrap(profile(), 0) == 20041
    assert plan["bootstrap_margin_tos"] == 13
    assert plan["total_supply_tos"] == 21041
    assert plan["team_weight_percent"] == 100 and plan["team_finalizes_alone"] is True
    assert plan["liveness"]["validators_online_needed"] == 1
    assert plan["liveness"]["offline_tolerated"] == 0
    # Without the team's pool no one stands: the set in office stays.
    assert plan["partial_sets"]["team_absent"]["concluded"] is False


def test_one_external_validator_halves_the_weight_and_tolerates_no_outage():
    plan = lib.election_plan(profile(), external=1)
    assert plan["bootstrap_wallet_tos"] == expected_bootstrap(profile(), 1) == 40081
    assert plan["team_weight_percent"] == 50
    # Neither side finalizes alone: both validators must be online.
    assert plan["team_finalizes_alone"] is False and plan["external_finalizes_alone"] is False
    assert plan["liveness"] == {
        "elected_validators": 2,
        "validators_online_needed": 2,
        "offline_tolerated": 0,
        "externals_online_needed_team_up": 1,
        "externals_online_needed_team_down": None,
        "stall": plan["liveness"]["stall"],
    }


def test_five_external_validators():
    plan = lib.election_plan(profile(), external=5)
    assert plan["bootstrap_wallet_tos"] == expected_bootstrap(profile(), 5) == 120241
    assert plan["total_supply_tos"] == 121241
    assert abs(plan["team_weight_percent"] - 100 / 6) < 1e-9
    assert plan["team_finalizes_alone"] is False and plan["external_finalizes_alone"] is True
    live = plan["liveness"]
    assert (live["validators_online_needed"], live["offline_tolerated"]) == (4, 2)
    assert live["externals_online_needed_team_up"] == 3
    assert live["externals_online_needed_team_down"] == 4


def test_twenty_external_validators_fill_the_set():
    plan = lib.election_plan(profile(), external=20)
    assert plan["bootstrap_wallet_tos"] == expected_bootstrap(profile(), 20) == 420841
    assert plan["bootstrap_transfers"] == 64
    assert abs(plan["team_weight_percent"] - 100 / 21) < 1e-9
    assert plan["external_finalizes_alone"] is True
    live = plan["liveness"]
    # 21 equal validators: 14 reach two thirds, so 7 may be offline and an eighth stalls.
    assert live["elected_validators"] == 21
    assert (live["validators_online_needed"], live["offline_tolerated"]) == (14, 7)
    assert live["externals_online_needed_team_up"] == 13
    assert live["externals_online_needed_team_down"] == 14
    assert "new genesis" in live["stall"]
    assert plan["team_max_factor"] == "3.0" and plan["external_max_factor"] == "3.0"
    assert plan["config_param_17_max_factor"] == 1


def test_e_above_twenty_is_refused():
    with pytest.raises(lib.TestnetError, match="exceed the 20 seats beside the genesis set's 1"):
        lib.election_plan(profile(), external=21)


@pytest.mark.parametrize("external", range(0, 21))
def test_every_e_is_planned(external):
    plan = lib.election_plan(profile(), external=external)
    assert plan["bootstrap_wallet_tos"] == expected_bootstrap(profile(), external)
    assert plan["total_supply_tos"] == plan["bootstrap_wallet_tos"] + 1000
    assert plan["team_finalizes_alone"] is (external == 0)
    assert plan["external_finalizes_alone"] is (external >= 2)
    live = plan["liveness"]
    assert live["validators_online_needed"] == online_needed(1 + external)
    assert live["offline_tolerated"] == 1 + external - online_needed(1 + external)
    # The team with any number of external validators standing elects all of them.
    for k, case in enumerate(plan["partial_sets"]["externals_standing_with_the_team"]):
        assert case["externals"] == k and case["elected"]


def test_external_pools_keep_the_tosctl_default():
    p = profile()
    p["elections"]["external_max_factor"] = "10.0"
    with pytest.raises(lib.TestnetError, match="external pools keep it"):
        lib.election_plan(p, external=0)


# ---------------------------------------------------------------- the weights, as the Elector sets them


def elector_set(p, external):
    """The elected set of the team pool and `external` external pools, simulated
    here from the stake orders, each credited as the Elector records it
    (credit()), with integer weights."""
    limits = lib.genesis_limits(p)
    unit = p["elections"]["stake_tos"]
    ft = int(lib.tosctl_max_factor(p) * lib.MAX_FACTOR_ONE)
    fe = int(lib.tosctl_max_factor(p, "external_max_factor") * lib.MAX_FACTOR_ONE)
    team = [("team-0", credit(p, unit), ft)]
    others = [("ext-%d" % i, credit(p, unit), fe) for i in range(external)]
    elected, why = lib.simulate_election(team + others, limits)
    assert elected is not None and len(elected) == 1 + external, why
    return elected


@pytest.mark.parametrize("external", range(0, 21))
def test_every_validator_carries_the_same_weight(external):
    """With ConfigParam 17's max factor 1 every stake counts in full (the smallest
    elected stake is every stake) and every elected validator weighs the same."""
    elected = elector_set(profile(), external)
    assert all(m["true_stake_nanotos"] == m["stake_nanotos"] for m in elected)
    assert len({m["weight"] for m in elected}) == 1


def test_a_larger_stake_buys_no_weight_at_max_factor_one():
    p = profile()
    limits = lib.genesis_limits(p)
    factor = 3 * lib.MAX_FACTOR_ONE
    others = [("ext-%d" % i, credit(p, 10_002), factor) for i in range(3)]
    # A pool that stakes both of its units at once is cut to the others' stake.
    elected, _ = lib.simulate_election([("big", credit(p, 20_004), factor)] + others, limits)
    assert len(elected) == 4 and len({m["weight"] for m in elected}) == 1
    big = next(m for m in elected if m["label"] == "big")
    assert big["true_stake_nanotos"] == credit(p, 10_002)
    # Without the max_stake cap a single stake larger than all the others counted
    # together would be elected alone: the Elector maximizes k x the k-th stake.
    uncapped = dict(limits, max_stake_tos=10_000_000)
    elected, _ = lib.simulate_election([("big", credit(p, 50_000), factor)] + others, uncapped)
    assert [m["label"] for m in elected] == ["big"]
    # With the profile's cap it takes one equal seat.
    elected, _ = lib.simulate_election([("big", credit(p, 50_000), factor)] + others, limits)
    assert len(elected) == 4 and len({m["weight"] for m in elected}) == 1


@pytest.mark.parametrize("units", [1, 2, 8, 40, 400])
def test_a_pool_staking_n_units_takes_exactly_one_equal_seat(units):
    """max_stake caps every stake to one credited unit before the Elector chooses."""
    p = profile()
    limits = lib.genesis_limits(p)
    factor = 3 * lib.MAX_FACTOR_ONE
    others = [("ext-%d" % i, credit(p, 10_002), factor) for i in range(20)]
    elected, _ = lib.simulate_election(
        [("big", credit(p, 10_002 * units), factor)] + others, limits
    )
    assert len(elected) == 21 and len({m["weight"] for m in elected}) == 1
    big = next(m for m in elected if m["label"] == "big")
    assert big["stake_nanotos"] <= limits["max_stake_tos"] * NANO


def test_election_one_funding_covers_one_pool_per_owner():
    """Staged funding: before election 1's result an owner holds one stake (in its
    pool) and the reserve, never a second stake for a second pool; the second unit
    follows election 1."""
    e = profile()["elections"]
    amounts = lib.pool_amounts(profile(), False)
    spare = amounts["owner_funding"] - amounts["principal"] - amounts["deploy"]
    assert spare == e["pool_owner_reserve_tos"] * NANO < amounts["stake"]
    assert amounts["stake"] <= amounts["principal"] < 2 * amounts["stake"]
    # 7 owners pooling everything they hold beside their own pools fund no seat.
    assert 7 * spare < amounts["stake"]


@pytest.mark.parametrize(
    "key, value, match",
    [
        ("pool_tos", 20010, "less than\ntwo|less than two"),
        ("pool_tos", 10001, "one stake"),
        ("second_unit_tos", 10003, "must be elections.stake_tos"),
    ],
)
def test_staged_funding_amounts_are_checked(key, value, match):
    p = profile()
    p["elections"][key] = value
    with pytest.raises(lib.TestnetError, match=match):
        lib.election_plan(p, required=False)


@pytest.mark.parametrize("cartel", [7, 8, 12, 20])
def test_pooled_owners_are_bounded_by_their_seat_count(cartel):
    """`cartel` of 20 external owners pool their whole principal (20,010 TOS each)
    into one pool. With the template's 10,000,000 cap the pool wins alone from 8;
    with the profile's cap it takes one seat and everyone else standing is elected,
    the team included."""
    p = profile()
    limits = lib.genesis_limits(p)
    factor = 3 * lib.MAX_FACTOR_ONE
    rest = [("team-0", credit(p, 10_002), factor)] + [
        ("ext-%d" % i, credit(p, 10_002), factor) for i in range(20 - cartel)
    ]
    pooled = [("cartel", 20_010 * cartel * NANO, factor)]
    elected, _ = lib.simulate_election(pooled + rest, limits)
    assert len(elected) == 1 + len(rest) and "team-0" in [m["label"] for m in elected]
    assert len({m["weight"] for m in elected}) == 1
    uncapped, _ = lib.simulate_election(pooled + rest, dict(limits, max_stake_tos=10_000_000))
    assert (len(uncapped) == 1) is (cartel >= 8)


@pytest.mark.parametrize("cap", [10_002, 10_004, 10_000_000])
def test_a_max_stake_other_than_one_credited_unit_is_refused(cap):
    p = profile()
    p["genesis"]["stake_limits"]["max_stake_tos"] = cap
    with pytest.raises(lib.TestnetError, match="max_stake_tos .* must be 10003"):
        lib.election_plan(p, required=False)


def test_the_team_alone_elects_itself_and_holds_everything():
    elected = elector_set(profile(), 0)
    assert [m["label"] for m in elected] == ["team-0"]
    assert elected[0]["weight"] == sum(m["weight"] for m in elected)


def test_finality_is_at_two_thirds_inclusive():
    assert lib.finalizes(2, 3) and lib.finalizes(200, 300) and not lib.finalizes(199, 300)
    # 14 of 21 equal validators finalize, 13 do not.
    assert lib.finalizes(14, 21) and not lib.finalizes(13, 21)


# ---------------------------------------------------------------- the Elector's credit, as rehearsed

# Rehearsal of 2026-11-24 (memo public-testnet/DEC5-REHEARSAL-20261124.md): stake
# orders of 15,002 and 10,002 TOS were recorded by the Elector as 15,002.1788215
# and 10,002.1788215 TOS, total 50,008.715286 for two of each; ConfigParam 34 gave
# them 345866405092531622 and 230594347210891865 at max factor 10.
REHEARSED_CREDITS = (15_002_178_821_500, 10_002_178_821_500)
REHEARSED_WEIGHTS = (345866405092531622, 230594347210891865)


def test_the_credit_model_is_the_rehearsed_elector_record():
    p = profile()
    # tosctl attaches 1.2 TOS; the pool keeps its fees and forwards the rest with the
    # stake (send mode 64); the Elector keeps 1 TOS.
    assert p["elections"]["stake_order_nanotos"] == 1_200_000_000
    assert lib.credit_surplus(p) == 178_821_500
    assert lib.elector_credit(15_002 * NANO, lib.credit_surplus(p)) == REHEARSED_CREDITS[0]
    assert credit(p, 10_002) == REHEARSED_CREDITS[1]
    assert 2 * sum(REHEARSED_CREDITS) == 50_008_715_286_000
    assert lib.election_plan(p, external=2)["unit_credit_nanotos"] == REHEARSED_CREDITS[1]


def test_the_simulation_reproduces_the_rehearsed_weights():
    """The simulation is the Elector's: at the rehearsal's max factor 10 it gives
    the rehearsed ConfigParam 34 weights exactly."""
    # The rehearsal's limits: max factor 10, the template's 10,000,000 max stake.
    limits = dict(
        lib.genesis_limits(profile()), max_factor=10, min_validators=2, max_stake_tos=10_000_000
    )
    members = [("team-%d" % i, REHEARSED_CREDITS[0], 10 * lib.MAX_FACTOR_ONE) for i in range(2)]
    members += [("ext-%d" % i, REHEARSED_CREDITS[1], 3 * lib.MAX_FACTOR_ONE) for i in range(2)]
    elected, _ = lib.simulate_election(members, limits)
    weights = {m["label"].split("-")[0]: m["weight"] for m in elected}
    assert (weights["team"], weights["ext"]) == REHEARSED_WEIGHTS


def test_a_stake_order_that_does_not_cover_the_fees_is_refused():
    p = profile()
    p["elections"]["pool_new_stake_cost_nanotos"] = 300_000_000
    with pytest.raises(lib.TestnetError, match="does not cover"):
        lib.election_plan(p, external=0)


# ---------------------------------------------------------------- election limits


def test_the_template_min_total_stake_would_stall_a_team_only_election():
    p = profile()
    p["genesis"]["stake_limits"]["min_total_stake_tos"] = 40000
    # One unit stake credited as 10,002.1788215 TOS: below 40,000.
    with pytest.raises(lib.TestnetError, match="team pool.* alone .* below min_total_stake"):
        lib.election_plan(p, required=False)
    # 10,002 is the most a floor may be with E = 0.
    p["genesis"]["stake_limits"]["min_total_stake_tos"] = 10002
    lib.election_plan(p, external=0)
    p["genesis"]["stake_limits"]["min_total_stake_tos"] = 10003
    with pytest.raises(lib.TestnetError, match="below min_total_stake"):
        lib.election_plan(p, external=0)


def test_min_validators_above_the_genesis_set_is_refused():
    p = profile()
    p["genesis"]["validator_num"]["min_validators"] = 2
    with pytest.raises(lib.TestnetError, match="concludes an election"):
        lib.genesis_limits(p)


def test_a_higher_config_param_17_max_factor_changes_nothing_for_equal_stakes():
    p = profile()
    p["genesis"]["stake_limits"]["max_factor"] = 10
    a, b = lib.election_plan(p, external=20), lib.election_plan(profile(), external=20)
    assert a["liveness"] == b["liveness"] and a["team_weight_percent"] == b["team_weight_percent"]


def test_a_stake_cut_by_a_max_factor_is_refused(monkeypatch):
    """If one pool's credit were above the smallest, max factor 1 would cut it, and
    the plan refuses rather than report a weight split the Elector would not give."""
    real = lib.simulate_election

    def heavier_team(members, limits):
        heavier = [(m, s + NANO if m.startswith("team-") else s, f) for m, s, f in members]
        return real(heavier, limits)

    monkeypatch.setattr(lib, "simulate_election", heavier_team)
    with pytest.raises(lib.TestnetError, match="stake of team-0 is cut by a max factor of 1.0"):
        lib.election_plan(profile(), external=3)


def test_a_tosctl_max_factor_outside_its_range_is_refused():
    p = profile()
    for value in ("101.0", "0.5", "three", 3):
        p["elections"]["max_factor"] = value
        with pytest.raises(lib.TestnetError, match="tosctl's election task refuses"):
            lib.election_plan(p, external=0)


def test_max_external_validators_is_the_seats_beside_the_genesis_set():
    p = profile()
    p["elections"]["max_external_validators"] = 19
    with pytest.raises(lib.TestnetError, match="less the genesis set's 1"):
        lib.election_plan(p, external=0)


def test_the_simulation_follows_the_elector_on_a_dropped_small_stake():
    limits = dict(lib.genesis_limits(profile()), max_stake_tos=10_000_000)
    one = lib.MAX_FACTOR_ONE
    # At max factor 1 a small stake drags every stake down to it; the Elector
    # leaves it out when the total is larger without it.
    members = [("a", 30_000 * NANO, one), ("b", 30_000 * NANO, one), ("c", 10_001 * NANO, one)]
    elected, _ = lib.simulate_election(members, limits)
    assert [m["label"] for m in elected] == ["a", "b"]
    # Below min_stake a stake is not a member at all.
    elected, why = lib.simulate_election([("a", 9_999 * NANO, one)] * 2, limits)
    assert elected is None and "min_total_stake" in why


# ---------------------------------------------------------------- the profile's ceremony values


def test_a_planned_profile_loads_and_any_wrong_value_refuses():
    p = planned(5)
    assert lib.election_plan(p)["external_validators"] == 5
    for section, key, value in (
        ("elections", "bootstrap_wallet_tos", 120240),
        ("genesis", "total_supply_tos", 120241),
        ("elections", "external_validators", 4),
    ):
        wrong = copy.deepcopy(p)
        wrong[section][key] = value
        with pytest.raises(lib.TestnetError, match="is not"):
            lib.election_plan(wrong)


def test_ceremony_values_are_set_together():
    p = profile()
    p["elections"]["bootstrap_wallet_tos"] = 20041
    with pytest.raises(lib.TestnetError, match="sets them together"):
        lib.election_plan(p, required=False)


def test_load_profile_refuses_a_wrong_bootstrap_total(tmp_path):
    p = planned(2)
    p["elections"]["bootstrap_wallet_tos"] += 1
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(p))
    with pytest.raises(lib.TestnetError, match="bootstrap_wallet_tos"):
        lib.load_profile(path)


def test_pool_amounts_are_the_same_for_team_and_external_pools():
    p = planned(4)
    team, other = lib.pool_amounts(p, True), lib.pool_amounts(p, False)
    assert team == other
    assert other["stake"] == 10002 * NANO and other["principal"] == 10008 * NANO
    assert other["owner_funding"] == (10008 + 5 + 2) * NANO
    # The second unit is a separate step after election 1.
    assert other["second_unit"] == 10002 * NANO
    assert team["max_factor"] == "3.0" and other["max_factor"] == "3.0"
    # An external pool needs no plan; a team pool does.
    assert lib.pool_amounts(profile(), False) == other
    with pytest.raises(lib.TestnetError, match="external_validators is not set"):
        lib.pool_amounts(profile(), True)


def load_coordinator():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "coordinator_plan", SCRIPTS / "testnet-coordinator.py"
    )
    coordinator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(coordinator)
    return coordinator


def test_the_plan_command_writes_a_planned_copy(tmp_path, capsys):
    coordinator = load_coordinator()
    out = tmp_path / "planned.json"
    assert coordinator.main(["plan", "--external-validators", "3", "--write", str(out)]) == 0
    printed = json.loads(capsys.readouterr().out.split("\nwrote ")[0])
    assert printed["set_in_profile"] == {
        "elections.external_validators": 3,
        "elections.standby_validators": 0,
        "elections.bootstrap_wallet_tos": expected_bootstrap(profile(), 3),
        "genesis.total_supply_tos": expected_bootstrap(profile(), 3) + 1000,
    }
    assert lib.election_plan(lib.load_profile(out))["unit_stake_tos"] == 10002
    # Never overwritten, and an impossible E is refused.
    assert coordinator.main(["plan", "--external-validators", "3", "--write", str(out)]) == 1
    assert coordinator.main(["plan", "--external-validators", "21"]) == 1


def test_the_plan_command_refuses_a_tag_that_is_not_the_hash_of_its_rule(tmp_path, capsys):
    """A profile whose AUTH tag was derived for another epoch than its rule names:
    refused by `plan` as the registration of a pool refuses it, before a wallet
    is made for it; nothing is written."""
    coordinator = load_coordinator()
    edited = json.loads(lib.PROFILE_PATH.read_text())
    entry = edited["genesis"]["auth_network_tag"]
    other = lib.derive_auth_network_tag(
        edited["network"], edited["global_id"]["value"], entry["campaign_epoch"] + 1
    )
    entry["value"] = other.hex()
    source, out = tmp_path / "profile.json", tmp_path / "planned.json"
    source.write_text(json.dumps(edited))
    asked = ["--profile", str(source), "plan", "--external-validators", "3", "--write", str(out)]
    assert coordinator.main(asked) == 1
    assert "genesis.auth_network_tag is not SHA-256 of" in capsys.readouterr().err
    assert not out.exists()
    entry["value"] = lib.derive_auth_network_tag(
        edited["network"], edited["global_id"]["value"], entry["campaign_epoch"]
    ).hex()
    source.write_text(json.dumps(edited))
    assert coordinator.main(asked) == 0 and out.exists()


@pytest.mark.parametrize("external", [1, 5, 20])
def test_the_plan_command_for_the_launch_sizes(external, capsys):
    assert load_coordinator().main(["plan", "--external-validators", str(external)]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["plan"]["team_validators"] == 1
    assert printed["plan"]["bootstrap_wallet_tos"] == expected_bootstrap(profile(), external)


# ---------------------------------------------------------------- the template patch


TEMPLATE_LINES = [
    "#!/usr/bin/create-state -s",
    lib.TEMPLATE_BOOTSTRAP_LINE,
    lib.TEMPLATE_VALIDATOR_NUM_LINE,
    lib.TEMPLATE_STAKE_LIMITS_LINE,
    "{ file>B",
    lib.TEMPLATE_MANIFEST_SIZE_LINE,
    "  {",
    "    17 swap register-validator",
    lib.TEMPLATE_MANIFEST_LOOP_LINE,
    lib.TEMPLATE_MANIFEST_END_LINE,
]


def test_the_patch_replaces_exactly_the_genesis_set_lines():
    limits = lib.genesis_limits(lib.load_profile())
    out = lib.patch_genesis_set("\n".join(TEMPLATE_LINES), limits, 20041).split("\n")
    assert out == [
        "#!/usr/bin/create-state -s",
        "TM$20041 constant main_wallet_genesis_balance",
        "21 21 1 config.validator_num!",
        "TM$10000 TM$10003 TM$10000 sg~1 config.validator_stake_limits!",
        "{ file>B",
        '  dup Blen 1376 <> abort"PQ manifest must contain exactly 1 1376-byte records"',
        "  {",
        "    17 swap register-validator",
        "  } 1 times drop",
        lib.TEMPLATE_MANIFEST_END_LINE,
    ]


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda t: t + ["22 22 3 config.validator_num!"], "config.validator_num!"),
        (lambda t: t + ["TM$1 TM$2 TM$3 sg~1 config.validator_stake_limits!"], "stake_limits"),
        (
            lambda t: t + ["TM$1 constant main_wallet_genesis_balance"],
            "main_wallet_genesis_balance",
        ),
        (lambda t: [x for x in t if x != lib.TEMPLATE_VALIDATOR_NUM_LINE], "validator_num"),
        (
            lambda t: [x for x in t if x != lib.TEMPLATE_MANIFEST_SIZE_LINE],
            "not found exactly once",
        ),
        (lambda t: t[:-1] + ["} : other-word"], "not the reviewed one"),
        (lambda t: t + ["  } 4 times drop"], "times drop"),
    ],
)
def test_the_patch_refuses_an_unreviewed_template(change, message):
    limits = lib.genesis_limits(lib.load_profile())
    with pytest.raises(lib.TestnetError, match=message):
        lib.patch_genesis_set("\n".join(change(list(TEMPLATE_LINES))), limits, 40105)


def test_the_patch_applies_to_the_canonical_template():
    limits = lib.genesis_limits(lib.load_profile())
    root = os.environ.get("TOS_ROOT")
    if not root:
        pytest.skip("TOS_ROOT not set")
    text = (Path(root) / "crypto/smartcont/gen-zerostate.fif").read_text()
    out = lib.patch_genesis_set(text, limits, 40105)
    changed = [(a, b) for a, b in zip(text.split("\n"), out.split("\n"), strict=True) if a != b]
    assert len(changed) == 5
    assert ("  } 4 times drop", "  } 1 times drop") in changed


@pytest.mark.parametrize("external", range(0, 21))
def test_the_team_absent_is_reported(external):
    """Not prevented and not refused: without the team's pool the external
    validators elect themselves from E = 1 and hold everything."""
    case = lib.election_plan(profile(), external=external)["partial_sets"]["team_absent"]
    if external >= 1:
        assert case["concluded"] and case["elected"]
        assert case["external_finalizes_alone"] and case["team_weight_percent"] == 0
    else:
        assert not case["concluded"]  # no stake at all
