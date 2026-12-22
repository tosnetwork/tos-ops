#!/usr/bin/env python3
"""Election watch: read one slot from two sources and judge it.

`observe` makes at most six JSON-RPC requests, three per source, none retried:

  1, 2  getMasterchainInfo    the source's newest block and the zero state it serves
  3, 4  getBlockHeader        of that newest block: its id again, and its time
  5, 6  runGetMethod          the Elector's participant_list_extended at the
                              height of the tentative B, the lower of the two
                              newest blocks

The higher source answers request 5 or 6 for B's height; its reply names the
block it used, and that id being B is the proof that both sources hold the same
block there. No request is sent for a slot that is already decided.

Any error, timeout, malformed reply or unexpected id makes the slot unusable,
by the first matching row, whatever the cause:

   1  the local clock is not synchronised            clock
   2  a head or header request failed                source unreachable (S1|S2)
   3  a source serves another zero state             wrong chain (S1|S2)
   4  a newest block is older than T_HEAD at the
      time of the read, or more than 60 s ahead of it source stale (S1|S2, N s)
   5  the newest heights differ by more than GAP_MAX source behind
   6  same height, different block                   sources disagree
   7  B is not above the stored high-water mark      no progress
   8  a getter request failed, exited non-zero or
      names another block than B                     read failed or sources disagree
   9  the two decoded election records differ        answers differ
  10  an election record exists and the pinned
      roster cannot be used                          roster
  11  otherwise                                      usable, with B

Freshness is judged against r, the local time read once before the first
request, and not against the slot: a slot may be read up to its deadline, and a
head must be fresh when it is read. The three requests to the first source take
at most 30 s, well inside the 60 s allowance, so one r serves both sources.
Outside s <= r < s + deadline nothing is sent and there is no record.

The record it returns is what election_watch.advance commits. This module
decides nothing about seats and stores nothing.
"""

from __future__ import annotations

import http.client
import json
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

import election_watch as watch

Json = dict[str, Any]
Rpc = Callable[..., Any]
MASTERCHAIN = -1
MASTERCHAIN_SHARD = "-9223372036854775808"
GETTER = "participant_list_extended"
RPC_TIMEOUT_SECONDS = 10.0
# Far above a full participant list; a longer reply is not read to its end.
MAX_REPLY_BYTES = 8 * 1024 * 1024
# A newest block this far ahead of the read time means a clock is wrong somewhere.
MAX_AHEAD_SECONDS = 60
MAX_MEMBERS = 4096
ROSTER_TIMEOUT_SECONDS = 20


class ReadError(Exception):
    """One request did not give a usable answer. The cause is not inspected."""


@dataclass(frozen=True)
class Config:
    urls: tuple[str, str]
    zero_state: tuple[int, str, int, str, str]
    elector: str
    head_max_age: int = 300
    gap_max: int = 50

    def check(self) -> None:
        if len(self.urls) != 2 or self.urls[0] == self.urls[1] or not all(self.urls):
            raise watch.WatchError("the watch needs two different sources")
        if self.zero_state[:3] != (MASTERCHAIN, MASTERCHAIN_SHARD, 0):
            raise watch.WatchError("the pinned zero state is the masterchain block 0")
        if self.head_max_age <= 0 or self.gap_max < 0:
            raise watch.WatchError("the head age and gap limits are not valid")


def http_rpc(url: str, method: str, /, **params: Any) -> Any:
    """One JSON-RPC request, never retried. Raises ReadError for anything but a result."""
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    request = urllib.request.Request(url, body, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=RPC_TIMEOUT_SECONDS) as reply:
            raw = reply.read(MAX_REPLY_BYTES + 1)
        if len(raw) > MAX_REPLY_BYTES:
            raise ReadError(f"{method}: reply too long")
        answer = json.loads(raw)
    # A reply cut short is an HTTPException, a reply nested too deep a RecursionError.
    except (OSError, ValueError, http.client.HTTPException, RecursionError) as exc:
        raise ReadError(f"{method}: {type(exc).__name__}") from exc
    if not isinstance(answer, dict) or "result" not in answer or answer.get("error") is not None:
        raise ReadError(f"{method}: no result")
    return answer["result"]


def block_id(value: Any) -> tuple[int, str, int, str, str]:
    """A full block id as a comparable tuple; ReadError unless it is complete."""
    if not isinstance(value, dict):
        raise ReadError("block id is not an object")
    workchain, shard, seqno = value.get("workchain"), value.get("shard"), value.get("seqno")
    root, file = value.get("root_hash"), value.get("file_hash")
    if (
        not isinstance(workchain, int)
        or isinstance(workchain, bool)
        or not isinstance(seqno, int)
        or isinstance(seqno, bool)
        or seqno < 0
        or not isinstance(shard, str)
        or not isinstance(root, str)
        or not isinstance(file, str)
        or not root
        or not file
    ):
        raise ReadError("block id is incomplete")
    return (workchain, shard, seqno, root, file)


def _number(item: Any) -> int:
    if (
        not isinstance(item, list)
        or len(item) != 2
        or item[0] != "num"
        or not isinstance(item[1], str)
    ):
        raise ReadError("stack entry is not a number")
    text = item[1]
    if not text.isascii() or not text.isdigit() or (len(text) > 1 and text[0] == "0"):
        raise ReadError("stack number is not a plain non-negative decimal")
    return int(text)


def _elements(item: Any, kind: str, count: int | None = None) -> list[Any]:
    if (
        not isinstance(item, list)
        or len(item) != 2
        or item[0] != kind
        or not isinstance(item[1], dict)
        or set(item[1]) != {"elements"}
        or not isinstance(item[1]["elements"], list)
    ):
        raise ReadError(f"stack entry is not a {kind}")
    elements = item[1]["elements"]
    if count is not None and len(elements) != count:
        raise ReadError(f"{kind} does not hold {count} entries")
    return elements


def decode_participants(stack: Any) -> Json:
    """participant_list_extended's seven values, top first: finished, failed, members,
    total stake, minimum stake, close time, election id. Members are nested pairs
    (member, rest) ending in an empty list; a member is (sender id, (stake, max
    factor, key id, address)). The sender id is the pool's masterchain account."""
    if not isinstance(stack, list) or len(stack) != 7:
        raise ReadError("the getter does not return seven values")
    finished, failed = _number(stack[0]), _number(stack[1])
    total, minimum, close, election = (_number(stack[i]) for i in (3, 4, 5, 6))
    if finished not in (0, 1) or failed not in (0, 1):
        raise ReadError("a flag is not 0 or 1")
    members: list[str] = []
    rest = stack[2]
    while True:
        if isinstance(rest, list) and rest and rest[0] == "list":
            _elements(rest, "list", 0)
            break
        member, rest = _elements(rest, "tuple", 2)
        sender, detail = _elements(member, "tuple", 2)
        for value in _elements(detail, "tuple", 4):
            _number(value)
        pool = _number(sender)
        if pool >= 2**256:
            raise ReadError("a sender id does not fit 256 bits")
        members.append(format(pool, "064x"))
        if len(members) > MAX_MEMBERS:
            raise ReadError("more members than the watch reads")
    if len(set(members)) != len(members):
        raise ReadError("a sender id is listed twice")
    if election == 0 and (members or total or minimum or close or finished or failed):
        raise ReadError("values without an election record")
    return {
        "election": election,
        "close": close,
        "finished": finished,
        "failed": failed,
        "total": total,
        "minimum": minimum,
        "members": sorted(members),
    }


def load_roster(
    repo: str, commit: str, path: str, run: Callable[..., Any] = subprocess.run
) -> Json:
    """The roster file as it is at the pinned commit of its repository:
    {"seats": {name: "-1:<64 hex digits>"}}. Raises WatchError unless it is usable;
    there is no fallback to any other source."""
    try:
        done = run(
            ["git", "-C", repo, "show", f"{commit}:{path}"],
            capture_output=True,
            text=True,
            timeout=ROSTER_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise watch.WatchError(f"the roster cannot be read: {type(exc).__name__}") from exc
    if done.returncode != 0:
        raise watch.WatchError("the roster is not in the pinned commit")
    try:
        document = json.loads(done.stdout)
    except ValueError as exc:
        raise watch.WatchError("the roster is not JSON") from exc
    if not isinstance(document, dict) or not isinstance(document.get("seats"), dict):
        raise watch.WatchError("the roster holds no seats")
    seats: dict[str, str] = {}
    for name, address in document["seats"].items():
        if not isinstance(address, str) or not address.startswith("-1:"):
            raise watch.WatchError(f"the pool of {name} is not a masterchain address")
        seats[name] = address[3:]
    return watch.check_roster({"commit": commit, "seats": seats})


def _ask(rpc: Rpc, url: str, method: str, /, **params: Any) -> Any:
    """One request through whatever transport was given: its failures, of any
    kind, are a failed request and nothing more."""
    try:
        return rpc(url, method, **params)
    except ReadError:
        raise
    except Exception as exc:
        raise ReadError(f"{method}: {type(exc).__name__}") from exc


def _head(rpc: Rpc, url: str) -> Json:
    info = _ask(rpc, url, "getMasterchainInfo")
    if not isinstance(info, dict):
        raise ReadError("getMasterchainInfo: not an object")
    last, init = block_id(info.get("last")), block_id(info.get("init"))
    if last[:2] != (MASTERCHAIN, MASTERCHAIN_SHARD):
        raise ReadError("the newest block is not a masterchain block")
    header = _ask(
        rpc, url, "getBlockHeader", workchain=MASTERCHAIN, shard=MASTERCHAIN_SHARD, seqno=last[2]
    )
    if not isinstance(header, dict) or block_id(header.get("id")) != last:
        raise ReadError("getBlockHeader: another block than the newest")
    utime = header.get("gen_utime")
    if not isinstance(utime, int) or isinstance(utime, bool) or utime < 0:
        raise ReadError("getBlockHeader: no block time")
    return {"last": last, "init": init, "utime": utime}


def _record_at(rpc: Rpc, url: str, elector: str, b: tuple[int, str, int, str, str]) -> Json:
    reply = _ask(rpc, url, "runGetMethod", address=elector, method=GETTER, stack=[], seqno=b[2])
    if not isinstance(reply, dict) or reply.get("exit_code") != 0:
        raise ReadError("runGetMethod: no successful run")
    if isinstance(reply.get("exit_code"), bool) or block_id(reply.get("block_id")) != b:
        raise ReadError("runGetMethod: another block than B")
    return decode_participants(reply.get("stack"))


def observe(
    s: int,
    r: int,
    config: Config,
    *,
    clock_synced: bool,
    high_water: int,
    roster: Callable[[], Json],
    rpc: Rpc = http_rpc,
    params: watch.Params = watch.Params(),
) -> Json | None:
    """The record of slot `s`, read at local time `r`; None, with nothing sent,
    when r is outside the slot's deadline. `roster` is called only when an
    election record exists, and may raise WatchError."""
    config.check()
    params.check()
    if isinstance(r, bool) or not isinstance(r, int) or not s <= r < s + params.deadline:
        return None

    def unusable(reason: str) -> Json:
        return {"s": s, "r": r, "status": watch.UNUSABLE, "reason": reason}

    if clock_synced is not True:
        return unusable("clock")
    heads: list[Json | None] = []
    for url in config.urls:
        try:
            heads.append(_head(rpc, url))
        except ReadError:
            heads.append(None)
    for index, head in enumerate(heads):
        if head is None:
            return unusable(f"source unreachable (S{index + 1})")
    first, second = (h for h in heads if h is not None)
    for index, head in enumerate((first, second)):
        if head["init"] != config.zero_state:
            return unusable(f"wrong chain (S{index + 1})")
    for index, head in enumerate((first, second)):
        age = r - head["utime"]
        if age > config.head_max_age or age < -MAX_AHEAD_SECONDS:
            return unusable(f"source stale (S{index + 1}, {age} s)")
    if abs(first["last"][2] - second["last"][2]) > config.gap_max:
        return unusable("source behind")
    if first["last"][2] == second["last"][2] and first["last"] != second["last"]:
        return unusable("sources disagree")
    lower = first if first["last"][2] <= second["last"][2] else second
    b = lower["last"]
    if b[2] <= high_water:
        return unusable("no progress")
    try:
        answers = [_record_at(rpc, url, config.elector, b) for url in config.urls]
    except ReadError:
        return unusable("read failed or sources disagree")
    if answers[0] != answers[1]:
        return unusable("answers differ")
    answer = answers[0]
    pinned = None
    if answer["election"] != 0:
        try:
            pinned = watch.check_roster(roster())
        except watch.WatchError:
            return unusable("roster")
    return {
        "s": s,
        "r": r,
        "status": watch.USABLE,
        "b": {"seqno": b[2], "root_hash": b[3], "file_hash": b[4], "utime": lower["utime"]},
        "election": answer["election"],
        "close": answer["close"],
        "members": answer["members"],
        "roster": pinned,
    }
