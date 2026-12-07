import importlib.util
import json
import socket
import subprocess
import sys
import threading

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

    def __init__(self, drop=lambda n: False, junk=b"", repeat=1):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.drop, self.junk, self.repeat, self.seen = drop, junk, repeat, []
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
            if self.drop(n):
                continue
            if self.junk:
                self.sock.sendto(self.junk, peer)
            for _ in range(self.repeat):
                self.sock.sendto(retry_for(data), peer)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join()
        self.sock.close()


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
        quic_probe.probe(result, server.port, 10, 0.05)
    assert result.sent == 10 and result.replies == 10 and result.loss_percent == 0
    assert result.kinds == {"Retry": 10} and not result.error
    assert all(len(p) == 1200 for p in server.seen)


def test_unanswered_probes_count_as_lost():
    with Responder(drop=lambda n: n % 2 == 1) as server:
        result = quic_probe.Result("local", "127.0.0.1")
        quic_probe.probe(result, server.port, 10, 0.05)
    assert result.replies == 5 and result.loss_percent == 50


def test_junk_and_foreign_replies_are_not_counted():
    foreign = bytes([0xF0]) + (1).to_bytes(4, "big") + bytes([8]) + b"\x99" * 8 + b"\x00" * 20
    with Responder(junk=foreign) as server:
        result = quic_probe.Result("local", "127.0.0.1")
        quic_probe.probe(result, server.port, 5, 0.05)
    assert result.replies == 5 and result.kinds == {"Retry": 5}


def test_a_repeated_reply_counts_once():
    with Responder(repeat=2) as server:
        result = quic_probe.Result("local", "127.0.0.1")
        quic_probe.probe(result, server.port, 4, 0.05)
    assert result.replies == 4 and result.kinds == {"Retry": 4}


def test_closed_port_is_full_loss_not_a_crash():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    result = quic_probe.Result("local", "127.0.0.1")
    quic_probe.probe(result, port, 3, 0.05)
    assert result.replies == 0 and result.loss_percent == 100


def run_cli(*args, stdin=""):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], input=stdin, capture_output=True, text=True, timeout=60
    )


def test_cli_passes_and_prints_json():
    with Responder() as server:
        proc = run_cli("--port", str(server.port), "--count", "3", "--interval", "0.05", "--json", "a=127.0.0.1")
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["passed"] is True and report["targets"][0]["replies"] == 3


def test_cli_fails_above_max_loss_and_reads_stdin():
    with Responder(drop=lambda n: True) as server:
        proc = run_cli("--port", str(server.port), "--count", "2", "--interval", "0.05", stdin="a 127.0.0.1\n")
    assert proc.returncode == 1
    assert proc.stdout.strip().splitlines()[-1] == "FAIL: a"


@pytest.mark.parametrize(
    "args",
    [
        ["not-an-ip"],
        ["a=1.2.3.4", "a=1.2.3.5"],
        ["--count", "0", "1.2.3.4"],
        ["--interval", "0.001", "1.2.3.4"],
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
