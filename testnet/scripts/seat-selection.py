#!/usr/bin/env python3
"""Assign the external validator seats from the applications (coordinator, offline).

  seat-selection.py APPLICANTS.csv [--seats 20] [--deadline 2026-12-02T00:00:00Z]
                    [--min-disk-free-gib 160] [--out RESULT.json]

Applications arrive as free text in Discord (or the recruitment channel), not
through a form. One CSV row is one complete application: the message that
includes all the requested details (operator name, OS, architecture, CPU count,
memory and free disk). An earlier question or partial message is not an
application and gets no row; its time does not count.

Applies the seat rule of the December 5, 2026 invitation (ANNOUNCEMENT-20261205.md,
"How seats are assigned"):

  1. Hardware first. An applicant qualifies only if the details in their
     complete application meet the recruitment requirement: 6 vCPUs or more,
     12 GB RAM or more (at least 11 GiB OS-visible when stated), an SSD/NVMe with
     at least 160 GiB free, a public IPv4 address (or approved UDP forwarding),
     hardware SHA-256 acceleration, and Linux on x86-64 or arm64.
  2. Then application order: qualified applicants ranked by the time their
     complete application reached the coordinator, earliest first (CSV row order
     breaks an exact tie, and the tie is reported). The first --seats receive
     seats.
  3. Every other qualified applicant goes on the waiting list in the same order.

One operator holds at most one seat and has one application judged. When an
operator sent several complete applications (for example to correct a detail),
or applied under several names, the rows are linked with duplicate_of and the
latest complete application before --deadline is judged, ranked by its own
time; every other row of that operator is not eligible. With none before the
deadline, the latest one is judged and fails on the deadline. An applicant who
is not independent (the team's own members and contractors, or a node the team
controls) is not eligible and does not count for the recruitment gate. An
application at or after --deadline is not eligible. The default is owner
decision 70's application package deadline: the last minute is 2026-12-01 23:59
UTC, so the default is 2026-12-02T00:00:00Z (testnet-coordinator.py
intake-apply passes this same constant). The first registration closed earlier
(2026-11-30 23:59 JST, 15:00:00 UTC); pass that with --deadline only to judge
that registration again.

The CSV has a header row with these columns (order free, extra columns ignored):

  name             the operator name used in the coordinator's records (unique)
  registered_at    when the complete application reached the coordinator: ISO
                   8601 with a UTC offset, e.g. 2026-11-24T08:15:00Z (the
                   Discord message time; not an earlier question or partial
                   message)
  os               as stated, e.g. "Ubuntu 24.04"
  arch             x86_64 / amd64 / aarch64 / arm64
  vcpu             integer
  ram_gb           RAM as stated (GB)
  ram_visible_gib  OS-visible MemTotal in GiB; blank when not stated
  disk_type        ssd / nvme / hdd / unknown
  disk_free_gib    free disk as stated (GiB)
  public_ipv4      yes / no / forwarding (approved UDP forwarding) / unknown
  sha256_accel     yes / no / unknown
  independent      yes / no
  duplicate_of     blank on one row of each operator; on each of that operator's
                   other rows, the name of that row. Which row carries the blank
                   does not matter: the latest complete application before the
                   deadline is judged.

The invitation asked applicants for OS, architecture, CPU count, memory and free
disk; a missing value there disqualifies. Disk type, public IPv4 and SHA-256
acceleration were not all asked, so "unknown" keeps the applicant eligible and
lists the item under "confirm", for the December 1-4 preflight
(preflight.py --local, whose sha256 check fails a host without the hardware
SHA-256 flags). A confirmed "no" disqualifies. A Linux other than Ubuntu 24.04/26.04 LTS is
eligible with a note: the host must be reinstalled on a supported LTS release
before the preflight.

It prints the seats, the waiting list and the ineligible applicants with every
failed item, the recruitment gate (at least five distinct independent external
applicants who qualify), E (the number of seats filled) and the disk floor for
N = 1 + E, the team's one validator and E external ones (the formula in
COORDINATION-PACKET-20261205.md, section 2). With --out it also writes
the result as JSON (a new file only). The CSV and the result hold personal
data: keep them outside the repository. Standard library only.
"""

from __future__ import annotations

import argparse
import csv
import datetime
import json
import math
import sys
from pathlib import Path
from typing import Any

# The team runs one validator with ordinary weight (owner decision 65,
# 2026-11-30); the 21-validator limit leaves 20 external seats.
TEAM_VALIDATORS = 1
MAX_SEATS = 20
RECRUITMENT_GATE = 5
# Owner decision 70: application packages until 2026-12-01 23:59 UTC. The one
# deadline constant; testnet-coordinator.py intake-apply reads it from here.
DEFAULT_DEADLINE = "2026-12-02T00:00:00Z"
MIN_VCPU = 6
MIN_RAM_GB = 12
MIN_RAM_VISIBLE_GIB = 11
MIN_DISK_FREE_GIB = 160

COLUMNS = (
    "name",
    "registered_at",
    "os",
    "arch",
    "vcpu",
    "ram_gb",
    "ram_visible_gib",
    "disk_type",
    "disk_free_gib",
    "public_ipv4",
    "sha256_accel",
    "independent",
    "duplicate_of",
)
ARCHITECTURES = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64"}
SUPPORTED_UBUNTU = ("24.04", "26.04")
NOT_LINUX = ("windows", "macos", "mac os", "darwin", "freebsd", "openbsd", "netbsd")


class SelectionError(Exception):
    """The input cannot be judged; nothing is printed as a result."""


def parse_time(text: str, what: str) -> datetime.datetime:
    value = text.strip()
    if not value:
        raise SelectionError(f"{what}: registered_at is empty")
    if value.endswith(("Z", "z")):
        value = value[:-1] + "+00:00"
    try:
        moment = datetime.datetime.fromisoformat(value)
    except ValueError as exc:
        raise SelectionError(f"{what}: registered_at {text!r} is not ISO 8601") from exc
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise SelectionError(f"{what}: registered_at {text!r} has no UTC offset")
    return moment.astimezone(datetime.timezone.utc)


def utc_text(moment: datetime.datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def number(text: str) -> float | None:
    """A stated non-negative number, or None when the field is blank."""
    value = text.strip()
    if not value:
        return None
    try:
        parsed = float(value)
    except ValueError:
        return None
    if not math.isfinite(parsed) or parsed < 0:
        return None
    return parsed


def tri_state(text: str, what: str, allowed: tuple[str, ...]) -> str:
    value = text.strip().lower() or "unknown"
    if value not in allowed:
        raise SelectionError(f"{what}: {value!r} is not one of {', '.join(allowed)}")
    return value


def disk_floor_gib(validators: int) -> dict[str, Any]:
    """The validator free-disk floor for a set of N validators (COORDINATION-PACKET-20261205.md, section 2).

    k = ceil(2N/3) signatures per certificate and block proof; consensus data and
    states 0.7 + 2.1 (k - 3) / 11 GB/h held 30 h; archive 0.25 + 0.2 (k - 3) / 11
    GB/h held 54 h; 8 GB of load windows and 12 GB base; 15 % headroom, GB to
    GiB, the 20 GiB stop level, rounded up to the next 10 GiB. N = 21 gives 160.
    """
    if validators < 4 or validators > TEAM_VALIDATORS + MAX_SEATS:
        raise SelectionError(f"the disk formula covers 4 to 21 validators, not {validators}")
    k = math.ceil(2 * validators / 3)
    consensus = 0.7 + 2.1 * (k - 3) / 11
    archive = 0.25 + 0.2 * (k - 3) / 11
    total_gb = 30 * consensus + 54 * archive + 8 + 12
    need_gib = total_gb * 1.15 * 1e9 / 2**30 + 20
    return {
        "validators": validators,
        "signatures_per_certificate": k,
        "consensus_and_states_gb_per_h": round(consensus, 3),
        "archive_gb_per_h": round(archive, 3),
        "estimate_gb": round(total_gb, 1),
        "need_gib": round(need_gib, 1),
        "floor_gib": int(math.ceil(need_gib / 10) * 10),
    }


def read_applicants(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        header = [h.strip() for h in (reader.fieldnames or [])]
        missing = [c for c in COLUMNS if c not in header]
        if missing:
            raise SelectionError(f"{path}: missing columns {', '.join(missing)}")
        rows = []
        for raw in reader:
            rows.append({k.strip(): (v or "").strip() for k, v in raw.items() if k is not None})
    if not rows:
        raise SelectionError(f"{path}: no applicants")
    return rows


def judge(row: dict[str, str], what: str, deadline: datetime.datetime, min_disk: float):
    """(failed items, items to confirm, notes) for one applicant's stated details."""
    failed: list[str] = []
    confirm: list[str] = []
    notes: list[str] = []
    registered = parse_time(row["registered_at"], what)
    if registered >= deadline:
        failed.append(f"registered at {utc_text(registered)}, after the deadline")

    os_text = row["os"].strip().lower()
    if not os_text:
        failed.append("operating system not stated")
    elif any(word in os_text for word in NOT_LINUX):
        failed.append(f"operating system {row['os']!r} is not Linux")
    elif not (os_text.startswith("ubuntu") and any(v in os_text for v in SUPPORTED_UBUNTU)):
        notes.append(
            f"reinstall on Ubuntu 24.04 or 26.04 LTS before preflight (stated {row['os']!r})"
        )

    arch = ARCHITECTURES.get(row["arch"].strip().lower())
    if arch is None:
        failed.append(f"architecture {row['arch']!r} is not x86-64 or arm64")
    elif arch == "aarch64":
        notes.append("arm64: confirm the supported release build before preparing the host")

    vcpu = number(row["vcpu"])
    if vcpu is None:
        failed.append("vCPU count not stated")
    elif vcpu < MIN_VCPU:
        failed.append(f"{vcpu:g} vCPUs, need {MIN_VCPU}")

    ram = number(row["ram_gb"])
    if ram is None:
        failed.append("RAM not stated")
    elif ram < MIN_RAM_GB:
        failed.append(f"{ram:g} GB RAM, need {MIN_RAM_GB}")
    visible = number(row["ram_visible_gib"])
    if row["ram_visible_gib"].strip() and visible is None:
        failed.append(f"OS-visible memory {row['ram_visible_gib']!r} is not a number")
    elif visible is not None and visible < MIN_RAM_VISIBLE_GIB:
        failed.append(f"{visible:g} GiB OS-visible memory, need {MIN_RAM_VISIBLE_GIB}")
    elif visible is None:
        confirm.append(f"OS-visible memory at least {MIN_RAM_VISIBLE_GIB} GiB")

    disk_type = tri_state(row["disk_type"], f"{what} disk_type", ("ssd", "nvme", "hdd", "unknown"))
    if disk_type == "hdd":
        failed.append("disk is not SSD/NVMe")
    elif disk_type == "unknown":
        confirm.append("disk is SSD/NVMe")
    disk = number(row["disk_free_gib"])
    if disk is None:
        failed.append("free disk not stated")
    elif disk < min_disk:
        failed.append(f"{disk:g} GiB free disk, need {min_disk:g}")

    ipv4 = tri_state(
        row["public_ipv4"], f"{what} public_ipv4", ("yes", "no", "forwarding", "unknown")
    )
    if ipv4 == "no":
        failed.append("no public IPv4 address or approved UDP forwarding")
    elif ipv4 == "unknown":
        confirm.append("public IPv4 address")
    elif ipv4 == "forwarding":
        notes.append(
            "UDP forwarding: prove ingress yourself — your bundle's preflight must show "
            "udp:30001 and udp:31001 PASS, probed from another machine with a public IPv4 "
            "(OPERATOR.md, the udp step)"
        )

    sha = tri_state(row["sha256_accel"], f"{what} sha256_accel", ("yes", "no", "unknown"))
    if sha == "no":
        failed.append("no hardware SHA-256 acceleration")
    elif sha == "unknown":
        confirm.append("hardware SHA-256 acceleration (x86-64: sha_ni in /proc/cpuinfo)")
    return registered, failed, confirm, notes


def select(
    rows: list[dict[str, str]],
    seats: int = MAX_SEATS,
    deadline: datetime.datetime | None = None,
    min_disk: float = MIN_DISK_FREE_GIB,
) -> dict[str, Any]:
    if not 1 <= seats <= MAX_SEATS:
        raise SelectionError(f"--seats must be 1 to {MAX_SEATS}, not {seats}")
    if min_disk < MIN_DISK_FREE_GIB:
        raise SelectionError(
            f"--min-disk-free-gib {min_disk:g} is below the announced {MIN_DISK_FREE_GIB} GiB"
        )
    deadline = deadline or parse_time(DEFAULT_DEADLINE, "--deadline")
    names: dict[str, int] = {}
    for index, row in enumerate(rows):
        name = row["name"].strip()
        if not name:
            raise SelectionError(f"row {index + 2}: name is empty")
        if name.lower() in names:
            raise SelectionError(f"row {index + 2}: name {name!r} appears twice")
        names[name.lower()] = index

    moments = [
        parse_time(row["registered_at"], f"row {i + 2} ({row['name']})")
        for i, row in enumerate(rows)
    ]
    # The rows of one operator: the row without duplicate_of that the others name.
    groups: dict[int, list[int]] = {}
    for index, row in enumerate(rows):
        what = f"row {index + 2} ({row['name']})"
        duplicate = row["duplicate_of"].strip()
        anchor = index
        if duplicate:
            if duplicate.lower() not in names:
                raise SelectionError(f"{what}: duplicate_of {duplicate!r} names no applicant")
            anchor = names[duplicate.lower()]
            if anchor == index:
                raise SelectionError(f"{what}: duplicate_of names the row itself")
            if rows[anchor]["duplicate_of"].strip():
                raise SelectionError(
                    f"{what}: duplicate_of names {duplicate}, itself a duplicate; name the "
                    "operator's row that has no duplicate_of"
                )
        groups.setdefault(anchor, []).append(index)
    # One application per operator is judged: the latest complete one before the
    # deadline (the operator may correct details), ranked by its own time. With
    # none before the deadline, the latest one is judged and fails on the deadline.
    judged_row: dict[int, int] = {}
    for members in groups.values():
        in_time = [i for i in members if moments[i] < deadline]
        pick = max(in_time or members, key=lambda i: (moments[i], i))
        for i in members:
            judged_row[i] = pick

    judged = []
    for index, row in enumerate(rows):
        what = f"row {index + 2} ({row['name']})"
        registered, failed, confirm, notes = judge(row, what, deadline, min_disk)
        independent = tri_state(row["independent"], f"{what} independent", ("yes", "no", "unknown"))
        if independent == "unknown":
            raise SelectionError(f"{what}: independent must be yes or no")
        if independent == "no":
            failed.append("not independent (team member, contractor or team-controlled node)")
        duplicate = judged_row[index] != index
        if duplicate:
            failed.append(
                f"same operator as {rows[judged_row[index]]['name']}, whose latest complete "
                "application before the deadline is judged: one seat per operator"
            )
        judged.append(
            {
                "row": index + 2,
                "name": row["name"],
                "registered_at": utc_text(registered),
                "public_ipv4": row["public_ipv4"].strip().lower(),
                "_moment": registered,
                "independent": independent == "yes",
                "duplicate": duplicate,
                "failed": failed,
                "confirm": confirm,
                "notes": notes,
            }
        )

    qualified = sorted(
        (a for a in judged if not a["failed"]), key=lambda a: (a["_moment"], a["row"])
    )
    ties = []
    for earlier, later in zip(qualified, qualified[1:]):
        if earlier["_moment"] == later["_moment"]:
            ties.append([earlier["name"], later["name"]])
    for applicant in judged:
        del applicant["_moment"]
    seated = [dict(a, seat=i + 1) for i, a in enumerate(qualified[:seats])]
    waiting = [dict(a, position=i + 1) for i, a in enumerate(qualified[seats:])]
    ineligible = [a for a in judged if a["failed"]]
    independent_applicants = sum(1 for a in judged if a["independent"] and not a["duplicate"])
    external = len(seated)
    return {
        "deadline": utc_text(deadline),
        "applicants": len(judged),
        "seats": seated,
        "waiting_list": waiting,
        "ineligible": ineligible,
        "registration_order_ties": ties,
        "recruitment_gate": {
            "required": RECRUITMENT_GATE,
            "distinct_independent_applicants": independent_applicants,
            "qualified_independent_applicants": len(qualified),
            "passes": len(qualified) >= RECRUITMENT_GATE,
        },
        "external_validators": external,
        "disk_floor": disk_floor_gib(TEAM_VALIDATORS + external)
        if TEAM_VALIDATORS + external >= 4
        else None,
    }


def render(result: dict[str, Any]) -> str:
    lines = [f"{result['applicants']} applicants, deadline {result['deadline']}", ""]
    lines.append(f"SEATS ({len(result['seats'])}):")
    for a in result["seats"]:
        items = list(a["notes"])
        if a["confirm"]:
            items.insert(0, f"confirm: {', '.join(a['confirm'])}")
        extra = f"  [{'; '.join(items)}]" if items else ""
        lines.append(f"  {a['seat']:2d}. {a['name']}  {a['registered_at']}{extra}")
    lines.append(f"WAITING LIST ({len(result['waiting_list'])}):")
    for a in result["waiting_list"]:
        lines.append(f"  {a['position']:2d}. {a['name']}  {a['registered_at']}")
    lines.append(f"NOT ELIGIBLE ({len(result['ineligible'])}):")
    for a in result["ineligible"]:
        lines.append(f"  {a['name']}  {a['registered_at']}: {'; '.join(a['failed'])}")
    for pair in result["registration_order_ties"]:
        lines.append(f"TIE (CSV row order decided): {pair[0]} before {pair[1]}")
    gate = result["recruitment_gate"]
    lines.append("")
    lines.append(
        f"recruitment gate: {gate['qualified_independent_applicants']} qualified independent "
        f"applicants (need {gate['required']}): {'PASS' if gate['passes'] else 'FAIL'}"
    )
    lines.append(f"E = {result['external_validators']}")
    floor = result["disk_floor"]
    if floor:
        lines.append(
            f"disk floor for N = {floor['validators']}: {floor['floor_gib']} GiB free "
            f"(need {floor['need_gib']} GiB; k = {floor['signatures_per_certificate']})"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        epilog="One row per complete application (the free-text message with every "
        "requested hardware detail); registered_at is that message's time. Rows of one "
        "operator are linked with duplicate_of, and the latest complete application "
        "before --deadline is judged. See the module docstring for the columns.",
    )
    parser.add_argument(
        "applicants",
        type=Path,
        help="CSV of the complete applications, kept outside the repository",
    )
    parser.add_argument("--seats", type=int, default=MAX_SEATS)
    parser.add_argument(
        "--deadline",
        default=DEFAULT_DEADLINE,
        help="applications at or after this time are not eligible (default %(default)s)",
    )
    parser.add_argument("--min-disk-free-gib", type=float, default=MIN_DISK_FREE_GIB)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        deadline = parse_time(args.deadline, "--deadline")
        result = select(
            read_applicants(args.applicants), args.seats, deadline, args.min_disk_free_gib
        )
        if args.out:
            with args.out.open("x", encoding="utf-8") as handle:
                json.dump(result, handle, indent=2)
                handle.write("\n")
    except (SelectionError, OSError) as exc:
        print(f"seat-selection: {exc}", file=sys.stderr)
        return 2
    print(render(result))
    return 0 if result["recruitment_gate"]["passes"] else 1


if __name__ == "__main__":
    sys.exit(main())
