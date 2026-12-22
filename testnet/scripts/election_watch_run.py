#!/usr/bin/env python3
"""Election watch: the programs that run it. No chain write, key or host change.

  election_watch_run.py --config MONITOR.json --watch WATCH.json poll
  election_watch_run.py --config MONITOR.json --watch WATCH.json watch
  election_watch_run.py --config MONITOR.json --watch WATCH.json status

poll    reads the current slot if it is still open and has no record, commits
        the record and sends what is waiting. The coordinator monitor's minute
        run calls it; it sends at most six requests per 300 s slot.
watch   runs every minute from its own timer: marks every slot that passed its
        deadline without a record as missing, sends what is waiting, and once
        a day says that the watch is running.
status  prints the open alerts, the waiting messages and the latest slots.

MONITOR.json is the coordinator monitor's configuration: the two sources, the
network identity and the alert relay are taken from it. WATCH.json is the
watch's own, version 1:

  state_dir   the watch's directory, outside the checkout, not the monitor's
  elector     the Elector's address, "-1:" and 64 hex digits
  roster      {"repo", "commit", "path"}: the seat list, read at that commit
  receipts    a file only the owner writes: one acknowledged alert id per line
  send        true: messages go to the alert relay. false: each message is
              appended to shadow.log in the state directory instead, and
              nothing is sent
  alive_hour_utc  the hour of the daily "running" message

Two limits are not covered here and are stated in the runbook: a failure of
the whole host stops poll and watch together, and is noticed only by the daily
message not arriving; and a message the relay took is not proof that a person
read it.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import importlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import election_watch as watch
import election_watch_read as read
import election_watch_send as send

Json = dict[str, Any]
HERE = Path(__file__).resolve().parent
PACE_SECONDS = 0.6
CLOCK_TIMEOUT_SECONDS = 5
ADDRESS = re.compile(r"-1:[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class Setup:
    """Everything one run needs, with what reaches outside the process injected."""

    directory: Path
    receipts: Path
    sending_lock: Path
    config: read.Config
    send: bool
    alive_hour_utc: int
    now: Callable[[], int]
    clock_synced: Callable[[], bool]
    rpc: read.Rpc
    roster: Callable[[], Json]
    relay: send.Sender


def watch_config(path: Path) -> Json:
    try:
        w = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise watch.WatchError(
            f"the watch configuration cannot be read: {type(exc).__name__}"
        ) from exc
    keys = {"version", "state_dir", "elector", "roster", "receipts", "send", "alive_hour_utc"}
    if not isinstance(w, dict) or set(w) != keys or w["version"] != 1:
        raise watch.WatchError(f"the watch configuration is version 1 with exactly {sorted(keys)}")
    for key in ("state_dir", "receipts"):
        value = w[key]
        if not isinstance(value, str) or not Path(value).is_absolute() or "\0" in value:
            raise watch.WatchError(f"{key} is an absolute path")
    if Path(w["state_dir"]).resolve().is_relative_to(HERE.parents[1]):
        raise watch.WatchError("the watch's state is kept outside the checkout")
    if not isinstance(w["elector"], str) or not ADDRESS.fullmatch(w["elector"]):
        raise watch.WatchError("elector is -1: and 64 lowercase hex digits")
    roster = w["roster"]
    if (
        not isinstance(roster, dict)
        or set(roster) != {"repo", "commit", "path"}
        or not all(isinstance(v, str) for v in roster.values())
        or not Path(roster["repo"]).is_absolute()
        or not COMMIT.fullmatch(roster["commit"])
        or not roster["path"]
        or Path(roster["path"]).is_absolute()
        or ".." in Path(roster["path"]).parts
        or roster["path"].startswith("-")
    ):
        raise watch.WatchError("roster names a repository, a full commit id and a path inside it")
    if w["send"] is not True and w["send"] is not False:
        raise watch.WatchError("send is true or false")
    hour = w["alive_hour_utc"]
    if isinstance(hour, bool) or not isinstance(hour, int) or not 0 <= hour <= 23:
        raise watch.WatchError("alive_hour_utc is an hour from 0 to 23")
    return w


def kernel_clock_synced(run: Callable[..., Any] = subprocess.run) -> bool:
    """Whether the kernel reports its clock as synchronised. Anything else is no."""
    try:
        done = run(
            ["timedatectl", "show", "--property=NTPSynchronized", "--value"],
            capture_output=True,
            text=True,
            timeout=CLOCK_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0 and done.stdout.strip() == "yes"


def receipts(setup: Setup) -> frozenset[str]:
    return watch.read_receipts(setup.receipts)


def shadow_sender(directory: Path, now: Callable[[], int]) -> send.Sender:
    """In place of the relay: keep each message, with the time, and send nothing."""

    def keep(text: str) -> None:
        try:
            with (directory / "shadow.log").open("a", encoding="utf-8") as log:
                log.write(json.dumps({"at": now(), "text": text}, sort_keys=True) + "\n")
        except OSError as exc:
            raise send.SendError(type(exc).__name__) from exc

    return keep


def deliver(setup: Setup) -> Json:
    sender = setup.relay if setup.send else shadow_sender(setup.directory, setup.now)
    return send.dispatch(setup.directory, setup.sending_lock, sender)


def poll(setup: Setup) -> str:
    """Read the current slot once, if it is open and unrecorded. Returns what
    happened, for the log: nothing here is an error of the caller's."""
    synced = setup.clock_synced()
    r = setup.now()
    with watch.locked(setup.directory) as load:
        state = load()
    s = watch.due_slot(r, state)
    if s is None:
        return "no slot due"
    record = read.observe(
        s,
        r,
        setup.config,
        clock_synced=synced,
        high_water=state["high_water"],
        roster=setup.roster,
        rpc=setup.rpc,
    )
    if record is None:
        return "no slot due"
    acknowledged = receipts(setup)
    try:
        watch.commit(setup.directory, lambda state: watch.advance(state, record, acknowledged))
    except watch.WatchError:
        # The watcher marked the slot missing first, or a newer slot is recorded:
        # a late result is discarded, never written over what is there.
        return f"slot {s}: result discarded, the slot already has a record"
    deliver(setup)
    return f"slot {s}: {record['status']}" + (
        f" ({record['reason']})" if "reason" in record else ""
    )


def mark_missing(setup: Setup) -> list[int]:
    """Give every slot past its deadline a record. Returns the slots marked."""
    acknowledged = receipts(setup)
    now = setup.now()
    marked = []
    with watch.locked(setup.directory) as load:
        overdue = watch.missing_slots(now, load())
    for s in overdue:
        record = {"s": s, "status": watch.MISSING}
        try:
            watch.commit(
                setup.directory,
                lambda state, record=record: watch.advance(state, record, acknowledged),
            )
        except watch.WatchError:
            continue  # recorded in the meantime, by the poller or as a gap
        marked.append(s)
    return marked


def alive(setup: Setup) -> bool:
    """Once per UTC day, at or after the configured hour, say that the watch runs.
    Sent before it is recorded, so a crash in between repeats it. Returns whether
    a message went out."""
    now = setup.now()
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    if time.gmtime(now).tm_hour < setup.alive_hour_utc:
        return False
    path = setup.directory / "alive.json"
    try:
        if json.loads(path.read_text(encoding="utf-8")).get("day") == day:
            return False
    except (OSError, ValueError, AttributeError):
        pass
    with watch.locked(setup.directory) as load:
        state = load()
    slots = sorted(int(k) for k in state["slots"])
    newest = state["slots"][str(slots[-1])] if slots else None
    opened = sorted(i for i, a in state["alerts"].items() if a["open"])
    text = (
        f"ELECTION-WATCH running [alive:{day}]\n"
        + (f"newest slot {newest['s']}: {newest['status']}" if newest else "no slot recorded yet")
        + f"\nopen alerts: {len(opened)}"
        + (
            ""
            if not opened
            else " (" + ", ".join(opened[:5]) + (", ..." if len(opened) > 5 else "") + ")"
        )
        + f"\nmessages waiting: {len(watch.pending(state))}"
    )
    sender = setup.relay if setup.send else shadow_sender(setup.directory, setup.now)
    with setup.sending_lock.open("a") as sending:
        try:
            fcntl.flock(sending, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        try:
            sender(text[: send.TEXT_LIMIT])
        except send.SendError:
            return False
    watch._write_atomic(path, {"day": day})
    return True


def watch_once(setup: Setup) -> Json:
    marked = mark_missing(setup)
    delivery = deliver(setup)
    return {"marked_missing": marked, "delivery": delivery, "alive_sent": alive(setup)}


def status(setup: Setup) -> Json:
    with watch.locked(setup.directory) as load:
        state = load()
    slots = sorted(int(k) for k in state["slots"])[-4:]
    return {
        "send": setup.send,
        "high_water": state["high_water"],
        "newest_slots": [
            {k: state["slots"][str(s)].get(k) for k in ("s", "r", "status", "reason", "election")}
            for s in slots
        ],
        "open_alerts": sorted(i for i, a in state["alerts"].items() if a["open"]),
        "acknowledged": sorted(receipts(setup) & set(state["alerts"])),
        "waiting": [e["id"] for e in watch.pending(state)],
    }


def _monitor() -> Any:
    spec = importlib.util.spec_from_file_location(
        "coordinator_monitor_for_watch", HERE / "coordinator-monitor.py"
    )
    if spec is None or spec.loader is None:
        raise watch.WatchError("the coordinator monitor is not next to this script")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build(monitor_config: Path, watch_path: Path) -> Setup:
    """The setup for a real run, from the two configuration files."""
    monitor = _monitor()
    c = monitor.config(monitor_config)
    w = watch_config(watch_path)
    os.environ["TOS_ROOT"] = c["tos_root"]
    monitor.bind_identity(c)
    root = Path(c["state_dir"])
    directory = Path(w["state_dir"])
    if directory.resolve() == root.resolve():
        raise watch.WatchError("the watch keeps its state in its own directory")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.stat()
    if info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise watch.WatchError("the watch's directory belongs to this user, mode 0700")
    identity = json.loads((root / "identity.json").read_text(encoding="utf-8"))["zero_state"]
    zero = (
        int(identity[0]),
        str(identity[1]),
        int(identity[2]),
        str(identity[3]),
        str(identity[4]),
    )
    # The watch's records belong to one network. A directory left over from
    # another genesis would carry its heights, elections and waiting messages
    # into this one, so it is refused before anything in it is read.
    bound = directory / "identity.json"
    mine = {"zero_state": list(zero), "elector": w["elector"]}
    if bound.exists():
        try:
            stored = json.loads(bound.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise watch.WatchError("the watch's identity file cannot be read") from exc
        if stored != mine:
            raise watch.WatchError(
                "the watch's state belongs to another network; keep it and use a new directory"
            )
    elif any(directory.iterdir()):
        raise watch.WatchError(
            "the watch's directory holds state without an identity; keep it and use a new directory"
        )
    else:
        watch._write_atomic(bound, mine)
    urls = tuple(monitor.urls(c))
    if len(urls) != 2:
        raise watch.WatchError("the monitor names two sources")
    config = read.Config((urls[0], urls[1]), zero, w["elector"])
    config.check()
    pacer = monitor.tool("check-handover.py").Pacer
    locks = monitor.runtime_locks()
    pacers = {
        u: pacer(
            PACE_SECONDS,
            lock=locks / ("rpc-" + hashlib.sha256(u.encode()).hexdigest()[:16] + ".lock"),
        )
        for u in urls
    }

    lib = importlib.import_module("testnet_lib")

    def rpc(url: str, method: str, /, **params: Any) -> Any:
        # The same call and the same spacing as the monitor's own requests to
        # that node; the spacing is shared through the lock file.
        pacers[url].wait()
        return lib.rpc(url, method, **params)

    roster = w["roster"]
    return Setup(
        directory=directory,
        receipts=Path(w["receipts"]),
        sending_lock=root / "notify.lock",
        config=config,
        send=w["send"],
        alive_hour_utc=w["alive_hour_utc"],
        now=lambda: int(time.time()),
        clock_synced=kernel_clock_synced,
        rpc=rpc,
        roster=lambda: read.load_roster(roster["repo"], roster["commit"], roster["path"]),
        relay=send.relay_sender(c["python"], HERE / "alert-relay.py", c["alert"]),
    )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "--config", type=Path, required=True, help="the coordinator monitor's configuration"
    )
    p.add_argument("--watch", type=Path, required=True, help="the watch's configuration")
    p.add_argument("command", choices=("poll", "watch", "status"))
    args = p.parse_args(argv)
    try:
        os.umask(0o077)
        setup = build(args.config, args.watch)
        if args.command == "poll":
            print(poll(setup))
        elif args.command == "watch":
            print(json.dumps(watch_once(setup), sort_keys=True))
        else:
            print(json.dumps(status(setup), sort_keys=True, indent=1))
        return 0
    except Exception as exc:
        # One line, no traceback: the unit's failure handler reports the unit.
        print(f"election watch refused ({type(exc).__name__}): {str(exc)[:240]}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
