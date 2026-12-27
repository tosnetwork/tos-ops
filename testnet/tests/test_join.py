"""External validators registered on a network that already runs: `join`, then onboard."""

import json

import pytest
import testnet_bundle as tb
import testnet_lib as lib
from test_elections import boarding, elections, pinned_tos  # noqa: F401 (fixtures)
from test_onefile_submission import coordinator as cli
from test_onefile_submission import record_for
from test_operator_onboarding import (  # noqa: F401 (external is a fixture)
    coordinator,
    coordinator_until_hand_off,
    external,
    operator,
)
from test_staged_funding import ELECTION_1, set_elector

TEAM = "aa" * 32


def seat(name, digit, ip):
    return record_for(name, name, "-1:" + digit * 64, ip)


@pytest.fixture
def network(tmp_path):
    """A ceremony after genesis with the team's validator alone, and three intake seats."""
    ceremony = tmp_path / "ceremony"
    ceremony.mkdir(mode=0o700)
    team = record_for("team", "team", f"-1:{TEAM}", "1.1.1.1")
    for name, value in (
        ("genesis.json", {}),
        ("genesis-records.json", [team]),
        ("genesis-set.json", [team]),
        ("standby-set.json", []),
    ):
        (ceremony / name).write_text(json.dumps(value))
    records = {f"ext-0{n}": seat(f"ext-0{n}", str(n), f"1.2.3.{n}") for n in (1, 2, 3)}
    pools = {n: {"pool": f"-1:{r['validator_id']}"} for n, r in records.items()}
    (ceremony / "pools.json").write_text(json.dumps({"team": {"pool": f"-1:{TEAM}"}, **pools}))
    return ceremony, records


def join(ceremony, records, *extra, kind="seat"):
    out = ceremony.parent / "intake"
    out.mkdir(exist_ok=True)
    accepted = []
    for name, record in records.items():
        (out / f"{name}.json").write_text(json.dumps(record))
        accepted.append({"node": name, "kind": kind, "record": f"{name}.json"})
    standby = len(accepted) if kind == "standby" else 0
    (out / "intake.json").write_text(
        json.dumps(
            {
                "format": tb.INTAKE_FORMAT,
                "kind": tb.KIND_PREPARATION,
                "external_validators": len(accepted) - standby,
                "standby_validators": standby,
                "accepted": accepted,
            }
        )
    )
    return cli.main(
        ["join", "--ceremony", str(ceremony), "--intake", str(out / "intake.json"), *extra]
    )


def joined(ceremony):
    path = ceremony / lib.JOINED_RECORDS_FILE
    return json.loads(path.read_text()) if path.exists() else None


def test_a_group_joins_and_the_genesis_records_stay(network, capsys):
    ceremony, records = network
    before = (ceremony / "genesis-records.json").read_bytes()
    assert join(ceremony, records) == 0
    assert joined(ceremony) == list(records.values())
    assert (ceremony / "genesis-records.json").read_bytes() == before
    for record in records.values():
        pool = f"-1:{record['validator_id']}"
        assert elections.genesis_staking_account(ceremony, pool) == "external"
    # A rerun, and a later intake that still lists earlier seats, add nothing twice.
    assert join(ceremony, records) == 0
    assert joined(ceremony) == list(records.values())
    assert "0 new, 3 joined" in capsys.readouterr().out


def test_a_later_seat_is_added_to_the_earlier_ones(network):
    ceremony, records = network
    first = dict(list(records.items())[:2])
    assert join(ceremony, first) == 0 and join(ceremony, records) == 0
    assert joined(ceremony) == list(records.values())


def refused(network, records, capsys, message, *extra, **kw):
    ceremony, _ = network
    before = joined(ceremony)
    assert join(ceremony, records, *extra, **kw) == 1
    assert message in capsys.readouterr().err
    assert joined(ceremony) == before


def test_join_is_refused_before_genesis(network, capsys):
    (network[0] / "genesis.json").unlink()
    refused(network, network[1], capsys, "before genesis")


def test_join_takes_no_standby_and_no_empty_intake(network, capsys):
    refused(network, network[1], capsys, "standby pool", kind="standby")
    refused(network, {}, capsys, "accepts no validator")


@pytest.mark.parametrize("field", ["operator", "adnl_id", "address"])
def test_join_shares_no_identity_with_a_genesis_validator(network, capsys, field):
    ceremony, records = network
    team = json.loads((ceremony / "genesis-records.json").read_text())[0]
    changed = {"ext-01": dict(records["ext-01"], **{field: team[field]})}
    refused(network, changed, capsys, f"share the same {field}")


def test_a_joined_seat_does_not_change_its_record(network, capsys):
    ceremony, records = network
    assert join(ceremony, records) == 0
    changed = {"ext-01": dict(records["ext-01"], address="1.2.3.9:30001")}
    refused(network, changed, capsys, "share the same")


def test_join_needs_the_pool_the_ceremony_recorded(network, capsys):
    ceremony, records = network
    swapped = {"ext-01": records["ext-02"]}
    refused(network, swapped, capsys, "intake --register")
    (ceremony / "pools.json").write_text("{}")
    refused(network, records, capsys, "no pool")


def test_join_reuses_no_identity_of_an_earlier_network(network, capsys, tmp_path):
    old = tmp_path / "old.json"
    old.write_text(json.dumps([network[1]["ext-02"]]))
    refused(network, network[1], capsys, "reuses", "--previous", str(old))


def test_join_keeps_the_profiles_limit(network, capsys, monkeypatch):
    profile = lib.load_profile()
    profile["elections"]["max_external_validators"] = 2
    monkeypatch.setattr(cli.lib, "load_profile", lambda *a: profile)
    refused(network, network[1], capsys, "exceed elections.max_external_validators 2")
    assert join(network[0], dict([*network[1].items()][:2])) == 0


# ---------------------------------------------------------------- the principal waits


def make_joined(b, *peers):
    """node-1 joined after genesis, beside the team's pool and `peers` (deployed or not)."""
    own = b["pool"].split(":")[1]
    ceremony = b["ceremony"]
    (ceremony / "genesis-records.json").write_text(json.dumps([{"validator_id": TEAM}]))
    (ceremony / "genesis-set.json").write_text(json.dumps([{"validator_id": TEAM}]))
    ids = [own, *(p for p, _ in peers)]
    (ceremony / lib.JOINED_RECORDS_FILE).write_text(json.dumps([{"validator_id": i} for i in ids]))
    for account, active in ((TEAM, True), *peers):
        if active:
            b["chain"].account(f"-1:{account}").update(state="active")


def principal(b):
    return b["ops"].journal.record("principal-node-1")


def test_the_principal_waits_for_a_group_that_survives_one_offline(external):  # noqa: F811
    b = external
    peer = "bb" * 32
    make_joined(b, (peer, False))
    set_elector(b)
    with pytest.raises(elections.WaitingForSeats, match="2 of the registered seats' pools"):
        coordinator(b)
    # Everything before the principal is done, and a rerun repeats none of it.
    assert b["chain"].account(b["pool"])["state"] == "active" and principal(b) is None
    sent = len(b["chain"].sent)
    with pytest.raises(elections.WaitingForSeats):
        coordinator(b)
    assert len(b["chain"].sent) == sent
    b["chain"].account(f"-1:{peer}").update(state="active")
    coordinator_until_hand_off(b)
    assert principal(b)["state"] == "settled"
    operator(b)
    assert coordinator(b)["operator_state"] == "active"


def test_a_vacated_seat_does_not_count_toward_the_group(external):  # noqa: F811
    b = external
    peer = "bb" * 32
    make_joined(b, (peer, True))
    set_elector(b)
    (b["ceremony"] / elections.VACANCIES_FILE).write_text(
        json.dumps({"validator_id": peer, "state": "complete"}) + "\n"
    )
    with pytest.raises(elections.WaitingForSeats, match="2 of the registered"):
        coordinator(b)


def test_the_principal_waits_while_an_election_is_open(external):  # noqa: F811
    b = external
    make_joined(b, ("bb" * 32, True))
    election = {"election_id": ELECTION_1, "participants": {}}
    set_elector(b, elect=election)
    with pytest.raises(elections.WaitingForSeats, match="is open until"):
        coordinator(b)
    assert principal(b) is None
    set_elector(b, elect=dict(election, finished=True))
    coordinator_until_hand_off(b)
    assert principal(b)["state"] == "settled"


def test_an_election_that_opens_before_signing_still_holds_the_principal(
    external,  # noqa: F811
    monkeypatch,
):
    b = external
    make_joined(b, ("bb" * 32, True))
    set_elector(b)
    real = elections.owner_transfer

    def opens(*args, **kwargs):
        if args[4] == "principal-node-1":
            set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
        return real(*args, **kwargs)

    monkeypatch.setattr(elections, "owner_transfer", opens)
    with pytest.raises(elections.WaitingForSeats):
        coordinator(b)
    assert principal(b)["state"] == "planned"


def test_a_seat_registered_at_genesis_does_not_wait(external):  # noqa: F811
    b = external
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    coordinator_until_hand_off(b)
    assert principal(b)["state"] == "settled"


def test_the_waiting_principal_exits_3(external, monkeypatch, capsys):  # noqa: F811
    b = external
    make_joined(b)
    set_elector(b)
    monkeypatch.setattr(elections, "operations_for", lambda args, global_id: b["ops"])
    argv = ["onboard", "--name", "node-1", "--no-host", "--ceremony", str(b["ceremony"])]
    argv += ["--tos-root", str(b["tos"]), "--fift", "fift", "--rpc", "http://a"]
    assert elections.main(argv) == elections.WAITING_EXIT
    assert "the principal waits" in capsys.readouterr().err
