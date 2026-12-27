#!/usr/bin/python3
"""Check this host, its node and the chain, and report problems to a Discord channel.

  tos-host-alert                 run the checks once (from cron)
  tos-host-alert --set-webhook   ask for the webhook URL, store it, send a test
  tos-host-alert --test          send a test message
  tos-host-alert --print         run the checks and print, sending nothing

What to check beyond the host itself is set in CONF/host.json (all keys optional):

  {"clock_script": "/opt/tos/scripts/check-clock.py",
   "drives": 2,                          physical drives that must be visible
   "units": ["tos-validator"],           services that must be active, besides UNITS
   "peers": {"backup node": "192.0.2.1"},   addresses that must answer a ping
   "chain": {"rpc": "http://127.0.0.1:8081",   this host's own node, read only
             "genesis_utime": 1798761600,      nothing is checked before it
             "pool": "-1:<hex>",               must join every election
             "wallets": {"operator wallet": ["-1:<hex>", 15]}}}   lowest balance, TOS

The chain part only reads: it holds no key and sends no transaction. Install it on
two hosts: the one that does not run the validator still reports when the validator's
host is gone, because blocks stop there too.

A problem is sent when it first appears, again every 6 hours while it lasts, and
once when it clears. A message that could not be sent is tried again on the next
run. The webhook URL is a secret: it is kept in a root-only file and never printed.
"""

import argparse
import getpass
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

CONF = Path(os.environ.get("TOS_ALERT_CONF", "/etc/tos-alert"))
STATE = Path(os.environ.get("TOS_ALERT_STATE", "/var/lib/tos-alert"))
CLOCK = "/opt/tos/scripts/check-clock.py"
UNITS = ("ssh", "nftables", "ntpsec", "smartmontools", "cron")
MIN_FREE_PERCENT = 30
ELECTOR = "-1:" + "33" * 32
NANO = 10**9
MAX_BLOCK_AGE = 180  # seconds without a new masterchain block
# The election window is 24,576 s long; a pool still absent this long before it closes
# leaves time to act.
ELECTION_WARNING = 16200
# SATA attributes whose raw value must stay 0: reallocated, pending, uncorrectable.
ATA_ERRORS = {5: "reallocated", 197: "pending", 198: "uncorrectable"}
REMIND_SECONDS = 6 * 3600
URL = re.compile(r"https://(?:\w+\.)?discord\.com/api/webhooks/\d+/[\w-]+")


def run(*argv):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=60)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, type(e).__name__


def settings():
    """host.json, or {} when there is none. A file that cannot be used is an error."""
    try:
        text = (CONF / "host.json").read_text()
    except FileNotFoundError:
        return {}
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("host.json is not an object")
    return value


def check_clock():
    code, out = run(
        "python3", settings().get("clock_script", CLOCK), "--quiet", "--boot-grace", "900"
    )
    return (
        {} if code == 0 else {"clock": "clock: " + (out.splitlines() or ["check failed"])[-1][:200]}
    )


def check_disk():
    d = shutil.disk_usage("/")
    free = 100 * d.free // d.total
    return (
        {}
        if free >= MIN_FREE_PERCENT
        else {"disk": f"disk: / has {free}% free (limit {MIN_FREE_PERCENT}%)"}
    )


def check_raid():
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
    for u in (*UNITS, *settings().get("units", [])):
        _, out = run("systemctl", "is-active", u)
        if out != "active":
            bad["unit-" + u] = f"service {u}: {out[:40]}"
    _, out = run("systemctl", "--failed", "--no-legend", "--plain")
    for line in out.splitlines():
        name = line.split()[0]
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
    finished, _, members, _, _, close, election = answer["stack"]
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
        "pools": {f"{pool:064x}" for pool in flat[::5]},
    }


def check_chain(now=None):
    chain = settings().get("chain")
    now = time.time() if now is None else now
    if not chain or now < chain.get("genesis_utime", 0) + MAX_BLOCK_AGE:
        return {}
    url, bad = chain["rpc"], {}
    try:
        last = rpc(url, "getMasterchainInfo")["last"]
        block = {k: last[k] for k in ("workchain", "shard", "seqno")}
        age = int(now - int(rpc(url, "getBlockHeader", **block)["gen_utime"]))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as e:
        return {"chain-node": f"chain: this host's node gives no block ({type(e).__name__})"}
    if age > MAX_BLOCK_AGE:
        # Every other reading would be as old as the block: report only this.
        return {"chain-halt": f"chain: no new block for {age // 60} min (last {last['seqno']})"}
    if "pool" in chain:
        election = open_election(url)
        left = election["close"] - now if election else 0
        absent = election and chain["pool"].split(":")[1].lower() not in election["pools"]
        if absent and not election["finished"] and left < ELECTION_WARNING:
            when = f"closes in {int(left // 60)} min" if left > 0 else "is closed"
            bad[f"election-{election['id']}"] = (
                f"election {election['id']}: our pool has no stake in it, and it {when}"
            )
    for name, (address, lowest) in chain.get("wallets", {}).items():
        balance = int(rpc(url, "getAddressInformation", address=address)["balance"])
        if balance < lowest * NANO:
            bad["wallet-" + name] = f"{name}: {balance / NANO:.2f} TOS left (limit {lowest})"
    return bad


CHECKS = (
    check_clock,
    check_disk,
    check_raid,
    check_drives,
    check_units,
    check_peers,
    check_chain,
)


def collect():
    found = {}
    for check in CHECKS:
        try:
            found.update(check())
        except Exception as e:  # a broken check must be reported, not hide the others
            found[check.__name__] = f"{check.__name__} could not run: {type(e).__name__}"
    return found


def send(text, urgent):
    try:
        url = (CONF / "webhook").read_text().strip()
    except OSError:
        return "no webhook is configured"
    if not URL.fullmatch(url) and "TOS_ALERT_CONF" not in os.environ:
        return "the stored webhook URL is not valid"
    body = {
        "content": (("@everyone " if urgent else "") + text)[:1900],
        "allowed_mentions": {"parse": ["everyone"] if urgent else []},
    }
    req = urllib.request.Request(
        url,
        json.dumps(body).encode(),
        {"Content-Type": "application/json", "User-Agent": "tos-host-alert/1"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return None if r.status in (200, 204) else f"HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}"
    except (OSError, ValueError) as e:  # never include the exception text: it can hold the URL
        return type(e).__name__


def journal(text):
    run("logger", "-p", "user.err", "-t", "tos-host", text)


def plan(found, known, now):
    """Split into (new, reminders, cleared) keys."""
    new = [k for k in found if k not in known]
    due = [k for k in found if k in known and now - known[k]["sent"] >= REMIND_SECONDS]
    return new, due, [k for k in known if k not in found]


def cycle():
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = STATE / "state.json"
    try:
        known = json.loads(path.read_text())
    except (OSError, ValueError):
        known = {}
    found, now, host = collect(), time.time(), socket.gethostname()
    new, due, cleared = plan(found, known, now)
    for k in new:
        journal(found[k])
    if new or due:
        lines = [f"- {found[k]}" for k in new] + [f"- still: {found[k]}" for k in due]
        error = send(f"ALERT {host}\n" + "\n".join(lines), True)
        if error:
            journal(f"alert not sent: {error}")
        else:
            for k in new + due:
                known[k] = {"sent": now, "text": found[k]}
    if cleared:
        error = send(
            f"RECOVERED {host}\n" + "\n".join(f"- {known[k]['text']}" for k in cleared), False
        )
        if error:
            journal(f"recovery not sent: {error}")
        else:
            for k in cleared:
                del known[k]
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(known))
    tmp.replace(path)


def main():
    p = argparse.ArgumentParser()
    g = p.add_mutually_exclusive_group()
    for flag in ("--set-webhook", "--test", "--print"):
        g.add_argument(flag, action="store_true")
    a = p.parse_args()
    if a.print:
        print("\n".join(collect().values()) or "all checks passed")
        return 0
    if a.set_webhook:
        url = getpass.getpass("Discord webhook URL (hidden): ").strip()
        if not URL.fullmatch(url):
            print("That is not a Discord webhook URL. Nothing was saved.")
            return 1
        CONF.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(CONF / "webhook.tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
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
    cycle()
    return 0


if __name__ == "__main__":
    sys.exit(main())
