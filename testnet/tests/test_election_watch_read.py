"""The election watch's reader: six requests, eleven rows, no network.

Two fake sources answer from fixed data; every test changes one thing."""

import copy
import json
import subprocess
import types

import election_watch as watch
import election_watch_read as read
import pytest

SHARD = "-9223372036854775808"
ZERO = (-1, SHARD, 0, "zero-root", "zero-file")
ELECTOR = "-1:" + "3" * 64
S = 1797940800
E = 1797984000
CLOSE = 1797976800
POOLS = {name: format(i + 1, "064x") for i, name in enumerate("ABCD")}
ROSTER = {"commit": "c" * 40, "seats": POOLS}
CONFIG = read.Config(("http://one/jsonRPC", "http://two/jsonRPC"), ZERO, ELECTOR)


def full_id(seqno, tag=""):
    return {
        "workchain": -1,
        "shard": SHARD,
        "seqno": seqno,
        "root_hash": f"r{seqno}{tag}",
        "file_hash": f"f{seqno}{tag}",
    }


def num(value):
    return ["num", str(value)]


def stack(members=(), election=E, close=CLOSE, finished=0, failed=0):
    rest = ["list", {"elements": []}]
    for pool in reversed(list(members)):
        detail = ["tuple", {"elements": [num(10**13), num(196608), num(7), num(9)]}]
        item = ["tuple", {"elements": [num(int(POOLS[pool], 16)), detail]}]
        rest = ["tuple", {"elements": [item, rest]}]
    if not election:
        return [num(0), num(0), rest, num(0), num(0), num(0), num(0)]
    return [
        num(finished),
        num(failed),
        rest,
        num(len(members) * 10**13),
        num(10**13),
        num(close),
        num(election),
    ]


class Source:
    """One source: its newest height, block times, and the getter's answer."""

    def __init__(self, head=5000, members="BCD", election=E):
        self.head = head
        self.lag = 5
        self.tag = ""
        self.init = dict(zip(("workchain", "shard", "seqno", "root_hash", "file_hash"), ZERO))
        self.stack = stack(members, election)
        self.fail = set()
        self.exit_code = 0
        self.getter_block = None

    def answer(self, method, params):
        if method in self.fail:
            raise read.ReadError(method)
        if method == "getMasterchainInfo":
            assert params == {}
            return {"last": full_id(self.head, self.tag), "init": self.init, "state_root_hash": "x"}
        if method == "getBlockHeader":
            assert params == {"workchain": -1, "shard": SHARD, "seqno": self.head}
            return {"id": full_id(params["seqno"], self.tag), "gen_utime": S - self.lag}
        assert method == "runGetMethod"
        assert set(params) == {"address", "method", "stack", "seqno"}
        assert params["address"] == ELECTOR and params["method"] == "participant_list_extended"
        assert params["stack"] == []
        block = self.getter_block or full_id(
            params["seqno"], self.tag if params["seqno"] == self.head else ""
        )
        return {"exit_code": self.exit_code, "block_id": block, "stack": self.stack, "gas_used": 1}


class Net:
    def __init__(self):
        self.one, self.two = Source(), Source()
        self.calls = []
        self.roster_calls = 0
        self.roster = ROSTER

    def rpc(self, url, method, /, **params):
        self.calls.append((url, method, params.get("seqno")))
        source = self.one if url == CONFIG.urls[0] else self.two
        return source.answer(method, params)

    def get_roster(self):
        self.roster_calls += 1
        if isinstance(self.roster, Exception):
            raise self.roster
        return self.roster

    def observe(self, clock_synced=True, high_water=0, config=CONFIG, r=S):
        return read.observe(
            S,
            r,
            config,
            clock_synced=clock_synced,
            high_water=high_water,
            roster=self.get_roster,
            rpc=self.rpc,
        )

    def methods(self):
        return [m for _, m, _ in self.calls]


def reason(record):
    assert (
        record["s"] == S
        and record["status"] == watch.UNUSABLE
        and set(record) == {"s", "r", "status", "reason"}
    )
    return record["reason"]


def test_row_11_usable_with_six_requests_in_order():
    net = Net()
    record = net.observe()
    assert record == {
        "s": S,
        "r": S,
        "status": watch.USABLE,
        "b": {"seqno": 5000, "root_hash": "r5000", "file_hash": "f5000", "utime": S - 5},
        "election": E,
        "close": CLOSE,
        "members": sorted(POOLS[m] for m in "BCD"),
        "roster": ROSTER,
    }
    one, two = CONFIG.urls
    assert net.calls == [
        (one, "getMasterchainInfo", None),
        (one, "getBlockHeader", 5000),
        (two, "getMasterchainInfo", None),
        (two, "getBlockHeader", 5000),
        (one, "runGetMethod", 5000),
        (two, "runGetMethod", 5000),
    ]
    assert watch.check_record(copy.deepcopy(record), watch.Params()) == record


def test_the_record_is_accepted_by_the_decision_function():
    state = watch.new_state()
    assert watch.advance(state, Net().observe()) == []
    assert state["high_water"] == 5000 and str(E) in state["elections"]


def test_b_is_the_lower_head_and_the_higher_source_proves_it():
    net = Net()
    net.two.head = 5003
    record = net.observe()
    assert record["b"]["seqno"] == 5000 and record["b"]["utime"] == S - 5
    assert [c for c in net.calls if c[1] == "runGetMethod"] == [
        (CONFIG.urls[0], "runGetMethod", 5000),
        (CONFIG.urls[1], "runGetMethod", 5000),
    ]
    net = Net()
    net.one.head = 5003
    net.one.lag, net.two.lag = 2, 9
    record = net.observe()
    assert record["b"]["seqno"] == 5000 and record["b"]["utime"] == S - 9


def test_no_election_needs_no_roster():
    net = Net()
    net.one.stack = net.two.stack = stack(election=0)
    net.roster = watch.WatchError("unreadable")
    record = net.observe()
    assert record["status"] == watch.USABLE and record["election"] == 0
    assert record["members"] == [] and record["roster"] is None and record["close"] == 0
    assert net.roster_calls == 0


def test_row_1_clock_sends_nothing():
    for value in (False, None, 1, "yes"):
        net = Net()
        assert reason(net.observe(clock_synced=value)) == "clock"
        assert net.calls == []


@pytest.mark.parametrize("which,label", [("one", "S1"), ("two", "S2")])
@pytest.mark.parametrize("method", ["getMasterchainInfo", "getBlockHeader"])
def test_row_2_a_failed_head_request(which, label, method):
    net = Net()
    getattr(net, which).fail.add(method)
    assert reason(net.observe()) == f"source unreachable ({label})"
    assert "runGetMethod" not in net.methods()


def test_row_2_names_the_first_source_when_both_fail():
    net = Net()
    net.one.fail.add("getMasterchainInfo")
    net.two.fail.add("getMasterchainInfo")
    assert reason(net.observe()) == "source unreachable (S1)"
    # The second source was still asked: both heads are read before judging.
    assert net.methods() == ["getMasterchainInfo", "getMasterchainInfo"]


def test_row_2_a_header_of_another_block_than_the_head():
    net = Net()
    original = net.two.answer

    def answer(method, params):
        out = original(method, params)
        if method == "getBlockHeader":
            out["id"]["file_hash"] = "other"
        return out

    net.two.answer = answer
    assert reason(net.observe()) == "source unreachable (S2)"


@pytest.mark.parametrize(
    "change",
    [
        lambda info: info.pop("last"),
        lambda info: info["last"].pop("file_hash"),
        lambda info: info["last"].update(seqno="5000"),
        lambda info: info["last"].update(seqno=True),
        lambda info: info["last"].update(seqno=-1),
        lambda info: info["last"].update(workchain=0),
        lambda info: info["last"].update(shard="8000000000000000"),
        lambda info: info["last"].update(root_hash=""),
        lambda info: info.pop("init"),
    ],
)
def test_row_2_a_malformed_head(change):
    net = Net()
    original = net.one.answer

    def answer(method, params):
        out = copy.deepcopy(original(method, params))
        if method == "getMasterchainInfo":
            change(out)
        return out

    net.one.answer = answer
    assert reason(net.observe()) == "source unreachable (S1)"


def test_row_2_a_source_whose_newest_block_is_not_a_masterchain_block():
    """Head and header agree with each other, on a block of another chain."""
    for field, value in (("workchain", 0), ("shard", "8000000000000000")):
        net = Net()
        original = net.one.answer

        def answer(method, params, original=original, field=field, value=value):
            out = copy.deepcopy(original(method, params))
            if method == "getMasterchainInfo":
                out["last"][field] = value
            if method == "getBlockHeader":
                out["id"][field] = value
            return out

        net.one.answer = answer
        assert reason(net.observe()) == "source unreachable (S1)"


def test_a_block_id_is_complete_or_refused():
    good = full_id(7)
    assert read.block_id(good) == (-1, SHARD, 7, "r7", "f7")
    for change in (
        {"root_hash": ""},
        {"file_hash": ""},
        {"root_hash": None},
        {"file_hash": 5},
        {"shard": 1},
        {"seqno": -1},
        {"seqno": True},
        {"seqno": "7"},
        {"workchain": True},
        {"workchain": "-1"},
    ):
        with pytest.raises(read.ReadError):
            read.block_id({**good, **change})
    for value in (None, [], "x", 5):
        with pytest.raises(read.ReadError):
            read.block_id(value)


@pytest.mark.parametrize("utime", [None, "1797940795", True, -1, 1.5])
def test_row_2_a_header_without_a_time(utime):
    net = Net()
    original = net.one.answer

    def answer(method, params):
        out = original(method, params)
        if method == "getBlockHeader":
            out["gen_utime"] = utime
        return out

    net.one.answer = answer
    assert reason(net.observe()) == "source unreachable (S1)"


@pytest.mark.parametrize("which,label", [("one", "S1"), ("two", "S2")])
def test_row_3_another_zero_state(which, label):
    net = Net()
    getattr(net, which).init = dict(getattr(net, which).init, file_hash="other-chain")
    assert reason(net.observe()) == f"wrong chain ({label})"
    assert "runGetMethod" not in net.methods()


def test_row_4_staleness_boundaries():
    net = Net()
    net.two.lag = 300
    assert net.observe()["status"] == watch.USABLE
    net = Net()
    net.two.lag = 301
    assert reason(net.observe()) == "source stale (S2, 301 s)"
    assert "runGetMethod" not in net.methods()
    net = Net()
    net.one.lag = -60
    assert net.observe()["status"] == watch.USABLE
    net = Net()
    net.one.lag = -61
    assert reason(net.observe()) == "source stale (S1, -61 s)"


def test_row_4_is_measured_at_the_time_of_the_read_not_at_the_slot():
    """Read 110 s into the slot: a head 5 s old then is fresh, and one that was
    290 s old at the slot is 400 s old now."""
    r = S + 110
    net = Net()
    net.one.lag = net.two.lag = -105
    record = net.observe(r=r)
    assert record["status"] == watch.USABLE and record["r"] == r and record["b"]["utime"] == S + 105
    assert watch.check_record(record, watch.Params()) == record
    net = Net()
    net.one.lag = 290
    out = net.observe(r=r)
    assert reason(out) == "source stale (S1, 400 s)" and out["r"] == r
    net = Net()
    net.one.lag, net.two.lag = 190, -170
    assert net.observe(r=r)["status"] == watch.USABLE, (
        "exactly 300 s old and exactly 60 s ahead pass"
    )
    net = Net()
    net.two.lag = 191
    assert reason(net.observe(r=r)) == "source stale (S2, 301 s)"
    net = Net()
    net.two.lag = -171
    assert reason(net.observe(r=r)) == "source stale (S2, -61 s)"


@pytest.mark.parametrize("r", [S - 1, S + 120, S + 300, True, None, float(S)])
def test_outside_the_deadline_nothing_is_sent_and_there_is_no_record(r):
    net = Net()
    assert net.observe(r=r) is None
    assert net.observe(r=r, clock_synced=False) is None
    assert net.calls == [] and net.roster_calls == 0


def test_a_read_time_is_an_integer_even_at_slot_zero():
    net = Net()
    out = read.observe(
        0, True, CONFIG, clock_synced=True, high_water=0, roster=net.get_roster, rpc=net.rpc
    )
    assert out is None and net.calls == []


def test_the_last_second_of_the_deadline_is_still_read():
    net = Net()
    net.one.lag = net.two.lag = -115
    assert net.observe(r=S + 119)["status"] == watch.USABLE


def test_an_unusable_record_is_accepted_by_the_decision_function():
    net = Net()
    net.two.fail.add("getMasterchainInfo")
    state = watch.new_state()
    watch.advance(state, net.observe(r=S + 7))
    assert state["slots"][str(S)] == {
        "s": S,
        "r": S + 7,
        "status": watch.UNUSABLE,
        "reason": "source unreachable (S2)",
    }


def test_row_3_comes_before_row_4():
    net = Net()
    net.one.lag = 9000
    net.two.init = dict(net.two.init, root_hash="other")
    assert reason(net.observe()) == "wrong chain (S2)"


def test_row_5_gap_boundaries():
    net = Net()
    net.two.head = 5050
    assert net.observe()["status"] == watch.USABLE
    for which in ("one", "two"):
        net = Net()
        getattr(net, which).head = 5051
        assert reason(net.observe()) == "source behind"
        assert "runGetMethod" not in net.methods()


def test_row_6_same_height_different_block():
    net = Net()
    net.two.tag = "-fork"
    assert reason(net.observe()) == "sources disagree"
    assert "runGetMethod" not in net.methods()


def test_row_7_no_progress_boundaries():
    net = Net()
    assert net.observe(high_water=4999)["status"] == watch.USABLE
    net = Net()
    assert reason(net.observe(high_water=5000)) == "no progress"
    assert "runGetMethod" not in net.methods()


def test_row_8_the_higher_source_holds_another_block_at_b():
    """Different heights, so row 6 cannot see it: only the getter's block id can."""
    net = Net()
    net.two.head = 5002
    net.two.getter_block = full_id(5000, "-fork")
    assert reason(net.observe()) == "read failed or sources disagree"


@pytest.mark.parametrize("which", ["one", "two"])
@pytest.mark.parametrize(
    "change",
    [
        lambda source: source.fail.add("runGetMethod"),
        lambda source: setattr(source, "exit_code", 11),
        lambda source: setattr(source, "exit_code", None),
        lambda source: setattr(source, "exit_code", False),
        lambda source: setattr(source, "exit_code", "0"),
        lambda source: setattr(source, "getter_block", full_id(5001)),
        lambda source: setattr(source, "getter_block", {"seqno": 5000}),
        lambda source: setattr(source, "stack", None),
        lambda source: setattr(source, "stack", stack("BCD")[:6]),
    ],
)
def test_row_8_a_failed_getter(which, change):
    net = Net()
    change(getattr(net, which))
    assert reason(net.observe()) == "read failed or sources disagree"
    assert net.roster_calls == 0


@pytest.mark.parametrize(
    "other",
    [
        stack("BC"),
        stack("BCD", election=E + 86400),
        stack("BCD", close=CLOSE + 1),
        stack("BCD", finished=1),
        stack(election=0),
    ],
)
def test_row_9_the_two_answers_differ(other):
    net = Net()
    net.two.stack = other
    assert reason(net.observe()) == "answers differ"
    assert net.roster_calls == 0


def test_member_order_does_not_make_answers_differ():
    net = Net()
    net.one.stack, net.two.stack = stack("BCD"), stack("DCB")
    assert net.observe()["status"] == watch.USABLE


@pytest.mark.parametrize(
    "roster",
    [
        watch.WatchError("not in the pinned commit"),
        {"commit": "", "seats": POOLS},
        {"commit": "c" * 40, "seats": {}},
        {"commit": "c" * 40, "seats": {"A": POOLS["A"], "B": POOLS["A"]}},
        None,
    ],
)
def test_row_10_an_unusable_roster(roster):
    net = Net()
    net.roster = roster
    assert reason(net.observe()) == "roster"
    assert net.roster_calls == 1 and len(net.calls) == 6


def test_never_more_than_six_requests_and_none_repeated():
    for change in (
        lambda n: None,
        lambda n: n.one.fail.add("runGetMethod"),
        lambda n: n.two.fail.add("getBlockHeader"),
        lambda n: setattr(n.two, "head", 5040),
    ):
        net = Net()
        change(net)
        net.observe()
        assert len(net.calls) <= 6 and len(set(net.calls)) == len(net.calls)


def test_the_configuration_is_checked():
    for config in (
        read.Config((CONFIG.urls[0], CONFIG.urls[0]), ZERO, ELECTOR),
        read.Config((CONFIG.urls[0], ""), ZERO, ELECTOR),
        read.Config(CONFIG.urls, (0, SHARD, 0, "r", "f"), ELECTOR),
        read.Config(CONFIG.urls, (-1, SHARD, 1, "r", "f"), ELECTOR),
        read.Config(CONFIG.urls, ZERO, ELECTOR, head_max_age=0),
        read.Config(CONFIG.urls, ZERO, ELECTOR, gap_max=-1),
    ):
        net = Net()
        with pytest.raises(watch.WatchError):
            net.observe(config=config)
        assert net.calls == []


def test_decode_the_empty_record_and_an_open_election():
    assert read.decode_participants(stack(election=0)) == {
        "election": 0,
        "close": 0,
        "finished": 0,
        "failed": 0,
        "total": 0,
        "minimum": 0,
        "members": [],
    }
    out = read.decode_participants(stack("DAB"))
    assert out["members"] == [POOLS["A"], POOLS["B"], POOLS["D"]]
    assert (out["election"], out["close"], out["total"]) == (E, CLOSE, 3 * 10**13)
    assert read.decode_participants(stack("", finished=1, failed=1))["failed"] == 1


def test_decode_a_full_width_sender_id():
    value = stack("A")
    value[2][1]["elements"][0][1]["elements"][0] = num(2**256 - 2)
    assert read.decode_participants(value)["members"] == [format(2**256 - 2, "064x")]


def _member(value):
    return value[2][1]["elements"][0][1]["elements"]


@pytest.mark.parametrize(
    "change,message",
    [
        (lambda v: v.pop(), "seven values"),
        (lambda v: v.append(num(0)), "seven values"),
        (lambda v: v.__setitem__(6, ["num", "0x6b2a"]), "plain non-negative decimal"),
        (lambda v: v.__setitem__(6, ["num", "-5"]), "plain non-negative decimal"),
        (lambda v: v.__setitem__(6, ["num", "012"]), "plain non-negative decimal"),
        (lambda v: v.__setitem__(6, ["num", ""]), "plain non-negative decimal"),
        (lambda v: v.__setitem__(6, ["num", "١٢"]), "plain non-negative decimal"),
        (lambda v: v.__setitem__(6, ["num", 12]), "not a number"),
        (lambda v: v.__setitem__(6, ["cell", "12"]), "not a number"),
        (lambda v: v.__setitem__(0, num(2)), "flag"),
        (lambda v: v.__setitem__(2, num(0)), "not a tuple"),
        (lambda v: v.__setitem__(2, ["list", {"elements": [1]}]), "does not hold 0"),
        (
            lambda v: v.__setitem__(2, ["tuple", {"elements": [v[2][1]["elements"][0]]}]),
            "does not hold 2",
        ),
        (lambda v: v[2][1].update(extra=1), "not a tuple"),
        (lambda v: _member(v).__setitem__(0, num(2**256)), "256 bits"),
        (lambda v: _member(v).__setitem__(0, ["cell", "x"]), "not a number"),
        (lambda v: _member(v)[1][1]["elements"].pop(), "does not hold 4"),
        (lambda v: _member(v)[1][1]["elements"].__setitem__(0, ["cell", "x"]), "not a number"),
        (lambda v: v[2][1]["elements"].__setitem__(1, copy.deepcopy(v[2])), "listed twice"),
        (lambda v: v.__setitem__(6, num(0)), "without an election"),
    ],
)
def test_decode_refuses_a_malformed_stack(change, message):
    value = stack("A")
    change(value)
    with pytest.raises(read.ReadError, match=message):
        read.decode_participants(value)


def test_decode_refuses_an_endless_member_list():
    value = stack("A")
    value[2][1]["elements"][1] = value[2]
    with pytest.raises(read.ReadError):
        read.decode_participants(value)


def _git(tmp_path, *args):
    done = subprocess.run(
        ["git", "-C", str(tmp_path), *args],
        capture_output=True,
        text=True,
        check=True,
        env={
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.invalid",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_SYSTEM": "/dev/null",
            "PATH": "/usr/bin:/bin",
            "HOME": str(tmp_path),
        },
    )
    return done.stdout.strip()


def _repo(tmp_path, document):
    _git(tmp_path, "init", "-q")
    (tmp_path / "roster.json").write_text(
        document if isinstance(document, str) else json.dumps(document)
    )
    _git(tmp_path, "add", "roster.json")
    _git(tmp_path, "commit", "-q", "-m", "roster")
    return _git(tmp_path, "rev-parse", "HEAD")


def test_the_roster_is_read_at_the_pinned_commit_not_from_the_work_tree(tmp_path):
    commit = _repo(tmp_path, {"seats": {name: f"-1:{pool}" for name, pool in POOLS.items()}})
    (tmp_path / "roster.json").write_text(json.dumps({"seats": {"Z": "-1:" + "9" * 64}}))
    _git(tmp_path, "add", "roster.json")
    _git(tmp_path, "commit", "-q", "-m", "later")
    assert read.load_roster(str(tmp_path), commit, "roster.json") == {
        "commit": commit,
        "seats": POOLS,
    }


@pytest.mark.parametrize(
    "document,message",
    [
        ("not json", "not JSON"),
        ([], "holds no seats"),
        ({"seats": []}, "holds no seats"),
        ({"seats": {}}, "1 to 256 seats"),
        ({"seats": {"A": POOLS["A"]}}, "masterchain address"),
        ({"seats": {"A": "0:" + POOLS["A"]}}, "masterchain address"),
        ({"seats": {"A": 5}}, "masterchain address"),
        ({"seats": {"A": "-1:" + "g" * 64}}, "64-digit lowercase hex"),
        ({"seats": {"A": "-1:" + "AB" * 32}}, "64-digit lowercase hex"),
        ({"seats": {"A": "-1:" + POOLS["A"], "B": "-1:" + POOLS["A"]}}, "same pool"),
    ],
)
def test_an_unusable_roster_file_is_refused(tmp_path, document, message):
    commit = _repo(tmp_path, document)
    with pytest.raises(watch.WatchError, match=message):
        read.load_roster(str(tmp_path), commit, "roster.json")


def test_a_missing_commit_path_or_repository_is_refused(tmp_path):
    commit = _repo(tmp_path, {"seats": {"A": "-1:" + POOLS["A"]}})
    with pytest.raises(watch.WatchError, match="not in the pinned commit"):
        read.load_roster(str(tmp_path), "0" * 40, "roster.json")
    with pytest.raises(watch.WatchError, match="not in the pinned commit"):
        read.load_roster(str(tmp_path), commit, "other.json")
    with pytest.raises(watch.WatchError, match="not in the pinned commit"):
        read.load_roster(str(tmp_path / "nowhere"), commit, "roster.json")


def test_a_roster_read_that_cannot_run_is_refused():
    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])

    def absent(*args, **kwargs):
        raise FileNotFoundError("git")

    for run in (slow, absent):
        with pytest.raises(watch.WatchError, match="cannot be read"):
            read.load_roster("/repo", "c" * 40, "roster.json", run=run)


def test_the_roster_command_names_the_commit_and_nothing_else():
    seen = []

    def run(argv, **kwargs):
        seen.append((argv, kwargs))
        return types.SimpleNamespace(
            returncode=0, stdout=json.dumps({"seats": {"A": "-1:" + POOLS["A"]}})
        )

    read.load_roster("/repo", "c" * 40, "dir/roster.json", run=run)
    assert seen[0][0] == ["git", "-C", "/repo", "show", "c" * 40 + ":dir/roster.json"]
    assert seen[0][1]["timeout"] == read.ROSTER_TIMEOUT_SECONDS and seen[0][1]["check"] is False


class _Reply:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, limit):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body[:limit]


def test_http_rpc_sends_one_request_and_returns_the_result(monkeypatch):
    seen = []

    def urlopen(request, timeout):
        seen.append((request.full_url, json.loads(request.data), timeout, request.get_method()))
        return _Reply(json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"ok": 1}}).encode())

    monkeypatch.setattr(read.urllib.request, "urlopen", urlopen)
    assert read.http_rpc("http://one/jsonRPC", "getBlockHeader", seqno=7, method="x") == {"ok": 1}
    assert seen == [
        (
            "http://one/jsonRPC",
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "getBlockHeader",
                "params": {"seqno": 7, "method": "x"},
            },
            read.RPC_TIMEOUT_SECONDS,
            "POST",
        )
    ]


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"[]",
        b"{}",
        b'{"error": {"code": -32603, "message": "UPSTREAM_UNAVAILABLE"}}',
        b'{"result": 1, "error": {"code": 1}}',
        b"\xff\xfe",
    ],
)
def test_http_rpc_turns_every_bad_reply_into_one_error_without_retrying(monkeypatch, body):
    calls = []

    def urlopen(request, timeout):
        calls.append(1)
        return _Reply(body)

    monkeypatch.setattr(read.urllib.request, "urlopen", urlopen)
    with pytest.raises(read.ReadError):
        read.http_rpc("http://one/jsonRPC", "getMasterchainInfo")
    assert calls == [1]


def test_http_rpc_refuses_a_reply_cut_short_too_long_or_too_deep(monkeypatch):
    import http.client

    for body in (
        http.client.IncompleteRead(b'{"result":', 100),
        http.client.RemoteDisconnected("closed"),
        b'{"result": "' + b"x" * read.MAX_REPLY_BYTES + b'"}',
        # One byte over the limit and still valid JSON in the part that is read.
        b'{"result": 1}' + b" " * (read.MAX_REPLY_BYTES - 12),
        b'{"result": ' + b"[" * 200000 + b"]" * 200000 + b"}",
    ):
        calls = []

        def urlopen(request, timeout, body=body, calls=calls):
            calls.append(1)
            return _Reply(body)

        monkeypatch.setattr(read.urllib.request, "urlopen", urlopen)
        with pytest.raises(read.ReadError):
            read.http_rpc("http://one/jsonRPC", "getMasterchainInfo")
        assert calls == [1]


def test_http_rpc_reads_a_reply_of_exactly_the_limit(monkeypatch):
    body = b'{"result": "' + b"x" * (read.MAX_REPLY_BYTES - 14) + b'"}'
    assert len(body) == read.MAX_REPLY_BYTES
    monkeypatch.setattr(read.urllib.request, "urlopen", lambda request, timeout: _Reply(body))
    assert (
        len(read.http_rpc("http://one/jsonRPC", "getMasterchainInfo")) == read.MAX_REPLY_BYTES - 14
    )


@pytest.mark.parametrize(
    "method,expected",
    [
        ("getMasterchainInfo", "source unreachable (S2)"),
        ("getBlockHeader", "source unreachable (S2)"),
        ("runGetMethod", "read failed or sources disagree"),
    ],
)
@pytest.mark.parametrize(
    "error", [RuntimeError("x"), KeyError("result"), ValueError("pacer"), OSError(5)]
)
def test_any_failure_of_the_given_transport_is_a_failed_request(method, expected, error):
    net = Net()
    original = net.two.answer

    def answer(asked, params):
        if asked == method:
            raise error
        return original(asked, params)

    net.two.answer = answer
    assert reason(net.observe()) == expected


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError(),
        ConnectionRefusedError(),
        read.urllib.error.URLError("x"),
        read.urllib.error.HTTPError("u", 502, "bad", None, None),
    ],
)
def test_http_rpc_turns_every_transport_failure_into_one_error_without_retrying(monkeypatch, error):
    calls = []

    def urlopen(request, timeout):
        calls.append(1)
        raise error

    monkeypatch.setattr(read.urllib.request, "urlopen", urlopen)
    with pytest.raises(read.ReadError):
        read.http_rpc("http://one/jsonRPC", "getMasterchainInfo")
    assert calls == [1]
