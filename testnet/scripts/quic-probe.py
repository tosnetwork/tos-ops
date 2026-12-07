#!/usr/bin/env python3
"""Check that QUIC on UDP 31001 works between this host and other validators.

  quic-probe.py [--port 31001] [--count 40] [--interval 0.5] [--max-loss 10]
                [--json] [TARGET ...]

A TARGET is IPV4 or NAME=IPV4. Without targets on the command line, one target
per line is read from standard input, as "NAME IPV4" or "IPV4".

For each target, the probe sends --count QUIC v1 Initial packets of 1200 bytes,
without a token, one every --interval seconds, from one ordinary UDP socket.
A node answers a tokenless Initial with a stateless Retry: it keeps no state for
it and charges no admission. The probe matches each reply to the packet it
answers and reports, per target, the replies received, the loss and the round
trip time. It needs no root, writes no file and runs no other program.

Why: some paths drop QUIC on UDP 31001 while plain UDP on 30001 passes, so a
UDP ingress test (preflight.py) can pass while the node's QUIC handshakes time
out. Run it from the operator's host towards a few validators, and compare with
another host if the result is poor.

Exit status: 0 when every target lost at most --max-loss percent, 1 when any
lost more, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import socket
import struct
import sys
import threading
import time
from dataclasses import dataclass, field

QUIC_V1 = 1
INITIAL_SIZE = 1200
CID_LEN = 8
TAIL_WAIT = 2.0
LONG_TYPES = {0: "Initial", 1: "0-RTT", 2: "Handshake", 3: "Retry"}


def initial_packet(dcid: bytes, scid: bytes, number: int, size: int = INITIAL_SIZE) -> bytes:
    """A QUIC v1 long-header Initial without a token, padded to size bytes.

    The payload is random: the server cannot decrypt it, but it does not need to,
    because a tokenless Initial is answered with a Retry from the header alone."""
    if not (len(dcid) == len(scid) == CID_LEN):
        raise ValueError("connection ids must be 8 bytes")
    header = (
        bytes([0xC3])  # long header, fixed bit, type Initial, 4-byte packet number
        + struct.pack(">I", QUIC_V1)
        + bytes([len(dcid)])
        + dcid
        + bytes([len(scid)])
        + scid
        + b"\x00"  # token length 0
    )
    length = size - len(header) - 2  # the 2-byte length field itself is not counted
    if length < 4 + 16:
        raise ValueError("packet size too small")
    return header + struct.pack(">H", 0x4000 | length) + struct.pack(">I", number) + os.urandom(length - 4)


def reply_kind(data: bytes) -> tuple[bytes, str] | None:
    """(destination connection id, packet kind) of a long-header reply, None otherwise.

    A server's reply carries our source connection id as its destination id."""
    if len(data) < 6 or not data[0] & 0x80:
        return None
    dcid_len = data[5]
    if dcid_len > 20 or len(data) < 6 + dcid_len:
        return None
    dcid = data[6 : 6 + dcid_len]
    if data[1:5] == b"\x00\x00\x00\x00":
        return dcid, "VersionNegotiation"
    return dcid, LONG_TYPES[(data[0] >> 4) & 3]


@dataclass
class Result:
    name: str
    address: str
    sent: int = 0
    rtts_ms: list[float] = field(default_factory=list)
    kinds: dict[str, int] = field(default_factory=dict)
    error: str = ""

    @property
    def replies(self) -> int:
        return len(self.rtts_ms)

    @property
    def loss_percent(self) -> float:
        if self.sent == 0:
            return 100.0
        return 100.0 * (self.sent - self.replies) / self.sent

    def percentile(self, fraction: float) -> float | None:
        if not self.rtts_ms:
            return None
        ordered = sorted(self.rtts_ms)
        return ordered[min(len(ordered) - 1, int(len(ordered) * fraction))]

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "address": self.address,
            "sent": self.sent,
            "replies": self.replies,
            "loss_percent": round(self.loss_percent, 1),
            "rtt_median_ms": self.percentile(0.5),
            "rtt_p95_ms": self.percentile(0.95),
            "kinds": self.kinds,
            "error": self.error,
        }


def probe(result: Result, port: int, count: int, interval: float) -> None:
    """Send count probes to one target and record the replies in result."""
    sent_at: dict[bytes, float] = {}
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    except OSError as e:
        result.error = f"socket: {e}"
        return
    with sock:
        sock.settimeout(0.05)

        def receive_until(deadline: float) -> None:
            while time.monotonic() < deadline:
                try:
                    data, _ = sock.recvfrom(4096)
                except socket.timeout:
                    continue
                except OSError:
                    # An ICMP port unreachable surfaces here on some systems; the
                    # probe it answers simply counts as lost.
                    continue
                parsed = reply_kind(data)
                if parsed is None:
                    continue
                dcid, kind = parsed
                started = sent_at.pop(dcid, None)
                if started is None:
                    continue  # not ours, or a second reply to the same probe
                result.rtts_ms.append((time.monotonic() - started) * 1000.0)
                result.kinds[kind] = result.kinds.get(kind, 0) + 1

        for number in range(count):
            scid = os.urandom(CID_LEN)
            sent_at[scid] = time.monotonic()
            try:
                sock.sendto(initial_packet(os.urandom(CID_LEN), scid, number), (result.address, port))
            except OSError as e:
                del sent_at[scid]
                result.error = f"send: {e}"
                return
            result.sent += 1
            receive_until(time.monotonic() + interval)
        receive_until(time.monotonic() + TAIL_WAIT)


def parse_target(text: str) -> tuple[str, str]:
    """(name, IPv4 address) from "NAME=IPV4", "NAME IPV4" or "IPV4"."""
    parts = text.replace("=", " ").split()
    if len(parts) == 1:
        name, address = parts[0], parts[0]
    elif len(parts) == 2:
        name, address = parts
    else:
        raise ValueError(f"target {text!r}: expected IPV4, NAME=IPV4 or 'NAME IPV4'")
    try:
        ipaddress.IPv4Address(address)
    except ValueError:
        raise ValueError(f"target {text!r}: {address!r} is not an IPv4 address") from None
    return name, address


def format_result(result: Result) -> str:
    if result.error:
        return f"{result.name:<12} {result.address:<16} error: {result.error}"
    median = result.percentile(0.5)
    p95 = result.percentile(0.95)
    rtt = f"rtt median {median:7.1f} ms  p95 {p95:7.1f} ms" if median is not None else "no reply"
    kinds = " ".join(f"{k}={v}" for k, v in sorted(result.kinds.items()))
    return (
        f"{result.name:<12} {result.address:<16} {result.replies:3d}/{result.sent:<3d} replies  "
        f"loss {result.loss_percent:5.1f}%  {rtt}  {kinds}".rstrip()
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("targets", nargs="*", help="IPV4 or NAME=IPV4; read from stdin when absent")
    parser.add_argument("--port", type=int, default=31001)
    parser.add_argument("--count", type=int, default=40, help="probes per target (1-1000)")
    parser.add_argument("--interval", type=float, default=0.5, help="seconds between probes (0.05-10)")
    parser.add_argument("--max-loss", type=float, default=10.0, help="loss percent above which a target fails")
    parser.add_argument("--json", action="store_true", help="print one JSON document instead of lines")
    args = parser.parse_args(argv)

    if not 1 <= args.port <= 65535:
        parser.error("--port must be 1-65535")
    if not 1 <= args.count <= 1000:
        parser.error("--count must be 1-1000")
    if not 0.05 <= args.interval <= 10:
        parser.error("--interval must be 0.05-10 seconds")
    if not 0 <= args.max_loss <= 100:
        parser.error("--max-loss must be 0-100")

    lines = args.targets or [line for line in sys.stdin.read().splitlines() if line.strip()]
    if not lines:
        parser.error("no targets")
    if len(lines) > 64:
        parser.error("at most 64 targets")
    try:
        targets = [parse_target(line) for line in lines]
    except ValueError as e:
        parser.error(str(e))
    names = [name for name, _ in targets]
    if len(set(names)) != len(names):
        parser.error("target names must be unique")

    results = [Result(name, address) for name, address in targets]
    threads = [
        threading.Thread(target=probe, args=(r, args.port, args.count, args.interval), daemon=True)
        for r in results
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    failed = [r for r in results if r.error or r.loss_percent > args.max_loss]
    if args.json:
        print(
            json.dumps(
                {
                    "version": "tos-testnet.quic-probe.v1",
                    "port": args.port,
                    "count": args.count,
                    "interval": args.interval,
                    "max_loss_percent": args.max_loss,
                    "passed": not failed,
                    "targets": [r.as_dict() for r in results],
                },
                indent=2,
            )
        )
    else:
        for r in results:
            print(format_result(r))
        print("PASS" if not failed else "FAIL: " + ", ".join(r.name for r in failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
