#!/usr/bin/env python3
"""Per-validator consensus participation, read from one validator's own log.

  consensus-participation.py members      --config34 FILE [--names FILE]
  consensus-participation.py leader-skip  --config34 FILE [--names FILE] [--since T] [--until T] LOG [LOG ...]
  consensus-participation.py certificates --config34 FILE [--names FILE] [--since T] [--until T] LOG [LOG ...]

It answers "which validators are doing their part" from data the coordinator
already has: the log of one validator and ConfigParam 34 of the same term. It
needs no access to any other host, sends nothing and writes no file.

leader-skip (use this one to judge a validator)
    Every slot of a consensus session has one leader:

        leader(slot) = (slot // slots_per_leader_window) % validators

    a position in the session order. From the certificates the observing node
    obtained, a slot is one of:

        block       it has a Finalize certificate
        skipped     it has a Skip certificate and no Notarize or Finalize one
        unresolved  it has a Notarize certificate and no Finalize one. Its
                    block may have been finalized through a later slot or
                    passed over (a notarized slot may also get a Skip
                    certificate); certificates alone cannot tell, so these
                    slots are counted apart and enter no rate

    The leader skip rate of a validator is skipped / (block + skipped) over
    the slots it led. The limit
    is the median validator's rate plus --margin points (5 by default). The
    median, not the average: validators that skip everything pull the average
    up and would loosen the limit for the rest. A validator gets a verdict only
    after leading --min-windows leader windows (20 by default): one stall skips
    a whole window, so a short sample says little.

certificates (a hint, never a verdict)
    The share of Notarize and Finalize certificates that carry a validator's
    vote. A certificate closes at 2/3 of the weight and carries the votes that
    arrived first, so this measures how fast a validator's votes reach the
    observing node. A healthy validator on another continent can sit at 40%.
    Only a share near zero, together with other evidence, means it does not
    vote.

How the session order is known
    The signer bitmap of a certificate and the leader formula both use the
    session order, a shuffle of ConfigParam 34 seeded by the workchain and the
    session number. This tool reproduces that shuffle. It then checks itself
    against the log: the validator's own "We are validator N" line of each
    session must give the same position, and every leader window the validator
    logged as its own must be one the formula gives it. On any disagreement it
    prints nothing but the failure and exits 2: the ConfigParam 34 is from
    another term, or the node's rules changed.

    Two more rules tie the counted lines to the given set. Lines stamped
    outside the set's own term (its since/until times) are left out. And only
    sessions whose "We are validator" line is in the input are counted; the
    rest are left out and reported.

    What this cannot prove: the check sees one validator's position. A
    different set of the same size, in force at the same time and with this
    validator at the same position in every session, would pass. The term
    times rule that out for a real handover; nothing else does. The tool also
    supports only a set in which every member validates both chains with the
    masterchain order shuffled (the public testnet's configuration); other
    configurations fail the position check.

Inputs
    --config34   base64 of the ConfigParam 34 BOC, as getConfigParam returns it.
                 It must be the set of the term the log lines are from; do not
                 let --since/--until span a handover.
    LOG          validator log files (plain or .gz) holding the lines
                 "Obtained certificate for", "We are validator" and
                 "OurLeaderWindowStarted". On a validator host:
                   grep -h -e "certificate for" -e "We are validator" \\
                     -e "OurLeaderWindowStarted" node.log.thread*.log*
    --names      optional JSON object {key_id_hex: name} to print names
                 instead of key-id prefixes.

What a skip means: the leader produced no block that 2/3 of the weight
notarized in time. Usually that is the leader (down, behind or too slow), but a
network-wide stall also skips slots of healthy leaders: leave stalls out of the
window. One observing node is one point of view; before acting on a verdict,
compare with a second observer in another region.

Exit status: 0 with a result, 1 when the window holds no certificate of this
validator set, 2 when the self-check fails or an input is unusable.
"""

from __future__ import annotations

import argparse
import base64
import collections
import gzip
import hashlib
import calendar
import json
import math
import re
import statistics
import struct
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS.parents[1] / "production"))
import network_check as shared  # noqa: E402
import testnet_lib as lib  # noqa: E402

VERSION = "tos-testnet.consensus-participation.v1"
MASTERCHAIN, BASECHAIN = -1, 0
CHAIN_NAME = {MASTERCHAIN: "masterchain", BASECHAIN: "basechain"}
SHARD = 0x8000000000000000

_PREFIX = r"\]\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)[.\d]*\].*valgroup\((-1|0),8000000000000000\)\.(\d+)\."
SELF_LINE = re.compile(_PREFIX + r".*We are validator (\d+) at (\S+) with weight \d+ out of (\d+)")
CERT_LINE = re.compile(_PREFIX + r"SimplexPool.*certificate for (Notarize|Finalize|Skip)Vote"
                                 r"\{(?:id=\{|slot=)(\d+).*: ([V.]+)\s*$")
WINDOW_LINE = re.compile(_PREFIX + r".*OurLeaderWindowStarted")
START_SLOT = re.compile(r"\bstart_slot=(\d+)")
END_SLOT = re.compile(r"\bend_slot=(\d+)")
TIME = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d(:\d\d)?")


class Unusable(Exception):
    """An input cannot be used, or the self-check failed (exit status 2)."""


class SetPRNG:
    """The node's validator-set generator: SHA-512 over a counter seed and the session."""

    def __init__(self, workchain: int, cc_seqno: int):
        self.seed = 0
        self.tail = struct.pack(">QiI", SHARD, workchain, cc_seqno)
        self.words: list[int] = []

    def next_ulong(self) -> int:
        if not self.words:
            digest = hashlib.sha512(self.seed.to_bytes(32, "big") + self.tail).digest()
            self.seed = (self.seed + 1) % (1 << 256)
            self.words = [int.from_bytes(digest[i:i + 8], "big") for i in range(0, 64, 8)]
        return self.words.pop(0)

    def next_ranged(self, bound: int) -> int:
        return (bound * self.next_ulong()) >> 64


def session_order(weights: list[int], workchain: int, cc_seqno: int) -> list[int]:
    """ConfigParam 34 indices in session order: position p of a signer bitmap, and leader p."""
    gen = SetPRNG(workchain, cc_seqno)
    count = len(weights)
    if workchain == MASTERCHAIN:
        order = [0] * count
        for i in range(count):
            j = gen.next_ranged(i + 1)
            order[i] = order[j]
            order[j] = i
        return order
    starts, total = [], 0
    for weight in weights:
        starts.append(total)
        total += weight
    holes: list[tuple[int, int]] = []  # (start, weight) of the validators already taken
    order = []
    for _ in range(count):
        point = gen.next_ranged(total)
        for start, weight in holes:
            if point < start:
                break
            point += weight
        pick = max(i for i, start in enumerate(starts) if start <= point)
        order.append(pick)
        total -= weights[pick]
        holes.append((starts[pick], weights[pick]))
        holes.sort()
    return order


@dataclass(frozen=True)
class ValidatorSet:
    rows: list[dict]
    since: int  # the term this set is in force for, unix seconds: [since, until)
    until: int

    def in_term(self, stamp: str) -> bool:
        return self.since <= calendar.timegm(time.strptime(stamp, "%Y-%m-%d %H:%M:%S")) < self.until


def load_validator_set(path: Path) -> ValidatorSet:
    try:
        decoded = shared.decode_set(lib.parse_boc(base64.b64decode(path.read_text().strip())))
        rows, since, until = decoded["validators"], int(decoded["since"]), int(decoded["until"])
        main, total = int(decoded["main"]), int(decoded["total"])
    except Exception as exc:  # any decoding failure means the file is not a ConfigParam 34
        raise Unusable(f"{path}: not a base64 ConfigParam 34 BOC ({exc})") from exc
    if main != total or total != len(rows):
        raise Unusable(f"{path}: {main} of {total} validators are masterchain validators; "
                       "only a set whose members all validate both chains is supported")
    if since >= until:
        raise Unusable(f"{path}: the set's term is empty")
    return ValidatorSet(rows, since, until)


def load_set(path: Path) -> list[dict]:
    return load_validator_set(path).rows


def load_names(path: Path | None, rows: list[dict]) -> list[str]:
    known: dict[str, str] = {}
    if path is not None:
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError) as exc:
            raise Unusable(f"{path}: {exc}") from exc
        if not isinstance(data, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in data.items()):
            raise Unusable(f"{path}: expected a JSON object of key_id_hex: name")
        known = {key.lower(): name for key, name in data.items()}
    names = [known.get(row["key_id"].lower(), row["key_id"][:12].lower()) for row in rows]
    if len(set(names)) != len(names):
        raise Unusable("two validators would be printed under the same name; fix --names")
    return names


@dataclass
class Observed:
    """What one log holds for one validator set, inside the time window."""

    # (workchain, cc_seqno, slot) -> {kind: signer bitmap}
    slots: dict[tuple[int, int, int], dict[str, str]] = field(default_factory=lambda: collections.defaultdict(dict))
    self_positions: list[tuple[int, int, int, str]] = field(default_factory=list)  # wc, cc, position, adnl
    own_windows: list[tuple[int, int, int, int]] = field(default_factory=list)  # wc, cc, start, end
    other_set: int = 0
    outside_term: int = 0
    first: str | None = None
    last: str | None = None


def open_log(path: Path):
    return gzip.open(path, "rt", errors="replace") if path.suffix == ".gz" else open(path, errors="replace")


def read_logs(paths: list[Path], count: int, total_weight: int, since: str, until: str,
              term: ValidatorSet | None = None) -> Observed:
    seen = Observed()

    def wanted(stamp: str) -> bool:
        if (since and stamp < since) or (until and stamp >= until):
            return False
        if term is not None and not term.in_term(stamp):
            seen.outside_term += 1
            return False
        return True

    for path in paths:
        try:
            handle = open_log(path)
        except OSError as exc:
            raise Unusable(f"{path}: {exc}") from exc
        with handle:
            for line in handle:
                if "We are validator" in line:
                    match = SELF_LINE.search(line)
                    # A masterchain session prints the set's total weight. A basechain session gives
                    # every member weight 1 and prints the member count. Lines of a set of another
                    # size are left out here; a set of the same size fails the order check.
                    if match and wanted(match.group(1)) and int(match.group(6)) in (total_weight, count):
                        try:
                            adnl = base64.b64decode(match.group(5), validate=True).hex()
                        except ValueError:
                            continue
                        seen.self_positions.append((int(match.group(2)), int(match.group(3)), int(match.group(4)), adnl))
                elif "OurLeaderWindowStarted" in line:
                    match, start, end = WINDOW_LINE.search(line), START_SLOT.search(line), END_SLOT.search(line)
                    if match and start and end and wanted(match.group(1)):
                        seen.own_windows.append(
                            (int(match.group(2)), int(match.group(3)), int(start.group(1)), int(end.group(1))))
                elif "certificate for" in line:
                    match = CERT_LINE.search(line)
                    if not match or not wanted(match.group(1)):
                        continue
                    stamp, workchain, cc_seqno, kind, slot, bitmap = match.groups()
                    if len(bitmap) != count:
                        seen.other_set += 1  # a session of another validator set
                        continue
                    seen.slots[(int(workchain), int(cc_seqno), int(slot))][kind] = bitmap
                    seen.first = stamp if seen.first is None or stamp < seen.first else seen.first
                    seen.last = stamp if seen.last is None or stamp > seen.last else seen.last
    return seen


class Sessions:
    """Session orders of one validator set, and the self-check against the log."""

    def __init__(self, rows: list[dict]):
        self.rows = rows
        self.weights = [row["weight"] for row in rows]
        self._orders: dict[tuple[int, int], list[int]] = {}

    def order(self, workchain: int, cc_seqno: int) -> list[int]:
        key = (workchain, cc_seqno)
        if key not in self._orders:
            self._orders[key] = session_order(self.weights, workchain, cc_seqno)
        return self._orders[key]

    def observer(self, seen: Observed) -> int:
        """Index in ConfigParam 34 of the validator whose log this is."""
        adnls = {adnl for _, _, _, adnl in seen.self_positions}
        if not adnls:
            raise Unusable("SELF-CHECK FAILED: the window holds no 'We are validator' line of this validator set, "
                           "so the session order cannot be checked; widen the window to include a session start")
        if len(adnls) > 1:
            raise Unusable("SELF-CHECK FAILED: the logs are from more than one validator")
        adnl = next(iter(adnls))
        for index, row in enumerate(self.rows):
            if row["adnl"].lower() == adnl:
                return index
        raise Unusable("SELF-CHECK FAILED: the validator that wrote this log is not in this ConfigParam 34")

    def check_order(self, seen: Observed) -> tuple[int, int]:
        """Check each logged own position; return (observer index, sessions checked)."""
        me = self.observer(seen)
        wrong = sum(self.order(wc, cc).index(me) != position for wc, cc, position, _ in seen.self_positions)
        if wrong:
            raise Unusable(f"SELF-CHECK FAILED: the session order is wrong in {wrong} of {len(seen.self_positions)} "
                           "sessions; the ConfigParam 34 does not match these log lines")
        return me, len(seen.self_positions)


def window_sizes(seen: Observed, given: dict[int, int]) -> dict[int, int]:
    """Slots per leader window of each chain that has slots: given, or read from the own windows."""
    sizes = {}
    for workchain in (MASTERCHAIN, BASECHAIN):
        if not any(key[0] == workchain for key in seen.slots):
            continue
        if given.get(workchain):
            sizes[workchain] = given[workchain]
            continue
        widths = collections.Counter(end - start for wc, _, start, end in seen.own_windows if wc == workchain)
        if len(widths) != 1 or next(iter(widths)) <= 0:
            option = "--mc-slots-per-window" if workchain == MASTERCHAIN else "--base-slots-per-window"
            raise Unusable(f"cannot read the {CHAIN_NAME[workchain]} slots per leader window from the log "
                           f"(window widths seen: {dict(widths)}); pass {option}")
        sizes[workchain] = next(iter(widths))
    return sizes


BLOCK, SKIPPED, UNRESOLVED = "block", "skipped", "unresolved"


def slot_outcome(kinds: dict[str, str]) -> str:
    """What the certificates of one slot prove. A notarized slot without its own Finalize
    certificate stays unresolved even with a Skip certificate: its block can still be
    finalized as the parent of a later finalized block."""
    if "Finalize" in kinds:
        return BLOCK
    if "Notarize" in kinds:
        return UNRESOLVED
    return SKIPPED


def leader_skip(rows: list[dict], names: list[str], seen: Observed, given_sizes: dict[int, int],
                margin: float, min_windows: int) -> dict:
    sessions = Sessions(rows)
    me, sessions_checked = sessions.check_order(seen)
    sizes = window_sizes(seen, given_sizes)
    count = len(rows)

    def leader(workchain: int, cc_seqno: int, slot: int) -> int:
        return sessions.order(workchain, cc_seqno)[(slot // sizes[workchain]) % count]

    # Only sessions whose order was checked against a logged position are counted.
    witnessed = {(wc, cc) for wc, cc, _, _ in seen.self_positions}
    unwitnessed = sum((wc, cc) not in witnessed for wc, cc, _ in seen.slots)

    # Every leader window the observer logged as its own must be its own under the formula.
    live = {(wc, cc) for wc, cc, _ in seen.slots} & witnessed
    own = [w for w in seen.own_windows if (w[0], w[1]) in live]
    wrong = sum(start % sizes[wc] != 0 or any(leader(wc, cc, slot) != me for slot in range(start, end))
                for wc, cc, start, end in own)
    if wrong:
        raise Unusable(f"SELF-CHECK FAILED: the leader formula is wrong in {wrong} of {len(own)} of the "
                       "observer's own leader windows; check the slots per leader window")

    led = {wc: [0] * count for wc in sizes}  # slots with a proven outcome: block or skipped
    skipped = {wc: [0] * count for wc in sizes}
    unresolved = {wc: [0] * count for wc in sizes}
    for (workchain, cc_seqno, slot), kinds in seen.slots.items():
        if (workchain, cc_seqno) not in witnessed:
            continue
        index = leader(workchain, cc_seqno, slot)
        outcome = slot_outcome(kinds)
        if outcome == UNRESOLVED:
            unresolved[workchain][index] += 1
            continue
        led[workchain][index] += 1
        skipped[workchain][index] += outcome == SKIPPED

    chains = {}
    for workchain in sizes:
        # One stall skips a whole leader window, so a verdict needs many windows, not many slots.
        enough = min_windows * sizes[workchain]
        rates = {i: 100 * skipped[workchain][i] / led[workchain][i]
                 for i in range(count) if led[workchain][i] >= enough}
        median = statistics.median(rates.values()) if rates else None
        validators = []
        for i in sorted(range(count), key=lambda i: (-(skipped[workchain][i] / led[workchain][i])
                                                     if led[workchain][i] else 1, names[i])):
            verdict = None if i not in rates else ("over" if rates[i] > median + margin else "ok")
            validators.append({
                "name": names[i], "key_id": rows[i]["key_id"].lower(), "led": led[workchain][i],
                "skipped": skipped[workchain][i], "unresolved": unresolved[workchain][i],
                "skip_percent": round(100 * skipped[workchain][i] / led[workchain][i], 2) if led[workchain][i] else None,
                "verdict": verdict,
            })
        total = sum(led[workchain])
        chains[CHAIN_NAME[workchain]] = {
            "slots_per_leader_window": sizes[workchain], "slots": total, "skipped": sum(skipped[workchain]),
            "unresolved": sum(unresolved[workchain]),
            "skipped_percent_of_slots": round(100 * sum(skipped[workchain]) / total, 2) if total else None,
            "median_skip_percent": round(median, 2) if median is not None else None,
            "limit_percent": round(median + margin, 2) if median is not None else None,
            "validators": validators,
        }
    return {
        "version": VERSION, "report": "leader-skip", "window_utc": [seen.first, seen.last],
        "validators": count, "observer": names[me],
        "self_check": {"sessions": sessions_checked, "own_leader_windows": len(own)},
        "margin_points": margin, "min_leader_windows": min_windows, "certificates_of_other_sets": seen.other_set,
        "lines_outside_the_term": seen.outside_term, "slots_of_unchecked_sessions": unwitnessed, "chains": chains,
    }


def certificates(rows: list[dict], names: list[str], seen: Observed) -> dict:
    sessions = Sessions(rows)
    me, sessions_checked = sessions.check_order(seen)
    count = len(rows)
    carried = {wc: [0] * count for wc in (MASTERCHAIN, BASECHAIN)}
    total = {wc: 0 for wc in (MASTERCHAIN, BASECHAIN)}
    witnessed = {(wc, cc) for wc, cc, _, _ in seen.self_positions}
    unwitnessed = sum((wc, cc) not in witnessed for wc, cc, _ in seen.slots)
    for (workchain, cc_seqno, _slot), kinds in seen.slots.items():
        if (workchain, cc_seqno) not in witnessed:
            continue
        order = sessions.order(workchain, cc_seqno)
        for kind, bitmap in kinds.items():
            if kind == "Skip":
                continue
            total[workchain] += 1
            for position, bit in enumerate(bitmap):
                carried[workchain][order[position]] += bit == "V"
    chains = {}
    for workchain in (MASTERCHAIN, BASECHAIN):
        if not total[workchain]:
            continue
        chains[CHAIN_NAME[workchain]] = {
            "certificates": total[workchain],
            "validators": [
                {"name": names[i], "key_id": rows[i]["key_id"].lower(),
                 "share_percent": round(100 * carried[workchain][i] / total[workchain], 2)}
                for i in sorted(range(count), key=lambda i: (carried[workchain][i], names[i]))
            ],
        }
    return {
        "version": VERSION, "report": "certificates", "window_utc": [seen.first, seen.last],
        "validators": count, "observer": names[me], "self_check": {"sessions": sessions_checked},
        "certificates_of_other_sets": seen.other_set, "lines_outside_the_term": seen.outside_term,
        "slots_of_unchecked_sessions": unwitnessed, "chains": chains,
    }


def left_out(result: dict) -> None:
    if result["certificates_of_other_sets"]:
        print(f"left out {result['certificates_of_other_sets']} certificates of a validator set of another size")
    if result["lines_outside_the_term"]:
        print(f"left out {result['lines_outside_the_term']} lines stamped outside this set's term")
    if result["slots_of_unchecked_sessions"]:
        print(f"left out {result['slots_of_unchecked_sessions']} slots of sessions whose start line is not in the input")


def print_leader_skip(result: dict) -> None:
    check = result["self_check"]
    print(f"window {result['window_utc'][0]} .. {result['window_utc'][1]} UTC, {result['validators']} validators, "
          f"observer {result['observer']}")
    print(f"self-check: session order in {check['sessions']} sessions, leader formula in "
          f"{check['own_leader_windows']} own leader windows: OK")
    left_out(result)
    for chain, data in result["chains"].items():
        print(f"{chain}: {data['slots']} slots with a block or a skip ({data['slots_per_leader_window']} per leader "
              f"window), {data['skipped']} skipped ({data['skipped_percent_of_slots']}%), {data['unresolved']} more "
              f"unresolved; median validator {data['median_skip_percent']}%, limit {data['limit_percent']}%")
        for row in data["validators"]:
            mark = {"over": "  OVER LIMIT", "ok": "", None: "  (led too few windows for a verdict)"}[row["verdict"]]
            print(f"  {row['name']:12s} led {row['led']:6d}  skipped {row['skipped']:6d}  "
                  f"unresolved {row['unresolved']:4d}  {row['skip_percent']}%{mark}")


def print_certificates(result: dict) -> None:
    print(f"window {result['window_utc'][0]} .. {result['window_utc'][1]} UTC, {result['validators']} validators, "
          f"observer {result['observer']}; session order checked in {result['self_check']['sessions']} sessions")
    print("share of the Notarize and Finalize certificates this node accepted that carry each validator's vote;")
    print("a low share means the vote arrived late here, not that it was not cast (see --help)")
    left_out(result)
    for chain, data in result["chains"].items():
        print(f"{chain}: {data['certificates']} certificates")
        for row in data["validators"]:
            print(f"  {row['name']:12s} {row['share_percent']}%")


def utc_time(text: str) -> str:
    if text and not TIME.fullmatch(text):
        raise argparse.ArgumentTypeError('expected "YYYY-MM-DD HH:MM" or "YYYY-MM-DD HH:MM:SS" (UTC)')
    return text


def positive(text: str) -> int:
    value = int(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="report", required=True)

    def common(name: str, logs: bool) -> argparse.ArgumentParser:
        p = sub.add_parser(name)
        p.add_argument("--config34", required=True, type=Path, help="base64 ConfigParam 34 BOC of the term")
        p.add_argument("--names", type=Path, help="JSON object {key_id_hex: name}")
        p.add_argument("--json", action="store_true")
        if logs:
            p.add_argument("--since", type=utc_time, default="", help='"YYYY-MM-DD HH:MM[:SS]" UTC, inclusive')
            p.add_argument("--until", type=utc_time, default="", help='"YYYY-MM-DD HH:MM[:SS]" UTC, exclusive')
            p.add_argument("logs", nargs="+", type=Path)
        return p

    common("members", logs=False)
    skip = common("leader-skip", logs=True)
    skip.add_argument("--margin", type=float, default=5.0,
                      help="points above the median validator's skip rate that are still within the limit")
    skip.add_argument("--min-windows", type=positive, default=20,
                      help="a validator that led fewer slots than this many leader windows hold gets no verdict "
                           "and does not count toward the median")
    skip.add_argument("--mc-slots-per-window", type=positive,
                      help="masterchain slots per leader window, if the log has no OurLeaderWindowStarted line")
    skip.add_argument("--base-slots-per-window", type=positive, help="the same for the basechain")
    common("certificates", logs=True)
    args = parser.parse_args(argv)

    try:
        vset = load_validator_set(args.config34)
        rows = vset.rows
        names = load_names(args.names, rows)
        if args.report == "members":
            result = {"version": VERSION, "report": "members", "validators": len(rows),
                      "total_weight": sum(row["weight"] for row in rows),
                      "members": [{"name": names[i], "key_id": row["key_id"].lower(), "weight": row["weight"]}
                                  for i, row in enumerate(rows)]}
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print(f"{result['validators']} validators, total weight {result['total_weight']}")
                for member in sorted(result["members"], key=lambda m: m["name"]):
                    print(f"  {member['name']:12s} key_id {member['key_id'][:16]}  weight {member['weight']}")
            return 0
        if args.report == "leader-skip" and not (math.isfinite(args.margin) and args.margin >= 0):
            raise Unusable("--margin must be a finite number, zero or more")
        seen = read_logs(args.logs, len(rows), sum(row["weight"] for row in rows), args.since, args.until, vset)
        if not seen.slots:
            print("no certificate of this validator set in the window", file=sys.stderr)
            return 1
        if args.report == "leader-skip":
            sizes = {MASTERCHAIN: args.mc_slots_per_window, BASECHAIN: args.base_slots_per_window}
            result = leader_skip(rows, names, seen, sizes, args.margin, args.min_windows)
        else:
            result = certificates(rows, names, seen)
    except Unusable as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
    elif args.report == "leader-skip":
        print_leader_skip(result)
    else:
        print_certificates(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
