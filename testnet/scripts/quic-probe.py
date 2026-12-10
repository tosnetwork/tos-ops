#!/usr/bin/env python3
"""Check that QUIC on UDP 31001 works between this host and other validators.

  quic-probe.py [--port 31001] [--source-port PORT] [--count 40]
                [--interval 0.5] [--max-loss 10] [--fresh-ports 20] [--json]
                [TARGET ...]

A TARGET is IPV4 or NAME=IPV4. Without targets on the command line, one target
per line is read from standard input, as "NAME IPV4" or "IPV4". Target names
and IPv4 addresses must each be unique.

For each target, the probe sends --count QUIC v1 Initial packets of 1200 bytes,
without a token, one every --interval seconds, all from one UDP socket. A node
answers a tokenless Initial with a stateless Retry and keeps no state for it.
The probe matches each well-formed reply to the packet it answers and reports,
per target, the replies received, the loss and the round trip time. It needs
no root (unless --source-port is below 1024), writes no file and runs no other
program.

Why: some paths drop QUIC on UDP 31001 while plain UDP on 30001 passes, so a
UDP ingress test (preflight.py) can pass while the node's QUIC handshakes time
out.

What a result means. Every probe is an Initial packet, the first packet of a
new connection, so the probe measures whether new QUIC connections can start.
It says nothing about a connection that is already established: a validator
whose connections are up keeps working on a path that drops Initial packets,
and is judged by the blocks it creates, not by this probe.

All probes to a target leave one socket, so they are one UDP flow carrying many
Initial packets with different connection ids. To see whether the loss follows
that one flow, a target that fails is probed a second time, after the first
pass, with --fresh-ports packets, each from its own new source port (skipped
with --source-port, which fixes the port). The verdict per target is then:

  PASS     at most --max-loss percent lost on the one flow.
  LIMITED  the one flow lost more, and the later packets from new source
           ports were answered. This is an observation, not a cause: it fits a
           limit on repeated Initial packets on one flow, and it also fits an
           outage or a limit that ended between the two passes. Report it to
           the coordinator.
  FAIL     both lost more than --max-loss percent, or the second pass could
           not run: new QUIC connections to this target do not start reliably
           from here.

LIMITED does not show that a validator can reconnect. A node dials every peer
from its one QUIC port, so its new connections to a peer reuse one flow, as
the first pass does. Before the node starts on this host, run the probe with
--source-port 31001 as well, and ask the coordinator to look at the target's
side (whether the probes arrive).

For a target that is not PASS the output also names the shape of the loss:
the first N answered and none after, none at all, or scattered.

The node revision this testnet runs checks its per-address admission limit
before it answers: 10 new connections at once, then one every 0.2 s, counted
per address whatever the source port. Both passes therefore send at most one
packet per target every 0.25 s. A node running on this host, and other users
behind the same NAT address, share that quota; a probe from a host with a
validator in the active set was measured at no loss. A missing reply is not
proof of path loss either: a node can fail to send a Retry without logging a
warning. Before concluding that a network drops QUIC, compare with a host on
another network and ask the coordinator to capture on the target's side.

The validator dials from its own QUIC port (normally 31001). The probe uses an
ephemeral source port unless --source-port is given; use --source-port 31001
before the node starts on this host, to cover firewall or NAT rules that differ
by source port. The local port used is reported.

Exit status: 0 when every target is PASS, 1 when any is FAIL or the socket
failed, 3 when none is FAIL but at least one is LIMITED, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import math
import os
import select
import socket
import statistics
import struct
import sys
import time
from dataclasses import dataclass, field

QUIC_V1 = 1
INITIAL_SIZE = 1200
CID_LEN = 8
MAX_CID_LEN = 20
RETRY_TAG_LEN = 16
# RFC 9001 §5.4.2 samples 16 bytes starting 4 bytes into the packet number field.
MIN_PROTECTED_LENGTH = 4 + 16
TAIL_WAIT = 2.0
# A node allows one new connection per address every 0.2 s after its burst;
# probing slower than that keeps the probe under the limit on its own.
MIN_INTERVAL = 0.25
DEFAULT_MAX_LOSS = 10.0
DEFAULT_FRESH_PORTS = 20
TYPE_NAMES = {0: "Initial", 1: "0-RTT", 2: "Handshake", 3: "Retry"}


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
    if length < MIN_PROTECTED_LENGTH:
        raise ValueError("packet size too small")
    return header + struct.pack(">H", 0x4000 | length) + struct.pack(">I", number) + os.urandom(length - 4)


def read_varint(data: bytes, offset: int) -> tuple[int, int] | None:
    """(value, next offset) of a QUIC variable-length integer, None if truncated."""
    if offset >= len(data):
        return None
    size = 1 << (data[offset] >> 6)
    if offset + size > len(data):
        return None
    value = data[offset] & 0x3F
    for byte in data[offset + 1 : offset + size]:
        value = (value << 8) | byte
    return value, offset + size


def reply_kind(data: bytes) -> tuple[bytes, str] | None:
    """(destination connection id, packet kind) of a well-formed long-header reply
    to a v1 Initial, None otherwise. A server's reply carries our source
    connection id as its destination id.

    Checked per RFC 9000 §17.2: Version Negotiation has whole 4-byte versions
    after the ids; a Retry has a non-empty token and a 16-byte integrity tag; an
    Initial or Handshake has its length field and that many bytes; 0-RTT is
    client-only and never a reply. The Retry tag
    itself is not verified (that needs AES-GCM, outside the standard library)."""
    if len(data) < 7 or not data[0] & 0x80:
        return None
    version = data[1:5]
    dcid_len = data[5]
    if dcid_len > MAX_CID_LEN or len(data) < 7 + dcid_len:
        return None
    dcid = data[6 : 6 + dcid_len]
    scid_len = data[6 + dcid_len]
    rest = 7 + dcid_len + scid_len
    if scid_len > MAX_CID_LEN or len(data) < rest:
        return None
    if version == b"\x00\x00\x00\x00":
        versions = len(data) - rest
        if versions == 0 or versions % 4:
            return None
        return dcid, "VersionNegotiation"
    if version != struct.pack(">I", QUIC_V1) or not data[0] & 0x40:
        return None
    kind = TYPE_NAMES[(data[0] >> 4) & 3]
    if kind == "0-RTT":
        # Only a client sends 0-RTT, so it is never a server's reply.
        return None
    if kind == "Retry":
        if len(data) - rest < 1 + RETRY_TAG_LEN:
            return None
        return dcid, kind
    if kind == "Initial":
        token = read_varint(data, rest)
        if token is None:
            return None
        rest = token[1] + token[0]
    length = read_varint(data, rest)
    if length is None or length[0] < MIN_PROTECTED_LENGTH or length[1] + length[0] > len(data):
        return None
    return dcid, kind


@dataclass
class Result:
    name: str
    address: str
    sent: int = 0
    rtts_ms: list[float] = field(default_factory=list)
    kinds: dict[str, int] = field(default_factory=dict)
    error: str = ""
    # One entry per probe sent on the shared socket, in send order: answered or not.
    answered: list[bool] = field(default_factory=list)
    # The second pass, one new source port per probe; None when it did not run.
    fresh_sent: int | None = None
    fresh_replies: int = 0
    fresh_error: str = ""

    @property
    def replies(self) -> int:
        return len(self.rtts_ms)

    @property
    def loss_percent(self) -> float:
        if self.sent == 0:
            return 100.0
        return 100.0 * (self.sent - self.replies) / self.sent

    def median(self) -> float | None:
        return statistics.median(self.rtts_ms) if self.rtts_ms else None

    def p95(self) -> float | None:
        if not self.rtts_ms:
            return None
        ordered = sorted(self.rtts_ms)
        return ordered[math.ceil(0.95 * len(ordered)) - 1]

    @property
    def fresh_loss_percent(self) -> float | None:
        if not self.fresh_sent:
            return None
        return 100.0 * (self.fresh_sent - self.fresh_replies) / self.fresh_sent

    def shape(self) -> tuple[str, int]:
        """How the answers are spread over the probes of the shared socket, and
        the number of leading answered probes: ("all", n), ("none", 0),
        ("first-then-none", n) when exactly the first n were answered, or
        ("scattered", n)."""
        prefix = 0
        for hit in self.answered:
            if not hit:
                break
            prefix += 1
        hits = sum(self.answered)
        if not self.answered or hits == 0:
            return "none", 0
        if hits == len(self.answered):
            return "all", prefix
        if hits == prefix:
            return "first-then-none", prefix
        return "scattered", prefix

    def verdict(self, max_loss: float) -> str:
        """"pass", "limited" or "fail"; see the module text."""
        if self.error:
            return "fail"
        if self.loss_percent <= max_loss:
            return "pass"
        fresh_loss = self.fresh_loss_percent
        if fresh_loss is not None and not self.fresh_error and fresh_loss <= max_loss:
            return "limited"
        return "fail"

    def as_dict(self, max_loss: float = DEFAULT_MAX_LOSS) -> dict:
        shape, prefix = self.shape()
        return {
            "name": self.name,
            "address": self.address,
            "sent": self.sent,
            "replies": self.replies,
            "loss_percent": round(self.loss_percent, 1),
            "rtt_median_ms": self.median(),
            "rtt_p95_ms": self.p95(),
            "kinds": self.kinds,
            "error": self.error,
            "verdict": self.verdict(max_loss),
            "shape": shape,
            "answered_first": prefix,
            "fresh_ports": None
            if self.fresh_sent is None
            else {
                "sent": self.fresh_sent,
                "replies": self.fresh_replies,
                "loss_percent": None if self.fresh_loss_percent is None else round(self.fresh_loss_percent, 1),
                "error": self.fresh_error,
            },
        }


def open_socket(source_port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(("0.0.0.0", source_port))
    except OSError:
        sock.close()
        raise
    sock.settimeout(0.05)
    return sock


def run_probes(results: list[Result], port: int, count: int, interval: float, sock: socket.socket) -> None:
    """Send count probes to every target, one per target every interval seconds,
    from sock, and record the matching replies in results."""
    outstanding: dict[bytes, tuple[Result, float, int]] = {}

    def receive_until(deadline: float, *, final: bool = False) -> None:
        while time.monotonic() < deadline:
            if final and not outstanding:
                return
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
            entry = outstanding.pop(dcid, None)
            if entry is None:
                continue  # not ours, or a second reply to the same probe
            result, started, index = entry
            result.rtts_ms.append((time.monotonic() - started) * 1000.0)
            result.kinds[kind] = result.kinds.get(kind, 0) + 1
            result.answered[index] = True

    for number in range(count):
        round_end = time.monotonic() + interval
        for result in results:
            if result.error:
                continue
            scid = os.urandom(CID_LEN)
            try:
                sock.sendto(initial_packet(os.urandom(CID_LEN), scid, number), (result.address, port))
            except OSError as e:
                result.error = f"send: {e}"
                continue
            outstanding[scid] = (result, time.monotonic(), len(result.answered))
            result.answered.append(False)
            result.sent += 1
        if all(r.error for r in results):
            break
        receive_until(round_end)
    receive_until(time.monotonic() + TAIL_WAIT, final=True)


def wait_readable(socks: list[socket.socket], timeout: float) -> list[socket.socket]:
    """The sockets with a datagram to read, after waiting at most timeout
    seconds; with no sockets it just waits."""
    if not socks:
        time.sleep(timeout)
        return []
    try:
        return select.select(socks, [], [], timeout)[0]
    except OSError:
        time.sleep(timeout)
        return []


def run_fresh_probes(
    result: Result,
    port: int,
    count: int,
    interval: float,
    *,
    avoid_ports: frozenset[int] = frozenset(),
    clock=time.monotonic,
    wait=wait_readable,
) -> None:
    """Send count probes to one target, each from its own new source port, one
    every interval seconds, and record how many were answered. Each probe is
    then its own UDP flow.

    Every socket stays open until the pass ends, so the system cannot hand a
    port that was already used to a later probe; a port in avoid_ports (the
    shared socket's) is refused as well. The next probe is not sent before its
    interval has passed, answered or not: the target charges every probe to
    this address's admission limit, whatever port it left."""
    result.fresh_sent, result.fresh_replies, result.fresh_error = 0, 0, ""
    waiting: dict[socket.socket, bytes] = {}
    opened: list[socket.socket] = []
    used = set(avoid_ports)

    def collect(deadline: float, *, stop_when_done: bool = False) -> None:
        while True:
            if stop_when_done and not waiting:
                return
            remaining = deadline - clock()
            if remaining <= 0:
                return
            for sock in wait(list(waiting), min(remaining, 0.05)):
                try:
                    data, _ = sock.recvfrom(4096)
                except OSError:
                    continue
                parsed = reply_kind(data)
                if parsed is None or parsed[0] != waiting.get(sock):
                    continue
                result.fresh_replies += 1
                del waiting[sock]

    try:
        for number in range(count):
            scid = os.urandom(CID_LEN)
            try:
                sock = open_socket(0)
            except OSError as e:
                result.fresh_error = f"socket: {e}"
                break
            opened.append(sock)
            local = sock.getsockname()[1]
            if local in used:
                result.fresh_error = f"socket: source port {local} was given out twice"
                break
            used.add(local)
            try:
                sock.sendto(initial_packet(os.urandom(CID_LEN), scid, number), (result.address, port))
            except OSError as e:
                result.fresh_error = f"send: {e}"
                break
            waiting[sock] = scid
            result.fresh_sent += 1
            # Counted from the send, so the time it took to open the socket
            # does not shorten the gap to the next probe.
            collect(clock() + interval)
        collect(clock() + TAIL_WAIT, stop_when_done=True)
    finally:
        for sock in opened:
            sock.close()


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
    if result.error and not result.sent:
        return f"{result.name:<12} {result.address:<16} error: {result.error}"
    median, p95 = result.median(), result.p95()
    rtt = f"rtt median {median:7.1f} ms  p95 {p95:7.1f} ms" if median is not None else "no reply"
    kinds = " ".join(f"{k}={v}" for k, v in sorted(result.kinds.items()))
    error = f"  error: {result.error}" if result.error else ""
    return (
        f"{result.name:<12} {result.address:<16} {result.replies:3d}/{result.sent:<3d} replies  "
        f"loss {result.loss_percent:5.1f}%  {rtt}  {kinds}".rstrip()
        + error
    )


def format_detail(result: Result) -> list[str]:
    """The lines that explain a target that is not PASS."""
    if result.error and not result.sent:
        return []
    shape, prefix = result.shape()
    if shape == "first-then-none":
        spread = f"the first {prefix} of {result.sent} probes were answered, none after"
    elif shape == "none":
        spread = f"none of the {result.sent} probes was answered"
    else:
        spread = f"{result.replies} of {result.sent} probes were answered, scattered"
    lines = [f"  {result.name}: {spread}"]
    if result.fresh_sent is None:
        lines.append(f"  {result.name}: no second pass from new source ports")
    else:
        error = f"  error: {result.fresh_error}" if result.fresh_error else ""
        lines.append(
            f"  {result.name}: from a new source port per probe: "
            f"{result.fresh_replies}/{result.fresh_sent} replies" + error
        )
    return lines


LIMITED_NOTE = (
    "LIMITED: the shared-socket pass lost too many, the later pass from new source ports was answered. "
    "This fits a limit on one flow but does not prove it, and does not show that a node can reconnect "
    "from its fixed port; tell the coordinator."
)
FAIL_NOTE = (
    "FAIL concerns new QUIC connections only. A validator whose connections are already up "
    "is judged by the blocks it creates."
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("targets", nargs="*", help="IPV4 or NAME=IPV4; read from stdin when absent")
    parser.add_argument("--port", type=int, default=31001, help="the targets' QUIC port")
    parser.add_argument("--source-port", type=int, default=0, help="local port to send from; 0 picks one (default)")
    parser.add_argument("--count", type=int, default=40, help="probes per target (1-1000)")
    parser.add_argument(
        "--interval", type=float, default=0.5, help=f"seconds between probes to one target ({MIN_INTERVAL}-10)"
    )
    parser.add_argument("--max-loss", type=float, default=DEFAULT_MAX_LOSS, help="loss percent above which a target fails")
    parser.add_argument(
        "--fresh-ports",
        type=int,
        default=DEFAULT_FRESH_PORTS,
        help="probes of the second pass for a target that fails, each from a new source port (0-100; 0 skips it)",
    )
    parser.add_argument("--json", action="store_true", help="print one JSON document instead of lines")
    args = parser.parse_args(argv)

    if not 1 <= args.port <= 65535:
        parser.error("--port must be 1-65535")
    if not 0 <= args.source_port <= 65535:
        parser.error("--source-port must be 0-65535")
    if not 1 <= args.count <= 1000:
        parser.error("--count must be 1-1000")
    if not MIN_INTERVAL <= args.interval <= 10:
        parser.error(f"--interval must be {MIN_INTERVAL}-10 seconds")
    if not 0 <= args.max_loss <= 100:
        parser.error("--max-loss must be 0-100")
    if not 0 <= args.fresh_ports <= 100:
        parser.error("--fresh-ports must be 0-100")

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
    if len({address for _, address in targets}) != len(targets):
        parser.error("target IPv4 addresses must be unique")

    results = [Result(name, address) for name, address in targets]
    local_port = None
    try:
        sock = open_socket(args.source_port)
    except OSError as e:
        hint = " (is the node running on this host?)" if args.source_port else ""
        error = f"cannot bind UDP source port {args.source_port}: {e}{hint}"
        if not args.json:
            print(f"FAIL: {error}", file=sys.stderr)
            return 1
        for result in results:
            result.error = error
    else:
        with sock:
            local_port = sock.getsockname()[1]
            run_probes(results, args.port, args.count, args.interval, sock)
            # A fixed source port is the point of --source-port, so the second
            # pass runs only without it. The shared socket stays open through
            # it, which keeps its port away from the new sockets.
            if args.fresh_ports and not args.source_port:
                for result in results:
                    if not result.error and result.loss_percent > args.max_loss:
                        run_fresh_probes(
                            result,
                            args.port,
                            args.fresh_ports,
                            args.interval,
                            avoid_ports=frozenset({local_port}),
                        )

    verdicts = {r.name: r.verdict(args.max_loss) for r in results}
    failed = [r for r in results if verdicts[r.name] == "fail"]
    limited = [r for r in results if verdicts[r.name] == "limited"]
    if args.json:
        print(
            json.dumps(
                {
                    "version": "tos-testnet.quic-probe.v1",
                    "port": args.port,
                    "source_port": local_port,
                    "source_port_requested": args.source_port or None,
                    "count": args.count,
                    "interval": args.interval,
                    "max_loss_percent": args.max_loss,
                    "fresh_ports": args.fresh_ports,
                    "passed": not failed and not limited,
                    "limited": [r.name for r in limited],
                    "failed": [r.name for r in failed],
                    "targets": [r.as_dict(args.max_loss) for r in results],
                },
                indent=2,
            )
        )
    else:
        kind = "requested" if args.source_port else "ephemeral"
        print(f"source port {local_port} ({kind}), target port {args.port}")
        for r in results:
            print(format_result(r))
        for r in failed + limited:
            for line in format_detail(r):
                print(line)
        if not failed and not limited:
            print("PASS")
        if limited:
            print(LIMITED_NOTE)
            print("LIMITED: " + ", ".join(r.name for r in limited))
        if failed:
            print(FAIL_NOTE)
            print("FAIL: " + ", ".join(r.name for r in failed))
    if failed:
        return 1
    return 3 if limited else 0


if __name__ == "__main__":
    sys.exit(main())
