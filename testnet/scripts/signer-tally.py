#!/usr/bin/env python3
"""Per-validator signer tally: which validators signed verified finality
certificates in each uptime sample, and the per-validator uptime summary.

  signer-tally.py schedule --from TIME --to TIME [--handover UNIXTIME ...]
  signer-tally.py collect  (--start UNIXTIME [--kind scheduled|handover] ...
                            | --from TIME --to TIME [--handover UNIXTIME ...])
                           --rpc URL --rpc URL [--rpc URL ...]
                           --genesis-config global.config.json --root DIR
                           [--blocks 600] [--interval 0.6] [--max-wait 3600] [--lock-dir DIR]
                           [--certificates-from URL]
  signer-tally.py tally    (--sample DIR ... | --root DIR) --ledger FILE
                           --genesis-config global.config.json [--global-id N]
  signer-tally.py summary  --ledger FILE [--from TIME --to TIME [--handover UNIXTIME ...]]
                           [--excuses FILE] [--roster FILE] [--threshold-percent 85]

  signer-tally.py publish --ledger FILE --roster FILE --ceremony DIR
                           --genesis-config FILE --from TIME --to TIME
                           [--standby-probes FILE] [--excuses FILE]
                           [--threshold-percent 85] --out FILE

TIME is a unix time or an ISO 8601 UTC time (2026-12-06T00:00:00Z).

schedule prints the samples of testnet/REWARD-ACCEPTANCE-20261205.md section
2.2: one `scheduled` sample at every 00/04/08/12/16/20 UTC in [--from, --to),
plus one `handover` sample at each given term start (`utime_since`). A sample's
id is its kind and start time, for example `scheduled-20261206T040000Z`.

collect is read-only and reads only the given JSON-RPC endpoints, through the
same request path, read-only method allow-list, per-node spacing (never less
than 0.6 s apart) and request journal as `check-handover.py collect`. For each
sample it waits until the wall clock passes the start time, finds the block at
the start time on every node (the nodes must agree on it once every head is 5
blocks past it), and reads --blocks consecutive masterchain blocks from there
on every node: the finality certificate and the header, plus the header of the
block before the window; then ConfigParam 34 at
every set source the headers and certificates name (with check-handover's
substitution when a node has garbage-collected a key block's state). A block
request that a node answers with an error or not at all is asked once more after
a short pause; both attempts are journaled and the collection keeps the last
answer. With
--certificates-from URL (one of the --rpc endpoints), only that node is asked
for the finality certificates; every other node is asked for the headers alone,
which are still compared across every node, and for the certificate of a block
only when the chosen node failed to give one after its retry. That keeps the
heavy certificate requests off a slow or distant node. A sample is judged
exactly as before: every block needs a verified certificate from some node.
Each
sample lands in ROOT/<sample id>/collection.json with its journal; a sample
already collected is skipped, and a partial directory is refused.

tally is offline. It reads a sample's collection.json, written by collect (a
`check-handover.py collect` collection is refused: its window is centred on the
boundary, not anchored at the term start), and judges it with check-handover's
own certificate verification (`verify_certificate`, `agreed_sets`, consensus ML-DSA
through the `dilithium-py` package, tested with 1.1.0). The sample is judged
only when every node reports the zero state of the global config, the same block
at the start time (looked up at exactly the sample start), and the same header
for every block in the range; chain time binds the window to the sample start
(the block before the window was generated at or before the start, the window's
first block at or after it, and the first block names that block as its predecessor,
so relabelling a capture to another time fails); the ConfigParam 34 each header selects
(prev_key_block_seqno) is byte-identical on every node, and every block in the
window has at least one verified certificate. Otherwise it is unjudgeable
(PENDING): nothing is written and the failures are printed. A team node that
fails to serve a certificate therefore never turns into a missed sample:
certificates carry a quorum subset, so sparse coverage would give false misses.

In a judged sample, each node's certificate for each block is verified against
the set that block's header selects, never against the set the node says it
used. A certificate counts only when every signature verifies, every signer is
a member of that set, the signed weight reaches ceil(2/3) of the total, it names
the agreed block and its set source names the same set bytes. The signatures
commit to the block (through the candidate) and to the session id; the
certificate's cc_seqno and validator_set_hash are unsigned fields of the RPC
answer, so comparing them with the header only checks the node's report for
consistency, and every certificate of one cc_seqno in the window must carry the
same session id. A rejected certificate contributes no signer.

Membership. In a scheduled sample a validator is listed when it is a member of
at least one set the window's headers select (in_set); signed_any is true when
its signature is in at least one verified certificate in the window. In a
handover sample only the incoming set counts: the set whose utime_since equals
the sample start, and only the blocks that set selects (the window also holds
the outgoing set's last blocks, up to the key block that installs the incoming
set). A window with no block of that set is unjudgeable. The sample counts for
a validator when in_set and signed_any both hold. A validator is identified by
its validator id (the pool's account id; the pool is -1:<id>), its consensus
key id and its ADNL address.

tally appends one canonical JSON line per judged sample to the ledger. The
ledger is append-only: a sample already recorded with the identical line is
left alone ("unchanged"); one recorded with any difference (another collection,
another result) is refused and nothing is written. So is a collection that is
already recorded under another sample id.

summary reads the ledger and, per validator, counts the samples: counted,
missed (not in any set, or in a set and absent from every verified
certificate), pending (an expected sample with no judged record) and excused.
Excuses come only from --excuses, a file the coordinator writes (exceptions
X1-X6 of the acceptance rules), never inferred. An X1 or X5 entry may carry
"effect": "missed" instead of the default "excused": during a network-wide stall
no block is made, so its samples have no judged record and would stay pending;
for a validator the stall exception does not excuse (offline when the stall
began), the coordinator records those samples as missed this way, with the
reason and evidence. Such an entry is refused for a sample the ledger has
judged. With --from/--to the expected
samples are the schedule. Without them the summary covers only the samples in
the ledger and is not a decision: every A2 status is NO_SCHEDULE. Validators
are those of every assessed sample plus the --roster entries (a seated pool
that was never elected is assessed and misses every sample). Assessed = counted
+ missed + pending; the uptime requirement holds when counted * 100 >=
threshold * assessed. A2 is PASS when it holds with no pending sample, FAIL
when it cannot hold even if every pending sample counts, and PENDING otherwise.

The tool never writes to the chain, holds no key, and connects only to the
--rpc endpoints it is given.
"""

from __future__ import annotations

import argparse
import datetime
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import testnet_lib as lib  # noqa: E402


def _load_check_handover():
    spec = importlib.util.spec_from_file_location("check_handover", HERE / "check-handover.py")
    if spec is None or spec.loader is None:
        raise ImportError("check-handover.py is not loadable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ch = _load_check_handover()
shared = ch.shared
Reject = ch.Reject

SCHEMA = "tos-signer-tally-collection/1"
RECORD_SCHEMA = "tos-signer-tally-sample/1"
SUMMARY_SCHEMA = "tos-signer-tally-summary/1"
EXCUSES_SCHEMA = "tos-signer-tally-excuses/1"
ROSTER_SCHEMA = "tos-signer-tally-roster/1"
WINDOW_BLOCKS = 600
MAX_WINDOW = 2000
GRID_SECONDS = 4 * 3600
BLOCK_RETRY_PAUSE = 5.0
MAX_SAMPLES = 10000
KINDS = ("scheduled", "handover")
EXCEPTIONS = ("X1", "X2", "X3", "X4", "X5", "X6")
# A network-wide stall (X1) and the restart that ends one (X5): their entries may
# record a validator's stalled samples as missed rather than excused.
STALL_EXCEPTIONS = ("X1", "X5")
EXCUSE_EFFECTS = ("excused", "missed")
DEFAULT_THRESHOLD = 85
HEX_ID = re.compile(r"^[0-9a-f]{64}$")


class TallyError(lib.TestnetError):
    """A refusal: bad input, a ledger mismatch, a collection that cannot be read."""


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def parse_time(text: str) -> int:
    """A unix time or an ISO 8601 time with an explicit UTC offset."""
    if re.fullmatch(r"[0-9]+", text):
        return int(text)
    try:
        moment = datetime.datetime.fromisoformat(
            text[:-1] + "+00:00" if text.endswith("Z") else text
        )
    except ValueError as exc:
        raise TallyError(f"not a unix time or an ISO 8601 time: {text!r}") from exc
    if moment.tzinfo is None:
        raise TallyError(f"{text!r} has no UTC offset; write it as ...Z")
    return int(moment.timestamp())


# ---------------------------------------------------------------- schedule


def sample_id(kind: str, start: int) -> str:
    if kind not in KINDS:
        raise TallyError(f"unknown sample kind {kind!r}")
    if not is_int(start) or start <= 0:
        raise TallyError(f"sample start {start!r} is not a positive unix time")
    stamp = datetime.datetime.fromtimestamp(start, datetime.timezone.utc)
    return f"{kind}-{stamp.strftime('%Y%m%dT%H%M%SZ')}"


def make_sample(kind: str, start: int) -> dict[str, Any]:
    return {"id": sample_id(kind, start), "kind": kind, "start": start, "start_utc": ch.utc(start)}


def schedule(start: int, end: int, handovers: list[int]) -> list[dict[str, Any]]:
    """The scheduled samples on the 4-hour UTC grid in [start, end), plus one
    handover sample at each given term start inside the range."""
    if not is_int(start) or not is_int(end) or start <= 0 or end <= start:
        raise TallyError("the schedule needs 0 < --from < --to")
    first = -(-start // GRID_SECONDS) * GRID_SECONDS
    if (end - first) // GRID_SECONDS + len(handovers) > MAX_SAMPLES:
        raise TallyError(f"the schedule exceeds {MAX_SAMPLES} samples")
    samples = [make_sample("scheduled", t) for t in range(first, end, GRID_SECONDS)]
    if len(set(handovers)) != len(handovers):
        raise TallyError("a --handover time is given twice")
    for t in handovers:
        if not is_int(t) or not start <= t < end:
            raise TallyError(f"handover time {t!r} is outside [--from, --to)")
        samples.append(make_sample("handover", t))
    return sorted(samples, key=lambda x: (x["start"], x["kind"]))


# ---------------------------------------------------------------- collection


def collect_sample(
    args: argparse.Namespace,
    sample: dict[str, Any],
    out: Path,
    transport=ch.post,
    clock=time.monotonic,
    sleep=time.sleep,
    now=time.time,
    pacer_factory=None,
) -> dict[str, Any]:
    """Read one sample window from every node into out/collection.json."""
    if out.exists() and any(out.iterdir()):
        raise TallyError(f"{out} is not empty: a partial or foreign sample directory")
    if not 1 <= args.blocks <= MAX_WINDOW:
        raise TallyError(f"--blocks must be between 1 and {MAX_WINDOW}")
    if len(args.rpc) < 2 or len(set(args.rpc)) != len(args.rpc):
        raise TallyError("give at least two distinct --rpc URLs, one per team node")
    primary = getattr(args, "certificates_from", None)
    if primary is not None and primary not in args.rpc:
        raise TallyError("--certificates-from must be one of the --rpc URLs")
    zero = ch.zero_state(json.loads(Path(args.genesis_config).read_text()))
    start = sample["start"]
    out.mkdir(parents=True, exist_ok=True)
    journal = ch.Journal(out / "journal.jsonl")
    lock_dir = Path(args.lock_dir) if args.lock_dir else None

    def make_pacer(index: int):
        if pacer_factory is not None:
            return pacer_factory(index)
        lock = (
            lock_dir / f"rpc-{hashlib.sha256(args.rpc[index].encode()).hexdigest()[:16]}.lock"
            if lock_dir
            else None
        )
        return ch.Pacer(args.interval, clock=clock, sleep=sleep, lock=lock)

    nodes = [
        ch.Node(f"node-{i + 1}", url, make_pacer(i), journal, transport=transport, now=now)
        for i, url in enumerate(args.rpc)
    ]
    names = [n.name for n in nodes]
    deadline = clock() + max(0.0, start + 1 - now()) + args.max_wait
    while now() < start + 1:
        if clock() > deadline:
            raise TallyError("the sample start time was not reached within --max-wait")
        sleep(min(20.0, start + 1 - now()))
    started = ch.utc(now())

    lookups, lo = ch.boundary_block(nodes, start, zero, clock, sleep, deadline)
    if lo < 2:
        raise TallyError("the window starts at the first block: no block before it to bind to")
    hi = lo + args.blocks - 1
    previous = {n.name: n.call("getBlockHeader", **ch.mc_params(lo - 1)) for n in nodes}
    while True:
        heads = {n.name: n.call("getMasterchainInfo") for n in nodes}
        if ch.lowest_head(heads, zero) >= hi + ch.HEAD_MARGIN:
            break
        if clock() > deadline:
            raise TallyError(
                f"the nodes' heads did not reach {hi + ch.HEAD_MARGIN} within --max-wait"
            )
        sleep(5.0)

    blocks: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    def fetch(node, method: str, **params: Any) -> dict[str, Any]:
        """One block request, asked once more after a pause when the node answers
        with an error or not at all. A single transient error (a node-side timeout,
        a dropped connection) would otherwise leave the whole sample unjudgeable.
        Both attempts are in the journal; the collection keeps the last answer,
        which tally verifies like any other."""
        entry = node.call(method, **params)
        if ch.outcome(entry) != "result":
            sleep(BLOCK_RETRY_PAUSE)
            entry = node.call(method, **params)
        return entry

    def gives_certificates(node) -> bool:
        return primary is None or node.url == primary

    def per_node(node) -> None:
        mine: dict[str, Any] = {}
        blocks[node.name] = mine
        try:
            for s in range(lo, hi + 1):
                entry: dict[str, Any] = {}
                if gives_certificates(node):
                    entry["signatures"] = fetch(node, "getMasterchainBlockSignatures", seqno=s)
                entry["header"] = fetch(node, "getBlockHeader", **ch.mc_params(s))
                mine[str(s)] = entry
        except Exception as exc:  # recorded and refused below; the thread must not die silently
            errors.append(f"{node.name}: {type(exc).__name__}: {exc}")

    ch.run_parallel(nodes, per_node)
    if errors:
        raise TallyError("block collection failed: " + "; ".join(errors))
    if primary is not None:
        chosen = next(n for n in nodes if n.url == primary)
        lacking = [
            s
            for s in range(lo, hi + 1)
            if ch.outcome(blocks[chosen.name][str(s)]["signatures"]) != "result"
        ]

        def per_node_fallback(node) -> None:
            try:
                for s in lacking:
                    blocks[node.name][str(s)]["signatures"] = fetch(
                        node, "getMasterchainBlockSignatures", seqno=s
                    )
            except Exception as exc:  # recorded and refused below
                errors.append(f"{node.name}: {type(exc).__name__}: {exc}")

        if lacking:
            ch.run_parallel([n for n in nodes if n is not chosen], per_node_fallback)
        if errors:
            raise TallyError("certificate fallback failed: " + "; ".join(errors))

    sources: set[int] = set()
    for name in names:
        for entry in blocks[name].values():
            header, cert = ch.maybe(entry["header"]), ch.maybe(entry.get("signatures"))
            if isinstance(header, dict) and is_int(header.get("prev_key_block_seqno")):
                sources.add(header["prev_key_block_seqno"])
            source = ch.cert_source(cert)
            if source is not None:
                sources.add(source)
    config34: dict[str, dict[str, Any]] = {}

    def per_node_config(node) -> None:
        try:
            config34[node.name] = {
                str(k): node.call("getConfigParam", param=34, seqno=k) for k in sorted(sources)
            }
        except Exception as exc:  # recorded and refused below
            errors.append(f"{node.name}: {type(exc).__name__}: {exc}")

    ch.run_parallel(nodes, per_node_config)
    if errors:
        raise TallyError("configuration collection failed: " + "; ".join(errors))
    collection = {
        "schema": SCHEMA,
        "sample": sample,
        "window_blocks": args.blocks,
        "range": [lo, hi],
        "nodes": names,
        "rpc": {n.name: n.url for n in nodes},
        "certificates_from": next((n.name for n in nodes if n.url == primary), None),
        "started_utc": started,
        "start_lookups": lookups,
        "previous_headers": previous,
        "heads": heads,
        "blocks": blocks,
        "config34": config34,
        "substitutions": [],
    }
    ch.supplement(collection, {n.name: n for n in nodes})
    collection["finished_utc"] = ch.utc(now())
    collection["requests"] = {n.name: n.requests for n in nodes}
    partial = out / "collection.json.partial"
    partial.write_text(json.dumps(collection) + "\n")
    os.replace(partial, out / "collection.json")
    return {"sample": sample["id"], "range": [lo, hi], "requests": collection["requests"]}


def collect(args: argparse.Namespace, **kwargs: Any) -> list[dict[str, Any]]:
    if args.start:
        samples = [make_sample(args.kind, t) for t in args.start]
    else:
        samples = schedule(args.from_, args.to, args.handover or [])
    root = Path(args.root)
    done = []
    for sample in samples:
        out = root / sample["id"]
        if (out / "collection.json").exists():
            done.append({"sample": sample["id"], "skipped": "already collected"})
            continue
        done.append(collect_sample(args, sample, out, **kwargs))
    return done


# ---------------------------------------------------------------- judging


def window_of(collection: dict[str, Any]) -> tuple[dict[str, Any], int, int]:
    """The sample and the block range of a collection; refuses any other schema."""
    schema = collection.get("schema")
    if schema == ch.SCHEMA:
        raise TallyError(
            "a check-handover collection is centred on the boundary, not anchored at the "
            "term start: collect the handover sample with `collect --kind handover`"
        )
    if schema != SCHEMA:
        raise TallyError(f"not a {SCHEMA} collection")
    lo, hi = (collection.get("range") or [None, None])[:2]
    if not is_int(lo) or not is_int(hi) or lo < 1 or hi < lo or hi - lo + 1 > MAX_WINDOW:
        raise TallyError("the collection has no valid block range")
    sample = collection.get("sample")
    if not isinstance(sample, dict):
        raise TallyError("the collection names no sample")
    expected = make_sample(sample.get("kind"), sample.get("start"))
    if sample != expected:
        raise TallyError(f"the collection's sample {sample!r} is not well formed")
    if collection.get("window_blocks") != hi - lo + 1:
        raise TallyError("the collection's range does not match its window size")
    return sample, lo, hi


def set_identities(boc: str) -> dict[str, Any]:
    """The set's hash (as the Elector records it) and each member's identity."""
    try:
        value = shared.decode_set(lib.parse_boc(ch.b64(boc)))
    except lib.TestnetError as exc:
        raise Reject(f"validator set does not decode: {exc}") from exc
    return {
        "hash": value["hash"],
        "members": {
            row["index"]: {"id": row["id"], "key_id": row["key_id"], "adnl": row["adnl"]}
            for row in value["validators"]
        },
    }


def judge(
    collection: dict[str, Any],
    genesis_config: dict[str, Any],
    verify_fn: ch.VerifyFn,
    global_id: int,
) -> tuple[dict[str, Any] | None, list[str]]:
    """(the ledger record, []) for a judged sample, or (None, failures)."""
    sample, lo, hi = window_of(collection)
    lookups = collection.get("start_lookups") or {}
    names = collection.get("nodes")
    if not isinstance(names, list) or len(names) < 2 or len(set(names)) != len(names):
        raise TallyError("the collection has fewer than two distinct nodes")
    urls = [(collection.get("rpc") or {}).get(n) for n in names]
    if any(not isinstance(u, str) or not u for u in urls) or len(set(urls)) != len(urls):
        raise TallyError("the collection's nodes do not have distinct RPC URLs")
    zero = ch.zero_state(genesis_config)
    seqnos = list(range(lo, hi + 1))
    failures: list[str] = []
    blocks = collection.get("blocks") or {}

    def node_result(entry: Any, what: str) -> Any:
        try:
            return ch.result_of(entry, what)
        except Reject as exc:
            failures.append(str(exc))
            return None

    # Network identity and the block at the start time.
    for n in names:
        info = node_result((collection.get("heads") or {}).get(n), f"{n} getMasterchainInfo")
        try:
            if info is not None and ch.full_id(info.get("init") or {}) != zero:
                failures.append(f"{n}: zero state differs from the global config")
        except Reject as exc:
            failures.append(f"{n}: getMasterchainInfo: {exc}")
    starts = set()
    for n in names:
        entry = lookups.get(n)
        found = node_result(entry, f"{n} start lookupBlock")
        if found is None:
            continue
        if (entry.get("params") or {}).get("unixtime") != sample["start"]:
            failures.append(f"{n}: the start lookup was not made at the sample start time")
        try:
            starts.add(ch.full_id(found))
        except Reject as exc:
            failures.append(f"{n}: start lookupBlock: {exc}")
    if len(starts) != 1:
        failures.append("nodes disagree on the block at the sample start time")
    elif int(next(iter(starts))[2]) != lo:
        failures.append("the range is not anchored at the block at the sample start time")

    # Headers, compared across every node.
    headers: dict[int, dict[str, Any]] = {}
    for s in seqnos:
        ids, fields = set(), set()
        for n in names:
            entry = (blocks.get(n) or {}).get(str(s))
            if not isinstance(entry, dict):
                failures.append(f"{n}/{s}: block not collected")
                continue
            header = node_result(entry.get("header"), f"{n}/{s} getBlockHeader")
            if not isinstance(header, dict):
                continue
            try:
                ids.add(ch.full_id(header.get("id")))
            except Reject as exc:
                failures.append(f"{n}/{s}: {exc}")
                continue
            fields.add(tuple(header.get(k) for k in ch.HEADER_FIELDS))
            headers.setdefault(s, header)
            if header.get("global_id") != global_id:
                failures.append(
                    f"{n}/{s}: header global id {header.get('global_id')!r}, expected {global_id}"
                )
        if len(ids) != 1 or next(iter(ids))[2] != str(s) or len(fields) != 1:
            failures.append(f"block {s}: headers differ across nodes or name another block")

    # Chain time binds the window to its start: the block before the window was
    # generated at or before the start and the window's first block at or after it
    # (gen_utime has whole seconds and several blocks share one; lookupBlock by
    # time answers one of the blocks of that second), and the first block's
    # header names that block as its predecessor.
    before_ids, before_times = set(), set()
    for n in names:
        header = node_result(
            (collection.get("previous_headers") or {}).get(n), f"{n}/{lo - 1} getBlockHeader"
        )
        if not isinstance(header, dict):
            continue
        try:
            before_ids.add(ch.full_id(header.get("id")))
        except Reject as exc:
            failures.append(f"{n}/{lo - 1}: {exc}")
            continue
        before_times.add(header.get("gen_utime"))
    if len(before_ids) != 1 or next(iter(before_ids))[2] != str(lo - 1) or len(before_times) != 1:
        failures.append("nodes disagree on the block before the window, or it was not collected")
    elif lo in headers:
        before, first = next(iter(before_times)), headers[lo].get("gen_utime")
        if not (is_int(before) and is_int(first) and before <= sample["start"] <= first):
            failures.append(
                f"the window does not start at the sample start {sample['start']} in chain "
                f"time (block {lo - 1} at {before}, block {lo} at {first})"
            )
        links = headers[lo].get("prev_blocks")
        try:
            linked = (
                isinstance(links, list)
                and len(links) == 1
                and ch.full_id(links[0]) == next(iter(before_ids))
            )
        except Reject:
            linked = False
        if not linked:
            failures.append(f"block {lo} does not name block {lo - 1} as its predecessor")

    # The sets the headers select, byte-identical on every node.
    wanted = {
        str(h.get("prev_key_block_seqno"))
        for h in headers.values()
        if is_int(h.get("prev_key_block_seqno"))
    }
    view = dict(collection)
    view["config34"] = {
        n: {
            k: v
            for k, v in ((collection.get("config34") or {}).get(n) or {}).items()
            if k in wanted
        }
        for n in names
    }
    view["substitutions"] = [
        x for x in collection.get("substitutions") or [] if str(x.get("source")) in wanted
    ]
    sets, _, substitutions = ch.agreed_sets(view, names, failures)
    # Sources only certificates name: used to compare a certificate's own set source.
    all_sets, _, _ = ch.agreed_sets(collection, names, [])
    selected: dict[int, int] = {}
    for s, header in headers.items():
        k = header.get("prev_key_block_seqno")
        if k not in sets:
            failures.append(f"block {s}: no agreed ConfigParam 34 for its set source {k}")
            continue
        selected[s] = k
    identities: dict[int, dict[str, Any]] = {}
    for k in sorted(set(selected.values())):
        try:
            identities[k] = set_identities(sets[k]["boc"])
        except Reject as exc:
            failures.append(f"ConfigParam 34 at source {k}: {exc}")
    if failures:
        return None, failures

    # Every certificate against its header-selected set.
    signed: dict[str, set[int]] = {}
    sessions: dict[Any, set[Any]] = {}
    verified, missing, rejected = 0, 0, []
    verified_blocks: set[int] = set()
    for s in seqnos:
        k, header = selected[s], headers[s]
        agreed = ch.full_id(header["id"])
        for n in names:
            cert = ch.maybe(blocks[n][str(s)].get("signatures"))
            if cert is None:
                missing += 1
                continue
            try:
                facts = ch.verify_certificate(cert, sets[k], s, verify_fn)
                if ch.full_id(cert.get("id")) != agreed:
                    raise Reject("certificate names another block than the agreed header")
                source = ch.cert_source(cert)
                if source not in all_sets or all_sets[source]["boc"] != sets[k]["boc"]:
                    raise Reject(
                        f"certificate set source {source} differs from the header-selected set {k}"
                    )
                # Unsigned RPC fields: a consistency check of the node's report only.
                if (cert.get("cc_seqno"), cert.get("validator_set_hash")) != (
                    header.get("catchain_seqno"),
                    header.get("validator_list_hash_short"),
                ):
                    raise Reject("certificate cc_seqno/validator_set_hash differ from the header")
            except Reject as exc:
                rejected.append([n, s, str(exc)])
                continue
            verified += 1
            verified_blocks.add(s)
            sessions.setdefault(cert.get("cc_seqno"), set()).add(cert.get("session_id"))
            for index in facts["signers"]:
                signed.setdefault(identities[k]["members"][index]["id"], set()).add(s)
    unverified = [s for s in seqnos if s not in verified_blocks]
    if unverified:
        spans = ", ".join(f"{a}-{b}" if a != b else str(a) for a, b in ch.ranges(unverified))
        return None, [
            f"{len(unverified)} of {len(seqnos)} blocks have no verified certificate from any "
            f"node ({spans}): the sample cannot be judged"
        ]
    split = sorted(str(cc) for cc, ids in sessions.items() if len(ids) != 1)
    if split:
        return None, [f"catchain seqno {cc} has more than one session id" for cc in split]

    runs: list[dict[str, Any]] = []
    for s in seqnos:
        k = selected[s]
        if runs and runs[-1]["source"] == k and runs[-1]["last"] == s - 1:
            runs[-1]["last"] = s
        else:
            runs.append({"source": k, "first": s, "last": s})
    for run in runs:
        k = run["source"]
        run.update(
            {
                "set_hash": identities[k]["hash"],
                "boc_sha256": hashlib.sha256(ch.b64(sets[k]["boc"])).hexdigest(),
                "utime_since": sets[k]["utime_since"],
                "utime_until": sets[k]["utime_until"],
                "members": len(identities[k]["members"]),
                "total_weight": str(sets[k]["total_weight"]),
                # A handover sample assesses only the incoming set: the one whose
                # term starts at the sample start.
                "assessed": sample["kind"] != "handover"
                or sets[k]["utime_since"] == sample["start"],
            }
        )
    assessed_runs = [run for run in runs if run["assessed"]]
    if not assessed_runs:
        return None, [
            "no block in the window is selected by a set whose utime_since is the sample "
            "start: the incoming set did not take over in this window"
        ]
    assessed_blocks = {s for run in assessed_runs for s in range(run["first"], run["last"] + 1)}
    validators: dict[str, dict[str, Any]] = {}
    for run in assessed_runs:
        k = run["source"]
        for member in identities[k]["members"].values():
            row = validators.setdefault(
                member["id"],
                {"pool": f"-1:{member['id']}", "key_ids": [], "adnl": [], "in_set_blocks": 0},
            )
            row["in_set_blocks"] += run["last"] - run["first"] + 1
            for field, value in (("key_ids", member["key_id"]), ("adnl", member["adnl"])):
                if value not in row[field]:
                    row[field] = sorted(row[field] + [value])
    for vid, row in validators.items():
        row["in_set"] = row["in_set_blocks"] > 0
        row["signed_blocks"] = len(signed.get(vid, set()) & assessed_blocks)
        row["signed_any"] = row["signed_blocks"] > 0
        row["counted"] = row["in_set"] and row["signed_any"]
    hashes = {run["set_hash"] for run in assessed_runs}
    record = {
        "schema": RECORD_SCHEMA,
        "sample": sample,
        "collection_schema": collection["schema"],
        "collection_sha256": hashlib.sha256(canonical(collection)).hexdigest(),
        "global_id": global_id,
        "zero_state": list(zero),
        "nodes": len(names),
        "range": [lo, hi],
        "blocks": len(seqnos),
        "first_block": headers[lo].get("id"),
        "last_block": headers[hi].get("id"),
        "first_gen_utime": headers[lo].get("gen_utime"),
        "last_gen_utime": headers[hi].get("gen_utime"),
        "elected_sets": runs,
        "elected_set_hash": next(iter(hashes)) if len(hashes) == 1 else None,
        "certificates": {
            "expected": len(seqnos) * len(names),
            "verified": verified,
            "missing": missing,
            "rejected": rejected,
        },
        "assessed_blocks": len(assessed_blocks),
        "substitutions": [{"source": k, "read_at": v} for k, v in sorted(substitutions.items())],
        "validators": dict(sorted(validators.items())),
    }
    return record, []


# ---------------------------------------------------------------- the ledger


def parse_ledger(text: str, where: str) -> list[dict[str, Any]]:
    if text and not text.endswith("\n"):
        raise TallyError(f"{where}: the last line is incomplete; the ledger is not trusted")
    records: list[dict[str, Any]] = []
    ids: set[str] = set()
    for number, line in enumerate(text.splitlines(), 1):
        try:
            record = json.loads(line)
        except ValueError as exc:
            raise TallyError(f"{where}:{number}: not JSON") from exc
        if not isinstance(record, dict) or record.get("schema") != RECORD_SCHEMA:
            raise TallyError(f"{where}:{number}: not a {RECORD_SCHEMA} record")
        sid = (record.get("sample") or {}).get("id")
        if not isinstance(sid, str) or sid in ids:
            raise TallyError(f"{where}:{number}: missing or repeated sample id {sid!r}")
        ids.add(sid)
        records.append(record)
    return records


def read_ledger(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return parse_ledger(path.read_text(), str(path))


def append_record(path: Path, record: dict[str, Any]) -> str:
    """Append the record once. Returns "appended" or "unchanged"; refuses any
    difference from what the ledger already holds for the sample or collection."""
    line = canonical(record).decode()
    sid = record["sample"]["id"]
    with path.open("a+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        handle.seek(0)
        for old in parse_ledger(handle.read(), str(path)):
            if old["sample"]["id"] == sid:
                if canonical(old).decode() == line:
                    return "unchanged"
                raise TallyError(
                    f"sample {sid} is already recorded with a different result (recorded "
                    f"collection sha256 {old.get('collection_sha256')}, this one "
                    f"{record['collection_sha256']}); the ledger is append-only: refused"
                )
            if old.get("collection_sha256") == record["collection_sha256"]:
                raise TallyError(
                    f"this collection is already recorded as sample {old['sample']['id']}, "
                    f"not {sid}: refused"
                )
        handle.seek(0, os.SEEK_END)
        handle.write(line + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return "appended"


def tally(
    sample_dirs: list[Path],
    ledger: Path,
    genesis_config: dict[str, Any],
    verify_fn: ch.VerifyFn,
    global_id: int,
) -> list[dict[str, Any]]:
    results = []
    for directory in sample_dirs:
        collection = json.loads((directory / "collection.json").read_text())
        record, failures = judge(collection, genesis_config, verify_fn, global_id)
        if record is None:
            results.append(
                {"dir": str(directory), "result": "unjudgeable", "failures": failures[:50]}
            )
            continue
        outcome = append_record(ledger, record)
        counted = sorted(v for v, row in record["validators"].items() if row["counted"])
        results.append(
            {
                "dir": str(directory),
                "sample": record["sample"]["id"],
                "result": outcome,
                "range": record["range"],
                "elected_set_hash": record["elected_set_hash"],
                "counted": counted,
                "not_counted": sorted(set(record["validators"]) - set(counted)),
                "certificates": {
                    k: (len(v) if k == "rejected" else v) for k, v in record["certificates"].items()
                },
            }
        )
    return results


# ---------------------------------------------------------------- summary


def load_json(path: Path, schema: str) -> dict[str, Any]:
    try:
        value = json.loads(Path(path).read_text())
    except ValueError as exc:
        raise TallyError(f"{path}: not JSON") from exc
    if not isinstance(value, dict) or value.get("schema") != schema:
        raise TallyError(f"{path}: not a {schema} file")
    return value


def validator_ref(text: Any) -> str | None:
    """The validator id a pool address or id names, or None."""
    if not isinstance(text, str):
        return None
    if text.startswith("-1:"):
        text = text[3:]
    text = text.lower()
    return text if HEX_ID.match(text) else None


def parse_roster(roster: dict[str, Any] | None) -> dict[str, str]:
    """name -> validator id, from {"validators": [{"name": ..., "pool": "-1:<id>"}]}."""
    if roster is None:
        return {}
    rows = roster.get("validators")
    if not isinstance(rows, list) or not rows:
        raise TallyError("the roster lists no validators")
    names: dict[str, str] = {}
    for row in rows:
        name = row.get("name") if isinstance(row, dict) else None
        vid = validator_ref(row.get("pool")) if isinstance(row, dict) else None
        if not isinstance(name, str) or not name.strip() or vid is None:
            raise TallyError(f"roster entry {row!r} needs a name and a -1:<64 hex> pool")
        if name in names or vid in names.values():
            raise TallyError(f"roster entry {name!r} repeats a name or a pool")
        names[name] = vid
    return names


def parse_excuses(
    excuses: dict[str, Any] | None,
    samples: set[str],
    resolve,
    everyone: set[str],
) -> dict[tuple[str, str], dict[str, str]]:
    """(sample id, validator id) -> {exception, reason, evidence}, from the
    coordinator's file. Every entry must name a known sample and known validators."""
    if excuses is None:
        return {}
    rows = excuses.get("excuses")
    if not isinstance(rows, list):
        raise TallyError("the excuses file has no excuses list")
    out: dict[tuple[str, str], dict[str, str]] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise TallyError(f"excuse {row!r} is not an object")
        sid, exception = row.get("sample"), row.get("exception")
        reason, evidence = row.get("reason"), row.get("evidence")
        if sid not in samples:
            raise TallyError(f"excuse names an unknown sample {sid!r}")
        if exception not in EXCEPTIONS:
            raise TallyError(f"excuse for {sid}: exception {exception!r} is not one of X1-X6")
        for field, value in (("reason", reason), ("evidence", evidence)):
            if not isinstance(value, str) or not value.strip():
                raise TallyError(f"excuse for {sid}: {field} is required")
        effect = row.get("effect", "excused")
        if effect not in EXCUSE_EFFECTS:
            raise TallyError(f'excuse for {sid}: effect must be "excused" or "missed"')
        if effect == "missed" and exception not in STALL_EXCEPTIONS:
            raise TallyError(
                f"excuse for {sid}: only a stall exception (X1, X5) records samples as missed"
            )
        who = row.get("validators")
        if who == "all" and effect == "missed":
            # Recording everyone as missed is never a stall ruling: X1 excuses
            # those online at the onset, so each missed validator is named.
            raise TallyError(
                f'excuse for {sid}: "effect": "missed" must name its validators, not "all"'
            )
        if who == "all":
            ids = sorted(everyone)
        elif isinstance(who, list) and who:
            ids = [resolve(x) for x in who]
        else:
            raise TallyError(f'excuse for {sid}: validators must be "all" or a non-empty list')
        for vid in ids:
            if (sid, vid) in out:
                raise TallyError(f"excuse for {sid}: validator {vid[:16]} is excused twice")
            out[(sid, vid)] = {
                "exception": exception,
                "reason": reason,
                "evidence": evidence,
                "effect": effect,
            }
    return out


def summarize(
    records: list[dict[str, Any]],
    expected: list[dict[str, Any]] | None = None,
    roster: dict[str, Any] | None = None,
    excuses: dict[str, Any] | None = None,
    threshold_percent: int = DEFAULT_THRESHOLD,
) -> dict[str, Any]:
    if not is_int(threshold_percent) or not 1 <= threshold_percent <= 100:
        raise TallyError("--threshold-percent must be an integer from 1 to 100")
    by_id = {r["sample"]["id"]: r for r in records}
    if expected is None:
        samples = [r["sample"] for r in records]
        outside: list[str] = []
    else:
        samples = expected
        wanted = {s["id"] for s in expected}
        outside = sorted(sid for sid in by_id if sid not in wanted)
    samples = sorted(samples, key=lambda x: (x["start"], x["kind"]))
    sample_ids = {s["id"] for s in samples}
    names = parse_roster(roster)
    name_of = {vid: name for name, vid in names.items()}
    everyone = set(names.values())
    for sid in sample_ids:
        if sid in by_id:
            everyone.update(by_id[sid]["validators"])

    def resolve(ref: Any) -> str:
        vid = names.get(ref) if isinstance(ref, str) and ref in names else validator_ref(ref)
        if vid is None or vid not in everyone:
            raise TallyError(f"excuse names an unknown validator {ref!r}")
        return vid

    excused = parse_excuses(excuses, sample_ids, resolve, everyone)
    out: dict[str, Any] = {}
    for vid in sorted(everyone):
        rows = {"counted": [], "missed": [], "pending": [], "excused": []}
        for sample in samples:
            sid = sample["id"]
            entry = excused.get((sid, vid))
            if entry is not None and entry["effect"] == "missed":
                if sid in by_id:
                    raise TallyError(
                        f"excuse for {sid}: the ledger judged this sample; a stall "
                        "entry records only samples without a judged record as missed"
                    )
                rows["missed"].append(
                    {
                        "sample": sid,
                        "why": f"{entry['exception']}: {entry['reason']}",
                        "evidence": entry["evidence"],
                    }
                )
                continue
            if entry is not None:
                rows["excused"].append({"sample": sid, **entry})
                continue
            record = by_id.get(sid)
            if record is None:
                rows["pending"].append(sid)
                continue
            row = record["validators"].get(vid)
            if row is None or not row["in_set"]:
                rows["missed"].append({"sample": sid, "why": "not in the elected set"})
            elif not row["signed_any"]:
                rows["missed"].append({"sample": sid, "why": "in the set, no verified signature"})
            else:
                rows["counted"].append(sid)
        counted, missed, pending = len(rows["counted"]), len(rows["missed"]), len(rows["pending"])
        assessed = counted + missed + pending
        required = -(-threshold_percent * assessed // 100)
        if expected is None:
            status = "NO_SCHEDULE"
        elif assessed == 0:
            status = "PENDING"
        elif pending == 0:
            status = "PASS" if counted >= required else "FAIL"
        else:
            status = "FAIL" if counted + pending < required else "PENDING"
        out[vid] = {
            "name": name_of.get(vid),
            "pool": f"-1:{vid}",
            "assessed": assessed,
            "counted": counted,
            "missed": missed,
            "pending": pending,
            "excused": len(rows["excused"]),
            "percent": round(counted * 100 / assessed, 2) if assessed else None,
            "required": required,
            "uptime_a2": status,
            "detail": rows,
        }
    return {
        "schema": SUMMARY_SCHEMA,
        "decision": expected is not None,
        "threshold_percent": threshold_percent,
        "samples": len(samples),
        "judged": sum(1 for s in samples if s["id"] in by_id),
        "pending_samples": [s["id"] for s in samples if s["id"] not in by_id],
        "ledger_samples_outside_schedule": outside,
        "validators": out,
    }


# ---------------------------------------------------------------- command line


def add_schedule_args(p: argparse.ArgumentParser, required: bool) -> None:
    p.add_argument("--from", dest="from_", type=parse_time, required=required, metavar="TIME")
    p.add_argument("--to", type=parse_time, required=required, metavar="TIME")
    p.add_argument("--handover", type=int, action="append", metavar="UNIXTIME")


def default_global_id(args: argparse.Namespace) -> int:
    """The global id every header must carry. The tool never signs, so an explicit
    --global-id may also name the local development network (a read-only check)."""
    if args.global_id is not None:
        if not -(2**31) <= args.global_id < 2**31 or args.global_id == 0:
            raise TallyError(f"--global-id {args.global_id} is not a set signed 32-bit integer")
        return args.global_id
    return lib.confirmed_global_id(lib.load_profile())


def main(argv: list[str] | None = None, verify_fn: ch.VerifyFn | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("schedule", help="list the samples of a time range")
    add_schedule_args(s, True)
    c = sub.add_parser("collect", help="read-only capture of sample windows")
    c.add_argument("--start", type=int, action="append", metavar="UNIXTIME")
    c.add_argument("--kind", choices=KINDS, default="scheduled")
    add_schedule_args(c, False)
    c.add_argument("--rpc", action="append", required=True, metavar="URL")
    c.add_argument("--genesis-config", type=Path, required=True)
    c.add_argument("--root", type=Path, required=True)
    c.add_argument("--blocks", type=int, default=WINDOW_BLOCKS, help="window size (default 600)")
    c.add_argument("--interval", type=float, default=ch.MIN_INTERVAL)
    c.add_argument(
        "--max-wait",
        type=float,
        default=3600,
        help="seconds to wait for all nodes to pass the sample window (default: %(default)s)",
    )
    c.add_argument("--lock-dir", type=Path, help="share the per-node spacing with other processes")
    c.add_argument(
        "--certificates-from",
        metavar="URL",
        help="ask only this --rpc node for certificates; the others give headers "
        "(and a certificate only where this node failed)",
    )
    t = sub.add_parser("tally", help="judge collected samples into the ledger (offline)")
    where = t.add_mutually_exclusive_group(required=True)
    where.add_argument("--sample", type=Path, action="append", metavar="DIR")
    where.add_argument("--root", type=Path)
    t.add_argument("--ledger", type=Path, required=True)
    t.add_argument("--genesis-config", type=Path, required=True)
    t.add_argument("--global-id", type=int, help="default: the confirmed profile global id")
    m = sub.add_parser("summary", help="per-validator uptime from the ledger (offline)")
    m.add_argument("--ledger", type=Path, required=True)
    add_schedule_args(m, False)
    m.add_argument("--excuses", type=Path)
    m.add_argument("--roster", type=Path)
    m.add_argument("--threshold-percent", type=int, default=DEFAULT_THRESHOLD)
    p = sub.add_parser("publish", help="write the privacy-filtered public uptime projection")
    p.add_argument("--ledger", type=Path, required=True)
    p.add_argument("--roster", type=Path, required=True)
    p.add_argument("--ceremony", type=Path, required=True)
    p.add_argument("--genesis-config", type=Path, required=True)
    p.add_argument("--global-id", type=int)
    p.add_argument("--standby-probes", type=Path)
    p.add_argument("--excuses", type=Path)
    p.add_argument("--threshold-percent", type=int, default=DEFAULT_THRESHOLD)
    p.add_argument("--out", type=Path, required=True)
    add_schedule_args(p, True)
    v = sub.add_parser("view", help="render the public uptime JSON offline")
    v.add_argument("--file", type=Path, required=True)
    v.add_argument("--role", choices=("all", "seat", "standby", "team"), default="all")
    v.add_argument("--sort", choices=("name", "uptime", "credits"), default="uptime")
    v.add_argument("--chain-file", type=Path, help="saved query-service validator statistics JSON")
    v.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "view":
            import uptime_publish as public

            text = args.file.read_text()
            report = json.loads(text)
            public.validate(report)
            print(
                text.rstrip()
                if args.json
                else public.terminal(
                    report,
                    args.role,
                    args.sort,
                    json.loads(args.chain_file.read_text()) if args.chain_file else None,
                )
            )
            return 0
        if args.command == "publish":
            import uptime_publish as public

            report = public.project(
                __import__("types").SimpleNamespace(**globals()),
                read_ledger(args.ledger),
                schedule(args.from_, args.to, args.handover or []),
                load_json(args.roster, ROSTER_SCHEMA),
                load_json(args.excuses, EXCUSES_SCHEMA) if args.excuses else None,
                args.ceremony,
                public.jsonl(args.standby_probes) if args.standby_probes else [],
                ch.zero_state(json.loads(args.genesis_config.read_text())),
                default_global_id(args),
                int(time.time()),
                period_end=args.to,
                threshold_percent=args.threshold_percent,
            )
            public.write_public(args.out, report)
            print(json.dumps({"ok": True, "published": str(args.out)}))
            return 0
        if args.command == "schedule":
            print(json.dumps(schedule(args.from_, args.to, args.handover or []), indent=1))
            return 0
        if args.command == "collect":
            if bool(args.start) == (args.from_ is not None or args.to is not None):
                raise TallyError("give either --start or --from/--to")
            if args.start and args.handover:
                raise TallyError("--handover goes with --from/--to; use --kind handover")
            if not args.start and (args.from_ is None or args.to is None):
                raise TallyError("--from and --to go together")
            print(json.dumps({"ok": True, "samples": collect(args)}, indent=1))
            return 0
        if args.command == "tally":
            if args.root:
                dirs = sorted(p.parent for p in Path(args.root).glob("*/collection.json"))
                if not dirs:
                    raise TallyError(f"{args.root} holds no collected sample")
            else:
                dirs = args.sample
            genesis = json.loads(Path(args.genesis_config).read_text())
            results = tally(
                dirs,
                args.ledger,
                genesis,
                verify_fn or ch.consensus_verifier(),
                default_global_id(args),
            )
            print(json.dumps(results, indent=1))
            return 1 if any(r["result"] == "unjudgeable" for r in results) else 0
        if (args.from_ is None) != (args.to is None):
            raise TallyError("--from and --to go together")
        if args.handover and args.from_ is None:
            raise TallyError("--handover needs --from/--to")
        expected = (
            schedule(args.from_, args.to, args.handover or []) if args.from_ is not None else None
        )
        report = summarize(
            read_ledger(args.ledger),
            expected,
            load_json(args.roster, ROSTER_SCHEMA) if args.roster else None,
            load_json(args.excuses, EXCUSES_SCHEMA) if args.excuses else None,
            args.threshold_percent,
        )
        print(json.dumps(report, indent=1))
        return 0
    except (lib.TestnetError, OSError, KeyError, ValueError, TypeError) as exc:
        print(json.dumps({"ok": False, "refused": str(exc)}))
        return 2


if __name__ == "__main__":
    sys.exit(main())
