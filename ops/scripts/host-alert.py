#!/usr/bin/python3
"""Check this host, its node and the chain, and report problems to a Discord channel.

  tos-host-alert                 run the checks once (from cron)
  tos-host-alert --set-webhook   ask for the webhook URL, store it, send a test
  tos-host-alert --test          send a test message
  tos-host-alert --print         run the checks and print, sending nothing

What to check is set in CONF/host.json:

  {"drives": 2,                          physical drives that must be visible (default 2);
                                         0 on a virtual machine: no drive health, no smartmontools
   "raid": true,                         false on a host without Linux RAID
   "units": ["tos-validator"],           services that must be active, besides UNITS
   "peers": {"backup node": "192.0.2.1"},   addresses that must answer a ping
   "chain": {"rpc": "http://127.0.0.1:8081",   this host's own node, read only
             "genesis_utime": 1798761600,      nothing is checked before it
             "zerostate": "<hex root hash>",   the network the node must be on
             "pool": "-1:<hex>",               must join every election
             "wallets": {"operator wallet": ["-1:<hex>", 15]}}}   lowest balance, TOS

"chain" must be there; null says that this host watches no chain. The chain part only
reads: it holds no key and sends no transaction. Install the program on two hosts: the
one that does not run the validator still reports when the validator's host is gone,
because blocks stop there too. Nothing can report its own silence: each host sends one
line a day, and a day without it means that host's alerts are not running.

A problem is sent when it first appears, again every 6 hours while it lasts, and
once when it clears. What could not be sent stays queued and is sent by a later run,
also when the problem is over by then. A check that cannot tell keeps its open problems.
When the state cannot be stored the problems are still sent, on every run. A halt
shorter than about 8 minutes can pass between two runs unseen. The webhook URL is a secret: it is kept in a root-only file and never printed.
"""

import argparse
import base64
import fcntl
import getpass
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

CONF = Path(os.environ.get("TOS_ALERT_CONF", "/etc/tos-alert"))
STATE = Path(os.environ.get("TOS_ALERT_STATE", "/var/lib/tos-host-alert"))
CLOCK = Path(__file__).resolve().parent / "check-clock.py"
UNITS = ("nftables", "ntpsec", "cron")
DRIVE_UNIT = "smartmontools"  # not needed where there is no drive health to read
MIN_FREE_PERCENT = 30
ELECTOR = "-1:" + "33" * 32
NANO = 10**9
MAX_BLOCK_AGE = 180  # seconds without a new masterchain block
# The election window is 24,576 s long; a pool still absent this long before it closes
# leaves time to act.
ELECTION_WARNING = 16200
RESULT_SECONDS = 600  # an election has its result this long after it closes
# SATA attributes whose raw value must stay 0: reallocated, pending, uncorrectable.
ATA_ERRORS = {5: "reallocated", 197: "pending", 198: "uncorrectable"}
REMIND_SECONDS = 6 * 3600
CHECK_SECONDS = 90  # a check that takes longer is reported and left behind
RUN_SECONDS = 280  # the whole run ends before cron starts the next one
MESSAGE_LIMIT = 1900
URL = re.compile(r"https://(?:\w+\.)?discord\.com/api/webhooks/\d+/[\w-]+")


def run(*argv, timeout=60):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, type(e).__name__


class Unknown(Exception):
    """The check cannot tell now: neither a new problem nor the end of an old one."""


def settings():
    value = json.loads((CONF / "host.json").read_text())
    if not isinstance(value, dict) or "chain" not in value:
        raise ValueError("host.json is not an object with the key chain")
    return value


def check_clock():
    code, out = run("python3", str(CLOCK), "--quiet", "--boot-grace", "900")
    return (
        {} if code == 0 else {"clock": "clock: " + (out.splitlines() or ["check failed"])[-1][:200]}
    )


def check_disk():
    bad = {}
    for path in ("/", "/var/lib/tos"):
        if Path(path).is_dir():
            d = shutil.disk_usage(path)
            free = 100 * d.free // d.total
            if free < MIN_FREE_PERCENT:
                bad["disk-" + path] = f"disk: {path} has {free}% free (limit {MIN_FREE_PERCENT}%)"
    return bad


def check_raid():
    if not settings().get("raid", True):
        return {}
    bad, arrays = {}, list(Path("/sys/block").glob("md*/md/degraded"))
    if not arrays:
        return {"raid": "RAID: no array state could be read"}
    for f in arrays:
        n = f.read_text().strip()
        if n != "0":
            name = f.parts[3]
            bad["raid-" + name] = f"RAID: {name} is degraded, {n} drive(s) missing"
    return bad


def drive_issues(j):
    """The problems in one `smartctl -j` report of an NVMe or a SATA drive."""
    issues = [] if j["smart_status"]["passed"] else ["health check failed"]
    if "nvme_smart_health_information_log" in j:
        log = j["nvme_smart_health_information_log"]
        if log["critical_warning"]:
            issues.append("critical warning")
        if log["media_errors"]:
            issues.append(f"{log['media_errors']} media errors")
        if log["percentage_used"] >= 80:
            issues.append(f"{log['percentage_used']}% worn")
        return issues
    for entry in j["ata_smart_attributes"]["table"]:
        if entry["id"] in ATA_ERRORS and entry["raw"]["value"]:
            issues.append(f"{entry['raw']['value']} {ATA_ERRORS[entry['id']]} sectors")
    return issues


def check_drives():
    bad, want = {}, settings().get("drives", 2)
    if want == 0:  # a virtual disk has no health data
        return {}
    drives = sorted([*Path("/dev").glob("nvme[0-9]"), *Path("/dev").glob("sd[a-z]")])
    if len(drives) < want:
        bad["drive-count"] = f"drives: {len(drives)} of {want} visible"
    for dev in drives:
        _, out = run("smartctl", "-j", "-H", "-A", str(dev))
        try:
            issues = drive_issues(json.loads(out))
        except (ValueError, KeyError, TypeError):
            issues = ["health data could not be read"]
        if issues:
            bad["drive-" + dev.name] = f"drive {dev.name}: " + ", ".join(issues)
    return bad


def check_units():
    bad = {}
    # Socket activation leaves the service inactive until the first login.
    if all(run("systemctl", "is-active", u)[1] != "active" for u in ("ssh.service", "ssh.socket")):
        bad["unit-ssh"] = "service ssh: neither the service nor its socket is active"
    conf = settings()
    drive_health = conf.get("drives", 2) != 0
    for u in (*UNITS, *([DRIVE_UNIT] if drive_health else []), *conf.get("units", [])):
        _, out = run("systemctl", "is-active", u)
        if out != "active":
            bad["unit-" + u] = f"service {u}: {out[:40]}"
    _, out = run("systemctl", "--failed", "--no-legend", "--plain")
    for line in out.splitlines():
        name = line.split()[0]
        if not drive_health and name in (f"{DRIVE_UNIT}.service", "smartd.service"):
            continue
        bad["failed-" + name] = f"service {name}: failed"
    return bad


def check_peers():
    bad = {}
    for name, address in settings().get("peers", {}).items():
        code, _ = run("ping", "-c", "4", "-W", "3", address)
        if code != 0:
            bad["peer-" + name] = f"{name}: does not answer a ping from here"
    return bad


def rpc(url, method, /, **params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    request = urllib.request.Request(
        url.rstrip("/") + "/jsonRPC", body, {"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as answer:
            value = json.loads(answer.read())
    except urllib.error.HTTPError as e:
        value = json.loads(e.read())
    if value.get("error") or "result" not in value:
        raise RuntimeError("the node refused the read")
    return value["result"]


def numbers(value, out):
    """Every number of a get-method result, in order."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        if len(value) == 2 and value[0] == "num":
            out.append(int(value[1], 0))
        else:
            for item in value:
                numbers(item, out)
    return out


def open_election(url):
    """The Elector's open election: id, close time, member pools; None when there is none."""
    answer = rpc(url, "runGetMethod", address=ELECTOR, method="participant_list_extended", stack=[])
    if answer.get("exit_code") != 0:
        raise RuntimeError("the Elector's participant list could not be read")
    # The node lists the top of the stack first: finished, failed, members, total stake,
    # lowest stake, close time, id.
    finished, failed, members, _, _, close, election = answer["stack"]
    election, close = int(election[1], 0), int(close[1], 0)
    if not election:
        return None
    flat = numbers(members, [])
    if len(flat) % 5:  # id, stake, factor, account, address
        raise RuntimeError("the Elector's participant list has an unknown form")
    return {
        "id": election,
        "close": close,
        "finished": int(finished[1], 0) != 0,
        "failed": int(failed[1], 0) != 0,
        "pools": {f"{pool:064x}" for pool in flat[::5]},
    }


def watched_chain(now):
    """host.json's chain part, or None while there is nothing to watch."""
    chain = settings()["chain"]
    return chain if chain and now >= chain.get("genesis_utime", 0) + MAX_BLOCK_AGE else None


def last_block(chain, now):
    """The seqno and the age of this host's last masterchain block."""
    info = rpc(chain["rpc"], "getMasterchainInfo")
    if "zerostate" in chain:
        found = base64.b64decode(info["init"]["root_hash"]).hex()
        if found != chain["zerostate"].lower():
            raise RuntimeError("the node is on another network")
    last = info["last"]
    block = {k: last[k] for k in ("workchain", "shard", "seqno")}
    return last["seqno"], int(now - int(rpc(chain["rpc"], "getBlockHeader", **block)["gen_utime"]))


def current_chain():
    """The chain part, when what the node says is fresh; check_chain reports the rest."""
    now = time.time()
    chain = watched_chain(now)
    if not chain:
        return None
    try:
        _, age = last_block(chain, now)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as e:
        raise Unknown from e
    if age > MAX_BLOCK_AGE:
        raise Unknown
    return chain


def check_chain():
    now = time.time()
    chain = watched_chain(now)
    if not chain:
        return {}
    try:
        seqno, age = last_block(chain, now)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as e:
        if type(e) is RuntimeError:  # our own words, not a detail of the same problem
            return {"chain": f"chain: {e}"}
        return {"chain": f"chain: this host's node gives no block ({type(e).__name__})"}
    if age > MAX_BLOCK_AGE:
        return {
            "chain": f"chain: no new block here for {age // 60} min (last {seqno}): "
            "the chain has stopped or this node is behind"
        }
    return {}


def check_election():
    """Our pool in the open election. Only its presence there ends a problem."""
    chain = current_chain()
    if not chain or "pool" not in chain:
        return {}
    election = open_election(chain["rpc"])
    if not election:
        raise Unknown
    left = election["close"] - time.time()
    if election["failed"] or (not election["finished"] and left < -RESULT_SECONDS):
        return {f"election-{election['id']}": f"election {election['id']}: closed without a result"}
    if chain["pool"].split(":")[1].lower() in election["pools"]:
        return {}
    if left >= ELECTION_WARNING:
        raise Unknown
    closed = election["finished"] or left <= 0
    when = "is closed" if closed else f"closes in {int(left // 60)} min"
    return {
        f"election-{election['id']}": f"election {election['id']}: our pool has no stake in it, "
        f"and it {when}"
    }


def check_wallets():
    chain, bad = current_chain(), {}
    for name, (address, lowest) in (chain or {}).get("wallets", {}).items():
        balance = int(rpc(chain["rpc"], "getAddressInformation", address=address)["balance"])
        if balance < lowest * NANO:
            bad["wallet-" + name] = f"{name}: {balance / NANO:.2f} TOS left (limit {lowest})"
    return bad


# The most urgent first: this is the order of the lines in a message.
CHECKS = (
    check_chain,
    check_election,
    check_wallets,
    check_units,
    check_peers,
    check_raid,
    check_drives,
    check_disk,
    check_clock,
)


def collect():
    """Run every check side by side: ({key: (check, text)}, checks that could not tell).

    One that fails or hangs is itself a problem and does not hold back the others.
    """
    results = {}

    def work(check):
        try:
            results[check.__name__] = check()
        except Unknown:
            results[check.__name__] = None
        except Exception as e:
            results[check.__name__] = type(e).__name__

    threads = [threading.Thread(target=work, args=(c,), daemon=True) for c in CHECKS]
    for t in threads:
        t.start()
    end = time.monotonic() + CHECK_SECONDS
    for t in threads:
        t.join(max(0, end - time.monotonic()))
    found, unknown = {}, set()
    for name in [c.__name__ for c in CHECKS]:
        result = results.get(name, "no answer in time")
        if isinstance(result, dict):
            found.update({key: (name, text) for key, text in result.items()})
            continue
        unknown.add(name)
        if result is not None:
            found["run-" + name] = ("", f"{name} could not run: {result}")
    return found, unknown


def send(text, urgent):
    try:
        url = (CONF / "webhook").read_text().strip()
    except OSError:
        return "no webhook is configured"
    if not URL.fullmatch(url):
        return "the stored webhook URL is not valid"
    body = {
        "content": (("@everyone " if urgent else "") + text),
        "allowed_mentions": {"parse": ["everyone"] if urgent else []},
    }
    req = urllib.request.Request(
        url + "?wait=true",
        json.dumps(body).encode(),
        {"Content-Type": "application/json", "User-Agent": "tos-host-alert/1"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return None if r.status in (200, 204) else f"HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}"
    except Exception as e:  # its text can hold the URL: never include it
        return type(e).__name__


def journal(text):
    run("logger", "-p", "user.err", "-t", "tos-host", text, timeout=5)


def load_state(path):
    """The open problems {key: {check, text, sent, over}} and the day of the last daily line."""
    try:
        state = json.loads(path.read_text())
        problems = {
            str(k): {
                "check": str(p["check"]),
                "text": str(p["text"]),
                "sent": float(p["sent"]),
                "over": bool(p["over"]),
            }
            for k, p in state["problems"].items()
        }
        return {"problems": problems, "day": int(state["day"])}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"problems": {}, "day": 0}


def save_state(path, state):
    """Store the state. A full or read-only disk must not keep the alerts from being sent."""
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state))
        tmp.replace(path)
        return True
    except OSError:
        return False


def situation(text):
    """The text without its figures and details: a change of it is news, not a reminder."""
    return re.sub(r"\(.*?\)|\d+", "", text)


def update(problems, found, unknown):
    """Merge one run's findings; a problem is over only when its own check says so."""
    for key, (check, text) in found.items():
        old = problems.get(key)
        same = old and not old["over"] and situation(old["text"]) == situation(text)
        sent = old["sent"] if same else 0.0
        problems[key] = {"check": check, "text": text, "sent": sent, "over": False}
    # While our pool is absent from one election, an earlier absence is not made good.
    held = {check for check, _ in found.values()} & {"check_election"}
    for key, problem in problems.items():
        if key not in found and problem["check"] not in unknown | held:
            problem["over"] = True


def messages(problems, now):
    """What to send now: (heading, urgent, [(key, line)]) with every message whole."""
    alerts, over = [], []
    for key, p in problems.items():
        text = p["text"][:300]
        if p["over"]:
            # One that nobody was told of still pages.
            (over if p["sent"] else alerts).append(
                (key, f"- {text}" if p["sent"] else f"- over by now, sent late: {text}")
            )
        elif now - p["sent"] >= REMIND_SECONDS:
            alerts.append((key, f"- still: {text}" if p["sent"] else f"- {text}"))
    for heading, urgent, lines in (("ALERT", True, alerts), ("RECOVERED", False, over)):
        part, size = [], 0
        for key, line in lines:
            if part and size + len(line) + 1 > MESSAGE_LIMIT - 200:
                yield heading, urgent, part
                part, size = [], 0
            part.append((key, line))
            size += len(line) + 1
        if part:
            yield heading, urgent, part


def cycle(store=save_state):
    """One run: check, then send what is new, due or over. Only what was sent is marked."""
    path, host = STATE / "state.json", socket.gethostname()
    state = load_state(path)
    problems = state["problems"]
    found, unknown = collect()
    new = [text for key, (_, text) in found.items() if key not in problems]
    update(problems, found, unknown)
    if not store(path, state):  # queued first: a crash while sending loses nothing
        text = "the alert state cannot be stored: every run repeats what it finds"
        problems["state"] = {"check": "", "text": text, "sent": 0.0, "over": False}
    now = time.time()
    for heading, urgent, lines in list(messages(problems, now)):
        error = send(f"{heading} {host}\n" + "\n".join(line for _, line in lines), urgent)
        if error:
            journal(f"{heading} not sent: {error}")
            continue
        for key, _ in lines:
            if problems[key]["over"]:
                del problems[key]
            else:
                problems[key]["sent"] = now
        store(path, state)
    day = int(now // 86400)
    if day != state["day"]:
        count = sum(not p["over"] for p in problems.values())
        error = send(f"DAILY {host}: alerts are running, {count} open problem(s)", False)
        if error:
            journal(f"daily line not sent: {error}")
        else:
            state["day"] = day
            store(path, state)
    for text in new[:20]:
        journal(text)


def locked_cycle():
    """One run at a time, ended by the kernel if it ever hangs."""
    signal.alarm(RUN_SECONDS)
    try:
        STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = open(STATE / "lock", "w")
    except OSError:  # the disk is the problem: report it without the lock
        cycle(store=lambda path, state: False)  # and never write what another run may hold
        return
    with lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            journal("the previous run has not ended; this one is skipped")
            return
        cycle()


def main():
    p = argparse.ArgumentParser()
    g = p.add_mutually_exclusive_group()
    for flag in ("--set-webhook", "--test", "--print"):
        g.add_argument(flag, action="store_true")
    a = p.parse_args()
    if a.print:
        found, unknown = collect()
        print("\n".join(text for _, text in found.values()) or "no problem found")
        if unknown:
            print("could not tell: " + ", ".join(sorted(unknown)))
        return 0
    if a.set_webhook:
        url = getpass.getpass("Discord webhook URL (hidden): ").strip()
        if not URL.fullmatch(url):
            print("That is not a Discord webhook URL. Nothing was saved.")
            return 1
        CONF.mkdir(mode=0o700, parents=True, exist_ok=True)
        (CONF / "webhook.tmp").unlink(missing_ok=True)
        fd = os.open(CONF / "webhook.tmp", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(url)
        os.replace(CONF / "webhook.tmp", CONF / "webhook")
    if a.set_webhook or a.test:
        error = send(
            f"TEST {socket.gethostname()}: alerts from this host reach this channel.", True
        )
        print(
            f"Test message failed: {error}"
            if error
            else "Test message sent. Check the Discord channel."
        )
        return 1 if error else 0
    locked_cycle()
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)  # a check left behind must not keep the process alive
