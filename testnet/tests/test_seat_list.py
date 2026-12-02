"""The published seat list of the December 5, 2026 public testnet."""

import json
import re

import testnet_apply as apply
from testnet_support import SCRIPTS

TESTNET = SCRIPTS.parent
SEAT_LIST = TESTNET / "network" / "seats-20261205.json"
ADDRESS = re.compile(r"-1:[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")


def load():
    return json.loads(SEAT_LIST.read_text())


def test_seat_list_has_the_expected_shape():
    data = load()
    assert data["format"] == "tos-testnet.seat-list.v1"
    assert data["network"] == "tos-public-testnet"
    for name in ("tos", "tos-ops"):
        assert COMMIT.fullmatch(data["revisions"][name]), name
    seats = data["seats"]
    assert set(data) == {
        "format", "network", "note", "selected_utc", "revisions",
        "deadlines", "external_validators", "standby", "seats",
    }
    assert len(seats) == 20, "20 external seats (owner decision 2026-12-02)"
    assert data["external_validators"] == len(seats)
    assert data["standby"] == []


def test_seats_are_numbered_in_order_with_matching_node_names():
    seats = load()["seats"]
    assert [s["seat"] for s in seats] == list(range(1, len(seats) + 1))
    for s in seats:
        assert s["node"] == f"ext-{s['seat']:02d}"


def test_each_seat_has_a_distinct_label_and_pool_owner():
    seats = load()["seats"]
    for s in seats:
        assert set(s) == {"seat", "node", "operator_label", "pool_owner"}, s
        assert apply.LABEL.fullmatch(s["operator_label"]), s["operator_label"]
        assert ADDRESS.fullmatch(s["pool_owner"]), s["pool_owner"]
    for field in ("node", "operator_label", "pool_owner"):
        values = [s[field] for s in seats]
        assert len(values) == len(set(values)), f"duplicate {field}"


def test_operator_documents_link_the_seat_list():
    for name in ("APPLY.md", "OPERATOR.md", "ANNOUNCEMENT-20261205.md"):
        assert "network/seats-20261205.json" in (TESTNET / name).read_text(), name
