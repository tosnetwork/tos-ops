"""Genesis global version and ConfigParam 49 consensus suite policy.

The template's ConfigParam 8 line is rewritten from genesis.global_version and,
when the profile names genesis.pq_consensus_suites, the ConfigParam 49 line
(pq_consensus_policy_v1#a2 suites:uint8) is written after it. The post-genesis
check reads ConfigParam 49 back and refuses anything but the profile's policy.
"""

from __future__ import annotations

import copy
import hashlib
import os
import subprocess
from pathlib import Path

import pytest
import testnet_lib as lib
from testnet_support import DATA, one_key_list

TAG = lib.derive_auth_network_tag("tos-public-testnet", 2, 10)
EPOCH = 1800000000
SCHEDULE = {
    "initial_set_valid_for": 21600,
    "elected_for": 14400,
    "elections_start_before": 7200,
    "elections_end_before": 1800,
    "stake_held_for": 7200,
}
# The template's shape around every line patch_template replaces or checks.
TEMPLATE = "\n".join(
    [
        lib.TEMPLATE_FIRST_LINE,
        lib.TEMPLATE_AUTH_GUARD_LINE,
        lib.TEMPLATE_GLOBAL_ID_LINE,
        lib.TEMPLATE_EPOCH_LINE,
        lib.TEMPLATE_EPOCH_ABORT_LINE,
        "21600 constant orig_vset_valid_for",
        "65536 constant validators_elected_for",
        "16384 constant elections_start_before",
        "8192 constant elections_end_before",
        "32768 constant stakes_frozen_for",
        lib.TEMPLATE_SCHEDULE_GUARD_LINE,
        lib.TEMPLATE_ELECTION_PARAMS_LINE,
        lib.TEMPLATE_VERSION_LINE,
        "<b globalid@ 32 i, b> 19 config!",
        lib.TEMPLATE_GENESIS_DESCRIPTOR_LINE,
        lib.TEMPLATE_CRITICAL_PARAMS_LINE,
        lib.TEMPLATE_GAS_PRICES_LINE,
        lib.TEMPLATE_MC_GAS_PRICES_LINE,
    ]
)
POLICY_LINE = "<b x{a2} s, 1 8 u, b> 49 config!"
V17_LINE = f"17 {lib.TEMPLATE_VERSION_CAPABILITIES}"


def patch(text=TEMPLATE, **kw):
    return lib.patch_template(text, 2, EPOCH, SCHEDULE, TAG, **kw)


# ---------------------------------------------------------------- template


def test_v17_with_mask_1_writes_the_version_and_the_policy_line():
    lines = patch(global_version=17, pq_consensus_suites=1).split("\n")
    version = lines.index(V17_LINE)
    assert lines[version + 1] == POLICY_LINE
    assert lib.TEMPLATE_VERSION_LINE not in lines
    assert sum("config.version!" in line for line in lines) == 1
    assert sum("49 config!" in line for line in lines) == 1
    # 49 joins the critical list in force; the mandatory list is untouched.
    assert lib.TEMPLATE_CRITICAL_PARAMS_WITH_POLICY in lines
    assert lib.TEMPLATE_CRITICAL_PARAMS_LINE not in lines
    assert lib.TEMPLATE_CRITICAL_PARAMS_WITH_POLICY.count(" 49 ") == 1
    assert not any("mandatory_params!" in line and "49" in line for line in lines)


def test_v17_without_a_policy_writes_no_config_param_49():
    lines = patch(global_version=17).split("\n")
    assert V17_LINE in lines
    assert not any("49 config!" in line for line in lines)
    assert lib.TEMPLATE_CRITICAL_PARAMS_LINE in lines


def test_v16_is_unchanged():
    default = patch()
    assert patch(global_version=16) == default
    assert patch(global_version=16, pq_consensus_suites=None) == default
    # Only the AUTH tag line is added; the version line stays the template's.
    lines = default.split("\n")
    assert lib.TEMPLATE_VERSION_LINE in lines
    assert lib.TEMPLATE_CRITICAL_PARAMS_LINE in lines
    assert not any("49 config!" in line for line in lines)
    assert len(lines) == len(TEMPLATE.split("\n")) + 1


@pytest.mark.parametrize("suites", [0, -1, 8, 9, 0xFF, True, "1", 1.0])
def test_a_mask_that_is_not_a_positive_known_bit_value_is_refused(suites):
    with pytest.raises(lib.TestnetError, match="positive value of the known bits"):
        patch(global_version=17, pq_consensus_suites=suites)


@pytest.mark.parametrize("suites", [2, 4, 6])
def test_a_mask_that_does_not_admit_the_genesis_set_is_refused(suites):
    with pytest.raises(lib.TestnetError, match="does not admit ML-DSA-44"):
        patch(global_version=17, pq_consensus_suites=suites)


@pytest.mark.parametrize("suites", [1, 3, 5, 7])
def test_masks_that_admit_ml_dsa_44_are_accepted(suites):
    lines = patch(global_version=17, pq_consensus_suites=suites).split("\n")
    assert f"<b x{{a2}} s, {suites} 8 u, b> 49 config!" in lines


def test_a_policy_below_version_17_is_refused():
    with pytest.raises(lib.TestnetError, match="needs global version 17"):
        patch(global_version=16, pq_consensus_suites=1)


@pytest.mark.parametrize("version", [15, 18, 0, True, "17", None])
def test_an_unreviewed_global_version_is_refused(version):
    with pytest.raises(lib.TestnetError, match="genesis global version"):
        patch(global_version=version)


def test_a_template_with_another_version_writer_is_refused():
    for text in (
        TEMPLATE.replace(lib.TEMPLATE_VERSION_LINE, V17_LINE),
        TEMPLATE.replace(lib.TEMPLATE_VERSION_LINE, "// gone"),
        TEMPLATE + "\n" + lib.TEMPLATE_VERSION_LINE,
        TEMPLATE + "\n15 0 config.version!",
    ):
        for kw in ({}, {"global_version": 17, "pq_consensus_suites": 1}):
            with pytest.raises(lib.TestnetError, match="writes ConfigParam 8"):
                patch(text, **kw)


def test_a_template_that_already_writes_config_param_49_is_refused():
    with pytest.raises(lib.TestnetError, match="already writes ConfigParam 49"):
        patch(
            TEMPLATE + "\n<b x{a2} s, 3 8 u, b> 49 config!",
            global_version=17,
            pq_consensus_suites=1,
        )


def test_a_template_without_the_critical_list_exactly_once_is_refused():
    for text in (
        TEMPLATE.replace(lib.TEMPLATE_CRITICAL_PARAMS_LINE, "// gone"),
        TEMPLATE + "\n" + lib.TEMPLATE_CRITICAL_PARAMS_LINE,
    ):
        with pytest.raises(lib.TestnetError, match="exactly once"):
            patch(text, global_version=17, pq_consensus_suites=1)
        # Without a policy the critical list is not touched.
        patch(text, global_version=17)


@pytest.mark.parametrize(
    "line",
    [
        lib.TEMPLATE_CRITICAL_PARAMS_WITH_POLICY,
        "( -999 -1000 -1001 0 1 3 4 5 8 9 10 12 14 15 16 17 19 32 34 36 49 84 ) "
        "config.critical_params!",
        "( 49 ) config.critical_params!",
    ],
)
def test_a_template_that_already_lists_49_as_critical_is_refused(line):
    with pytest.raises(lib.TestnetError, match="already lists ConfigParam 49 as critical"):
        patch(TEMPLATE + "\n" + line, global_version=17, pq_consensus_suites=1)


def test_a_template_whose_loader_writes_another_algorithm_is_refused():
    other = lib.TEMPLATE_GENESIS_DESCRIPTOR_LINE.replace(" 1 16 u,", " 6 16 u,")
    for text in (
        TEMPLATE.replace(lib.TEMPLATE_GENESIS_DESCRIPTOR_LINE, other),
        TEMPLATE + "\n" + other,
    ):
        with pytest.raises(lib.TestnetError, match="ML-DSA-44 descriptors only"):
            patch(text, global_version=17, pq_consensus_suites=1)


# ---------------------------------------------------------------- profile


def test_the_repository_profile_is_the_epoch10_draft():
    profile = lib.load_profile()
    assert lib.profile_genesis_consensus(profile) == (17, 1)
    tag = lib.profile_auth_network_tag(profile)
    assert tag["campaign_epoch"] == 10
    assert tag["rule"] == "TOS-AUTH-NETWORK-TAG-v1;network=tos-public-testnet;global_id=2;epoch=10"
    assert tag["tag"] == hashlib.sha256(tag["rule"].encode("ascii")).digest() == TAG
    assert profile["genesis"]["auth_network_tag"]["value"] == (
        "39b4481b190549fc6f9f83f37ca3a8590e35b6af8a877dc0880754ae7640bee3"
    )
    assert profile["genesis"]["tos_revision"]["value"] == "36126bf18bffe93ff892749833298bb172984bf2"


@pytest.mark.parametrize(
    "change, message",
    [
        ({"global_version": 16}, "needs global version 17"),
        ({"pq_consensus_suites": 0}, "positive value"),
        ({"pq_consensus_suites": 2}, "does not admit ML-DSA-44"),
        ({"global_version": 18}, "genesis global version"),
    ],
)
def test_load_profile_refuses_an_inconsistent_consensus_policy(tmp_path, change, message):
    import json

    profile = json.loads(lib.PROFILE_PATH.read_text())
    profile["genesis"].update(change)
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(profile))
    with pytest.raises(lib.TestnetError, match=message):
        lib.load_profile(path)


def test_a_profile_without_the_field_names_no_policy():
    profile = copy.deepcopy(lib.load_profile())
    del profile["genesis"]["pq_consensus_suites"]
    assert lib.profile_genesis_consensus(profile) == (17, None)
    profile["genesis"]["global_version"] = 16
    assert lib.profile_genesis_consensus(profile) == (16, None)


# ---------------------------------------------------------------- read-back

# A real version-16 zero state without ConfigParam 49 (see test_testnet_lib).
ZERO_STATE = (DATA / "zerostate-v16-auth.boc").read_bytes()


def policy_cell(bits):
    return lib.cell_from_bits(bits)


def with_params(monkeypatch, **changes):
    real = lib.zero_state_config

    def patched(boc):
        root, global_id, params = real(boc)
        params = dict(params)
        for key, value in changes.items():
            number = int(key[1:])
            if value is None:
                params.pop(number, None)
            else:
                params[number] = value
        return root, global_id, params

    monkeypatch.setattr(lib, "zero_state_config", patched)


def test_pq_consensus_policy_decodes_exactly_a2_then_the_mask():
    assert lib.pq_consensus_policy(policy_cell("1010001000000001")) == 1
    assert lib.pq_consensus_policy(policy_cell("1010001000000111")) == 7


@pytest.mark.parametrize(
    "cell, message",
    [
        (policy_cell("1010001100000001"), "pq_consensus_policy_v1#a2"),  # tag a3
        (policy_cell("10100010000000010"), "pq_consensus_policy_v1#a2"),  # an extra bit
        (policy_cell("101000100000001"), "pq_consensus_policy_v1#a2"),  # a bit short
        (
            lib.cell_from_bits("1010001000000001", [lib.cell_from_bits("")]),
            "pq_consensus_policy_v1#a2",
        ),  # a reference
        (policy_cell("1010001000000000"), "no known suite"),
        (policy_cell("1010001000001001"), "no known suite"),
    ],
)
def test_pq_consensus_policy_refuses_anything_else(cell, message):
    with pytest.raises(lib.TestnetError, match=message):
        lib.pq_consensus_policy(cell)


def test_no_policy_in_the_profile_and_none_in_the_state_records_nothing():
    assert lib.zero_state_consensus_policy(ZERO_STATE, 16, None) == {}


def test_a_missing_config_param_49_is_refused():
    with pytest.raises(lib.TestnetError, match="has no ConfigParam 49"):
        lib.zero_state_consensus_policy(ZERO_STATE, 17, 1)


def test_a_matching_config_param_49_is_recorded(monkeypatch):
    cell = policy_cell("1010001000000001")
    with_params(monkeypatch, p49=cell, p10=one_key_list(49))
    found = lib.zero_state_consensus_policy(ZERO_STATE, 17, 1)
    assert found["config_param_49_hash_hex"] == cell.hash().hex()
    assert found["pq_consensus_suites"] == 1
    assert found["config_param_49_critical"] is True
    assert found["pq_consensus_suite_names"] == ["ML-DSA-44"]
    assert set(found["genesis_set_algorithms"]) == {"ML-DSA-44"}


def test_a_policy_that_is_not_critical_is_refused(monkeypatch):
    # The fixture's ConfigParam 10 does not list 49.
    with_params(monkeypatch, p49=policy_cell("1010001000000001"))
    with pytest.raises(lib.TestnetError, match="is not critical"):
        lib.zero_state_consensus_policy(ZERO_STATE, 17, 1)


def test_49_critical_without_a_policy_is_refused(monkeypatch):
    with_params(monkeypatch, p10=one_key_list(49))
    with pytest.raises(lib.TestnetError, match="critical .ConfigParam 10. without"):
        lib.zero_state_consensus_policy(ZERO_STATE, 16, None)


def test_a_mismatched_config_param_49_is_refused(monkeypatch):
    with_params(monkeypatch, p49=policy_cell("1010001000000011"))
    with pytest.raises(lib.TestnetError, match="admits 0x3, expected 0x1"):
        lib.zero_state_consensus_policy(ZERO_STATE, 17, 1)


def test_a_malformed_config_param_49_is_refused(monkeypatch):
    with_params(monkeypatch, p49=policy_cell("10100010000000010"))
    with pytest.raises(lib.TestnetError, match="pq_consensus_policy_v1#a2"):
        lib.zero_state_consensus_policy(ZERO_STATE, 17, 1)


def test_a_config_param_49_the_profile_does_not_name_is_refused(monkeypatch):
    with_params(monkeypatch, p49=policy_cell("1010001000000001"))
    with pytest.raises(lib.TestnetError, match="defines ConfigParam 49, which the profile"):
        lib.zero_state_consensus_policy(ZERO_STATE, 17, None)


@pytest.mark.parametrize("algorithm, suites", [(6, 1), (5, 1), (5, 3), (2, 7), (1, None)])
def test_a_genesis_validator_outside_the_policy_is_refused(monkeypatch, algorithm, suites):
    if suites is not None:
        with_params(
            monkeypatch,
            p49=policy_cell("10100010" + format(suites, "08b")),
            p10=one_key_list(49),
        )
    real = lib.zero_state_genesis_set

    def other_algorithm(boc):
        found = real(boc)
        found["validators"][0]["algorithm"] = algorithm
        return found

    monkeypatch.setattr(lib, "zero_state_genesis_set", other_algorithm)
    if algorithm == 1:
        # ML-DSA-44 is admitted without a policy.
        assert lib.zero_state_consensus_policy(ZERO_STATE, 16, None) == {}
        return
    with pytest.raises(lib.TestnetError, match=f"uses algorithm {algorithm}"):
        lib.zero_state_consensus_policy(ZERO_STATE, 17, suites)


def test_auth_policy_check_carries_the_consensus_policy(monkeypatch):
    rhash = (DATA / "zerostate-v16-auth.rhash").read_bytes()
    tag = bytes.fromhex("e36440a2e7704d9e26c79c5d9ba462507783b18404e876da9a232d38722e28fd")
    auth = lib.zero_state_auth_policy(ZERO_STATE, rhash, 2, 16, tag)
    assert "config_param_49_hash_hex" not in auth
    with pytest.raises(lib.TestnetError, match="needs global version 17"):
        lib.zero_state_auth_policy(ZERO_STATE, rhash, 2, 16, tag, 1)


# ---------------------------------------------------------------- create-state


def disposable_records(count):
    """`count` disposable genesis records (a public key is any 1312 bytes here)."""
    records = []
    for n in range(1, count + 1):
        public = hashlib.shake_256(b"epoch10-public-%d" % n).digest(lib.PQ_PUBLIC_KEY_BYTES)
        records.append(
            {
                "validator_id": hashlib.sha256(b"epoch10-account-%d" % n).hexdigest(),
                "adnl_id": hashlib.sha256(b"epoch10-adnl-%d" % n).hexdigest(),
                "public_key": public.hex(),
                "key_id": lib.pq_key_id(public).hex(),
            }
        )
    return records


def run_create_state(tmp_path, text):
    root = os.environ.get("TOS_ROOT")
    if not root:
        pytest.skip("TOS_ROOT not set")
    root = Path(root)
    binary = Path(os.environ.get("CREATE_STATE_PATH", root / "build/crypto/create-state"))
    if not binary.is_file():
        pytest.fail("build create-state before testing the generated genesis")
    (tmp_path / "testnet.fif").write_text(text)
    (tmp_path / "validator-pq.pub").write_bytes(lib.pack_manifest(disposable_records(1)))
    # Deterministic disposable test key, never a network identity.
    (tmp_path / "main-wallet.pk").write_bytes(bytes([0x53]) * 32)
    return subprocess.run(
        [
            str(binary),
            "-I",
            f"{root / 'crypto/fift/lib'}:{root / 'crypto/smartcont'}",
            "-I",
            str(binary.parent / "smartcont"),
            "-s",
            str(tmp_path / "testnet.fif"),
        ],
        cwd=tmp_path,
        env=dict(os.environ, SOURCE_DATE_EPOCH=str(EPOCH)),
        capture_output=True,
        text=True,
    )


def tos_template():
    root = os.environ.get("TOS_ROOT")
    if not root:
        pytest.skip("TOS_ROOT not set")
    text = (Path(root) / "crypto/smartcont/gen-zerostate.fif").read_text()
    if lib.TEMPLATE_VERSION_LINE not in text.split("\n"):
        pytest.fail("TOS_ROOT's template no longer writes the reviewed version-16 line")
    return text


def epoch10_template(text, suites=1):
    profile = lib.load_profile()
    return lib.patch_genesis_set(
        lib.patch_template(
            text,
            2,
            EPOCH,
            lib.validator_schedule(profile),
            TAG,
            global_version=17,
            pq_consensus_suites=suites,
        ),
        lib.genesis_limits(profile),
        lib.election_plan(profile)["bootstrap_wallet_tos"],
    )


@pytest.mark.parametrize("suites", [1, 3])
def test_create_state_writes_version_17_and_the_policy(tmp_path, suites):
    """The real create-state at TOS_ROOT accepts the patched template (its own
    configuration check includes the ConfigParam 49 rules) and the read-back
    finds version 17, the policy and the ML-DSA-44 genesis set."""
    run = run_create_state(tmp_path, epoch10_template(tos_template(), suites))
    assert run.returncode == 0, run.stdout[-2000:] + run.stderr[-2000:]
    boc = (tmp_path / "zerostate.boc").read_bytes()
    rhash = (tmp_path / "zerostate.rhash").read_bytes()
    auth = lib.zero_state_auth_policy(boc, rhash, 2, 17, TAG, suites)
    assert auth["global_version"] == 17
    assert auth["pq_consensus_suites"] == suites
    expected = lib.cell_from_bits("10100010" + format(suites, "08b"))
    assert auth["config_param_49_hash_hex"] == expected.hash().hex()
    assert auth["genesis_set_algorithms"] == ["ML-DSA-44"]
    params = lib.zero_state_config(boc)[2]
    assert lib.config_version(params[8])[0] == 17
    assert auth["config_param_49_critical"] is True
    critical = lib.hashmap_items(params[10], 32)
    assert 49 in critical and 48 in critical and 84 in critical
    assert 49 not in lib.hashmap_items(params[9], 32)
    # The read-back refuses any other expectation of the same state.
    with pytest.raises(lib.TestnetError, match="expected"):
        lib.zero_state_auth_policy(boc, rhash, 2, 17, TAG, 7 if suites != 7 else 1)
    with pytest.raises(lib.TestnetError, match="defines ConfigParam 49"):
        lib.zero_state_auth_policy(boc, rhash, 2, 17, TAG, None)
    with pytest.raises(lib.TestnetError, match="version 17, expected 16"):
        lib.zero_state_auth_policy(boc, rhash, 2, 16, TAG)


def test_create_state_refuses_a_policy_line_under_version_16(tmp_path):
    """The node's own rule, which patch_template refuses before create-state runs:
    a hand-made v16 template with the ConfigParam 49 line does not produce a state."""
    text = epoch10_template(tos_template()).replace(
        f"17 {lib.TEMPLATE_VERSION_CAPABILITIES}", lib.TEMPLATE_VERSION_LINE
    )
    run = run_create_state(tmp_path, text)
    assert run.returncode != 0
    assert not (tmp_path / "zerostate.boc").exists()
