"""Public uptime projection: only network identity, machine aliases, pool/key/ADNL
identifiers, journal event times, sample outcomes and aggregate counts.

Never contains application packages, applicant or organization names, contact
handles, addresses of hosts, emails, excuse prose or evidence paths. Operator
labels are machine aliases, not free text. No network access or chain writes.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

MAX_PUBLIC_BYTES = 8 * 1024 * 1024
SCHEMA_PATH = Path(__file__).with_name("validators-uptime.v1.schema.json")
NODE = re.compile(r"^(ext|sb|node|team)-[0-9]{1,3}$")


def validate(value, rule=None, path="$"):
    """Enforce the shipped schema's closed, dependency-free vocabulary.

    This schema uses only these assertions; unsupported keywords are not added
    without extending this validator and the browser's schema tests together.
    """
    if rule is None:
        rule = json.loads(SCHEMA_PATH.read_text())
    if "const" in rule and value != rule["const"]:
        raise ValueError(f"{path}: wrong constant")
    if "enum" in rule and value not in rule["enum"]:
        raise ValueError(f"{path}: unknown value")
    kinds = rule.get("type", [])
    kinds = [kinds] if isinstance(kinds, str) else kinds
    matches = {
        "object": isinstance(value, dict),
        "array": isinstance(value, list),
        "string": isinstance(value, str),
        "integer": isinstance(value, int) and not isinstance(value, bool),
        "number": isinstance(value, (int, float)) and not isinstance(value, bool),
        "boolean": isinstance(value, bool),
        "null": value is None,
    }
    if kinds and not any(matches[k] for k in kinds):
        raise ValueError(f"{path}: wrong type")
    if isinstance(value, dict):
        props = rule.get("properties", {})
        if set(value) - set(props) or set(rule.get("required", [])) - set(value):
            raise ValueError(f"{path}: missing or extra field")
        for key, item in value.items():
            validate(item, props[key], f"{path}.{key}")
    if isinstance(value, list):
        if len(value) > rule["maxItems"]:
            raise ValueError(f"{path}: too many items")
        for item in value:
            validate(item, rule["items"], path)
    if isinstance(value, str) and "pattern" in rule and not re.fullmatch(rule["pattern"], value):
        raise ValueError(f"{path}: invalid identifier")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not rule.get("minimum", float("-inf")) <= value <= rule.get("maximum", float("inf")):
            raise ValueError(f"{path}: out of range")


def jsonl(path):
    if not path.exists():
        return []
    text = path.read_text()
    if text and not text.endswith("\n"):
        raise ValueError(f"{path.name}: incomplete journal tail")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def totals(cells):
    counts = {key: 0 for key in ("signed", "missed", "pending", "excused")}
    for cell in cells:
        state = cell["state"]
        if state == "excused":
            counts["excused"] += 1
        elif cell["assessed"]:
            counts["missed" if state == "not-elected" else state] += 1
    assessed = counts["signed"] + counts["missed"] + counts["pending"]
    required = -(-85 * assessed // 100)
    result = "PENDING"
    if assessed and counts["signed"] + counts["pending"] < required:
        result = "FAIL"
    elif assessed and not counts["pending"]:
        result = "PASS" if counts["signed"] >= required else "FAIL"
    return dict(
        counts,
        assessed=assessed,
        percent=((counts["signed"] * 20000 + assessed) // (2 * assessed)) / 100
        if assessed
        else None,
        result=result,
    )


def project(st, records, expected, roster, excuses, ceremony, probes, zero, global_id, now):
    """Use the tally's summary decisions; project journals through an allow-list."""
    names = st.parse_roster(roster)
    if any(not NODE.fullmatch(name) for name in names):
        raise ValueError("public node names must be machine aliases")
    # Never read application/roster contact records. Public aliases are deliberate.
    samples = [sample for sample in expected if sample["start"] <= now]
    if any(r["global_id"] != global_id or r["zero_state"] != list(zero) for r in records):
        raise ValueError("ledger network identity differs from the approved genesis")
    if any(
        r["sample"] != st.make_sample(r["sample"]["kind"], r["sample"]["start"]) for r in records
    ):
        raise ValueError("ledger sample identity differs")
    summary = st.summarize(records, expected, roster, excuses)
    if set(summary["validators"]) != set(names.values()):
        raise ValueError("public roster omits ledger validators")
    by_id = {r["sample"]["id"]: r for r in records}
    public = []
    standby = {
        r["validator_id"].lower() for r in json.loads((ceremony / "standby-set.json").read_text())
    }
    team = {
        r["validator_id"].lower() for r in json.loads((ceremony / "genesis-set.json").read_text())
    }
    events = []
    for filename, kind in (("promotions.jsonl", "promoted"), ("vacancies.jsonl", "vacated")):
        latest = {}
        for entry in jsonl(ceremony / filename):
            latest[entry["validator_id"].lower()] = entry
        for vid, entry in latest.items():
            if entry["state"] == "complete":
                events.append(
                    (vid, {"kind": kind, "election_id": entry["election_id"], "at": entry["utc"]})
                )
    # Bind the existing probe journal to expected sample times, never to the
    # publication time. Coincident scheduled/handover slots share an observation.
    probe_map = {}
    for capture in probes:
        when = st.parse_time(capture["sample_utc"])
        candidates = [
            sample
            for sample in expected
            if 0 <= when - sample["start"] < 1800
            and (sample["kind"] == "handover" or capture["scheduled_sample"])
        ]
        if len({sample["start"] for sample in candidates}) > 1:
            raise ValueError("standby probe ambiguously matches different sample times")
        for sample in candidates:
            sid = sample["id"]
            for row in capture["rows"]:
                key = (sid, row["node"])
                if key in probe_map:
                    raise ValueError("duplicate standby probe for a sample")
                if (
                    not when
                    <= st.parse_time(row.get("probed_utc", capture["sample_utc"]))
                    < sample["start"] + 1800
                ):
                    raise ValueError("standby probe is outside its capture window")
                probe_map[key] = row["status"]
    for name, vid in sorted(names.items()):
        decision = summary["validators"][vid]
        detail = decision["detail"]
        mine = sorted([e for v, e in events if v == vid], key=lambda e: (e["at"], e["kind"]))
        promoted = next((e for e in mine if e["kind"] == "promoted"), None)
        vacated = next((e for e in mine if e["kind"] == "vacated"), None)
        cells = []
        keys, adnl = set(), set()
        for sample in samples:
            sid = sample["id"]
            row = by_id.get(sid, {}).get("validators", {}).get(vid)
            if row:
                keys.update(row["key_ids"])
                adnl.update(row["adnl"])
            exception = next(
                (e["exception"] for e in detail["excused"] if e["sample"] == sid), None
            )
            probe = probe_map.get((sid, name))
            state = "pending"
            if sid in detail["counted"]:
                state = "signed"
            elif any(e["sample"] == sid for e in detail["missed"]):
                state = "not-elected" if row is None or not row["in_set"] else "missed"
            if vid in standby and (promoted is None or sample["start"] < promoted["election_id"]):
                state = {"synced": "signed", "behind": "missed", "unreachable": "missed"}.get(
                    probe, "pending"
                )
            if exception:
                state = "excused"
            # Explicit stall misses must take precedence over probe/signing results.
            if any(e["sample"] == sid and e.get("evidence") for e in detail["missed"]):
                state = "missed"
            assessed = state != "excused" and not (vacated and sample["start"] >= vacated["at"])
            cells.append(
                {
                    "sample_id": sid,
                    "state": state,
                    "assessed": bool(assessed),
                    "probe": probe,
                    "exception": exception,
                    "elected": bool(row and row["in_set"]) if sid in by_id else None,
                }
            )
        public.append(
            {
                "node": name,
                "operator_label": next(
                    r.get("operator_label", name) for r in roster["validators"] if r["name"] == name
                ),
                "pool": f"-1:{vid}",
                "validator_id": vid,
                "key_ids": sorted(keys),
                "adnl_ids": sorted(adnl),
                "role": "team"
                if vid in team
                else "standby"
                if vid in standby and not promoted
                else "seat",
                "events": mine,
                "samples": cells,
                "uptime": totals(cells),
            }
        )
    result = {
        "version": 1,
        "network": {
            "global_id": global_id,
            "zero_state": dict(
                zip(("workchain", "shard", "seqno", "root_hash", "file_hash"), zero, strict=True)
            ),
        },
        "generated_at": now,
        "threshold_percent": 85,
        "samples": [
            {
                "id": s["id"],
                "kind": s["kind"],
                "start": s["start"],
                "status": "judged" if s["id"] in by_id else "PENDING",
            }
            for s in samples
        ],
        "validators": public,
    }
    validate(result)
    return result


def write_public(path, value):
    """Validate before atomic publication; never truncate the previous generation."""
    validate(value)
    path = Path(path)
    encoded = (
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"
    )
    if len(encoded) > MAX_PUBLIC_BYTES:
        raise ValueError("public uptime file exceeds the 8 MiB limit")
    fd, temp = tempfile.mkstemp(prefix=".uptime-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(encoded)
            out.flush()
            os.fchmod(out.fileno(), 0o644)
            os.fsync(out.fileno())
        os.replace(temp, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
