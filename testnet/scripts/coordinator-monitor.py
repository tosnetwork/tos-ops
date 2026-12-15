#!/usr/bin/env python3
"""User-level coordinator checks; no chain writes, key handling or host administration.

  coordinator-monitor.py --config FILE dispatch
  coordinator-monitor.py --config FILE tick
  coordinator-monitor.py --config FILE sample scheduled-UNIXTIME
  coordinator-monitor.py --config FILE unit-failed UNIT
  coordinator-monitor.py --config FILE dry-run [--live] [--notify-test]

The minute timer dispatches the four-hour and handover samples into independent
user services. Late samples stay PENDING, never backfilled. A dispatched sample
is not retried after a crash; its partial evidence is retained for inspection.
A failed tick is reported only after MONITOR_ALERT_AFTER consecutive failures, so
one slow or lost read over a lossy link does not page the operator.
The existing signer collector/verifier, participants checks and alert relay are
the authorities; this script only schedules and records their outcomes.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import fcntl
import functools
import importlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
GRACE = 90
JOB_LIMIT = 7200
MAX_EVENTS = 4096
# Consecutive failed ticks (one per minute) before the monitor incident is raised.
MONITOR_ALERT_AFTER = 3
SAMPLE = re.compile(r"(scheduled|handover)-([0-9]{10})")


@functools.lru_cache(maxsize=8)
def tool(filename):
    name = "coordinator_" + filename.replace("-", "_").replace(".", "_")
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(prefix="." + path.name + "-", suffix=".part", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(
                value if isinstance(value, str) else json.dumps(value, sort_keys=True) + "\n"
            )
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    finally:
        temporary.unlink(missing_ok=True)


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        if default is not None:
            return default
        raise


def config(path):
    c = read_json(path)
    expected = {
        "version",
        "python",
        "tos_root",
        "fift",
        "ceremony",
        "genesis_config",
        "profile",
        "state_dir",
        "ledger",
        "first_term",
        "end",
        "team_nodes",
        "sync_reports",
        "onboarding_summaries",
        "alert",
    }
    if not isinstance(c, dict) or set(c) != expected or c["version"] != 1:
        raise ValueError("configuration must match coordinator-monitor.example.json version 1")
    for key in (
        "python",
        "tos_root",
        "fift",
        "ceremony",
        "genesis_config",
        "profile",
        "state_dir",
        "ledger",
        "sync_reports",
        "onboarding_summaries",
    ):
        value = c[key]
        if (
            not isinstance(value, str)
            or not Path(value).is_absolute()
            or any(x in value for x in ("\n", "\r", "\0", "<", ">"))
        ):
            raise ValueError(f"{key} must be a configured absolute path")
    if (
        not isinstance(c["first_term"], int)
        or isinstance(c["first_term"], bool)
        or not (0 < c["first_term"] < c["end"] <= c["first_term"] + 31 * 86400)
    ):
        raise ValueError("first_term/end must describe a positive interval of at most 31 days")
    if len(c["team_nodes"]) != 2:
        raise ValueError("exactly two independent team nodes are required")
    for node in c["team_nodes"]:
        if (
            not REQUIRED_NODE_KEYS <= set(node) <= REQUIRED_NODE_KEYS | {"certificates"}
            or node.get("certificates", True) is not True
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,80}", node["ssh_alias"])
            or not isinstance(node["local_port"], int)
            or isinstance(node["local_port"], bool)
            or not (1024 < node["local_port"] <= 65535)
        ):
            raise ValueError("each team node needs an SSH alias and an unprivileged local port")
    if (
        len({n["ssh_alias"] for n in c["team_nodes"]}) != 2
        or len({n["local_port"] for n in c["team_nodes"]}) != 2
    ):
        raise ValueError("team nodes must use different SSH aliases and local ports")
    if sum("certificates" in n for n in c["team_nodes"]) > 1:
        raise ValueError("at most one team node may be marked as the certificate source")
    if set(c["alert"]) != {"token_file", "chat_file", "state_dir"}:
        raise ValueError("alert must name token_file, chat_file and a dedicated state_dir")
    for value in c["alert"].values():
        if not isinstance(value, str) or not Path(value).is_absolute() or "<" in value:
            raise ValueError("alert paths must be configured absolute paths")
    if Path(c["state_dir"]).resolve().is_relative_to(HERE.parents[1]):
        raise ValueError("state must be outside the checkout")
    return c


def bind_identity(c):
    ch = tool("check-handover.py")
    genesis = read_json(Path(c["ceremony"]) / "genesis.json")
    expected = ch.shared.full_id(
        ch.shared.normalize_id(
            {"workchain": -1, "shard": str(-(2**63)), "seqno": 0, **genesis["zero_state"]}
        )
    )
    actual = ch.zero_state(read_json(c["genesis_config"]))
    if actual != expected:
        raise ValueError("global config and ceremony name different zero states")
    identity = {"global_id": genesis["global_id"], "zero_state": list(expected)}
    path = Path(c["state_dir"]) / "identity.json"
    old = read_json(path, {})
    if old and old != identity:
        raise ValueError(
            "monitor state belongs to another genesis; preserve it and use a new state directory"
        )
    if not old:
        atomic(path, identity)


def runtime_locks():
    # Pacer timestamps are monotonic, so they must not survive a machine reboot.
    parent = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.geteuid()}"))
    info = parent.stat()
    if not parent.is_absolute() or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError("the private user runtime directory is required")
    path = parent / "tos-coordinator-rpc"
    path.mkdir(mode=0o700, exist_ok=True)
    if path.stat().st_uid != os.geteuid() or path.stat().st_mode & 0o077:
        raise ValueError("RPC pacing directory must be private")
    return path


REQUIRED_NODE_KEYS = frozenset({"ssh_alias", "local_port"})


def urls(c):
    return [f"http://localhost:{n['local_port']}" for n in c["team_nodes"]]


def certificate_source(c):
    """The URL of the team node marked `"certificates": true`, or None. Only that
    node is asked for finality certificates; the other still serves every header."""
    for url, node in zip(urls(c), c["team_nodes"]):
        if node.get("certificates"):
            return url
    return None


def election_times(current, parameters):
    term, before, end_before, held = parameters
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in parameters) or not (
        0 < end_before < before < term <= 31 * 86400 and held >= 0
    ):
        raise ValueError("invalid ConfigParam 15 election schedule")
    since, until = current["utime_since"], current["utime_until"]
    if until <= since:
        raise ValueError("invalid ConfigParam 34 term")
    # until is authoritative also for a specially sized bootstrap term.
    return {
        "since": since,
        "term": until,
        "open": until - before,
        "close": until - end_before,
        "sync": until - end_before - 7200,
        "result": until - end_before + 900,
    }


def halt_risk(unavailable, total):
    if not 0 <= unavailable <= total or total <= 0:
        raise ValueError("invalid equal-weight validator population")
    return unavailable * 3 > total


def command(c, script, *args):
    return [c["python"], str(HERE / script), *map(str, args)]


class CommandFailure(RuntimeError):
    def __init__(self, argv, result):
        super().__init__(f"{Path(argv[0]).name} command failed with exit {result.returncode}")
        self.output = result.stdout[-32768:] + "\n" + result.stderr[-32768:]


def run(argv, timeout=120, **kwargs):
    result = subprocess.run(
        argv, capture_output=True, text=True, timeout=timeout, check=False, **kwargs
    )
    if result.returncode:
        # Avoid reflecting arbitrary tool stderr (which could include operator data).
        raise CommandFailure(argv, result)
    return result.stdout


class Reader:
    def __init__(self, c):
        self.c = c
        self.lib = importlib.import_module("testnet_lib")
        self.checker = tool("check-testnet.py")
        self.elections = tool("testnet-elections.py")
        self.pacers = {
            u: tool("check-handover.py").Pacer(
                0.6,
                lock=runtime_locks()
                / (
                    "rpc-"
                    + tool("signer-tally.py").hashlib.sha256(u.encode()).hexdigest()[:16]
                    + ".lock"
                ),
            )
            for u in urls(c)
        }

    def rpc(self, url, method, /, **params):
        if method not in {
            "getMasterchainInfo",
            "getBlockHeader",
            "lookupBlock",
            "getConfigParam",
            "getAddressInformation",
            "runGetMethod",
        }:
            raise ValueError("monitor refuses non-read-only RPC")
        self.pacers[url].wait()
        return self.lib.rpc(url, method, **params)

    def snapshot(self, now):
        c = self.c
        args = argparse.Namespace(
            genesis=Path(c["ceremony"]) / "genesis.json",
            rpc=urls(c),
            max_age=120,
            genesis_set=None,
            elected_set=None,
        )
        agreed = self.checker.check(args, rpc=self.rpc, now=lambda: now)
        height = agreed["height"]

        def param(number):
            raw = []
            for url in urls(c):
                try:
                    answer = self.rpc(url, "getConfigParam", param=number, seqno=height)
                    raw.append(answer["config"]["bytes"])
                except self.lib.RpcError as exc:
                    if number != 36 or exc.reason != "CONFIG_PARAM_ABSENT":
                        raise
                    raw.append(None)
            if raw == [None, None] and number == 36:
                return None
            if None in raw:
                raise ValueError(f"team nodes disagree on ConfigParam {number} presence")
            parsed = [self.lib.parse_boc(base64.b64decode(x, validate=True)) for x in raw]
            if parsed[0].hash() != parsed[1].hash():
                raise ValueError(f"team nodes disagree on ConfigParam {number}")
            return raw[0]

        p15 = self.lib.Slice(self.lib.parse_boc(base64.b64decode(param(15), validate=True)))
        parameters = [p15.bits(32) for _ in range(4)]
        if not p15.end():
            raise ValueError("ConfigParam 15 has trailing data")
        p16 = self.lib.Slice(self.lib.parse_boc(base64.b64decode(param(16), validate=True)))
        maximum, main, minimum = (p16.bits(16) for _ in range(3))
        if not p16.end() or not (0 < main <= maximum <= 256 and 0 < minimum <= maximum):
            raise ValueError("invalid ConfigParam 16 validator bounds")
        current = self.checker.decode_config34(param(34))
        next_raw = param(36)
        future = self.checker.decode_config34(next_raw) if next_raw else None
        return {
            "parameters": parameters,
            "max_validators": main,
            "current": current,
            "next": future,
            "block": agreed["block"],
            "open": self.open_election(),
        }

    def operations(self):
        c = self.c
        args = argparse.Namespace(
            ceremony=c["ceremony"],
            tos_root=c["tos_root"],
            fift=c["fift"],
            profile=Path(c["profile"]),
            rpc=urls(c)[0],
            confirm_rpc=urls(c)[1],
        )
        ops = self.elections.ops
        global_id = self.lib.confirmed_global_id(self.lib.load_profile(Path(c["profile"])))
        operations = ops.Operations(
            Path(c["ceremony"]),
            [ops.Node(u, rpc=self.rpc) for u in urls(c)],
            global_id,
            profile_path=Path(c["profile"]),
        )
        return args, operations

    def open_election(self):
        _, operations = self.operations()
        return self.elections.elector_state(operations)["open"]

    def participants(self):
        args, operations = self.operations()
        with contextlib.redirect_stdout(__import__("io").StringIO()):
            return self.elections.participants(args, operations)

    def sync(self, participants, now):
        rows = []
        if len(participants) > 256:
            raise ValueError("participant population exceeds 256")
        for entry in participants:
            name, pool = entry.get("name"), entry["pool"]
            row = {
                "name": name,
                "pool": pool,
                "status": "UNKNOWN",
                "signal": "no fresh operator head report; onboarding alone is not live sync",
            }
            if not name or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
                rows.append(row)
                continue
            try:
                summary = read_json(Path(self.c["onboarding_summaries"]) / f"{name}.json", {})
                report = read_json(Path(self.c["sync_reports"]) / f"{name}.json", {})
                if not isinstance(summary, dict) or not isinstance(report, dict):
                    raise ValueError("public summary/head report must be objects")
                if (
                    summary.get("name") != name
                    or summary.get("pool") != pool
                    or summary.get("elections_unit") != "active"
                ):
                    row["signal"] = "missing or mismatched onboarding summary"
                elif (
                    report.get("version") == 1
                    and report.get("name") == name
                    and report.get("pool") == pool
                ):
                    observed = report.get("observed_at")
                    if (
                        isinstance(observed, int)
                        and not isinstance(observed, bool)
                        and 0 <= now - observed <= 600
                    ):
                        head = report.get("head")
                        if (
                            isinstance(head, dict)
                            and isinstance(head.get("seqno"), int)
                            and not isinstance(head["seqno"], bool)
                            and head["seqno"] >= 0
                        ):
                            height = head["seqno"]
                            actual = [
                                self.rpc(
                                    u,
                                    "lookupBlock",
                                    workchain=-1,
                                    shard=str(self.lib.MASTERCHAIN_SHARD),
                                    seqno=height,
                                )
                                for u in urls(self.c)
                            ]
                            ids = [self.checker.full_id(x) for x in actual]
                            if ids[0] != ids[1]:
                                raise ValueError("team nodes disagree on reported head")
                            if ids[0] != self.checker.full_id(head):
                                row["status"], row["signal"] = (
                                    "UNSYNCED",
                                    "reported full block id disagrees",
                                )
                            else:
                                headers = [
                                    self.rpc(
                                        u,
                                        "getBlockHeader",
                                        workchain=-1,
                                        shard=str(self.lib.MASTERCHAIN_SHARD),
                                        seqno=height,
                                    )
                                    for u in urls(self.c)
                                ]
                                synced = all(0 <= now - int(h["gen_utime"]) <= 120 for h in headers)
                                row["status"] = "SYNCED" if synced else "UNSYNCED"
                                row["signal"] = (
                                    "operator-reported head, full id corroborated by two team nodes"
                                )
            except (OSError, ValueError, KeyError, TypeError, self.lib.TestnetError):
                row["status"], row["signal"] = (
                    "UNKNOWN",
                    "sync evidence or corroboration unavailable",
                )
            rows.append(row)
        return rows


def issue(c, key, text, incident=True):
    root = Path(c["state_dir"])
    with (root / "alerts.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        queue = read_json(root / "alerts.json", {})
        if key not in queue or (incident and not queue[key].get("active", True)):
            if key not in queue and len(queue) >= MAX_EVENTS:
                raise ValueError("alert history bound reached")
            queue[key] = {"text": text[:1500], "sent": False, "active": incident}
            atomic(root / "alerts.json", queue)


def resolve(c, key):
    root = Path(c["state_dir"])
    with (root / "alerts.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        queue = read_json(root / "alerts.json", {})
        if key in queue and queue[key].get("active", True):
            queue[key]["active"] = False
            queue[key + ":recovered"] = {"text": "RECOVERED " + key, "active": False, "sent": False}
            atomic(root / "alerts.json", queue)


def flush_alerts(c, runner=run):
    root = Path(c["state_dir"])
    with (root / "notify.lock").open("a") as sending:
        try:
            fcntl.flock(sending, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        # Never hold the queue lock during a network send: the fast sample
        # dispatcher must be able to record misses even when the relay is slow.
        with (root / "alerts.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            queue = read_json(root / "alerts.json", {})
        batch = []
        text = "COORDINATOR "
        for key, entry in queue.items():
            if entry["sent"]:
                continue
            addition = ("\n" if batch else "") + entry["text"]
            if batch and len(text + addition) > 2200:
                break
            batch.append(key)
            text += addition
            if len(batch) == 10:
                break
        if not batch:
            return True
        alert = c["alert"]
        try:
            runner(
                command(
                    c,
                    "alert-relay.py",
                    "notify",
                    "--token-file",
                    alert["token_file"],
                    "--chat-file",
                    alert["chat_file"],
                    "--state-dir",
                    alert["state_dir"],
                    "--text-file",
                    "-",
                ),
                input=text,
                timeout=90,
            )
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            return False
        with (root / "alerts.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            current = read_json(root / "alerts.json", {})
            for key in batch:
                if current[key]["text"] == queue[key]["text"]:
                    current[key]["sent"] = True
            atomic(root / "alerts.json", current)
        return all(entry["sent"] for entry in current.values())


def sample_due(c, handovers, now):
    tally = tool("signer-tally.py")
    return tally.schedule(c["first_term"], c["end"], sorted(handovers))


def dispatch(c, state, now, runner=run):
    root = Path(c["state_dir"])
    for item in sample_due(c, state["handovers"], now):
        start, kind = item["start"], item["kind"]
        name = f"{kind}-{start}"
        if start > now:
            continue
        intent = root / "jobs" / f"{name}.json"
        record = read_json(intent, {})
        if record:
            if record["state"] in ("failed", "missed"):
                issue(c, name, f"{name}: sample {record['state']}; PENDING, never backfilled")
            elif record["state"] == "dispatching" and now - record["started"] > GRACE:
                issue(c, name, f"{name}: collection never started; PENDING, no backfill")
            elif record["state"] == "collecting" and now - record["started"] > JOB_LIMIT:
                issue(c, name, f"{name}: collection timed out; PENDING, inspect partial evidence")
            continue
        if now - start > GRACE:
            atomic(intent, {"state": "missed", "started": now})
            issue(c, name, f"{name}: missed live sample; PENDING, never backfilled")
            continue
        atomic(intent, {"state": "dispatching", "started": now})
        try:
            runner(
                [
                    "systemctl",
                    "--user",
                    "start",
                    "--no-block",
                    f"tos-coordinator-sample@{name}.service",
                ]
            )
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            atomic(intent, {"state": "failed", "started": now})
            issue(c, name, f"{name}: user service dispatch failed; PENDING")


def scheduler(c, now=None, runner=run):
    """No RPC, notification send or monitor lock may delay the sample dispatcher."""
    now = int(time.time()) if now is None else now
    root = Path(c["state_dir"])
    with (root / "dispatch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = read_json(root / "schedule.json", {"handovers": []})
        state["handovers"] = sorted(set(state["handovers"]) | {c["first_term"]})
        dispatch(c, state, now, runner)


def collect(c, kind, start, root, ledger, runner=run):
    argv = command(
        c,
        "signer-tally.py",
        "collect",
        "--start",
        start,
        "--kind",
        kind,
        "--root",
        root,
        "--genesis-config",
        c["genesis_config"],
        "--lock-dir",
        runtime_locks(),
    )
    for url in urls(c):
        argv += ["--rpc", url]
    primary = certificate_source(c)
    if primary is not None:
        argv += ["--certificates-from", primary]
    tally = tool("signer-tally.py")
    sample_dir = root / tally.make_sample(kind, start)["id"]
    judge = command(
        c,
        "signer-tally.py",
        "tally",
        "--sample",
        sample_dir,
        "--ledger",
        ledger,
        "--genesis-config",
        c["genesis_config"],
    )
    deadline = time.monotonic() + JOB_LIMIT - 60
    for phase, arguments in (("collect", argv), ("tally", judge)):
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("sample budget exhausted")
            output = runner(arguments, timeout=remaining)
            atomic(sample_dir / (phase + ".stdout"), output[-65536:])
        except CommandFailure as exc:
            atomic(sample_dir / (phase + ".failure"), exc.output)
            raise


def worker(c, name, now=time.time, runner=run):
    match = SAMPLE.fullmatch(name)
    if not match:
        raise ValueError("invalid sample instance")
    kind, value = match.groups()
    start, root = int(value), Path(c["state_dir"])
    intent = root / "jobs" / f"{name}.json"
    with intent.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        record = read_json(intent)
        if record["state"] != "dispatching" or not 0 <= now() - start <= GRACE:
            if record["state"] == "dispatching":
                atomic(intent, {"state": "failed", "started": record["started"]})
                issue(c, name, f"{name}: late worker; PENDING, never backfilled")
            raise ValueError("sample is late or already attempted; never backfill or retry")
        atomic(intent, {"state": "collecting", "started": int(now())})
        try:
            collect(c, kind, start, root / "samples", Path(c["ledger"]), runner)
            atomic(intent, {"state": "judged", "started": record["started"]})
        except Exception:
            atomic(intent, {"state": "failed", "started": record["started"]})
            atomic(root / "status.txt", f"{int(now())} ALERT {name} FAILED PENDING\n")
            issue(c, name, f"{name}: collection or tally FAILED; PENDING, retain partial evidence")
            flush_alerts(c, runner)
            raise


def record_monitor_failure(root, now):
    """Count consecutive failed ticks; an unreadable counter restarts at one."""
    path = root / "monitor-failures.json"
    try:
        failures = read_json(path, {"count": 0})
    except (OSError, ValueError):
        failures = {}
    count = failures.get("count") if isinstance(failures, dict) else None
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        count = 0
    first = failures.get("first") if count else None
    if not isinstance(first, int) or isinstance(first, bool):
        first = now
    count = min(count + 1, MAX_EVENTS)
    atomic(path, {"count": count, "first": first})
    return count


def tick(c, reader=None, now=None, runner=run):
    now = int(time.time()) if now is None else now
    root = Path(c["state_dir"])
    with (root / "tick.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = read_json(root / "schedule.json", {"handovers": [], "cycles": {}, "checks": {}})
        if now < c["end"]:
            try:
                reader = reader or Reader(c)
                snap = reader.snapshot(now)
                times = election_times(snap["current"], snap["parameters"])
                if now < c["first_term"] and times["term"] != c["first_term"]:
                    raise ValueError("configured first_term differs from the bootstrap set's until")
                for value in (
                    snap["current"]["utime_since"],
                    times["term"],
                    (snap["next"] or {}).get("utime_since", 0),
                ):
                    if c["first_term"] <= value < c["end"] and value not in state["handovers"]:
                        state["handovers"].append(value)
                state["cycles"][str(times["term"])] = times
                opened = snap.get("open")
                if opened is not None:
                    active = election_times(
                        {
                            "utime_since": opened["election_id"] - snap["parameters"][0],
                            "utime_until": opened["election_id"],
                        },
                        snap["parameters"],
                    )
                    if active["close"] != opened["elect_close"]:
                        raise ValueError("Elector close differs from ConfigParam 15")
                    state["cycles"][str(active["term"])] = active
                    if (
                        c["first_term"] <= active["term"] < c["end"]
                        and active["term"] not in state["handovers"]
                    ):
                        state["handovers"].append(active["term"])
                state.setdefault("results", {})
                state["cycles"].setdefault(
                    str(c["first_term"]),
                    election_times(
                        {
                            "utime_since": c["first_term"] - snap["parameters"][0],
                            "utime_until": c["first_term"],
                        },
                        snap["parameters"],
                    ),
                )
                if len(state["cycles"]) > MAX_EVENTS:
                    raise ValueError("cycle bound reached")
                atomic(root / "schedule.json", state)
                for key, cycle in state["cycles"].items():
                    sync_due = (
                        cycle["term"] == c["first_term"]
                        and cycle["sync"] <= now < cycle["close"]
                        and now - state["checks"].get("sync-" + key, 0) >= 300
                    )
                    if cycle["open"] + 300 <= now < cycle["close"] and (
                        now - state["checks"].get(key, 0) >= 300 or sync_due
                    ):
                        result = reader.participants()
                        if (
                            result["election_id"] != cycle["term"]
                            or result["elect_close"] != cycle["close"]
                        ):
                            raise ValueError("Elector window differs from ConfigParam 15/34")
                        atomic(root / f"participants-{key}.json", result)
                        if result["team_without_stake"]:
                            issue(c, f"team-{key}", f"election {key}: team pool has not staked")
                        else:
                            resolve(c, f"team-{key}")
                        if result["status"] != "OK" or result["flagged"]:
                            issue(
                                c,
                                f"participants-{key}",
                                f"election {key}: participant registry FLAG; inspect participants-{key}.json",
                            )
                        else:
                            resolve(c, f"participants-{key}")
                        state["checks"][key] = now
                        if sync_due:
                            if "sync-" + key not in state["checks"] and now - cycle["sync"] > 120:
                                issue(
                                    c,
                                    "late-first-sync",
                                    "first-election sync deadline was missed; current evidence is late",
                                )
                            state["checks"]["sync-" + key] = now
                            rows = reader.sync(result["participants"], now)
                            atomic(
                                root / "first-election-sync.json",
                                {"observed_at": now, "rows": rows},
                            )
                            atomic(
                                root / f"first-sync-{now}.json", {"observed_at": now, "rows": rows}
                            )
                            unavailable = sum(r["status"] != "SYNCED" for r in rows)
                            if not rows:
                                issue(
                                    c,
                                    "first-election-empty",
                                    "first election: no staked nodes; sync population UNKNOWN",
                                )
                            population = min(len(rows), snap["max_validators"])
                            if rows and halt_risk(min(unavailable, population), population):
                                issue(
                                    c,
                                    "first-term-risk",
                                    "first term at risk of halting: "
                                    f"{unavailable} unready candidates for at most {population} elected; staked nodes UNSYNCED or UNKNOWN; "
                                    "operator-reported heads are not independent live measurements",
                                )
                            elif rows:
                                resolve(c, "first-term-risk")
                    if now >= cycle["result"] and not state["results"].get(key, {}).get(
                        "installed"
                    ):
                        if f"result-{key}" not in state["checks"] and now - cycle["result"] > 120:
                            issue(
                                c,
                                f"late-result-{key}",
                                f"election {key}: missed close +15 min check; current observation is late",
                            )
                        installed = (snap["next"] or {}).get("utime_since") == cycle[
                            "term"
                        ] or snap["current"]["utime_since"] == cycle["term"]
                        if not installed:
                            issue(
                                c,
                                f"result-{key}",
                                f"election failed: no matching ConfigParam 36 "
                                f"at close +15 min for {key}; follow the stall procedure immediately",
                            )
                        else:
                            resolve(c, f"result-{key}")
                        state["results"][key] = {"installed": installed, "observed_at": now}
                        state["checks"][f"result-{key}"] = now
                state["last_block"] = snap["block"]
                atomic(root / "schedule.json", state)
                atomic(root / "monitor-failures.json", {"count": 0})
                resolve(c, "monitor")
            except Exception as exc:
                atomic(
                    root / "check-failure.json",
                    {"observed_at": now, "type": type(exc).__name__, "detail": str(exc)[:2000]},
                )
                count = record_monitor_failure(root, now)
                if count >= MONITOR_ALERT_AFTER:
                    issue(
                        c,
                        "monitor",
                        f"checks FAILED ({type(exc).__name__}) for {count} consecutive ticks; "
                        "team-node agreement, election and sync status UNKNOWN",
                    )
        delivered = flush_alerts(c, runner)
        alerts = read_json(root / "alerts.json", {})
        jobs = [read_json(p) for p in (root / "jobs").glob("*.json")]
        pending = sum(j["state"] in ("failed", "missed") for j in jobs)
        line = (
            f"{now} {'ALERT' if any(e.get('active', True) or not e['sent'] for e in alerts.values()) or pending else 'OK'} pending_samples={pending} "
            f"alerts={len(alerts)} alerts_delivered={delivered} block={state.get('last_block', {}).get('seqno', 'unknown')}\n"
        )
        atomic(root / "status.txt", line)
        print(line, end="")


def main(argv=None):
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--config", type=Path, required=True)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("dispatch")
    sub.add_parser("tick")
    sub.add_parser("sample").add_argument("instance")
    sub.add_parser("unit-failed").add_argument("unit")
    dry = sub.add_parser("dry-run")
    dry.add_argument("--live", action="store_true")
    dry.add_argument("--notify-test", action="store_true")
    args = p.parse_args(argv)
    try:
        os.umask(0o077)
        c = config(args.config)
        root = Path(c["state_dir"])
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if root.stat().st_uid != os.geteuid() or root.stat().st_mode & 0o077:
            raise ValueError("state directory must belong to this user and have mode 0700")
        (root / "jobs").mkdir(exist_ok=True, mode=0o700)
        os.environ["TOS_ROOT"] = c["tos_root"]
        if args.command != "unit-failed":
            bind_identity(c)
        if args.command == "dispatch":
            scheduler(c)
        elif args.command == "tick":
            tick(c)
        elif args.command == "sample":
            worker(c, args.instance)
        elif args.command == "unit-failed":
            if not re.fullmatch(r"tos-coordinator-[A-Za-z0-9@_.-]{1,180}", args.unit):
                raise ValueError("not a coordinator unit")
            issue(
                c, f"unit-{args.unit}-{int(time.time()) // 3600}", f"user unit FAILED: {args.unit}"
            )
            if not flush_alerts(c):
                return 1
        else:
            if args.notify_test and not args.live:
                raise ValueError("--notify-test requires --live")
            tool("check-handover.py").consensus_verifier()
            print(
                json.dumps(
                    {
                        "rpc": urls(c),
                        "first_term": c["first_term"],
                        "end": c["end"],
                        "samples": sample_due(c, [], int(time.time())),
                    },
                    sort_keys=True,
                )
            )
            if args.live:
                snapshot = Reader(c).snapshot(int(time.time()))
                print(json.dumps(snapshot, sort_keys=True))
                start = int(time.time())
                diagnostic = root / "dry-run" / str(start)
                collect(c, "scheduled", start, diagnostic, diagnostic / "ledger.jsonl")
                if args.notify_test:
                    issue(
                        c,
                        f"dry-run-{start}",
                        "DRY RUN: two-node 600-block collection and tally PASS",
                        incident=False,
                    )
                    if not flush_alerts(c):
                        return 1
        return 0
    except Exception as exc:
        print(
            f"coordinator monitor refused ({type(exc).__name__}): {str(exc)[:240]}",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
