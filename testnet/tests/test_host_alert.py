"""host-alert.py: what it reports, when it sends, and that the webhook stays secret."""

import base64
import http.server
import importlib.util
import json
import re
import threading
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts/host-alert.py"
POOL = "ab" * 32
OTHER = "cd" * 32
NOW = 1_800_000_000
ZERO = "0f" * 32
ZERO_B64 = base64.b64encode(bytes.fromhex(ZERO)).decode()
LAST = {"workchain": -1, "shard": "-1", "seqno": 7}


def num(value):
    return ["num", hex(value)]


@pytest.fixture
def alert(tmp_path, monkeypatch):
    monkeypatch.setenv("TOS_ALERT_CONF", str(tmp_path / "conf"))
    monkeypatch.setenv("TOS_ALERT_STATE", str(tmp_path / "state"))
    (tmp_path / "conf").mkdir()
    spec = importlib.util.spec_from_file_location("host_alert_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "journal", lambda text: None)
    now = [float(NOW)]
    monkeypatch.setattr(module.time, "time", lambda: now[0])
    module.test_now = now
    return module


@pytest.fixture
def serve():
    """Start loopback servers whose POST handler is the given function."""
    servers = []

    def start(answer):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                code, value = answer(body)
                self.send_response(code)
                self.end_headers()
                if value is not None:
                    self.wfile.write(json.dumps(value).encode())

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return server, f"http://127.0.0.1:{server.server_port}"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


class Chain:
    """A node's answers: block time, open election and balances."""

    def __init__(self):
        self.block_time = NOW - 5
        self.election = 0
        self.close = 0
        self.pools = []
        self.finished = 0
        self.failed = 0
        self.balance = 100 * 10**9
        self.refuse = False

    def __call__(self, body):
        if self.refuse:
            return 500, {"error": {"code": -32603}}
        method = body["method"]
        if method == "getMasterchainInfo":
            return 200, {"result": {"last": LAST, "init": {"root_hash": ZERO_B64}}}
        if method == "getBlockHeader":
            return 200, {"result": {"gen_utime": self.block_time}}
        if method == "getAddressInformation":
            return 200, {"result": {"balance": str(self.balance)}}
        members = [
            ["tuple", [num(int(p, 16)), ["tuple", [num(9), num(3), num(int(p, 16)), num(1)]]]]
            for p in self.pools
        ]
        stack = [
            num(self.finished),
            num(self.failed),
            ["list", members],
            num(0),
            num(0),
            num(self.close),
            num(self.election),
        ]
        return 200, {"result": {"exit_code": 0, "stack": stack}}


@pytest.fixture
def chain(alert, serve):
    state = Chain()
    _, url = serve(state)
    configure(
        alert,
        chain={
            "rpc": url,
            "genesis_utime": NOW - 86400,
            "zerostate": ZERO,
            "pool": "-1:" + POOL.upper(),
            "wallets": {"operator wallet": ["-1:" + OTHER, 15]},
        },
    )
    return state


def configure(alert, **value):
    (alert.CONF / "host.json").write_text(json.dumps(value))


def unknown(alert, check):
    with pytest.raises(alert.Unknown):
        check()
    return True


def test_a_healthy_chain_is_silent(alert, chain):
    chain.election, chain.close, chain.pools = NOW + 9000, NOW + 600, [OTHER, POOL]
    assert alert.check_chain() == alert.check_election() == alert.check_wallets() == {}


def test_a_halt_leaves_the_other_chain_checks_undecided(alert, chain):
    chain.block_time = NOW - 180
    assert alert.check_chain() == {}
    chain.block_time, chain.balance = NOW - 181, 0
    assert list(alert.check_chain()) == ["chain"]
    assert unknown(alert, alert.check_election) and unknown(alert, alert.check_wallets)


def test_a_node_that_does_not_answer_is_reported(alert, chain):
    chain.refuse = True
    assert list(alert.check_chain()) == ["chain"]
    configure(alert, chain={"rpc": "http://127.0.0.1:1"})
    assert list(alert.check_chain()) == ["chain"]


def test_a_node_of_another_network_is_reported(alert, chain):
    value = json.loads((alert.CONF / "host.json").read_text())
    value["chain"]["zerostate"] = OTHER
    configure(alert, **value)
    assert "another network" in alert.check_chain()["chain"]


def test_nothing_is_checked_before_genesis(alert):
    configure(alert, chain={"rpc": "http://127.0.0.1:1", "genesis_utime": NOW})
    alert.test_now[0] = NOW + 179
    assert alert.check_chain() == alert.check_election() == alert.check_wallets() == {}
    alert.test_now[0] = NOW + 181
    assert list(alert.check_chain()) == ["chain"]


@pytest.mark.parametrize("left, finished", [(16199, 0), (-60, 0), (-60, 1)])
def test_an_absent_stake_is_reported(alert, chain, left, finished):
    chain.election, chain.close, chain.finished = NOW + 30000, NOW + left, -finished
    chain.pools = [OTHER]
    assert list(alert.check_election()) == [f"election-{NOW + 30000}"]


@pytest.mark.parametrize("failed, closed_for, reported", [(0, 599, 0), (0, 601, 1), (-1, 5, 1)])
def test_an_election_without_a_result_is_reported(alert, chain, failed, closed_for, reported):
    chain.election, chain.close, chain.pools = NOW + 30000, NOW - closed_for, [POOL]
    chain.failed = failed
    assert len(alert.check_election()) == reported
    if not failed:
        chain.finished = -1
        assert alert.check_election() == {}


def test_only_our_stake_ends_a_missed_election(alert, chain):
    assert unknown(alert, alert.check_election)  # no election is open
    chain.election, chain.close, chain.pools = NOW + 30000, NOW + 16201, [OTHER]
    assert unknown(alert, alert.check_election)  # early: the stake may still come
    problems = {}
    alert.update(problems, {"election-1": ("check_election", "one")}, set())
    alert.update(problems, {}, {"check_election"})
    alert.update(problems, {"election-2": ("check_election", "two")}, set())
    assert [p["over"] for p in problems.values()] == [False, False]
    alert.update(problems, {}, set())
    assert [p["over"] for p in problems.values()] == [True, True]


def test_a_low_wallet_is_reported(alert, chain):
    chain.balance = 15 * 10**9
    assert alert.check_wallets() == {}
    chain.balance -= 1
    assert alert.check_wallets() == {
        "wallet-operator wallet": "operator wallet: 15.00 TOS left (limit 15)"
    }


def test_a_check_that_fails_or_hangs_does_not_hold_back_the_others(alert, monkeypatch):
    def check_bad():
        raise KeyError("x")

    def check_stuck():
        time.sleep(5)

    def check_good():
        return {"raid": "RAID bad"}

    monkeypatch.setattr(alert, "CHECKS", (check_bad, check_stuck, check_good))
    monkeypatch.setattr(alert, "CHECK_SECONDS", 0.3)
    found, undecided = alert.collect()
    assert found["raid"] == ("check_good", "RAID bad")
    assert set(found) == {"raid", "run-check_bad", "run-check_stuck"}
    assert undecided == {"check_bad", "check_stuck"}


@pytest.mark.parametrize("text", [None, "[]", "{}", "{"])
def test_an_unusable_configuration_is_reported(alert, monkeypatch, text):
    if text is not None:
        (alert.CONF / "host.json").write_text(text)
    monkeypatch.setattr(alert, "run", lambda *argv, **kw: (0, "active"))
    assert "run-check_chain" in alert.collect()[0]


def test_peers_and_units_come_from_the_configuration(alert, monkeypatch):
    configure(alert, chain=None, peers={"backup node": "192.0.2.1"}, units=["tos-validator"])
    monkeypatch.setattr(
        alert, "run", lambda *argv, **kw: (1, "inactive" if "is-active" in argv else "")
    )
    assert list(alert.check_peers()) == ["peer-backup node"]
    assert {"unit-tos-validator", "unit-ssh"} <= set(alert.check_units())
    active = {"ssh.socket", "tos-validator", *alert.UNITS, alert.DRIVE_UNIT}
    monkeypatch.setattr(
        alert,
        "run",
        lambda *argv, **kw: (
            0,
            ("inactive", "active")[argv[2] in active] if "is-active" in argv else "",
        ),
    )
    assert alert.check_units() == {}


@pytest.mark.parametrize(
    "drives, checked", [({}, True), ({"drives": 1}, True), ({"drives": 0}, False)]
)
def test_a_virtual_machine_reads_no_drive_health(alert, monkeypatch, drives, checked):
    """A virtual disk is visible but has no health data, and smartmontools fails there."""
    configure(alert, chain=None, **drives)
    monkeypatch.setattr(
        alert.Path, "glob", lambda self, pattern: iter([self / "sda"] if "sd" in pattern else [])
    )
    active = {"ssh.socket", *alert.UNITS}
    commands = []

    def run(*argv, **kw):
        commands.append(argv[0])
        if "is-active" in argv:
            return 0, ("inactive", "active")[argv[2] in active]
        if "--failed" in argv:
            return 0, "smartmontools.service loaded failed\nother.service loaded failed"
        return 1, "{}"

    monkeypatch.setattr(alert, "run", run)
    assert ("drive-sda" in alert.check_drives()) == checked
    assert ("smartctl" in commands) == checked
    drive_unit = {"unit-smartmontools", "failed-smartmontools.service"}
    assert set(alert.check_units()) == {"failed-other.service"} | (drive_unit if checked else set())


def test_drive_reports(alert):
    good = {"critical_warning": 0, "media_errors": 0, "percentage_used": 3}
    status = {"smart_status": {"passed": True}}
    nvme = "nvme_smart_health_information_log"
    assert alert.drive_issues({**status, nvme: good}) == []
    worn = {**good, "percentage_used": 80, "media_errors": 2}
    assert alert.drive_issues({**status, nvme: worn}) == ["2 media errors", "80% worn"]

    def sata(count):
        table = [{"id": 5, "raw": {"value": count}}, {"id": 9, "raw": {"value": 40000}}]
        return {**status, "ata_smart_attributes": {"table": table}}

    assert alert.drive_issues(sata(0)) == []
    assert alert.drive_issues(sata(4)) == ["4 reallocated sectors"]
    failed = {**sata(0), "smart_status": {"passed": False}}
    assert alert.drive_issues(failed) == ["health check failed"]


@pytest.fixture
def channel(alert, serve, monkeypatch):
    """The Discord channel, and the findings each run is given."""

    class Channel:
        code, got, logs, found, unknown = 200, [], [], {}, set()

        def run(self):
            self.got.clear()
            alert.cycle()
            return list(self.got)

    c = Channel()

    def webhook(body):
        if c.code == 200:
            c.got.append(body["content"])
        return c.code, {}

    _, url = serve(webhook)
    (alert.CONF / "webhook").write_text(url)
    monkeypatch.setattr(alert, "URL", re.compile(r"http://127\.0\.0\.1:\d+"))
    monkeypatch.setattr(alert, "journal", c.logs.append)
    monkeypatch.setattr(alert, "collect", lambda: (dict(c.found), set(c.unknown)))
    assert [m.startswith("DAILY") for m in c.run()] == [True]
    return c


def test_a_problem_is_sent_once_reminded_and_ended(alert, channel):
    assert channel.run() == []
    channel.found["raid"] = ("check_raid", "RAID bad")
    assert [m.startswith("@everyone ALERT") for m in channel.run()] == [True]
    alert.test_now[0] += 300
    assert channel.run() == []
    alert.test_now[0] += alert.REMIND_SECONDS
    assert "still: RAID bad" in channel.run()[0]
    channel.found["disk"] = ("check_disk", "disk low")
    assert "RAID" not in channel.run()[0]
    channel.found.clear()
    channel.unknown = {"check_raid"}
    message = channel.run()[0]
    assert message.startswith("RECOVERED") and "disk low" in message and "RAID" not in message
    channel.unknown = set()
    assert "RAID bad" in channel.run()[0]
    assert channel.run() == []


def test_what_could_not_be_sent_is_sent_later_even_when_it_is_over(alert, channel):
    channel.code, channel.found["x"] = 500, ("check_raid", "x bad")
    assert channel.run() == [] and any("HTTP 500" in line for line in channel.logs)
    channel.found.clear()
    assert channel.run() == []
    channel.code = 200
    message = channel.run()[0]
    assert message.startswith("@everyone ALERT") and "sent late: x bad" in message
    assert channel.run() == []


def test_a_problem_that_becomes_another_is_sent_at_once(alert, channel):
    for text in (
        "chain: this host's node gives no block (URLError)",
        "chain: the node is on another network",
        "chain: no new block for 5 min",
    ):
        channel.found["chain"] = ("check_chain", text)
        assert text in channel.run()[0]
    channel.found["chain"] = ("check_chain", "chain: no new block for 10 min")
    assert channel.run() == []


def test_many_problems_are_split_and_none_is_lost(alert, channel):
    channel.found = {f"k{i}": ("check_units", f"problem {i} " + "x" * 280) for i in range(20)}
    sent = channel.run()
    assert len(sent) > 1 and all(len(m) <= 2000 for m in sent)
    assert all(any(f"problem {i} " in m for m in sent) for i in range(20))
    assert channel.run() == []


def test_the_daily_line_comes_once_a_day(alert, channel):
    alert.test_now[0] += 86400
    assert channel.run() == [
        f"DAILY {alert.socket.gethostname()}: alerts are running, 0 open problem(s)"
    ]
    assert channel.run() == []


@pytest.mark.parametrize("text", ["null", "{", '{"problems": {"a": 1}, "day": 1}'])
def test_a_damaged_state_does_not_stop_the_alerts(alert, channel, text):
    (alert.STATE / "state.json").write_text(text)
    channel.found["raid"] = ("check_raid", "RAID bad")
    assert "RAID bad" in channel.run()[0]


def test_a_disk_that_cannot_be_written_does_not_stop_the_alerts(alert, channel, monkeypatch):
    monkeypatch.setattr(alert, "save_state", None)  # never called without the lock
    blocked = alert.CONF / "file"
    blocked.write_text("")
    monkeypatch.setattr(alert, "STATE", blocked / "state")
    channel.found["disk"] = ("check_disk", "disk full")
    channel.got.clear()
    alert.locked_cycle()
    alert.signal.alarm(0)
    assert "disk full" in channel.got[0] and "cannot be stored" in channel.got[0]


def test_a_second_run_is_skipped_while_one_is_going(alert, channel):
    with open(alert.STATE / "lock", "w") as lock:
        alert.fcntl.flock(lock, alert.fcntl.LOCK_EX)
        alert.locked_cycle()
        alert.signal.alarm(0)
    assert "skipped" in channel.logs[-1]


def test_the_webhook_is_never_shown(alert):
    for url in ("discord.com/api/webhooks/1/secret", "https://discord.com/api/webhooks/1/a b"):
        (alert.CONF / "webhook").write_text(url)
        assert alert.send("x", False) == "the stored webhook URL is not valid"


def test_a_transport_error_does_not_name_the_webhook(alert, monkeypatch):
    (alert.CONF / "webhook").write_text("https://discord.com/api/webhooks/1/secret")

    def fail(request, timeout):
        raise alert.urllib.error.URLError(request.full_url)

    monkeypatch.setattr(alert.urllib.request, "urlopen", fail)
    assert alert.send("x", False) == "URLError"


@pytest.mark.parametrize(
    "url, valid",
    [
        ("https://discord.com/api/webhooks/123/aB-_9", True),
        ("https://evil.example/api/webhooks/1/a", False),
        ("https://discord.com.evil.example/api/webhooks/1/a", False),
        ("http://discord.com/api/webhooks/1/a", False),
    ],
)
def test_only_a_discord_webhook_is_accepted(alert, url, valid):
    assert bool(alert.URL.fullmatch(url)) is valid
