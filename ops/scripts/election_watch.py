#!/usr/bin/env python3
"""Election watch: decide, from committed slot records, whether the chain is still
visible (W0) and whether every rostered seat's pool is in the open election's
participant list (W1).

This module holds the decision function and its durable state. It reads no
chain, sends nothing and never changes the chain; the reader and the dispatcher
feed it and act on what it returns.

A slot is a scheduled time s, a multiple of the interval (300 s). Every slot has
exactly one record, written once (a slot that a newer record skips is
marked missing before that record is accepted):

  usable    both sources answered for the same block B and agree on the election
            record; carries B, its time, the election id, its close time and the
            member pools
  unusable  with a reason; no statement about any seat
  missing   written by the watcher when a slot has no record 120 s after s

A usable or unusable record also carries r, the local time it was read at.

Everything else is recomputed from those records, so a restart loses nothing:
two slots are adjacent when their records are s and s - interval, both usable.

W0, at most one open alert:
  opens   when the last two slots are recorded and neither is usable, or the
          last four are recorded and hold no adjacent usable pair
  closes  when two adjacent slots are usable

W1, at most one open alert per (election, seat):
  first sight of election E on a usable slot freezes B, its time and the roster
  a seat violates on a usable slot when B's time is more than T_STAKE after the
  first sight and its pool is not a member
  opens      on two adjacent violating slots of that election
  recovers   on two adjacent usable slots with the pool a member
  terminates when a usable slot shows another election id (0 = none); the event
             reports the last usable observation, present or absent, and makes
             no statement about membership at close

An open alert that its owner has not acknowledged is repeated every
REPEAT seconds, counted from the slot that opened it. An acknowledgement names
one alert id and stops only that alert's repeats; nothing here writes one.

Every outgoing event has a stable id (kind, due slot, alert ids) and is stored
with the slot that produced it, before anything is sent.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import math
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator

# Records, alerts, events and the state are plain JSON objects.
Json = dict[str, Any]
VERSION = 1
USABLE, UNUSABLE, MISSING = "usable", "unusable", "missing"
# Slot records kept: the decisions read at most the last four.
KEEP_SLOTS = 16
# Closed alerts and sent events kept for inspection; pending events are never dropped.
KEEP_CLOSED_ALERTS = 512
KEEP_SENT_EVENTS = 512
MAX_PENDING_EVENTS = 4096
MAX_SEATS = 256


class WatchError(ValueError):
    """Input or stored state the watch refuses to work with."""


@dataclass(frozen=True)
class Params:
    interval: int = 300
    stake_after: int = 900
    repeat: int = 1800
    deadline: int = 120

    def check(self) -> None:
        values = (self.interval, self.stake_after, self.repeat, self.deadline)
        if not all(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in values):
            raise WatchError("every parameter must be a positive integer")
        if self.deadline >= self.interval:
            raise WatchError("the slot deadline must be shorter than the interval")
        if self.repeat % self.interval:
            raise WatchError("the repeat interval must be a multiple of the slot interval")


def new_state() -> Json:
    return {
        "version": VERSION,
        "slots": {},
        "high_water": -1,
        "elections": {},
        "alerts": {},
        "events": [],
    }


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_pool(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(c in "0123456789abcdef" for c in value)
        # The Elector's traversal starts below the all-ones key and cannot return it.
        and value != "f" * 64
    )


def check_roster(roster: Any) -> Json:
    """A roster is {"commit": str, "seats": {name: pool}}: unique names, unique pools."""
    if not isinstance(roster, dict) or set(roster) != {"commit", "seats"}:
        raise WatchError("a roster names its commit and its seats")
    commit, seats = roster["commit"], roster["seats"]
    if not isinstance(commit, str) or not commit:
        raise WatchError("the roster commit is missing")
    if not isinstance(seats, dict) or not seats or len(seats) > MAX_SEATS:
        raise WatchError(f"a roster holds 1 to {MAX_SEATS} seats")
    for name, pool in seats.items():
        if not isinstance(name, str) or not name or ":" in name or "," in name:
            raise WatchError(f"seat name {name!r} is empty or holds a separator")
        if not _is_pool(pool):
            raise WatchError(f"the pool of {name} is not a 64-digit lowercase hex id")
    if len(set(seats.values())) != len(seats):
        raise WatchError("two seats name the same pool")
    return roster


def check_record(record: Any, params: Params) -> Json:
    """Refuse a slot record the decisions could misread."""
    if not isinstance(record, dict) or not _is_int(record.get("s")):
        raise WatchError("a slot record names its slot")
    s = record["s"]
    if s < 0 or s % params.interval:
        raise WatchError(f"slot {s} is not a multiple of {params.interval}")
    status = record.get("status")
    if status == MISSING:
        if set(record) != {"s", "status"}:
            raise WatchError("a missing slot carries nothing else")
        return record
    if status not in (UNUSABLE, USABLE):
        raise WatchError(f"unknown slot status {status!r}")
    # r is the local time the slot was read at: freshness was judged against it.
    r = record.get("r")
    if not _is_int(r) or not s <= r < s + params.deadline:
        raise WatchError(
            f"a read slot carries its read time, within {params.deadline} s of the slot"
        )
    if status == UNUSABLE:
        if set(record) != {"s", "r", "status", "reason"} or not isinstance(record["reason"], str):
            raise WatchError("an unusable slot carries a reason and nothing else")
        if not record["reason"]:
            raise WatchError("an unusable slot's reason is empty")
        return record
    wanted = {"s", "r", "status", "b", "election", "close", "members", "roster"}
    if set(record) != wanted:
        raise WatchError(f"a usable slot carries exactly {sorted(wanted)}")
    b = record["b"]
    if (
        not isinstance(b, dict)
        or set(b) != {"seqno", "root_hash", "file_hash", "utime"}
        or not _is_int(b["seqno"])
        or not _is_int(b["utime"])
        or b["seqno"] < 0
        or b["utime"] < 0
        or not all(isinstance(b[k], str) and b[k] for k in ("root_hash", "file_hash"))
    ):
        raise WatchError("B is a full block id with its time")
    election, close, members = record["election"], record["close"], record["members"]
    if not _is_int(election) or not _is_int(close) or election < 0 or close < 0:
        raise WatchError("the election id and close time are non-negative integers")
    if not isinstance(members, list) or not all(_is_pool(m) for m in members):
        raise WatchError("members are 64-digit lowercase hex pool ids")
    if len(set(members)) != len(members):
        raise WatchError("a pool is listed twice among the members")
    if election == 0:
        if close or members or record["roster"] is not None:
            raise WatchError("a slot without an election carries no close time, member or roster")
    else:
        check_roster(record["roster"])
    return record


def _usable(state: Json, s: int) -> Json | None:
    record = state["slots"].get(str(s))
    return record if record is not None and record["status"] == USABLE else None


def _threshold(seats: int) -> int:
    return max(2, math.ceil(seats / 3))


def _event(kind: str, due: int, alerts: list[str]) -> Json:
    return {
        "id": f"{kind}:{due}:{','.join(alerts)}",
        "kind": kind,
        "due": due,
        "alerts": alerts,
        "sent": False,
    }


def _violates(record: Json, election: Json, pool: str, params: Params) -> bool:
    late = record["b"]["utime"] - election["first_seen"] > params.stake_after
    return late and pool not in record["members"]


def _advance_w1(state: Json, record: Json, params: Params, events: list[Json]) -> None:
    s, current = record["s"], record["election"]
    previous = _usable(state, s - params.interval)
    # Terminate first: an alert of an election the Elector no longer shows.
    for alert_id, alert in state["alerts"].items():
        if alert["kind"] == "W1" and alert["open"] and alert["election"] != current:
            alert["open"], alert["closed"], alert["closed_as"] = False, s, "terminated"
            events.append(_event("terminated", s, [alert_id]))
    if current == 0:
        return
    key = str(current)
    if key not in state["elections"]:
        state["elections"][key] = {
            "first_seen": record["b"]["utime"],
            "b": dict(record["b"]),
            "close": record["close"],
            "roster": record["roster"],
        }
    election = state["elections"][key]
    seats = election["roster"]["seats"]
    adjacent = previous is not None and previous["election"] == current
    open_by_seat = {
        a["seat"]: (i, a)
        for i, a in state["alerts"].items()
        if a["kind"] == "W1" and a["open"] and a["election"] == current
    }
    established = []
    for seat, pool in seats.items():
        present = pool in record["members"]
        if seat in open_by_seat:
            alert_id, alert = open_by_seat[seat]
            alert["last"] = {"b": dict(record["b"]), "present": present}
            if present and adjacent and previous is not None and pool in previous["members"]:
                alert["open"], alert["closed"], alert["closed_as"] = False, s, "recovered"
                events.append(_event("recovered", s, [alert_id]))
            continue
        if not adjacent or previous is None:
            continue
        # Both slots lie after the seat's last closure: a recovery needs the pool
        # present on its slot, a termination a slot of another election, and
        # neither can be the violating slot before this one.
        if _violates(record, election, pool, params) and _violates(
            previous, election, pool, params
        ):
            alert_id = f"W1:{current}:{seat}:{s}"
            state["alerts"][alert_id] = {
                "kind": "W1",
                "election": current,
                "seat": seat,
                "pool": pool,
                "established": s,
                "open": True,
                "closed": None,
                "closed_as": None,
                "reminded": 0,
                "last": {"b": dict(record["b"]), "present": False},
            }
            established.append(alert_id)
    if len(established) >= _threshold(len(seats)):
        events.append(_event("established", s, established))
    else:
        events.extend(_event("established", s, [alert_id]) for alert_id in established)


def _advance_w0(state: Json, s: int, params: Params, events: list[Json]) -> None:
    def status(slot: int) -> str | None:
        record = state["slots"].get(str(slot))
        return None if record is None else record["status"]

    last = [status(s - k * params.interval) for k in range(4)]
    open_id = next((i for i, a in state["alerts"].items() if a["kind"] == "W0" and a["open"]), None)
    if open_id is not None:
        alert = state["alerts"][open_id]
        if last[0] == USABLE and last[1] == USABLE:
            alert["open"], alert["closed"], alert["closed_as"] = False, s, "recovered"
            events.append(_event("recovered", s, [open_id]))
        else:
            alert["evidence"] = (alert["evidence"] + [_slot_note(state, s)])[-KEEP_SLOTS:]
        return
    two_bad = None not in last[:2] and USABLE not in last[:2]
    no_pair = None not in last and not any(
        last[k] == USABLE and last[k + 1] == USABLE for k in range(3)
    )
    if two_bad or no_pair:
        span = 2 if two_bad else 4
        alert_id = f"W0:{s}"
        state["alerts"][alert_id] = {
            "kind": "W0",
            "established": s,
            "open": True,
            "closed": None,
            "closed_as": None,
            "reminded": 0,
            "evidence": [_slot_note(state, s - k * params.interval) for k in reversed(range(span))],
        }
        events.append(_event("established", s, [alert_id]))


def _slot_note(state: Json, s: int) -> Json:
    record = state["slots"][str(s)]
    note = {"s": s, "status": record["status"]}
    if record["status"] == UNUSABLE:
        note["reason"] = record["reason"]
    return note


def _reminders(
    state: Json, s: int, params: Params, receipts: frozenset[str], events: list[Json]
) -> None:
    def drop_unsent(alert_id: str) -> None:
        for event in state["events"]:
            if event["kind"] == "reminder" and event["alerts"] == [alert_id] and not event["sent"]:
                event["sent"], event["superseded"] = True, True

    for alert_id, alert in state["alerts"].items():
        if not alert["open"] or alert_id in receipts:
            # A reminder still waiting to be sent says "not acknowledged" about an
            # alert that has since been acknowledged or closed: it is not sent.
            drop_unsent(alert_id)
            continue
        k = (s - alert["established"]) // params.repeat
        if k >= 1 and k > alert["reminded"]:
            alert["reminded"] = k
            # Only the latest reminder of an alert is worth sending.
            drop_unsent(alert_id)
            events.append(_event("reminder", alert["established"] + k * params.repeat, [alert_id]))


def _prune(state: Json, s: int, params: Params) -> None:
    floor = s - (KEEP_SLOTS - 1) * params.interval
    state["slots"] = {k: v for k, v in state["slots"].items() if int(k) >= floor}
    pending = [e for e in state["events"] if not e["sent"]]
    if len(pending) > MAX_PENDING_EVENTS:
        raise WatchError("more undelivered events than the watch keeps; deliver or inspect them")
    sent = [e for e in state["events"] if e["sent"]][-KEEP_SENT_EVENTS:]
    kept = {e["id"] for e in sent} | {e["id"] for e in pending}
    state["events"] = [e for e in state["events"] if e["id"] in kept]
    referenced = {a for e in state["events"] for a in e["alerts"]}
    closed = [i for i, a in state["alerts"].items() if not a["open"] and i not in referenced]
    for alert_id in closed[: max(0, len(closed) - KEEP_CLOSED_ALERTS)]:
        del state["alerts"][alert_id]
    live = {str(a["election"]) for a in state["alerts"].values() if a["kind"] == "W1"}
    newest = max((int(k) for k in state["elections"]), default=0)
    state["elections"] = {
        k: v for k, v in state["elections"].items() if k in live or int(k) == newest
    }


def advance(
    state: Json, record: Json, receipts: frozenset[str] = frozenset(), params: Params = Params()
) -> list[Json]:
    """Commit one slot record into `state` and return the events it produced.

    A slot that already has a record is refused with WatchError, so a late result
    can never replace a missing marker. Within a slot: closures, then new alerts,
    then reminders."""
    params.check()
    check_record(record, params)
    if state.get("version") != VERSION:
        raise WatchError("the stored state has another version")
    s = record["s"]
    key = str(s)
    if key in state["slots"]:
        raise WatchError(f"slot {s} already has a record")
    if state["slots"] and s < max(int(k) for k in state["slots"]):
        raise WatchError(f"slot {s} is older than the newest record")
    if record["status"] == USABLE and record["b"]["seqno"] <= state["high_water"]:
        raise WatchError("a usable slot must advance the high-water mark")
    events: list[Json] = []
    # A slot the newer record skips can never be written afterwards, so it is
    # marked missing here, in order, before the record is accepted.
    if state["slots"]:
        newest = max(int(k) for k in state["slots"])
        first_gap = max(newest + params.interval, s - (KEEP_SLOTS - 1) * params.interval)
        for gap in range(first_gap, s, params.interval):
            events.extend(_apply(state, {"s": gap, "status": MISSING}, receipts, params))
    events.extend(_apply(state, record, receipts, params))
    _prune(state, s, params)
    return events


def _apply(state: Json, record: Json, receipts: frozenset[str], params: Params) -> list[Json]:
    s = record["s"]
    state["slots"][str(s)] = record
    events: list[Json] = []
    if record["status"] == USABLE:
        state["high_water"] = record["b"]["seqno"]
        _advance_w1(state, record, params, events)
    _advance_w0(state, s, params, events)
    _reminders(state, s, params, receipts, events)
    known = {e["id"] for e in state["events"]}
    for event in events:
        if event["id"] in known:
            raise WatchError(f"event {event['id']} was produced twice")
    state["events"].extend(events)
    return events


def due_slot(now: int, state: Json, params: Params = Params()) -> int | None:
    """The slot the poller may still record at `now`: the current one, inside its
    deadline, when it has no record yet."""
    s = now - now % params.interval
    if now - s >= params.deadline or str(s) in state["slots"]:
        return None
    return s


def missing_slots(now: int, state: Json, params: Params = Params()) -> list[int]:
    """Slots past their deadline without a record, oldest first; what the watcher
    marks missing. Bounded by the records kept, so a long outage is not replayed."""
    newest_due = (now - params.deadline) // params.interval * params.interval
    recorded = [int(k) for k in state["slots"]]
    oldest = newest_due - (KEEP_SLOTS - 1) * params.interval
    start = max(oldest, max(recorded) + params.interval) if recorded else newest_due
    return [
        s
        for s in range(start, newest_due + 1, params.interval)
        if s >= 0 and str(s) not in state["slots"]
    ]


def render(event: Json, state: Json) -> str:
    """The message for one event, from the state as it is when the event is sent:
    an alert that has closed since is named as history."""
    lines = []
    for alert_id in event["alerts"]:
        alert = state["alerts"].get(alert_id)
        if alert is None:
            lines.append(f"{alert_id}: record no longer kept")
            continue
        history = (
            "" if alert["open"] or event["kind"] in ("recovered", "terminated") else "history: "
        )
        if alert["kind"] == "W0":
            notes = ", ".join(
                f"{n['s']} {n['status']}" + (f" ({n['reason']})" if "reason" in n else "")
                for n in alert["evidence"]
            )
            lines.append(f"{history}{alert_id}: chain not visible; slots: {notes}")
            continue
        last = alert["last"]
        seen = "present" if last["present"] else "absent"
        election = state["elections"].get(str(alert["election"]))
        past = (
            "; the record's close time has passed"
            if election is not None and last["b"]["utime"] >= election["close"]
            else ""
        )
        lines.append(
            f"{history}{alert_id}: seat {alert['seat']} pool -1:{alert['pool']}, "
            f"last usable observation at masterchain {last['b']['seqno']}: {seen}{past}"
        )
    heads = {
        "established": "ELECTION-WATCH ALERT",
        "reminder": "ELECTION-WATCH REMINDER (not acknowledged)",
        "recovered": "ELECTION-WATCH RECOVERED",
        "terminated": "ELECTION-WATCH ENDED (election record gone; no statement about close)",
    }
    tail = (
        "\nDo not restart a validator because of this message."
        if event["kind"]
        in (
            "established",
            "reminder",
        )
        else ""
    )
    return heads[event["kind"]] + f" [{event['id']}]\n" + "\n".join(lines) + tail


def pending(state: Json) -> list[Json]:
    return [e for e in state["events"] if not e["sent"]]


def mark_sent(state: Json, event_id: str) -> None:
    for event in state["events"]:
        if event["id"] == event_id:
            event["sent"] = True
            return
    raise WatchError(f"unknown event {event_id}")


def read_receipts(path: Path) -> frozenset[str]:
    """Alert ids the owner acknowledged, one per line; `#` starts a comment.
    This module only reads the file."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return frozenset()
    return frozenset(
        line.split("#", 1)[0].strip() for line in text.splitlines() if line.split("#", 1)[0].strip()
    )


def _write_atomic(path: Path, value: Json) -> None:
    fd, name = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, sort_keys=True, separators=(",", ":"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(name)
        raise
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


@contextlib.contextmanager
def locked(directory: Path) -> Iterator[Callable[[], Json]]:
    """Hold the watch's own short lock on `directory`; yields a loader of the state.
    Use `commit` to change the state; this is for reading a consistent copy."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / "state.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)

        def load() -> Json:
            path = directory / "state.json"
            if not path.exists():
                return new_state()
            state = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(state, dict) or state.get("version") != VERSION:
                raise WatchError(
                    "the stored state has another version; keep it and use a new directory"
                )
            return state

        yield load


def commit(directory: Path, change: Callable[[Json], Any]) -> Any:
    """Load the state under the lock, apply `change` to it and store it in one
    atomic write: a slot's record, the alerts and the events it produced reach the
    disk together or not at all. A WatchError from `change` stores nothing."""
    with locked(directory) as load:
        state = load()
        result = change(state)
        _write_atomic(directory / "state.json", state)
        return result
