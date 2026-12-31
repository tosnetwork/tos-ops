"""The load command against a shared JSON-RPC endpoint: one request budget per
endpoint, reads retried while the node refuses them for now (sends never), safety
stops only on a node silent for a sustained period, and a request count that does
not grow with the number of batches or relayers."""

import argparse
import base64
import importlib.util
import threading
import time
from types import SimpleNamespace

import pytest
import testnet_lib as lib
import testnet_ops as ops
from testnet_support import SCRIPTS

spec = importlib.util.spec_from_file_location("testnet_elections", SCRIPTS / "testnet-elections.py")
elections = importlib.util.module_from_spec(spec)
spec.loader.exec_module(elections)

NANO = elections.NANO
WALLET = "0:" + "46" * 32
OWNER = "-1:" + "0e" * 32


def relayer_address(index):
    return "0:" + f"{index + 1:02x}" * 32


def rate_limited(url="http://a", method="getMasterchainInfo"):
    return lib.RpcError(url, method, -32005, "RATE_LIMITED", "Rate limit exceeded (per-IP)", True)


class FakeTime:
    def __init__(self, start=1000.0):
        self.now, self.slept = start, []

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds

    def clock(self):
        return self.now


# ------------------------------------------------------------- request budget


def most_in_a_closed_window(stamps, window):
    return max(sum(1 for s in stamps[i:] if s <= start + window) for i, start in enumerate(stamps))


def test_the_budget_bounds_a_burst_in_every_window():
    t = FakeTime()
    budget = lib.RequestBudget(200, 10, t.clock, t.sleep)
    stamps = []
    for _ in range(650):
        budget.take("http://a")
        stamps.append(t.now)
    # The first 200 go at once, then one more each time a slot leaves the window.
    assert stamps[199] == 1000.0 and stamps[200] > 1010.0
    assert most_in_a_closed_window(stamps, 10) == 200
    assert stamps[-1] - stamps[0] >= 30
    # Another endpoint has its own budget.
    before = t.now
    budget.take("http://b")
    assert t.now == before


class LockedTime(FakeTime):
    """A logical clock several threads advance: each sleep moves it forward."""

    def __init__(self):
        super().__init__()
        self.guard = threading.Lock()

    def sleep(self, seconds):
        with self.guard:
            self.now += seconds

    def clock(self):
        with self.guard:
            return self.now


def test_concurrent_admissions_stay_within_the_window():
    """Admissions are observed where the budget decides them (under its lock, on the
    clock reading it used), so thread scheduling cannot shift what is measured."""
    t = LockedTime()
    admitted = []
    budget = lib.RequestBudget(
        30, 0.5, t.clock, t.sleep, on_admit=lambda url, now: admitted.append((url, now))
    )
    start = threading.Barrier(4)

    def worker():
        start.wait()
        for _ in range(40):
            budget.take("http://a")

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    stamps = [now for _, now in admitted]
    assert len(stamps) == 160 and stamps == sorted(stamps)
    assert most_in_a_closed_window(stamps, 0.5) == 30


def test_threads_share_one_budget_state():
    """Every thread's admission lands in the one shared record (no timing claim)."""
    admitted = []
    budget = lib.RequestBudget(1000, 10, on_admit=lambda url, now: admitted.append(url))

    def worker(url):
        for _ in range(50):
            budget.take(url)

    threads = [threading.Thread(target=worker, args=(f"http://{i % 2}",)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(admitted) == 200
    assert {url: len(sent) for url, sent in budget.sent.items()} == {
        "http://0": 100,
        "http://1": 100,
    }


@pytest.mark.parametrize(
    "text, expect",
    [
        ("200/10", (200, 10.0)),
        ("20/1", (20, 1.0)),
        (" 100 / 10 ", (100, 10.0)),
        ("100/5", (100, 5.0)),
        ("60/3.4", (60, 3.4)),
        ("200/60", (200, 60.0)),
    ],
)
def test_a_budget_is_parsed(text, expect):
    assert lib.parse_request_budget(text) == expect


@pytest.mark.parametrize(
    "text",
    [
        "",
        "200",
        "0/10",
        "200/0",
        "-1/10",
        "a/b",
        "601/10",
        "61/1",
        "60/1",
        "21/1",
        "101/5",
        "201/10",
        "201/3.4",
        "1000/100",
    ],
)
def test_a_bad_budget_is_refused(text):
    with pytest.raises(lib.TestnetError):
        lib.parse_request_budget(text)


@pytest.mark.parametrize(
    "requests, seconds, demand",
    [
        (200, 10, 200),
        (100, 5, 200),
        (20, 1, 200),
        (60, 3.4, 180),
        (201, 3.4, 603),
        (1000, 100, 1000),
    ],
)
def test_the_demand_in_a_node_window_is_what_a_budget_can_admit(requests, seconds, demand):
    """Take far more than the budget admits at once: the most admitted in any closed
    10 s window is the computed demand, which validation keeps within 200."""
    t = FakeTime()
    budget = lib.RequestBudget(requests, seconds, t.clock, t.sleep)
    stamps = []
    for _ in range(demand * 3):
        budget.take("http://a")
        stamps.append(t.now)
    assert most_in_a_closed_window(stamps, 10) == demand
    assert lib.budget_window_demand(requests, seconds, 10) == demand
    text = f"{requests}/{seconds}"
    if demand <= lib.LOAD_SHARE_REQUESTS:
        assert lib.parse_request_budget(text) == (requests, float(seconds))
    else:
        with pytest.raises(lib.TestnetError, match=f"up to {demand} requests"):
            lib.parse_request_budget(text)


def test_every_load_call_waits_for_the_budget(monkeypatch):
    taken = []
    monkeypatch.setattr(lib.RequestBudget, "take", lambda self, url: taken.append(url))
    calls = []

    def rpc(url, method, /, **params):
        calls.append(method)
        return {}

    call = elections.load_rpc(argparse.Namespace(rpc_budget="50/10"), rpc)
    call("http://a", "getMasterchainInfo")
    call("http://b", "sendBoc", boc="AA==")
    assert taken == ["http://a", "http://b"] and calls == ["getMasterchainInfo", "sendBoc"]


def test_the_load_command_and_its_operations_share_one_budget(monkeypatch):
    """main() builds the load chain and both operations nodes on one budgeted call."""
    seen = {}

    def fake_run_load(args, chain, global_id, operations=None):
        seen["chain"], seen["operations"] = chain, operations

    monkeypatch.setattr(elections, "run_load", fake_run_load)
    monkeypatch.setattr(elections, "check_load_args", lambda args: None)
    monkeypatch.setattr(lib, "confirmed_global_id", lambda profile: 2)
    monkeypatch.setattr(lib, "load_profile", lambda path: {})
    monkeypatch.setattr(elections.os, "umask", lambda mask: 0)
    argv = [
        "load", "--ceremony", "c", "--tos-root", "t", "--fift", "f", "--rpc", "http://a",
        "--confirm-rpc", "http://b", "--key-tool", "k", "--state", "s",
        "--rpc-budget", "30/10",
    ]  # fmt: skip
    assert elections.main(argv) == 0
    chain_call = seen["chain"].rpc
    budgets = {chain_call.wrapped.budget.requests}
    for node in seen["operations"].nodes:
        assert node.rpc.wrapped.budget is chain_call.wrapped.budget
        budgets.add(node.rpc.wrapped.budget.requests)
    assert budgets == {30}
    # Another command keeps the plain call.
    monkeypatch.setattr(elections, "participants", lambda args, operations: {"status": "OK"})
    plain = []
    monkeypatch.setattr(elections, "operations_for", lambda args, gid, *rest: plain.append(rest))
    common = ["--ceremony", "c", "--tos-root", "t", "--fift", "f", "--rpc", "http://a"]
    assert elections.main(["participants", *common, "--confirm-rpc", "http://b"]) == 0
    assert plain == [()]
    assert seen["chain"].rpc is not lib.rpc
    assert elections.Chain("http://a").rpc.wrapped is lib.rpc


# ------------------------------------------------------------- read retries


class FlakyRpc:
    def __init__(self, *errors, answer=None):
        self.errors, self.answer, self.calls = list(errors), answer, []

    def __call__(self, url, method, /, **params):
        self.calls.append(method)
        if self.errors:
            raise self.errors.pop(0)
        return self.answer


@pytest.mark.parametrize(
    "error",
    [
        rate_limited(),
        lib.RpcError("u", "m", -32603, "UPSTREAM_UNAVAILABLE", "getAccountState: timeout", True),
        lib.RpcError("u", "m", -32603, "UPSTREAM_UNAVAILABLE", "block x is not applied", True),
        TimeoutError("timed out"),
        ConnectionRefusedError("refused"),
    ],
)
def test_a_read_refused_for_now_is_retried_with_backoff(error):
    rpc = FlakyRpc(error, error, error, answer={"ok": 1})
    t = FakeTime()
    read = lib.retrying_transient_reads(rpc, sleep=t.sleep, clock=t.clock)
    assert read("http://a", "getMasterchainInfo") == {"ok": 1}
    assert rpc.calls == ["getMasterchainInfo"] * 4 and t.slept == [0.5, 1.0, 2.0]


def test_a_read_refused_past_the_bound_raises_the_last_error():
    rpc = FlakyRpc(*[rate_limited()] * 1000)
    t = FakeTime()
    read = lib.retrying_transient_reads(rpc, sleep=t.sleep, clock=t.clock)
    with pytest.raises(lib.RpcError, match="RATE_LIMITED"):
        read("http://a", "getMasterchainInfo")
    assert sum(t.slept) == lib.TRANSIENT_RETRY_SECONDS and max(t.slept) == 4.0


@pytest.mark.parametrize(
    "error",
    [
        lib.RpcError("u", "m", -32004, "BLOCK_UNAVAILABLE", "gone", False),
        lib.RpcError("u", "m", -32602, "INVALID_ARGUMENT", "bad", False),
        lib.RpcError("u", "m", -32603, "UPSTREAM_UNAVAILABLE", "not retryable", False),
        lib.TestnetError("u m: HTTP 502"),
    ],
)
def test_other_read_errors_are_not_retried(error):
    rpc = FlakyRpc(error, answer={})
    t = FakeTime()
    with pytest.raises(type(error)):
        lib.retrying_transient_reads(rpc, sleep=t.sleep, clock=t.clock)("http://a", "m")
    assert len(rpc.calls) == 1 and t.slept == []


def test_the_retry_is_not_wrapped_again_by_a_chain():
    read = lib.retrying_transient_reads(FlakyRpc())
    assert elections.Chain("http://a", read).rpc is read
    assert ops.Node("http://a", read).rpc is read


@pytest.mark.parametrize("error", [rate_limited(method="sendBoc"), TimeoutError("timed out")])
def test_a_funding_broadcast_is_never_retried(error, monkeypatch):
    """The load command's call stack, as funding and relayer activation use it: a
    refused or timed-out send is raised after its one attempt, never repeated."""
    monkeypatch.setattr(lib.RequestBudget, "take", lambda self, url: None)
    rpc = FlakyRpc(*[error] * 5, answer={})
    call = elections.load_rpc(argparse.Namespace(rpc_budget="200/10"), rpc)
    with pytest.raises((lib.TestnetError, OSError)):
        elections.Chain("http://a", call).send_boc(b"x")
    assert rpc.calls == ["sendBoc"]
    args = argparse.Namespace(ceremony="c", rpc="http://a", confirm_rpc="http://b")
    operations = elections.operations_for(args, 2, call)
    with pytest.raises((ops.Unknown, OSError)):
        operations.nodes[0].call("sendBoc", boc="AA==")
    assert rpc.calls == ["sendBoc", "sendBoc"]


# ------------------------------------------------------------- safety checks


class SafetyChain:
    """Heads and balances; the first `fail` reads of `method` raise `error`."""

    def __init__(self, clock, error=None, fail=0, method="getMasterchainInfo", age=0):
        self.clock, self.error, self.fail, self.method, self.age = clock, error, fail, method, age
        self.calls = []

    def __call__(self, url, method, /, **params):
        self.calls.append(method)
        if method == self.method and self.fail:
            self.fail -= 1
            raise self.error
        if method == "getMasterchainInfo":
            return {"last": {"seqno": 9}}
        if method == "getBlockHeader":
            return {"gen_utime": int(time.time()) - self.age}
        if method == "getAddressInformation":
            return {"state": "active", "balance": str(1000 * NANO)}
        raise AssertionError(method)


def safety_driver(rpc, t, **extra):
    args = dict(
        watch_rpc=[],
        wallet_floor="1",
        relayer_floor="1",
        owner_floor="1",
        unanswered_stop=30.0,
    )
    args.update(extra)
    driver = object.__new__(elections.LoadDriver)
    driver.args = argparse.Namespace(**args)
    driver.refill_error = None
    driver.chain = elections.Chain("http://a", rpc)
    driver.clock = t.clock
    driver.funding_owner = lambda: ("node-1", OWNER)
    return driver


RELAYERS = [elections.Relayer(i, relayer_address(i)) for i in range(2)]


@pytest.mark.parametrize(
    "method", ["getMasterchainInfo", "getBlockHeader", "getAddressInformation"]
)
def test_one_rate_limited_safety_read_does_not_stop(method):
    t = FakeTime()
    rpc = SafetyChain(t.clock, rate_limited(method=method), 1, method)
    driver = safety_driver(rpc, t)
    assert driver.check_safety(WALLET, RELAYERS) is None
    t.now += 5
    assert driver.check_safety(WALLET, RELAYERS) is None
    assert driver.unanswered_since == {}


@pytest.mark.parametrize(
    "method, key",
    [
        ("getMasterchainInfo", "http://a"),
        ("getBlockHeader", "http://a"),
        ("getAddressInformation", "http://a (wallet balance)"),
    ],
)
def test_thirty_seconds_without_an_answer_stops(method, key):
    t = FakeTime()
    rpc = SafetyChain(t.clock, rate_limited(method=method), 10**6, method)
    driver = safety_driver(rpc, t)
    reasons = []
    for _ in range(7):  # a check every 5 s: 0, 5, ... 30 s
        reasons.append(driver.check_safety(WALLET, RELAYERS))
        t.now += 5
    assert reasons[:6] == [None] * 6
    assert reasons[6].startswith(f"{key} did not answer for 30 s: http://a {method}: RATE_LIMITED")


def test_an_answer_resets_the_unanswered_window():
    t = FakeTime()
    rpc = SafetyChain(t.clock, rate_limited(), 5)
    driver = safety_driver(rpc, t)
    for _ in range(5):
        assert driver.check_safety(WALLET, RELAYERS) is None
        t.now += 5
    assert driver.check_safety(WALLET, RELAYERS) is None  # answers at 25 s
    rpc.fail = 7
    for _ in range(6):
        assert driver.check_safety(WALLET, RELAYERS) is None
        t.now += 5
    assert driver.check_safety(WALLET, RELAYERS).startswith("http://a did not answer for 30 s")


def test_the_unanswered_window_is_configurable():
    t = FakeTime()
    rpc = SafetyChain(t.clock, rate_limited(), 10**6)
    driver = safety_driver(rpc, t, unanswered_stop=10.0)
    assert driver.check_safety(WALLET, RELAYERS) is None
    t.now += 10
    assert driver.check_safety(WALLET, RELAYERS).startswith("http://a did not answer for 10 s")


def test_a_watched_node_is_tracked_on_its_own():
    t = FakeTime()

    def rpc(url, method, /, **params):
        if url == "http://w":
            raise rate_limited(url, method)
        return SafetyChain(t.clock)(url, method, **params)

    driver = safety_driver(rpc, t, watch_rpc=["http://w"])
    assert driver.check_safety(WALLET, RELAYERS) is None
    t.now += 30
    assert driver.check_safety(WALLET, RELAYERS).startswith("http://w did not answer for 30 s")


def test_an_old_head_and_a_low_balance_still_stop_at_once():
    t = FakeTime()
    driver = safety_driver(SafetyChain(t.clock, age=61), t)
    assert driver.check_safety(WALLET, RELAYERS) == "http://a masterchain head is 61 s old"
    driver = safety_driver(SafetyChain(t.clock), t, wallet_floor="1001")
    assert "wallet balance 1000.000 TOS is below the floor" in driver.check_safety(WALLET, [])


def test_the_check_before_starting_refuses_any_failed_read():
    t = FakeTime()
    driver = safety_driver(SafetyChain(t.clock, rate_limited(), 1), t)
    reason = driver.check_safety(WALLET, RELAYERS, strict=True)
    assert reason.startswith("http://a did not answer: http://a getMasterchainInfo: RATE_LIMITED")


def refusing_load_driver(monkeypatch, t):
    """A driver on the production load call (budget, retries, endpoint record) over a
    node that refuses every request with RATE_LIMITED, on one logical clock."""
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))
    calls = []

    def refusing(url, method, /, **params):
        calls.append((t.now, method))
        raise rate_limited(url, method)

    call = elections.load_rpc(
        argparse.Namespace(rpc_budget="200/10"), refusing, clock=t.clock, sleep=t.sleep
    )
    driver = safety_driver(call, t)
    driver.counts = {"verified": 0, "refused": 0}
    driver.wallet_seen_lt, driver.scan_rate = 0, 1.25
    return driver, calls


def test_unseen_ids_do_not_hold_back_the_safety_check(monkeypatch):
    """Eight ids unseen 46 s after acceptance, every read refused: each verification
    pass ends within VERIFY_PASS_SECONDS, and the safety check, run between passes,
    stops 30 s after the first refused read (made by verification, not by it)."""
    t = FakeTime()
    driver, calls = refusing_load_driver(monkeypatch, t)
    ids = list(range(8))
    driver.request_hashes = {q: request_hash(q) for q in ids}
    driver.watch(ids)
    checks = [(t.now, ids, t.now - 46 + elections.EXECUTION_GRACE)]
    first = t.now
    driver.verify(WALLET, checks)
    assert t.now - first <= elections.VERIFY_PASS_SECONDS
    # The scan used the whole pass: no getter was started after its deadline.
    assert {method for _, method in calls} == {"getTransactions"}
    assert [c[1] for c in checks] == [ids] and driver.counts == {"verified": 0, "refused": 0}
    assert driver.endpoint_health().failing_since("http://a") == first
    reason, passes = None, []
    while reason is None:
        began = t.now
        reason = driver.check_safety(WALLET, RELAYERS)
        assert t.now - began <= elections.SAFETY_PASS_SECONDS
        if reason is None:
            began = t.now
            driver.verify(WALLET, checks)
            passes.append(t.now - began)
            assert t.now - first < 60, "the safety check never stopped"
    assert " did not answer for 30 s: http://a " in reason and "RATE_LIMITED" in reason
    assert elections.UNANSWERED_STOP_SECONDS <= t.now - first <= 30 + 10
    assert all(p <= elections.VERIFY_PASS_SECONDS for p in passes)
    assert driver.counts["refused"] == 0 and calls


def test_a_relayer_poll_pass_is_bounded_when_every_read_is_refused(monkeypatch):
    t = FakeTime()
    driver, calls = refusing_load_driver(monkeypatch, t)
    relayers = [elections.Relayer(i, relayer_address(i)) for i in range(8)]
    for relayer in relayers:
        relayer.inflight = {"seqno": 0, "ids": [relayer.index], "expires": 10**9, "poll_at": 0}
    began = t.now
    assert driver.poll_relayers(relayers, []) == 8
    assert t.now - began <= elections.POLL_PASS_SECONDS
    assert all(relayer.inflight for relayer in relayers)
    assert driver.endpoint_health().failing_since("http://a") == began


def test_a_read_skipped_by_its_pass_while_the_node_answers_is_no_failure(monkeypatch):
    t = FakeTime()
    driver, _ = refusing_load_driver(monkeypatch, t)
    skipped = lib.ReadDeadline("http://a getAddressInformation: not started")
    assert driver.unanswered("http://a (balances)", skipped, t.now, "http://a") is None
    assert driver.__dict__.get("unanswered_since", {}) == {}


def load_call(rpc, t):
    return elections.load_rpc(
        argparse.Namespace(rpc_budget="200/10"), rpc, clock=t.clock, sleep=t.sleep
    )


def test_a_slow_transport_waits_only_for_the_time_left_in_the_pass():
    """A transport that uses its whole timeout: under a 5 s pass it is given 5 s, not
    its 10 s default, and the read ends at the deadline without another attempt."""
    t = FakeTime()
    dispatched = []

    def slow(url, method, /, timeout=lib.RPC_TIMEOUT_SECONDS, **params):
        dispatched.append((t.now, timeout))
        t.now += timeout
        raise TimeoutError("timed out")

    call = load_call(slow, t)
    with lib.read_deadline(t.now + 5), pytest.raises(lib.ReadDeadline, match="cut at the pass"):
        call("http://a", "getMasterchainInfo")
    assert dispatched == [(1000.0, 5.0)] and t.now == 1005.0
    # Cut short by its caller, the wait is no answer either way: no endpoint failure.
    assert call.health.failing_since("http://a") is None
    # A wait that was not shortened and times out is a failure of the endpoint.
    with lib.read_deadline(t.now + 60), pytest.raises(TimeoutError):
        call("http://a", "getMasterchainInfo")
    assert call.health.failing_since("http://a") is not None


def test_no_retry_starts_at_the_pass_deadline():
    """Each attempt takes 4.5 s and is refused: the retry sleep is cut to the 0.5 s
    left, and no second attempt starts at the deadline; the read raises the refusal
    of the attempt it made."""
    t = FakeTime()
    dispatched = []

    def refused_slowly(url, method, /, **params):
        dispatched.append((t.now, params.get("timeout")))
        t.now += 4.5
        raise rate_limited(url, method)

    call = load_call(refused_slowly, t)
    with lib.read_deadline(t.now + 5), pytest.raises(lib.RpcError, match="RATE_LIMITED"):
        call("http://a", "getMasterchainInfo")
    assert dispatched == [(1000.0, 5.0)] and t.now == 1005.0


def test_the_retry_wrapper_alone_starts_no_attempt_at_the_deadline():
    """Without a budget or a bounded transport beneath it, the retry wrapper itself
    checks the deadline before each attempt, first and retry."""
    t = FakeTime()
    dispatched = []

    def refused_slowly(url, method, /, **params):
        dispatched.append(t.now)
        t.now += 4.5
        raise rate_limited(url, method)

    read = lib.retrying_transient_reads(refused_slowly, sleep=t.sleep, clock=t.clock)
    with lib.read_deadline(t.now + 5), pytest.raises(lib.RpcError, match="RATE_LIMITED"):
        read("http://a", "getMasterchainInfo")
    assert dispatched == [1000.0]
    with lib.read_deadline(t.now), pytest.raises(lib.ReadDeadline):
        read("http://a", "getMasterchainInfo")
    assert dispatched == [1000.0]


def test_without_a_deadline_the_transport_keeps_its_own_timeout():
    t = FakeTime()
    seen = []
    call = load_call(lambda url, method, /, **params: seen.append(params) or {}, t)
    call("http://a", "getMasterchainInfo", seqno=1)
    assert seen == [{"seqno": 1}]


def test_an_expired_deadline_is_refused_even_with_room_in_the_budget():
    t = FakeTime()
    admitted = []
    budget = lib.RequestBudget(
        200, 10, t.clock, t.sleep, on_admit=lambda url, at: admitted.append(at)
    )
    with lib.read_deadline(t.now), pytest.raises(lib.ReadDeadline):
        budget.take("http://a")
    with lib.read_deadline(t.now + 1):
        budget.take("http://a")
    assert admitted == [1000.0]


def test_a_call_admitted_after_its_deadline_is_not_sent():
    """The budget admits at its last moment and the clock then passes the deadline:
    the transport is not called, and no failure is recorded for the endpoint."""
    t = FakeTime()
    sent = []
    health = lib.EndpointHealth(t.clock)
    transport = lib.deadline_bounded(
        lib.health_tracked(lambda *a, **k: sent.append(a), health), t.clock
    )
    budget = lib.RequestBudget(200, 10, t.clock, t.sleep)
    budget.on_admit = lambda url, at: setattr(t, "now", t.now + 1)
    call = lib.budgeted(transport, budget)
    with lib.read_deadline(t.now + 1), pytest.raises(lib.ReadDeadline):
        call("http://a", "getMasterchainInfo")
    assert sent == [] and health.failing_since("http://a") is None


def test_a_retry_refused_by_the_deadline_reports_the_attempt_made():
    t = FakeTime()
    rpc = FlakyRpc(rate_limited(), lib.ReadDeadline("no room"), answer={})
    read = lib.retrying_transient_reads(rpc, sleep=t.sleep, clock=t.clock)
    with lib.read_deadline(t.now + 5), pytest.raises(lib.RpcError, match="RATE_LIMITED"):
        read("http://a", "getMasterchainInfo")
    assert rpc.calls == ["getMasterchainInfo"] * 2


def slow_primary_node(t, balance="0", watched_error=TimeoutError):
    """The primary answers each head read in 5 s with a fresh head; a watched node
    raises `watched_error` at once; every balance is `balance`."""
    calls = []

    def rpc(url, method, /, **params):
        calls.append((url, method))
        if url != "http://a":
            raise watched_error("watched node unreachable")
        if method == "getMasterchainInfo":
            t.now += 5
            return {"last": {"seqno": 9}}
        if method == "getBlockHeader":
            t.now += 5
            return {"gen_utime": int(t.now)}
        if method == "getAddressInformation":
            return {"state": "active", "balance": balance}
        raise AssertionError(method)

    return rpc, calls


def test_slow_early_safety_reads_do_not_hide_a_low_balance(monkeypatch):
    """The primary's two head reads take a whole pass: the next passes go on with
    the reads not reached, and the zero wallet balance stops the run."""
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))
    rpc, calls = slow_primary_node(t)
    driver = safety_driver(load_call(rpc, t), t, watch_rpc=["http://w"])
    reasons = []
    while not any(reasons):
        began = t.now
        reasons.append(driver.check_safety(WALLET, []))
        assert t.now - began <= elections.SAFETY_PASS_SECONDS
        assert len(reasons) < 6, f"no stop after {reasons}"
    assert "wallet balance 0.000 TOS is below the floor" in reasons[-1]
    assert ("http://w", "getMasterchainInfo") in calls


def test_slow_early_safety_reads_do_not_hide_a_silent_watched_node(monkeypatch):
    """Balances fine, the watched node never answers and the primary is slow: the
    watched node is still read, and its silence stops the run within the window."""
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))
    rpc, calls = slow_primary_node(t, balance=str(1000 * NANO))
    driver = safety_driver(load_call(rpc, t), t, watch_rpc=["http://w"])
    first, reason = t.now, None
    while reason is None:
        reason = driver.check_safety(WALLET, RELAYERS)
        assert t.now - first < 60, "the watched node was never read"
    assert reason.startswith("http://w ")
    assert t.now - first <= elections.UNANSWERED_STOP_SECONDS + elections.SAFETY_PASS_SECONDS
    assert {url for url, method in calls if method == "getAddressInformation"} == {"http://a"}


def test_every_safety_observation_is_read_across_passes(monkeypatch):
    """Each pass fits only part of the reads; within a few passes every head and
    balance has been read once more, and none is older than the window."""
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))

    def rpc(url, method, /, **params):
        t.now += 3
        return SafetyChain(t.clock)(url, method, **params)

    driver = safety_driver(load_call(rpc, t), t, watch_rpc=["http://w"])
    for _ in range(6):
        assert driver.check_safety(WALLET, RELAYERS) is None
    names = {name for name, *_ in driver.safety_checks(WALLET, RELAYERS)}
    assert set(driver.safety_seen) == names
    assert all(t.now - at < 30 for at in driver.safety_seen.values())


def test_an_observation_left_unread_for_the_window_stops(monkeypatch):
    """Whatever kept it unread, a required observation older than --unanswered-stop
    is a stop reason, even when every read this pass answered or was skipped."""
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))

    def rpc(url, method, /, **params):
        if method == "getAddressInformation" and params.get("address") == OWNER:
            raise lib.ReadDeadline("not started")
        return SafetyChain(t.clock)(url, method, **params)

    driver = safety_driver(rpc, t)
    assert driver.check_safety(WALLET, RELAYERS) is None
    t.now += 29
    assert driver.check_safety(WALLET, RELAYERS) is None
    t.now += 1
    reason = driver.check_safety(WALLET, RELAYERS)
    assert reason == "http://a (funding owner balance) has not been read for 30 s"


def test_slow_scans_do_not_starve_the_getter_fallback(monkeypatch):
    """Every scan is refused for a whole pass; ids near their grace are still asked
    of the getter on the next pass, which goes first, and are verified."""
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))
    calls = []

    def rpc(url, method, /, **params):
        calls.append(method)
        if method == "getTransactions":
            raise rate_limited(url, method)
        if method == "runGetMethod":
            return {"exit_code": 0, "stack": [["num", "-0x1"]]}
        raise AssertionError(method)

    driver = verify_driver(load_call(rpc, t))
    driver.clock = t.clock
    checks = []
    accept(driver, list(range(8)), t.now - 46, checks)
    passes = []
    for _ in range(3):
        began = t.now
        driver.verify(WALLET, checks)
        passes.append(t.now - began)
    assert all(p <= elections.VERIFY_PASS_SECONDS for p in passes)
    assert driver.counts["verified"] == 8 and checks == []
    assert calls.count("runGetMethod") == 8


def test_slow_getters_do_not_starve_the_scan(monkeypatch):
    """Getter reads that take a whole pass hand the next pass to the scan."""
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))
    calls = []

    def rpc(url, method, /, **params):
        calls.append(method)
        if method == "runGetMethod":
            t.now += 5
            return {"exit_code": 0, "stack": [["num", "0x0"]]}
        return []

    driver = verify_driver(load_call(rpc, t))
    driver.clock = t.clock
    driver.verify_first = "getters"
    driver.next_wallet_scan = 0
    checks = []
    accept(driver, list(range(8)), t.now - 46, checks)
    driver.verify(WALLET, checks)
    assert calls == ["runGetMethod"] and driver.verify_first == "scan"
    driver.verify(WALLET, checks)
    assert calls[1] == "getTransactions"


def qualified_verify_driver(rpc, t):
    driver = verify_driver(load_call(rpc, t))
    driver.clock = t.clock
    driver.args = argparse.Namespace(confirm_rpc="http://b")
    driver.counts = {"verified": 0, "refused": 0, "unconfirmed": 0}
    driver.stop = False
    driver.terminal = []
    driver.qualification = SimpleNamespace(
        native=None, terminal=lambda query, ok: driver.terminal.append((query, ok))
    )
    return driver


def test_qualified_verification_is_one_bounded_pass(monkeypatch):
    """Eight qualified ids, every processed? read refused: one verify() ends within
    VERIFY_PASS_SECONDS; the ids it did not try stay pending, not unconfirmed."""
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))
    calls = []

    def refusing(url, method, /, **params):
        calls.append(int(params["stack"][0][1]))
        raise rate_limited(url, method)

    driver = qualified_verify_driver(refusing, t)
    checks = [(t.now, list(range(8)), t.now + 60)]
    began = t.now
    driver.verify(WALLET, checks)
    assert t.now - began <= elections.VERIFY_PASS_SECONDS
    assert set(calls) == {0} and driver.stop is False
    pending = sorted(q for _, ids, _ in checks for q in ids)
    assert pending == list(range(8)) and driver.terminal == []
    # Past the grace only a read made can make an id unconfirmed.
    checks[:] = [(t.now, list(range(8)), t.now - 1)]
    calls.clear()
    driver.verify(WALLET, checks)
    assert driver.terminal == [(0, False)] and driver.counts["unconfirmed"] == 1
    assert sorted(q for _, ids, _ in checks for q in ids) == list(range(1, 8))


def test_a_two_source_confirmation_larger_than_one_pass_completes(monkeypatch):
    """--rpc answers processed in 4 s and --confirm-rpc in 2 s: a pair needs 6 s, more
    than one 5 s pass. The --rpc answer is kept and the next pass asks only the
    confirmation, so both ids verify well within their grace, none unconfirmed."""
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))
    reads = []

    def slow_pair(url, method, /, timeout=lib.RPC_TIMEOUT_SECONDS, **params):
        cost = 4 if url == "http://a" else 2
        reads.append((int(params["stack"][0][1]), url))
        t.now += min(cost, timeout)
        if timeout < cost:
            raise TimeoutError("timed out")
        return {"exit_code": 0, "stack": [["num", "-0x1"]]}

    driver = qualified_verify_driver(slow_pair, t)
    checks = [(t.now, [0, 1], t.now + 60)]
    began = t.now
    while checks and not driver.stop:
        pass_began = t.now
        driver.verify(WALLET, checks)
        assert t.now - pass_began <= elections.VERIFY_PASS_SECONDS
        assert t.now - began < 60, "the confirmations never completed"
    assert driver.terminal == [(0, True), (1, True)] and driver.counts["unconfirmed"] == 0
    assert reads.count((0, "http://a")) == 1 and reads.count((1, "http://a")) >= 1
    assert {(0, "http://b"), (1, "http://b")} <= set(reads)
    assert driver.qualified_first_source == set()


def test_an_id_a_pass_did_not_finish_leads_the_next_pass(monkeypatch):
    """An id --rpc keeps answering unprocessed in 4 s goes back in line; the id the
    pass cut short goes first next pass instead of behind it, and is verified."""
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))

    def rpc(url, method, /, timeout=lib.RPC_TIMEOUT_SECONDS, **params):
        query = int(params["stack"][0][1])
        cost = 4 if url == "http://a" else 0.5
        t.now += min(cost, timeout)
        if timeout < cost:
            raise TimeoutError("timed out")
        done = query == 1 or url != "http://a"
        return {"exit_code": 0, "stack": [["num", "-0x1" if done else "0x0"]]}

    driver = qualified_verify_driver(rpc, t)
    checks = [(t.now, [0, 1], t.now + 600)]
    for _ in range(4):
        driver.verify(WALLET, checks)
    assert driver.terminal == [(1, True)] and not driver.stop


def test_a_first_source_not_processed_is_not_confirmed(monkeypatch):
    """Both-source confirmation still holds: an id --rpc has not processed is never
    asked of --confirm-rpc and, past its grace, is unconfirmed."""
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))
    reads = []

    def pending_on_a(url, method, /, **params):
        reads.append(url)
        done = url != "http://a"
        return {"exit_code": 0, "stack": [["num", "-0x1" if done else "0x0"]]}

    driver = qualified_verify_driver(pending_on_a, t)
    checks = [(t.now, [0], t.now - 1)]
    driver.verify(WALLET, checks)
    assert reads == ["http://a"] and driver.terminal == [(0, False)]


def test_qualified_verification_reaches_every_id_across_passes(monkeypatch):
    """Both sources answer, each read in 2 s: a pass fits one id, and the untried
    ids are due again at once, so all eight are verified on both endpoints."""
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))
    reads = []

    def slow(url, method, /, timeout=lib.RPC_TIMEOUT_SECONDS, **params):
        reads.append((url, int(params["stack"][0][1])))
        t.now += min(2, timeout)
        if timeout < 2:
            raise TimeoutError("timed out")
        return {"exit_code": 0, "stack": [["num", "-0x1"]]}

    driver = qualified_verify_driver(slow, t)
    checks = [(t.now, list(range(8)), t.now + 600)]
    for _ in range(8):
        began = t.now
        driver.verify(WALLET, checks)
        assert t.now - began <= elections.VERIFY_PASS_SECONDS
    assert sorted(q for q, ok in driver.terminal if ok) == list(range(8)) and checks == []
    assert {url for url, _ in reads} == {"http://a", "http://b"}


GENESIS_ROOT, GENESIS_FILE = "00" * 32, "11" * 32
GENESIS_INFO = {
    "last": {"seqno": 9},
    "init": {
        "workchain": -1,
        "seqno": 0,
        "root_hash": base64.b64encode(bytes.fromhex(GENESIS_ROOT)).decode(),
        "file_hash": base64.b64encode(bytes.fromhex(GENESIS_FILE)).decode(),
    },
}


def qualified_safety_driver(rpc, t, **extra):
    driver = safety_driver(
        load_call(rpc, t),
        t,
        confirm_rpc="http://b",
        send_rpc=[],
        expected_genesis_root=GENESIS_ROOT,
        expected_genesis_file=GENESIS_FILE,
        **extra,
    )
    driver.fees = []
    driver.qualification = SimpleNamespace(
        observe_fees=lambda spent: driver.fees.append(spent) or False
    )
    driver.qualification_start_balances, driver.topped_up = {"total": 5 * 1000 * NANO}, 0
    return driver


def answering_in(t, seconds, genesis=GENESIS_INFO, balance=1000 * NANO):
    """Every read answers after `seconds`, cut by the transport timeout it is given."""
    calls = []

    def rpc(url, method, /, timeout=lib.RPC_TIMEOUT_SECONDS, **params):
        calls.append((url, method, params.get("address")))
        t.now += min(seconds, timeout)
        if timeout < seconds:
            raise TimeoutError("timed out")
        if method == "getMasterchainInfo":
            return genesis
        if method == "getBlockHeader":
            return {"gen_utime": int(t.now)}
        if method == "getAddressInformation":
            return {"state": "active", "balance": str(balance)}
        raise AssertionError(method)

    return rpc, calls


def test_the_qualified_genesis_check_fails_closed_within_the_pass(monkeypatch):
    """A qualified genesis read that keeps failing stops the run at once, within the
    safety pass; a wrong genesis stops it too."""
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))

    def refusing(url, method, /, **params):
        t.now += 1
        raise rate_limited(url, method)

    driver = qualified_safety_driver(refusing, t)
    began = t.now
    reason = driver.check_safety(WALLET, RELAYERS)
    assert t.now - began <= elections.SAFETY_PASS_SECONDS
    assert "RATE_LIMITED" in reason
    wrong = dict(GENESIS_INFO, init=dict(GENESIS_INFO["init"], seqno=1))
    rpc, _ = answering_in(t, 0, genesis=wrong)
    reason = qualified_safety_driver(rpc, t).check_safety(WALLET, RELAYERS)
    assert reason == "qualified RPC genesis does not match the explicit ceremony"


def test_a_qualified_safety_check_larger_than_one_pass_completes_across_passes(monkeypatch):
    """Two sources, four relayers, every read 2 s: the whole qualified observation
    needs 18 s, more than one 10 s pass. Passes resume where the last one stopped:
    nothing stops the run, every genesis and balance is read within the window, and
    the fee is observed once every balance has been read."""
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))
    rpc, calls = answering_in(t, 2)
    driver = qualified_safety_driver(rpc, t)
    relayers = [elections.Relayer(i, relayer_address(i)) for i in range(4)]
    for _ in range(12):
        began = t.now
        assert driver.check_safety(WALLET, relayers) is None
        assert t.now - began <= elections.SAFETY_PASS_SECONDS
    assert {url for url, method, _ in calls if method == "getMasterchainInfo"} >= {
        "http://a",
        "http://b",
    }
    assert driver.fees and driver.fees[-1] == 5 * 1000 * NANO - 5 * 1000 * NANO
    assert all(t.now - at < 30 for at in driver.safety_seen.values())


def test_the_qualified_fee_uses_each_relayers_top_ups_as_read(monkeypatch):
    """The fee is spent value: start balances plus top-ups minus balances, each
    relayer's top-ups taken as they stood when its balance was read."""
    t = FakeTime()
    rpc, _ = answering_in(t, 0, balance=900 * NANO)
    driver = qualified_safety_driver(rpc, t)
    relayers = [elections.Relayer(i, relayer_address(i)) for i in range(4)]
    driver.qualification_start_balances = {"total": 5 * 1000 * NANO}
    assert driver.qualified_fee_check(WALLET, relayers) is None and driver.fees == []
    driver.floor_check(WALLET, 0, "w")
    driver.topped_up_by = {relayers[0].address: 50 * NANO}
    for relayer in relayers:
        driver.floor_check(relayer.address, 0, "r")
    driver.topped_up_by = {relayers[0].address: 80 * NANO}  # read before this top-up
    assert driver.qualified_fee_check(WALLET, relayers) is None
    assert driver.fees == [5 * 100 * NANO + 50 * NANO]


def test_native_history_reads_take_the_load_budget(tmp_path, monkeypatch):
    """The native collector is built with an admission to the same budget, charged
    per endpoint attempt and bounded by the capture deadline."""
    import load_finality_collector
    import load_native_observer

    received = {}

    def collector(**fields):
        received.update(fields)
        return object()

    class Observer:
        def __init__(self, *_args, **_fields):
            pass

        def bootstrap(self):
            pass

        def start(self):
            pass

    monkeypatch.setattr(load_finality_collector, "NativeCollector", collector)
    monkeypatch.setattr(load_native_observer, "NativeObserver", Observer)
    t = FakeTime()
    admitted = []
    call = elections.load_rpc(
        argparse.Namespace(rpc_budget="2/10"), lambda *a, **k: {}, clock=t.clock, sleep=t.sleep
    )
    call.budget.on_admit = lambda url, now: admitted.append((url, now))
    obj = object.__new__(elections.LoadDriver)
    obj.chain = elections.Chain("http://a", call)
    obj.args = SimpleNamespace(
        duration=120,
        native_poll_seconds=None,
        native_verifier="helper",
        native_verifier_sha256="11" * 32,
        native_anchor="anchor",
        native_anchor_sha256="22" * 32,
        native_liteserver="lite",
        native_wallet_code_hash="33" * 32,
        rpc="http://a",
        confirm_rpc="http://b",
        native_cutoff_policy=None,
        native_slo_population=None,
    )
    obj.global_id = 2
    obj.qualification = SimpleNamespace(
        guard=threading.RLock(),
        run=tmp_path,
        halt=lambda _: None,
        event=lambda *a, **k: None,
        attach_native=lambda _: None,
    )
    obj.start_native_observer("public-wallet")
    admit = received["admit"]
    assert admit("http://a", t.now + 30) and admit("http://b", t.now + 30)
    assert admit("http://a", t.now + 30)
    assert admitted == [("http://a", 1000.0), ("http://b", 1000.0), ("http://a", 1000.0)]
    # The window is full: a third read of http://a fits only after 10 s.
    assert not admit("http://a", t.now + 5) and t.now == 1000.0
    assert admit("http://a", t.now + 30) and admitted[-1][1] > 1010.0
    # A driver whose call has no budget gives the collector none.
    obj.chain = elections.Chain("http://a", lambda *a, **k: {})
    assert obj.native_admission() is None


# ------------------------------------------------------------- relayer polls


@pytest.mark.parametrize(
    "relayers, interval", [(1, 0.5), (2, 0.5), (4, 1.0), (8, 2.0), (16, 4.0), (64, 16.0)]
)
def test_the_poll_interval_grows_with_the_relayers(relayers, interval):
    assert elections.seqno_poll_interval(relayers) == interval
    assert relayers / elections.seqno_poll_interval(relayers) <= elections.SEQNO_POLLS_PER_SECOND


def test_the_poll_interval_needs_a_relayer():
    with pytest.raises(lib.TestnetError):
        elections.seqno_poll_interval(0)


@pytest.mark.parametrize("count", [8, 64])
def test_seqno_reads_stay_bounded_as_relayers_grow(monkeypatch, count):
    """Every relayer stays in flight for a minute (its seqno never moves): the reads
    per second stay at SEQNO_POLLS_PER_SECOND whatever the count."""
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))
    relayers = [elections.Relayer(i, relayer_address(i)) for i in range(count)]
    for relayer in relayers:
        relayer.inflight = {"seqno": 0, "ids": [relayer.index], "expires": 10**9, "poll_at": 0}
    driver = object.__new__(elections.LoadDriver)
    reads = []
    driver.try_seqno = lambda relayer: reads.append(relayer.index) or 0
    start = t.now
    while t.now < start + 60:
        driver.poll_relayers(relayers, [])
        t.now += elections.POLL_SECONDS
    # One burst at the start, then the steady rate.
    assert len(reads) <= count + 60 * elections.SEQNO_POLLS_PER_SECOND
    assert all(relayer.inflight for relayer in relayers)


def test_a_relayer_is_first_read_after_its_settle_time_and_then_settles(monkeypatch):
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))
    relayer = elections.Relayer(0, relayer_address(0))
    relayer.inflight = {
        "seqno": 4,
        "ids": [7],
        "expires": t.now + 65,
        "poll_at": t.now + elections.FIRST_SEQNO_POLL,
    }
    driver = object.__new__(elections.LoadDriver)
    driver.counts = {"batches_accepted": 0}
    driver.try_seqno = lambda relayer: 5
    checks = []
    assert driver.poll_relayers([relayer], checks) == 0
    t.now += elections.FIRST_SEQNO_POLL
    assert driver.poll_relayers([relayer], checks) == 1
    assert relayer.inflight is None and relayer.seqno == 5
    assert driver.counts["batches_accepted"] == 1 and [c[1] for c in checks] == [[7]]


def test_an_expired_external_still_fails_when_polled_less_often(monkeypatch):
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))
    relayer = elections.Relayer(0, relayer_address(0))
    relayer.inflight = {"seqno": 4, "ids": [7], "expires": t.now + 65, "poll_at": t.now}
    driver = object.__new__(elections.LoadDriver)
    driver.args = argparse.Namespace(max_retries=5)
    driver.counts = {"batches_failed": 0, "externals_failed": 0, "externals_throttled": 0}
    driver.try_seqno = lambda relayer: 4
    driver.watched_ids, driver.watched_hashes = {7: "aa" * 32}, {"aa" * 32: 7}
    while relayer.inflight:
        driver.poll_relayers([relayer], [])
        t.now += elections.POLL_SECONDS
    assert t.now <= 1000 + 65 + elections.seqno_poll_interval(1) + elections.POLL_SECONDS
    assert driver.counts["batches_failed"] == 1 and driver.watched_ids == {}


# ------------------------------------------------------------- wallet scans


def request_cell(query_id):
    return lib.cell_from_bits(format(query_id, "023b") + "1" * 9, [lib.cell_from_bits("")])


def request_hash(query_id):
    return request_cell(query_id).hash().hex()


def wallet_tx(lt, prev_lt, query_id=None, success=True, action=True, bounced=False):
    """A getTransactions entry of the wallet, with a real transaction cell layout."""
    if query_id is None:
        in_msg = lib.cell_from_bits("0" * 12)
    else:
        body = lib.cell_from_bits(
            format(elections.SUBMIT_OP, "032b") + "0" * 64,
            [request_cell(query_id), lib.cell_from_bits("1" * 32)],
        )
        in_msg = lib.cell_from_bits("0" * 12, [body])
    messages = lib.cell_from_bits("10", [in_msg])
    root = lib.cell_from_bits(
        "0111" + "0" * 256 + format(lt, "064b") + "0" * 256 + format(prev_lt, "064b") + "0" * 32,
        [messages],
    )
    return {
        "data": base64.b64encode(lib.serialize_boc(root)).decode(),
        "transaction_id": {"lt": str(lt)},
        "in_msg": {"kind": "internal", "bounced": bounced},
        "compute": {"success": success},
        "action": {"success": action} if success else None,
    }


class WalletChain:
    """The wallet's transactions newest first, paged by lt; processed? per id."""

    def __init__(self):
        self.txs, self.recorded, self.calls = [], set(), []

    def execute(self, query_id, success=True):
        lt = 1000 + 10 * len(self.txs)
        prev = self.txs[0]["lt"] if self.txs else 0
        self.txs.insert(0, {"lt": lt, "tx": wallet_tx(lt, prev, query_id, success)})
        if success:
            self.recorded.add(query_id)

    def __call__(self, url, method, /, **params):
        self.calls.append(method)
        if method == "getTransactions":
            start = 0
            if "lt" in params:
                start = next(i for i, e in enumerate(self.txs) if e["lt"] == int(params["lt"]))
            return [e["tx"] for e in self.txs[start : start + params["limit"]]]
        if method == "runGetMethod" and params["method"] == "processed?":
            done = int(params["stack"][0][1]) in self.recorded
            return {"exit_code": 0, "stack": [["num", "-0x1" if done else "0x0"]]}
        raise AssertionError(method)


def verify_driver(chain, seen_lt=0, rate=1.25):
    driver = object.__new__(elections.LoadDriver)
    driver.chain = elections.Chain("http://a", chain)
    driver.counts = {"verified": 0, "refused": 0}
    driver.wallet_seen_lt = seen_lt
    driver.scan_rate = rate
    return driver


def accept(driver, ids, now, checks):
    driver.request_hashes = {q: request_hash(q) for q in ids}
    driver.watch(ids)
    checks.append((now, ids, now + elections.EXECUTION_GRACE))


def test_the_request_hash_of_an_executed_submission_is_read():
    assert elections.executed_request_hash(wallet_tx(10, 0, 7)) == request_hash(7)
    assert elections.transaction_cursor(wallet_tx(30, 20, 7))[:2] == (30, 20)
    for tx in (
        wallet_tx(10, 0, 7, success=False),
        wallet_tx(10, 0, 7, action=False),
        wallet_tx(10, 0, 7, bounced=True),
        wallet_tx(10, 0),
        {**wallet_tx(10, 0, 7), "data": "not base64!"},
    ):
        assert elections.executed_request_hash(tx) is None


@pytest.mark.parametrize("batches", [4, 64])
def test_accepted_batches_cost_one_read_per_scan_not_one_each(monkeypatch, batches):
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))
    chain = WalletChain()
    driver = verify_driver(chain, rate=5)
    checks = []
    ids = list(range(batches))
    for q in range(0, batches, 4):
        accept(driver, ids[q : q + 4], t.now, checks)
    for q in ids:
        chain.execute(q)
    driver.verify(WALLET, checks)
    assert driver.counts == {"verified": batches, "refused": 0} and checks == []
    # One page holds them all at this rate, or a few pages: O(1) in the batch count.
    expected = -(-batches // elections.wallet_scan_limit(5))
    assert chain.calls == ["getTransactions"] * expected
    assert expected <= elections.WALLET_PAGES_PER_SCAN
    assert driver.watched_hashes == {} and driver.executed_ids == set()


def test_a_scan_pages_back_to_the_last_lt_seen(monkeypatch):
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))
    chain = WalletChain()
    chain.execute(None)  # older history, already seen
    seen = chain.txs[0]["lt"]
    driver = verify_driver(chain, seen_lt=seen, rate=1.25)
    limit = elections.wallet_scan_limit(1.25)
    checks = []
    accept(driver, list(range(limit + 5)), t.now, checks)
    for q in range(limit + 5):
        chain.execute(q)
    driver.verify(WALLET, checks)
    assert chain.calls == ["getTransactions", "getTransactions"]
    assert driver.counts["verified"] == limit + 5
    assert driver.wallet_seen_lt == chain.txs[0]["lt"]
    # Nothing new: the next scan reads one page and stops at the last lt seen.
    t.now += elections.VERIFY_SCAN_SECONDS
    accept(driver, [999], t.now, checks)
    driver.verify(WALLET, checks)
    assert chain.calls[2:] == ["getTransactions"] and driver.counts["verified"] == limit + 5


def test_an_unseen_id_waits_then_asks_the_getter_near_the_grace(monkeypatch):
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))
    chain = WalletChain()
    driver = verify_driver(chain)
    checks = []
    accept(driver, [1, 2], t.now, checks)
    chain.execute(1)
    chain.recorded.add(2)  # executed, but missed by the scans (for example skipped pages)
    driver.verify(WALLET, checks)
    assert driver.counts["verified"] == 1 and [c[1] for c in checks] == [[2]]
    getter_calls = []
    while checks:
        t.now += 1
        before = len(chain.calls)
        driver.verify(WALLET, checks)
        getter_calls += [c for c in chain.calls[before:] if c == "runGetMethod"]
        assert t.now < 1000 + elections.EXECUTION_GRACE + 10
    assert driver.counts == {"verified": 2, "refused": 0}
    assert len(getter_calls) == 1
    assert t.now >= 1000 + elections.EXECUTION_GRACE - elections.VERIFY_FALLBACK_SECONDS


def test_an_id_the_wallet_never_records_is_refused_after_the_grace(monkeypatch):
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))
    chain = WalletChain()
    driver = verify_driver(chain)
    checks = []
    accept(driver, [3], t.now, checks)
    chain.execute(3, success=False)
    while checks:
        driver.verify(WALLET, checks)
        t.now += 1
    assert driver.counts == {"verified": 0, "refused": 1}
    assert t.now >= 1000 + elections.EXECUTION_GRACE
    assert driver.watched_hashes == {}


def test_a_failed_scan_is_tried_again(monkeypatch):
    t = FakeTime()
    monkeypatch.setattr(elections, "time", SimpleNamespace(time=t.clock))
    chain = WalletChain()
    driver = verify_driver(chain)
    checks = []
    accept(driver, [5], t.now, checks)
    chain.execute(5)
    real = chain.__call__
    failures = [rate_limited(method="getTransactions")]

    def flaky(url, method, /, **params):
        if failures:
            raise failures.pop()
        return real(url, method, **params)

    driver.chain = elections.Chain("http://a", flaky)
    driver.verify(WALLET, checks)
    assert driver.counts["verified"] == 0 and checks
    t.now += elections.VERIFY_SCAN_SECONDS
    driver.verify(WALLET, checks)
    assert driver.counts["verified"] == 1 and checks == []


@pytest.mark.parametrize("rate, limit", [(0.1, 16), (1.25, 16), (5, 38), (40, 100)])
def test_the_page_is_sized_to_the_rate(rate, limit):
    assert elections.wallet_scan_limit(rate) == limit


# ------------------------------------------------------------- whole run


class LoadChain:
    """A fake node for a whole ordinary run: a relayer's seqno moves SETTLE seconds
    after its external is sent and the wallet executes its batches at once."""

    SETTLE = 3.0

    def __init__(self, t):
        self.t, self.driver, self.calls = t, None, []
        self.wallet = WalletChain()
        self.relayers = {}

    def __call__(self, url, method, /, **params):
        self.calls.append((self.t.now, method))
        if method == "getMasterchainInfo":
            return {"last": {"seqno": 9}}
        if method == "getBlockHeader":
            return {"gen_utime": int(self.t.now)}
        if method == "getAddressInformation":
            return {"state": "active", "balance": str(1000 * NANO)}
        if method == "sendBoc":
            return {}
        if method == "getTransactions":
            return self.wallet(url, method, **params)
        if method == "runGetMethod":
            if params["method"] == "get_required_value":
                return {"exit_code": 0, "stack": [["num", hex(NANO // 10)]]}
            if params["method"] == "processed?":
                return self.wallet(url, method, **params)
            if params["method"] == "seqno":
                relayer = self.relayers[params["address"]]
                flight = relayer.inflight
                sent = flight and flight["expires"] - elections.EXTERNAL_TTL - 5
                if flight and self.t.now >= sent + self.SETTLE:
                    for q in flight["ids"]:
                        if q not in self.wallet.recorded:
                            self.wallet.execute(q)
                    return {"exit_code": 0, "stack": [["num", hex(flight["seqno"] + 1)]]}
                return {"exit_code": 0, "stack": [["num", hex(relayer.seqno)]]}
        raise AssertionError(method)


def run_whole_load(module, tmp_path, monkeypatch, rate, relayers=8, duration=120):
    """A fake-time ordinary run; returns (calls per method per second, summary)."""
    t = FakeTime(1_700_000_000.0)
    fake_time = SimpleNamespace(
        time=t.clock,
        monotonic=t.clock,
        sleep=t.sleep,
        strftime=time.strftime,
        gmtime=time.gmtime,
        monotonic_ns=time.monotonic_ns,
    )
    monkeypatch.setattr(module, "time", fake_time)
    chain = LoadChain(t)
    state = tmp_path / "state"
    args = argparse.Namespace(
        ceremony=str(tmp_path / "ceremony"),
        tos_root=str(tmp_path / "tos"),
        fift=str(tmp_path / "tos" / "build" / "crypto" / "fift"),
        rpc="http://fake",
        key_tool="tos-pq-key",
        state=str(state),
        actions_per_batch=254,
        transfers="skip",
        transfer_nanotos=50_000,
        wallet_timeout=3600,
        relayers=relayers,
        send_rpc=None,
        watch_rpc=None,
        dry_run=False,
        previous_ceremony=[],
        funding_owner="node-1",
        owner_floor="1",
        wallet_floor="1",
        relayer_floor="1",
        relayer_amount="50",
        deploy_amount="50",
        batches_per_second=rate,
        target_gas_per_block=None,
        duration=duration,
        measure_seconds=1,
        max_retries=5,
        unanswered_stop=30.0,
    )

    def ensure_keys(self, count):
        lib.private_dir(state)
        self.timeout = 3600
        out = [module.Relayer(i, relayer_address(i)) for i in range(count)]
        chain.relayers.update({r.address: r for r in out})
        return WALLET, out

    def fift(self, program, cwd):
        import re

        out = []
        for qid in (int(m) for m in re.findall(r"^(\d+) \d+ request", program, re.M)):
            (cwd / f"req-{qid}.boc").write_bytes(b"request")
            out.append(f"REQ {qid} {request_hash(qid)}")
        for name in re.findall(r'"(ext-[^"]+)" B>file', program):
            (cwd / name).write_bytes(b"external")
        return "\n".join(out) + "\n"

    def sign(argv, **kwargs):
        return module.subprocess.CompletedProcess(argv, 0, "cd" * 2420, "")

    monkeypatch.setattr(module.LoadDriver, "ensure_keys", ensure_keys)
    monkeypatch.setattr(module.LoadDriver, "fift", fift)
    monkeypatch.setattr(module.LoadDriver, "deploy", lambda self, wallet, relayers: None)
    monkeypatch.setattr(module.LoadDriver, "funding_owner", lambda self: ("node-1", OWNER))
    # The refill thread runs on real time; its reads are counted separately.
    monkeypatch.setattr(module.LoadDriver, "refill", lambda self, relayers, done: None)
    monkeypatch.setattr(module, "record_fresh_wallets", lambda *a: None)
    monkeypatch.setattr(lib, "run", sign)
    rpc = chain
    if hasattr(module, "load_rpc"):
        rpc = module.load_rpc(
            argparse.Namespace(rpc_budget="200/10"), chain, clock=t.clock, sleep=t.sleep
        )
    driver = module.LoadDriver(args, module.Chain("http://fake", rpc), 2)
    driver.clock = t.clock
    try:
        summary = driver.run()
    finally:
        driver.close()
    start = min(at for at, m in chain.calls if m == "sendBoc")
    window = [m for at, m in chain.calls if start <= at < start + duration]
    per_second = {m: window.count(m) / duration for m in sorted(set(window))}
    return per_second, summary


@pytest.mark.parametrize("rate", [1.25, 5.0])
def test_a_whole_run_keeps_its_reads_within_the_budget(tmp_path, monkeypatch, capsys, rate):
    per_second, summary = run_whole_load(elections, tmp_path, monkeypatch, rate)
    reads = sum(v for m, v in per_second.items() if m != "sendBoc")
    total = sum(per_second.values())
    with capsys.disabled():
        print(f"\nload {rate} batches/s, 8 relayers: {total:.2f} req/s {per_second}")
    assert summary["stop_reason"] == "duration reached"
    assert summary["verified"] == summary["batches_accepted"] >= rate * 100
    assert summary["refused"] == summary["unconfirmed"] == summary["batches_failed"] == 0
    # Relayer reads stay within SEQNO_POLLS_PER_SECOND; execution costs one scan
    # per VERIFY_SCAN_SECONDS; with the refill's 8 balance reads per 5 s on top this
    # is far inside the default budget of 20 per second.
    assert reads + 8 / 5 < 10
    assert per_second.get("runGetMethod", 0) <= elections.SEQNO_POLLS_PER_SECOND + 0.5
