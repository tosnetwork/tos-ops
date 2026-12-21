"""Onboarding a validator whose host only its operator touches.

The coordinator runs `testnet-elections.py onboard --no-host` (its own journaled
value steps, then the operator's outcome read on chain); the operator runs
`testnet-operator.py onboard` on their own host. Both run here against the
asynchronous fake chain (fakechain.py) and the fake validator host of
test_elections.py.
"""

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys

import fakechain
import pytest
import testnet_lib as lib
from test_elections import (  # noqa: F401 (boarding and pinned_tos are fixtures)
    ALL_STEPS,
    HOST_WALLET,
    NANO,
    boarding,
    crash,
    elections,
    onboard,
    pinned_tos,
    settled_ids,
)
from testnet_support import SCRIPTS, profile_fixture, unplanned_profile

spec = importlib.util.spec_from_file_location("testnet_operator", SCRIPTS / "testnet-operator.py")
operator_tool = importlib.util.module_from_spec(spec)
sys.modules["testnet_operator"] = operator_tool
spec.loader.exec_module(operator_tool)

PROFILE = profile_fixture()
E = PROFILE["elections"]


def no_host_args(b):
    return argparse.Namespace(**dict(vars(b["args"]), host=None, ssh_key=None, no_host=True))


def coordinator(b):
    return elections.onboard_external(no_host_args(b), b["ops"], 2, unplanned_profile())


def operator_args(b, **extra):
    fields = {
        "name": "node-1",
        "pool": b["pool"],
        "owner": b["owner"],
        "rpc": None,
        "out": None,
        "tos_root": b["tos"],
    }
    fields.update(extra)
    return argparse.Namespace(**fields)


def operator(b, **extra):
    chain = b["chain"]
    reader = operator_tool.NodeReader("http://local", fakechain.NodeRpc(chain, False, False))
    return operator_tool.onboard_host(
        operator_args(b, **extra),
        b["host"],
        reader,
        unplanned_profile(),
        sleep=lambda s: chain.tick(),
    )


@pytest.fixture
def external(boarding, monkeypatch):  # noqa: F811 (the imported fixture)
    """The coordinator side of an operator-run host: constructing an SSH Host, or
    running ssh at all, fails the test."""

    def no_host(*args, **kwargs):
        raise AssertionError("the operator-run path constructed an SSH Host")

    monkeypatch.setattr(elections, "Host", no_host)
    refuse_remote_shells(monkeypatch)
    return boarding


REMOTE_TOOLS = ("ssh", "scp", "sftp")
# A remote tool named as a word of a shell string: "ssh host", "x; /usr/bin/scp f h:".
REMOTE_IN_SHELL = re.compile(r"(?:^|[\s;|&(/])(?:ssh|scp|sftp)(?:\s|$)")


def names_remote_tool(command) -> bool:
    if isinstance(command, (bytes, str, os.PathLike)):
        text = os.fsdecode(command)
        return os.path.basename(text) in REMOTE_TOOLS or bool(REMOTE_IN_SHELL.search(text))
    parts = [os.fsdecode(c) for c in command if isinstance(c, (bytes, str, os.PathLike))]
    return any(
        os.path.basename(part) in REMOTE_TOOLS or REMOTE_IN_SHELL.search(part) for part in parts
    )


def refuse_remote_shells(monkeypatch):
    """Every way this process could start ssh, scp or sftp fails the test instead:
    subprocess (run, call, check_output and Popen all go through Popen),
    os.system, and the os.exec* / os.spawn* / os.posix_spawn* families."""
    real_popen = subprocess.Popen

    class GuardedPopen(real_popen):
        def __init__(self, args, *rest, **kwargs):
            assert not names_remote_tool(args), f"the operator-run path ran {args!r}"
            super().__init__(args, *rest, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", GuardedPopen)

    def guard(name):
        real = getattr(os, name)

        def call(*args, **kwargs):
            # exec*/spawn*/posix_spawn*: (mode,) path, argv, ...; system: the command.
            for arg in args:
                if isinstance(arg, (str, bytes, os.PathLike, list, tuple)):
                    assert not names_remote_tool(arg), f"the operator-run path ran {args!r}"
            return real(*args, **kwargs)

        monkeypatch.setattr(os, name, call)

    for name in dir(os):
        if name == "system" or re.fullmatch(r"(exec|spawn)[lv]p?e?|posix_spawnp?", name):
            guard(name)


def test_the_remote_shell_guard_refuses_every_spelling(monkeypatch):
    refuse_remote_shells(monkeypatch)
    for attempt in (
        lambda: subprocess.run(["ssh", "-V"]),
        lambda: subprocess.run(["/usr/bin/ssh", "-V"]),
        lambda: subprocess.Popen(["/usr/bin/scp", "a", "b:"]),
        lambda: subprocess.run("true; /usr/bin/ssh -V", shell=True),
        lambda: subprocess.check_output(["bash", "-c", "sftp host"]),
        lambda: os.system("ssh -V"),
        lambda: os.execv("/usr/bin/ssh", ["ssh", "-V"]),
        lambda: os.spawnv(os.P_WAIT, "/usr/bin/ssh", ["ssh", "-V"]),
        lambda: os.posix_spawn("/usr/bin/ssh", ["ssh", "-V"], {}),
    ):
        with pytest.raises(AssertionError, match="operator-run path ran"):
            attempt()
    assert subprocess.run(["true"]).returncode == 0


def coordinator_until_hand_off(b):
    with pytest.raises(elections.WaitingForOperator) as info:
        coordinator(b)
    return str(info.value)


# ---------------------------------------------------------------- the whole hand-off


def test_one_hand_off_onboards_an_operator_run_host(external):
    b = external
    chain = b["chain"]
    message = coordinator_until_hand_off(b)
    # Every coordinator step settled, without the host: the pool is deployed by
    # the owner and holds the principal; the operator wallet only got fee money.
    assert settled_ids(b) == sorted(ALL_STEPS)
    deploy = b["ops"].journal.record("deploy-pool-node-1")
    assert deploy["kind"] == elections.OWNER_DEPLOY_KIND
    assert deploy["wallet"] == b["owner"] and deploy["operator"] == b["host"].operator
    assert chain.account(b["pool"])["balance"] == (E["pool_deploy_tos"] + E["pool_tos"]) * NANO
    assert chain.account(b["host"].operator)["balance"] == E["operator_funding_tos"] * NANO
    assert chain.account(b["host"].operator)["state"] != "active"
    assert len(chain.sent) == len(ALL_STEPS)
    assert b["host"].commands == []
    # The hand-off names the operator's exact command.
    assert (
        f"testnet-operator.py onboard --name node-1 --pool={b['pool']} --owner={b['owner']}"
        in message
    )

    result = operator(b)
    assert result["operator_state"] == "active" and result["elections_unit"] == "active"
    assert b["host"].config["pools"]["pool-node-1"] == {"address": b["pool"], "owner": b["owner"]}
    assert b["host"].config["bindings"]["node-1"] == {
        "wallet": "op-node-1",
        "pool": "pool-node-1",
        "enable": True,
        "status": "idle",
    }
    assert sum("enable-elections.sh" in c for c in b["host"].commands) == 1
    # The operator's only message: the wallet's own deployment, no value sent.
    assert len(chain.sent) == len(ALL_STEPS) + 1

    done = coordinator(b)
    assert done["operator_state"] == "active"
    assert done["pool_nanotos"] == (E["pool_deploy_tos"] + E["pool_tos"]) * NANO
    # The host's binding and election task are not on chain before an election.
    assert done["host_binding_and_election_task"] == "UNVERIFIED"
    assert "Elector" in done["next"]
    assert len(chain.sent) == len(ALL_STEPS) + 1


def test_reruns_on_both_sides_change_nothing(external):
    b = external
    coordinator_until_hand_off(b)
    operator(b)
    coordinator(b)
    sent, commands = list(b["chain"].sent), list(b["host"].commands)
    config = json.loads(json.dumps(b["host"].config))
    operator(b)
    coordinator(b)
    assert b["chain"].sent == sent
    assert b["host"].config == config
    rerun = b["host"].commands[len(commands) :]
    assert not any(
        c.startswith(("tosctl config", "tosctl wallet activate")) or "enable-elections.sh" in c
        for c in rerun
    ), rerun


def test_the_main_command_never_opens_ssh_and_exits_waiting(external, monkeypatch, capsys):
    b = external
    monkeypatch.setattr(elections, "operations_for", lambda args, global_id: b["ops"])
    argv = [
        "onboard",
        "--name",
        "node-1",
        "--no-host",
        "--ceremony",
        str(b["ceremony"]),
        "--tos-root",
        str(b["tos"]),
        "--fift",
        "fift",
        "--rpc",
        "http://a",
        "--confirm-rpc",
        "http://b",
    ]
    assert elections.main(argv) == elections.WAITING_EXIT
    assert "waiting for the operator" in capsys.readouterr().err
    operator(b)
    assert elections.main(argv) == 0
    assert b["host"].commands and not any("ssh" in c for c in b["host"].commands)


@pytest.mark.parametrize(
    "extra,message",
    [
        (["--no-host", "--host", "h", "--ssh-key", "k"], "takes no --host"),
        (["--host", "h"], "needs --host and --ssh-key"),
        ([], "needs --host and --ssh-key"),
    ],
)
def test_onboard_needs_exactly_one_mode(external, monkeypatch, capsys, extra, message):
    b = external
    monkeypatch.setattr(elections, "operations_for", lambda args, global_id: b["ops"])
    argv = ["onboard", "--name", "node-1", "--ceremony", str(b["ceremony"])]
    argv += ["--tos-root", str(b["tos"]), "--fift", "fift", "--rpc", "http://a"]
    assert elections.main(argv + extra) == 1
    assert message in capsys.readouterr().err
    assert b["chain"].sent == [] and b["ops"].journal.all() == []


# ---------------------------------------------------------------- the coordinator reads the chain


def test_the_deployment_waits_for_the_owner_to_read_active(external, monkeypatch):
    b = external
    real = b["ops"].state

    def state(address):
        return "uninitialized" if address == b["owner"] else real(address)

    monkeypatch.setattr(b["ops"], "state", state)
    with pytest.raises(lib.TestnetError, match="is not active on both validators"):
        coordinator(b)
    # Refused before signing: no deployment and no principal was sent.
    assert b["ops"].journal.record("deploy-pool-node-1")["state"] == "planned"
    assert b["ops"].journal.record("principal-node-1") is None
    assert b["chain"].account(b["pool"])["state"] != "active"


def test_the_deployment_needs_the_owner_to_keep_the_principal(external, monkeypatch):
    b = external
    real = elections.owner_transfer

    def drain(*args, **kwargs):
        if args[5] == elections.OWNER_DEPLOY_KIND:
            b["chain"].account(b["owner"])["balance"] = E["pool_tos"] * NANO
        return real(*args, **kwargs)

    monkeypatch.setattr(elections, "owner_transfer", drain)
    with pytest.raises(lib.TestnetError, match="cannot pay"):
        coordinator(b)
    assert b["ops"].journal.record("deploy-pool-node-1")["state"] == "planned"
    assert b["chain"].account(b["pool"])["state"] != "active"


def test_without_the_principal_the_coordinator_does_not_reach_the_hand_off(external, monkeypatch):
    b = external
    monkeypatch.setattr(elections, "send_principal", lambda *args, **kwargs: None)
    with pytest.raises(lib.TestnetError, match="less than a stake") as info:
        coordinator(b)
    assert not isinstance(info.value, elections.WaitingForOperator)
    # And the operator's script refuses too: the pool is deployed but not funded.
    with pytest.raises(lib.TestnetError, match="has not sent the principal yet"):
        operator(b)
    assert not any(c.startswith("tosctl") for c in b["host"].commands)


def test_an_operator_wallet_without_a_stake_order_is_not_done(external):
    b = external
    coordinator_until_hand_off(b)
    operator(b)
    b["chain"].account(b["host"].operator)["balance"] = NANO
    with pytest.raises(lib.TestnetError, match="less than a stake order") as info:
        coordinator(b)
    assert not isinstance(info.value, elections.WaitingForOperator)


@pytest.mark.parametrize("point", ["signed", "broadcast", "delivered"])
def test_an_interrupted_owner_deployment_is_never_sent_twice(external, monkeypatch, point):
    b = external
    crash(monkeypatch, "deploy-pool-node-1", point)
    with pytest.raises(KeyboardInterrupt):
        coordinator(b)
    monkeypatch.setattr(elections.ops, "crash_point", lambda i, p: None)
    b["chain"].settle_all()
    sent = list(b["chain"].sent)
    with pytest.raises(lib.TestnetError, match="open"):
        coordinator(b)
    assert b["chain"].sent == sent
    record = b["ops"].journal.record("deploy-pool-node-1")
    expect = elections.expect_for(b["args"], record)
    if point == "signed":
        b["ops"].resubmit("deploy-pool-node-1", expect=expect)
    else:
        evidence = b["ops"].settle(record, expect)[1]
        b["ops"].record_settled("deploy-pool-node-1", evidence["wallet_tx"], expect)
    coordinator_until_hand_off(b)
    assert settled_ids(b) == sorted(ALL_STEPS)
    assert len(b["chain"].sent) == len(set(b["chain"].sent)) == len(ALL_STEPS)


def test_a_team_host_onboarded_over_ssh_needs_nothing_more(boarding):  # noqa: F811
    b = boarding
    onboard(b)
    sent = list(b["chain"].sent)
    done = coordinator(b)
    assert done["operator_state"] == "active"
    assert b["ops"].journal.record("deploy-pool-node-1")["kind"] == "deploy-pool"
    assert b["chain"].sent == sent


# ---------------------------------------------------------------- the operator's host


def test_the_operator_script_waits_for_the_coordinator(external):
    b = external
    with pytest.raises(lib.TestnetError, match="has not deployed it yet"):
        operator(b)
    assert [c for c in b["host"].commands if "init-operator.sh" not in c] == []
    assert b["chain"].sent == []


def test_an_unfunded_operator_wallet_is_not_activated(external):
    b = external
    coordinator_until_hand_off(b)
    b["chain"].account(b["host"].operator)["balance"] = 0
    with pytest.raises(lib.TestnetError, match="has not sent its fee money yet"):
        operator(b)
    assert not any("wallet activate" in c for c in b["host"].commands)


def test_a_pool_of_another_operator_wallet_is_refused_on_the_host(external):
    b = external
    coordinator_until_hand_off(b)
    b["host"].operator = HOST_WALLET
    sent = list(b["chain"].sent)
    with pytest.raises(lib.TestnetError, match="validator role"):
        operator(b)
    assert b["host"].config == {"pools": {}, "bindings": {}}
    assert b["chain"].sent == sent


def test_a_pool_with_another_owner_is_refused_on_the_host(external):
    b = external
    coordinator_until_hand_off(b)
    with pytest.raises(lib.TestnetError, match="the pool's owner is"):
        operator(b, owner=HOST_WALLET)
    assert b["host"].config == {"pools": {}, "bindings": {}}


def test_elections_are_enabled_only_once_the_node_signs_for_the_pool(external):
    b = external
    coordinator_until_hand_off(b)
    b["host"].bound = "cd" * 32
    with pytest.raises(lib.TestnetError, match="signs stake authorizations for cdcd"):
        operator(b)
    assert not any("enable-elections" in c for c in b["host"].commands)
    b["host"].bound = b["pool"].split(":")[1]
    operator(b, reenable_elections=True)
    assert sum("enable-elections.sh" in c for c in b["host"].commands) == 1


@pytest.mark.parametrize(
    "extra,message",
    [
        ({"name": "Node_1"}, "lower-case"),
        ({"pool": "0:" + "5c" * 32}, "not in the masterchain"),
        ({"pool": "not-an-address"}, "not a raw"),
    ],
)
def test_the_operator_script_checks_its_arguments(external, extra, message):
    b = external
    with pytest.raises(lib.TestnetError, match=message):
        operator(b, **extra)
    assert b["host"].commands == []


def test_the_operator_command_needs_root(monkeypatch, capsys):
    monkeypatch.setattr(operator_tool.os, "geteuid", lambda: 1000)
    argv = ["onboard", "--name", "node-1", "--pool", "-1:" + "5c" * 32, "--owner", HOST_WALLET]
    assert operator_tool.main(argv) == 1
    assert "as root" in capsys.readouterr().err


def test_the_operator_command_writes_its_summary_once(external, monkeypatch, tmp_path, capsys):
    b = external
    coordinator_until_hand_off(b)
    monkeypatch.setattr(operator_tool.os, "geteuid", lambda: 0)
    out = tmp_path / "onboard.json"
    reader = operator_tool.NodeReader("http://local", fakechain.NodeRpc(b["chain"], False, False))
    args = operator_args(b, out=out, profile=lib.PROFILE_PATH)
    operator_tool.cmd_onboard(args, host=b["host"], reader=reader)
    summary = json.loads(out.read_text())
    assert summary["pool"] == b["pool"] and summary["operator_wallet"] == b["host"].operator
    with pytest.raises(lib.TestnetError, match="never overwritten"):
        operator_tool.cmd_onboard(args, host=b["host"], reader=reader)


def test_local_host_runs_tosctl_as_its_own_user(monkeypatch):
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return elections.subprocess.CompletedProcess(argv, 0, stdout="ok", stderr="")

    host = elections.vh.LocalHost(run)
    assert host.tosctl("wallet ls", 60) == "ok"
    [argv] = calls
    assert argv[:2] == ["bash", "-c"]
    assert argv[2].startswith("set -a; . /etc/tos/tosctl.env; set +a; cd /var/lib/tos-ctl; ")
    assert "timeout 60 runuser -u tos-ctl -- tosctl wallet ls 2>&1" in argv[2]


def test_local_host_reports_a_failed_command():
    def run(argv, **kwargs):
        return elections.subprocess.CompletedProcess(argv, 1, stdout="", stderr="boom")

    with pytest.raises(lib.TestnetError, match="boom"):
        elections.vh.LocalHost(run).run("false")


def test_the_operator_command_needs_the_owner(capsys):
    argv = ["onboard", "--name", "node-1", "--pool", "-1:" + "5c" * 32]
    with pytest.raises(SystemExit):
        operator_tool.main(argv)
    assert "--owner" in capsys.readouterr().err


def test_a_pool_with_other_code_is_refused_on_the_host(external, tmp_path):
    b = external
    coordinator_until_hand_off(b)
    other = tmp_path / "tos"
    (other / operator_tool.SINGLE_NOMINATOR_CODE).parent.mkdir(parents=True)
    (other / operator_tool.SINGLE_NOMINATOR_CODE).write_text(
        lib.serialize_boc(lib.cell_from_bits("1")).hex()
    )
    with pytest.raises(lib.TestnetError, match="not the pinned single-nominator code"):
        operator(b, tos_root=other)
    assert b["host"].config == {"pools": {}, "bindings": {}}
    with pytest.raises(lib.TestnetError, match="cannot read the pinned pool code"):
        operator(b, tos_root=tmp_path / "missing")


@pytest.mark.parametrize("already_running", [False, True])
def test_elections_must_be_active_at_the_end(external, monkeypatch, already_running):
    b = external
    coordinator_until_hand_off(b)
    host = b["host"]
    if already_running:
        # An earlier onboard completed: the binding enabled, the task running.
        operator(b)
        host.commands.clear()
    real = host.run

    def run(command, timeout=300):
        out = real(command, timeout)
        if command.startswith("systemctl is-active tos-testnet-elections.service"):
            # Active when first asked (already running), then found failed at the end;
            # or never active after enable-elections.sh.
            calls.append(command)
            if not already_running or len(calls) > 1:
                return "failed\n"
        return out

    calls = []
    monkeypatch.setattr(host, "run", run)
    if already_running:
        # Already active: nothing restarts it, and the summary reports it active.
        assert operator(b)["elections_unit"] == "active"
        assert not any("enable-elections.sh" in c for c in host.commands)
        return
    with pytest.raises(lib.TestnetError, match="is failed after enable-elections.sh"):
        operator(b)
    assert sum("enable-elections.sh" in c for c in host.commands) == 1


# ---------------------------------------------------------------- pool deployment settlement


def flaky_pool_reads(monkeypatch, b, failures):
    """verify_pool_both raises a read error (an HTTP 502) while `failures[0]` > 0 once
    the pool is active, as a validator's JSON-RPC behind a proxy does."""
    real = elections.verify_pool_both

    def verify(operations, tos_root, pool, owner, operator, validator=None):
        if failures[0] > 0 and b["chain"].account(pool)["state"] == "active":
            failures[0] -= 1
            raise lib.TestnetError("http://a getAddressInformation: HTTP 502")
        return real(operations, tos_root, pool, owner, operator, validator)

    monkeypatch.setattr(elections, "verify_pool_both", verify)


def test_a_read_error_after_delivery_is_pending_then_settles(external, monkeypatch):
    b = external
    failures = [3]
    flaky_pool_reads(monkeypatch, b, failures)
    coordinator_until_hand_off(b)
    record = b["ops"].journal.record("deploy-pool-node-1")
    assert record["state"] == "settled" and failures == [0]
    assert not any(r and r["state"] == "failed" for r in b["ops"].journal.all())


def test_a_read_error_that_outlasts_the_watch_stays_open_and_is_recorded_later(
    external, monkeypatch
):
    b = external
    failures = [10**6]
    flaky_pool_reads(monkeypatch, b, failures)
    with pytest.raises(lib.TestnetError, match="broadcast but not settled"):
        coordinator(b)
    record = b["ops"].journal.record("deploy-pool-node-1")
    assert record["state"] == "broadcast"
    with pytest.raises(lib.TestnetError, match="not settled: pending"):
        evidence = b["ops"].settle(record, elections.expect_for(b["args"], record))[1]
        b["ops"].record_settled(
            "deploy-pool-node-1", "00" * 32, elections.expect_for(b["args"], record)
        )
    failures[0] = 0
    expect = elections.expect_for(b["args"], record)
    evidence = b["ops"].settle(record, expect)[1]
    b["ops"].record_settled("deploy-pool-node-1", evidence["wallet_tx"], expect)
    coordinator_until_hand_off(b)
    assert settled_ids(b) == sorted(ALL_STEPS)


def test_a_definite_mismatch_after_delivery_still_fails(external, monkeypatch):
    b = external

    def wrong_roles(self, address):
        return HOST_WALLET, HOST_WALLET

    monkeypatch.setattr(elections.Chain, "pool_roles", wrong_roles)
    with pytest.raises(lib.TestnetError, match="failed"):
        coordinator(b)
    record = b["ops"].journal.record("deploy-pool-node-1")
    assert record["state"] == "failed" and record["evidence"]["form"] == "b"
    assert "reports roles" in record["evidence"]["reason"]


def test_the_outcome_separates_read_errors_from_mismatches(monkeypatch):
    evidence = {"wallet_tx": "ab"}
    for error, outcome in (
        (elections.ops.Unknown("the validators disagree"), "pending"),
        (lib.TestnetError("HTTP 502"), "pending"),
        (lib.TestnetError("-1:5c is uninitialized, not active"), "pending"),
        (elections.PoolMismatch("reports roles"), "failed"),
    ):

        def verify(*args, error=error):
            raise error

        monkeypatch.setattr(elections, "verify_pool_both", verify)
        assert elections.pool_deployment_outcome(None, None, "p", "o", "v", evidence)[0] == outcome
    monkeypatch.setattr(elections, "verify_pool_both", lambda *args: None)
    assert elections.pool_deployment_outcome(None, None, "p", "o", "v", evidence) == (
        "settled",
        evidence,
    )


def test_a_read_error_in_a_team_host_deployment_is_pending_too(boarding, monkeypatch):  # noqa: F811
    b = boarding
    failures = [3]
    flaky_pool_reads(monkeypatch, b, failures)
    onboard(b)
    assert b["ops"].journal.record("deploy-pool-node-1")["state"] == "settled"
    assert failures == [0]


# ---------------------------------------------------------------- replacing a team-host deployment


def ssh_deploy_record(b, *states):
    """An operator-wallet deploy-pool attempt in the journal, through `states`."""
    journal = b["ops"].journal
    params = {
        "kind": "deploy-pool",
        "wallet": b["host"].operator,
        "destination": b["pool"],
        "value": E["pool_deploy_tos"] * NANO,
        "bounce": False,
        "body_hash": elections.EMPTY_BODY_HASH,
        "state_init_hash": "00" * 32,
        "name": "node-1",
        "subwallet": 698983191,
        "owner": b["owner"],
    }
    journal.append("deploy-pool-node-1", dict(params, state="planned"))
    for state in states:
        extra = {"evidence": {"form": "a", "reason": "the wallet emitted two messages"}}
        journal.append(
            "deploy-pool-node-1", dict({"state": state}, **(extra if state == "failed" else {}))
        )


def test_a_failed_team_host_deployment_is_succeeded_by_the_owner(external):
    b = external
    ssh_deploy_record(b, "failed")
    coordinator_until_hand_off(b)
    journal = b["ops"].journal
    assert journal.newest("deploy-pool-node-1") == "deploy-pool-node-1.attempt-2"
    successor = journal.record("deploy-pool-node-1.attempt-2")
    assert successor["kind"] == elections.OWNER_DEPLOY_KIND and successor["state"] == "settled"
    assert successor["predecessor"] == "deploy-pool-node-1"
    assert "failed" in successor["reason"]
    assert journal.record("deploy-pool-node-1")["state"] == "failed"
    sent = list(b["chain"].sent)
    coordinator_until_hand_off(b)
    assert b["chain"].sent == sent
    assert journal.newest("deploy-pool-node-1") == "deploy-pool-node-1.attempt-2"


@pytest.mark.parametrize(
    "states,message",
    [
        ((), "never signed: finish it with `onboard --host --ssh-key`"),
        (("signed",), "`resubmit --id deploy-pool-node-1`"),
        (("signed", "broadcast"), "`testnet-elections.py reconcile`"),
    ],
)
def test_an_unfinished_team_host_deployment_still_refuses(external, states, message):
    b = external
    ssh_deploy_record(b, *states)
    with pytest.raises(lib.TestnetError, match=re.escape(message)):
        coordinator(b)
    assert b["ops"].journal.newest("deploy-pool-node-1") == "deploy-pool-node-1"
    assert b["chain"].account(b["pool"])["state"] != "active"


def test_a_successor_needs_a_failed_attempt_of_the_named_kind(external):
    b = external
    ops_ = b["ops"]
    with pytest.raises(lib.TestnetError, match="has no attempt"):
        ops_.successor_with(
            "deploy-pool-node-1", {"kind": "owner-deploy-pool"}, "r", ("deploy-pool",)
        )
    ssh_deploy_record(b, "signed")
    with pytest.raises(lib.TestnetError, match="only a failed"):
        ops_.successor_with(
            "deploy-pool-node-1", {"kind": "owner-deploy-pool"}, "r", ("deploy-pool",)
        )
    with pytest.raises(lib.TestnetError, match="needs a reason"):
        ops_.successor_with(
            "deploy-pool-node-1", {"kind": "owner-deploy-pool"}, " ", ("deploy-pool",)
        )


def test_a_failed_team_host_deployment_of_a_live_pool_sends_no_deploy(external):
    """The failed operator-wallet attempt left the pool deployed: the owner sends no
    second deployment and creates no successor; the principal still goes out."""
    b = external
    chain = b["chain"]
    ssh_deploy_record(b, "failed")
    init = elections.pool_state_init(
        elections.single_nominator_code(b["tos"]), b["owner"], b["host"].operator
    )
    chain.account(b["pool"]).update(
        state="active",
        code=init.refs[0],
        data=init.refs[1],
        balance=E["pool_deploy_tos"] * NANO,
    )
    coordinator_until_hand_off(b)
    journal = b["ops"].journal
    assert journal.newest("deploy-pool-node-1") == "deploy-pool-node-1"
    assert journal.record("deploy-pool-node-1")["state"] == "failed"
    # fund-op, fund-owner, activate-owner and principal: no deployment message.
    assert len(chain.sent) == len(ALL_STEPS) - 1
    assert journal.record("principal-node-1")["state"] == "settled"
    assert chain.account(b["pool"])["balance"] == (E["pool_deploy_tos"] + E["pool_tos"]) * NANO


# ---------------------------------------------------------------- team and external pools


def planned_profile(external):
    """The repository profile with the ceremony's values for `external` set."""
    profile = lib.load_profile()
    plan = lib.election_plan(profile, external=external)
    profile["elections"]["external_validators"] = external
    profile["elections"]["bootstrap_wallet_tos"] = plan["bootstrap_wallet_tos"]
    profile["genesis"]["total_supply_tos"] = plan["total_supply_tos"]
    return profile


def name_in_genesis_set(b):
    (b["ceremony"] / "genesis-set.json").write_text(
        json.dumps([{"validator_id": b["pool"].split(":")[1]}])
    )


def test_an_external_pool_outside_the_genesis_set_onboards_without_a_host(external):
    b = external
    # Registered in genesis-records.json, not in the zero state's set.
    registered = json.loads((b["ceremony"] / "genesis-records.json").read_text())
    assert [r["validator_id"] for r in registered] == [b["pool"].split(":")[1]]
    assert json.loads((b["ceremony"] / "genesis-set.json").read_text()) == []
    assert elections.genesis_staking_account(b["ceremony"], b["pool"]) == "external"
    # No plan is needed for an external pool: coordinator() runs with E unset.
    assert unplanned_profile()["elections"]["external_validators"] is None
    coordinator_until_hand_off(b)
    operator(b)
    done = coordinator(b)
    assert done["pool_nanotos"] == (E["pool_deploy_tos"] + E["pool_tos"]) * NANO
    # The owner paid the deployment from its own funding and still holds the
    # reserve less its own transfer fees: a later withdrawal is covered.
    owner = b["chain"].account(b["owner"])["balance"]
    assert owner >= E["pool_owner_reserve_tos"] * NANO - 3 * (NANO // 10)
    assert owner >= elections.OWNER_MESSAGE_NANOTOS + 2 * (NANO // 10)
    funded = b["ops"].journal.record("fund-owner-node-1")
    assert (
        funded["value"]
        == (E["pool_tos"] + E["pool_owner_reserve_tos"] + E["pool_deploy_tos"]) * NANO
    )


def test_a_team_pool_is_not_onboarded_without_its_host(external):
    b = external
    name_in_genesis_set(b)
    with pytest.raises(lib.TestnetError, match="is in the genesis set"):
        elections.onboard_external(no_host_args(b), b["ops"], 2, planned_profile(4))
    assert b["chain"].sent == [] and b["ops"].journal.all() == []


def team_operator_run_args(b):
    return argparse.Namespace(**dict(vars(no_host_args(b)), team_operator_run=True))


def test_a_team_pool_is_onboarded_without_its_host_only_when_asked(external):
    b = external
    name_in_genesis_set(b)
    profile = planned_profile(4)
    with pytest.raises(elections.WaitingForOperator) as info:
        elections.onboard_external(team_operator_run_args(b), b["ops"], 2, profile)
    # The coordinator's steps ran with a seat's amounts and the operator's command is named.
    assert "testnet-operator.py onboard --name node-1" in str(info.value)
    funded = b["ops"].journal.record("fund-owner-node-1")
    assert (
        funded["value"]
        == (E["pool_tos"] + E["pool_owner_reserve_tos"] + E["pool_deploy_tos"]) * NANO
    )
    assert b["ops"].journal.record("fund-op-node-1")["value"] == E["operator_funding_tos"] * NANO
    # The host-side step is the operator's; then the same command reports the result.
    operator(b)
    done = elections.onboard_external(team_operator_run_args(b), b["ops"], 2, profile)
    assert done["pool_nanotos"] == (E["pool_deploy_tos"] + E["pool_tos"]) * NANO


def test_the_team_pool_without_its_host_needs_the_plan(external):
    b = external
    name_in_genesis_set(b)
    with pytest.raises(lib.TestnetError):
        elections.onboard_external(team_operator_run_args(b), b["ops"], 2, unplanned_profile())
    assert b["chain"].sent == [] and b["ops"].journal.all() == []


def test_team_operator_run_is_refused_for_an_external_pool(external):
    b = external
    with pytest.raises(lib.TestnetError, match="is for the team pool only"):
        elections.onboard_external(team_operator_run_args(b), b["ops"], 2, unplanned_profile())
    assert b["chain"].sent == [] and b["ops"].journal.all() == []


def test_team_operator_run_needs_equal_max_factors(external):
    b = external
    name_in_genesis_set(b)
    profile = planned_profile(4)
    profile["elections"]["external_max_factor"] = "2.0"
    with pytest.raises(lib.TestnetError, match="to equal"):
        elections.onboard_external(team_operator_run_args(b), b["ops"], 2, profile)
    assert b["chain"].sent == [] and b["ops"].journal.all() == []


def test_team_operator_run_goes_with_no_host(external, monkeypatch, capsys):
    b = external
    monkeypatch.setattr(elections, "operations_for", lambda args, global_id: b["ops"])
    argv = ["onboard", "--name", "node-1", "--ceremony", str(b["ceremony"])]
    argv += ["--tos-root", str(b["tos"]), "--fift", "fift", "--rpc", "http://a"]
    argv += ["--team-operator-run", "--host", "h", "--ssh-key", "k"]
    assert elections.main(argv) == 1
    assert "goes with --no-host" in capsys.readouterr().err


def test_a_team_pool_stakes_one_unit_like_an_external_pool(boarding):  # noqa: F811
    b = boarding
    name_in_genesis_set(b)
    profile = planned_profile(4)
    team = lib.election_plan(profile)
    assert team["unit_stake_tos"] == E["stake_tos"] == 10002
    elections.onboard(b["args"], b["ops"], 2, profile)
    principal = E["pool_tos"]
    assert b["chain"].account(b["pool"])["balance"] == (E["pool_deploy_tos"] + principal) * NANO
    assert b["ops"].journal.record("principal-node-1")["value"] == principal * NANO
    assert b["host"].commands[-1].endswith("--name node-1 --stake-tos 10002 --max-factor 3.0")
    # The host's tosctl was probed for the team's max factor before anything moved.
    probes = [c for c in b["host"].commands if elections.vh.MAX_FACTOR_MARKER in c]
    assert len(probes) == 1 and "max-factor 3.0" in probes[0]
    assert b["host"].commands.index(probes[0]) == 1  # right after init-operator.sh


def test_a_team_pool_needs_the_ceremony_plan(boarding):  # noqa: F811
    b = boarding
    name_in_genesis_set(b)
    with pytest.raises(lib.TestnetError, match="external_validators is not set"):
        onboard(b)
    assert b["chain"].sent == []


def test_an_external_pool_over_ssh_stakes_one_unit(boarding):  # noqa: F811
    b = boarding
    elections.onboard(b["args"], b["ops"], 2, planned_profile(4))
    assert b["host"].commands[-1].endswith(f"--stake-tos {E['stake_tos']} --max-factor 3.0")
    # An external pool keeps tosctl's default: nothing to probe.
    assert not any(elections.vh.MAX_FACTOR_MARKER in c for c in b["host"].commands)


def test_a_genesis_set_outside_the_records_is_refused(boarding):  # noqa: F811
    b = boarding
    (b["ceremony"] / "genesis-set.json").write_text(json.dumps([{"validator_id": "cd" * 32}]))
    with pytest.raises(lib.TestnetError, match="does not register"):
        onboard(b)
    (b["ceremony"] / "genesis-set.json").unlink()
    with pytest.raises(lib.TestnetError, match="genesis-set.json is missing"):
        onboard(b)


@pytest.mark.parametrize(
    "tweak, message",
    [
        ({"tosctl_max_factor": 2.0}, "does not accept max factor 3.0"),
        ({"reads_back": "1.0"}, "does not accept max factor 3.0"),
    ],
)
def test_a_team_pool_is_refused_on_a_tosctl_that_rejects_its_max_factor(boarding, tweak, message):  # noqa: F811
    b = boarding
    name_in_genesis_set(b)
    b["host"].tweak.update(tweak)
    with pytest.raises(lib.TestnetError, match=message):
        elections.onboard(b["args"], b["ops"], 2, planned_profile(4))
    # Refused before any value moved or the election task was touched.
    assert b["chain"].sent == [] and b["ops"].journal.all() == []
    assert not any("enable-elections" in c for c in b["host"].commands)


def test_the_probe_reads_a_throwaway_copy_of_the_configuration():
    command = elections.vh.max_factor_probe_command("10.0", 20004)
    assert '"$probe/config.json"' in command and "mktemp -d" in command
    assert "elections max-factor 10.0" in command and "--fixed 20004" in command
    # Every tosctl call runs as its own user, never as root.
    assert command.count("runuser -u tos-ctl -- tosctl") == 2
    assert subprocess.run(["bash", "-n"], input=command, text=True).returncode == 0
    with pytest.raises(lib.TestnetError, match="not a max factor"):
        elections.vh.max_factor_probe_command("10; rm -rf /", 1)


# ---------------------------------------------------------------- a seat moved to a new host


def elector_credit(b, credit, calls=None):
    """The Elector's compute_returned_stake on the fake chain, `credit` for any pool."""

    def returned():
        if calls is not None:
            calls.append(credit)
        return {"exit_code": 0, "stack": [["num", hex(credit)]]}

    b["chain"].account(operator_tool.ELECTOR)["getters"] = {"compute_returned_stake": returned}


def principal_at_the_elector(b):
    """The old host staked the principal: the pool keeps its storage reserve only."""
    coordinator_until_hand_off(b)
    b["chain"].account(b["pool"])["balance"] = operator_tool.POOL_STORAGE_NANOTOS


def test_a_moved_seat_counts_the_elector_credit_toward_its_stake(external):
    b = external
    principal_at_the_elector(b)
    b["host"].pool_derived_from = HOST_WALLET
    stake = E["stake_tos"] * NANO
    calls = []
    elector_credit(b, stake, calls)
    result = operator(b, moved=True)
    assert calls == [stake]
    assert result["moved"] is True and result["elector_credit_nanotos"] == stake
    assert result["elections_unit"] == "active"
    assert sum("enable-elections.sh" in c for c in b["host"].commands) == 1


def test_without_moved_the_same_pool_is_refused(external):
    b = external
    principal_at_the_elector(b)
    elector_credit(b, E["stake_tos"] * NANO)
    with pytest.raises(lib.TestnetError, match="has not sent the principal yet"):
        operator(b)
    assert not any("enable-elections" in c for c in b["host"].commands)


def test_a_moved_seat_with_a_stake_still_frozen_is_refused(external):
    b = external
    principal_at_the_elector(b)
    elector_credit(b, E["stake_tos"] * NANO - 1)
    with pytest.raises(lib.TestnetError, match="still frozen"):
        operator(b, moved=True)
    assert not any("enable-elections" in c for c in b["host"].commands)
    assert not any(c.startswith("tosctl config pool") for c in b["host"].commands)


def test_moved_and_standby_exclude_each_other(external):
    b = external
    with pytest.raises(lib.TestnetError, match="exclude each other"):
        operator(b, moved=True, standby=True)
    assert b["host"].commands == []


# ---------------------------------------------------------------- a moved seat's pool in tosctl

POOL_ADD = "tosctl config pool add --name pool-node-1"
# The binding once enable-elections.sh has enabled it.
BINDING = {"wallet": "op-node-1", "pool": "pool-node-1", "enable": True, "status": "idle"}
UNIT = "tos-testnet-elections.service"


def moved_seat(b):
    """A seat moved to this host: the pool, its principal back at the Elector, was
    deployed for the old host's wallet (which its address still derives from) and
    now names this host's wallet as its validator."""
    principal_at_the_elector(b)
    elector_credit(b, E["stake_tos"] * NANO)
    b["host"].pool_derived_from = HOST_WALLET


def left_by_the_earlier_version(b, **binding):
    """What onboard --moved left before it registered a moved seat by address: the
    pool with its owner, the node bound, and an election task that cannot open the
    pool, stopped by the operator before repair."""
    moved_seat(b)
    host = b["host"]
    host.config["pools"]["pool-node-1"] = {"address": b["pool"], "owner": b["owner"]}
    host.config["bindings"]["node-1"] = {**BINDING, **binding}
    host.restarting = False
    wallet_activated(host)
    return host


def wallet_activated(host):
    """An earlier run activated the operator wallet; the commands start afresh."""
    host.tosctl("wallet activate --name op-node-1")
    host.commands.clear()


def configuration_commands(host, since=0):
    return [
        c
        for c in host.commands[since:]
        if c.startswith(("tosctl config", "systemctl stop")) or "enable-elections.sh" in c
    ]


def test_a_moved_seat_registers_its_pool_by_address_alone(external):
    b = external
    moved_seat(b)
    host = b["host"]
    result = operator(b, moved=True)
    # No owner: tosctl would derive another address from it and this host's wallet.
    assert host.config["pools"]["pool-node-1"] == {"address": b["pool"]}
    assert host.config["bindings"]["node-1"] == BINDING
    assert [c for c in host.commands if c.startswith(POOL_ADD)] == [
        f"{POOL_ADD} --address {b['pool']}"
    ]
    assert result["elections_unit"] == "active" and result["owner"] == b["owner"]


def test_a_new_seat_still_registers_its_pool_with_the_owner(external):
    b = external
    coordinator_until_hand_off(b)
    host = b["host"]
    operator(b)
    assert host.config["pools"]["pool-node-1"] == {"address": b["pool"], "owner": b["owner"]}
    assert [c for c in host.commands if c.startswith(POOL_ADD)] == [
        f"{POOL_ADD} --address {b['pool']} --owner {b['owner']}"
    ]


def test_a_moved_seat_rerun_changes_nothing(external):
    b = external
    moved_seat(b)
    host = b["host"]
    operator(b, moved=True)
    config, done = json.loads(json.dumps(host.config)), len(host.commands)
    assert operator(b, moved=True)["elections_unit"] == "active"
    assert host.config == config
    assert configuration_commands(host, done) == []


def test_a_moved_seat_left_registered_with_its_owner_is_repaired(external):
    b = external
    host = left_by_the_earlier_version(b)
    result = operator(b, moved=True)
    assert configuration_commands(host) == [
        "tosctl config bind rm --node node-1",
        "tosctl config pool rm --name pool-node-1",
        f"{POOL_ADD} --address {b['pool']}",
        "tosctl config bind add --node node-1 --wallet op-node-1 --pool pool-node-1",
        "/opt/tos-testnet/scripts/enable-elections.sh --name node-1",
    ]
    assert host.config["pools"] == {"pool-node-1": {"address": b["pool"]}}
    assert host.config["bindings"] == {"node-1": BINDING}
    assert result["elections_unit"] == "active"
    # No wallet or key command: only the configuration and the task changed.
    assert not any(c.startswith(("tosctl wallet", "tosctl key")) for c in host.commands)
    done = len(host.commands)
    operator(b, moved=True)
    assert configuration_commands(host, done) == []


def test_a_task_restarted_during_the_repair_is_started_anew(external, monkeypatch):
    """systemd restarts the failing task every half minute: started while the binding
    is away it runs without this node, and must not pass for a working task."""
    b = external
    host = left_by_the_earlier_version(b)
    real = host.tosctl

    def restarted_meanwhile(arguments, timeout=240):
        out = real(arguments, timeout)
        if arguments.startswith("config pool rm"):
            host.elections_on, host.restarting = True, False
        return out

    monkeypatch.setattr(host, "tosctl", restarted_meanwhile)
    assert operator(b, moved=True)["elections_unit"] == "active"
    assert sum("enable-elections.sh" in c for c in host.commands) == 1
    assert not any(c.startswith("systemctl stop") for c in host.commands)


@pytest.mark.parametrize("stop_after", ["config pool add", "config bind add"])
def test_a_repair_interrupted_under_a_restarted_task_ends_with_elections_enabled(
    external, monkeypatch, stop_after
):
    """systemd restarts the task while the binding is away (it then runs without
    the node), and the repair is interrupted once the pool is registered again. The
    rerun finds nothing left to repair and the unit active: only the configuration
    says that the binding was never enabled."""
    b = external
    host = left_by_the_earlier_version(b)
    real = host.tosctl

    def interrupted(arguments, timeout=240):
        out = real(arguments, timeout)
        if arguments.startswith("config pool rm"):
            host.elections_on, host.restarting = True, False
        if arguments.startswith(stop_after):
            raise KeyboardInterrupt(stop_after)
        return out

    monkeypatch.setattr(host, "tosctl", interrupted)
    with pytest.raises(KeyboardInterrupt):
        operator(b, moved=True)
    monkeypatch.setattr(host, "tosctl", real)
    assert host.elections_on
    assert host.config["bindings"].get("node-1", {}).get("enable") is not True
    if stop_after == "config bind add":
        with pytest.raises(lib.TestnetError, match="--reenable-elections"):
            operator(b, moved=True)
    result = operator(b, moved=True, reenable_elections=stop_after == "config bind add")
    assert result["elections_unit"] == "active"
    assert host.config["bindings"] == {"node-1": BINDING}
    assert sum("enable-elections.sh" in c for c in host.commands) == 1
    done = len(host.commands)
    operator(b, moved=True)
    assert configuration_commands(host, done) == []


@pytest.mark.parametrize("active", [True, False])
def test_existing_disable_requires_explicit_reenable(external, active):
    """Any onboard, not only a repair: a unit that runs proves nothing about the node."""
    b = external
    coordinator_until_hand_off(b)
    host = b["host"]
    operator(b)
    host.config["bindings"]["node-1"]["enable"] = False
    host.elections_on = active
    done = len(host.commands)
    with pytest.raises(lib.TestnetError, match="--reenable-elections"):
        operator(b)
    assert configuration_commands(host, done) == []
    assert host.config["bindings"]["node-1"]["enable"] is False
    operator(b, reenable_elections=True)
    assert configuration_commands(host, done) == [
        "/opt/tos-testnet/scripts/enable-elections.sh --name node-1"
    ]
    assert host.config["bindings"]["node-1"]["enable"] is True


def test_onboarding_fails_while_the_binding_stays_disabled(external, monkeypatch):
    b = external
    coordinator_until_hand_off(b)
    host = b["host"]
    real = host.run

    def run(command, timeout=300):
        out = real(command, timeout)
        if "enable-elections.sh" in command:
            host.config["bindings"]["node-1"]["enable"] = False
        return out

    monkeypatch.setattr(host, "run", run)
    with pytest.raises(lib.TestnetError, match="has elections disabled for node-1"):
        operator(b)


def test_a_binding_tosctl_does_not_remove_is_reported(external, monkeypatch):
    """The binding reads idle in the file, but tosctl refuses: the election task
    opened the pool meanwhile."""
    b = external
    host = left_by_the_earlier_version(b)
    real = host.tosctl

    def refuses(arguments, timeout=240):
        if arguments.startswith("config bind rm"):
            host.commands.append("tosctl " + arguments)
            raise lib.TestnetError("Cannot remove binding for node 'node-1': status is 'draining'")
        return real(arguments, timeout)

    monkeypatch.setattr(host, "tosctl", refuses)
    config = json.loads(json.dumps(host.config))
    with pytest.raises(
        lib.TestnetError, match="tosctl does not remove the binding of node-1.*draining"
    ):
        operator(b, moved=True)
    assert host.config == config
    assert configuration_commands(host) == ["tosctl config bind rm --node node-1"]


@pytest.mark.parametrize("stop_after", ["config bind rm", "config pool rm", "config pool add"])
def test_an_interrupted_repair_resumes(external, monkeypatch, stop_after):
    b = external
    host = left_by_the_earlier_version(b)
    real = host.tosctl

    def interrupted(arguments, timeout=240):
        out = real(arguments, timeout)
        if arguments.startswith(stop_after):
            raise KeyboardInterrupt(stop_after)
        return out

    monkeypatch.setattr(host, "tosctl", interrupted)
    with pytest.raises(KeyboardInterrupt):
        operator(b, moved=True)
    monkeypatch.setattr(host, "tosctl", real)
    assert operator(b, moved=True)["elections_unit"] == "active"
    assert host.config["pools"] == {"pool-node-1": {"address": b["pool"]}}
    assert host.config["bindings"] == {"node-1": BINDING}
    for command in ("config bind rm", "config pool rm", "config pool add", "config bind add"):
        assert sum(c.startswith("tosctl " + command) for c in host.commands) == 1, command


def refused_unchanged(b, message, **extra):
    host = b["host"]
    config = json.loads(json.dumps(host.config))
    state = (host.elections_on, host.restarting)
    sent = list(b["chain"].sent)
    with pytest.raises(lib.TestnetError, match=message):
        operator(b, **extra)
    assert host.config == config
    assert (host.elections_on, host.restarting) == state
    assert configuration_commands(host) == []
    assert b["chain"].sent == sent


def test_the_repair_is_refused_under_a_running_election_task(external):
    b = external
    host = left_by_the_earlier_version(b)
    host.elections_on, host.restarting = True, False
    refused_unchanged(b, f"{UNIT} is running", moved=True)


def test_the_repair_is_refused_while_the_binding_is_not_idle(external):
    b = external
    left_by_the_earlier_version(b, status="participating")
    refused_unchanged(b, "the binding of node-1 is participating, not idle", moved=True)


def test_the_repair_is_refused_for_a_binding_it_did_not_write(external):
    b = external
    host = left_by_the_earlier_version(b)
    host.config["bindings"]["node-1"]["wallet"] = "op-other"
    refused_unchanged(b, "node node-1 is bound on the host as", moved=True)


@pytest.mark.parametrize(
    "entry",
    [
        {"address": HOST_WALLET, "owner": "OWNER"},
        {"address": "POOL", "owner": HOST_WALLET},
        {"address": HOST_WALLET},
        {"owner": "OWNER"},
    ],
)
def test_a_moved_seat_repairs_only_the_entry_the_earlier_version_wrote(external, entry):
    b = external
    host = left_by_the_earlier_version(b)
    named = {"POOL": b["pool"], "OWNER": b["owner"]}
    host.config["pools"]["pool-node-1"] = {k: named.get(v, v) for k, v in entry.items()}
    refused_unchanged(b, "pool-node-1 is configured on the host as", moved=True)


def test_a_new_seat_registered_by_address_alone_is_refused(external):
    b = external
    coordinator_until_hand_off(b)
    b["host"].config["pools"]["pool-node-1"] = {"address": b["pool"]}
    wallet_activated(b["host"])
    refused_unchanged(b, "pool-node-1 is configured on the host as")


def test_a_new_seat_registered_with_its_owner_is_never_removed(external):
    """Without --moved the address and owner entry is the right one: left in place."""
    b = external
    coordinator_until_hand_off(b)
    host = b["host"]
    host.config["pools"]["pool-node-1"] = {"address": b["pool"], "owner": b["owner"]}
    operator(b)
    assert host.config["pools"]["pool-node-1"] == {"address": b["pool"], "owner": b["owner"]}
    assert not any(c.startswith(("tosctl config pool", "systemctl stop")) for c in host.commands)


# With tosctl's derivation check out of the way, the chain read is what ties a moved
# seat's pool to this host: each mismatch refuses before the configuration changes,
# also on a host the earlier version left behind.


def test_a_moved_pool_of_another_validator_wallet_is_refused(external):
    b = external
    host = left_by_the_earlier_version(b)
    expected, host.operator = host.operator, HOST_WALLET
    refused_unchanged(
        b,
        f"validator role is {expected}, not this host's op-node-1 {HOST_WALLET}.*change-validator",
        moved=True,
    )


def test_a_moved_pool_with_another_owner_is_refused(external):
    b = external
    left_by_the_earlier_version(b)
    refused_unchanged(
        b, f"the pool's owner is {b['owner']}, not {HOST_WALLET}", moved=True, owner=HOST_WALLET
    )


def test_a_moved_pool_that_is_not_active_is_refused(external):
    b = external
    left_by_the_earlier_version(b)
    b["chain"].account(b["pool"])["state"] = "uninit"
    refused_unchanged(b, "the pool is uninitialized on this node", moved=True)


def test_a_moved_pool_with_other_code_is_refused(external, tmp_path):
    b = external
    left_by_the_earlier_version(b)
    other = tmp_path / "tos"
    code = other / operator_tool.SINGLE_NOMINATOR_CODE
    code.parent.mkdir(parents=True)
    code.write_text(lib.serialize_boc(lib.Cell(b"\x01", 8, [])).hex())
    refused_unchanged(b, "not the pinned single-nominator code", moved=True, tos_root=other)


class AnswerRpc:
    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def __call__(self, url, rpc_method, /, **params):
        self.calls.append((rpc_method, params))
        return self.answer


def test_the_elector_credit_read_names_the_pool_account():
    pool = "-1:" + "ab" * 32
    rpc = AnswerRpc({"exit_code": 0, "stack": [["num", "0x2a"]]})
    reader = operator_tool.NodeReader("http://local", rpc)
    assert reader.elector_credit(pool) == 42
    method, params = rpc.calls[0]
    assert method == "runGetMethod" and params["address"] == operator_tool.ELECTOR
    assert params["method"] == "compute_returned_stake"
    assert params["stack"] == [["num", str(int("ab" * 32, 16))]]


@pytest.mark.parametrize(
    "answer, message",
    [
        ({"exit_code": 11, "stack": []}, "exited 11"),
        ({"exit_code": 0, "stack": []}, "not one number"),
        ({"exit_code": 0, "stack": [["cell", "x"]]}, "not one number"),
        ({"exit_code": 0, "stack": [["num", "0x1"], ["num", "0x2"]]}, "not one number"),
        ({"exit_code": 0, "stack": [["num", "-1"]]}, "negative"),
    ],
)
def test_an_unreadable_elector_credit_is_refused(answer, message):
    reader = operator_tool.NodeReader("http://local", AnswerRpc(answer))
    with pytest.raises(lib.TestnetError, match=message):
        reader.elector_credit("-1:" + "ab" * 32)


def test_moved_repair_preserves_enabled_binding(external):
    host = left_by_the_earlier_version(external)
    host.repair_moved = True
    operator(external, moved=True)
    commands = configuration_commands(host)
    assert commands[0] == (
        "tosctl config pool repair-moved --name pool-node-1 --node node-1 --wallet op-node-1"
        f" --address {external['pool']} --owner {external['owner']}"
    )
    assert not any(" rm " in c or " add " in c for c in commands)
    assert host.config["bindings"] == {"node-1": BINDING}
    assert host.config["pools"] == {"pool-node-1": {"address": external["pool"]}}
    done = len(host.commands)
    operator(external, moved=True)
    assert not configuration_commands(host, done)


def test_moved_repair_refusal_never_falls_back_to_delete(external):
    host = left_by_the_earlier_version(external)
    host.repair_moved = "refuse"
    with pytest.raises(lib.TestnetError, match="binding changed"):
        operator(external, moved=True)
    assert not any(" rm " in c for c in configuration_commands(host))
    assert host.config["pools"]["pool-node-1"]["owner"] == external["owner"]


@pytest.mark.parametrize("unit", ["activating", "deactivating", "reloading", "unknown", ""])
@pytest.mark.parametrize("modern", [True, False])
def test_moved_repair_requires_confirmed_stopped_unit(external, monkeypatch, unit, modern):
    host = left_by_the_earlier_version(external)
    host.repair_moved = modern
    run = host.run

    def transitional(command, *args, **kwargs):
        if command.startswith(f"systemctl is-active {UNIT}"):
            return unit + "\n"
        return run(command, *args, **kwargs)

    monkeypatch.setattr(host, "run", transitional)
    refused_unchanged(external, "not confirmed stopped", moved=True)


@pytest.mark.parametrize("key", ["status", "enable", "both"])
def test_moved_repair_accepts_explicit_defaults(external, monkeypatch, key):
    host = left_by_the_earlier_version(external)
    host.repair_moved = True
    binding = host.config["bindings"]["node-1"]
    for field in ("status", "enable"):
        if key in (field, "both"):
            del binding[field]
    real = host.tosctl

    def serialize(arguments, timeout=240):
        out = real(arguments, timeout)
        if arguments.startswith("config pool repair-moved"):
            binding.setdefault("status", "idle")
            binding.setdefault("enable", False)
        return out

    monkeypatch.setattr(host, "tosctl", serialize)
    assert operator(external, moved=True, reenable_elections=True)["elections_unit"] == "active"


@pytest.mark.parametrize("change", [{"enable": True}, {"status": "draining"}, {"wallet": "other"}])
def test_direct_binding_refused_before_pool_write(external, change):
    coordinator_until_hand_off(external)
    host = external["host"]
    wallet_activated(host)
    host.config["bindings"]["node-1"] = {"wallet": "op-node-1", **change}
    refused_unchanged(external, "direct binding", reenable_elections=True)


@pytest.mark.parametrize("refuse", [True, False])
def test_direct_binding_checked_before_pool_write(external, monkeypatch, refuse):
    coordinator_until_hand_off(external)
    host = external["host"]
    wallet_activated(host)
    host.config["bindings"]["node-1"] = {"wallet": "op-node-1"}
    real = host.tosctl
    calls = []

    def checked(arguments, timeout=240):
        if arguments == "config bind --help":
            return "add ls rm attach-pool"
        if arguments.startswith("config bind attach-pool"):
            calls.append(arguments)
            assert not host.config["pools"]
            if refuse:
                raise lib.TestnetError("outstanding stake")
            host.config["pools"]["pool-node-1"] = {
                "address": external["pool"],
                "owner": external["owner"],
            }
            host.config["bindings"]["node-1"] = {**BINDING, "enable": False}
            return ""
        return real(arguments, timeout)

    monkeypatch.setattr(host, "tosctl", checked)
    if refuse:
        refused_unchanged(external, "outstanding stake", reenable_elections=True)
    else:
        assert operator(external, reenable_elections=True)["elections_unit"] == "active"
        operator(external)
    assert calls == [
        "config bind attach-pool --node node-1 --wallet op-node-1 --pool pool-node-1"
        f" --address {external['pool']} --owner {external['owner']}"
    ]


def test_disable_during_custody_check_survives_onboarding(external, monkeypatch):
    coordinator_until_hand_off(external)
    operator(external)
    host = external["host"]
    check = operator_tool.vh.check_custody

    def disable(*args):
        check(*args)
        host.config["bindings"]["node-1"]["enable"] = False

    monkeypatch.setattr(operator_tool.vh, "check_custody", disable)
    with pytest.raises(lib.TestnetError, match="--reenable-elections"):
        operator(external)
    assert host.config["bindings"]["node-1"]["enable"] is False


def test_fresh_local_binding_waits_for_custody(external, monkeypatch):
    coordinator_until_hand_off(external)
    host = external["host"]
    check = operator_tool.vh.check_custody

    def interrupted(*args):
        check(*args)
        assert "pool-node-1" in host.config["pools"]
        assert "node-1" not in host.config["bindings"]
        raise KeyboardInterrupt

    monkeypatch.setattr(operator_tool.vh, "check_custody", interrupted)
    with pytest.raises(KeyboardInterrupt):
        operator(external)
    monkeypatch.setattr(operator_tool.vh, "check_custody", check)
    operator(external)
    assert host.config["bindings"]["node-1"]["enable"] is True


@pytest.mark.parametrize("change", ["pool", "binding"])
def test_registration_changed_during_custody_refuses_activation(external, monkeypatch, change):
    coordinator_until_hand_off(external)
    host = external["host"]
    check = operator_tool.vh.check_custody

    def edit(*args):
        check(*args)
        if change == "pool":
            host.config["pools"]["pool-node-1"]["address"] = external["owner"]
        else:
            host.config["bindings"]["node-1"] = dict(BINDING)

    monkeypatch.setattr(operator_tool.vh, "check_custody", edit)
    with pytest.raises(lib.TestnetError, match="changed during onboarding"):
        operator(external)
    assert not any("enable-elections.sh" in c for c in host.commands)
