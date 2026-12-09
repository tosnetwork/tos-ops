#!/usr/bin/env python3
"""Per-validator consensus participation: blocks created, read from the chain.

  consensus-participation.py collect      --rpc URL [--rpc URL ...] --store FILE [--chain masterchain|basechain]
                                          [--slots] [--since T] [--until T] [--from-seqno N] [--to-seqno N]
  consensus-participation.py produced     --config34 FILE --store FILE [--names FILE] [--since T] [--until T]
  consensus-participation.py members      --config34 FILE [--names FILE]
  consensus-participation.py leader-skip  --config34 FILE [--names FILE] [--since T] [--until T] LOG [LOG ...]
  consensus-participation.py certificates --config34 FILE [--names FILE] [--since T] [--until T] LOG [LOG ...]

collect and produced answer "which validators are doing their part" from chain
data. Use them to judge a validator. leader-skip and certificates read one
validator's log instead; they are indicative only (see below).

collect (reads a node, writes the store)
    Walks a range of blocks of one chain and appends one line per block to
    --store: seqno, gen_utime, catchain_seqno, validator_list_hash_short and,
    on the masterchain, created_by. It only reads (getBlockHeader, getShards,
    getShardBlockProof, with --slots getMasterchainBlockSignatures) and sends
    nothing. Blocks already in the store are not fetched again, so an
    interrupted run continues where it stopped; a fragment that a cut-off
    write left at the end of the store is cut off in place first, and the
    lines before it are never written again. With --since/--until the block
    before the window and the block after it are fetched as well: produced
    needs them to know that the store holds the whole window. With --slots, a
    masterchain block held without a slot is asked for again (header and
    signatures only; the stored creator is kept) and stored only if the slot
    is there now. --workers bounds the reads in
    flight; with several --rpc the reads are spread over the nodes and a failed
    read is retried on the next node. --rate bounds the calls a second to each
    node, over all workers. A node allows one source address a fixed number of
    requests per window, and on a validator the node's elections service reads
    from the same address: when the node refuses a read for its rate limit,
    no worker reads from that node until the hold is over, and the refusals are
    reported. What counts is the address the node sees: a read through an SSH
    forward to a validator's loopback port is a read from 127.0.0.1 there.
    Exit status 1 means some blocks could not be fetched: run it again.

    Where created_by comes from. The node's JSON-RPC has no method that returns
    a block or its creator. One reply does carry a masterchain block's extra
    cell, where created_by lives: getShardBlockProof, the proof that ties a
    basechain block to the masterchain block that first referenced it. collect
    asks it for the newest basechain block a masterchain block references,
    hashes the returned proof and accepts the creator only if the proof hashes
    to that masterchain block. Two limits follow, and both are reported, never
    filled in:

      - a masterchain block that references no new basechain block has no such
        proof: its creator is unknown (about one block in eight in epoch 9);
      - no reply carries a basechain block's extra cell, so the creator of a
        basechain block cannot be read through the JSON-RPC at all.

    The node finds the proof through the masterchain block it has on record
    for the basechain block. A node whose state was downloaded or imported can
    have that record set from the block it started at, so for some blocks the
    proof is unavailable; no creator is stored then. A proof is used only if
    it hashes to the block, so this limits what is available, not what is true.

produced (offline, from the store)
    Counts, per validator, the masterchain blocks it created in the window, and
    compares each validator with an equal share and with the median validator.
    Leaders rotate by position, whatever their weight, so every member of a
    set leads the same number of windows over time and an equal share is what
    a member that always produces would get. A validator is "under" when it
    created less than (100 - --block-margin)% of the median validator's blocks
    (half, by default). The median, not the average: validators that create
    nothing pull the average down and would loosen the limit for the rest.
    There is no verdict until the median validator has --min-blocks blocks
    (200 by default) in the window.

    A block whose creator the node does not serve is never read as "not
    created". It goes to the leader of its slot when its signatures are on
    record and are for the block's own candidate, and is printed apart from
    the blocks counted by created_by. The rest, and the blocks missing from
    the store, are without owner: a validator is "under" only if it would be
    even with all of them added to it, "ok" only if it is above the limit even
    with them handed out to raise the median as far as they can, and
    "inconclusive" otherwise.

    The block limit is wide on purpose. A masterchain leader proposes an empty
    candidate, not a block, whenever its previous block is not final yet, so
    the number of blocks a healthy leader fits into its four slots depends on
    how fast the others' votes reach it. Healthy validators differ by tens of
    percent in blocks created (57% to 136% of the median on 2026-12-08). The
    block count separates a validator that produces from one that does not;
    the slot rate below is the measure to compare producing validators by.

    The window. With --from-seqno/--to-seqno the report covers exactly those
    seqnos, and every one the store does not hold, also at either end, is a
    block without owner. With --since/--until alone the store must hold the
    block before the first block of the window and the block after the last:
    otherwise it does not show that it holds the whole window, and the report
    gives the counts of what is held, says so, and gives no verdict.

    Which blocks count. A block header carries validator_list_hash_short: a
    checksum over the session number and, in session order, each member's
    identity, consensus key, weight and address. produced recomputes it from
    ConfigParam 34 and the reproduced session order for every session, and
    counts only blocks whose header matches. Blocks of any other set, or of a
    session whose order this tool would get wrong, do not match; they are
    counted as "of another set" and left out. Log time and term times play no
    part. (The checksum is 32 bits: it rules out a mistake, not a forgery; the
    blocks themselves are final only because the validators signed them.)

    With --slots at collection, the slot rate. The signatures of a masterchain
    block are for a candidate in slot s, whose parent candidate sits in slot p.
    With s0 the slot of the nearest earlier block of the session whose slot is
    on record (-1 at a session start):

        s, and p when p > s0   held a candidate the final chain kept: present
        p+1 .. s-1             held nothing the final chain kept: passed over
        s0+1 .. p-1            unresolved: the parent's own parent is not on
                               record, so these may be either; blocks stored
                               without a slot sit here too

    Each slot is charged to its leader, (slot // 4) % validators in the session
    order. A validator's passed-over rate is passed / (present + passed); the
    range printed beside it counts the unresolved slots as all present or all
    passed over. It is "over" only when even its lowest rate is above the
    median of the highest rates plus --margin, "ok" only when even its highest
    is within the median of the lowest plus --margin, and "inconclusive"
    otherwise. Every validator that led --min-windows windows is part of both
    medians; one with nothing but unresolved slots counts as 0% to 100%.
    Blocks without a slot after the last slot on record of a session cannot be
    placed: while there are any, or any block of the window is missing from
    the store, every slot verdict is "inconclusive". A present slot is not always a new block: masterchain leaders
    alternate blocks with empty candidates that carry none, so blocks created
    and slots present are different counts. As a self-check, created_by of
    every block must be the leader of the block's slot; if not, nothing is
    printed (exit 2).

    What this does not prove. A slot passed over, or a block not created, is
    usually the leader's doing (down, behind, too slow), but a candidate that
    the others did not notarize in time is passed over as well, and a
    network-wide stall passes over healthy leaders. Slots after the last
    block of a session are not counted. Nothing here covers the basechain per
    validator: for it the report gives the blocks and sessions of the set only.

leader-skip (indicative only: from one validator's log, not from the chain)
    A certificate the observing node logged is not the fate of the block: a
    block can be final without its own Finalize certificate in the log, and a
    session's lines can fall outside its term. Do not judge a validator by this
    report alone; use produced.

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

How the session order is known (leader-skip and certificates)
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
                 let --since/--until span a handover. (produced needs no such
                 care: it leaves out the blocks of any other set.)
    --store      the file collect writes and produced reads: one JSON object
                 per line. It holds public chain data only.
    --rpc        JSON-RPC address of a synced node, for collect.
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

Exit status: 0 with a result, 1 when the window holds no certificate or block
of this validator set or collect could not fetch every block, 2 when a
self-check fails, an input is unusable or no node answers.
"""

from __future__ import annotations

import argparse
import base64
import calendar
import collections
import gzip
import hashlib
import json
import math
import os
import re
import statistics
import struct
import sys
import threading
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
    print("indicative only: certificates one node logged, not the fate of the blocks; judge with 'produced'")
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


# --- chain data: who created each block ---------------------------------------------------------

STORE_VERSION = "tos-testnet.consensus-participation.blocks.v1"
SHARD_TEXT = "-9223372036854775808"
LIST_HASH_MAGIC = 0x79AE62D2
BLOCK_TAG, BLOCK_EXTRA_TAG = 0x11EF55AA, 0x4A33F6FD
CANDIDATE_ORDINARY, CANDIDATE_EMPTY = 0x3F6431F8, 0x8354642D
PARENT_SOME, PARENT_NONE, CANDIDATE_ID = 0x1A4B9AF1, 0x22CBCCA9, 0xB691CD3F
MC_SLOTS_PER_WINDOW = 4

_CRC32C_TABLE: list[int] = []


def crc32c(data: bytes) -> int:
    if not _CRC32C_TABLE:
        for index in range(256):
            value = index
            for _ in range(8):
                value = (value >> 1) ^ 0x82F63B78 if value & 1 else value >> 1
            _CRC32C_TABLE.append(value)
    crc = 0xFFFFFFFF
    for byte in data:
        crc = _CRC32C_TABLE[(crc ^ byte) & 0xFF] ^ (crc >> 8)
    return crc ^ 0xFFFFFFFF


def list_hash(rows: list[dict], workchain: int, cc_seqno: int) -> int:
    """The validator_list_hash_short a block header of this session carries when the session is
    one of this set: a checksum over the session number and, in session order, every member's
    identity, consensus key, weight and network address. A basechain session gives every
    member weight 1."""
    order = session_order([row["weight"] for row in rows], workchain, cc_seqno)
    out = [struct.pack("<III", LIST_HASH_MAGIC, cc_seqno, len(order))]
    for index in order:
        row = rows[index]
        weight = row["weight"] if workchain == MASTERCHAIN else 1
        out.append(bytes.fromhex(row["id"]) + bytes.fromhex(row["key_id"]) + struct.pack("<Q", weight)
                   + bytes.fromhex(row["adnl"]))
    return crc32c(b"".join(out))


def _proof_hash(cell) -> tuple[bytes, int]:
    """Hash and depth, as the block itself has them, of a cell of a Merkle proof. A pruned branch
    gives the hash it stands for. Any other special cell makes the result differ from the block's
    hash, which the caller refuses."""
    if cell.exotic and not cell.refs:
        if cell.bits != 288 or cell.data[0] != 1 or cell.data[1] != 1:
            raise Unusable("the block proof holds a special cell that is not a pruned branch")
        return cell.data[2:34], int.from_bytes(cell.data[34:36], "big")
    full, rest = divmod(cell.bits, 8)
    body = cell.data[:full]
    if rest:
        body += bytes([(cell.data[full] & (0xFF << (8 - rest)) & 0xFF) | (0x80 >> rest)])
    children = [_proof_hash(ref) for ref in cell.refs]
    digest = hashlib.sha256(bytes([len(cell.refs), full * 2 + (1 if rest else 0)]) + body)
    for _, depth in children:
        digest.update(depth.to_bytes(2, "big"))
    for child, _ in children:
        digest.update(child)
    return digest.digest(), 1 + max(depth for _, depth in children) if children else 0


def creator_from_proof(proof: bytes, root_hash: bytes) -> str:
    """created_by of the block with this root hash, from a Merkle proof of that block which keeps
    the block's extra cell. The proof is hashed here, so the creator is the one in that block."""
    try:
        cells, root = lib.parse_boc_cells(proof, exotic=True)
        top = cells[root]
        if not (top.exotic and len(top.refs) == 1 and top.bits == 280 and top.data[0] == 3):
            raise Unusable("not a Merkle proof")
        block = top.refs[0]
        if len(block.refs) != 4 or int.from_bytes(block.data[:4], "big") != BLOCK_TAG:
            raise Unusable("the proof is not of a block")
        extra = block.refs[3]
        if extra.exotic and not extra.refs:
            raise Unusable("the proof leaves out the block's extra cell")
        if extra.bits != 545 or int.from_bytes(extra.data[:4], "big") != BLOCK_EXTRA_TAG:
            raise Unusable("the block's extra cell has an unknown layout")
        if not (_proof_hash(block)[0] == top.data[1:33] == root_hash):
            raise Unusable("the proof does not hash to the block")
        return extra.data[36:68].hex()
    except (lib.TestnetError, IndexError, RecursionError) as exc:
        raise Unusable(f"unreadable block proof ({exc})") from exc


def decode_candidate(data: bytes, root_hash: bytes) -> tuple[bool, int | None]:
    """(empty, parent slot) of the candidate a masterchain block's signatures are for. An empty
    candidate carries no new block: it finalizes the block of an earlier slot."""
    def word(at: int) -> int:
        if at + 4 > len(data):
            raise Unusable("truncated candidate")
        return int.from_bytes(data[at:at + 4], "little")

    kind = word(0)
    if kind not in (CANDIDATE_ORDINARY, CANDIDATE_EMPTY) or data[20:52] != root_hash:
        raise Unusable("the signed candidate is not for this block")
    if kind == CANDIDATE_EMPTY:
        if len(data) != 84 + 36:
            raise Unusable("unknown empty-candidate layout")
        return True, word(84)
    parent = word(116)
    if parent == PARENT_NONE and len(data) == 120:
        return False, None
    if parent == PARENT_SOME and word(120) == CANDIDATE_ID and len(data) == 160:
        return False, word(124)
    raise Unusable("unknown candidate layout")


class RpcFailed(Exception):
    def __init__(self, message: str, reason: str = ""):
        super().__init__(message)
        self.reason = reason


class RateLimited(Exception):
    """The node refused the call because its source used up its request budget (HTTP 429)."""

    def __init__(self, retry_after: float | None = None):
        super().__init__("rate limited")
        self.retry_after = retry_after


def http_post(url: str, payload: dict, timeout: float) -> dict:
    import urllib.error
    import urllib.request
    request = urllib.request.Request(url, json.dumps(payload).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as exc:
        if exc.code != 429:
            raise
        try:
            retry_after = float(exc.headers.get("Retry-After", ""))
        except (TypeError, ValueError):
            retry_after = None
        raise RateLimited(retry_after if retry_after is not None and retry_after > 0 else None) from exc


# A node counts the requests of one source address over a sliding window (600 in 10 s on the
# public testnet). On a validator this tool reads the node's own JSON-RPC from 127.0.0.1, the
# same source as the node's elections service, so the two share one budget. The default pace
# leaves two thirds of it to the elections service.
DEFAULT_RATE = 20.0
# The reason the node gives for a rate-limit refusal, at HTTP 429 and at HTTP 200 alike.
RATE_LIMITED = "RATE_LIMITED"
# After a refusal every worker waits, not only the one that was refused: the budget is shared.
BACKOFF_FIRST, BACKOFF_CAP = 1.0, 15.0
# Refusals one call sits out before it gives up on its block. The waits add up to 45 s and the
# last two are each longer than the node's window, so a call fails only when something else
# keeps the budget used up.
RATE_LIMIT_TRIES = 7


class Rpc:
    """JSON-RPC reads against one or more nodes. A call starts at the caller's preferred node and
    moves to the next one on every failure.

    Calls are paced per node, over all threads: at most `rate` a second. When a node refuses a
    call for its rate limit (HTTP 429 before the method runs, or a RATE_LIMITED error at HTTP 200
    from the method's own budget), no call to that node starts until the hold is over, including
    the calls of threads that were already waiting for their turn. The hold is the node's
    Retry-After when it sends one (the node of this release sends none), or else a delay that
    doubles with each refusal in a row (BACKOFF_FIRST up to BACKOFF_CAP). A refusal does not use
    up one of the call's attempts."""

    def __init__(self, urls: list[str], attempts: int = 4, timeout: float = 30.0, post=http_post, pause: float = 0.5,
                 rate: float = DEFAULT_RATE, clock=time.monotonic, sleep=time.sleep):
        if not rate > 0:
            raise ValueError("rate must be positive")
        self.urls, self.attempts, self.timeout, self.post, self.pause = urls, max(attempts, len(urls)), timeout, post, pause
        self.interval, self.clock, self.sleep = 1.0 / rate, clock, sleep
        self.lock = threading.Lock()
        self.next_at = [0.0] * len(urls)  # pace: earliest start of the next call to each node
        self.hold_until = [0.0] * len(urls)  # rate limit: no call to the node starts before this
        self.streak = [0] * len(urls)  # refusals in a row from each node
        self.calls = 0
        self.rate_limited = 0

    def _turn(self, index: int) -> None:
        """Wait until a call to the node may start, and take that start. A thread sleeps outside
        the lock and looks again when it wakes: a hold that began while it slept applies to it,
        and of several threads that wake together one takes the start and the others wait on."""
        while True:
            with self.lock:
                now = self.clock()
                start = max(self.next_at[index], self.hold_until[index])
                if start <= now:
                    self.next_at[index] = now + self.interval
                    self.calls += 1
                    return
            self.sleep(start - now)

    def _refused(self, index: int, retry_after: float | None) -> None:
        with self.lock:
            self.rate_limited += 1
            self.streak[index] += 1
            delay = retry_after if retry_after is not None else min(
                BACKOFF_CAP, BACKOFF_FIRST * 2 ** (self.streak[index] - 1))
            self.hold_until[index] = max(self.hold_until[index], self.clock() + delay)

    def _answered(self, index: int) -> None:
        with self.lock:
            self.streak[index] = 0

    def _read(self, index: int, method: str, params: dict) -> dict:
        """The node's reply, or RateLimited for either form of its rate-limit refusal."""
        reply = self.post(self.urls[index], {"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                          self.timeout)
        error = reply.get("error") if isinstance(reply, dict) else None
        data = error.get("data") if isinstance(error, dict) else None
        if isinstance(data, dict) and data.get("reason") == RATE_LIMITED:
            raise RateLimited()
        return reply

    def call(self, method: str, params: dict, prefer: int = 0) -> dict:
        failure = RpcFailed(f"{method}: not tried")
        attempt = refusals = 0
        while attempt < self.attempts:
            index = (prefer + attempt + refusals) % len(self.urls)
            self._turn(index)
            try:
                reply = self._read(index, method, params)
            except RateLimited as exc:
                self._refused(index, exc.retry_after)
                refusals += 1
                failure = RpcFailed(f"{method}: node {index + 1}: rate limited", RATE_LIMITED)
                if refusals >= RATE_LIMIT_TRIES:
                    break
                continue
            except (OSError, ValueError) as exc:
                failure = RpcFailed(f"{method}: node {index + 1}: {type(exc).__name__}")
            else:
                self._answered(index)
                if isinstance(reply, dict) and isinstance(reply.get("result"), dict):
                    return reply["result"]
                error = reply.get("error") if isinstance(reply, dict) else None
                error = error if isinstance(error, dict) else {}
                data = error.get("data") if isinstance(error.get("data"), dict) else {}
                failure = RpcFailed(f"{method}: node {index + 1}: {error.get('message', 'no result')}",
                                    str(data.get("reason", "")))
            attempt += 1
            if attempt < self.attempts:
                self.sleep(self.pause * attempt)
        raise failure


def _selector(workchain: int, seqno: int) -> dict:
    return {"workchain": workchain, "shard": SHARD_TEXT, "seqno": seqno}


def fetch_block(rpc: Rpc, workchain: int, seqno: int, slots: bool, prefer: int = 0, held: dict | None = None) -> dict:
    """One store record. Every chain: seqno, gen_utime, catchain_seqno, validator_list_hash_short.
    Masterchain also: creator (None when the node cannot serve it) and, with slots, the consensus
    slot of the block's signatures and of that candidate's parent. A record the store already
    holds without the slot keeps its creator, if the header still agrees with it."""
    try:
        header = rpc.call("getBlockHeader", _selector(workchain, seqno), prefer)
        root_hash = base64.b64decode(header["id"]["root_hash"], validate=True)
        if header["id"]["workchain"] != workchain or header["id"]["seqno"] != seqno or len(root_hash) != 32:
            raise Unusable(f"block {workchain}:{seqno}: the node answered for another block")
        record = {"wc": workchain, "seqno": seqno, "utime": int(header["gen_utime"]),
                  "cc": int(header["catchain_seqno"]), "vlh": int(header["validator_list_hash_short"])}
        if workchain != MASTERCHAIN:
            return record
        # The node serves a masterchain block's extra cell (which holds created_by) in one reply
        # only: the proof that ties a basechain block to the masterchain block that first
        # referenced it. A masterchain block that referenced no new basechain block has no such
        # reply, and its creator stays unknown.
        record["creator"] = None
        if held is not None and all(held.get(key) == value for key, value in record.items() if key != "creator"):
            record["creator"], tops = held.get("creator"), []
        else:
            tops = [s for s in rpc.call("getShards", _selector(workchain, seqno), prefer)["shards"]
                    if s["workchain"] == BASECHAIN]
        for top in tops:
            proof = rpc.call("getShardBlockProof", {"workchain": BASECHAIN, "shard": top["shard"], "seqno": top["seqno"]},
                             prefer)
            if proof["masterchain_id"]["seqno"] == seqno and proof["links"]:
                record["creator"] = creator_from_proof(base64.b64decode(proof["links"][0]["proof"], validate=True),
                                                       root_hash)
                break
        if slots:
            record.update({"slot": None, "pslot": None, "empty": None})
            try:
                signed = rpc.call("getMasterchainBlockSignatures", _selector(workchain, seqno), prefer)
            except RpcFailed as exc:
                if exc.reason != "BLOCK_UNAVAILABLE":  # the node no longer serves this block's signatures
                    raise
            else:
                if signed.get("@type") != "blocks.blockSignatures.simplexPq" or int(signed["cc_seqno"]) != record["cc"]:
                    raise Unusable(f"block {workchain}:{seqno}: unknown signature set")
                empty, parent = decode_candidate(base64.b64decode(signed["candidate"], validate=True), root_hash)
                record.update({"slot": int(signed["slot"]), "pslot": parent, "empty": empty})
        return record
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise Unusable(f"block {workchain}:{seqno}: unexpected reply ({type(exc).__name__}: {exc})") from exc


def _is_record(line: str) -> bool:
    try:
        record = json.loads(line)
        if record.get("store") == STORE_VERSION:
            return True
        int(record["wc"]), int(record["seqno"]), int(record["utime"]), int(record["cc"]), int(record["vlh"])
        return True
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def load_store(path: Path) -> dict[tuple[int, int], dict]:
    """Records by (workchain, seqno); a later line replaces an earlier one. A cut-off last line,
    left by an interrupted run, is dropped."""
    blocks: dict[tuple[int, int], dict] = {}
    if not path.exists():
        return blocks
    try:
        lines = path.read_text().split("\n")
    except OSError as exc:
        raise Unusable(f"{path}: {exc}") from exc
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
            if record.get("store") == STORE_VERSION:
                continue
            key = (int(record["wc"]), int(record["seqno"]))
            int(record["utime"]), int(record["cc"]), int(record["vlh"])
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            if number == len(lines):
                continue
            raise Unusable(f"{path}: line {number} is not a block record") from exc
        blocks[key] = record
    return blocks


def seqno_at(rpc: Rpc, workchain: int, stamp: int, last: int) -> int:
    """The first seqno in 1..last whose gen_utime is stamp or later; last + 1 if there is none."""
    low, high = 1, last + 1
    while low < high:
        middle = (low + high) // 2
        if int(rpc.call("getBlockHeader", _selector(workchain, middle))["gen_utime"]) >= stamp:
            high = middle
        else:
            low = middle + 1
    return low


def repair_tail(store: Path) -> None:
    """Make the store end with a whole line, touching nothing but its end. An interrupted run can
    leave the last line without its newline: a whole record gets the newline appended, anything
    else is a fragment and is cut off in place, so that it never ends up in the middle. The lines
    before it are never rewritten: they may hold what no node serves any more."""
    try:
        data = store.read_bytes()
        if not data or data.endswith(b"\n"):
            return
        keep = data.rfind(b"\n") + 1
        try:
            whole = _is_record(data[keep:].decode())
        except UnicodeDecodeError:
            whole = False
        if whole:
            with open(store, "ab") as out:
                out.write(b"\n")
        else:
            os.truncate(store, keep)
    except OSError as exc:
        raise Unusable(f"{store}: {exc}") from exc


def collect(rpc: Rpc, store: Path, workchain: int, first: int, last: int, slots: bool, workers: int,
            progress=None) -> dict:
    """Fetch every block of first..last that the store does not hold yet and append it. When slots
    are asked for, a masterchain block held without a slot is asked for again (its stored creator
    is kept), and written only if the slot is there now. Safe to interrupt and run again."""
    import concurrent.futures
    held = load_store(store)
    wants_slot = slots and workchain == MASTERCHAIN
    todo = [seqno for seqno in range(first, last + 1)
            if (workchain, seqno) not in held or (wants_slot and held[(workchain, seqno)].get("slot") is None)]
    done, failed, unchanged = 0, [], 0
    if store.exists():
        repair_tail(store)
    fresh = not store.exists() or store.stat().st_size == 0
    with open(store, "a") as out:
        if fresh:
            out.write(json.dumps({"store": STORE_VERSION}) + "\n")
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            jobs = {pool.submit(fetch_block, rpc, workchain, seqno, slots, number % len(rpc.urls),
                                held.get((workchain, seqno))): seqno for number, seqno in enumerate(todo)}
            try:
                for job in concurrent.futures.as_completed(jobs):
                    try:
                        record = job.result()
                        if record == held.get((workchain, jobs[job])):
                            unchanged += 1  # still no slot to be had: nothing new to store
                        else:
                            out.write(json.dumps(record, separators=(",", ":")) + "\n")
                            done += 1
                    except (RpcFailed, Unusable) as exc:
                        failed.append((jobs[job], str(exc)))
                    if (done + unchanged + len(failed)) % 200 == 0:
                        out.flush()
                        if progress:
                            progress(done + unchanged, len(failed), len(todo))
            except KeyboardInterrupt:
                pool.shutdown(wait=False, cancel_futures=True)
                raise
    return {"version": VERSION, "report": "collect", "chain": CHAIN_NAME[workchain], "first_seqno": first,
            "last_seqno": last, "already_held": last - first + 1 - len(todo), "fetched": done,
            "asked_again_and_still_without_slot": unchanged,
            "failed": len(failed), "failures": [f"{seqno}: {why}" for seqno, why in sorted(failed)[:10]],
            "rpc_calls": rpc.calls, "rate_limited": rpc.rate_limited}


def _utc(stamp: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(stamp))


def _unix(text: str) -> int:
    return calendar.timegm(time.strptime(text, "%Y-%m-%d %H:%M:%S" if text.count(":") == 2 else "%Y-%m-%d %H:%M"))


def slot_outcomes(rows: list[dict], inside: list[dict], held: dict[tuple[int, int], dict], window: int) -> dict:
    """What the masterchain's own signatures prove about the slots of its sessions.

    `inside` is every block of the set in the window, by seqno. The signatures of block B are for
    a candidate in slot s whose parent sits in slot p. The anchor is the nearest earlier block of
    the same session whose slot is on record, in slot s0; a session starts before slot 0. Then

        s, and p when p > s0   held a candidate that is part of the final chain: present
        p+1 .. s-1             held nothing the final chain kept: passed over
        s0+1 .. p-1            unresolved: the parent's own parent is not on record, and blocks
                               between the anchor and B whose slot is missing sit here too

    Each slot goes to its leader. Evidence that is missing is never read as a passed-over slot:
    it becomes unresolved slots, or, where even the slots are unknown (blocks without a slot
    after the last anchor of a session), a count that withholds every verdict. A session none of
    whose blocks has a slot is outside the analysis and counted."""
    count = len(rows)
    present, passed, unresolved = [0] * count, [0] * count, [0] * count
    weights = [row["weight"] for row in rows]
    sessions: dict[int, list[dict]] = {}
    for block in inside:
        sessions.setdefault(block["cc"], []).append(block)
    edges = checked = with_slot = tail = bare_sessions = 0
    first_seqno = inside[0]["seqno"] if inside else 0
    for cc, blocks in sessions.items():
        if all(block.get("slot") is None for block in blocks):
            bare_sessions += 1
            continue
        order = session_order(weights, MASTERCHAIN, cc)

        def leader(at: int) -> int:
            return order[(at // window) % count]

        anchor: dict | None = None  # the nearest earlier block of this session with a slot
        before = held.get((MASTERCHAIN, blocks[0]["seqno"] - 1))
        seqno = blocks[0]["seqno"] - 1
        while (MASTERCHAIN, seqno) in held and held[(MASTERCHAIN, seqno)]["cc"] == cc:
            if held[(MASTERCHAIN, seqno)].get("slot") is not None:
                anchor = held[(MASTERCHAIN, seqno)]  # a block of this session just before the window
                break
            seqno -= 1
        opens = before is not None and before["cc"] != cc  # the session's first block is in the window
        waiting = 0  # blocks without a slot since the anchor
        for block in blocks:
            slot, parent = block.get("slot"), block.get("pslot")
            if slot is None:
                waiting += 1
                continue
            with_slot += 1
            if block.get("creator") and not block.get("empty"):
                checked += 1
                if rows[leader(slot)]["id"] != block["creator"]:
                    raise Unusable(f"SELF-CHECK FAILED: masterchain block {block['seqno']} was created by "
                                   f"{block['creator'][:12]}, not by the leader of its slot {slot}; check the set "
                                   "and --mc-slots-per-window")
            between = block["seqno"] - anchor["seqno"] - 1 if anchor else 0  # blocks after the anchor, before B
            if anchor is None and parent is not None and not opens and not waiting and block["seqno"] == first_seqno:
                # The window starts inside this session: what came before B is outside the window.
                start, edges = parent - 1, edges + 1
            elif anchor is None:
                start = -1
            else:
                start = anchor["slot"]
                if parent is None:
                    raise Unusable(f"SELF-CHECK FAILED: masterchain block {block['seqno']} has no parent candidate "
                                   "in the middle of a session")
            floor = start + (between if anchor else 0)  # each block in between needs a slot of its own
            if parent is None:
                parent = -1
            if not (start <= parent < slot and floor <= max(parent, start)):
                raise Unusable(f"SELF-CHECK FAILED: masterchain block {block['seqno']} has slot {slot}, parent slot "
                               f"{parent} and follows slot {start} after {between} blocks; the slots do not form "
                               "a chain")
            present[leader(slot)] += 1
            if parent > start:
                present[leader(parent)] += 1
            for at in range(start + 1, parent):
                unresolved[leader(at)] += 1
            for at in range(parent + 1, slot):
                passed[leader(at)] += 1
            anchor, waiting = block, 0
        tail += waiting
    return {"present": present, "passed": passed, "unresolved": unresolved, "blocks_with_slot": with_slot,
            "blocks_before_which_the_window_starts": edges, "creators_checked_against_slot_leader": checked,
            "blocks_without_slot_after_the_last_slot_of_a_session": tail, "sessions_without_any_slot": bare_sessions}


def highest_median(values: list[int], extra: int) -> float:
    """The largest median the values can have after `extra` more units are handed out among them
    (an upper bound when the number of values is even)."""
    need = (len(values) + 1) // 2 if len(values) % 2 else len(values) // 2
    top = sorted(values, reverse=True)[:need]
    low, high = min(top), max(top) + extra
    while low < high:
        middle = (low + high + 1) // 2
        if sum(max(0, middle - value) for value in top) <= extra:
            low = middle
        else:
            high = middle - 1
    return float(low)


def produced(rows: list[dict], names: list[str], held: dict[tuple[int, int], dict], since: int | None,
             until: int | None, first: int | None, last: int | None, margin: float, block_margin: float,
             min_blocks: int, min_windows: int, window: int = MC_SLOTS_PER_WINDOW) -> dict:
    count = len(rows)
    seat = {row["id"].lower(): index for index, row in enumerate(rows)}
    weights = [row["weight"] for row in rows]
    chains = {}
    stamps: list[int] = []
    for workchain in (MASTERCHAIN, BASECHAIN):
        inside = sorted((record for (wc, _), record in held.items() if wc == workchain
                         and (since is None or record["utime"] >= since) and (until is None or record["utime"] < until)
                         and (first is None or record["seqno"] >= first) and (last is None or record["seqno"] <= last)),
                        key=lambda record: record["seqno"])
        if not inside:
            continue
        # The span the caller asked for: a seqno bound stands as given, whatever the store holds.
        # Every seqno of the span that the store does not hold at all is a missing block.
        low = inside[0]["seqno"] if first is None else first
        high = inside[-1]["seqno"] if last is None else last
        missing = sum((workchain, seqno) not in held for seqno in range(low, high + 1))
        # A time bound without a seqno bound says nothing about seqnos. The store shows that it
        # reaches the edge of the window only by holding the block on the other side of it: a held
        # neighbour of the first or last block inside that is not inside itself.
        starts = (since is None or first is not None or inside[0]["seqno"] == 1
                  or (workchain, inside[0]["seqno"] - 1) in held)
        ends = until is None or last is not None or (workchain, inside[-1]["seqno"] + 1) in held
        hashes: dict[int, int] = {}
        bound = [r for r in inside if hashes.setdefault(r["cc"], list_hash(rows, workchain, r["cc"])) == r["vlh"]]
        stamps += [inside[0]["utime"], inside[-1]["utime"]]
        chain = {
            "first_seqno": low, "last_seqno": high,
            "blocks_missing_from_the_store": missing,
            "store_reaches_the_start_of_the_window": starts, "store_reaches_the_end_of_the_window": ends,
            "blocks": len(bound), "blocks_of_another_set": len(inside) - len(bound),
            "sessions": len({r["cc"] for r in bound}),
        }
        chains[CHAIN_NAME[workchain]] = chain
        if workchain != MASTERCHAIN:
            chain["validators"] = None
            chain["creators"] = ("not available: the node's JSON-RPC serves the creator of masterchain blocks only, "
                                 "and a basechain header carries neither the creator nor the slot")
            continue
        slots = slot_outcomes(rows, bound, held, window) if any(r.get("slot") is not None for r in bound) else None
        # A block is attributed by its created_by. Where the node does not serve that, the block
        # goes to the leader of its slot if its signatures are for the block's own candidate: the
        # self-check above holds every served creator to exactly that rule. What is left has no
        # owner, and neither have the blocks missing from the store.
        made, by_slot = [0] * count, [0] * count
        outside: collections.Counter[str] = collections.Counter()
        orders: dict[int, list[int]] = {}
        unserved = ownerless = 0
        for record in bound:
            creator = record.get("creator")
            if creator and creator.lower() in seat:
                made[seat[creator.lower()]] += 1
            elif creator:
                outside[creator.lower()] += 1
            else:
                unserved += 1
                if record.get("slot") is not None and record.get("empty") is False:
                    order = orders.setdefault(record["cc"], session_order(weights, MASTERCHAIN, record["cc"]))
                    by_slot[order[(record["slot"] // window) % count]] += 1
                else:
                    ownerless += 1
        ownerless += missing
        owned = [made[i] + by_slot[i] for i in range(count)]
        known = sum(owned)
        # Any ownerless block may be any validator's. A validator is under the limit only if it
        # would be even with every ownerless block added to it, and within it only if it would be
        # even with those blocks handed out to raise the median as far as they can.
        median = statistics.median(owned)
        median_high = highest_median(owned, ownerless)
        share = (100 - block_margin) / 100
        whole = starts and ends  # otherwise blocks of the window may be absent without a trace
        judged = whole and median >= min_blocks and median > 0

        def block_verdict(i: int) -> str | None:
            if not judged:
                return None
            if owned[i] + ownerless < share * median:
                return "under"
            return "ok" if owned[i] >= share * median_high else "inconclusive"

        # Every validator that led enough slots is part of the median, with the range its
        # unresolved slots leave open: one with nothing but unresolved slots counts as 0%..100%.
        ranges: dict[int, tuple[float, float]] = {}
        if slots:
            for i in range(count):
                total = slots["present"][i] + slots["passed"][i] + slots["unresolved"][i]
                if total >= min_windows * window:
                    ranges[i] = (100 * slots["passed"][i] / total,
                                 100 * (slots["passed"][i] + slots["unresolved"][i]) / total)
        # A validator is over the limit only when its lowest possible rate is above the limit
        # drawn from every validator's highest, and within it only when its highest is at or
        # below the limit drawn from every validator's lowest.
        limit_low = statistics.median(r[0] for r in ranges.values()) + margin if ranges else None
        limit_high = statistics.median(r[1] for r in ranges.values()) + margin if ranges else None
        uncovered = slots["blocks_without_slot_after_the_last_slot_of_a_session"] if slots else 0

        def slot_verdict(i: int) -> str | None:
            if i not in ranges or not whole:
                return None
            if uncovered or missing:  # slots nobody can place: they could change any validator's rate
                return "inconclusive"
            return "over" if ranges[i][0] > limit_high else "ok" if ranges[i][1] <= limit_low else "inconclusive"

        validators = []
        for i in sorted(range(count), key=lambda i: (owned[i], names[i])):
            entry = {
                "name": names[i], "key_id": rows[i]["key_id"].lower(), "blocks": owned[i],
                "blocks_by_created_by": made[i], "blocks_by_slot_leader": by_slot[i],
                "share_percent": round(100 * owned[i] / known, 2) if known else None,
                "percent_of_equal_share": round(100 * owned[i] * count / known, 1) if known else None,
                "percent_of_median": round(100 * owned[i] / median, 1) if median else None,
                "verdict": block_verdict(i),
            }
            if slots:
                told = slots["present"][i] + slots["passed"][i]
                entry.update({
                    "slots_present": slots["present"][i], "slots_passed_over": slots["passed"][i],
                    "slots_unresolved": slots["unresolved"][i],
                    "passed_over_percent": round(100 * slots["passed"][i] / told, 2) if told and i in ranges else None,
                    "passed_over_percent_range": [round(ranges[i][0], 2), round(ranges[i][1], 2)] if i in ranges else None,
                    "slot_verdict": slot_verdict(i),
                })
            validators.append(entry)
        chain.update({
            "blocks_with_creator": sum(made), "blocks_whose_creator_the_node_does_not_serve": unserved,
            "blocks_attributed_to_the_slot_leader": sum(by_slot), "blocks_without_owner": ownerless,
            "creators_outside_the_set": [{"key": key[:12], "blocks": n} for key, n in sorted(outside.items())],
            "equal_share_blocks": round(known / count, 1), "median_blocks": median,
            "median_blocks_at_most": median_high,
            "under_limit_blocks": round(share * median, 1) if judged else None,
            "validators": validators,
        })
        if slots:
            chain["slots"] = {
                "slots_per_leader_window": window, "blocks_with_slot": slots["blocks_with_slot"],
                "present": sum(slots["present"]), "passed_over": sum(slots["passed"]),
                "unresolved": sum(slots["unresolved"]),
                "blocks_before_which_the_window_starts": slots["blocks_before_which_the_window_starts"],
                "blocks_without_slot_after_the_last_slot_of_a_session": uncovered,
                "sessions_without_any_slot": slots["sessions_without_any_slot"],
                "creators_checked_against_slot_leader": slots["creators_checked_against_slot_leader"],
                "limit_percent_range": [round(limit_low, 2), round(limit_high, 2)] if ranges else None,
            }
    return {"version": VERSION, "report": "produced",
            "window_utc": [_utc(min(stamps)), _utc(max(stamps))] if stamps else [None, None],
            "validators": count, "margin_points": margin, "block_margin_percent": block_margin,
            "min_blocks": min_blocks, "min_leader_windows": min_windows, "chains": chains}


def print_produced(result: dict) -> None:
    print(f"blocks of {result['window_utc'][0]} .. {result['window_utc'][1]} UTC, {result['validators']} validators")
    for name, chain in result["chains"].items():
        print(f"{name}: blocks {chain['first_seqno']}..{chain['last_seqno']}: {chain['blocks']} of this set in "
              f"{chain['sessions']} sessions, {chain['blocks_of_another_set']} of another set left out, "
              f"{chain['blocks_missing_from_the_store']} not in the store")
        for edge, reaches in (("start", chain["store_reaches_the_start_of_the_window"]),
                              ("end", chain["store_reaches_the_end_of_the_window"])):
            if not reaches:
                print(f"  the store does not hold the block on the other side of the {edge} of the window, so it does "
                      f"not show that it holds the whole window: PART OF THE WINDOW ONLY, no verdict; collect the "
                      "window again, or give --from-seqno and --to-seqno")
        if chain["validators"] is None:
            print(f"  creators {chain['creators']}")
            continue
        print(f"  creator known for {chain['blocks_with_creator']} blocks, not served by the node for "
              f"{chain['blocks_whose_creator_the_node_does_not_serve']} ({chain['blocks_attributed_to_the_slot_leader']} "
              f"of them attributed to the leader of their slot); {chain['blocks_without_owner']} blocks without owner")
        print(f"  equal share {chain['equal_share_blocks']} blocks, median validator {chain['median_blocks']} (at most "
              f"{chain['median_blocks_at_most']}), under the limit below {chain['under_limit_blocks']}")
        slots = chain.get("slots")
        if slots:
            limit = slots["limit_percent_range"]
            print(f"  slots ({slots['slots_per_leader_window']} per leader window) of {slots['blocks_with_slot']} blocks: "
                  f"{slots['present']} present, {slots['passed_over']} passed over, {slots['unresolved']} unresolved; "
                  + (f"over the limit above {limit[1]}%, within it up to {limit[0]}%" if limit else
                     "no limit: no validator led enough windows")
                  + f"; created_by equals the slot leader in all {slots['creators_checked_against_slot_leader']} "
                  "blocks checked")
            if slots["sessions_without_any_slot"]:
                print(f"  {slots['sessions_without_any_slot']} sessions have no slot on record and are outside the "
                      "slot figures")
            if slots["blocks_without_slot_after_the_last_slot_of_a_session"]:
                print(f"  {slots['blocks_without_slot_after_the_last_slot_of_a_session']} blocks at the end of a session "
                      "have no slot on record: no slot verdict; run collect --slots again")
        for row in chain["validators"]:
            mark = {"under": "  UNDER LIMIT", "ok": "", "inconclusive": "  (inconclusive)",
                    None: "  (no verdict)"}[row["verdict"]]
            line = (f"  {row['name']:12s} blocks {row['blocks']:6d} ({row['blocks_by_created_by']}+"
                    f"{row['blocks_by_slot_leader']})  {row['share_percent']}% of blocks  "
                    f"{row['percent_of_equal_share']}% of equal share  {row['percent_of_median']}% of median{mark}")
            if slots:
                slot_mark = {"over": "  OVER LIMIT", "ok": "", "inconclusive": "  (inconclusive)",
                             None: "  (no slot verdict)"}[row["slot_verdict"]]
                line += (f" | slots present {row['slots_present']} passed over {row['slots_passed_over']} "
                         f"unresolved {row['slots_unresolved']}: {row['passed_over_percent']}% "
                         f"{row['passed_over_percent_range']}{slot_mark}")
            print(line)
        for other in chain["creators_outside_the_set"]:
            print(f"  creator {other['key']} is not in this set: {other['blocks']} blocks")


ABOUT = {
    "collect": "read block headers and masterchain block creators from a node into a store file (read-only)",
    "produced": "blocks created per validator, from the store; the report to judge a validator by",
    "members": "list the validators of a ConfigParam 34",
    "leader-skip": "INDICATIVE ONLY: leader skip rate from the certificates one validator logged; a logged "
                   "certificate is not the fate of a block, so judge with 'produced'",
    "certificates": "INDICATIVE ONLY: share of logged certificates carrying each validator's vote; an "
                    "arrival-time hint, never a verdict",
}


def utc_time(text: str) -> str:
    if text and not TIME.fullmatch(text):
        raise argparse.ArgumentTypeError('expected "YYYY-MM-DD HH:MM" or "YYYY-MM-DD HH:MM:SS" (UTC)')
    return text


def positive(text: str) -> int:
    value = int(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return value


def positive_rate(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = 0.0
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError("must be a positive number")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="report", required=True)

    def common(name: str, logs: bool) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=ABOUT[name], description=ABOUT[name])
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

    def chain_window(p: argparse.ArgumentParser) -> None:
        p.add_argument("--since", type=utc_time, default="", help='"YYYY-MM-DD HH:MM[:SS]" UTC, inclusive')
        p.add_argument("--until", type=utc_time, default="", help='"YYYY-MM-DD HH:MM[:SS]" UTC, exclusive')
        p.add_argument("--from-seqno", type=positive, help="first block, instead of or besides --since")
        p.add_argument("--to-seqno", type=positive, help="last block, instead of or besides --until")

    fetch = sub.add_parser("collect", help=ABOUT["collect"], description=ABOUT["collect"])
    fetch.add_argument("--rpc", action="append", required=True, metavar="URL",
                       help="JSON-RPC address of a synced node; repeat it to spread the reads over several nodes "
                            "and to fall back from one to the next")
    fetch.add_argument("--store", required=True, type=Path, help="file the block records are appended to")
    fetch.add_argument("--chain", choices=("masterchain", "basechain"), default="masterchain")
    fetch.add_argument("--slots", action="store_true",
                       help="masterchain: also read each block's signatures for its consensus slot (one more, "
                            "larger, reply per block)")
    fetch.add_argument("--workers", type=positive, default=4, help="reads in flight at once, over all nodes")
    fetch.add_argument("--rate", type=positive_rate, default=DEFAULT_RATE, metavar="CALLS",
                       help="most JSON-RPC calls a second to each node, over all workers (default %(default)g). "
                            "On a validator the node's elections service draws on the same budget: keep it low")
    fetch.add_argument("--json", action="store_true")
    chain_window(fetch)
    made = common("produced", logs=False)
    made.add_argument("--store", required=True, type=Path, help="file written by collect")
    made.add_argument("--margin", type=float, default=5.0,
                      help="points above the median validator's passed-over rate that are still within the "
                           "slot limit")
    made.add_argument("--block-margin", type=float, default=50.0,
                      help="percent: a validator is under the block limit when it created less than 100 minus "
                           "this percent of the median validator's blocks")
    made.add_argument("--min-blocks", type=positive, default=200,
                      help="no block verdict unless the median validator created this many blocks in the window")
    made.add_argument("--min-windows", type=positive, default=20,
                      help="no slot verdict for a validator that led fewer slots than this many leader windows hold")
    made.add_argument("--mc-slots-per-window", type=positive, default=MC_SLOTS_PER_WINDOW,
                      help="masterchain slots per leader window (checked against every block's creator)")
    chain_window(made)
    args = parser.parse_args(argv)

    try:
        if args.report == "collect":
            rpc = Rpc(args.rpc, rate=args.rate)
            workchain = MASTERCHAIN if args.chain == "masterchain" else BASECHAIN
            tip = rpc.call("getMasterchainInfo", {})["last"]["seqno"]
            if workchain == BASECHAIN:
                tip = max(s["seqno"] for s in rpc.call("getShards", _selector(MASTERCHAIN, tip))["shards"]
                          if s["workchain"] == BASECHAIN)
            # A time window is collected with the block before it and the block after it: only
            # those two show, offline, that the store holds the whole window.
            first = max(args.from_seqno or 1, seqno_at(rpc, workchain, _unix(args.since), tip) - 1 if args.since else 1, 1)
            last = min(args.to_seqno or tip, seqno_at(rpc, workchain, _unix(args.until), tip) if args.until else tip)
            if first > last:
                raise Unusable(f"no {args.chain} block in the window")

            def progress(done: int, failed: int, total: int) -> None:
                print(f"{args.chain} {first}..{last}: {done} of {total} fetched, {failed} failed", file=sys.stderr)

            result = collect(rpc, args.store, workchain, first, last, args.slots, args.workers, progress)
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print(f"{result['chain']} {first}..{last}: {result['fetched']} blocks fetched in "
                      f"{result['rpc_calls']} reads, {result['already_held']} already in the store, "
                      f"{result['failed']} failed")
                if result["rate_limited"]:
                    print(f"  the node refused {result['rate_limited']} reads for its rate limit; every worker "
                          "waited after each. Something else uses this node's budget: lower --rate")
                if result["asked_again_and_still_without_slot"]:
                    print(f"  {result['asked_again_and_still_without_slot']} blocks held without a slot were asked "
                          "for again: their signatures are still not served")
                for failure in result["failures"]:
                    print(f"  failed {failure}")
            return 1 if result["failed"] else 0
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
        if args.report in ("leader-skip", "produced") and not (math.isfinite(args.margin) and args.margin >= 0):
            raise Unusable("--margin must be a finite number, zero or more")
        if args.report == "produced":
            if not (math.isfinite(args.block_margin) and 0 <= args.block_margin < 100):
                raise Unusable("--block-margin must be a finite number from 0 to below 100")
            held = load_store(args.store)
            result = produced(rows, names, held, _unix(args.since) if args.since else None,
                              _unix(args.until) if args.until else None, args.from_seqno, args.to_seqno,
                              args.margin, args.block_margin, args.min_blocks, args.min_windows,
                              args.mc_slots_per_window)
            if not any(chain["blocks"] for chain in result["chains"].values()):
                print("no block of this validator set in the window", file=sys.stderr)
                return 1
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print_produced(result)
            return 0
        seen = read_logs(args.logs, len(rows), sum(row["weight"] for row in rows), args.since, args.until, vset)
        if not seen.slots:
            print("no certificate of this validator set in the window", file=sys.stderr)
            return 1
        if args.report == "leader-skip":
            sizes = {MASTERCHAIN: args.mc_slots_per_window, BASECHAIN: args.base_slots_per_window}
            result = leader_skip(rows, names, seen, sizes, args.margin, args.min_windows)
        else:
            result = certificates(rows, names, seen)
    except (Unusable, RpcFailed) as exc:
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
