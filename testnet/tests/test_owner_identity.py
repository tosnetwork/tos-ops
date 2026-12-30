"""Before anything is paid to an offline owner's wallet, the owner's own tool must
derive the wallet's address from the identity file's keys (`check-identity`): what
the tool's answer must be, every path by which value reaches such a wallet, and
that a refusal leaves nothing signed, sent or recorded."""

import json
import os
import subprocess
from pathlib import Path

import pytest
import test_owner_seats as seats
import testnet_lib as lib
import testnet_owner as towner
from offline_owner import NAMESPACE, OWNER, SEAT, seat, stand_in  # noqa: F401 (seat is a fixture)
from test_elections import (  # noqa: F401 (the fixtures)
    boarding,
    elections,
    pinned_tos,
)
from test_owner_onboarding import (
    AMOUNTS,
    DEPLOY,
    PRINCIPAL,
    no_host,
    onboarded,
    operator_is_ready,
    second_unit,
    ssh,
)
from test_owner_seats import ceremony  # noqa: F401 (a fixture)

NANO = 10**9
ops = elections.ops
OTHER = "0:" + "ab" * 32
OTHER_POOL = "-1:" + "5e" * 32
REPORT = {
    "report": "tos-owner-identity-check-v1",
    "result": "ok",
    "schema": "tos-quantum-self-pay-identity-v2",
    "wallet_version": 2,
    "algorithm": "ML-DSA-87",
    "rescue_algorithm": "SLH-DSA-SHA2-128s",
    "global_id": 2,
    "namespace": "42" * 32,
    "workchain": 0,
    "wallet_id": 49,
    "derived_address": "0:" + "aa" * 32,
    "stated_address": "0:" + "aa" * 32,
    "primary_key_sha256": "64" * 32,
    "rescue_key_sha256": "0d" * 32,
    "initial_authority": True,
    "current_authority": {
        "primary_key_sha256": "64" * 32,
        "rescue_key_sha256": "0d" * 32,
        "policy": 1,
    },
    "candidate": False,
    "pools": [
        {"name": "main", "initial_operator": "-1:" + "0a" * 32, "address": "-1:" + "2b" * 32}
    ],
}


def line(**changes) -> bytes:
    return (json.dumps(dict(REPORT, **changes), separators=(",", ":")) + "\n").encode()


def ended(status: int, stdout: bytes = b"", stderr: bytes = b"") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(["tosctl"], status, stdout, stderr)


# ---------------------------------------------------------------- the tool's answer


def test_the_report_of_an_accepted_identity_is_read_field_for_field():
    assert towner.read_identity_check(ended(0, line())) == REPORT
    assert tuple(REPORT) == towner.IDENTITY_REPORT_FIELDS
    # No pool, and a file that records a change of the keys: reported as they are.
    changed = towner.read_identity_check(ended(0, line(pools=[], candidate=True)))
    assert changed["pools"] == [] and changed["candidate"] is True


def without(*keys) -> bytes:
    report = {k: v for k, v in REPORT.items() if k not in keys}
    return (json.dumps(report) + "\n").encode()


def reordered() -> bytes:
    report = dict(REPORT)
    report["schema"] = report.pop("schema")
    return (json.dumps(report) + "\n").encode()


NOT_A_REPORT = {
    "status 3": (ended(3, b"", b"command failed: states X but gives Y\n"), "exit status 3"),
    "status 3 with a report": (ended(3, line()), "exit status 3"),
    "status 1": (ended(1, b"", b"command failed: is refused: empty\n"), r"exit status 1\): \"comm"),
    "status 1 with a report": (ended(1, line()), "exit status 1"),
    "usage": (ended(2, b"", b"error: unexpected argument\n"), "exit status 2"),
    "a panic": (ended(101, line()), "exit status 101"),
    "a signal": (ended(-9), "ended by signal 9"),
    "nothing printed": (ended(0), "printed 0 lines"),
    "an empty line": (ended(0, b"\n"), "printed 1 lines"),
    "no end of line": (ended(0, line()[:-1]), "printed 1 lines"),
    "two lines": (ended(0, line() + b"more\n"), "printed 2 lines"),
    "the report twice": (ended(0, line() + line()), "printed 2 lines"),
    "a line before": (ended(0, b"note\n" + line()), "printed 2 lines"),
    "not UTF-8": (ended(0, b"\xff\xfe\n"), "not UTF-8"),
    "not JSON": (ended(0, b"ok\n"), "not JSON"),
    "NaN": (ended(0, line()[:-2] + b',"more":NaN}\n'), "not JSON"),
    "a key twice": (ended(0, line()[:-2] + b',"result":"ok"}\n'), "each key once"),
    "a list": (ended(0, b"[]\n"), "not a JSON object"),
    "another format": (ended(0, line(report="tos-owner-identity-check-v2")), "is the report"),
    "no format": (ended(0, without("report")), "is the report None"),
    "another result": (ended(0, line(result="refused")), "with the result 'refused'"),
    "an unknown field": (ended(0, line(warning="read me")), r"unknown \['warning'\]"),
    "a missing field": (ended(0, without("candidate")), r"missing \['candidate'\]"),
    "another order": (ended(0, reordered()), "in their order"),
    "a flag for a number": (ended(0, line(global_id=True)), "field global_id"),
    "a number for a flag": (ended(0, line(candidate=0)), "field candidate"),
    "an object for a flag": (ended(0, line(candidate={"policy": 2})), "field candidate"),
    "a flag for the workchain": (ended(0, line(workchain=False)), "field workchain"),
    "capitals in an address": (ended(0, line(derived_address="0:" + "AA" * 32)), "derived_addr"),
    "a short namespace": (ended(0, line(namespace="42")), "field namespace"),
    "a pool with a field more": (
        ended(0, line(pools=[dict(REPORT["pools"][0], note="x")])),
        "field pools",
    ),
    "a pool that is no object": (ended(0, line(pools=["main"])), "field pools"),
    "an authority without its policy": (
        ended(0, line(current_authority={"primary_key_sha256": "64" * 32})),
        "field current_authority",
    ),
}


@pytest.mark.parametrize("case", sorted(NOT_A_REPORT))
def test_anything_but_the_one_line_of_the_report_is_a_refusal(case):
    done, message = NOT_A_REPORT[case]
    with pytest.raises(ops.OperationRefused, match=message) as caught:
        towner.read_identity_check(done)
    assert "check-identity" in str(caught.value)


def test_the_tools_reason_is_repeated_escaped_and_cut():
    stderr = 'command failed: \x1b[31mred\x1b[0m \u202e caf\u00e9 "q"\nsecond line\n'.encode()
    with pytest.raises(ops.OperationRefused) as caught:
        towner.read_identity_check(ended(1, b"", stderr))
    text = str(caught.value)
    assert text.isascii() and "\x1b" not in text and "second line" not in text
    assert r"\u001b[31mred" in text and r"\u202e" in text and r"\"q\"" in text
    with pytest.raises(ops.OperationRefused) as caught:
        towner.read_identity_check(ended(1, b"", b"x" * 5000))
    assert len(str(caught.value)) < 100 + towner.TOOL_REASON_CHARS + 100
    # Also what a tool printed with status 0 that is no report.
    with pytest.raises(ops.OperationRefused) as caught:
        towner.read_identity_check(ended(0, b"\x1b]0;title\x07\n"))
    assert "\x1b" not in str(caught.value) and "\x07" not in str(caught.value)


# ---------------------------------------------------------------- the run of the tool


def scripted(root: Path, **state) -> tuple[Path, Path]:
    path = root / "state.json"
    path.write_text(json.dumps(state))
    return stand_in(root / "tosctl", path), path


def a_tool(tmp_path, monkeypatch, **state):
    identity = tmp_path / "wallet-identity.json"
    identity.write_text(json.dumps(seats.walk_identity()))
    executable, path = scripted(tmp_path, pools={seats.SEAT: seats.WALK_POOL}, **state)
    general = tmp_path / "general.json"
    monkeypatch.setenv("VAULT_URL", "file:///nowhere?master_key=never")
    monkeypatch.setenv("CONFIG_PATH", "/nowhere")
    tool = towner.Tool(executable, identity, tmp_path / "owner-online.json", tosctl_config=general)
    return tool, path


def test_the_check_runs_the_tool_on_the_identity_file_alone(tmp_path, monkeypatch):
    tool, state = a_tool(tmp_path, monkeypatch)
    given = []

    def run(command, **options):
        given.append(options)
        return subprocess.run(command, **options)

    tool.runner = run
    report = towner.read_identity_check(tool.check_identity())
    assert report["derived_address"] == report["stated_address"] == seats.WALK_OWNER
    (call,) = json.loads(state.read_text())["checks"]
    assert call["argv"] == ["wallet", "owner", "check-identity", "--quantum-identity"] + [
        str(tool.identity)
    ]
    # No vault, and not even the place of the tool's general configuration; nothing
    # to read from, nothing to inherit, and a time by which it must have answered.
    (options,) = given
    assert set(options["env"]) <= {"PATH", "HOME", "LANG", "TMPDIR"} and "PATH" in options["env"]
    assert not {"VAULT_URL", "CONFIG_PATH"} & set(call["env"])
    assert options["stdin"] == subprocess.DEVNULL and "pass_fds" not in options
    assert options["timeout"] == towner.IDENTITY_CHECK_TIMEOUT == 60
    assert json.loads(state.read_text())["calls"] == []


def test_a_tool_that_does_not_answer_is_ended_and_counts_as_a_refusal(tmp_path, monkeypatch):
    tool, state = a_tool(tmp_path, monkeypatch, identity_check={"delay": 30})
    monkeypatch.setattr(towner, "IDENTITY_CHECK_TIMEOUT", 1)
    with pytest.raises(ops.OperationRefused, match=r"did not answer within 1 s \(check-identity\)"):
        tool.check_identity()


def test_a_tool_that_cannot_be_run_is_a_refusal(tmp_path, monkeypatch):
    tool, _ = a_tool(tmp_path, monkeypatch)
    tool.executable.chmod(0o600)
    with pytest.raises(ops.OperationRefused, match="the owner's tool cannot be run"):
        tool.check_identity()
    tool.executable.unlink()
    with pytest.raises(ops.OperationRefused, match="the owner's tool cannot be run"):
        tool.check_identity()
    with pytest.raises(ops.OperationRefused, match="is not a file"):
        tool.sha256()


# ---------------------------------------------------------------- what the answer must say

# How the stand-in is told to answer, and the refusal: what the tool refuses, what
# it prints that is no report, and each field that is not what this side records.
REFUSALS = {
    "status 3": (
        {"derived": OTHER},
        rf"birth keys give \(check-identity, exit status 3\).*{OTHER}",
    ),
    "status 1": (
        {"exit": 1, "stderr": "command failed: is refused: invalid PRIMARY key hex"},
        r"refuses the identity file \(check-identity, exit status 1\).*invalid PRIMARY key hex",
    ),
    "status 1 with a report": (
        {"exit": 1, "stdout": line().decode()},
        r"refuses the identity file \(check-identity, exit status 1\)",
    ),
    "a panic": ({"exit": 101, "stderr": "thread panicked"}, "exit status 101"),
    "a signal": ({"signal": "SIGKILL"}, "ended by signal 9"),
    "not JSON": ({"stdout": "derived\n"}, "its line is not JSON"),
    "nothing": ({"stdout": ""}, "printed 0 lines"),
    "a second line": ({"more": "warning: read me\n"}, "printed 2 lines"),
    "another format": ({"line": {"report": "tos-owner-identity-check-v2"}}, "is the report"),
    "another result": ({"line": {"result": "mismatch"}}, "with the result 'mismatch'"),
    "an unknown field": ({"line": {"warning": "read me"}}, r"unknown \['warning'\]"),
    "a missing field": ({"drop": ["rescue_key_sha256"]}, r"missing \['rescue_key_sha256'\]"),
    "another derived address": ({"line": {"derived_address": OTHER}}, "the derived_address"),
    "another stated address": ({"line": {"stated_address": OTHER}}, "the stated_address"),
    "another namespace": ({"line": {"namespace": "00" * 31 + "01"}}, "the namespace"),
    "another network": ({"line": {"global_id": 3}}, "the global_id 3, not 2"),
    "a flag for the network": ({"line": {"global_id": True}}, "field global_id"),
    "another workchain": ({"line": {"workchain": -1}}, "the workchain -1, not 0"),
    "another format of the file": (
        {"line": {"schema": "tos-quantum-self-pay-identity-v3"}},
        "the schema",
    ),
    "another wallet version": ({"line": {"wallet_version": 3}}, "the wallet_version 3, not 2"),
    "no pool": ({"line": {"pools": []}}, r"the pools \[\], not"),
    "another pool address": (
        {"line": {"pools": [{"name": "@", "initial_operator": "@", "address": OTHER_POOL}]}},
        rf"the pools .*{OTHER_POOL}.*, not",
    ),
    "another pool name": (
        {"line": {"pools": [{"name": "other", "initial_operator": "@", "address": "@"}]}},
        "the pools .*other.*, not",
    ),
    "another operator": (
        {"line": {"pools": [{"name": "@", "initial_operator": OTHER_POOL, "address": "@"}]}},
        rf"the pools .*{OTHER_POOL}.*, not",
    ),
    "a second pool": (
        {"line": {"pools": [{"name": "@", "initial_operator": "@", "address": "@"}] * 2}},
        "the pools .*, not",
    ),
}
# What only a wallet that is paid for the first time must not show.
NEVER_USED = {
    "a changed authority": ({"line": {"initial_authority": False}}, "the initial_authority false"),
    "a pending change": ({"line": {"candidate": True}}, "the candidate true, not false"),
}
SOME = ("status 3", "status 1", "not JSON", "another derived address", "another pool address")


def answer(told: dict, name: str, operator: str, pool: str) -> dict:
    """`told` with the pool of this seat where a case leaves a field as it is."""
    told = json.loads(json.dumps(told))
    for entry in (told.get("line") or {}).get("pools") or []:
        for key, own in (("name", name), ("initial_operator", operator), ("address", pool)):
            if entry[key] == "@":
                entry[key] = own
    return told


def tell(s, told: dict) -> None:
    told = answer(told, SEAT, s.operator, s.pool)
    s.edit(lambda state: state.update(identity_check=told))


@pytest.fixture
def s(seat, monkeypatch):  # noqa: F811
    """The seat with an offline owner, counting what a key held here signs."""
    seat.signatures = []
    signing = elections.sign_wallet_v3

    def sign(args, global_id, key, *rest, **kwargs):
        seat.signatures.append(Path(key).name)
        return signing(args, global_id, key, *rest, **kwargs)

    monkeypatch.setattr(elections, "sign_wallet_v3", sign)
    return seat


def nothing_done(s, call, message) -> str:
    """`call` is refused with `message`: no key held here signed, nothing was sent,
    the journal is as it was, and nothing more counts as established."""
    before = (list(s.chain.sent), s.journal_files(), s.identity_checks(), list(s.signatures))
    orders = s.calls()
    with pytest.raises(lib.TestnetError, match=message) as caught:
        call()
    assert not isinstance(caught.value, towner.OwnerWaiting), caught.value
    assert (list(s.chain.sent), s.journal_files(), s.identity_checks(), s.signatures) == before
    # Nor was the tool asked for an order.
    assert s.calls() == orders
    return str(caught.value)


# ---------------------------------------------------------------- registration


@pytest.mark.parametrize("case", sorted({**REFUSALS, **NEVER_USED}))
def test_registration_refuses_an_identity_the_tool_does_not_derive(ceremony, pinned_tos, case):  # noqa: F811
    told, message = {**REFUSALS, **NEVER_USED}[case]
    told = answer(told, seats.SEAT, seats.WALK_OPERATOR, seats.WALK_POOL)
    tool = seats.owner_tool(ceremony, pinned_tos, **told)
    files = seats.files_of(ceremony)
    with pytest.raises(lib.TestnetError, match=message) as caught:
        elections.stake_pool(seats.pool_args(ceremony, pinned_tos, owner_tosctl=tool), 2)
    assert "nothing was signed, sent or recorded" in str(caught.value)
    # No seat, no wallet record, and nothing that counts as established.
    assert seats.files_of(ceremony) == files and seats.CHECKS not in files
    assert seats.tool_checks(ceremony) == 1
    # The same identity, once the tool derives it, is recorded as before.
    elections.stake_pool(seats.pool_args(ceremony, pinned_tos), 2)
    seats.registered(ceremony)
    assert len(seats.identity_checks(ceremony)) == 1


def test_registration_needs_the_tool_and_runs_the_one_it_is_given(ceremony, pinned_tos):  # noqa: F811
    files = seats.files_of(ceremony)
    for tool, message in (
        (None, "needs the owner's tool, which derives"),
        ("", "needs the owner's tool, which derives"),
        (str(ceremony.parent / "no-tool"), "is not a file"),
    ):
        with pytest.raises(lib.TestnetError, match=message):
            elections.stake_pool(seats.pool_args(ceremony, pinned_tos, owner_tosctl=tool), 2)
        assert seats.files_of(ceremony) == files
    assert seats.tool_checks(ceremony) == 0


def test_a_rerun_of_a_registration_asks_the_tool_again_and_records_once(ceremony, pinned_tos):  # noqa: F811
    elections.stake_pool(seats.pool_args(ceremony, pinned_tos), 2)
    elections.stake_pool(seats.pool_args(ceremony, pinned_tos), 2)
    assert seats.tool_checks(ceremony) == 2 and len(seats.identity_checks(ceremony)) == 1
    assert elections.owner_identity_unestablished(ceremony, seats.SEAT) is None
    # A rerun on which the tool no longer derives the address changes nothing, and
    # what was established for the unchanged file stays.
    files = seats.files_of(ceremony)
    tool = seats.owner_tool(ceremony, pinned_tos, derived=OTHER)
    with pytest.raises(lib.TestnetError, match="exit status 3"):
        elections.stake_pool(seats.pool_args(ceremony, pinned_tos, owner_tosctl=tool), 2)
    assert seats.files_of(ceremony) == files


# ---------------------------------------------------------------- what is established, read only


def rewritten(path: Path, **changes) -> None:
    path.write_text(json.dumps(dict(json.loads(path.read_text()), **changes)))


def test_what_was_established_holds_for_the_file_and_the_record_as_they_were(s):
    unestablished = elections.owner_identity_unestablished
    assert unestablished(s.ceremony, SEAT) is None
    (check,) = s.identity_checks()
    assert check["report"]["derived_address"] == OWNER and check["pool"] == s.pool
    asked = s.tool_checks()
    original = s.identity.read_text()
    # A file with another content, also one this side's own checks accept: the
    # wallet id enters the address, which only the tool can tell.
    rewritten(s.identity, wallet_id=43)
    elections.seat_owner(s.ceremony, SEAT)
    assert "holds no check of node-1's owner wallet identity as it is now" in unestablished(
        s.ceremony, SEAT
    )
    s.identity.write_text(original + "\n")
    assert unestablished(s.ceremony, SEAT) is not None
    s.identity.write_text(original)
    assert unestablished(s.ceremony, SEAT) is None
    # A record that changed: another pool, operator, owner or owner wallet.
    pools = s.ceremony / "pools.json"
    recorded = pools.read_text()
    for key, value in (("pool", OTHER_POOL), ("operator", OTHER_POOL), ("owner", OTHER)):
        entry = dict(json.loads(recorded)[SEAT], **{key: value})
        pools.write_text(json.dumps({SEAT: entry}))
        assert unestablished(s.ceremony, SEAT) is not None, key
    pools.write_text(recorded)
    # A line that is not of this seat, or whose report derives another address.
    checks = s.ceremony / elections.OWNER_IDENTITY_CHECKS_FILE
    for change in (
        {"seat": "other"},
        {"report": dict(check["report"], derived_address=OTHER)},
        {"report": dict(check["report"], stated_address=OTHER)},
    ):
        checks.write_text(json.dumps(dict(check, **change)) + "\n")
        assert unestablished(s.ceremony, SEAT) is not None, change
    checks.unlink()
    assert unestablished(s.ceremony, SEAT) is not None
    checks.write_text("not a line\n")
    assert unestablished(s.ceremony, SEAT) is not None
    # None of this ran the tool.
    assert s.tool_checks() == asked
    # A seat whose owner key is held here has nothing to establish.
    assert "has no offline owner" in unestablished(s.ceremony, "other")


# ---------------------------------------------------------------- the first funding


def fund_owner_alone(s):
    """fund-owner- as the onboarding reaches it, without the check at its entry."""
    steps = elections.journal_steps(s.ops, SEAT)
    return elections.fund_owner(
        s.args, s.ops, 2, SEAT, OWNER, [], AMOUNTS, steps, "quantum-offline"
    )


FIRST_FUNDING = {"onboard": ssh, "onboard --no-host": no_host, "fund-owner alone": fund_owner_alone}


@pytest.mark.parametrize("case", sorted({**REFUSALS, **NEVER_USED}))
def test_nothing_is_paid_to_an_owner_whose_address_the_tool_does_not_derive(s, case):
    """Not the owner's money and not the operator's fee money: the bootstrap wallet
    signs nothing for the seat."""
    told, message = {**REFUSALS, **NEVER_USED}[case]
    tell(s, told)
    asked = s.tool_checks()
    nothing_done(s, lambda: ssh(s), message)
    assert s.tool_checks() == asked + 1
    assert not any(step in s.states() for step in (f"fund-op-{SEAT}", f"fund-owner-{SEAT}"))


@pytest.mark.parametrize("command", sorted(FIRST_FUNDING))
@pytest.mark.parametrize("case", SOME + tuple(NEVER_USED))
def test_every_way_to_the_first_funding_asks_the_tool_first(s, command, case):
    told, message = {**REFUSALS, **NEVER_USED}[case]
    tell(s, told)
    nothing_done(s, lambda: FIRST_FUNDING[command](s), message)
    assert f"fund-owner-{SEAT}" not in s.states()


@pytest.mark.parametrize("command", sorted(FIRST_FUNDING))
def test_the_first_funding_needs_the_tool(s, command):
    given = s.args.owner_tosctl
    s.args.owner_tosctl = None
    nothing_done(s, lambda: FIRST_FUNDING[command](s), "needs the owner's tool")
    s.args.owner_tosctl = str(s.ceremony.parent / "no-tool")
    text = nothing_done(s, lambda: FIRST_FUNDING[command](s), "is not a file")
    assert "the wallet's address is not established" in text
    s.args.owner_tosctl = given
    Path(given).chmod(0o600)
    nothing_done(s, lambda: FIRST_FUNDING[command](s), "the owner's tool cannot be run")


def test_a_tool_that_hangs_before_the_first_funding_pays_nothing(s, monkeypatch):
    monkeypatch.setattr(towner, "IDENTITY_CHECK_TIMEOUT", 1)
    tell(s, {"delay": 30})
    nothing_done(s, lambda: ssh(s), r"did not answer within 1 s \(check-identity\)")


def test_a_file_or_a_tool_changed_while_it_was_checked_is_refused(s, monkeypatch):
    run = s.runner

    def swap_the_file(command, **options):
        done = run(command, **options)
        s.identity.write_text(s.identity.read_text() + " ")
        return done

    monkeypatch.setattr(s, "runner", swap_the_file)
    nothing_done(s, lambda: ssh(s), "changed while the identity was checked")
    monkeypatch.setattr(s, "runner", run)

    def swap_the_tool(command, **options):
        done = run(command, **options)
        Path(s.executable).write_text(Path(s.executable).read_text() + "# another build\n")
        return done

    monkeypatch.setattr(s, "runner", swap_the_tool)
    nothing_done(s, lambda: ssh(s), "changed while the identity was checked")


def test_an_identity_the_tool_derives_is_funded_as_before(s):
    asked = s.tool_checks()
    with pytest.raises(towner.OwnerWaiting, match=f"{PRINCIPAL} waits for the owner's signature"):
        ssh(s)
    assert s.states()[f"fund-owner-{SEAT}"] == "settled"
    # Asked at the entry and again right before the bootstrap wallet signs for the
    # owner; recorded once, with the line of the registration.
    assert s.tool_checks() == asked + 2 and len(s.identity_checks()) == 1
    # Once the owner is paid, a run asks the tool for orders only.
    s.sign(PRINCIPAL)
    ssh(s)
    assert s.tool_checks() == asked + 2


@pytest.mark.parametrize("command", sorted(FIRST_FUNDING))
def test_files_swapped_after_registration_are_not_funded(s, command):
    """The address and everything this side reads stay; the keys behind it do not."""
    rewritten(s.identity, wallet_id=43)
    tell(s, {"derived": OTHER})
    text = nothing_done(s, lambda: FIRST_FUNDING[command](s), "exit status 3")
    assert OTHER in text and f"fund-owner-{SEAT}" not in s.states()


def test_the_bootstrap_wallet_pays_no_typed_address_of_an_unestablished_owner(s):
    """`fund` signs for any address a person types. An offline owner's is paid only
    while it is established for the identity file as it is, and no tool is run."""

    def fund(to=OWNER, dry_run=False, label="extra"):
        fields = dict(to=to, amount="1", label=label, op_id=None, dry_run=dry_run)
        return elections.fund(
            elections.argparse.Namespace(**dict(vars(s.args), **fields)), s.ops, 2
        )

    asked = s.tool_checks()
    fund()
    assert s.states()["extra"] == "settled" and s.signatures == ["main-wallet.pk"]
    rewritten(s.identity, wallet_id=43)
    for dry_run in (False, True):
        text = nothing_done(
            s,
            lambda: fund(dry_run=dry_run, label="more"),
            "is node-1's offline owner and is not",
        )
        assert "holds no check of node-1's owner wallet identity as it is now" in text
    (s.ceremony / elections.OWNER_IDENTITY_CHECKS_FILE).unlink()
    nothing_done(s, lambda: fund(label="more"), "is node-1's offline owner and is not paid")
    # A step that is settled is read, not paid again.
    assert fund()["state"] == "settled" and s.signatures == ["main-wallet.pk"]
    assert s.tool_checks() == asked
    # Any other address is none of this.
    fund(to=OTHER, label="another")
    assert s.states()["another"] == "settled"


# ---------------------------------------------------------------- later payments and orders


def paid_and_waiting(s):
    """The owner is paid and its first order waits for the signature."""
    with pytest.raises(towner.OwnerWaiting):
        ssh(s)
    assert s.states()[f"fund-owner-{SEAT}"] == "settled"


@pytest.mark.parametrize("case", SOME)
def test_the_second_payment_asks_the_tool_again(s, case):
    onboarded(s)
    told, message = REFUSALS[case]
    tell(s, told)
    asked = s.tool_checks()
    nothing_done(s, lambda: second_unit(s), message)
    assert s.tool_checks() == asked + 1 and f"fund-second-{SEAT}" not in s.states()


def test_an_owner_that_changed_its_keys_is_still_paid_and_still_orders(s):
    """The address of a wallet stays when its owner changes the keys: what only a
    never-used wallet must show is not asked of a later payment or order."""
    onboarded(s)
    rewritten(s.identity, current={"policy": 2}, candidate={"policy": 1})
    tell(s, {"line": {"initial_authority": False, "candidate": True}})
    assert elections.owner_identity_unestablished(s.ceremony, SEAT) is not None
    with pytest.raises(towner.OwnerWaiting, match="waits for the owner's signature"):
        second_unit(s)
    assert s.states()[f"fund-second-{SEAT}"] == "settled"
    # The rewritten file is the one that counts as established now.
    assert elections.owner_identity_unestablished(s.ceremony, SEAT) is None
    assert s.identity_checks()[-1]["report"]["candidate"] is True


def test_a_seat_whose_owner_is_not_established_does_not_count_as_standing(s):
    onboarded(s)
    args = elections.argparse.Namespace(**vars(s.args))
    unit = AMOUNTS["principal"]

    def standing() -> int:
        return elections.seats_that_can_stand(args, s.ops, unit, s.chain.now + 10**6)

    asked = s.tool_checks()
    assert standing() == 1
    rewritten(s.identity, wallet_id=43)
    assert standing() == 0
    rewritten(s.identity, wallet_id=42)
    assert standing() == 1
    (s.ceremony / elections.OWNER_IDENTITY_CHECKS_FILE).unlink()
    assert standing() == 0
    # Counting reads; it never runs the tool.
    assert s.tool_checks() == asked


def test_a_look_at_what_is_out_is_not_held_up(s):
    """What became of a message that is out is read and recorded whatever the
    identity file says now."""
    operator_is_ready(s)
    with pytest.raises(towner.OwnerWaiting, match=f"{DEPLOY} waits for the owner's signature"):
        no_host(s)
    s.sign(DEPLOY)
    s.land(DEPLOY)
    rewritten(s.identity, wallet_id=43)
    tell(s, {"derived": OTHER})
    with pytest.raises(lib.TestnetError, match="exit status 3"):
        no_host(s)
    assert s.states()[DEPLOY] == "settled"


# ---------------------------------------------------------------- the one guard

ACTIVE = "0:" + "7c" * 32
SCRIPTS = Path(elections.__file__).resolve().parent


def typed_fund(s, to=OWNER, dry_run=False, label="extra", **fields):
    """`fund`, which signs with the bootstrap key for any address a person types."""
    given = dict(to=to, amount="1", label=label, op_id=None, dry_run=dry_run)
    given.update(fields)
    return elections.fund(elections.argparse.Namespace(**dict(vars(s.args), **given)), s.ops, 2)


def owner_order(s):
    """An order of the owner's own wallet, asked of its tool (owner-fund)."""
    fields = dict(
        id="transfer-1",
        new=True,
        to=ACTIVE,
        to_wallet=None,
        to_fee_wallet=False,
        amount="5",
        purpose="a test",
        dry_run=False,
    )
    return elections.owner_fund(
        elections.argparse.Namespace(**dict(vars(s.args), **fields)), s.ops, 2
    )


def resubmit(s, op_id):
    args = elections.argparse.Namespace(**dict(vars(s.args), command="resubmit", id=op_id))
    return elections.manual(args, s.ops)


def signed_and_not_sent(s, monkeypatch, to, label):
    """A funding message of the bootstrap wallet that was signed while its
    destination passed and never went out: the run stopped right after signing."""

    def stop(op_id, point):
        if (op_id, point) == (label, "signed"):
            raise KeyboardInterrupt(f"{op_id}:{point}")

    monkeypatch.setattr(ops, "crash_point", stop)
    with pytest.raises(KeyboardInterrupt):
        typed_fund(s, to=to, label=label)
    monkeypatch.setattr(ops, "crash_point", lambda op_id, point: None)
    assert s.states()[label] == "signed" and s.chain.sent == []


def checks_file(s) -> Path:
    return s.ceremony / elections.OWNER_IDENTITY_CHECKS_FILE


def no_record(s):
    checks_file(s).unlink()


def a_record_of_another_file(s):
    rewritten(s.identity, wallet_id=43)


def a_record_without_first_payment_terms(s):
    """The file as it is now was checked for a later use only: its line shows a
    wallet whose keys are being changed."""
    (check,) = s.identity_checks()
    later = dict(check["report"], initial_authority=False, candidate=True)
    checks_file(s).write_text(json.dumps(dict(check, report=later), sort_keys=True) + "\n")


# What the record can be when the owner's address does not count as established.
UNESTABLISHED = {
    "no record": (no_record, "holds no check of node-1's owner wallet identity as it is now"),
    "a record of another file": (
        a_record_of_another_file,
        "holds no check of node-1's owner wallet identity as it is now",
    ),
    "a record without the terms of a first payment": (
        a_record_without_first_payment_terms,
        "fund-owner-node-1 is not settled, and .* shows a wallet never used",
    ),
}
each_state = pytest.mark.parametrize("state", sorted(UNESTABLISHED))
# Every address that holds value on the strength of the identity file.
PAYEES = {"the owner wallet": lambda s: OWNER, "the pool": lambda s: s.pool}
each_payee = pytest.mark.parametrize("payee", sorted(PAYEES))


@each_payee
def test_a_signed_funding_message_is_not_sent_again_once_the_owner_is_unestablished(
    s, monkeypatch, payee
):
    """A message journaled as signed before the record was lost or the file was
    swapped is the same value on its way to the same address."""
    to = PAYEES[payee](s)
    signed_and_not_sent(s, monkeypatch, to, "extra")
    no_record(s)
    text = nothing_done(s, lambda: resubmit(s, "extra"), "and is not paid")
    assert to in text and "Nothing was sent again" in text
    assert s.states()["extra"] == "signed"


def test_the_bootstrap_wallet_pays_no_typed_pool_of_an_unestablished_owner(s):
    """The pool pays out to the owner's address alone: value sent to it is as far
    out of reach as value sent to the owner, when the keys do not give that address."""
    asked = s.tool_checks()
    typed_fund(s, to=s.pool)
    assert s.states()["extra"] == "settled"
    rewritten(s.identity, wallet_id=43)
    for dry_run in (False, True):
        text = nothing_done(
            s,
            lambda: typed_fund(s, to=s.pool, dry_run=dry_run, label="more"),
            "is node-1's pool .* and is not paid",
        )
        assert "holds no check of node-1's owner wallet identity as it is now" in text
    # An address written in another case is the same address.
    nothing_done(
        s, lambda: typed_fund(s, to=s.pool.upper(), label="more"), "is node-1's pool .* not paid"
    )
    assert s.tool_checks() == asked and not list((s.ceremony / "sent").glob("*more*"))


def test_a_check_for_a_later_use_never_lets_the_first_payment_through(s):
    """Before the first funding the owner's files are swapped for an identity that
    the tool derives the same address from and that carries a change of the keys."""
    rewritten(s.identity, current={"policy": 2}, candidate={"policy": 1})
    tell(s, {"line": {"initial_authority": False, "candidate": True}})
    # An order asks the tool on the terms of a first payment as long as that is due.
    asked = s.tool_checks()
    nothing_done(s, lambda: owner_order(s), "the initial_authority false, not true")
    assert s.tool_checks() == asked + 1
    for to in (OWNER, s.pool):
        for dry_run in (False, True):
            nothing_done(s, lambda: typed_fund(s, to=to, dry_run=dry_run), "and is not paid")
    # Nor does a line count that such a check left behind.
    (check,) = s.identity_checks()
    later = dict(
        check,
        identity_sha256=ops.owner_identity_sha256(s.ceremony, SEAT),
        report=dict(check["report"], initial_authority=False, candidate=True),
    )
    with checks_file(s).open("a") as out:
        out.write(json.dumps(later, sort_keys=True) + "\n")
    for to in (OWNER, s.pool):
        for dry_run in (False, True):
            text = nothing_done(
                s, lambda: typed_fund(s, to=to, dry_run=dry_run), "shows a wallet never used"
            )
            assert "initial_authority true, candidate false" in text
    for command in sorted(FIRST_FUNDING):
        nothing_done(s, lambda: FIRST_FUNDING[command](s), "the initial_authority false")
    # Once the first funding is settled, the same line is that of a later use.
    assert ops.first_payment_is_due(s.ceremony, SEAT)
    s.journal.append(f"fund-owner-{SEAT}", {"state": "settled"})
    assert not ops.first_payment_is_due(s.ceremony, SEAT)
    assert ops.owner_identity_unestablished(s.ceremony, SEAT) is None
    # A journal that cannot be read, or a name no step carries, shows no payment.
    step = s.journal.path(f"fund-owner-{SEAT}")
    step.write_text(step.read_text() + "{")
    assert ops.first_payment_is_due(s.ceremony, SEAT)
    assert ops.first_payment_is_due(s.ceremony, "Node-1")


@pytest.mark.parametrize(
    "shown",
    [{"initial_authority": False}, {"candidate": True}, {"initial_authority": 1}, {"candidate": 0}],
)
def test_a_first_payment_needs_both_of_its_terms_in_the_line(s, shown):
    (check,) = s.identity_checks()
    line = dict(check, report=dict(check["report"], **shown))
    checks_file(s).write_text(json.dumps(line, sort_keys=True) + "\n")
    assert "shows a wallet never used" in ops.owner_identity_unestablished(s.ceremony, SEAT)
    for to in (OWNER, s.pool):
        nothing_done(s, lambda: typed_fund(s, to=to), "shows a wallet never used")


def test_a_tool_that_was_replaced_derives_the_address_again(s):
    """What counts as established is established by the tool as it is now, wherever
    a command has that tool at hand."""
    onboarded(s)
    (check,) = s.identity_checks()
    this = towner.Tool(s.executable, s.identity, s.identity.with_name("owner-online.json")).sha256()
    assert check["tool_sha256"] == this
    unestablished = ops.owner_identity_unestablished
    assert unestablished(s.ceremony, SEAT, this) is None
    assert "by the owner's tool as it is now" in unestablished(s.ceremony, SEAT, "ab" * 32)
    # A line that names no tool, or not by a SHA-256, is no line.
    for bad in (None, "AB" * 32, "ab" * 31, 7):
        checks_file(s).write_text(json.dumps(dict(check, tool_sha256=bad)) + "\n")
        assert unestablished(s.ceremony, SEAT) is not None, bad
    checks_file(s).write_text(json.dumps(check, sort_keys=True) + "\n")
    # Another executable, and nothing is due to the owner: a command that has the
    # tool asks it, once, because the line on record is another tool's.
    s.executable.write_text(s.executable.read_text() + "# another build\n")
    asked = s.tool_checks()
    for _ in range(2):
        with pytest.raises(lib.TestnetError):
            owner_order(s)
        assert s.tool_checks() == asked + 1
    assert [line["tool_sha256"] == this for line in s.identity_checks()] == [True, False]
    # A command without the tool takes what any tool established for the file.
    typed_fund(s)
    assert s.states()["extra"] == "settled" and s.tool_checks() == asked + 1


# Every way by which a key held on this side signs for, or sends again, a message
# to an address of the seat, with no tool given to the command: `fund` as typed,
# the resubmission of a message signed earlier, and the commands that fund a seat.
def paying_entry_points() -> dict:
    points = {}
    for payee, address in PAYEES.items():
        for dry_run in (False, True):
            name = f"fund --to {payee}" + (" --dry-run" if dry_run else "")
            points[name] = (
                None,
                lambda s, address=address, dry_run=dry_run: typed_fund(
                    s, to=address(s), dry_run=dry_run
                ),
            )
        points[f"resubmit of a funding of {payee}"] = (
            lambda s, monkeypatch, address=address: signed_and_not_sent(
                s, monkeypatch, address(s), "extra"
            ),
            lambda s: resubmit(s, "extra"),
        )
    for command, run in FIRST_FUNDING.items():
        points[command] = (None, run)
    return points


ENTRY_POINTS = paying_entry_points()


@each_state
@pytest.mark.parametrize("point", sorted(ENTRY_POINTS))
def test_no_entry_point_pays_an_unestablished_owner(s, monkeypatch, point, state):
    """Entry point by entry point and state by state: nothing is signed, nothing is
    sent and no record is opened."""
    before, call = ENTRY_POINTS[point]
    if before is not None:
        before(s, monkeypatch)
    UNESTABLISHED[state][0](s)
    s.args.owner_tosctl = None
    signed = list(s.signatures)
    nothing_done(s, lambda: call(s), "is not paid|needs the owner's tool")
    assert s.signatures == signed and s.chain.sent == []
    in_flight = [i for i, now in s.states().items() if now in ("planned", "broadcast")]
    assert in_flight == []


def message(s, kind: str, wallet: str, destination: str) -> dict:
    return {
        "kind": kind,
        "wallet": wallet,
        "destination": destination,
        "value": NANO,
        "bounce": False,
        "body_hash": elections.EMPTY_BODY_HASH,
        "state_init_hash": None,
        "label": "walk",
        "subwallet": 0,
    }


@each_state
@each_payee
@pytest.mark.parametrize("kind", ops.KINDS)
def test_no_kind_of_message_is_signed_for_an_unestablished_owner(s, kind, payee, state):
    """The guard is where every message of a key held here is planned
    (Operations.begin): whatever kind it is and whichever wallet pays, the signing
    function is never reached and no record is written."""
    UNESTABLISHED[state][0](s)
    to = PAYEES[payee](s)

    def sign(seqno):
        raise AssertionError("a message to an unestablished owner was signed")

    for wallet in (elections.BOOTSTRAP_WALLET, "-1:" + "d1" * 32):
        params = message(s, kind, wallet, to)
        nothing_done(s, lambda: s.ops.begin("walk-1", params), UNESTABLISHED[state][1])
        # A sweep is refused before it is planned unless its wallet is the pinned one.
        if kind != "sweep":
            nothing_done(
                s,
                lambda: s.ops.run("walk-1", params, sign, lambda decoded: None),
                UNESTABLISHED[state][1],
            )
    # The same address written in another case is the same address.
    shouted = message(s, kind, elections.BOOTSTRAP_WALLET, to.upper())
    nothing_done(s, lambda: s.ops.offline_owner_guard(shouted), UNESTABLISHED[state][1])
    # A message to any other address is none of this.
    s.ops.offline_owner_guard(message(s, kind, elections.BOOTSTRAP_WALLET, OTHER))


def test_what_signs_and_what_sends_is_what_the_guard_was_put_before():
    """Where a key held on this side signs and where a signed message goes out, by
    source: a new place fails here until it is put behind the guard and listed."""

    def places(name: str, pattern: str) -> list[str]:
        lines = (SCRIPTS / name).read_text().splitlines()
        return [line.strip() for line in lines if pattern in line]

    # One function signs what a step plans, and it plans through begin().
    assert places("testnet_ops.py", "boc = sign(seqno)") == ["boc = sign(seqno)"]
    assert places("testnet_ops.py", "self.offline_owner_guard(") == [
        "self.offline_owner_guard(params)",
        'self.offline_owner_guard(record, "sent again")',
    ]
    assert places("testnet_ops.py", '"sendBoc"') == [
        'self.nodes[0].call("sendBoc", boc=base64.b64encode(boc).decode())',
        'self.nodes[0].call("sendBoc", boc=record["boc"])',
    ]
    source = (SCRIPTS / "testnet_ops.py").read_text()
    resubmission = source[source.index("    def resubmit(") : source.index("    def reconcile(")]
    assert resubmission.index("self.offline_owner_guard(") < resubmission.index('"sendBoc"')
    planning = source[source.index("    def begin(") : source.index("    def run(")]
    assert planning.index("self.offline_owner_guard(params)") < planning.index(
        "self.journal.append("
    )
    running = source[source.index("    def run(") : source.index("    def check_message(")]
    assert running.index("record = self.begin(op_id, params)") < running.index("boc = sign(seqno)")
    # Outside it, one place signs without a record: the dry run of `fund`.
    elections_source = "testnet-elections.py"
    assert places(elections_source, "sign(seqno)") == ["boc = sign(seqno)"]
    assert places(elections_source, "operations.offline_owner_guard(") == [
        "operations.offline_owner_guard(planned)"
    ]
    dry_run = (SCRIPTS / elections_source).read_text()
    dry_run = dry_run[dry_run.index("    if args.dry_run:\n        # A dry run signs too") :]
    assert dry_run.index("operations.offline_owner_guard(planned)") < dry_run.index(
        "boc = sign(seqno)"
    )
    # Every other signature of a key held here is a function handed to run().
    signing = [
        name
        for name in ("testnet-elections.py", "testnet-governance.py", "testnet-coordinator.py")
        for line in (SCRIPTS / name).read_text().splitlines()
        if "operations.run(" in line or ".resubmit(" in line
    ]
    assert signing == ["testnet-elections.py"] * 8 + ["testnet-governance.py"]
    # The one other place that sends is the load generator's own traffic.
    assert places(elections_source, '"sendBoc"') == [
        'self.rpc(self.url, "sendBoc", boc=base64.b64encode(boc).decode())'
    ]
    assert places(elections_source, ".send_boc(") == [
        "self.chain.send_boc(payload)",
        "route.send_boc(payload)",
    ]


# ---------------------------------------------------------------- the real tool


def test_the_real_tool_derives_the_address_and_the_pool_of_a_sample_identity(
    tmp_path,
    pinned_tos,  # noqa: F811
    monkeypatch,
):
    """With the owner's real tool and a throw-away public identity file that it
    made: the tool's line is read as this side expects it, and the pool the tool
    computes is the one this side derives from the pinned pool code."""
    executable = os.environ.get("TOS_OWNER_TOSCTL", "")
    sample = os.environ.get("TOS_OWNER_IDENTITY_SAMPLE", "")
    if not (executable and sample and Path(executable).is_file() and Path(sample).is_file()):
        pytest.skip(
            "TOS_OWNER_TOSCTL (an owner tool with `wallet owner check-identity`) and "
            "TOS_OWNER_IDENTITY_SAMPLE (a throw-away public identity file it made, with "
            "one pool) are not both set to files"
        )
    content = Path(sample).read_bytes()
    identity = json.loads(content)
    name, operator = identity["pools"][0]["name"], identity["pools"][0]["initial_operator"]
    owner = identity["address"]
    ceremony = tmp_path / "ceremony"  # noqa: F811
    ceremony.mkdir(mode=0o700)
    directory = seats.place_owner_wallet(
        ceremony,
        name,
        config=dict(
            seats.online_config(), global_id=identity["global_id"], namespace=identity["namespace"]
        ),
    )
    (directory / "wallet-identity.json").write_bytes(content)
    network = (identity["global_id"], identity["namespace"], "the sample")
    monkeypatch.setattr(elections, "ceremony_network", lambda *a, **k: network)
    pool = elections.pool_address(elections.single_nominator_code(pinned_tos), owner, operator)
    record = {
        "owner_kind": "quantum-offline",
        "owner": owner,
        "operator": operator,
        "pool": pool,
        "owner_wallet": name,
    }

    def derived():
        files = elections.owner_wallet_paths(ceremony, name)
        tool = towner.Tool(Path(executable), files["identity"], files["config"])
        return elections.owner_address_is_derived(
            ceremony, name, tool, first_funding=True, record=record
        )

    entry = derived()
    assert entry["report"]["derived_address"] == owner
    assert entry["report"]["pools"] == [
        {"name": name, "initial_operator": operator, "address": pool}
    ]
    assert tuple(entry["report"]) == towner.IDENTITY_REPORT_FIELDS
    # Another wallet id behind the same stated address: the tool derives another.
    path = directory / "wallet-identity.json"
    rewritten(path, wallet_id=identity["wallet_id"] + 1)
    with pytest.raises(lib.TestnetError, match=r"\(check-identity, exit status 3\)"):
        derived()
    # A file cut short is the tool's refusal of another kind.
    path.write_bytes(content[: len(content) // 2])
    with pytest.raises(lib.TestnetError):
        derived()
    path.write_bytes(content)
    assert derived() == entry
    assert NAMESPACE and NANO
