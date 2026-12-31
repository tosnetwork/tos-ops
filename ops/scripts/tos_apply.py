"""The application package for the public testnet: one file per applicant.

Written for you, the applicant: what `testnet-operator.py apply` asks, what it
detects, what goes into the file, what never does, and how both are enforced.
The coordinator's side (`testnet-coordinator.py intake-apply`) reads the same
file list from this module.

  mkdir -p ~/tos-apply
  sudo python3 ~/tos-ops/testnet/scripts/testnet-operator.py apply --out-dir ~/tos-apply

  (--out-dir must exist and lie outside the tos-ops checkout: the package holds
  your answers, so the tool refuses a directory inside the checkout.)

WHAT IT DOES, STEP BY STEP
  1. Asks the questions it cannot detect (below), in English, and asks again on
     an answer it cannot accept; --answers FILE.json answers them from a file.
  2. Reads this host's facts with the preflight's own read-only facts script
     (preflight.py FACTS_SCRIPT): OS, architecture, CPUs, memory, free disk on
     /var/lib, CPU flags, NTP, firewall and ports. Nothing is changed or installed.
  3. Reads whether the disk under /var/lib reports itself rotational (lsblk).
  4. Judges those facts with the preflight's validator floors (pre-build: the
     sha256-backend line is a WARN until you build) and removes every IPv4
     address from the result.
  5. Scans every file for private material and refuses to package on a hit.
  6. Writes apply-<discord handle>.tar (fixed order, time stamps and owners, so it is
     reproducible apart from live measurements such as free disk and the NTP
     offset) and prints its sha256.

WHAT IT ASKS (answers.json)
  discord_handle        your Discord handle: how the coordinator reaches you
  operator_label        the public label of your validator record (lower-case
                        letters, digits, dashes); it is published in the genesis
                        records, so do not use your real name unless you want to
  entity                individual or organization, and the organization's name:
                        one seat per individual or organization
  time_zone             your time zone (e.g. Europe/Berlin or UTC+02:00): to
                        reach you at sensible hours
  available_dec1_4      y/n: you can prepare the host during December 1-4
  available_launch      y/n: you are reachable at genesis and in the first
                        election window
  independent           y/n: you are not a team member or contractor, and this
                        is your only registration
  read_terms            y/n: you have read the invitation and the draft reward
                        terms (the tool will not package "n")

WHAT IS COLLECTED, AND WHY (the complete list: APPLY_FILES below)
  manifest.json         package format, your operator label, the network, and the
                        SHA-256 and size of every other file
  answers.json          your answers above
  host.json             detected hardware: OS and version, architecture, vCPU
                        count, CPU model, RAM (GB) and OS-visible memory (GiB),
                        disk rotational flag and type, free disk on /var/lib
                        (GiB, rounded as the preflight rounds it), public IPv4:
                        yes (on an interface), forwarding or no (your answer
                        when none is on an interface), or unknown, never the
                        address; the CPU's SHA-256 flags and whether they are
                        all present, and a host fingerprint (a SHA-256 of
                        /etc/machine-id with a fixed prefix: the coordinator
                        sees when two applications share a machine id, without
                        the id itself; cloned images can share one, so it is
                        only a hint for the coordinator and never shown to
                        anyone else)
  preflight.json        the pre-build preflight result: PASS/WARN/FAIL and its
                        detail per check, with every IPv4 address removed
  These decide your seat: the hardware requirement first, then the time the
  coordinator received your package. Memory is judged by what the OS sees (at
  least 11 GiB visible), because a host cannot read its provisioned amount:
  a 12 GB plan typically shows about 11.1 GiB.

WHAT IS NEVER COLLECTED
  No IP address, no wallet, no key of any kind, no mnemonic or seed phrase, no
  consensus seed, no vault file or credential, no password, no shell history,
  no environment variables, no other file from your host, and no real name,
  e-mail address or ID document. How this is enforced:
    - an allowlist: only the four files above are ever written into the tar, and
      the coordinator's intake refuses any other name, a directory or a link;
    - the same private-material scan as the December 3 bundle (secret words,
      PEM private keys, a seed-phrase-like run of words), plus a refusal of
      any dotted IPv4 address anywhere in the package. The scan is a
      best-effort safety net over free text, not a proof: the allowlist and
      the fixed file contents are the real guarantee, and your own look at
      the tar is the last check;
    - you can inspect the tar before sending it:
        tar -tvf apply-<discord handle>.tar                 # list the files
        tar -xOf apply-<discord handle>.tar host.json       # print one file

WHAT YOU SEE, AND WHAT THE COORDINATOR SEES
  On your screen:
    apply-<discord handle>.tar  sha256=<64 hex>
    contents: manifest.json, answers.json, host.json, preflight.json
    detected: Ubuntu 24.04 x86_64, 8 vCPUs, 15.6 GB RAM (14.5 GiB visible),
      ssd, 212 GiB free, public IPv4 yes, SHA-256 acceleration yes
    inspect it with: tar -tvf apply-<discord handle>.tar; tar -xOf apply-<discord handle>.tar host.json
    send apply-<discord handle>.tar and this sha256 privately to your coordinator
  The coordinator's intake prints the seats, the waiting list and the
  ineligible applications with every failed item, and writes one notification
  per applicant (seat confirmed with your node name and pool owner address,
  standby seat with the same values and what a standby host runs, waiting list
  position beyond the standby cap, or not eligible with the reasons).

WHERE IT GOES
  Send the tar and its sha256 privately to your coordinator by Discord direct
  message before 2026-12-01 23:59 UTC. It holds no secret and no address.
"""

from __future__ import annotations

import hashlib
import ipaddress
import math
import re
import zoneinfo
from typing import Any, Callable

import testnet_bundle as tb
import testnet_lib as lib

FORMAT = "tos-testnet.application.v1"
KIND = "application"
MANIFEST = "manifest.json"
ANSWERS = "answers.json"
HOST = "host.json"
PREFLIGHT = "preflight.json"
# The allowlist; the module docstring lists the same files and a test keeps them equal.
APPLY_FILES = (MANIFEST, ANSWERS, HOST, PREFLIGHT)

FINGERPRINT_PREFIX = b"tos-testnet-apply-v1:"
IPV4_TEXT = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
LABEL = re.compile(r"[a-z0-9][a-z0-9-]{1,30}")
DISCORD = re.compile(r"[A-Za-z0-9_.]{2,32}(#\d{4})?")
ORG_NAME = re.compile(r"[^\x00-\x1f\x7f]{2,80}")
UTC_OFFSET = re.compile(r"UTC[+-](0\d|1[0-4]):[0-5]\d|UTC")
SHA_FLAGS = {
    "x86_64": ("sha_ni", "ssse3", "sse4_1", "sse4_2"),
    "aarch64": ("aes", "pmull", "sha1", "sha2"),
}
YES_NO = {"y": True, "yes": True, "n": False, "no": False}


class Question:
    def __init__(self, key: str, prompt: str, check: Callable[[str], Any], when=None):
        self.key, self.prompt, self.check, self.when = key, prompt, check, when


def _label(text: str) -> str:
    if not LABEL.fullmatch(text):
        raise ValueError(
            "2-31 lower-case letters, digits or dashes, starting with a letter or digit"
        )
    return text


def _discord(text: str) -> str:
    text = text.lstrip("@")
    if not DISCORD.fullmatch(text):
        raise ValueError("a Discord handle: 2-32 letters, digits, dots or underscores")
    return text


def _entity(text: str) -> str:
    value = text.lower()
    if value not in ("individual", "organization"):
        raise ValueError("answer individual or organization")
    return value


def _org(text: str) -> str:
    if not ORG_NAME.fullmatch(text):
        raise ValueError("the organization's name, 2-80 characters")
    return text


def _zone(text: str) -> str:
    if UTC_OFFSET.fullmatch(text):
        return text
    try:
        zoneinfo.ZoneInfo(text)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("a time zone such as Asia/Tokyo, or UTC+09:00") from exc
    return text


def yes_no(text: str) -> bool:
    value = YES_NO.get(text.strip().lower())
    if value is None:
        raise ValueError("answer y or n")
    return value


def _read_terms(text: str) -> bool:
    if not yes_no(text):
        raise ValueError(
            "please read the invitation (ANNOUNCEMENT-20261205.md) and the draft reward terms "
            "(VALIDATOR-REWARD-TERMS.md) first, then answer y"
        )
    return True


QUESTIONS = (
    Question("discord_handle", "Your Discord handle", _discord),
    Question(
        "operator_label",
        "Operator label for your public validator record (lower-case letters, digits, dashes)",
        _label,
    ),
    Question("entity", "Are you applying as an individual or an organization?", _entity),
    Question(
        "organization",
        "The organization's name",
        _org,
        when=lambda answers: answers.get("entity") == "organization",
    ),
    Question("time_zone", "Your time zone (e.g. Europe/Berlin or UTC+02:00)", _zone),
    Question(
        "available_dec1_4", "Can you prepare and build the host during December 1-4? (y/n)", yes_no
    ),
    Question(
        "available_launch",
        "Will you be reachable at genesis (2026-12-05 00:00 UTC) and in the first election "
        "window (12:00-22:00 UTC that day)? (y/n)",
        yes_no,
    ),
    Question(
        "independent",
        "Do you declare that you are not a TOS team member or contractor, and that this is the "
        "only registration of your person or organization? (y/n)",
        yes_no,
    ),
    Question(
        "read_terms",
        "Have you read the invitation and the draft reward terms? (y/n)",
        _read_terms,
    ),
)
ANSWER_KEYS = tuple(q.key for q in QUESTIONS)


def ask(ask_line: Callable[[str], str], say: Callable[[str], None]) -> dict:
    """The interactive Q&A: every question is asked again until its answer is accepted."""
    answers: dict = {}
    for q in QUESTIONS:
        if q.when and not q.when(answers):
            continue
        while True:
            text = ask_line(f"{q.prompt}: ").strip()
            try:
                answers[q.key] = q.check(text)
                break
            except ValueError as exc:
                say(f"  not accepted: {exc}")
    return answers


def check_answers(raw: Any) -> dict:
    """Answers from a file, held to the same checks as the interactive ones."""
    if not isinstance(raw, dict):
        raise lib.TestnetError("the answers file is a JSON object")
    answers: dict = {}
    for q in QUESTIONS:
        if q.when and not q.when(answers):
            if q.key in raw:
                raise lib.TestnetError(f"answers: {q.key} applies only to an organization")
            continue
        if q.key not in raw:
            raise lib.TestnetError(f"answers: {q.key} is missing")
        value = raw[q.key]
        text = ("y" if value else "n") if isinstance(value, bool) else str(value)
        try:
            answers[q.key] = q.check(text)
        except ValueError as exc:
            raise lib.TestnetError(f"answers: {q.key}: {exc}") from exc
    extra = sorted(set(raw) - set(ANSWER_KEYS))
    if extra:
        raise lib.TestnetError(f"answers: unexpected keys {extra}")
    return answers


def number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def detect_host(facts: dict[str, str], rotational: str, machine_id: bytes, nat_answer=None) -> dict:
    """The hardware facts of host.json, from the preflight facts. No address is kept."""
    arch = facts.get("arch", "")
    flags = set(facts.get("cpu_flags", "").split())
    wanted = SHA_FLAGS.get(arch, ())
    mem_kib = number(facts.get("mem_kib")) or 0
    disk_kib = number(facts.get("disk_free_kib")) or 0
    public = []
    for text in facts.get("ipv4", "").split():
        try:
            public.append(ipaddress.IPv4Address(text).is_global)
        except ValueError:
            continue
    if any(public):
        ipv4 = "yes"
    elif nat_answer is None:
        ipv4 = "unknown"
    else:
        ipv4 = "forwarding" if nat_answer else "no"
    rota = rotational.split()
    if rota and all(r == "0" for r in rota):
        disk_type = "ssd"
    else:
        # Virtual disks often report themselves rotational even on SSD storage, so a
        # rotational flag is left for the preflight to confirm, not counted as a hard disk.
        disk_type = "unknown"
    return {
        "os": f"{facts.get('os_id', '')} {facts.get('os_version', '')}".strip(),
        "arch": arch,
        "vcpus": int(number(facts.get("cpus")) or 0),
        "cpu_model": facts.get("cpu_model", ""),
        # Usable memory from /proc/meminfo, not the provisioned amount (a 12 GB plan
        # reads about 11.9 here). The application path judges memory only by
        # ram_visible_gib: testnet-coordinator.py application_rows overrides the
        # provisioned-RAM column it hands seat-selection.py.
        "ram_gb": round(mem_kib * 1024 / 1e9, 1),
        # Truncated, never rounded up: 10.96 GiB must not read 11.0 and pass the
        # 11 GiB floor the unrounded Dec 3 preflight then fails.
        "ram_visible_gib": math.floor(mem_kib / 2**20 * 10) / 10,
        "disk_rotational": "1" in rota if rota else None,
        "disk_type": disk_type,
        # Rounded as the preflight's disk line rounds it, so the two always agree.
        "disk_free_gib": int(f"{disk_kib / 2**20:.0f}"),
        "public_ipv4": ipv4,
        "sha256_flags": sorted(f for f in wanted if f in flags),
        "sha256_accel": bool(wanted) and all(f in flags for f in wanted),
        "host_fingerprint": hashlib.sha256(FINGERPRINT_PREFIX + machine_id.strip()).hexdigest(),
    }


def redact(text: str) -> str:
    return IPV4_TEXT.sub("<ipv4>", text)


def preflight_summary(results: list) -> list[dict]:
    """The pre-build preflight result, without the address check and with addresses removed."""
    return [
        {"check": r.check, "status": r.status, "detail": redact(r.detail)}
        for r in results
        if r.check != "address"
    ]


def scan_application(files: dict[str, bytes]) -> None:
    tb.scan_private(files)
    for name, data in sorted(files.items()):
        if IPV4_TEXT.search(data.decode("utf-8", "replace")):
            raise tb.BundleRefused(
                f"{name} contains an IPv4 address; an application holds none. Nothing was packaged"
            )


def pack(answers: dict, host: dict, preflight: list[dict], network: str) -> bytes:
    files = {
        ANSWERS: tb.json_bytes(answers),
        HOST: tb.json_bytes(host),
        PREFLIGHT: tb.json_bytes(preflight),
    }
    files[MANIFEST] = tb.json_bytes(
        {
            "format": FORMAT,
            "kind": KIND,
            "operator_label": answers["operator_label"],
            "network": network,
            "files": {
                name: {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
                for name, data in sorted(files.items())
            },
        }
    )
    scan_application(files)
    return tb.pack_files(APPLY_FILES, files)


PUBLIC_IPV4_VALUES = ("yes", "no", "forwarding", "unknown")
DISK_TYPES = ("ssd", "unknown")
NUMBER = (int, float)
# host.json: exactly these keys, each of these types (bool is checked apart from int).
HOST_SCHEMA = {
    "os": str,
    "arch": str,
    "vcpus": int,
    "cpu_model": str,
    "ram_gb": NUMBER,
    "ram_visible_gib": NUMBER,
    "disk_rotational": (bool, type(None)),
    "disk_type": str,
    "disk_free_gib": int,
    "public_ipv4": str,
    "sha256_flags": list,
    "sha256_accel": bool,
    "host_fingerprint": str,
}
PREFLIGHT_STATUSES = ("PASS", "WARN", "WAIVED", "FAIL")


def check_host(host: Any) -> dict:
    """host.json held to its exact keys, types and values."""
    if not isinstance(host, dict) or sorted(host) != sorted(HOST_SCHEMA):
        raise tb.BundleRefused(f"{HOST} must hold exactly the keys {sorted(HOST_SCHEMA)}")
    for key, kind in HOST_SCHEMA.items():
        value = host[key]
        boolean = isinstance(value, bool)
        if not isinstance(value, kind) or (boolean and kind in (int, NUMBER)):
            raise tb.BundleRefused(f"{HOST}: {key} has the wrong type")
    if host["public_ipv4"] not in PUBLIC_IPV4_VALUES or host["disk_type"] not in DISK_TYPES:
        raise tb.BundleRefused(f"{HOST}: public_ipv4 or disk_type has an unknown value")
    if not all(isinstance(f, str) for f in host["sha256_flags"]):
        raise tb.BundleRefused(f"{HOST}: sha256_flags must be a list of strings")
    if not tb.HEX64.fullmatch(host["host_fingerprint"]):
        raise tb.BundleRefused(f"{HOST}: host_fingerprint must be 64 lower-case hex digits")
    if host["vcpus"] < 0 or host["disk_free_gib"] < 0 or host["ram_gb"] < 0:
        raise tb.BundleRefused(f"{HOST}: a negative amount")
    return host


def check_preflight(results: Any) -> list:
    """preflight.json: a list of {check, status, detail} strings."""
    if not isinstance(results, list):
        raise tb.BundleRefused(f"{PREFLIGHT} must be a list")
    for r in results:
        if (
            not isinstance(r, dict)
            or sorted(r) != ["check", "detail", "status"]
            or not all(isinstance(v, str) for v in r.values())
            or r["status"] not in PREFLIGHT_STATUSES
        ):
            raise tb.BundleRefused(f"{PREFLIGHT}: each entry is {{check, status, detail}} strings")
    return results


def unpack(data: bytes, network: str | None = None) -> dict[str, Any]:
    """Read an application package in memory; refuse anything outside the allowlist or schema."""
    files = tb.read_tar(data)
    extra = sorted(set(files) - set(APPLY_FILES))
    missing = sorted(set(APPLY_FILES) - set(files))
    if extra or missing:
        raise tb.BundleRefused(
            f"an application holds exactly {list(APPLY_FILES)}; unexpected {extra}, missing {missing}"
        )
    meta = tb.load_json(files[MANIFEST], MANIFEST)
    if not isinstance(meta, dict) or meta.get("format") != FORMAT or meta.get("kind") != KIND:
        raise tb.BundleRefused(f"{MANIFEST} is not a {FORMAT} manifest")
    if network is not None and meta.get("network") != network:
        raise tb.BundleRefused(f"{MANIFEST} is for network {meta.get('network')!r}, not {network}")
    tb.check_manifest_files(meta, files)
    scan_application(files)
    parsed = {name: tb.load_json(files[name], name) for name in APPLY_FILES}
    try:
        parsed[ANSWERS] = check_answers(parsed[ANSWERS])
    except lib.TestnetError as exc:
        raise tb.BundleRefused(str(exc)) from exc
    parsed[HOST] = check_host(parsed[HOST])
    parsed[PREFLIGHT] = check_preflight(parsed[PREFLIGHT])
    if meta.get("operator_label") != parsed[ANSWERS]["operator_label"]:
        raise tb.BundleRefused("the manifest and answers.json name different operator labels")
    return parsed


SEAT_CONFIRM_BY = "2026-12-02 18:00 UTC"
BUNDLE_BY = "2026-12-03 12:00 UTC"
FINAL_ON = "2026-12-04, after the final ceremony revision and the genesis files are sent"
GENESIS = "2026-12-05 00:00 UTC"
# The last time a vacated seat or standby seat is refilled.
VACANCY_BY = "2026-12-03 12:00 UTC"
FIRST_ELECTION = "2026-12-05 12:00 to 22:00 UTC"
NOBODY_ASKS = "Nobody will ever ask you for a key, a seed, a password or a payment."
ONE_SEAT_NOTICE = """One person or organization may hold only one seat under
VALIDATOR-REWARD-TERMS.md ("Eligibility"); seats found to share an operator
are judged under those terms, and bundle intake (`testnet-coordinator.py intake`)
already refuses a shared operator wallet, pool, ADNL id, consensus key or public IPv4."""
FULL_COMMIT = re.compile(r"[0-9a-f]{40}")


def build_revisions(tos_commit: str, ops_commit: str) -> str:
    """The block a seat or standby notice carries: the exact tos and tos-ops commits
    to build (APPLY.md promises them with the seat notification). Refuses anything
    but two full 40-character lower-case commits."""
    for flag, value in (("--tos-commit", tos_commit), ("--ops-commit", ops_commit)):
        if not FULL_COMMIT.fullmatch(str(value or "")):
            raise lib.TestnetError(f"{flag} must be a full 40-character commit, not {value!r}")
    return (
        "Build exactly these revisions (OPERATOR.md section 3):\n"
        f"  tos      {tos_commit}\n"
        f"  tos-ops  {ops_commit}"
    )


def file_name(name: str) -> str:
    """A file name for a handle that no other handle can share: the readable part,
    sanitized, then a short hash of the exact handle (alice#1234 and alice_1234
    sanitize alike but hash apart)."""
    readable = re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("_.") or "applicant"
    return f"{readable[:40]}-{hashlib.sha256(name.encode()).hexdigest()[:8]}"


def forwarding_notice(entry: dict, node: str, standby: bool = False) -> str:
    """Only the applicant's filed forwarding answer adds an ingress-proof block."""
    if entry.get("public_ipv4") != "forwarding":
        return ""
    return "\n\n" + tb.forwarding_instructions(node, standby)


def seat_notice(
    seat: dict, node: str, label: str, owner: str, coordinator: str, revisions: str
) -> str:
    """A validator seat: the values, the revisions to build (build_revisions), the
    deadlines. Without the confirmation the seat goes to standby #1."""
    items = list(seat.get("confirm") or []) + list(seat.get("notes") or [])
    confirm = "\n".join(f" - {item}" for item in items) or " - none"
    return f"""Subject: TOS public testnet (December 5, 2026): your validator seat is confirmed

Hello {seat["name"]},

Thank you for applying. Your application package meets the hardware requirement,
and you have external validator seat {seat.get("seat", "<n>")} of 20. Seats were
assigned by the published rule: hardware first, then the time your package reached
us (your latest one before the deadline, if you sent more than one).

This test checks real decentralization: the team runs one validator with the same
stake and weight as yours, so the network moves only while two thirds of the
elected validators are online. Please keep your node up and tell us before any
planned downtime.

{ONE_SEAT_NOTICE}

Please reply by {SEAT_CONFIRM_BY} with one line, "I confirm seat {node} and that I operate no other seat in this test", to confirm
that you take the seat and can be reachable at genesis, {GENESIS}, and in the
first election window, {FIRST_ELECTION}. Without it the seat goes to the first
standby seat in order (or to the waiting list if no standby seat is left).

Your values (keep this message; the bundle needs them):
  node name:          {node}
  operator label:     {label}
  pool owner address: {owner}

{revisions}

The pool owner address is public; your staking pool is derived on your own host
from it and your operator wallet. Items to confirm with the preflight:
{confirm}{forwarding_notice(seat, node)}

Then, after the build, send ONE file by {BUNDLE_BY}: bundle-{node}.tar from
`testnet-operator.py bundle` (OPERATOR.md, "The one-file submission"). On
{FINAL_ON}, send bundle-{node}-final.tar from `bundle --final`.

Your coordinator is {coordinator}. Send everything to them privately by Discord
direct message. {NOBODY_ASKS}
"""


def waiting_notice(entry: dict, coordinator: str) -> str:
    """The overflow list: qualified, without a seat or a standby seat. Says why
    (every standby seat taken, or less free disk than a standby seat needs) and the
    order vacancies follow."""
    if entry.get("standby_eligible", True):
        why = "and every standby seat went to applicants before you"
    else:
        why = "and a standby seat needs at least 320 GiB free, more than your application\nstated"
    return f"""Subject: TOS public testnet (December 5, 2026): you are on the waiting list, position {entry.get("position", "<p>")}

Hello {entry["name"]},

Thank you for applying. Your application package meets the hardware requirement,
but all 20 external validator seats went to qualified applicants whose packages
reached us earlier, {why}. You are number
{entry.get("position", "<p>")} on the waiting list.

A vacated validator seat goes first to the standby seats, in order. A standby
seat freed that way, or vacated, goes to the first applicant on this list whose
application stated at least 320 GiB free; once no standby seat is left, a
vacated validator seat goes to the first applicant on this list, then the next.
Seats can be offered until 2026-12-03 12:00 UTC; if we offer you one you will have
a few hours to accept, and you then follow the same steps with less time. Please
keep your VPS available until then.

Your coordinator is {coordinator}. {NOBODY_ASKS}
"""


def standby_notice(
    entry: dict,
    node: str,
    label: str,
    owner: str,
    coordinator: str,
    profile: dict,
    revisions: str,
) -> str:
    """A standby seat (owner ruling 2026-12-01): what to run, the archive disk floor,
    the deadlines, the reward and how a standby enters the validator set."""
    floor = profile["host_requirements"]["roles"]["archive"]["min_disk_free_gib"]
    e = profile["elections"]
    lite = profile["ports"]["liteserver_tcp"]
    return f"""Subject: TOS public testnet (December 5, 2026): your standby validator seat is confirmed

Hello {entry["name"]},

Thank you for applying. Your application package meets the hardware requirement.
The 20 external validator seats went to applicants whose packages reached us
earlier, and you have standby seat {entry.get("standby", "<n>")}. Every participating
validator, on a validator seat or a standby seat, can qualify for the same reward
of 1,000 TOS under the reward terms.

What a standby seat runs: the same validator node as a seat (same build, same
preparation, same bundle), with two additions:
 - a public lite server on TCP {lite} (open it in the provider and host firewalls);
 - archive retention for the whole test, so your node is an archive node: plan for
   at least {floor} GiB free after the build (not 160), on an SSD/NVMe.
Run the preflight with --role validator --role archive, the bundle with --standby,
the activation with --standby and the onboarding with --standby (OPERATOR.md,
"Standby seats").

How you enter the validator set: your pool is deployed with no stake in it, and
your election task runs set to a seat's stake ({e["stake_tos"]} TOS), idle. In each
election, shortly before it closes, the coordinator checks which validator seats
have not staked. Such a seat is vacated and the standby seats are promoted in
order, standby seat 1 first: the coordinator funds the promoted pool with a
seat's stake and your election task stakes it within a minute. From then on you
hold a validator seat, with the same weight, rules and reward criteria as every
seat. Keep your node synced and your lite server up while you wait: that is
what the reward measures for a standby seat.

Until {VACANCY_BY}, a seat vacated before genesis also goes to the standby seats
in order: you would keep your node name, label and pool owner.

{ONE_SEAT_NOTICE}

Please reply by {SEAT_CONFIRM_BY} with one line, "I confirm seat {node} and that I operate no other seat in this test", to
take the seat and confirm you can be reachable at genesis, {GENESIS}.

Your values (keep this message; the bundle needs them):
  node name:          {node}
  operator label:     {label}
  pool owner address: {owner}

{revisions}{forwarding_notice(entry, node, standby=True)}

Then, after the build, send ONE file by {BUNDLE_BY}: bundle-{node}.tar from
`testnet-operator.py bundle --standby`. On {FINAL_ON}, send bundle-{node}-final.tar
from `bundle --final`.

Your coordinator is {coordinator}. Send everything to them privately by Discord
direct message. {NOBODY_ASKS}
"""


def notice_reason(item: str) -> str:
    """A failed item as the applicant may read it: never another row's name."""
    if item.startswith("same operator as"):
        return "another application of yours is the one judged (your latest before the deadline)"
    return item


def ineligible_notice(entry: dict, coordinator: str) -> str:
    items = [notice_reason(item) for item in entry.get("failed") or []]
    reasons = "\n".join(f" - {item}" for item in items) or " - <reason>"
    return f"""Subject: TOS public testnet (December 5, 2026): your application does not meet the requirement

Hello {entry["name"]},

Thank you for applying. Seats are assigned first by the hardware requirement in
the invitation, and your application package (your latest one before the
deadline) does not meet it:

{reasons}

The requirement is: 6 vCPUs or more; 12 GB RAM or more (at least 11 GiB visible
to the OS); an SSD/NVMe with at least 160 GiB free; a public IPv4 address or
approved UDP forwarding; hardware SHA-256 acceleration; Linux (Ubuntu 24.04 or
26.04 LTS) on x86-64 or arm64; availability for the preparation days and launch;
and independence from the team (one registration per individual or organization).

If you think a detected value is wrong, reply to your coordinator, {coordinator},
before {SEAT_CONFIRM_BY}. You are welcome to run an observer node after genesis.
{NOBODY_ASKS}
"""


def summary_line(host: dict) -> str:
    return (
        f"detected: {host['os']} {host['arch']}, {host['vcpus']} vCPUs, {host['ram_gb']} GB RAM "
        f"({host['ram_visible_gib']} GiB visible), {host['disk_type']}, {host['disk_free_gib']} GiB "
        f"free, public IPv4 {host['public_ipv4']}, SHA-256 acceleration "
        f"{'yes' if host['sha256_accel'] else 'no'}"
    )
