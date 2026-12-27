"""host-alert.py: what it reports, when it sends, and that the webhook stays secret."""

import http.server
import importlib.util
import json
import threading
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts/host-alert.py"
POOL = "ab" * 32
OTHER = "cd" * 32
NOW = 1_800_000_000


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
        self.balance = 100 * 10**9
        self.refuse = False

    def __call__(self, body):
        if self.refuse:
            return 500, {"error": {"code": -32603}}
        method = body["method"]
        if method == "getMasterchainInfo":
            return 200, {"result": {"last": {"workchain": -1, "shard": "-1", "seqno": 7}}}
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
            num(0),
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
            "pool": "-1:" + POOL.upper(),
            "wallets": {"operator wallet": ["-1:" + OTHER, 15]},
        },
    )
    return state


def configure(alert, **value):
    (alert.CONF / "host.json").write_text(json.dumps(value))


def test_a_healthy_chain_is_silent(alert, chain):
    assert alert.check_chain(NOW) == {}
    chain.election, chain.close, chain.pools = NOW + 9000, NOW + 600, [OTHER, POOL]
    assert alert.check_chain(NOW) == {}


def test_a_halt_is_the_only_chain_report(alert, chain):
    chain.block_time = NOW - 181
    chain.balance = 0
    assert list(alert.check_chain(NOW)) == ["chain-halt"]
    chain.block_time = NOW - 180
    assert "chain-halt" not in alert.check_chain(NOW)


def test_a_node_that_does_not_answer_is_reported(alert, chain):
    chain.refuse = True
    assert list(alert.check_chain(NOW)) == ["chain-node"]
    configure(alert, chain={"rpc": "http://127.0.0.1:1"})
    assert list(alert.check_chain(NOW)) == ["chain-node"]


def test_nothing_is_checked_before_genesis(alert):
    configure(alert, chain={"rpc": "http://127.0.0.1:1", "genesis_utime": NOW})
    assert alert.check_chain(NOW + 179) == {}
    assert list(alert.check_chain(NOW + 181)) == ["chain-node"]


@pytest.mark.parametrize(
    "left, finished, reported", [(16201, 0, 0), (16199, 0, 1), (-60, 0, 1), (-60, 1, 0)]
)
def test_an_absent_stake_is_reported_in_time(alert, chain, left, finished, reported):
    chain.election, chain.close, chain.finished = NOW + 30000, NOW + left, -finished
    chain.pools = [OTHER]
    assert len(alert.check_chain(NOW)) == reported


def test_a_low_wallet_is_reported(alert, chain):
    chain.balance = 15 * 10**9
    assert alert.check_chain(NOW) == {}
    chain.balance -= 1
    assert alert.check_chain(NOW) == {
        "wallet-operator wallet": "operator wallet: 15.00 TOS left (limit 15)"
    }


def test_a_broken_configuration_is_reported(alert, monkeypatch):
    monkeypatch.setattr(alert, "run", lambda *argv: (0, "active"))
    (alert.CONF / "host.json").write_text("[]")
    assert "check_chain" in alert.collect()


def test_peers_and_units_come_from_the_configuration(alert, monkeypatch):
    configure(alert, peers={"backup node": "192.0.2.1"}, units=["tos-validator"])
    monkeypatch.setattr(alert, "run", lambda *argv: (1, "inactive" if len(argv) == 3 else ""))
    assert list(alert.check_peers()) == ["peer-backup node"]
    assert "unit-tos-validator" in alert.check_units()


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


def test_sending(alert, serve, monkeypatch):
    got, code, logs, found = [], [204], [], {}
    now = [float(NOW)]

    def webhook(body):
        if code[0] == 204:
            got.append(body["content"])
        return code[0], None

    server, url = serve(webhook)
    (alert.CONF / "webhook").write_text(url + "/secret")
    monkeypatch.setattr(alert, "journal", logs.append)
    monkeypatch.setattr(alert, "collect", lambda: dict(found))
    monkeypatch.setattr(alert.time, "time", lambda: now[0])

    def sent():
        got.clear()
        alert.cycle()
        return list(got)

    assert sent() == []
    found["raid"] = "RAID bad"
    assert [m.startswith("@everyone ALERT") for m in sent()] == [True]
    now[0] += 300
    assert sent() == []
    now[0] += alert.REMIND_SECONDS
    assert "still: RAID bad" in sent()[0]
    found["disk"] = "disk low"
    assert "RAID" not in sent()[0]
    found.clear()
    message = sent()[0]
    assert message.startswith("RECOVERED") and "@everyone" not in message
    assert sent() == []
    code[0], found["x"] = 500, "x bad"
    assert sent() == [] and "HTTP 500" in logs[-1]
    code[0] = 204
    assert "x bad" in sent()[0]
    code[0], found["y"] = 500, "y bad"
    assert sent() == []
    assert "secret" not in " ".join(logs)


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
