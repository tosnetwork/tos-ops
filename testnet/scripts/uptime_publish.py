"""Public uptime projection: only network identity, machine aliases, pool/key/ADNL
identifiers, journal event times, sample outcomes and aggregate counts.

Never contains application packages, applicant or organization names, contact
handles, addresses of hosts, emails, excuse prose or evidence paths. Operator
labels are machine aliases, not free text. No network access or chain writes.
"""

from __future__ import annotations

import base64
import decimal
import ipaddress
import json
import math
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


def totals(cells, threshold_percent=85):
    counts = {key: 0 for key in ("signed", "missed", "pending", "excused")}
    for cell in cells:
        state = cell["state"]
        if state == "excused":
            counts["excused"] += 1
        elif cell["assessed"]:
            counts["missed" if state == "not-elected" else state] += 1
    assessed = counts["signed"] + counts["missed"] + counts["pending"]
    required = -(-threshold_percent * assessed // 100)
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


def window(record):
    """The masterchain block range a judged sample was read from, so that anyone
    can read the same blocks. A sample that is not judged has no range."""
    if record is None or "range" not in record:
        return {}
    bounds = record["range"]
    if (
        not isinstance(bounds, list)
        or len(bounds) != 2
        or not all(isinstance(n, int) and not isinstance(n, bool) for n in bounds)
        or not 0 < bounds[0] <= bounds[1]
    ):
        raise ValueError("ledger sample block range is not two ordered heights")
    return {"first_seqno": bounds[0], "last_seqno": bounds[1]}


def project(
    st,
    records,
    expected,
    roster,
    excuses,
    ceremony,
    probes,
    zero,
    global_id,
    now,
    period_end=None,
    threshold_percent=None,
):
    """Use the tally's summary decisions; project journals through an allow-list."""
    if threshold_percent is None:
        threshold_percent = st.DEFAULT_THRESHOLD
    if not st.is_int(threshold_percent) or not 1 <= threshold_percent <= 100:
        raise st.TallyError("--threshold-percent must be an integer from 1 to 100")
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
    summary = st.summarize(records, expected, roster, excuses, threshold_percent)
    if set(summary["validators"]) != set(names.values()):
        raise ValueError("public roster omits ledger validators")
    by_id = {r["sample"]["id"]: r for r in records}
    public = []
    starts = sorted({s["start"] for s in expected if s["kind"] == "handover"})
    if period_end is None:
        period_end = expected[-1]["start"] + st.GRID_SECONDS if expected else now
    terms = [
        {"id": i + 1, "since": start, "until": starts[i + 1] if i + 1 < len(starts) else period_end}
        for i, start in enumerate(starts)
    ]
    pools_path = ceremony / "pools.json"
    pools = json.loads(pools_path.read_text()) if pools_path.exists() else {}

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
            basis = (
                "standby"
                if vid in standby
                and (promoted is None or sample["start"] < promoted["election_id"])
                else "signing"
            )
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
                    "basis": basis,
                    "sample_id": sid,
                    "state": state,
                    "assessed": bool(assessed),
                    "probe": probe,
                    "exception": exception,
                    "elected": bool(row and row["in_set"]) if sid in by_id else None,
                }
            )
        verified = [
            s
            for s in samples
            if by_id.get(s["id"], {}).get("validators", {}).get(vid, {}).get("in_set")
            and by_id[s["id"]]["validators"][vid]["signed_any"]
        ]
        last_signed = max(
            verified, key=lambda s: (s["start"], s["kind"] == "handover"), default=None
        )
        last_sample = max(
            samples, key=lambda s: (s["start"], s["kind"] == "handover"), default=None
        )
        delinquent = None
        if (
            last_sample
            and last_sample["id"] in by_id
            and not (
                vid in standby
                and (promoted is None or last_sample["start"] < promoted["election_id"])
            )
        ):
            latest = by_id[last_sample["id"]]["validators"].get(vid)
            delinquent = not bool(latest and latest["in_set"] and latest["signed_any"])
        funding = pools.get(name, {}).get("principal_sent")
        funding_state = (
            "vacated"
            if vacated
            else "funded"
            if funding is True
            else "unfunded"
            if funding is False
            else "unknown"
        )
        public.append(
            {
                "public_profile": {"website": None, "description": None, "icon": None},
                "funding_state": funding_state,
                "signing": {
                    "credits": len(verified),
                    "ratio_to_best": None,
                    "delinquent": delinquent,
                    "last_signed_sample": last_signed["id"] if last_signed else None,
                    "last_signed_at": last_signed["start"] if last_signed else None,
                },
                "term_history": [
                    {
                        "term_id": term["id"],
                        "signing_credits": sum(
                            term["since"] <= sample["start"] < term["until"] for sample in verified
                        ),
                        "signing_assessed": sum(
                            cell["assessed"]
                            and cell["basis"] == "signing"
                            and term["since"] <= sample["start"] < term["until"]
                            for cell, sample in zip(cells, samples, strict=True)
                        ),
                        "signing_counted": sum(
                            cell["assessed"]
                            and cell["basis"] == "signing"
                            and cell["state"] == "signed"
                            and term["since"] <= sample["start"] < term["until"]
                            for cell, sample in zip(cells, samples, strict=True)
                        ),
                        "ratio_to_best": None,
                        "uptime": totals(
                            [
                                cell
                                for cell, sample in zip(cells, samples, strict=True)
                                if term["since"] <= sample["start"] < term["until"]
                            ],
                            threshold_percent,
                        ),
                    }
                    for term in terms
                ],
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
                "uptime": totals(cells, threshold_percent),
            }
        )
    best = max((row["signing"]["credits"] for row in public), default=0)
    for row in public:
        row["signing"]["ratio_to_best"] = (
            ((row["signing"]["credits"] * 20000 + best) // (2 * best)) / 100 if best else None
        )
    for term in terms:
        peak = max(
            (
                h["signing_credits"]
                for row in public
                for h in row["term_history"]
                if h["term_id"] == term["id"]
            ),
            default=0,
        )
        for row in public:
            history = next(h for h in row["term_history"] if h["term_id"] == term["id"])
            history["ratio_to_best"] = (
                ((history["signing_credits"] * 20000 + peak) // (2 * peak)) / 100 if peak else None
            )
    result = {
        "terms": terms,
        "version": 1,
        "network": {
            "global_id": global_id,
            "zero_state": dict(
                zip(("workchain", "shard", "seqno", "root_hash", "file_hash"), zero, strict=True)
            ),
        },
        "generated_at": now,
        "threshold_percent": threshold_percent,
        "samples": [
            {
                "id": s["id"],
                "kind": s["kind"],
                "start": s["start"],
                "status": "judged" if s["id"] in by_id else "PENDING",
                **window(by_id.get(s["id"])),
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


def terminal(value, role="all", order="uptime", chain=None):
    """Render only the public projection; no live calls, signing or journal writes."""
    validate(value)
    chain_rows = {}
    if chain is not None:
        if not isinstance(chain, dict) or not isinstance(chain.get("result"), dict):
            raise ValueError("invalid chain statistics envelope")
        data = chain["result"]
        network = data.get("network") or {}
        zero = network.get("zero_state") or {}

        def digest(text):
            return (
                bytes.fromhex(text)
                if re.fullmatch(r"[0-9a-f]{64}", text)
                else base64.b64decode(text, validate=True)
            )

        if (
            data.get("version") != 1
            or network.get("global_id") != value["network"]["global_id"]
            or any(
                digest(zero.get(k, "")) != digest(value["network"]["zero_state"][k])
                for k in ("root_hash", "file_hash")
            )
        ):
            raise ValueError("chain statistics and tally name different networks")
        if not isinstance(data.get("validators"), list) or len(data["validators"]) > 256:
            raise ValueError("invalid chain statistics members")
        for row in data["validators"]:
            if not isinstance(row, dict):
                raise ValueError("invalid chain statistics member")
            if not re.fullmatch(r"[0-9a-f]{64}", row.get("validator_id", "")):
                raise ValueError("invalid chain validator identity")
            chain_rows[row["validator_id"]] = row
    rows = [v for v in value["validators"] if role == "all" or v["role"] == role]

    def key(row):
        amount = row["signing"]["credits"] if order == "credits" else row["uptime"]["percent"]
        return (
            (False, 0, row["node"])
            if order == "name"
            else (amount is None, -(amount or 0), row["node"])
        )

    rows.sort(key=key)
    live = [v for v in value["validators"] if v["funding_state"] != "vacated"]
    lines = [
        f"Global ID {value['network']['global_id']} | publication {value['generated_at']} | threshold {value['threshold_percent']}%",
        f"Seats/team {sum(v['role'] != 'standby' for v in live)} | standby {sum(v['role'] == 'standby' for v in live)} | vacated {len(value['validators']) - len(live)}",
        "Source: coordinator projection; not chain authority or reward qualification.",
        "NODE          ROLE      UPTIME   CREDITS BEST%   DELINQUENT LAST_SIGNED  FUNDING",
    ]

    def public_number(value):
        if value is None:
            return "unknown"
        if isinstance(value, bool) or not re.fullmatch(r"[0-9]{1,40}", str(value)):
            raise ValueError("invalid public chain number")
        return str(value)

    if chain is not None:
        data = chain["result"]
        lines.append(
            f"Chain block {public_number(data.get('observed_mc_seqno'))} | elected {public_number(data.get('elected_count'))} | weight {public_number(data.get('total_weight'))} | halting {public_number(data.get('halting', {}).get('coefficient'))} | control {public_number(data.get('control', {}).get('coefficient'))}"
        )
        lines.append(
            "CHAIN columns: voting weight | active stake | held stake | returned credit | production ratio | country/ASN | score; protocol/reward/address details follow"
        )
    for row in rows:
        uptime = (
            "pending" if row["uptime"]["percent"] is None else f"{row['uptime']['percent']:.2f}%"
        )
        signing = row["signing"]
        ratio = "unknown" if signing["ratio_to_best"] is None else f"{signing['ratio_to_best']:.2f}"
        delinquent = (
            "unknown" if signing["delinquent"] is None else str(signing["delinquent"]).lower()
        )
        lines.append(
            f"{row['node']:<13} {row['role']:<9} {uptime:<8} {signing['credits']:<7} {ratio:<7} {delinquent:<10} {str(signing['last_signed_at'] or 'unknown'):<12} {row['funding_state']}"
        )
        c = chain_rows.get(row["validator_id"])
        if c:

            def amount(text):
                if text is None:
                    return "unknown"
                if not isinstance(text, str) or not re.fullmatch(r"[0-9]{1,40}", text):
                    raise ValueError("invalid chain amount")
                whole, fraction = divmod(int(text), 10**9)
                return f"{whole}.{fraction:09d}".rstrip("0").rstrip(".") + " TOS"

            production = c.get("production", {}).get("ratio")
            factors = [row["signing"]["ratio_to_best"], row["uptime"]["percent"], production]
            if any(
                x is not None and (not isinstance(x, (int, float)) or not math.isfinite(x) or x < 0)
                for x in factors
            ):
                raise ValueError("invalid chain statistics ratio")
            score = (
                "unknown"
                if any(x is None for x in factors)
                else str(
                    (
                        sum(min(decimal.Decimal(str(x)), decimal.Decimal(100)) for x in factors) / 3
                    ).quantize(decimal.Decimal("0.01"), rounding=decimal.ROUND_HALF_UP)
                )
            )
            location = c.get("location") or {}
            address = "unknown"
            if location.get("public_address") is not None:
                parsed = ipaddress.ip_address(location["public_address"])
                if not parsed.is_global:
                    raise ValueError("chain location address is not public")
                address = str(parsed)
            reports = c.get("protocol_reports", [])
            rewards = c.get("rewards", [])
            if (
                not isinstance(reports, list)
                or len(reports) > 16
                or any(not isinstance(r, dict) for r in reports)
            ):
                raise ValueError("invalid protocol reports")
            if (
                not isinstance(rewards, list)
                or len(rewards) > 64
                or any(not isinstance(r, dict) for r in rewards)
            ):
                raise ValueError("invalid reward history")
            protocol = (
                ", ".join(
                    f"v{public_number(r.get('version'))}/caps {public_number(r.get('capabilities'))}"
                    for r in reports
                )
                or "unknown"
            )
            realized = [r.get("realized_reward") for r in rewards]
            for realized_value in realized:
                if realized_value is not None:
                    amount(realized_value)
            reward = (
                amount(str(sum(int(value) for value in realized if value is not None)))
                if realized and all(value is not None for value in realized)
                else "unknown (incomplete reward evidence)"
            )
            lines.append(
                f"  protocol: {protocol} | client release: not broadcast | realized rewards: {reward} | observed public address: {address}"
            )
            lines.append(
                f"  chain: {public_number(c.get('weight'))} | {amount(c.get('active_stake'))} | {amount(c.get('held_stake'))} | {amount(c.get('returned_credit'))} | {production if production is not None else 'unknown'} | {location.get('country') if isinstance(location.get('country'), str) and re.fullmatch(r'[A-Z]{2}', location['country']) else 'unknown'}/{public_number(location.get('asn'))} | {score}"
            )
    return "\n".join(lines)
