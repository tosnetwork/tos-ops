import importlib.util
import json
import socket
import subprocess
import sys
import threading
import time
from unittest.mock import Mock

import pytest
from testnet_support import SCRIPTS

SCRIPT = SCRIPTS / "quic-probe.py"
spec = importlib.util.spec_from_file_location("quic_probe", SCRIPT)
quic_probe = importlib.util.module_from_spec(spec)
sys.modules["quic_probe"] = quic_probe  # dataclasses resolve their module through sys.modules
spec.loader.exec_module(quic_probe)


def retry_for(initial: bytes) -> bytes:
    """A server's Retry for an Initial: its destination id is the Initial's source id."""
    dcid_len = initial[5]
    scid_len = initial[6 + dcid_len]
    scid = initial[7 + dcid_len : 7 + dcid_len + scid_len]
    server_cid = b"\x11" * 8
    return bytes([0xF0]) + (1).to_bytes(4, "big") + bytes([len(scid)]) + scid + bytes([8]) + server_cid + b"token" + b"\x00" * 16


class Responder:
    """A loopback UDP server that answers every Initial with a Retry, except the
    ones `drop` selects, and can also send junk before each answer."""

    def __init__(self, drop=lambda n: False, junk=b"", repeat=1, limit=None, reply=None, flow_limit=None):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.drop, self.junk, self.repeat, self.seen = drop, junk, repeat, []
        self.reply = reply or retry_for
        self.arrivals = []
        # Packets answered per (address, port): a filter that lets the first
        # few packets of one UDP flow through and drops the rest.
        self.flow_limit, self.flows, self.peers = flow_limit, {}, []
        # (capacity, period): a token bucket per source address, checked before
        # the Retry as the pinned node's admission does.
        self.limit, self.buckets = limit, {}
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self):
        while not self.stop.is_set():
            try:
                data, peer = self.sock.recvfrom(4096)
            except socket.timeout:
                continue
            n = len(self.seen)
            self.seen.append(data)
            self.arrivals.append(time.monotonic())
            self.peers.append(peer)
            if self.drop(n) or not self.admit(peer[0]) or not self.flow_allows(peer):
                continue
            if self.junk:
                self.sock.sendto(self.junk, peer)
            for _ in range(self.repeat):
                self.sock.sendto(self.reply(data), peer)

    def flow_allows(self, peer):
        if self.flow_limit is None:
            return True
        self.flows[peer] = self.flows.get(peer, 0) + 1
        return self.flows[peer] <= self.flow_limit

    def admit(self, address):
        if self.limit is None:
            return True
        capacity, period = self.limit
        now = time.monotonic()
        tokens, last = self.buckets.get(address, (capacity, now))
        tokens = min(capacity, tokens + (now - last) / period)
        if tokens < 1:
            self.buckets[address] = (tokens, now)
            return False
        self.buckets[address] = (tokens - 1, now)
        return True

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join()
        self.sock.close()


def probe(result, port, count, interval):
    with quic_probe.open_socket(0) as sock:
        quic_probe.run_probes([result], port, count, interval, sock)


@pytest.fixture(autouse=True)
def short_tail(monkeypatch):
    monkeypatch.setattr(quic_probe, "TAIL_WAIT", 0.3)


def test_initial_is_a_tokenless_quic_v1_initial_of_1200_bytes():
    dcid, scid = b"\x01" * 8, b"\x02" * 8
    packet = quic_probe.initial_packet(dcid, scid, 7)
    assert len(packet) == 1200
    assert packet[0] & 0xF0 == 0xC0  # long header, fixed bit, type Initial
    assert packet[1:5] == (1).to_bytes(4, "big")
    assert packet[5] == 8 and packet[6:14] == dcid
    assert packet[14] == 8 and packet[15:23] == scid
    assert packet[23] == 0  # token length
    length = int.from_bytes(packet[24:26], "big") & 0x3FFF
    assert 26 + length == 1200


def test_reply_kind_reads_retry_and_version_negotiation():
    initial = quic_probe.initial_packet(b"\x01" * 8, b"\x02" * 8, 0)
    assert quic_probe.reply_kind(retry_for(initial)) == (b"\x02" * 8, "Retry")
    vn = b"\x80" + b"\x00" * 4 + bytes([8]) + b"\x02" * 8 + bytes([8]) + b"\x03" * 8 + (1).to_bytes(4, "big")
    assert quic_probe.reply_kind(vn) == (b"\x02" * 8, "VersionNegotiation")


@pytest.mark.parametrize(
    "data",
    [b"", b"\x40abc", b"\xf0\x00\x00\x00\x01", b"\xf0\x00\x00\x00\x01\x08abc", b"\xf0\x00\x00\x00\x01\x15" + b"x" * 30],
)
def test_reply_kind_ignores_short_truncated_and_oversized(data):
    assert quic_probe.reply_kind(data) is None


def test_every_probe_answered_is_zero_loss():
    with Responder() as server:
        result = quic_probe.Result("local", "127.0.0.1")
        probe(result, server.port, 10, 0.05)
    assert result.sent == 10 and result.replies == 10 and result.loss_percent == 0
    assert result.kinds == {"Retry": 10} and not result.error
    assert all(len(p) == 1200 for p in server.seen)


def test_unanswered_probes_count_as_lost():
    with Responder(drop=lambda n: n % 2 == 1) as server:
        result = quic_probe.Result("local", "127.0.0.1")
        probe(result, server.port, 10, 0.05)
    assert result.replies == 5 and result.loss_percent == 50


def test_junk_and_foreign_replies_are_not_counted():
    foreign = bytes([0xF0]) + (1).to_bytes(4, "big") + bytes([8]) + b"\x99" * 8 + b"\x00" * 20
    with Responder(junk=foreign) as server:
        result = quic_probe.Result("local", "127.0.0.1")
        probe(result, server.port, 5, 0.05)
    assert result.replies == 5 and result.kinds == {"Retry": 5}


def test_a_repeated_reply_counts_once():
    with Responder(repeat=2) as server:
        result = quic_probe.Result("local", "127.0.0.1")
        probe(result, server.port, 4, 0.05)
    assert result.replies == 4 and result.kinds == {"Retry": 4}


def test_a_matching_retry_without_token_and_tag_is_not_counted():
    def truncated(initial):
        return retry_for(initial)[: 6 + 8]  # ends right after the matching id

    with Responder(reply=truncated) as server:
        result = quic_probe.Result("local", "127.0.0.1")
        probe(result, server.port, 3, 0.05)
    assert result.sent == 3 and result.replies == 0


@pytest.mark.parametrize(
    "cut",
    [
        6 + 8 + 1,  # source id length, nothing after
        6 + 8 + 1 + 8,  # source id, no token, no tag
        6 + 8 + 1 + 8 + 16,  # 16 bytes left: a tag but no token
    ],
)
def test_reply_kind_refuses_retry_cut_short(cut):
    initial = quic_probe.initial_packet(b"\x01" * 8, b"\x02" * 8, 0)
    assert quic_probe.reply_kind(retry_for(initial)[:cut]) is None


def test_reply_kind_refuses_version_negotiation_without_whole_versions():
    vn = b"\x80" + b"\x00" * 4 + bytes([8]) + b"\x02" * 8 + bytes([8]) + b"\x03" * 8
    assert quic_probe.reply_kind(vn) is None
    assert quic_probe.reply_kind(vn + b"\x00\x00\x00") is None


def test_reply_kind_reads_initial_and_handshake_with_their_length():
    ids = bytes([8]) + b"\x02" * 8 + bytes([8]) + b"\x03" * 8
    initial = bytes([0xC0]) + (1).to_bytes(4, "big") + ids + b"\x00" + b"\x40\x20" + b"\x00" * 32
    handshake = bytes([0xE0]) + (1).to_bytes(4, "big") + ids + b"\x40\x20" + b"\x00" * 32
    assert quic_probe.reply_kind(initial) == (b"\x02" * 8, "Initial")
    assert quic_probe.reply_kind(handshake) == (b"\x02" * 8, "Handshake")
    assert quic_probe.reply_kind(initial[:-1]) is None
    assert quic_probe.reply_kind(handshake[:-1]) is None


@pytest.mark.parametrize("length", [1, 19, 20])
def test_protected_reply_needs_a_full_header_protection_sample(length):
    scid = b"clientid"
    ids = bytes([len(scid)]) + scid + b"\x00"
    for first_byte, extra, kind in [(0xC0, b"\x00", "Initial"), (0xE0, b"", "Handshake")]:
        header = bytes([first_byte]) + (1).to_bytes(4, "big") + ids + extra
        packet = header + bytes([length]) + bytes(length)
        expected = (scid, kind) if length == 20 else None
        assert quic_probe.reply_kind(packet) == expected


def test_median_of_an_even_sample_is_the_mean_of_the_middle_two():
    result = quic_probe.Result("x", "127.0.0.1", sent=40, rtts_ms=[float(i) for i in range(1, 41)])
    assert result.median() == 20.5
    assert result.as_dict()["rtt_median_ms"] == 20.5


def test_p95_uses_nearest_rank_at_an_exact_percentile_boundary():
    result = quic_probe.Result("local", "127.0.0.1", sent=40, rtts_ms=[100.0] * 2 + [1.0] * 38)
    assert result.p95() == 1.0
    assert result.as_dict()["rtt_p95_ms"] == 1.0


def test_all_sends_failing_ends_the_run_without_waiting():
    sock = Mock(spec=socket.socket)
    sock.sendto.side_effect = OSError("network unreachable")
    sock.recvfrom.side_effect = AssertionError("no outstanding probes")
    result = quic_probe.Result("local", "127.0.0.1")
    quic_probe.run_probes([result], 31001, 1000, 10, sock)
    sock.sendto.assert_called_once()
    assert result.sent == 0 and "network unreachable" in result.error


def test_final_send_failure_still_collects_an_outstanding_reply():
    sock = Mock(spec=socket.socket)
    sock.sendto.side_effect = [None, OSError("network unreachable")]
    peer = ("127.0.0.1", 31001)
    result = quic_probe.Result("local", peer[0])

    def receive(size):
        packet, _ = sock.sendto.call_args_list[0].args
        return retry_for(packet), peer

    sock.recvfrom.side_effect = receive
    # Back-to-back rounds leave the first reply pending until the final wait.
    quic_probe.run_probes([result], peer[1], 3, 0, sock)
    assert sock.sendto.call_count == 2
    sock.recvfrom.assert_called_once()
    assert result.sent == result.replies == 1 and "network unreachable" in result.error


def test_the_minimum_interval_stays_under_the_admission_limit():
    # The pinned node: 10 at once, then one every 0.2 s per address.
    with Responder(limit=(10, 0.2)) as server:
        result = quic_probe.Result("local", "127.0.0.1")
        probe(result, server.port, 30, quic_probe.MIN_INTERVAL)
    assert result.replies == 30


def test_probing_faster_than_the_limit_loses_replies_on_a_clean_path():
    with Responder(limit=(10, 0.2)) as server:
        result = quic_probe.Result("local", "127.0.0.1")
        probe(result, server.port, 30, 0.05)
    assert result.loss_percent > 10


def test_probes_to_one_target_are_spaced_by_the_interval():
    with Responder() as server:
        result = quic_probe.Result("local", "127.0.0.1")
        probe(result, server.port, 5, 0.3)
        gaps = [b - a for a, b in zip(server.arrivals, server.arrivals[1:])]
    assert len(gaps) == 4 and min(gaps) >= 0.28


def test_closed_port_is_full_loss_not_a_crash():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    result = quic_probe.Result("local", "127.0.0.1")
    probe(result, port, 3, 0.05)
    assert result.replies == 0 and result.loss_percent == 100


def run_cli(*args, stdin=""):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], input=stdin, capture_output=True, text=True, timeout=60
    )


def test_cli_passes_and_prints_json():
    with Responder() as server:
        proc = run_cli("--port", str(server.port), "--count", "3", "--interval", "0.25", "--json", "a=127.0.0.1")
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["passed"] is True and report["targets"][0]["replies"] == 3


def test_cli_fails_above_max_loss_and_reads_stdin():
    with Responder(drop=lambda n: True) as server:
        proc = run_cli("--port", str(server.port), "--count", "2", "--interval", "0.25", stdin="a 127.0.0.1\n")
    assert proc.returncode == 1
    assert proc.stdout.strip().splitlines()[-1] == "FAIL: a"


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("0.0.0.0", 0))
        return sock.getsockname()[1]


def test_cli_sends_from_the_requested_source_port_and_reports_it():
    source = free_udp_port()
    with Responder() as server:
        proc = run_cli(
            "--port", str(server.port), "--source-port", str(source), "--count", "2", "--interval", "0.25",
            "--json", "a=127.0.0.1",
        )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["source_port"] == source and report["source_port_requested"] == source


def test_cli_reports_the_ephemeral_source_port():
    with Responder() as server:
        proc = run_cli("--port", str(server.port), "--count", "1", "--interval", "0.25", "a=127.0.0.1")
    assert proc.returncode == 0, proc.stderr
    first = proc.stdout.splitlines()[0]
    assert first.startswith("source port ") and "(ephemeral)" in first


def test_cli_fails_when_the_source_port_is_taken():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as held:
        held.bind(("0.0.0.0", 0))
        proc = run_cli("--source-port", str(held.getsockname()[1]), "--count", "1", "127.0.0.1")
    assert proc.returncode == 1 and "cannot bind" in proc.stderr


def test_cli_reports_bind_failure_as_json():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as held:
        held.bind(("127.0.0.1", 0))
        port = held.getsockname()[1]
        proc = run_cli("--source-port", str(port), "--max-loss", "100", "--json", "local=127.0.0.1")
    assert proc.returncode == 1
    report = json.loads(proc.stdout)
    assert report["passed"] is False and report["source_port"] is None
    assert report["source_port_requested"] == port
    target, = report["targets"]
    assert target["name"] == "local" and target["sent"] == 0
    assert "cannot bind" in target["error"]


def test_cli_refuses_aliases_for_the_same_destination():
    proc = run_cli("--count", "1", "--interval", "0.25", stdin="a 127.0.0.1\nb 127.0.0.1\n")
    assert proc.returncode == 2
    assert "target IPv4 addresses must be unique" in proc.stderr


@pytest.mark.parametrize(
    "args",
    [
        ["not-an-ip"],
        ["a=1.2.3.4", "a=1.2.3.5"],
        ["--count", "0", "1.2.3.4"],
        ["--interval", "0.001", "1.2.3.4"],
        ["--interval", "0.2", "1.2.3.4"],
        ["--source-port", "70000", "1.2.3.4"],
        ["--port", "70000", "1.2.3.4"],
        ["--max-loss", "101", "1.2.3.4"],
        ["a b c"],
    ],
)
def test_cli_refuses_bad_input(args):
    proc = run_cli(*args)
    assert proc.returncode == 2


def test_cli_refuses_no_targets():
    assert run_cli(stdin="\n").returncode == 2


def test_reply_kind_refuses_server_0rtt():
    scid = b"clientid"
    ids = bytes([len(scid)]) + scid + b"\x00"
    packet = bytes([0xD0]) + (1).to_bytes(4, "big") + ids + bytes([20]) + bytes(20)
    assert quic_probe.reply_kind(packet) is None
    handshake = bytes([0xE0]) + packet[1:]
    assert quic_probe.reply_kind(handshake) == (scid, "Handshake")


def result_with(answered, fresh=None, error=""):
    result = quic_probe.Result("a", "127.0.0.1", sent=len(answered), error=error)
    result.answered = list(answered)
    result.rtts_ms = [1.0] * sum(answered)
    if fresh is not None:
        result.fresh_sent, result.fresh_replies = fresh
    return result


@pytest.mark.parametrize(
    "answered,expected",
    [
        ([True] * 5, ("all", 5)),
        ([False] * 5, ("none", 0)),
        ([], ("none", 0)),
        ([True, True, False, False, False], ("first-then-none", 2)),
        ([True, False, True, False, False], ("scattered", 1)),
        ([False, True, True, True, True], ("scattered", 0)),
    ],
)
def test_shape_names_how_the_answers_are_spread(answered, expected):
    assert result_with(answered).shape() == expected


@pytest.mark.parametrize(
    "answered,fresh,expected",
    [
        ([True] * 10, None, "pass"),
        ([True] * 9 + [False], None, "pass"),  # 10% lost is still within --max-loss 10
        ([True] * 8 + [False] * 2, None, "fail"),  # no second pass: nothing excuses the loss
        ([True] * 2 + [False] * 8, (20, 20), "limited"),
        ([True] * 2 + [False] * 8, (20, 18), "limited"),  # 10% lost on new ports is within the limit
        ([True] * 2 + [False] * 8, (20, 17), "fail"),
        ([True] * 2 + [False] * 8, (20, 0), "fail"),
        ([True] * 2 + [False] * 8, (0, 0), "fail"),  # a second pass that sent nothing proves nothing
    ],
)
def test_verdict_is_limited_only_when_new_source_ports_are_answered(answered, fresh, expected):
    assert result_with(answered, fresh).verdict(10.0) == expected


def test_verdict_fails_on_an_error_whatever_was_answered():
    assert result_with([True] * 10, error="send: refused").verdict(10.0) == "fail"
    limited = result_with([True] + [False] * 9, (20, 20))
    limited.fresh_error = "socket: too many open files"
    assert limited.verdict(10.0) == "fail"


def test_run_probes_records_which_probes_were_answered():
    with Responder(drop=lambda n: n in (1, 3)) as server:
        result = quic_probe.Result("local", "127.0.0.1")
        probe(result, server.port, 5, 0.25)
    assert result.answered == [True, False, True, False, True]
    assert result.shape() == ("scattered", 1)


def test_fresh_probes_each_leave_their_own_source_port():
    with Responder() as server:
        result = quic_probe.Result("local", "127.0.0.1")
        quic_probe.run_fresh_probes(result, server.port, 4, 0.25)
        ports = [peer[1] for peer in server.peers]
    assert (result.fresh_sent, result.fresh_replies, result.fresh_error) == (4, 4, "")
    assert len(set(ports)) == 4


def test_fresh_probes_count_only_the_answered_ones():
    with Responder(drop=lambda n: n == 1) as server:
        result = quic_probe.Result("local", "127.0.0.1")
        quic_probe.run_fresh_probes(result, server.port, 3, 0.25)
    assert (result.fresh_sent, result.fresh_replies) == (3, 2)


def test_cli_reports_a_per_flow_filter_as_limited():
    # The filter answers the first 3 packets of each flow and no more.
    with Responder(flow_limit=3) as server:
        proc = run_cli(
            "--port", str(server.port), "--count", "8", "--interval", "0.25", "--fresh-ports", "4", "a=127.0.0.1"
        )
    assert proc.returncode == 3, proc.stdout + proc.stderr
    lines = proc.stdout.strip().splitlines()
    assert lines[-1] == "LIMITED: a"
    assert "  a: the first 3 of 8 probes were answered, none after" in lines
    assert "  a: from a new source port per probe: 4/4 replies" in lines
    assert not any(line.startswith("FAIL") or line == "PASS" for line in lines)


def test_cli_fails_when_new_source_ports_are_dropped_too():
    with Responder(drop=lambda n: True) as server:
        proc = run_cli(
            "--port", str(server.port), "--count", "3", "--interval", "0.25", "--fresh-ports", "2", "--json", "a=127.0.0.1"
        )
        seen = len(server.seen)
    assert proc.returncode == 1
    report = json.loads(proc.stdout)
    target = report["targets"][0]
    assert report["passed"] is False and report["failed"] == ["a"] and report["limited"] == []
    assert target["verdict"] == "fail" and target["shape"] == "none" and target["answered_first"] == 0
    assert target["fresh_ports"] == {"sent": 2, "replies": 0, "loss_percent": 100.0, "error": ""}
    assert seen == 5


def test_cli_json_names_a_limited_target():
    with Responder(flow_limit=2) as server:
        proc = run_cli(
            "--port", str(server.port), "--count", "6", "--interval", "0.25", "--fresh-ports", "3", "--json", "a=127.0.0.1"
        )
    assert proc.returncode == 3
    report = json.loads(proc.stdout)
    target = report["targets"][0]
    assert report["passed"] is False and report["limited"] == ["a"] and report["failed"] == []
    assert (target["verdict"], target["shape"], target["answered_first"]) == ("limited", "first-then-none", 2)
    assert target["fresh_ports"]["replies"] == 3


def test_cli_runs_no_second_pass_for_a_target_that_passes():
    with Responder() as server:
        proc = run_cli("--port", str(server.port), "--count", "3", "--interval", "0.25", "--json", "a=127.0.0.1")
        seen = len(server.seen)
    report = json.loads(proc.stdout)
    assert proc.returncode == 0 and seen == 3
    assert report["targets"][0]["verdict"] == "pass" and report["targets"][0]["fresh_ports"] is None


def test_cli_skips_the_second_pass_when_asked():
    with Responder(flow_limit=1) as server:
        proc = run_cli(
            "--port", str(server.port), "--count", "4", "--interval", "0.25", "--fresh-ports", "0", "a=127.0.0.1"
        )
        seen = len(server.seen)
    lines = proc.stdout.strip().splitlines()
    assert proc.returncode == 1 and seen == 4 and lines[-1] == "FAIL: a"
    assert "  a: no second pass from new source ports" in lines


def test_cli_runs_no_second_pass_with_a_fixed_source_port():
    port = free_udp_port()
    with Responder(flow_limit=1) as server:
        proc = run_cli(
            "--port", str(server.port), "--source-port", str(port), "--count", "4", "--interval", "0.25", "a=127.0.0.1"
        )
        ports = {peer[1] for peer in server.peers}
    assert proc.returncode == 1 and ports == {port}
    assert proc.stdout.strip().splitlines()[-1] == "FAIL: a"


class LogicalClock:
    """A clock that only moves when something waits on it."""

    def __init__(self, start=100.0):
        self.now = start

    def __call__(self):
        return self.now


class FakeSocket:
    """A socket whose reply, when it has one, is readable as soon as it has sent."""

    def __init__(self, port, clock, log, answers=True):
        self.port, self.clock, self.log, self.answers = port, clock, log, answers
        self.pending = None

    def getsockname(self):
        return ("0.0.0.0", self.port)

    def sendto(self, data, peer):
        self.log.append(("send", self.port, self.clock()))
        if self.answers:
            self.pending = retry_for(data)

    def recvfrom(self, size):
        data, self.pending = self.pending, None
        return data, ("127.0.0.1", 31001)

    def close(self):
        self.log.append(("close", self.port, self.clock()))


def fake_fresh_run(monkeypatch, ports, count, interval, answers=True, avoid=frozenset(), open_costs=()):
    clock, log = LogicalClock(), []
    sockets = iter(FakeSocket(port, clock, log, answers) for port in ports)
    costs = iter(open_costs)

    def open_socket(port):
        clock.now += next(costs, 0.0)  # how long opening this socket took
        return next(sockets)

    monkeypatch.setattr(quic_probe, "open_socket", open_socket)

    def wait(socks, timeout):
        ready = [sock for sock in socks if sock.pending is not None]
        if not ready:
            clock.now += timeout
        return ready

    result = quic_probe.Result("local", "127.0.0.1")
    quic_probe.run_fresh_probes(result, 31001, count, interval, avoid_ports=avoid, clock=clock, wait=wait)
    return result, log


def test_fresh_probes_keep_their_interval_when_answered_at_once(monkeypatch):
    result, log = fake_fresh_run(monkeypatch, range(40000, 40005), 5, 0.25)
    sends = [round(at, 6) for kind, _, at in log if kind == "send"]
    assert sends == [100.0, 100.25, 100.5, 100.75, 101.0]
    assert (result.fresh_sent, result.fresh_replies, result.fresh_error) == (5, 5, "")


def test_a_slow_socket_open_does_not_shorten_the_gap_to_the_next_probe(monkeypatch):
    # Opening the first socket takes longer than the interval, the third a part of it.
    _, log = fake_fresh_run(monkeypatch, range(40000, 40005), 5, 0.25, open_costs=(0.3, 0.0, 0.1))
    sends = [round(at, 6) for kind, _, at in log if kind == "send"]
    assert sends == [100.3, 100.55, 100.9, 101.15, 101.4]
    assert min(b - a for a, b in zip(sends, sends[1:])) >= 0.25


def test_fresh_probes_end_without_the_tail_wait_once_all_are_answered(monkeypatch):
    _, log = fake_fresh_run(monkeypatch, range(40000, 40003), 3, 0.25)
    closes = [at for kind, _, at in log if kind == "close"]
    assert closes and max(closes) == pytest.approx(100.75)


def test_fresh_probes_hold_every_socket_until_the_pass_ends(monkeypatch):
    _, log = fake_fresh_run(monkeypatch, range(40000, 40004), 4, 0.25)
    kinds = [kind for kind, _, _ in log]
    assert kinds == ["send"] * 4 + ["close"] * 4
    assert sorted(port for kind, port, _ in log if kind == "close") == [40000, 40001, 40002, 40003]


def test_fresh_probes_stop_when_a_source_port_is_given_out_twice(monkeypatch):
    result, log = fake_fresh_run(monkeypatch, [40000, 40001, 40000, 40002], 4, 0.25)
    assert result.fresh_sent == 2 and "40000 was given out twice" in result.fresh_error
    assert [kind for kind, _, _ in log].count("close") == 3
    assert result.verdict(10.0) == "fail"


def test_fresh_probes_refuse_the_shared_sockets_port(monkeypatch):
    result, log = fake_fresh_run(monkeypatch, [40000, 40001], 2, 0.25, avoid=frozenset({40001}))
    assert result.fresh_sent == 1 and "40001 was given out twice" in result.fresh_error
    assert [kind for kind, _, _ in log].count("send") == 1


def test_unanswered_fresh_probes_wait_out_the_tail(monkeypatch):
    result, log = fake_fresh_run(monkeypatch, range(40000, 40002), 2, 0.25, answers=False)
    closes = [at for kind, _, at in log if kind == "close"]
    assert (result.fresh_sent, result.fresh_replies) == (2, 0)
    assert min(closes) == pytest.approx(100.5 + quic_probe.TAIL_WAIT)


def test_the_fresh_pass_stays_under_the_admission_limit():
    # The pinned node counts every probe against the address, whatever its port.
    with Responder(limit=(10, 0.2)) as server:
        result = quic_probe.Result("local", "127.0.0.1")
        quic_probe.run_fresh_probes(result, server.port, 20, quic_probe.MIN_INTERVAL)
    # The spacing itself is pinned on the sender's clock by the logical-clock
    # tests; when the responder reads a datagram says nothing about it.
    assert (result.fresh_sent, result.fresh_replies) == (20, 20)


def test_cli_keeps_the_shared_sockets_port_out_of_the_second_pass():
    with Responder(flow_limit=1) as server:
        proc = run_cli(
            "--port", str(server.port), "--count", "3", "--interval", "0.25", "--fresh-ports", "5", "--json", "a=127.0.0.1"
        )
        ports = [peer[1] for peer in server.peers]
    report = json.loads(proc.stdout)
    assert ports[:3] == [report["source_port"]] * 3
    assert len(set(ports[3:])) == 5 and report["source_port"] not in ports[3:]
    assert report["targets"][0]["verdict"] == "limited"


def test_main_tells_the_second_pass_which_port_the_shared_socket_holds(monkeypatch, capsys):
    calls = []

    def record(result, port, count, interval, **kwargs):
        calls.append((result.name, count, kwargs))

    monkeypatch.setattr(quic_probe, "run_fresh_probes", record)
    with Responder(drop=lambda n: True) as server:
        status = quic_probe.main(
            ["--port", str(server.port), "--count", "2", "--interval", "0.25", "--fresh-ports", "7", "--json", "a=127.0.0.1"]
        )
    report = json.loads(capsys.readouterr().out)
    assert status == 1
    assert calls == [("a", 7, {"avoid_ports": frozenset({report["source_port"]})})]


def test_limited_is_worded_as_an_observation():
    # An outage that ends between the passes gives the same result as a limit
    # on one flow, so the text must not name a cause.
    with Responder(drop=lambda n: n < 4) as server:
        proc = run_cli(
            "--port", str(server.port), "--count", "4", "--interval", "0.25", "--fresh-ports", "3", "a=127.0.0.1"
        )
    lines = proc.stdout.strip().splitlines()
    assert proc.returncode == 3 and lines[-1] == "LIMITED: a"
    note = lines[-2]
    assert "does not prove" in note and "reconnect" in note
    assert "  a: none of the 4 probes was answered" in lines


def test_cli_refuses_a_bad_fresh_port_count():
    proc = run_cli("--fresh-ports", "101", "127.0.0.1")
    assert proc.returncode == 2 and "--fresh-ports must be 0-100" in proc.stderr
