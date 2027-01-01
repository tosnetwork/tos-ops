"""External validators registered on a network that already runs: `join`, then onboard."""

import argparse
import json

import chainbuild
import pytest
import tos_bundle as tb
import tos_lib as lib
from test_elections import NANO, boarding, elections, pinned_tos  # noqa: F401 (fixtures)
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
PEER = "bb" * 32
PROFILE = lib.load_profile()
GLOBAL_ID = lib.confirmed_global_id(PROFILE)
REVISION = (PROFILE["genesis"].get("tos_revision") or {}).get("value") or "ab" * 20
UNIT = PROFILE["elections"]["stake_tos"] * NANO
BOOTSTRAP = elections.ops.BOOTSTRAP_WALLET


def seat(name, digit, ip):
    return record_for(name, name, "-1:" + digit * 64, ip)


@pytest.fixture
def network(tmp_path):
    """A ceremony after genesis with the team's validator alone, and three intake seats."""
    ceremony = tmp_path / "ceremony"
    ceremony.mkdir(mode=0o700)
    team = record_for("team", "team", f"-1:{TEAM}", "1.1.1.1")
    for name, value in (
        ("genesis.json", {"global_id": GLOBAL_ID, "tos_revision": REVISION}),
        ("genesis-records.json", [team]),
        ("genesis-set.json", [team]),
        ("standby-set.json", []),
    ):
        (ceremony / name).write_text(json.dumps(value))
    records = {f"ext-0{n}": seat(f"ext-0{n}", str(n), f"1.2.3.{n}") for n in (1, 2, 3)}
    pools = {n: {"pool": f"-1:{r['validator_id']}"} for n, r in records.items()}
    (ceremony / "pools.json").write_text(json.dumps({"team": {"pool": f"-1:{TEAM}"}, **pools}))
    return ceremony, records


def join(ceremony, records, *extra, kind="seat", revision=REVISION):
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
                "tos_revision": revision,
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


def test_join_checks_the_network_and_its_build(network, capsys):
    refused(network, network[1], capsys, "checked builds of", revision="cd" * 20)
    genesis = {"global_id": GLOBAL_ID + 7, "tos_revision": REVISION}
    (network[0] / "genesis.json").write_text(json.dumps(genesis))
    refused(network, network[1], capsys, "profile of another network")


def test_join_takes_the_commit_of_an_upgraded_network(network, capsys):
    ceremony, records = network
    refused(network, records, capsys, "not of", "--tos-commit", "cd" * 20)
    assert join(ceremony, records, "--tos-commit", "cd" * 20, revision="cd" * 20) == 0


def test_a_seat_that_joins_the_main_network_has_an_offline_owner(network, capsys, monkeypatch):
    ceremony, records = network
    main = lib.MAINNET_GLOBAL_ID
    monkeypatch.setattr(cli.lib, "confirmed_global_id", lambda profile: main)
    (ceremony / "genesis.json").write_text(
        json.dumps({"global_id": main, "tos_revision": REVISION})
    )
    refused(network, records, capsys, "ext-01's pool owner key is held by the coordinator")
    pools = json.loads((ceremony / "pools.json").read_text())
    for name in records:
        pools[name]["owner_kind"] = elections.ops.OWNER_KIND_OFFLINE
    (ceremony / "pools.json").write_text(json.dumps(pools))
    assert join(ceremony, records) == 0
    # A seat that is registered already is not asked again.
    pools["ext-01"].pop("owner_kind")
    (ceremony / "pools.json").write_text(json.dumps(pools))
    assert join(ceremony, records) == 0


def test_a_waiting_standby_goes_first(network, capsys, monkeypatch):
    ceremony, records = network
    standby = seat("sb-01", "9", "1.2.3.90")
    team = json.loads((ceremony / "genesis-records.json").read_text())
    (ceremony / "genesis-records.json").write_text(json.dumps([*team, standby]))
    (ceremony / "standby-set.json").write_text(json.dumps([standby]))
    refused(network, records, capsys, "a standby pool is waiting")
    # Skipped, it takes no seat of the limit either.
    skip = json.dumps({"validator_id": standby["validator_id"]}) + "\n"
    (ceremony / elections.STANDBY_SKIPS_FILE).write_text(skip)
    profile = lib.load_profile()
    profile["elections"]["max_external_validators"] = 3
    monkeypatch.setattr(cli.lib, "load_profile", lambda *a: profile)
    assert join(ceremony, records) == 0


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
    chain = b["chain"]
    for account, active in ((TEAM, True), *peers):
        if active:
            chain.account(f"-1:{account}").update(state="active")
    # The next election is hours away.
    set_ends(b, chain.now + 100_000)


def set_ends(b, until):
    b["chain"].config[15] = lib.cell_from_bits(
        "".join(format(n, "032b") for n in (65536, 32768, 8192, 32768))
    )
    b["chain"].config[34] = chainbuild.validator_set([TEAM], until - 65536, until)


def principal(b):
    return b["ops"].journal.record("principal-node-1")


def test_the_principal_waits_for_a_group_that_survives_one_offline(external):  # noqa: F811
    b = external
    peer = PEER
    make_joined(b, (peer, False))
    set_elector(b)
    with pytest.raises(elections.WaitingForSeats, match="2 seats can stand"):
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


@pytest.mark.parametrize("state", ["intent", "complete"])
def test_a_vacated_seat_does_not_count_toward_the_group(external, state):  # noqa: F811
    b = external
    peer = PEER
    make_joined(b, (peer, True))
    set_elector(b)
    (b["ceremony"] / elections.VACANCIES_FILE).write_text(
        json.dumps({"validator_id": peer, "state": state}) + "\n"
    )
    with pytest.raises(elections.WaitingForSeats, match="2 seats can stand"):
        coordinator(b)


def test_the_principal_waits_while_an_election_is_open(external):  # noqa: F811
    b = external
    make_joined(b, (PEER, True))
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
    make_joined(b, (PEER, True))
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


def test_the_principal_waits_when_the_next_election_is_near(external):  # noqa: F811
    b = external
    make_joined(b, (PEER, True))
    set_elector(b)
    set_ends(b, b["chain"].now + 32768 + 899)
    with pytest.raises(elections.WaitingForSeats, match="may open in"):
        coordinator(b)
    # Before anything is planned: the owner's wallet stays free.
    assert principal(b) is None
    set_ends(b, b["chain"].now + 32768 + 5_000)
    coordinator_until_hand_off(b)


def test_the_gap_is_counted_from_the_newest_election(external):  # noqa: F811
    """After an election the set in office is no longer the last one: the next
    election opens before the newest set ends."""
    b = external
    make_joined(b, (PEER, True))
    now = b["chain"].now
    election = {"election_id": now + 4_000, "participants": {}, "finished": True}
    set_elector(b, elect=election)
    set_ends(b, now + 4_000)

    def upcoming():
        return elections.next_election(b["ops"], elections.elector_state(b["ops"]))

    ends = now + 4_000 + 65536
    assert upcoming() == {"opens": ends - 32768, "closes": ends - 8192, "gap": 40960}
    set_elector(b)
    assert upcoming()["opens"] == now + 4_000 - 32768


def test_resubmit_keeps_the_rule(external, monkeypatch):  # noqa: F811
    b = external
    make_joined(b, (PEER, True))
    set_elector(b)
    coordinator_until_hand_off(b)
    ran = []

    def resubmit(op_id, prerequisites=None, expect=None):
        ran.append(prerequisites)
        return {}

    monkeypatch.setattr(b["ops"], "resubmit", resubmit)
    args = argparse.Namespace(
        **dict(vars(b["args"]), command="resubmit", id="principal-node-1", block_boc=None)
    )
    elections.manual(args, b["ops"])
    set_elector(b, elect={"election_id": ELECTION_1, "participants": {}})
    with pytest.raises(elections.WaitingForSeats, match="is open until"):
        ran[0]()
    # A plain transfer to the pool, signed before it was registered.
    record = dict(b["ops"].journal.record("fund-owner-node-1"), destination=b["pool"])
    monkeypatch.setattr(b["ops"].journal, "record", lambda op_id: record)
    elections.manual(args, b["ops"])
    with pytest.raises(lib.OpsError, match="joined after genesis"):
        ran[1]()


def second(b):
    args = argparse.Namespace(**dict(vars(b["args"]), name="node-1"))
    return elections.second_unit(args, b["ops"], 2, PROFILE)


def test_the_second_unit_is_added_to_the_first(external):  # noqa: F811
    b = external
    own = b["pool"].split(":")[1]
    make_joined(b, (PEER, True))
    set_elector(b, past_members={TEAM: (UNIT, False)})
    coordinator_until_hand_off(b)
    sent = len(b["chain"].sent)
    # Withdrawn: the settled principal is gone, no second unit follows it.
    b["chain"].account(b["pool"])["balance"] = 2 * NANO
    with pytest.raises(elections.WaitingForSeats, match="holds its first unit"):
        second(b)
    assert len(b["chain"].sent) == sent
    set_elector(b, past_members={TEAM: (UNIT, False), own: (UNIT, False)})
    second(b)
    assert b["ops"].journal.record("principal2-node-1")["state"] == "settled"


def test_a_second_unit_makes_no_set_of_two(external):  # noqa: F811
    b = external
    own = b["pool"].split(":")[1]
    make_joined(b, (PEER, True))
    set_elector(b)
    coordinator_until_hand_off(b)
    past = {TEAM: (UNIT, False), own: (UNIT, False)}
    b["chain"].account(b["pool"])["balance"] = 2 * NANO
    election = {"election_id": ELECTION_1 + 65536, "participants": {TEAM: UNIT}}
    set_elector(b, elect=election, past_members=past)
    with pytest.raises(elections.WaitingForSeats, match="could elect 2 validators"):
        second(b)
    election["participants"][PEER] = UNIT
    set_elector(b, elect=election, past_members=past)
    second(b)


def test_a_second_unit_leaves_time_for_the_others(external, monkeypatch):  # noqa: F811
    b = external
    make_joined(b, (PEER, True))
    set_elector(b, past_members={TEAM: (UNIT, False)})
    coordinator_until_hand_off(b)
    opens = ELECTION_1 + 65536 - 32768
    with monkeypatch.context() as late:
        late.setattr(b["ops"], "clock", lambda: opens - 899)
        with pytest.raises(elections.WaitingForSeats, match="may open in"):
            second(b)
    assert b["ops"].journal.record("fund-second-node-1") is None
    second(b)


def test_a_second_unit_started_in_time_is_not_stopped_half_way(external, monkeypatch):  # noqa: F811
    """14 minutes left when the owner is funded: enough to sign, too late to start."""
    b = external
    make_joined(b, (PEER, True))
    set_elector(b, past_members={TEAM: (UNIT, False)})
    coordinator_until_hand_off(b)
    real = elections.next_election

    def fourteen_minutes(operations, state):
        started = b["ops"].journal.record("fund-second-node-1") is not None
        left = 840 if started else 960
        return dict(real(operations, state), opens=int(operations.clock()) + left)

    monkeypatch.setattr(elections, "next_election", fourteen_minutes)
    second(b)
    assert b["ops"].journal.record("principal2-node-1")["state"] == "settled"


def test_a_stake_recovered_meanwhile_strands_no_second_unit(external):  # noqa: F811
    """The credit becomes the pool's balance between the two checks: still its first unit."""
    b = external
    own = b["pool"].split(":")[1]
    make_joined(b, (PEER, True))
    set_elector(b, past_members={TEAM: (UNIT, False)})
    coordinator_until_hand_off(b)
    pool = b["chain"].account(b["pool"])
    pool["balance"] = 2 * NANO
    set_elector(b, past_members={TEAM: (UNIT, False)}, credits={own: UNIT})
    assert elections.holds_a_principal(b["ops"], b["pool"], UNIT)
    set_elector(b, past_members={TEAM: (UNIT, False)})
    pool["balance"] = UNIT + 2 * NANO
    second(b)


def test_fund_and_ssh_do_not_go_around_the_rule(external):  # noqa: F811
    b = external
    make_joined(b, (PEER, True))
    args = argparse.Namespace(
        **dict(vars(b["args"]), to=b["pool"], amount="10008", label="x", dry_run=True)
    )
    with pytest.raises(lib.OpsError, match="joined after genesis"):
        elections.fund(args, b["ops"], 2)
    with pytest.raises(lib.OpsError, match="onboard it with --no-host"):
        elections.onboard(b["args"], b["ops"], 2, PROFILE)
    assert b["chain"].sent == []


def test_only_seats_with_a_unit_for_the_next_election_count(external):  # noqa: F811
    b = external
    own = b["pool"].split(":")[1]
    make_joined(b, (PEER, True))
    set_elector(b)
    coordinator_until_hand_off(b)
    later = 2_000_000_000

    def count(closes=later):
        return elections.seats_that_can_stand(b["args"], b["ops"], UNIT, closes)

    pool = b["chain"].account(b["pool"])
    assert count() == 3
    pool["balance"] = 2 * NANO  # taken back
    assert count() == 2
    pool["balance"] = UNIT  # taken back in part
    assert count() == 2
    pool["balance"] = 2 * NANO
    set_elector(b, past_members={own: (UNIT, False)})
    released = elections._elector_holdings(b["ops"], b["pool"])["frozen"][0]["unfreeze_at"]
    assert count(released) == 3
    assert count(released - 1) == 2  # its only unit is frozen past that election
    set_elector(b, credits={own: UNIT})
    assert count(0) == 3


def test_a_waiting_seat_is_not_a_vacancy(external):  # noqa: F811
    b = external
    own = b["pool"].split(":")[1]
    make_joined(b, (PEER, True))
    election = {"election_id": ELECTION_1, "participants": {TEAM: UNIT}}
    set_elector(b, elect=election)
    seen = elections.participants(b["args"], b["ops"])
    assert seen["seats_without_stake"] == []
    assert sorted(seen["seats_waiting_for_principal"]) == sorted(["node-1", f"-1:{PEER}"])
    # With the principal in its pool, a missing stake is a vacancy again.
    b["chain"].account(f"-1:{own}")["balance"] = UNIT + 2 * NANO
    assert elections.participants(b["args"], b["ops"])["seats_without_stake"] == ["node-1"]


def give_back(b, **kw):
    own = dict(name="node-1", group=None, dry_run=False)
    args = argparse.Namespace(**dict(vars(b["args"]), **dict(own, **kw)))
    return elections.return_principal(args, b["ops"], 2)


def settled_copy(b, op_id, **changes):
    """Another settled record like the seat's first principal."""
    journal = b["ops"].journal
    done = {k: v for k, v in journal.record("principal-node-1").items() if k not in ("id", "utc")}
    journal.append(op_id, dict(done, **changes))


def settled_step(b, step, name="node-1"):
    """NAME's onboarding step, settled as its own command journals it: who pays
    whom how much is the seat's (onboarding_step_plans), the rest as in the first
    principal of node-1."""
    plan = elections.onboarding_step_plans(b["ceremony"], PROFILE, name, step)[-1]
    journal, chain = b["ops"].journal, b["chain"]
    if plan["wallet"] not in (journal.record("principal-node-1")["wallet"], BOOTSTRAP):
        # Another owner's message: the gate of that wallet reads its history up to
        # the transaction the record names.
        lt = chain.record_tx(plan["wallet"], {}, [])
        sent = chain.account(plan["wallet"])["txs"][-1]["transaction_id"]["hash"]
        sent = elections.ops.b64hash(sent).hex()
        plan["evidence"] = dict(
            journal.record("principal-node-1")["evidence"],
            wallet_tx=sent,
            wallet_tx_lt=str(lt),
            explains=[sent],
        )
    settled_copy(b, f"{step}-{name}", **plan)


PEER_OPERATOR = "-1:" + "dd" * 32


@pytest.fixture
def taken_back(external, monkeypatch):  # noqa: F811
    """A joined seat with its principal withdrawn: the owner holds it, the pool its reserve."""
    b = external
    make_joined(b, (PEER, True))
    set_elector(b)
    coordinator_until_hand_off(b)
    pools = elections.read_pools(b["ceremony"])
    owner = pools["node-1"]["owner"]
    pools["ext-02"] = {"pool": f"-1:{PEER}"}
    (b["ceremony"] / "pools.json").write_text(json.dumps(pools))
    b["chain"].account(b["pool"])["balance"] = NANO
    b["chain"].account(owner)["balance"] = 10_015 * NANO
    # The peer's pool has no getters; the wallet that stakes for it can pay.
    real = elections.role_holder
    monkeypatch.setattr(
        elections,
        "role_holder",
        lambda o, pool: PEER_OPERATOR if pool == f"-1:{PEER}" else real(o, pool),
    )
    b["chain"].account(PEER_OPERATOR).update(state="active", balance=100 * NANO)
    b["chain"].account(real(b["ops"], b["pool"])).update(state="active", balance=100 * NANO)
    # What the peer's own return verifies on its pool needs those getters, too.
    verified = elections.pool_to_refill

    def pool_to_refill(args, operations, name):
        if name != "ext-02":
            return verified(args, operations, name)
        return f"-1:{PEER}", elections.read_pools(b["ceremony"])[name]["owner"]

    monkeypatch.setattr(elections, "pool_to_refill", pool_to_refill)
    # The fake chain's head does not move.
    monkeypatch.setattr(b["ops"], "wait_blocks", lambda count: b["chain"].tick(count))
    return dict(b, owner=owner)


def test_a_withdrawn_principal_goes_back_once(taken_back):
    b = taken_back
    sent = len(b["chain"].sent)
    named = {"group": ["ext-02"]}
    assert give_back(b, dry_run=True, **named) == {"dry_run": True}
    assert len(b["chain"].sent) == sent
    result = give_back(b, **named)
    assert result["nanotos"] == UNIT + NANO and result["pool_nanotos"] >= UNIT + NANO
    assert b["ops"].journal.record("return-node-1-1")["state"] == "settled"
    # Run again it finds nothing missing, whatever the owner holds and wherever the stake is.
    b["chain"].account(b["owner"])["balance"] = 30_000 * NANO
    own = b["pool"].split(":")[1]
    assert give_back(b, **named)["nanotos"] == 0
    b["chain"].account(b["pool"])["balance"] = 60 * NANO
    set_elector(b, credits={own: UNIT + 50 * NANO})
    assert give_back(b, **named)["nanotos"] == 0
    set_elector(b, past_members={own: (UNIT, False)})
    assert give_back(b, **named)["nanotos"] == 0
    # An election that is decided and still shown as open is not counted twice.
    settled_step(b, "principal2")
    election = {"election_id": ELECTION_1, "participants": {own: UNIT}, "finished": True}
    set_elector(b, elect=election, past_members={own: (UNIT, False)})
    assert give_back(b, dry_run=True, **named) == {"dry_run": True}
    assert len(b["chain"].sent) == sent + 1
    # Withdrawn once more, it is another return.
    set_elector(b)
    b["chain"].account(b["pool"])["balance"] = NANO
    assert give_back(b, **named)["id"] == "return-node-1-2"
    assert give_back(b, **named)["nanotos"] == 0


def test_both_units_go_back_together(taken_back):
    b = taken_back
    settled_step(b, "principal2")
    b["chain"].account(b["owner"])["balance"] = 20_020 * NANO
    assert give_back(b, group=["ext-02"])["nanotos"] == 2 * UNIT + NANO


def test_a_returned_principal_waits_for_its_group(taken_back):
    """The other seat was taken back as well: it counts only when named, and only
    while its owner can complete its stake."""
    b = taken_back
    peer_owner = "-1:" + "cc" * 32
    pools = elections.read_pools(b["ceremony"])
    pools["ext-02"].update(owner=peer_owner, operator=PEER_OPERATOR)
    (b["ceremony"] / "pools.json").write_text(json.dumps(pools))
    journal = b["ops"].journal
    sent = len(b["chain"].sent)

    def waits(**kw):
        with pytest.raises(elections.WaitingForSeats, match="2 seats can stand"):
            give_back(b, **kw)
        assert journal.record("return-node-1-1") is None and len(b["chain"].sent) == sent

    waits()  # deployed and never funded: it must be named too
    settled_step(b, "principal", "ext-02")
    peer = b["chain"].account(peer_owner)
    peer["balance"] = 10_015 * NANO
    waits()
    peer["balance"] = 5 * NANO
    waits(group=["ext-02"])
    # What waits there for its second unit is not its first.
    settled_step(b, "fund-second", "ext-02")
    peer["balance"] = 10_015 * NANO
    waits(group=["ext-02"])
    # Half of the first is still in the pool, the owner returns the other half.
    b["chain"].account(f"-1:{PEER}")["balance"] = 5_010 * NANO
    peer["balance"] = UNIT + 5_010 * NANO
    give_back(b, group=["ext-02"])
    assert journal.record("return-node-1-1")["group"] == ["ext-02", "node-1"]


def test_a_returned_principal_is_refused(taken_back, monkeypatch):
    b = taken_back
    own = b["pool"].split(":")[1]
    journal = b["ops"].journal

    def no(message, error=lib.OpsError, **kw):
        with pytest.raises(error, match=message):
            give_back(b, **dict({"group": ["ext-02"]}, **kw))
        assert journal.record("return-node-1-1") is None

    no("records no pool", group=["nobody"])
    owner = b["chain"].account(b["owner"])
    owner["balance"] = 10_003 * NANO
    no("cannot pay")
    # The second unit waits in the owner's wallet: it is not what goes back.
    owner["balance"] = 10_015 * NANO
    settled_step(b, "fund-second")
    no("cannot pay")
    owner["balance"] = 20_020 * NANO
    election = {"election_id": ELECTION_1, "participants": {}}
    set_elector(b, elect=election)
    no("is open until", error=elections.WaitingForSeats)
    set_elector(b)
    with monkeypatch.context() as m:
        m.setattr(elections, "latest_states", lambda *a: {own: {"state": "complete"}})
        no("vacated")
    with monkeypatch.context() as m:
        m.setattr(elections, "standby_validator_ids", lambda *a: {own})
        no("unpromoted standby")
    with monkeypatch.context() as m:
        m.setattr(elections, "address_from_file", lambda path: "-1:" + "dd" * 32)
        no("recorded owner")


def test_an_unsigned_return_can_be_closed_and_a_signed_one_keeps_the_rules(taken_back, monkeypatch):
    b = taken_back
    named = {"group": ["ext-02"]}
    real = elections.return_prerequisites

    def late(*args):
        if args[-1]:
            raise elections.WaitingForSeats("too late")
        return real(*args)

    with monkeypatch.context() as m:
        m.setattr(elections, "return_prerequisites", late)
        with pytest.raises(elections.WaitingForSeats, match="too late"):
            give_back(b, **named)
    journal = b["ops"].journal
    assert journal.record("return-node-1-1")["state"] == "planned"
    pools = elections.read_pools(b["ceremony"])
    pools["other"] = {"pool": "-1:" + "ee" * 32}
    (b["ceremony"] / "pools.json").write_text(json.dumps(pools))
    with pytest.raises(lib.OpsError, match="is open with the group"):
        give_back(b, group=["other"])
    # Closed, the next run plans afresh and may name another group.
    assert b["ops"].record_abandoned("return-node-1-1")["state"] == "failed"
    assert give_back(b, group=["ext-02", "other"])["id"] == "return-node-1-2"
    ran = []

    def resubmit(op_id, prerequisites=None, expect=None):
        ran.append(prerequisites)
        return {}

    monkeypatch.setattr(b["ops"], "resubmit", resubmit)
    args = argparse.Namespace(
        **dict(vars(b["args"]), command="resubmit", id="return-node-1-2", block_boc=None)
    )
    elections.manual(args, b["ops"])
    with pytest.raises(lib.OpsError, match="lacks 0.0"):
        ran[0]()  # the pool has it again


def test_a_reward_withdrawal_leaves_the_next_stakes(taken_back, monkeypatch):
    b = taken_back
    own = b["pool"].split(":")[1]
    pool = b["chain"].account(b["pool"])

    def take(tos):
        elections.keeps_its_principal(b["args"], b["ops"], "node-1", b["pool"], tos * NANO)

    pool["balance"] = UNIT + 31 * NANO
    take(29)
    with pytest.raises(lib.OpsError, match="at most 29.0"):  # 1 TOS stays for storage
        take(30)
    # The unit is with the Elector: what the pool holds are rewards.
    set_elector(b, past_members={own: (UNIT, False)})
    take(30)
    settled_step(b, "principal2")
    with pytest.raises(lib.OpsError, match="use --all"):
        take(31)
    # The command itself refuses it, before anything is signed.
    args = dict(name="node-1", id="out-1", new=True, all=False, amount="31", dry_run=False)
    pool["balance"] = 2 * UNIT + 31 * NANO
    set_elector(b)
    monkeypatch.setattr(elections, "withdraw_body", lambda *a: None)
    monkeypatch.setattr(elections, "withdrawal_preflight", lambda *a: None)
    sent = len(b["chain"].sent)
    with pytest.raises(lib.OpsError, match="use --all"):
        elections.withdraw(argparse.Namespace(**dict(vars(b["args"]), **args)), b["ops"], 2)
    assert len(b["chain"].sent) == sent and b["ops"].journal.record("out-1") is None


def test_a_peer_counts_only_if_its_own_return_would_go(taken_back, monkeypatch):
    b = taken_back
    pools = elections.read_pools(b["ceremony"])
    owner = pools["ext-02"]["owner"] = "-1:" + "cc" * 32
    pools["ext-02"]["operator"] = PEER_OPERATOR
    (b["ceremony"] / "pools.json").write_text(json.dumps(pools))
    settled_step(b, "principal", "ext-02")
    pool, wallet = b["chain"].account(f"-1:{PEER}"), b["chain"].account(owner)
    pool["balance"] = NANO
    group = ["ext-02", "node-1"]

    def counts():
        upcoming = elections.next_election(b["ops"], elections.elector_state(b["ops"]))
        return elections.seats_that_can_stand(b["args"], b["ops"], UNIT, upcoming["closes"], group)

    wallet["balance"] = 10_015 * NANO
    enough = counts()
    # Its own return would refuse the pool's roles.
    with monkeypatch.context() as m:
        passes = elections.pool_to_refill

        def refuse_roles(args, operations, name):
            if name == "ext-02":
                raise lib.OpsError("the pool's validator is another")
            return passes(args, operations, name)

        m.setattr(elections, "pool_to_refill", refuse_roles)
        assert counts() == enough - 1
    assert counts() == enough
    # An operator wallet that cannot pay for the stake.
    operator = b["chain"].account(PEER_OPERATOR)
    operator["state"] = "uninit"
    assert counts() == enough - 1
    operator["state"] = "active"
    operator["balance"] = 1_600_000_000
    assert counts() == enough - 1
    # Also when the Elector still has a unit for the peer.
    set_elector(b, credits={PEER: UNIT})
    assert counts() == enough - 1
    operator["balance"] = 100 * NANO
    assert counts() == enough
    set_elector(b)
    assert counts() == enough
    # One unit, but not the fees that its own return keeps back.
    wallet["balance"] = UNIT + 3 * NANO // 2
    assert counts() == enough - 1
    # Its one unit is frozen past the next election: its return would send nothing.
    wallet["balance"] = 10_015 * NANO
    set_elector(b, past_members={PEER: (UNIT, False)})
    frozen = elections._elector_holdings(b["ops"], f"-1:{PEER}")["frozen"]
    assert frozen and elections.principal_missing(b["args"], b["ops"], "ext-02", f"-1:{PEER}") == 0
    assert not elections.can_return_its_principal(b["args"], b["ops"], "ext-02", group)
    set_elector(b)
    # A second unit that may already have arrived is not what goes back.
    settled_step(b, "fund-second", "ext-02")
    b["ops"].journal.append("fund-second-ext-02", {"state": "broadcast"})
    assert elections.reserved_second_unit(b["args"], b["ops"], "ext-02") == UNIT
    assert counts() == enough - 1
    b["ops"].journal.append("fund-second-ext-02", {"state": "failed"})
    assert counts() == enough
    # Another open operation of its owner would refuse its return.
    settled_copy(b, "withdraw-ext-02-1", kind="withdraw", wallet=owner)
    b["ops"].journal.append("withdraw-ext-02-1", {"state": "broadcast"})
    assert counts() == enough - 1
    # The pool still shows a unit that may be on its way out.
    pool["balance"] = UNIT + 2 * NANO
    assert counts() == enough - 1
    b["ops"].journal.append("withdraw-ext-02-1", {"state": "failed"})
    assert counts() == enough
    pool["balance"] = NANO
    # So would an outgoing transaction that nothing explains.
    with monkeypatch.context() as m:

        def refuse(wallet, op_id):
            if wallet == owner:
                raise lib.OpsError("not explained")

        m.setattr(b["ops"], "gate", refuse)
        assert counts() == enough - 1
    # Its own return on the way does not.
    missing = elections.principal_missing(b["args"], b["ops"], "ext-02", f"-1:{PEER}")
    settled_copy(b, "return-ext-02-1", wallet=owner, value=missing, group=["ext-02", "ext-09"])
    b["ops"].journal.append("return-ext-02-1", {"state": "planned"})
    assert counts() == enough - 1  # planned with another group, which it keeps
    b["ops"].journal.append("return-ext-02-1", {"group": group, "state": "planned"})
    b["ops"].journal.append("return-ext-02-1", {"state": "planned"})
    assert counts() == enough
    # Nor does a second attempt at it.
    b["ops"].journal.append("return-ext-02-1", {"state": "failed"})
    settled_copy(b, "return-ext-02-1.attempt-2", wallet=owner, value=missing, group=group)
    b["ops"].journal.append("return-ext-02-1.attempt-2", {"state": "planned"})
    assert b["ops"].journal.newest("return-ext-02-1") == "return-ext-02-1.attempt-2"
    assert counts() == enough
    b["ops"].journal.path("return-ext-02-1.attempt-2").unlink()
    # Another transfer under such an id is not its return.
    b["ops"].journal.append("return-ext-02-1", {"state": "planned", "kind": "owner-fund"})
    assert counts() == enough - 1
    b["ops"].journal.append("return-ext-02-1", {"state": "planned", "kind": "principal"})
    b["ops"].journal.append("return-ext-02-1", {"state": "failed"})
    b["ops"].journal.append(
        "return-ext-02-", {"kind": "top-up", "wallet": owner, "value": NANO, "state": "planned"}
    )
    assert counts() == enough - 1
    b["ops"].journal.append("return-ext-02-", {"state": "failed"})
    b["ops"].journal.append("return-ext-02-1", {"state": "planned"})
    # It sends its own amount, not what is missing now.
    b["ops"].journal.append("return-ext-02-1", {"state": "planned", "value": missing + NANO // 4})
    wallet["balance"] = missing + 13 * NANO // 10
    assert counts() == enough - 1
    wallet["balance"] += NANO // 4
    assert counts() == enough
    wallet["balance"] = 10_015 * NANO
    b["ops"].journal.append("return-ext-02-1", {"state": "planned", "value": missing})
    # One that was signed may never arrive.
    for state in ("signed", "broadcast"):
        b["ops"].journal.append("return-ext-02-1", {"state": state})
        assert counts() == enough - 1
    b["ops"].journal.append("return-ext-02-1", {"state": "planned"})
    assert counts() == enough
    # One of another amount would be refused.
    pool["balance"] += 2 * NANO
    assert counts() == enough - 1


def test_a_returning_genesis_seat_waits_unless_it_is_the_only_one(taken_back, monkeypatch):
    b = taken_back
    monkeypatch.setattr(elections, "joined_validator_ids", lambda ceremony: set())
    election = {"election_id": ELECTION_1, "participants": {PEER: UNIT}}

    def check(count, elect=None, group=("node-1",)):
        monkeypatch.setattr(elections, "seats_that_can_stand", lambda *a, **k: count)
        set_elector(b, elect=elect)
        elections.joined_seat_may_be_funded(
            b["args"], b["ops"], b["pool"], signing=True, returning=group
        )

    check(1)
    check(1, {"election_id": ELECTION_1, "participants": {}})
    # Not the only one when it names another seat that is still to be funded.
    with pytest.raises(elections.WaitingForSeats, match="2 seats"):
        check(2, group=("ext-02", "node-1"))
    with pytest.raises(elections.WaitingForSeats, match="1 seats"):
        check(1, election)
    # Another pool holds a stake that was paid to it directly.
    peer = b["chain"].account(f"-1:{PEER}")
    before, peer["balance"] = peer["balance"], UNIT + 2 * NANO
    with pytest.raises(elections.WaitingForSeats, match="1 seats"):
        check(1)
    peer["balance"] = before
    check(1)
    # Another seat was given a principal: it may stand again, whether or not it can
    # in the next election.
    settled_copy(b, "principal-ext-02", name="ext-02", destination=f"-1:{PEER}")
    with pytest.raises(elections.WaitingForSeats, match="1 seats"):
        check(1)
    check(3)
    # An unfinished vacancy has not taken its validator role yet.
    vacancies = b["ceremony"] / elections.VACANCIES_FILE
    vacancies.write_text(json.dumps({"validator_id": PEER, "state": "intent"}) + "\n")
    with pytest.raises(elections.WaitingForSeats, match="1 seats"):
        check(1)
    vacancies.write_text(json.dumps({"validator_id": PEER, "state": "complete"}) + "\n")
    check(1)
    vacancies.unlink()
    for count, elect, message in ((2, None, "2 seats"), (3, election, "is open until")):
        with pytest.raises(elections.WaitingForSeats, match=message):
            check(count, elect)
    with pytest.raises(elections.WaitingForSeats, match="1 seats"):
        check(1, election)


def test_a_stake_that_moves_while_it_is_read_is_not_counted_twice(taken_back, monkeypatch):
    b = taken_back
    own = b["pool"].split(":")[1]
    pool = b["chain"].account(b["pool"])
    ask = (b["args"], b["ops"], "node-1", b["pool"])
    real = b["ops"].balance

    def moving(before, after, elector_before, elector_after):
        """The stake moves right after the pool's balance was read."""
        pool["balance"] = before
        set_elector(b, **elector_before)

        def balance(account):
            value = real(account)
            if account == b["pool"]:
                pool["balance"] = after
                set_elector(b, **elector_after)
            return value

        monkeypatch.setattr(b["ops"], "balance", balance)

    staked = {"credits": {own: UNIT}}
    # Submitted: the balance still shows it, the Elector already has it.
    moving(UNIT + 2 * NANO, 2 * NANO, {}, staked)
    with pytest.raises(lib.OpsError, match="are rewards"):
        elections.keeps_its_principal(*ask, UNIT // 2)
    # Released: the balance does not show it yet, the Elector has it no more.
    moving(2 * NANO, UNIT + 2 * NANO, staked, {})
    assert elections.principal_missing(*ask) == 0


def test_a_storage_reserve_alone_is_not_a_principal(taken_back):
    b = taken_back
    b["chain"].account(b["pool"])["balance"] = 99 * NANO // 100
    ask = (b["args"], b["ops"], "node-1", b["pool"])
    assert elections.principal_missing(*ask) > UNIT
    set_elector(b, past_members={b["pool"].split(":")[1]: (UNIT, False)})
    assert elections.principal_missing(*ask) == 0


def test_a_payout_on_its_way_to_the_pool_is_waited_for(taken_back, monkeypatch):
    b = taken_back
    waited = []

    def arrives(count):
        waited.append(count)
        b["chain"].account(b["pool"])["balance"] += UNIT

    monkeypatch.setattr(b["ops"], "wait_blocks", arrives)
    monkeypatch.setattr(  # the group is counted after the wait
        elections, "joined_seat_may_be_funded", lambda *a, **k: waited.append("group")
    )
    ask = (b["args"], b["ops"], "node-1", UNIT + NANO, ["ext-02", "node-1"])
    with pytest.raises(lib.OpsError, match="close this plan"):
        elections.return_prerequisites(*ask, True)
    assert waited == [elections.PAYOUT_ARRIVAL_BLOCKS, "group"]


def test_the_amount_is_checked_again_after_the_group(taken_back, monkeypatch):
    b = taken_back
    real = elections.joined_seat_may_be_funded

    def reward_arrives(*a, **k):
        real(*a, **k)
        b["chain"].account(b["pool"])["balance"] += 5 * NANO

    monkeypatch.setattr(elections, "joined_seat_may_be_funded", reward_arrives)
    with pytest.raises(lib.OpsError, match="close this plan"):
        elections.return_prerequisites(
            b["args"], b["ops"], "node-1", UNIT + NANO, ["ext-02", "node-1"], True
        )


def test_the_amount_returned_is_what_the_pool_lacks_now(taken_back):
    b = taken_back
    named = (["ext-02", "node-1"], True)
    pool = b["chain"].account(b["pool"])
    elections.return_prerequisites(b["args"], b["ops"], "node-1", UNIT + NANO, *named)
    pool["balance"] -= NANO // 100  # storage
    elections.return_prerequisites(b["args"], b["ops"], "node-1", UNIT + NANO, *named)
    pool["balance"] += 5 * NANO  # a reward
    with pytest.raises(lib.OpsError, match="close this plan"):
        elections.return_prerequisites(b["args"], b["ops"], "node-1", UNIT + NANO, *named)
