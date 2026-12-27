"""Genesis basechain gas credit (the gas_credit field of ConfigParam 21).

The template's config.gas_prices! line is rewritten from
genesis.basechain_gas_credit, that one field only; the masterchain line is
never changed. The post-genesis check reads ConfigParam 20 and 21 back and
refuses anything but the template's masterchain credit and the profile's
basechain credit.
"""

from __future__ import annotations

import copy
import json

import pytest
import test_genesis_consensus_policy as policy
import testnet_lib as lib

TEMPLATE = policy.TEMPLATE
PATCHED_LINE = "436907 2 *M 2 *M 32000 20 *M TM$0.1 TM$1.0 100 667 config.gas_prices!"


def patch(text=TEMPLATE, **kw):
    return policy.patch(text, **kw)


# ---------------------------------------------------------------- template


def test_the_reviewed_lines_are_the_templates():
    assert lib.TEMPLATE_GAS_PRICES_LINE == (
        "436907 2 *M 2 *M 20000 20 *M TM$0.1 TM$1.0 100 667 config.gas_prices!"
    )
    assert lib.TEMPLATE_MC_GAS_PRICES_LINE == (
        "32768000 1 *M 70 *M 10000 2500000 TM$0.1 TM$1.0 100 50000 config.mc_gas_prices!"
    )


def test_only_the_credit_field_of_the_basechain_line_changes():
    before = patch().split("\n")
    after = patch(basechain_gas_credit=32000).split("\n")
    changed = [(a, b) for a, b in zip(before, after, strict=True) if a != b]
    assert changed == [(lib.TEMPLATE_GAS_PRICES_LINE, PATCHED_LINE)]
    assert after.count(lib.TEMPLATE_MC_GAS_PRICES_LINE) == 1


@pytest.mark.parametrize("credit", [None, 20000])
def test_the_templates_credit_leaves_the_line_unchanged(credit):
    lines = patch(basechain_gas_credit=credit).split("\n")
    assert lines.count(lib.TEMPLATE_GAS_PRICES_LINE) == 1
    assert lines.count(lib.TEMPLATE_MC_GAS_PRICES_LINE) == 1


@pytest.mark.parametrize("credit", [20000, 20001, 32000, 2000000])
def test_credits_within_the_bounds_are_written(credit):
    assert f"436907 2 *M 2 *M {credit} 20 *M " in patch(basechain_gas_credit=credit)


@pytest.mark.parametrize("credit", [0, -1, 19999, 2000001, 2**64, True, "32000", 32000.0])
def test_a_credit_outside_the_bounds_is_refused(credit):
    with pytest.raises(lib.TestnetError, match="basechain gas credit must be an integer from"):
        patch(basechain_gas_credit=credit)


BASE, MC = lib.TEMPLATE_GAS_PRICES_LINE, lib.TEMPLATE_MC_GAS_PRICES_LINE


@pytest.mark.parametrize(
    "text",
    [
        # Another credit, another field, a comment on the line, the line gone or twice.
        TEMPLATE.replace(BASE, BASE.replace(" 20000 ", " 10000 ")),
        TEMPLATE.replace(BASE, BASE.replace("436907", "436908")),
        TEMPLATE.replace(BASE, BASE.replace("2 *M 2 *M", "2 *M")),
        TEMPLATE.replace(BASE, BASE + " // basechain"),
        TEMPLATE.replace(BASE, "// gone"),
        TEMPLATE + "\n" + BASE,
        TEMPLATE + "\n1 1 1 1 1 1 1 1 1 config.gas_prices!",
    ],
)
@pytest.mark.parametrize("credit", [None, 32000])
def test_a_template_with_another_basechain_gas_line_is_refused(text, credit):
    with pytest.raises(lib.TestnetError, match="config.gas_prices! line is not exactly"):
        patch(text, basechain_gas_credit=credit)


@pytest.mark.parametrize(
    "text",
    [
        TEMPLATE.replace(MC, MC.replace(" 10000 ", " 20000 ")),
        TEMPLATE.replace(MC, "// gone"),
        TEMPLATE + "\n" + MC,
    ],
)
def test_a_template_with_another_masterchain_gas_line_is_refused(text):
    with pytest.raises(lib.TestnetError, match="config.mc_gas_prices! line is not exactly"):
        patch(text, basechain_gas_credit=32000)


# ---------------------------------------------------------------- profile


@pytest.mark.parametrize("path", sorted(lib.PROFILE_PATH.parent.glob("profile*.json")))
def test_the_repository_profiles_name_the_decided_credit(path, monkeypatch):
    monkeypatch.delenv(lib.REHEARSAL_ENV, raising=False)
    assert path.name in ("profile.json", "profile-production-timing.json", "profile-mainnet.json")
    assert lib.profile_basechain_gas_credit(lib.load_profile(path)) == 32000


def test_a_profile_without_the_key_keeps_the_templates_credit():
    profile = copy.deepcopy(lib.load_profile())
    del profile["genesis"]["basechain_gas_credit"]
    assert lib.profile_basechain_gas_credit(profile) == lib.TEMPLATE_GAS_CREDIT == 20000


@pytest.mark.parametrize("credit", [19999, 2000001, "32000", 32000.5, True, 0])
def test_load_profile_refuses_a_credit_outside_the_bounds(tmp_path, credit):
    profile = json.loads(lib.PROFILE_PATH.read_text())
    profile["genesis"]["basechain_gas_credit"] = credit
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(profile))
    with pytest.raises(lib.TestnetError, match="basechain gas credit must be an integer from"):
        lib.load_profile(path)


# ---------------------------------------------------------------- read-back


def prices_cell(credit, tag=0xDE, flat=True):
    fields = [436907, 2000000] + ([2000000] if tag == 0xDE else [])
    fields += [credit, 20000000, 100000000, 1000000000]
    data = bytes([tag]) + b"".join(value.to_bytes(8, "big") for value in fields)
    if flat:
        data = bytes([0xD1]) + (100).to_bytes(8, "big") + (667).to_bytes(8, "big") + data
    return lib.Cell(data, len(data) * 8, [])


def test_gas_prices_decodes_every_field():
    assert lib.gas_prices(prices_cell(32000), 21) == {
        "flat_gas_limit": 100,
        "flat_gas_price": 667,
        "gas_price": 436907,
        "gas_limit": 2000000,
        "special_gas_limit": 2000000,
        "gas_credit": 32000,
        "block_gas_limit": 20000000,
        "freeze_due_limit": 100000000,
        "delete_due_limit": 1000000000,
    }
    plain = lib.gas_prices(prices_cell(32000, tag=0xDD, flat=False), 21)
    assert plain["gas_credit"] == 32000
    assert not {"special_gas_limit", "flat_gas_limit", "flat_gas_price"} & set(plain)


def state_with(monkeypatch, mc, wc):
    params = {20: prices_cell(mc), 21: prices_cell(wc)}
    monkeypatch.setattr(lib, "zero_state_config", lambda boc: (None, 2, params))


def test_the_profiles_credit_is_read_back(monkeypatch):
    state_with(monkeypatch, 10000, 32000)
    credits = lib.zero_state_gas_credits(b"", 32000)
    assert credits == {20: 10000, 21: 32000}
    assert lib.gas_credits_record(credits) == {"masterchain": 10000, "basechain": 32000}


def test_a_state_with_the_templates_credit_is_refused_for_the_profiles(monkeypatch):
    state_with(monkeypatch, 10000, 20000)
    with pytest.raises(
        lib.TestnetError, match="ConfigParam 21 gas_credit is 20000, expected 32000"
    ):
        lib.zero_state_gas_credits(b"", 32000)


@pytest.mark.parametrize("expected", [None, 20000])
def test_a_raised_credit_is_refused_when_the_profile_names_none(monkeypatch, expected):
    state_with(monkeypatch, 10000, 32000)
    with pytest.raises(
        lib.TestnetError, match="ConfigParam 21 gas_credit is 32000, expected 20000"
    ):
        lib.zero_state_gas_credits(b"", expected)


def test_the_masterchain_credit_stays_the_templates(monkeypatch):
    state_with(monkeypatch, 32000, 32000)
    with pytest.raises(
        lib.TestnetError, match="ConfigParam 20 gas_credit is 32000, expected 10000"
    ):
        lib.zero_state_gas_credits(b"", 32000)


# ---------------------------------------------------------------- the real template and create-state


def tos_template():
    text = policy.tos_template()
    lines = text.split("\n")
    if lines.count(BASE) != 1 or lines.count(MC) != 1:
        pytest.fail("TOS_ROOT's template no longer writes the reviewed gas prices lines")
    return text


def epoch10_template(text, credit):
    profile = lib.load_profile()
    version, suites = lib.profile_genesis_consensus(profile)
    return lib.patch_genesis_set(
        lib.patch_template(
            text,
            2,
            policy.EPOCH,
            lib.validator_schedule(profile),
            policy.TAG,
            global_version=version,
            pq_consensus_suites=suites,
            basechain_gas_credit=credit,
        ),
        lib.genesis_limits(profile),
        lib.election_plan(profile)["bootstrap_wallet_tos"],
    )


def test_the_real_template_changes_in_exactly_the_credit_field():
    text = tos_template()
    credit = lib.profile_basechain_gas_credit(lib.load_profile())
    before = epoch10_template(text, None).split("\n")
    after = epoch10_template(text, credit).split("\n")
    changed = [(a, b) for a, b in zip(before, after, strict=True) if a != b]
    assert changed == [(BASE, PATCHED_LINE)]


def built_gas_prices(directory, text):
    directory.mkdir()
    run = policy.run_create_state(directory, text)
    assert run.returncode == 0, run.stdout[-2000:] + run.stderr[-2000:]
    boc = (directory / "zerostate.boc").read_bytes()
    params = lib.zero_state_config(boc)[2]
    return boc, params, {n: lib.gas_prices(params[n], n) for n in (20, 21)}


def test_create_state_writes_the_profiles_credit_and_nothing_else(tmp_path):
    """The real create-state at TOS_ROOT: the state from the profile's template
    carries the profile's basechain credit, and against the state from the same
    template without it every other gas price field and every other
    configuration parameter is the same."""
    text = tos_template()
    credit = lib.profile_basechain_gas_credit(lib.load_profile())
    assert credit == 32000
    boc, params, prices = built_gas_prices(tmp_path / "patched", epoch10_template(text, credit))
    plain_boc, plain_params, plain = built_gas_prices(
        tmp_path / "template", epoch10_template(text, None)
    )
    assert plain[21]["gas_credit"] == 20000 and prices[21]["gas_credit"] == 32000
    assert {**prices[21], "gas_credit": 20000} == plain[21]
    assert prices[20] == plain[20] and prices[20]["gas_credit"] == 10000
    assert prices[21] == {
        "flat_gas_limit": 100,
        "flat_gas_price": 667,
        "gas_price": 436907,
        "gas_limit": lib.TEMPLATE_GAS_LIMIT,
        "special_gas_limit": 2000000,
        "gas_credit": 32000,
        "block_gas_limit": 20000000,
        "freeze_due_limit": 100000000,
        "delete_due_limit": 1000000000,
    }
    assert sorted(params) == sorted(plain_params)
    differing = [n for n in params if params[n].hash() != plain_params[n].hash()]
    assert differing == [21]
    # ConfigParam 20 and 21 are not critical parameters in this template.
    assert not {20, 21} & set(lib.hashmap_items(params[10], 32))
    assert lib.zero_state_gas_credits(boc, credit) == {20: 10000, 21: 32000}
    with pytest.raises(
        lib.TestnetError, match="ConfigParam 21 gas_credit is 32000, expected 20000"
    ):
        lib.zero_state_gas_credits(boc)
    with pytest.raises(
        lib.TestnetError, match="ConfigParam 21 gas_credit is 20000, expected 32000"
    ):
        lib.zero_state_gas_credits(plain_boc, credit)
