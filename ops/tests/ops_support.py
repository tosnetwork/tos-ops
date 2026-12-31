"""Public-testnet test paths and cell builders; never import another suite's conftest."""

import json
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
DATA = Path(__file__).resolve().parent / "data"


def profile_fixture():
    """Read fixture data only; production validation belongs in test bodies.

    Running it during collection turns a behavioural mutant into a collection
    error before any assertion can exercise the changed rule.
    """
    return json.loads((SCRIPTS.parent / "network" / "profile.json").read_text())


CEREMONY_VALUES = (
    ("elections", "external_validators"),
    ("elections", "standby_validators"),
    ("elections", "bootstrap_wallet_tos"),
    ("genesis", "total_supply_tos"),
    ("genesis", "source_date_epoch"),
)


def unplanned_profile():
    """The loaded repository profile as it stood before a ceremony set its values.

    The repository profile records the values the last ceremony chose; the rules
    that refuse a profile whose ceremony has not run are exercised on this copy.
    """
    import copy

    import testnet_lib as lib

    profile = copy.deepcopy(lib.load_profile())
    for section, key in CEREMONY_VALUES:
        profile[section][key] = None
    return profile


def serialize_boc(root) -> bytes:
    import testnet_lib as lib

    return lib.serialize_boc(root)


def one_key_list(key: int):
    """A Hashmap 32 True holding only `key` (hml_long label), like a ConfigParam 9 without 48."""
    import testnet_lib as lib

    bits = "10" + format(32, "06b") + format(key, "032b")
    data = int(bits, 2).to_bytes(5, "big")
    return lib.Cell(data, len(bits), [])
