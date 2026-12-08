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

    def __init__(self, drop=lambda n: False, junk=b"", repeat=1, limit=None, reply=None):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.drop, self.junk, self.repeat, self.seen = drop, junk, repeat, []
        self.reply = reply or retry_for
        self.arrivals = []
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
            if self.drop(n) or not self.admit(peer[0]):
                continue
            if self.junk:
                self.sock.sendto(self.junk, peer)
            for _ in range(self.repeat):
                self.sock.sendto(self.reply(data), peer)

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
