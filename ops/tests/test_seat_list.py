"""The published seat list of the December 5, 2026 public testnet."""

import json
import re

import tos_apply as apply
from ops_support import SCRIPTS

TESTNET = SCRIPTS.parents[1] / "testnet"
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
        "format",
        "network",
        "note",
        "selected_utc",
        "revisions",
        "deadlines",
        "external_validators",
        "standby",
        "seats",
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


def document(name):
    return (SCRIPTS.parent if name == "OPERATOR.md" else TESTNET) / name


def test_operator_documents_link_the_seat_list():
    for name in ("APPLY.md", "OPERATOR.md", "ANNOUNCEMENT-20261205.md"):
        assert "network/seats-20261205.json" in document(name).read_text(), name


EPOCH10_SEAT_LIST = "network/seats-20261221.json"


def test_epoch10_documents_name_the_epoch10_seat_list():
    # The Epoch 10 list is published with the setup instructions, after
    # applications close; the documents of that round name its file.
    for name in ("OPERATOR.md", "ANNOUNCEMENT-20261221.md", "COORDINATION-PACKET-20261221.md"):
        assert EPOCH10_SEAT_LIST in document(name).read_text(), name


def test_epoch10_documents_do_not_send_operators_to_the_earlier_round():
    # A document written for Epoch 10 links the earlier round's files only as
    # that round's record, never as the list, packet or rules to follow.
    for name in ("ANNOUNCEMENT-20261221.md", "REWARD-ACCEPTANCE-20261221.md"):
        text = document(name).read_text()
        assert "seats-20261205.json" not in text, name
        assert "COORDINATION-PACKET-20261205.md" not in text, name
    operator = document("OPERATOR.md").read_text()
    for stale in ("COORDINATION-PACKET-20261205.md", "REWARD-ACCEPTANCE-20261205.md"):
        assert stale not in operator, stale


def test_the_dated_documents_of_each_round_exist():
    for stem in ("ANNOUNCEMENT", "COORDINATION-PACKET", "REWARD-ACCEPTANCE"):
        for date in ("20261205", "20261221"):
            assert (TESTNET / f"{stem}-{date}.md").is_file(), (stem, date)


def load_epoch10():
    return json.loads((TESTNET / EPOCH10_SEAT_LIST).read_text())


def test_epoch10_seat_list_has_the_expected_shape():
    data = load_epoch10()
    assert set(data) == {
        "format",
        "network",
        "note",
        "selected_utc",
        "external_validators",
        "standby",
        "seats",
    }
    assert data["format"] == "tos-testnet.seat-list.v1"
    assert data["network"] == "tos-public-testnet"
    seats = data["seats"]
    assert data["external_validators"] == len(seats) == 17
    assert data["standby"] == []
    assert [s["seat"] for s in seats] == list(range(1, len(seats) + 1))
    assert [s["node"] for s in seats] == sorted(s["node"] for s in seats)
    for s in seats:
        assert set(s) == {"seat", "node", "operator_label", "pool_owner"}, s
        assert re.fullmatch(r"ext-[0-9]{2}", s["node"]), s["node"]
        assert apply.LABEL.fullmatch(s["operator_label"]), s["operator_label"]
        assert ADDRESS.fullmatch(s["pool_owner"]), s["pool_owner"]
    for field in ("node", "operator_label", "pool_owner"):
        values = [s[field] for s in seats]
        assert len(values) == len(set(values)), f"duplicate {field}"


def test_epoch10_returning_operators_keep_their_node_names():
    # A label of the earlier round sits on the same node name; a new label is
    # numbered after that round's last name. Only the name carries over: every
    # pool owner address is new.
    earlier = {s["operator_label"]: s for s in load()["seats"]}
    last = max(int(s["node"][4:]) for s in earlier.values())
    for s in load_epoch10()["seats"]:
        if s["operator_label"] in earlier:
            assert s["node"] == earlier[s["operator_label"]]["node"], s
        else:
            assert int(s["node"][4:]) > last, s
    owners = {s["pool_owner"] for s in load_epoch10()["seats"]}
    assert not owners & {s["pool_owner"] for s in earlier.values()}
