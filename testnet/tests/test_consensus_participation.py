"""consensus-participation.py against a recorded validator log.

data/consensus-participation holds real public-testnet data of 2026-12-08
(epoch 9, term 3, 17 validators): ConfigParam 34 of the term, and lines of the
team validator's log. The log keeps every "We are validator" line of 03:00 to
08:50 UTC, and for session 1160 of each chain the first 500 certificate lines
and the validator's own leader windows. The OurLeaderWindowStarted lines are
cut down to the fields the tool reads; nothing else is edited.

The recorded lines are what makes the reproduced shuffle and the leader formula
falsifiable: the node printed its own position in 160 sessions (81 masterchain, 79
basechain) and its own
leader windows, and neither was produced by this tool. The synthetic logs below
cover the counting rules, with the session order taken from the tool.
"""

import argparse
import importlib.util
import json
import sys

import pytest
from testnet_support import DATA, SCRIPTS

SCRIPT = SCRIPTS / "consensus-participation.py"
spec = importlib.util.spec_from_file_location("consensus_participation", SCRIPT)
cp = importlib.util.module_from_spec(spec)
sys.modules["consensus_participation"] = cp  # dataclasses resolve their module through sys.modules
spec.loader.exec_module(cp)

FIXTURES = DATA / "consensus-participation"
CONFIG34 = FIXTURES / "config34-term3.b64"
LOG = FIXTURES / "validator-log-term3.txt"
OBSERVER_KEY = "9bc19d617eec"  # key-id prefix of the validator that wrote LOG
ALWAYS_SKIPS = "2fa24244e254"  # a validator that produced no block in the recorded window


@pytest.fixture(scope="module")
def rows():
    return cp.load_set(CONFIG34)


def run(capsys, *argv):
    status = cp.main([str(a) for a in argv])
    out = capsys.readouterr()
    return status, out.out, out.err


def observed(rows, log=LOG, since="", until=""):
    return cp.read_logs([log], len(rows), sum(r["weight"] for r in rows), since, until)


# --- the recorded log: order and leader formula against what the node itself printed ---


def test_reproduced_session_order_matches_every_logged_position(rows):
    seen = observed(rows)
    assert len(seen.self_positions) == 160
    assert {wc for wc, _, _, _ in seen.self_positions} == {cp.MASTERCHAIN, cp.BASECHAIN}
    # Many different positions, so a constant or identity order cannot pass.
    assert len({position for _, _, position, _ in seen.self_positions}) == 17
    me, checked = cp.Sessions(rows).check_order(seen)
    assert rows[me]["key_id"].lower().startswith(OBSERVER_KEY)
    assert checked == 160


def test_session_order_is_a_permutation_and_differs_between_chains(rows):
    weights = [r["weight"] for r in rows]
    master = cp.session_order(weights, cp.MASTERCHAIN, 1160)
    base = cp.session_order(weights, cp.BASECHAIN, 1160)
    assert sorted(master) == sorted(base) == list(range(17))
    assert master != base
    assert master != cp.session_order(weights, cp.MASTERCHAIN, 1161)


def test_leader_formula_gives_the_observer_its_own_logged_windows(rows):
    seen = observed(rows)
    assert len(seen.own_windows) == 12
    assert cp.window_sizes(seen, {}) == {cp.MASTERCHAIN: 4, cp.BASECHAIN: 16}
    names = cp.load_names(None, rows)
    result = cp.leader_skip(rows, names, seen, {}, margin=5.0, min_windows=1)
    assert result["self_check"] == {"sessions": 160, "own_leader_windows": 12}
    assert result["observer"] == OBSERVER_KEY


def test_wrong_window_size_fails_the_self_check(rows, capsys):
    status, out, err = run(capsys, "leader-skip", "--config34", CONFIG34, "--mc-slots-per-window", 16, LOG)
    assert status == 2 and out == ""
    assert "SELF-CHECK FAILED: the leader formula is wrong" in err


def test_set_of_another_term_fails_the_self_check(rows, capsys, tmp_path):
    """The same members in another order stand in for another term's ConfigParam 34."""
    seen = observed(rows)
    shuffled = rows[1:] + rows[:1]
    with pytest.raises(cp.Unusable, match="session order is wrong in"):
        cp.Sessions(shuffled).check_order(seen)


def test_log_of_a_validator_outside_the_set_is_refused(rows):
    seen = observed(rows)
    with pytest.raises(cp.Unusable, match="not in this ConfigParam 34"):
        cp.Sessions(rows[:5] + rows[6:] if rows[5]["key_id"].lower().startswith(OBSERVER_KEY)
                    else [r for r in rows if not r["key_id"].lower().startswith(OBSERVER_KEY)]).observer(seen)


def test_recorded_window_counts(rows, capsys):
    status, out, _ = run(capsys, "leader-skip", "--config34", CONFIG34, "--min-windows", 1, "--json", LOG)
    assert status == 0
    result = json.loads(out)
    assert result["version"] == "tos-testnet.consensus-participation.v1"
    master, base = result["chains"]["masterchain"], result["chains"]["basechain"]
    assert (master["slots"], master["skipped"], master["unresolved"], master["slots_per_leader_window"]) == (269, 28, 121, 4)
    assert (base["slots"], base["skipped"], base["unresolved"], base["slots_per_leader_window"]) == (261, 58, 143, 16)
    for chain in (master, base):
        assert sum(v["led"] for v in chain["validators"]) == chain["slots"]
        assert sum(v["skipped"] for v in chain["validators"]) == chain["skipped"]
        assert sum(v["unresolved"] for v in chain["validators"]) == chain["unresolved"]
        by_key = {v["key_id"][:12]: v for v in chain["validators"]}
        assert by_key[ALWAYS_SKIPS]["skip_percent"] == 100.0
        assert by_key[ALWAYS_SKIPS]["verdict"] == "over"
        assert chain["median_skip_percent"] == 0.0 and chain["limit_percent"] == 5.0


def test_certificates_report_on_the_recorded_log(rows, capsys):
    status, out, _ = run(capsys, "certificates", "--config34", CONFIG34, "--json", LOG)
    assert status == 0
    result = json.loads(out)
    for chain in result["chains"].values():
        shares = {v["key_id"][:12]: v["share_percent"] for v in chain["validators"]}
        assert shares[ALWAYS_SKIPS] == 0.0
        assert max(shares.values()) > 95
        # A certificate carries at least 2/3 of 17 equal weights: 12 votes.
        assert sum(shares.values()) >= 12 * 100 - 1


# --- synthetic logs: the counting rules ---


def stamp(second):
    return f"2026-12-08 10:{second // 60:02d}:{second % 60:02d}"


def self_line(rows, me, workchain, cc, second=0):
    import base64

    position = cp.session_order([r["weight"] for r in rows], workchain, cc).index(me)
    adnl = base64.b64encode(bytes.fromhex(rows[me]["adnl"])).decode()
    total = sum(r["weight"] for r in rows)
    return (f"[ 3][t1][{stamp(second)}.000000001][pool.cpp:369][!valgroup({workchain},8000000000000000).{cc}.SimplexPool]\t"
            f"Validator group started. We are validator {position} at {adnl} with weight {rows[me]['weight']} out of {total}")


def cert_line(workchain, cc, kind, slot, bitmap, second=1):
    body = f"SkipVote{{slot={slot}}}" if kind == "Skip" else f"{kind}Vote{{id={{{slot}, AAAA=, ?}}}}"
    return (f"[ 3][t1][{stamp(second)}.000000001][pool.cpp:1201][!valgroup({workchain},8000000000000000).{cc}.SimplexPool]\t"
            f"Obtained certificate for {body}: {bitmap}")


def window_line(workchain, cc, start, end, second=1):
    return (f"[ 3][t1][{stamp(second)}.000000001][BusRuntime.h:238][!valgroup({workchain},8000000000000000).{cc}.SimplexConsensus]\t"
            f"Published event tos::validator::consensus::OurLeaderWindowStarted{{start_slot={start}, end_slot={end}}}")


def synthetic(rows, tmp_path, skip_leaders, windows=40, size=4, cc=7, me=0, extra=()):
    """One masterchain session of `windows` leader windows per validator; the validators at the
    session positions in skip_leaders (position -> skipped windows) skip that many of theirs."""
    count = len(rows)
    order = cp.session_order([r["weight"] for r in rows], cp.MASTERCHAIN, cc)
    lines = [self_line(rows, me, cp.MASTERCHAIN, cc)]
    full = "V" * count
    for window in range(windows * count):
        position = window % count
        start = window * size
        if order[position] == me:
            lines.append(window_line(cp.MASTERCHAIN, cc, start, start + size))
        skipped = window // count < skip_leaders.get(position, 0)
        for slot in range(start, start + size):
            if skipped:
                lines.append(cert_line(cp.MASTERCHAIN, cc, "Skip", slot, full))
            else:
                lines.append(cert_line(cp.MASTERCHAIN, cc, "Notarize", slot, full))
                lines.append(cert_line(cp.MASTERCHAIN, cc, "Finalize", slot, full))
    lines.extend(extra)
    path = tmp_path / "node.log"
    path.write_text("\n".join(lines) + "\n")
    return path, order


def leader_report(capsys, rows, path, *options):
    status, out, err = run(capsys, "leader-skip", "--config34", CONFIG34, "--json", *options, path)
    assert status == 0, err
    chain = json.loads(out)["chains"]["masterchain"]
    return chain, {v["key_id"]: v for v in chain["validators"]}


def test_skips_are_charged_to_the_leader_of_the_slot(rows, capsys, tmp_path):
    path, order = synthetic(rows, tmp_path, {3: 40, 9: 10})
    chain, by_key = leader_report(capsys, rows, path)

    def key(position):
        return rows[order[position]]["key_id"].lower()

    assert by_key[key(3)]["skipped"] == by_key[key(3)]["led"] == 160
    assert by_key[key(9)]["skipped"] == 40 and by_key[key(9)]["skip_percent"] == 25.0
    assert all(v["skipped"] == 0 for k, v in by_key.items() if k not in (key(3), key(9)))
    assert chain["slots"] == 40 * 17 * 4


def test_limit_is_the_median_plus_margin_not_the_average(rows, capsys, tmp_path):
    """Five validators skip everything and one skips 15%. The average is above 30%, so an
    average-based limit would pass the 15% validator; the median is 0, the limit 5."""
    path, order = synthetic(rows, tmp_path, {0: 40, 1: 40, 2: 40, 3: 40, 4: 40, 5: 6}, me=order_me(rows, 7, 16))
    chain, by_key = leader_report(capsys, rows, path)
    assert chain["skipped_percent_of_slots"] > 30
    assert chain["median_skip_percent"] == 0.0 and chain["limit_percent"] == 5.0
    assert by_key[rows[order[5]]["key_id"].lower()]["skip_percent"] == 15.0
    assert by_key[rows[order[5]]["key_id"].lower()]["verdict"] == "over"
    assert sum(v["verdict"] == "over" for v in by_key.values()) == 6


def order_me(rows, cc, position):
    """The ConfigParam 34 index sitting at a session position, to pick an observer that does not skip."""
    return cp.session_order([r["weight"] for r in rows], cp.MASTERCHAIN, cc)[position]


def test_margin_boundary_is_inclusive(rows, capsys, tmp_path):
    path, order = synthetic(rows, tmp_path, {5: 2}, me=order_me(rows, 7, 16))  # 2 of 40 windows: exactly 5%
    key = rows[order[5]]["key_id"].lower()
    _, by_key = leader_report(capsys, rows, path)
    assert by_key[key]["skip_percent"] == 5.0 and by_key[key]["verdict"] == "ok"
    _, by_key = leader_report(capsys, rows, path, "--margin", 4.9)
    assert by_key[key]["verdict"] == "over"


def test_too_few_windows_gives_no_verdict_and_leaves_the_median_alone(rows, capsys, tmp_path):
    path, order = synthetic(rows, tmp_path, {5: 3}, windows=3, me=order_me(rows, 7, 16))
    chain, by_key = leader_report(capsys, rows, path)  # 3 windows each, 20 needed
    assert all(v["verdict"] is None for v in by_key.values())
    assert chain["median_skip_percent"] is None and chain["limit_percent"] is None
    chain, by_key = leader_report(capsys, rows, path, "--min-windows", 3)
    assert by_key[rows[order[5]]["key_id"].lower()]["verdict"] == "over"


def test_slot_outcome_is_only_what_the_certificates_prove():
    """A notarized slot without its own Finalize certificate is unresolved, with or without a
    Skip certificate: the node may finalize its block as the parent of a later finalized
    block, and a notarized slot may also get a Skip certificate."""
    assert cp.slot_outcome({"Skip": "V"}) == cp.SKIPPED
    assert cp.slot_outcome({"Notarize": "V", "Finalize": "V"}) == cp.BLOCK
    assert cp.slot_outcome({"Finalize": "V"}) == cp.BLOCK
    assert cp.slot_outcome({"Notarize": "V", "Finalize": "V", "Skip": "V"}) == cp.BLOCK
    assert cp.slot_outcome({"Notarize": "V"}) == cp.UNRESOLVED
    assert cp.slot_outcome({"Notarize": "V", "Skip": "V"}) == cp.UNRESOLVED


def test_notarized_slots_without_finalize_enter_no_rate(rows, capsys, tmp_path):
    """Slot 0 is notarized and skipped, slot 1 only notarized, both without a Finalize
    certificate of their own. Neither is a skip of its leader and neither is a block."""
    cc, full = 7, "V" * len(rows)
    order = cp.session_order([r["weight"] for r in rows], cp.MASTERCHAIN, cc)
    lines = [self_line(rows, order[16], cp.MASTERCHAIN, cc),
             cert_line(cp.MASTERCHAIN, cc, "Notarize", 0, full), cert_line(cp.MASTERCHAIN, cc, "Skip", 0, full),
             cert_line(cp.MASTERCHAIN, cc, "Notarize", 1, full),
             cert_line(cp.MASTERCHAIN, cc, "Notarize", 2, full), cert_line(cp.MASTERCHAIN, cc, "Finalize", 2, full),
             cert_line(cp.MASTERCHAIN, cc, "Skip", 3, full)]
    path = tmp_path / "node.log"
    path.write_text("\n".join(lines) + "\n")
    chain, by_key = leader_report(capsys, rows, path, "--mc-slots-per-window", 4, "--min-windows", 1)
    leader = by_key[rows[order[0]]["key_id"].lower()]
    assert (leader["led"], leader["skipped"], leader["unresolved"]) == (2, 1, 2)
    assert leader["skip_percent"] == 50.0
    assert (chain["slots"], chain["skipped"], chain["unresolved"]) == (2, 1, 2)


def test_session_without_its_start_line_is_not_counted(rows, capsys, tmp_path):
    """Certificates of a session whose order was never checked against a logged position."""
    full = "V" * len(rows)
    extra = [cert_line(cp.MASTERCHAIN, 999999, "Skip", slot, full) for slot in range(8)]
    path, _ = synthetic(rows, tmp_path, {}, extra=extra)
    status, out, _ = run(capsys, "leader-skip", "--config34", CONFIG34, "--json", path)
    result = json.loads(out)
    assert status == 0 and result["slots_of_unchecked_sessions"] == 8
    assert result["chains"]["masterchain"]["skipped"] == 0
    assert result["chains"]["masterchain"]["slots"] == 40 * 17 * 4
    status, out, _ = run(capsys, "certificates", "--config34", CONFIG34, "--json", path)
    assert json.loads(out)["slots_of_unchecked_sessions"] == 8


def test_lines_outside_the_sets_term_are_left_out(rows, capsys, tmp_path):
    """The recorded set is in force 2026-12-08 00:00 to 2026-12-09 00:00 UTC. A same-size set
    of the next term, with this validator at the same position, is told apart by time only."""
    vset = cp.load_validator_set(CONFIG34)
    assert (vset.since, vset.until) == (1796688000, 1796774400)
    assert vset.in_term("2026-12-08 00:00:00") and vset.in_term("2026-12-08 23:59:59")
    assert not vset.in_term("2026-12-07 23:59:59") and not vset.in_term("2026-12-09 00:00:00")
    cc, full = 8, "V" * len(rows)
    order = cp.session_order([r["weight"] for r in rows], cp.MASTERCHAIN, cc)
    next_term = [self_line(rows, order[16], cp.MASTERCHAIN, cc).replace("2026-12-08 10:", "2026-12-09 10:")]
    next_term += [cert_line(cp.MASTERCHAIN, cc, "Skip", slot, full).replace("2026-12-08 10:", "2026-12-09 10:")
                  for slot in range(8)]
    path, _ = synthetic(rows, tmp_path, {}, extra=next_term)
    status, out, _ = run(capsys, "leader-skip", "--config34", CONFIG34, "--json", path)
    result = json.loads(out)
    assert status == 0 and result["lines_outside_the_term"] == 9
    assert result["chains"]["masterchain"]["skipped"] == 0


def test_same_size_set_with_the_observer_in_place_passes_the_position_check(rows):
    """The documented limit: swapping two other members keeps the observer's position in
    every session, so the position check cannot see it. Only the term times separate such
    sets; this test pins the limit so the documentation stays honest."""
    seen = observed(rows)
    me = cp.Sessions(rows).observer(seen)
    a, b = [i for i in range(len(rows)) if i != me][:2]
    swapped = list(rows)
    swapped[a], swapped[b] = swapped[b], swapped[a]
    assert cp.Sessions(swapped).check_order(seen) == (me, 160)


@pytest.mark.parametrize("margin", ["nan", "inf", "-inf", "-1"])
def test_margin_must_be_finite_and_not_negative(capsys, margin):
    status, out, err = run(capsys, "leader-skip", "--config34", CONFIG34, f"--margin={margin}", LOG)
    assert status == 2 and out == "" and "--margin" in err


def test_set_with_fewer_masterchain_validators_is_refused(tmp_path, monkeypatch):
    real = cp.shared.decode_set
    monkeypatch.setattr(cp.shared, "decode_set", lambda cell: {**real(cell), "main": 16})
    with pytest.raises(cp.Unusable, match="16 of 17 validators are masterchain validators"):
        cp.load_validator_set(CONFIG34)


def independent_weighted_order(weights, workchain, cc):
    """The basechain draw written the other way: remove the picked member from a list."""
    gen = cp.SetPRNG(workchain, cc)
    left = list(enumerate(weights))
    order = []
    while left:
        point = gen.next_ranged(sum(w for _, w in left))
        for position, (index, weight) in enumerate(left):
            if point < weight:
                order.append(index)
                del left[position]
                break
            point -= weight
    return order


@pytest.mark.parametrize("count", [1, 2, 5, 17, 29])
def test_basechain_order_with_unequal_weights_matches_a_second_implementation(count):
    """Checks the hole arithmetic only: both use the same generator. The generator and the
    equal-weight order are anchored to the recorded log above; no recorded log with unequal
    weights exists yet."""
    weights = [(i * 7919) % 97 + 1 for i in range(count)]
    for cc in range(20):
        assert cp.session_order(weights, cp.BASECHAIN, cc) == independent_weighted_order(weights, cp.BASECHAIN, cc)


def test_certificates_of_another_set_and_outside_the_window_are_left_out(rows, capsys, tmp_path):
    extra = [
        cert_line(cp.MASTERCHAIN, 7, "Skip", 5000, "V" * 20),  # a 20-validator set
        cert_line(cp.MASTERCHAIN, 7, "Skip", 5001, "V" * 17, second=3000),  # 10:50:00
    ]
    path, _ = synthetic(rows, tmp_path, {}, extra=extra)
    status, out, _ = run(capsys, "leader-skip", "--config34", CONFIG34, "--json", "--until", "2026-12-08 10:30", path)
    result = json.loads(out)
    assert result["certificates_of_other_sets"] == 1
    assert result["chains"]["masterchain"]["skipped"] == 0
    status, out, _ = run(capsys, "leader-skip", "--config34", CONFIG34, "--json", path)
    assert json.loads(out)["chains"]["masterchain"]["skipped"] == 1


def test_window_without_a_session_start_is_refused(rows, capsys, tmp_path):
    path, _ = synthetic(rows, tmp_path, {})
    status, out, err = run(capsys, "leader-skip", "--config34", CONFIG34, "--since", "2026-12-08 10:00:01", path)
    assert status == 2 and out == ""
    assert "no 'We are validator' line" in err


def test_no_certificate_in_the_window_exits_1(rows, capsys, tmp_path):
    path, _ = synthetic(rows, tmp_path, {})
    status, out, err = run(capsys, "certificates", "--config34", CONFIG34, "--since", "2026-12-09 00:00", path)
    assert status == 1 and out == ""
    assert "no certificate of this validator set" in err


def test_certificate_share_counts_votes_by_session_position(rows, capsys, tmp_path):
    cc = 7
    order = cp.session_order([r["weight"] for r in rows], cp.MASTERCHAIN, cc)
    bitmap = "." + "V" * 16  # session position 0 never appears
    lines = [self_line(rows, order[16], cp.MASTERCHAIN, cc)]
    lines += [cert_line(cp.MASTERCHAIN, cc, "Notarize", slot, bitmap) for slot in range(10)]
    lines += [cert_line(cp.MASTERCHAIN, cc, "Skip", 99, "V" * 17)]  # skip certificates do not count
    path = tmp_path / "node.log"
    path.write_text("\n".join(lines) + "\n")
    status, out, _ = run(capsys, "certificates", "--config34", CONFIG34, "--json", path)
    chain = json.loads(out)["chains"]["masterchain"]
    assert chain["certificates"] == 10
    shares = {v["key_id"]: v["share_percent"] for v in chain["validators"]}
    assert shares[rows[order[0]]["key_id"].lower()] == 0.0
    assert all(share == 100.0 for key, share in shares.items() if key != rows[order[0]]["key_id"].lower())


# --- inputs ---


def test_members_lists_the_set_with_names(rows, capsys, tmp_path):
    names = tmp_path / "names.json"
    names.write_text(json.dumps({rows[0]["key_id"].upper(): "seat-a"}))
    status, out, _ = run(capsys, "members", "--config34", CONFIG34, "--names", names, "--json")
    result = json.loads(out)
    assert status == 0 and result["validators"] == 17
    assert result["members"][0]["name"] == "seat-a"
    assert result["members"][1]["name"] == rows[1]["key_id"][:12].lower()
    assert result["total_weight"] == sum(r["weight"] for r in rows)


@pytest.mark.parametrize("content, message", [
    ("[]", "expected a JSON object"),
    ("{not json", "names.json"),
])
def test_bad_names_file_is_refused(capsys, tmp_path, content, message):
    names = tmp_path / "names.json"
    names.write_text(content)
    status, out, err = run(capsys, "members", "--config34", CONFIG34, "--names", names)
    assert status == 2 and out == "" and message in err


def test_duplicate_names_are_refused(rows, capsys, tmp_path):
    names = tmp_path / "names.json"
    names.write_text(json.dumps({rows[0]["key_id"]: "same", rows[1]["key_id"]: "same"}))
    status, _, err = run(capsys, "members", "--config34", CONFIG34, "--names", names)
    assert status == 2 and "same name" in err


def test_bad_config34_is_refused(capsys, tmp_path):
    bad = tmp_path / "c34.b64"
    bad.write_text("bm90IGEgYm9j")
    status, out, err = run(capsys, "members", "--config34", bad)
    assert status == 2 and out == "" and "not a base64 ConfigParam 34 BOC" in err


def test_bad_time_is_refused(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cp.main(["leader-skip", "--config34", str(CONFIG34), "--since", "yesterday", str(LOG)])
    assert exit_info.value.code == 2


def test_gzip_log_is_read(rows, capsys, tmp_path):
    import gzip

    packed = tmp_path / "node.log.gz"
    with gzip.open(packed, "wt") as handle:
        handle.write(LOG.read_text())
    status, out, _ = run(capsys, "leader-skip", "--config34", CONFIG34, "--min-windows", 1, "--json", packed)
    assert status == 0 and json.loads(out)["chains"]["masterchain"]["slots"] == 269


# --- chain data: collect and produced ---
#
# chain-rpc-replies.json holds the node's real JSON-RPC replies of 2026-12-08 for four
# masterchain blocks and one basechain block, keyed "method|workchain|seqno": 396842 (its creator
# is served), 396843 and 396023 (they reference no new basechain block, so the proof names an
# earlier masterchain block; 396023 also opens a session), 397053 (signed through an empty
# candidate). The signature lists are emptied (40 kB each, never read); nothing else is edited.
#
# chain-blocks-term3.jsonl is a store written by `collect --slots` for the handover into term 3:
# masterchain 330400..330760 and basechain 438600..438720. The first 86 masterchain and 59
# basechain blocks belong to the term-2 set.

REPLIES = FIXTURES / "chain-rpc-replies.json"
STORE = FIXTURES / "chain-blocks-term3.jsonl"
NODE_A, NODE_B = "http://node-a.invalid/jsonRPC", "http://node-b.invalid/jsonRPC"
CREATOR_396842 = "f1d12e96a11c00cf"  # validator-id prefix of the creator the proof of 396842 holds
NEVER_CREATED = ("2fa24244e254", "383d4941b2db", "3c6c0f335c5b")  # no masterchain block in the excerpt


class FakeNodes:
    """Serves the recorded replies; nodes listed in `down` refuse every read."""

    def __init__(self, down=()):
        self.replies = json.loads(REPLIES.read_text())
        self.down, self.seen = set(down), []

    def __call__(self, url, payload, timeout):
        params = payload["params"]
        self.seen.append((url, payload["method"], params.get("seqno")))
        if url in self.down:
            raise OSError("connection refused")
        key = f"{payload['method']}|{params.get('workchain')}|{params.get('seqno')}"
        return json.loads(json.dumps(self.replies.get(key, {"error": {"message": "no such block", "data": {}}})))


def fake_rpc(nodes, urls=(NODE_A,)):
    return cp.Rpc(list(urls), post=nodes, pause=0, sleep=lambda _seconds: None)


class Clock:
    """A clock that only moves when the code under test sleeps."""

    def __init__(self):
        self.now, self.slept = 1000.0, []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(round(seconds, 6))
        self.now += seconds


class Refusing:
    """Refuses the first reads with HTTP 429, as the node does past its per-source budget, then
    serves the recorded replies. `starts` holds the clock time of every read."""

    def __init__(self, clock, refusals, retry_after=None, urls=(NODE_A,)):
        self.clock, self.left, self.retry_after, self.urls = clock, refusals, retry_after, set(urls)
        self.nodes, self.starts = FakeNodes(), []

    def __call__(self, url, payload, timeout):
        self.starts.append((url, self.clock()))
        if url in self.urls and self.left:
            self.left -= 1
            raise cp.RateLimited(self.retry_after)
        return self.nodes(url, payload, timeout)


def paced_rpc(post, clock, urls=(NODE_A,), rate=10.0):
    return cp.Rpc(list(urls), post=post, pause=0, rate=rate, clock=clock, sleep=clock.sleep)


def reply(key):
    return json.loads(REPLIES.read_text())[key]["result"]


def root_hash(seqno):
    import base64
    return base64.b64decode(reply(f"getBlockHeader|-1|{seqno}")["id"]["root_hash"])


def chain_record(rows, seqno, cc, creator=None, wc=None, **more):
    wc = cp.MASTERCHAIN if wc is None else wc
    return {"wc": wc, "seqno": seqno, "utime": 1796700000 + seqno, "cc": cc, "vlh": cp.list_hash(rows, wc, cc),
            "creator": creator, **more}


def write_store(tmp_path, records, name="store.jsonl"):
    path = tmp_path / name
    path.write_text("".join(json.dumps(record) + "\n" for record in records))
    return path


def produced_json(capsys, store, *argv):
    status, out, err = run(capsys, "produced", "--config34", CONFIG34, "--store", store, "--json", *argv)
    assert status == 0, err
    return json.loads(out)


def by_key(chain):
    return {row["key_id"][:12]: row for row in chain["validators"]}


def test_crc32c_check_value():
    assert cp.crc32c(b"123456789") == 0xE3069283


def test_list_hash_reproduces_the_header_field_of_real_blocks(rows):
    for key in ("getBlockHeader|-1|396842", "getBlockHeader|-1|397053", "getBlockHeader|0|545390"):
        header = reply(key)
        assert cp.list_hash(rows, header["id"]["workchain"], header["catchain_seqno"]) \
            == header["validator_list_hash_short"]


def test_list_hash_separates_a_same_size_set_with_two_members_swapped(rows):
    # The case one member's own position cannot detect: same size, same weights, the rest in place.
    swapped = [rows[0], rows[2], rows[1], *rows[3:]]
    header = reply("getBlockHeader|-1|396842")
    assert cp.list_hash(swapped, -1, header["catchain_seqno"]) != header["validator_list_hash_short"]
    assert cp.list_hash(rows, -1, header["catchain_seqno"] + 1) != header["validator_list_hash_short"]


def test_creator_is_read_from_the_proof_of_that_very_block(rows):
    import base64
    proof = base64.b64decode(reply("getShardBlockProof|0|545390")["links"][0]["proof"])
    creator = cp.creator_from_proof(proof, root_hash(396842))
    assert creator.startswith(CREATOR_396842)
    # Evidence the tool did not produce: the block's signatures are for slot 494 of session 1227,
    # and the creator is the leader of that slot.
    signed = reply("getMasterchainBlockSignatures|-1|396842")
    order = cp.session_order([row["weight"] for row in rows], cp.MASTERCHAIN, signed["cc_seqno"])
    assert (signed["cc_seqno"], signed["slot"]) == (1227, 494)
    assert creator == rows[order[(494 // 4) % len(rows)]]["id"]
    with pytest.raises(cp.Unusable, match="does not hash to the block"):
        cp.creator_from_proof(proof, root_hash(396843))
    at = proof.index(bytes.fromhex(creator))
    forged = proof[:at] + bytes([proof[at] ^ 1]) + proof[at + 1:]
    with pytest.raises(cp.Unusable, match="does not hash to the block"):
        cp.creator_from_proof(forged, root_hash(396842))
    with pytest.raises(cp.Unusable):
        cp.creator_from_proof(proof[:200], root_hash(396842))


def test_candidate_gives_the_parent_slot_and_whether_it_is_empty():
    import base64

    def candidate(seqno):
        return base64.b64decode(reply(f"getMasterchainBlockSignatures|-1|{seqno}")["candidate"])

    assert cp.decode_candidate(candidate(396842), root_hash(396842)) == (False, 493)
    assert cp.decode_candidate(candidate(396023), root_hash(396023)) == (False, None)  # opens a session
    assert cp.decode_candidate(candidate(397053), root_hash(397053)) == (True, 288)
    with pytest.raises(cp.Unusable, match="not for this block"):
        cp.decode_candidate(candidate(396842), root_hash(396843))
    with pytest.raises(cp.Unusable):
        cp.decode_candidate(candidate(396842)[:-1], root_hash(396842))


def test_fetch_block_records_the_header_the_creator_and_the_slot():
    record = cp.fetch_block(fake_rpc(FakeNodes()), cp.MASTERCHAIN, 396842, slots=True)
    assert record["creator"].startswith(CREATOR_396842)
    del record["creator"]
    assert record == {"wc": -1, "seqno": 396842, "utime": 1796734690, "cc": 1227, "vlh": 276000769,
                      "slot": 494, "pslot": 493, "empty": False}
    assert cp.fetch_block(fake_rpc(FakeNodes()), cp.BASECHAIN, 545390, slots=True) == {
        "wc": 0, "seqno": 545390, "utime": 1796734689, "cc": 1227, "vlh": 1922619661}


def test_creator_stays_unknown_when_the_proof_is_of_an_earlier_masterchain_block():
    # 396843 references the same basechain block as 396842, so the only proof is of 396842.
    record = cp.fetch_block(fake_rpc(FakeNodes()), cp.MASTERCHAIN, 396843, slots=False)
    assert record == {"wc": -1, "seqno": 396843, "utime": 1796734691, "cc": 1227, "vlh": 276000769, "creator": None}


def test_collect_resumes_and_does_not_fetch_a_held_block_again(tmp_path):
    store = tmp_path / "blocks.jsonl"
    nodes = FakeNodes()
    first = cp.collect(fake_rpc(nodes), store, cp.MASTERCHAIN, 396842, 396843, False, 2)
    assert (first["fetched"], first["already_held"], first["failed"]) == (2, 0, 0)
    reads = len(nodes.seen)
    again = cp.collect(fake_rpc(nodes), store, cp.MASTERCHAIN, 396842, 396843, False, 2)
    assert (again["fetched"], again["already_held"], again["failed"]) == (0, 2, 0)
    assert len(nodes.seen) == reads
    assert sorted(cp.load_store(store)) == [(-1, 396842), (-1, 396843)]


def test_collect_reports_blocks_it_could_not_fetch_and_fetches_them_on_the_next_run(tmp_path, capsys):
    store = tmp_path / "blocks.jsonl"
    nodes = FakeNodes()
    del nodes.replies["getBlockHeader|-1|396843"]
    result = cp.collect(fake_rpc(nodes), store, cp.MASTERCHAIN, 396842, 396843, False, 1)
    assert (result["fetched"], result["failed"]) == (1, 1)
    assert result["failures"][0].startswith("396843: getBlockHeader")
    result = cp.collect(fake_rpc(FakeNodes()), store, cp.MASTERCHAIN, 396842, 396843, False, 1)
    assert (result["fetched"], result["already_held"], result["failed"]) == (1, 1, 0)


def test_a_failed_read_is_retried_on_the_next_node(tmp_path):
    nodes = FakeNodes(down={NODE_A})
    result = cp.collect(fake_rpc(nodes, (NODE_A, NODE_B)), tmp_path / "s.jsonl", cp.MASTERCHAIN, 396842, 396842, False, 1)
    assert (result["fetched"], result["failed"]) == (1, 0)
    assert {url for url, _, _ in nodes.seen} == {NODE_A, NODE_B}
    nodes = FakeNodes(down={NODE_A, NODE_B})
    result = cp.collect(fake_rpc(nodes, (NODE_A, NODE_B)), tmp_path / "t.jsonl", cp.MASTERCHAIN, 396842, 396842, False, 1)
    assert (result["fetched"], result["failed"]) == (0, 1)


def test_reads_are_spread_over_the_nodes(tmp_path):
    nodes = FakeNodes()
    cp.collect(fake_rpc(nodes, (NODE_A, NODE_B)), tmp_path / "s.jsonl", cp.MASTERCHAIN, 396842, 396843, False, 1)
    assert {url for url, _, _ in nodes.seen} == {NODE_A, NODE_B}


def test_slots_are_added_to_a_held_block_without_reading_its_creator_again(tmp_path):
    store = tmp_path / "blocks.jsonl"
    cp.collect(fake_rpc(FakeNodes()), store, cp.MASTERCHAIN, 396842, 396842, False, 1)
    assert "slot" not in cp.load_store(store)[(-1, 396842)]
    nodes = FakeNodes()
    result = cp.collect(fake_rpc(nodes), store, cp.MASTERCHAIN, 396842, 396842, True, 1)
    assert result["fetched"] == 1
    assert [method for _, method, _ in nodes.seen] == ["getBlockHeader", "getMasterchainBlockSignatures"]
    record = cp.load_store(store)[(-1, 396842)]
    assert record["slot"] == 494 and record["creator"].startswith(CREATOR_396842)


def test_signatures_the_node_no_longer_serves_leave_the_slot_empty(tmp_path):
    nodes = FakeNodes()
    nodes.replies["getMasterchainBlockSignatures|-1|396842"] = {
        "error": {"code": -32004, "message": "BLOCK_UNAVAILABLE", "data": {"reason": "BLOCK_UNAVAILABLE"}}}
    record = cp.fetch_block(fake_rpc(nodes), cp.MASTERCHAIN, 396842, slots=True)
    assert record["slot"] is None and record["creator"].startswith(CREATOR_396842)
    nodes.replies["getMasterchainBlockSignatures|-1|396842"] = {"error": {"message": "timeout", "data": {}}}
    with pytest.raises(cp.RpcFailed):
        cp.fetch_block(fake_rpc(nodes), cp.MASTERCHAIN, 396842, slots=True)


def test_resuming_after_a_cut_off_write_leaves_a_store_that_loads(tmp_path, capsys):
    store = tmp_path / "blocks.jsonl"
    cp.collect(fake_rpc(FakeNodes()), store, cp.MASTERCHAIN, 396842, 396842, False, 1)
    whole = store.read_text()
    store.write_text(whole + '{"wc":-1,"seqno":3968')  # the run was interrupted in the middle of a line
    assert sorted(cp.load_store(store)) == [(-1, 396842)]
    result = cp.collect(fake_rpc(FakeNodes()), store, cp.MASTERCHAIN, 396842, 396843, False, 1)
    assert (result["fetched"], result["already_held"]) == (1, 1)
    assert sorted(cp.load_store(store)) == [(-1, 396842), (-1, 396843)]  # no repair by hand
    assert '"seqno":3968\n' not in store.read_text() and store.read_text().startswith(whole)
    status, out, err = run(capsys, "produced", "--config34", CONFIG34, "--store", store)
    assert status == 0, err


def test_a_whole_last_record_without_its_newline_is_kept(tmp_path):
    store = tmp_path / "blocks.jsonl"
    cp.collect(fake_rpc(FakeNodes()), store, cp.MASTERCHAIN, 396842, 396842, False, 1)
    store.write_text(store.read_text().rstrip("\n"))
    nodes = FakeNodes()
    result = cp.collect(fake_rpc(nodes), store, cp.MASTERCHAIN, 396842, 396843, False, 1)
    assert (result["fetched"], result["already_held"]) == (1, 1)
    assert sorted(cp.load_store(store)) == [(-1, 396842), (-1, 396843)]


def torn_store(tmp_path):
    store = tmp_path / "blocks.jsonl"
    cp.collect(fake_rpc(FakeNodes()), store, cp.MASTERCHAIN, 396842, 396842, False, 1)
    whole = store.read_bytes()
    store.write_bytes(whole + b'{"wc":-1,"seqno":3968')
    return store, whole


def test_a_failure_while_the_cut_off_tail_is_removed_leaves_the_store_as_it_was(tmp_path, monkeypatch):
    store, whole = torn_store(tmp_path)
    torn = store.read_bytes()

    def no_space(path, length):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(cp.os, "truncate", no_space)
    with pytest.raises(cp.Unusable, match="No space left"):
        cp.collect(fake_rpc(FakeNodes()), store, cp.MASTERCHAIN, 396842, 396843, False, 1)
    assert store.read_bytes() == torn and sorted(cp.load_store(store)) == [(-1, 396842)]
    monkeypatch.undo()
    cp.collect(fake_rpc(FakeNodes()), store, cp.MASTERCHAIN, 396842, 396843, False, 1)
    assert sorted(cp.load_store(store)) == [(-1, 396842), (-1, 396843)] and store.read_bytes().startswith(whole)


@pytest.mark.parametrize("tail", [b'{"wc":-1,"seqno":3968', b"", None])
def test_the_lines_before_the_tail_are_never_written_again(tmp_path, monkeypatch, tail):
    # tail None: the last record is whole and only lacks its newline. Any way of writing the
    # store other than appending to it or cutting its end off would put the old lines at risk.
    store, whole = torn_store(tmp_path)
    store.write_bytes(whole.rstrip(b"\n") if tail is None else whole + tail)
    opened = []
    real_open, real_path_open = open, type(store).open

    def watched(file, mode="r", *args, **kwargs):
        if str(file) == str(store):
            opened.append(mode)
            if "w" in mode or "+" in mode or "x" in mode:
                raise OSError("opened for rewriting")
        return real_open(file, mode, *args, **kwargs)

    def watched_path_open(self, mode="r", *args, **kwargs):
        return watched(self, mode, *args, **kwargs) if self == store else real_path_open(self, mode, *args, **kwargs)

    monkeypatch.setattr("builtins.open", watched)
    monkeypatch.setattr(type(store), "open", watched_path_open)
    monkeypatch.setattr(cp, "open", watched, raising=False)
    result = cp.collect(fake_rpc(FakeNodes()), store, cp.MASTERCHAIN, 396842, 396843, False, 1)
    monkeypatch.undo()
    assert (result["fetched"], result["already_held"]) == (1, 1)
    assert opened and all(mode in ("a", "ab", "r", "rb") for mode in opened)
    assert store.read_bytes().startswith(whole) and sorted(cp.load_store(store)) == [(-1, 396842), (-1, 396843)]


UNAVAILABLE = {"error": {"code": -32004, "message": "BLOCK_UNAVAILABLE", "data": {"reason": "BLOCK_UNAVAILABLE"}}}


def test_collecting_slots_again_asks_for_a_slot_that_was_not_served_and_keeps_the_creator(tmp_path):
    store = tmp_path / "blocks.jsonl"
    nodes = FakeNodes()
    nodes.replies["getMasterchainBlockSignatures|-1|396842"] = UNAVAILABLE
    first = cp.collect(fake_rpc(nodes), store, cp.MASTERCHAIN, 396842, 396843, True, 1)
    held = cp.load_store(store)
    assert first["fetched"] == 2 and held[(-1, 396842)]["slot"] is None and held[(-1, 396843)]["slot"] is not None
    # The same node again: the block is asked for, nothing has changed, nothing is written.
    before = store.read_bytes()
    nodes.seen.clear()
    again = cp.collect(fake_rpc(nodes), store, cp.MASTERCHAIN, 396842, 396843, True, 1)
    assert (again["fetched"], again["asked_again_and_still_without_slot"], again["already_held"]) == (0, 1, 1)
    assert store.read_bytes() == before and {seqno for _, _, seqno in nodes.seen} == {396842}
    # A node that serves the signatures: header and signatures only, and the stored creator stays.
    healthy = FakeNodes()
    for key in list(healthy.replies):
        if key.startswith(("getShards|", "getShardBlockProof|")):
            del healthy.replies[key]
    retry = cp.collect(fake_rpc(healthy), store, cp.MASTERCHAIN, 396842, 396843, True, 1)
    assert (retry["fetched"], retry["already_held"], retry["failed"]) == (1, 1, 0)
    assert [method for _, method, _ in healthy.seen] == ["getBlockHeader", "getMasterchainBlockSignatures"]
    record = cp.load_store(store)[(-1, 396842)]
    assert record["slot"] == 494 and record["creator"].startswith(CREATOR_396842)
    # Complete now: a further run reads nothing.
    idle = FakeNodes()
    assert cp.collect(fake_rpc(idle), store, cp.MASTERCHAIN, 396842, 396843, True, 1)["fetched"] == 0 and not idle.seen
    # Without --slots a record without a slot is complete as it is.
    nodes.seen.clear()
    plain = tmp_path / "plain.jsonl"
    cp.collect(fake_rpc(nodes), plain, cp.MASTERCHAIN, 396842, 396842, True, 1)
    nodes.seen.clear()
    assert cp.collect(fake_rpc(nodes), plain, cp.MASTERCHAIN, 396842, 396842, False, 1)["already_held"] == 1
    assert not nodes.seen


def test_a_broken_record_in_the_middle_is_refused_and_not_repaired(tmp_path):
    store = tmp_path / "blocks.jsonl"
    cp.collect(fake_rpc(FakeNodes()), store, cp.MASTERCHAIN, 396842, 396842, False, 1)
    lines = store.read_text().splitlines()
    broken = "\n".join([lines[0], '{"wc":-1,"seqno":3968', lines[1]]) + "\n"
    store.write_text(broken)
    with pytest.raises(cp.Unusable, match="line 2"):
        cp.load_store(store)
    with pytest.raises(cp.Unusable, match="line 2"):
        cp.collect(fake_rpc(FakeNodes()), store, cp.MASTERCHAIN, 396842, 396843, False, 1)
    assert store.read_text() == broken


def test_collect_command_finds_the_seqno_range_of_a_time_window(tmp_path, capsys, monkeypatch):
    # A node whose masterchain is blocks 1..40, one block a second from 12:00:00.
    def post(url, payload, timeout):
        method, params = payload["method"], payload["params"]
        if method == "getMasterchainInfo":
            return {"result": {"last": {"seqno": 40}}}
        if method == "getShards":
            return {"result": {"shards": []}}
        seqno = params["seqno"]
        return {"result": {"id": {"workchain": -1, "seqno": seqno, "root_hash": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="},
                           "gen_utime": 1796731200 + seqno, "catchain_seqno": 5, "validator_list_hash_short": 9}}

    monkeypatch.setattr(cp, "http_post", post)
    # No retry pause and no pacing: the node is a function.
    monkeypatch.setattr(cp.Rpc.__init__, "__defaults__",
                        (4, 30.0, post, 0, cp.DEFAULT_RATE, cp.time.monotonic, lambda _seconds: None))
    store = tmp_path / "blocks.jsonl"
    status, out, err = run(capsys, "collect", "--rpc", NODE_A, "--store", store,
                           "--since", "2026-12-08 12:00:10", "--until", "2026-12-08 12:00:20")
    assert status == 0, err
    # Blocks 10..19 are the window (until is exclusive); 9 and 20 are the blocks on either side
    # of it, which show offline that the store holds the whole window.
    assert sorted(seqno for _, seqno in cp.load_store(store)) == list(range(9, 21))


def test_recorded_store_counts_blocks_per_creator_and_leaves_out_the_other_set(rows, capsys):
    result = produced_json(capsys, STORE, "--min-blocks", "5", "--min-windows", "2")
    chain = result["chains"]["masterchain"]
    assert (chain["blocks"], chain["blocks_of_another_set"], chain["sessions"]) == (275, 86, 1)
    assert (chain["blocks_with_creator"], chain["blocks_whose_creator_the_node_does_not_serve"]) == (246, 29)
    assert chain["creators_outside_the_set"] == [] and chain["blocks_missing_from_the_store"] == 0
    seats = by_key(chain)
    assert sum(row["blocks_by_created_by"] for row in seats.values()) == 246
    # The 29 blocks whose creator the node does not serve have a slot, so they go to its leader.
    assert (chain["blocks_attributed_to_the_slot_leader"], chain["blocks_without_owner"]) == (29, 0)
    assert sum(row["blocks"] for row in seats.values()) == 275
    assert (seats["5c704aa740d9"]["blocks_by_created_by"], seats["5c704aa740d9"]["blocks_by_slot_leader"]) == (14, 10)
    assert [seats[key]["blocks"] for key in NEVER_CREATED] == [0, 0, 0]
    assert [seats[key]["verdict"] for key in NEVER_CREATED] == ["under"] * 3
    assert seats["1385ce3e5bd5"]["verdict"] == "under" and seats["2c722ab72a8d"]["verdict"] == "ok"  # 40% and 90%
    assert seats["835fc81e0ff9"]["blocks_by_created_by"] == 22 and seats["1385ce3e5bd5"]["blocks"] == 8
    # Counted without the tool: lines of the term-3 session that name this creator.
    lines = [json.loads(line) for line in STORE.read_text().splitlines()[1:]]
    creator = next(row["id"] for row in rows if row["key_id"].startswith("835fc81e0ff9"))
    assert sum(r["wc"] == -1 and r["cc"] == 1041 and r["creator"] == creator for r in lines) == 22


def test_recorded_store_slots(capsys):
    chain = produced_json(capsys, STORE, "--min-blocks", "5", "--min-windows", "2")["chains"]["masterchain"]
    slots = chain["slots"]
    assert (slots["present"], slots["passed_over"], slots["unresolved"]) == (326, 80, 7)
    assert slots["creators_checked_against_slot_leader"] == 246 and slots["blocks_before_which_the_window_starts"] == 0
    assert (slots["blocks_without_slot_after_the_last_slot_of_a_session"], slots["sessions_without_any_slot"]) == (0, 0)
    seats = by_key(chain)
    for key in NEVER_CREATED:  # six leader windows each, none with a candidate the chain kept
        assert (seats[key]["slots_present"], seats[key]["slots_passed_over"], seats[key]["slot_verdict"]) == (0, 24, "over")
    assert seats["1385ce3e5bd5"]["passed_over_percent_range"] == [33.33, 45.83]
    assert seats["87529f272423"]["slot_verdict"] == "inconclusive"  # 0 passed over, 3 of 24 unresolved
    assert seats["835fc81e0ff9"]["slot_verdict"] == "ok"


def test_recorded_store_basechain_gives_no_per_validator_figure(capsys):
    chain = produced_json(capsys, STORE)["chains"]["basechain"]
    assert (chain["blocks"], chain["blocks_of_another_set"], chain["sessions"]) == (62, 59, 1)
    assert chain["validators"] is None and "not available" in chain["creators"]


def test_wrong_slots_per_window_fails_the_creator_check(capsys):
    status, out, err = run(capsys, "produced", "--config34", CONFIG34, "--store", STORE, "--mc-slots-per-window", 3)
    assert status == 2 and out == "" and "SELF-CHECK FAILED" in err and "not by the leader of its slot" in err


def test_time_and_seqno_windows_select_blocks(capsys):
    # 330485 is the last block of the term-2 set; term 3 starts at 2026-12-08 00:00:13.
    chain = produced_json(capsys, STORE, "--until", "2026-12-08 00:00:13")["chains"]
    assert set(chain) == {"masterchain", "basechain"} and chain["masterchain"]["blocks"] == 0
    assert chain["masterchain"]["blocks_of_another_set"] == 86
    chain = produced_json(capsys, STORE, "--since", "2026-12-08 00:00:13")["chains"]["masterchain"]
    assert (chain["blocks"], chain["blocks_of_another_set"], chain["first_seqno"]) == (275, 0, 330486)
    chain = produced_json(capsys, STORE, "--since", "2026-12-08 00:00:13", "--from-seqno", 330486,
                          "--to-seqno", 330500)["chains"]["masterchain"]
    assert (chain["blocks"], chain["blocks_of_another_set"], chain["first_seqno"], chain["last_seqno"]) \
        == (15, 0, 330486, 330500)
    status, out, err = run(capsys, "produced", "--config34", CONFIG34, "--store", STORE, "--to-seqno", 330485)
    assert status == 1 and "no block of this validator set" in err


def test_blocks_missing_from_the_store_are_counted(rows, capsys, tmp_path):
    store = write_store(tmp_path, [chain_record(rows, n, 7, rows[0]["id"]) for n in (10, 11, 14)])
    assert produced_json(capsys, store)["chains"]["masterchain"]["blocks_missing_from_the_store"] == 2


def creators_store(rows, tmp_path, counts):
    records, seqno = [], 1000
    for index, count in enumerate(counts):
        for _ in range(count):
            records.append(chain_record(rows, seqno, 7, rows[index]["id"]))
            seqno += 1
    return write_store(tmp_path, records)


def test_block_limit_is_the_median_not_the_average(rows, capsys, tmp_path):
    # Five validators create nothing: the average is 70, the median 100. 90 is under the median's limit.
    store = creators_store(rows, tmp_path, [0] * 5 + [100] * 11 + [90])
    chain = produced_json(capsys, store, "--min-blocks", "100", "--block-margin", "5")["chains"]["masterchain"]
    assert (chain["median_blocks"], chain["under_limit_blocks"], chain["equal_share_blocks"]) == (100, 95.0, 70.0)
    verdicts = [row["verdict"] for row in sorted(chain["validators"], key=lambda r: r["blocks"])]
    assert verdicts == ["under"] * 5 + ["under"] + ["ok"] * 11
    assert rows[16]["key_id"][:12] in {k for k, row in by_key(chain).items() if row["blocks"] == 90}


def test_block_limit_boundary_is_inclusive(rows, capsys, tmp_path):
    store = creators_store(rows, tmp_path, [100] * 15 + [95, 94])
    seats = by_key(produced_json(capsys, store, "--min-blocks", "100", "--block-margin", "5")["chains"]["masterchain"])
    assert seats[rows[15]["key_id"][:12]]["verdict"] == "ok"      # exactly 95% of the median
    assert seats[rows[16]["key_id"][:12]]["verdict"] == "under"
    seats = by_key(produced_json(capsys, store, "--min-blocks", "100", "--block-margin", "6")["chains"]["masterchain"])
    assert seats[rows[16]["key_id"][:12]]["verdict"] == "ok"
    seats = by_key(produced_json(capsys, store, "--min-blocks", "100")["chains"]["masterchain"])
    assert seats[rows[16]["key_id"][:12]]["verdict"] == "ok"      # the default block limit is half the median


def test_no_block_verdict_until_the_median_has_enough_blocks(rows, capsys, tmp_path):
    store = creators_store(rows, tmp_path, [0] + [100] * 16)
    chain = produced_json(capsys, store)["chains"]["masterchain"]  # --min-blocks is 200 by default
    assert {row["verdict"] for row in chain["validators"]} == {None} and chain["under_limit_blocks"] is None
    chain = produced_json(capsys, store, "--min-blocks", "100")["chains"]["masterchain"]
    assert by_key(chain)[rows[0]["key_id"][:12]]["verdict"] == "under"  # creating nothing is no excuse


def test_creator_outside_the_set_and_unserved_creator_are_reported_not_dropped(rows, capsys, tmp_path):
    stranger = "ab" * 32
    records = [chain_record(rows, 1, 7, rows[0]["id"]), chain_record(rows, 2, 7, stranger),
               chain_record(rows, 3, 7, stranger), chain_record(rows, 4, 7, None)]
    store = write_store(tmp_path, records)
    chain = produced_json(capsys, store)["chains"]["masterchain"]
    assert chain["blocks_without_owner"] == 1
    assert chain["creators_outside_the_set"] == [{"key": "abababababab", "blocks": 2}]
    assert (chain["blocks"], chain["blocks_with_creator"], chain["blocks_whose_creator_the_node_does_not_serve"]) == (4, 1, 1)
    status, out, err = run(capsys, "produced", "--config34", CONFIG34, "--store", store)
    assert "creator abababababab is not in this set: 2 blocks" in out


def test_block_of_a_session_with_another_list_hash_is_left_out(rows, capsys, tmp_path):
    records = [chain_record(rows, 1, 7, rows[0]["id"]), chain_record(rows, 2, 7, rows[0]["id"])]
    records[1]["vlh"] ^= 1
    chain = produced_json(capsys, write_store(tmp_path, records))["chains"]["masterchain"]
    assert (chain["blocks"], chain["blocks_of_another_set"]) == (1, 1)
    assert by_key(chain)[rows[0]["key_id"][:12]]["blocks"] == 1


def test_names_label_the_produced_report(rows, capsys, tmp_path):
    names = tmp_path / "names.json"
    names.write_text(json.dumps({rows[0]["key_id"]: "alpha"}))
    store = write_store(tmp_path, [chain_record(rows, 1, 7, rows[0]["id"])])
    chain = produced_json(capsys, store, "--names", names)["chains"]["masterchain"]
    assert {row["name"] for row in chain["validators"] if row["blocks"]} == {"alpha"}
    assert rows[1]["key_id"][:12] in {row["name"] for row in chain["validators"]}


def slot_session(rows, cc, plan, first_seqno=101):
    """Records of one masterchain session from (slot, parent slot, empty) triples, each created by
    the leader of its slot, after one block of the session before."""
    order = cp.session_order([row["weight"] for row in rows], cp.MASTERCHAIN, cc)
    records = [chain_record(rows, first_seqno - 1, cc - 1, None, slot=50, pslot=49, empty=False)]
    for offset, (slot, parent, empty) in enumerate(plan):
        creator = rows[order[(slot // 4) % len(rows)]]["id"]
        records.append(chain_record(rows, first_seqno + offset, cc, creator, slot=slot, pslot=parent, empty=empty))
    return order, records


def test_slots_are_present_passed_over_or_unresolved_by_the_parent_rule(rows, capsys, tmp_path):
    #  slot 0 opens the session; 2's parent is 1; 9's parent is 4, so 3 is unresolved and 5..8 are
    #  passed over; 14's parent is 9 itself, so 10..13 are passed over.
    order, records = slot_session(rows, 7, [(0, None, False), (2, 1, False), (9, 4, False), (14, 9, False)])
    chain = produced_json(capsys, write_store(tmp_path, records), "--from-seqno", 101, "--min-windows", "1")["chains"]["masterchain"]
    seats = by_key(chain)

    def seat(position):
        row = seats[rows[order[position]]["key_id"][:12]]
        return row["slots_present"], row["slots_passed_over"], row["slots_unresolved"]

    assert [seat(p) for p in range(4)] == [(3, 0, 1), (1, 3, 0), (1, 3, 0), (1, 2, 0)]
    assert (chain["slots"]["present"], chain["slots"]["passed_over"], chain["slots"]["unresolved"]) == (6, 8, 1)
    first = seats[rows[order[0]]["key_id"][:12]]
    assert first["passed_over_percent"] == 0.0 and first["passed_over_percent_range"] == [0.0, 25.0]
    assert seats[rows[order[1]]["key_id"][:12]]["passed_over_percent_range"] == [75.0, 75.0]
    assert seats[rows[order[3]]["key_id"][:12]]["slot_verdict"] is None  # led 3 slots, fewer than one window


def test_slots_before_the_first_block_of_a_session_are_passed_over(rows, capsys, tmp_path):
    order, records = slot_session(rows, 7, [(5, None, False)])
    chain = produced_json(capsys, write_store(tmp_path, records), "--from-seqno", 101)["chains"]["masterchain"]
    seats = by_key(chain)
    assert seats[rows[order[0]]["key_id"][:12]]["slots_passed_over"] == 4
    assert (seats[rows[order[1]]["key_id"][:12]]["slots_passed_over"], seats[rows[order[1]]["key_id"][:12]]["slots_present"]) == (1, 1)


def test_window_that_starts_inside_a_session_counts_nothing_before_the_first_parent(rows, capsys, tmp_path):
    order, records = slot_session(rows, 7, [(0, None, False), (2, 1, False), (9, 4, False)])
    chain = produced_json(capsys, write_store(tmp_path, [records[3]]))["chains"]["masterchain"]
    slots = chain["slots"]  # slot 9, its parent 4 and the four slots between them; nothing before 4
    assert (slots["present"], slots["passed_over"], slots["unresolved"]) == (2, 4, 0)
    assert slots["blocks_before_which_the_window_starts"] == 1


def test_block_of_the_session_stored_before_the_window_anchors_the_first_block_in_it(rows, capsys, tmp_path):
    order, records = slot_session(rows, 7, [(0, None, False), (2, 1, False), (9, 4, False)])
    chain = produced_json(capsys, write_store(tmp_path, records), "--from-seqno", 103)["chains"]["masterchain"]
    slots = chain["slots"]  # as above, and slot 3 between the stored slot 2 and the parent 4
    assert (slots["present"], slots["passed_over"], slots["unresolved"]) == (2, 4, 1)
    assert slots["blocks_before_which_the_window_starts"] == 0


def rotation(rows, never, murky):
    """One full rotation of 17 leader windows: every leader fills its four slots, except `never`
    (no candidate at all) and `murky` (only its last slot is the parent of the next block)."""
    order = cp.session_order([row["weight"] for row in rows], cp.MASTERCHAIN, 7)
    plan, last = [], None
    for window in range(len(rows)):
        if window in (never, murky):
            continue
        for slot in range(4 * window, 4 * window + 4):
            parent = last
            if slot % 4 == 0 and window - 1 == murky:
                parent = slot - 1
            plan.append((slot, parent, False))
            last = slot
    return order, slot_session(rows, 7, plan)[1]


def test_slot_verdict_is_over_ok_or_inconclusive(rows, capsys, tmp_path):
    order, records = rotation(rows, never=5, murky=9)
    chain = produced_json(capsys, write_store(tmp_path, records), "--from-seqno", 101, "--min-windows", "1",
                          "--min-blocks", "1")["chains"]["masterchain"]
    seats = by_key(chain)
    never, murky, fine = (seats[rows[order[p]]["key_id"][:12]] for p in (5, 9, 0))
    assert (never["slots_passed_over"], never["passed_over_percent_range"], never["slot_verdict"]) == (4, [100.0, 100.0], "over")
    assert (murky["slots_present"], murky["slots_unresolved"]) == (1, 3)
    assert (murky["passed_over_percent_range"], murky["slot_verdict"]) == ([0.0, 75.0], "inconclusive")
    assert (fine["slots_present"], fine["slot_verdict"]) == (4, "ok")
    assert chain["slots"]["limit_percent_range"] == [5.0, 5.0]
    assert (never["verdict"], fine["verdict"]) == ("under", "ok")


def test_unresolved_slots_widen_the_limit_they_are_judged_against(rows, capsys, tmp_path):
    # Every leader has two slots present and two unresolved (0%..50%), except position 5: two
    # present, two passed over, exactly 50%. That is far above the lowest limit (5%) but not
    # above the highest (55%), so it is not provably over.
    order = cp.session_order([row["weight"] for row in rows], cp.MASTERCHAIN, 7)
    plan = [(0, None, False)]
    for window in range(2, len(rows) + 1):
        plan.append((4 * window, 21 if window == 6 else 4 * window - 1, False))
        if window == 5:
            plan.append((21, 20, False))
    records = slot_session(rows, 7, plan)[1]
    chain = produced_json(capsys, write_store(tmp_path, records), "--from-seqno", 101, "--min-windows", "1")["chains"]["masterchain"]
    assert chain["slots"]["limit_percent_range"] == [5.0, 55.0]
    half = by_key(chain)[rows[order[5]]["key_id"][:12]]
    assert (half["slots_present"], half["slots_passed_over"], half["slots_unresolved"]) == (2, 2, 0)
    assert (half["passed_over_percent_range"], half["slot_verdict"]) == ([50.0, 50.0], "inconclusive")


def unknown_fate(rows, completion=None):
    """One rotation and a block. Positions 1..7 lead slots 4..31. As recorded (completion None)
    nothing is on record for them: the block in slot 33 has its parent in slot 32. Completed
    "present", every one of those slots holds a block; completed "passed", the block in slot 32
    has slot 0 as its parent. Positions 8..15 fill their slots; position 16 fills two of four."""
    plan = [(0, None, False)]
    if completion == "present":
        plan += [(slot, slot - 1, False) for slot in range(1, 32)]
    plan += [(32, {None: None, "present": 31, "passed": 0}[completion], False)] if completion else []
    plan += [(33, 32, False)] + [(slot, slot - 1, False) for slot in range(34, 66)] + [(68, 65, False)]
    return slot_session(rows, 7, plan)


def test_validator_with_only_unresolved_slots_is_part_of_the_median_as_0_to_100(rows, capsys, tmp_path):
    order, records = unknown_fate(rows)
    chain = produced_json(capsys, write_store(tmp_path, records), "--from-seqno", 101, "--min-windows", "1")["chains"]["masterchain"]
    seats = by_key(chain)
    unknown = seats[rows[order[3]]["key_id"][:12]]
    assert (unknown["slots_present"], unknown["slots_passed_over"], unknown["slots_unresolved"]) == (0, 0, 4)
    assert (unknown["passed_over_percent"], unknown["passed_over_percent_range"]) == (None, [0.0, 100.0])
    assert unknown["slot_verdict"] == "inconclusive"
    # Seven such validators put the median's highest rate at 50%, so 50% is not provably over.
    assert chain["slots"]["limit_percent_range"] == [5.0, 55.0]
    half = seats[rows[order[16]]["key_id"][:12]]
    assert (half["passed_over_percent_range"], half["slot_verdict"]) == ([50.0, 50.0], "inconclusive")


@pytest.mark.parametrize("completion,verdict", [("present", "over"), ("passed", "ok")])
def test_the_unknown_slots_decide_the_verdict_once_they_are_known(rows, capsys, tmp_path, completion, verdict):
    # The same chain with the unknown slots filled in either way: the 50% validator is over the
    # limit in one and within it in the other, which is why it is inconclusive above.
    order, records = unknown_fate(rows, completion)
    chain = produced_json(capsys, write_store(tmp_path, records), "--from-seqno", 101, "--min-windows", "1")["chains"]["masterchain"]
    half = by_key(chain)[rows[order[16]]["key_id"][:12]]
    assert (half["passed_over_percent_range"], half["slot_verdict"]) == ([50.0, 50.0], verdict)
    assert chain["slots"]["unresolved"] == 0


def without_slots(records, order, rows, position):
    creator = rows[order[position]]["id"]
    return [dict(r, slot=None, pslot=None, empty=None) if r["creator"] == creator and r["cc"] == 7 else r
            for r in records]


def test_blocks_whose_slot_is_missing_are_unresolved_not_passed_over(rows, capsys, tmp_path):
    # Every leader fills its four slots; the node serves no signatures for position 5's blocks.
    order, records = rotation(rows, never=None, murky=None)
    records = without_slots(records, order, rows, 5)
    chain = produced_json(capsys, write_store(tmp_path, records), "--from-seqno", 101, "--min-windows", "1",
                          "--min-blocks", "1")["chains"]["masterchain"]
    blind = by_key(chain)[rows[order[5]]["key_id"][:12]]
    # Its last slot is the parent of the next block; the other three could be anything.
    assert (blind["slots_present"], blind["slots_passed_over"], blind["slots_unresolved"]) == (1, 0, 3)
    assert (blind["passed_over_percent_range"], blind["slot_verdict"]) == ([0.0, 75.0], "inconclusive")
    assert (blind["blocks"], blind["verdict"]) == (4, "ok")
    assert chain["slots"]["blocks_with_slot"] == 64


def test_blocks_without_slot_at_the_end_of_a_session_withhold_every_slot_verdict(rows, capsys, tmp_path):
    order, records = rotation(rows, never=5, murky=None)
    full = produced_json(capsys, write_store(tmp_path, records), "--from-seqno", 101, "--min-windows", "1")
    assert by_key(full["chains"]["masterchain"])[rows[order[5]]["key_id"][:12]]["slot_verdict"] == "over"
    records = without_slots(records, order, rows, 16)  # the last leader of the session
    chain = produced_json(capsys, write_store(tmp_path, records), "--from-seqno", 101, "--min-windows", "1")["chains"]["masterchain"]
    assert chain["slots"]["blocks_without_slot_after_the_last_slot_of_a_session"] == 4
    assert {row["slot_verdict"] for row in chain["validators"]} <= {"inconclusive", None}
    status, out, err = run(capsys, "produced", "--config34", CONFIG34, "--store", write_store(tmp_path, records),
                           "--from-seqno", 101, "--min-windows", 1)
    assert "no slot verdict; run collect --slots again" in out and "OVER LIMIT" not in out


def test_session_without_any_slot_is_outside_the_slot_figures_and_counted(rows, capsys, tmp_path):
    order, records = rotation(rows, never=5, murky=None)
    later = [chain_record(rows, records[-1]["seqno"] + 1 + n, 8, rows[0]["id"]) for n in range(3)]
    chain = produced_json(capsys, write_store(tmp_path, records + later), "--from-seqno", 101, "--min-windows", "1")["chains"]["masterchain"]
    assert chain["slots"]["sessions_without_any_slot"] == 1
    assert by_key(chain)[rows[order[5]]["key_id"][:12]]["slot_verdict"] == "over"


def test_parent_that_leaves_no_room_for_the_blocks_between_is_refused(rows, capsys, tmp_path):
    # Two blocks without a slot lie between slot 0 and the block in slot 9, whose parent is slot 0.
    order, records = slot_session(rows, 7, [(0, None, False), (3, 0, False), (5, 3, False), (9, 0, False)])
    records[2].update(slot=None, pslot=None)
    records[3].update(slot=None, pslot=None)
    status, out, err = run(capsys, "produced", "--config34", CONFIG34, "--store", write_store(tmp_path, records),
                           "--from-seqno", 101)
    assert status == 2 and out == "" and "do not form a chain" in err


def test_highest_median():
    assert cp.highest_median([200] * 17, 0) == 200
    assert cp.highest_median([200] * 17, 200) == 222   # nine values share the 200
    assert cp.highest_median([0, 0, 10, 10, 10], 5) == 11  # the three highest are raised: 3 * 1 <= 5 < 3 * 2
    assert cp.highest_median([1, 2, 3, 4], 0) == 3     # even count: an upper bound


def test_unserved_creators_concentrated_on_one_validator_do_not_make_it_under(rows, capsys, tmp_path):
    # Every validator created 200 blocks; the node serves no creator for one validator's 200.
    records, seqno = [], 1000
    for index in range(len(rows)):
        for _ in range(200):
            records.append(chain_record(rows, seqno, 7, None if index == 0 else rows[index]["id"]))
            seqno += 1
    chain = produced_json(capsys, write_store(tmp_path, records))["chains"]["masterchain"]
    assert (chain["blocks_without_owner"], chain["median_blocks"], chain["median_blocks_at_most"]) == (200, 200, 222.0)
    seats = by_key(chain)
    assert (seats[rows[0]["key_id"][:12]]["blocks"], seats[rows[0]["key_id"][:12]]["verdict"]) == (0, "inconclusive")
    assert {seats[row["key_id"][:12]]["verdict"] for row in rows[1:]} == {"ok"}
    # The same when those blocks are missing from the store altogether.
    held = [r for r in records if r["creator"] or r["seqno"] in (1000, 1199)]
    chain = produced_json(capsys, write_store(tmp_path, held))["chains"]["masterchain"]
    assert (chain["blocks_missing_from_the_store"], chain["blocks_without_owner"]) == (198, 200)
    assert by_key(chain)[rows[0]["key_id"][:12]]["verdict"] == "inconclusive"


def edge_case(rows, counts, absent, at_end):
    """Blocks 1000.. in runs per validator, in the order given, or reversed when at_end. The
    records of the validators listed in `absent` are left out of the store."""
    runs = list(enumerate(counts))
    if at_end:
        runs.reverse()
    records, seqno = [], 1000
    for index, count in runs:
        for _ in range(count):
            if index not in absent:
                records.append(chain_record(rows, seqno, 7, rows[index]["id"]))
            seqno += 1
    return records, seqno - 1


@pytest.mark.parametrize("at_end", [False, True])
def test_records_missing_at_an_edge_of_the_requested_seqnos_are_blocks_without_owner(rows, capsys, tmp_path, at_end):
    # Asked for: 1000..4399, in which every validator created 200 blocks. The store lacks the
    # first validator's 200, which are the first (or the last) blocks of the range.
    records, last = edge_case(rows, [200] * 17, {0}, at_end)
    chain = produced_json(capsys, write_store(tmp_path, records), "--from-seqno", "1000", "--to-seqno", str(last))["chains"]["masterchain"]
    assert (chain["first_seqno"], chain["last_seqno"]) == (1000, 4399)  # the range asked for, not the range held
    assert (chain["blocks_missing_from_the_store"], chain["blocks_without_owner"]) == (200, 200)
    seat = by_key(chain)[rows[0]["key_id"][:12]]
    assert (seat["blocks"], seat["verdict"]) == (0, "inconclusive")  # not "under": the 200 may be its own
    # With the whole range in the store the same validator is within the limit.
    records, last = edge_case(rows, [200] * 17, set(), at_end)
    chain = produced_json(capsys, write_store(tmp_path, records), "--from-seqno", "1000", "--to-seqno", str(last))["chains"]["masterchain"]
    assert by_key(chain)[rows[0]["key_id"][:12]]["verdict"] == "ok" and chain["blocks_missing_from_the_store"] == 0


@pytest.mark.parametrize("at_end", [False, True])
def test_records_missing_at_an_edge_can_also_hide_that_a_validator_is_under(rows, capsys, tmp_path, at_end):
    # One validator created 105 blocks, the others 500 each, of which 300 each lie in a part of
    # the requested range that the store lacks. What is held says 105 against a median of 200.
    held = edge_case(rows, [105] + [200] * 16, set(), False)[0]
    shift = 0 if at_end else 4800
    for record in held:
        record["seqno"] += shift
    absent = [chain_record(rows, (1000 + len(held) if at_end else 1000) + n, 7, rows[1 + n // 300]["id"]) for n in range(4800)]
    bounds = ("--from-seqno", "1000", "--to-seqno", str(1000 + len(held) + 4800 - 1))
    chain = produced_json(capsys, write_store(tmp_path, held), *bounds)["chains"]["masterchain"]
    assert (chain["blocks_missing_from_the_store"], chain["median_blocks"]) == (4800, 200)
    assert by_key(chain)[rows[0]["key_id"][:12]]["verdict"] == "inconclusive"  # not "ok"
    chain = produced_json(capsys, write_store(tmp_path, held + absent), *bounds)["chains"]["masterchain"]
    assert (chain["blocks_missing_from_the_store"], chain["median_blocks"]) == (0, 500)
    assert by_key(chain)[rows[0]["key_id"][:12]]["verdict"] == "under"


def test_time_window_gets_verdicts_only_if_the_store_holds_the_blocks_on_either_side_of_it(rows, capsys, tmp_path):
    # chain_record stamps block n with 1796700000 + n: the window below is blocks 1200..4199.
    records, last = edge_case(rows, [200] * 17, set(), False)
    window = ("--since", "2026-12-08 03:40:00", "--until", "2026-12-08 04:30:00")
    inside = [r for r in records if 1200 <= r["seqno"] <= 4199]
    cases = {(True, True): inside + [records[199], records[3200]], (False, True): inside + [records[3200]],
             (True, False): inside + [records[199]], (False, False): inside}
    for (starts, ends), held in cases.items():
        chain = produced_json(capsys, write_store(tmp_path, held), *window)["chains"]["masterchain"]
        assert (chain["first_seqno"], chain["last_seqno"], chain["blocks"]) == (1200, 4199, 3000)
        assert (chain["store_reaches_the_start_of_the_window"], chain["store_reaches_the_end_of_the_window"]) == (starts, ends)
        verdicts = {row["verdict"] for row in chain["validators"]}
        # The first validator's blocks are all before the window: it is under, if the window is whole.
        assert verdicts == ({"ok", "under"} if starts and ends else {None})
    status, out, err = run(capsys, "produced", "--config34", CONFIG34, "--store", write_store(tmp_path, inside), *window)
    assert out.count("PART OF THE WINDOW ONLY, no verdict") == 2 and "UNDER LIMIT" not in out
    # The block held on the other side must be the neighbour, and on the other side.
    far = inside + [records[150], records[3300]]
    chain = produced_json(capsys, write_store(tmp_path, far), *window)["chains"]["masterchain"]
    assert (chain["store_reaches_the_start_of_the_window"], chain["store_reaches_the_end_of_the_window"]) == (False, False)
    # A seqno bound settles its edge: what is missing inside it is counted instead.
    chain = produced_json(capsys, write_store(tmp_path, inside), *window, "--from-seqno", "1200", "--to-seqno", "4199")["chains"]["masterchain"]
    assert {row["verdict"] for row in chain["validators"]} == {"ok", "under"}


def test_slot_verdicts_too_need_the_whole_time_window(rows, capsys, tmp_path):
    order, records = rotation(rows, never=5, murky=None)
    stamp = cp._utc(records[1]["utime"])  # the window starts at the second block
    args = ("--since", stamp, "--min-windows", "1")
    chain = produced_json(capsys, write_store(tmp_path, records), *args)["chains"]["masterchain"]
    assert chain["store_reaches_the_start_of_the_window"] is True
    assert by_key(chain)[rows[order[5]]["key_id"][:12]]["slot_verdict"] == "over"
    chain = produced_json(capsys, write_store(tmp_path, records[1:]), *args)["chains"]["masterchain"]
    assert chain["store_reaches_the_start_of_the_window"] is False
    assert {row["slot_verdict"] for row in chain["validators"]} == {None}


def test_basechain_blocks_have_no_slot_to_ask_for_again(tmp_path):
    store = tmp_path / "blocks.jsonl"
    assert cp.collect(fake_rpc(FakeNodes()), store, cp.BASECHAIN, 545390, 545390, True, 1)["fetched"] == 1
    idle = FakeNodes()
    assert cp.collect(fake_rpc(idle), store, cp.BASECHAIN, 545390, 545390, True, 1)["already_held"] == 1
    assert not idle.seen


def test_a_missing_record_withholds_the_slot_verdicts(rows, capsys, tmp_path):
    order, records = rotation(rows, never=5, murky=None)
    args = ("--from-seqno", "101", "--to-seqno", str(records[-1]["seqno"] + 3), "--min-windows", "1")
    chain = produced_json(capsys, write_store(tmp_path, records), *args)["chains"]["masterchain"]
    assert chain["blocks_missing_from_the_store"] == 3
    assert {row["slot_verdict"] for row in chain["validators"]} == {"inconclusive"}


def test_too_few_ownerless_blocks_to_matter_leave_the_verdicts_alone(rows, capsys, tmp_path):
    counts = [0, 90] + [200] * 15
    store = creators_store(rows, tmp_path, counts)
    extra = [chain_record(rows, 1000 + sum(counts) + n, 7, None) for n in range(20)]
    store.write_text(store.read_text() + "".join(json.dumps(r) + "\n" for r in extra))
    chain = produced_json(capsys, store)["chains"]["masterchain"]
    assert (chain["blocks_missing_from_the_store"], chain["blocks_without_owner"]) == (0, 20)
    seats = by_key(chain)
    # 0 + 20 is still under half the median; 90 could be 110 with the ownerless blocks, which is not.
    assert seats[rows[0]["key_id"][:12]]["verdict"] == "under"
    assert seats[rows[1]["key_id"][:12]]["verdict"] == "inconclusive"
    assert seats[rows[2]["key_id"][:12]]["verdict"] == "ok"


def test_ownerless_blocks_can_raise_the_median_a_validator_is_measured_against(rows, capsys, tmp_path):
    counts = [0, 105] + [200] * 15
    store = creators_store(rows, tmp_path, counts)
    extra = [chain_record(rows, 1000 + sum(counts) + n, 7, None) for n in range(180)]
    store.write_text(store.read_text() + "".join(json.dumps(r) + "\n" for r in extra))
    chain = produced_json(capsys, store)["chains"]["masterchain"]
    assert (chain["median_blocks"], chain["median_blocks_at_most"]) == (200, 220.0)
    # 105 is above half of 200 but not above half of the 220 the median could be.
    assert by_key(chain)[rows[1]["key_id"][:12]]["verdict"] == "inconclusive"
    assert by_key(chain)[rows[2]["key_id"][:12]]["verdict"] == "ok"


def test_unserved_creator_with_a_slot_goes_to_the_slot_leader_but_not_through_an_empty_candidate(rows, capsys, tmp_path):
    order, records = slot_session(rows, 7, [(0, None, False), (1, 0, False), (4, 1, False), (5, 4, True)])
    for record in records[2:]:
        record["creator"] = None
    chain = produced_json(capsys, write_store(tmp_path, records), "--from-seqno", 101)["chains"]["masterchain"]
    seats = by_key(chain)
    first, second = (seats[rows[order[p]]["key_id"][:12]] for p in (0, 1))
    assert (first["blocks_by_created_by"], first["blocks_by_slot_leader"], first["blocks"]) == (1, 1, 2)
    assert (second["blocks_by_created_by"], second["blocks_by_slot_leader"]) == (0, 1)
    assert (chain["blocks_attributed_to_the_slot_leader"], chain["blocks_without_owner"]) == (2, 1)


def test_slots_that_do_not_form_a_chain_are_refused(rows, capsys, tmp_path):
    for plan, message in (([(0, None, False), (5, 7, False)], "do not form a chain"),
                          ([(4, None, False), (9, 2, False)], "do not form a chain"),
                          ([(0, None, False), (5, None, False)], "no parent candidate")):
        order, records = slot_session(rows, 7, plan)
        status, out, err = run(capsys, "produced", "--config34", CONFIG34, "--store", write_store(tmp_path, records),
                               "--from-seqno", 101)
        assert status == 2 and out == "" and message in err


def test_block_created_by_another_than_its_slot_leader_is_refused(rows, capsys, tmp_path):
    order, records = slot_session(rows, 7, [(0, None, False), (1, 0, False)])
    records[2]["creator"] = rows[order[1]]["id"]
    status, out, err = run(capsys, "produced", "--config34", CONFIG34, "--store", write_store(tmp_path, records))
    assert status == 2 and out == "" and "not by the leader of its slot" in err
    records[2]["empty"] = True  # an empty candidate finalizes an earlier slot's block: no such check
    chain = produced_json(capsys, write_store(tmp_path, records), "--from-seqno", 101)["chains"]["masterchain"]
    assert chain["slots"]["present"] == 2


@pytest.mark.parametrize("option,value", [("--margin", "nan"), ("--margin", "inf"), ("--margin", "-1"),
                                          ("--block-margin", "nan"), ("--block-margin", "-1"),
                                          ("--block-margin", "100")])
def test_produced_margins_must_be_finite_and_in_range(capsys, option, value):
    status, out, err = run(capsys, "produced", "--config34", CONFIG34, "--store", STORE, option, value)
    assert status == 2 and out == "" and option in err


def test_produced_text_report_names_what_was_left_out(capsys):
    status, out, err = run(capsys, "produced", "--config34", CONFIG34, "--store", STORE, "--min-blocks", 5,
                           "--min-windows", 2)
    assert status == 0
    assert "275 of this set in 1 sessions, 86 of another set left out" in out
    assert "not served by the node for 29" in out and "UNDER LIMIT" in out and "OVER LIMIT" in out
    assert "basechain: blocks 438600..438720: 62 of this set" in out and "creators not available" in out


def test_logged_reports_say_they_are_indicative(rows, capsys):
    status, out, err = run(capsys, "leader-skip", "--config34", CONFIG34, LOG)
    assert status == 0 and out.startswith("indicative only")


def test_reads_to_one_node_are_spaced_by_the_rate(tmp_path):
    clock = Clock()
    nodes = Refusing(clock, 0)
    rpc = paced_rpc(nodes, clock, rate=10.0)
    cp.collect(rpc, tmp_path / "s.jsonl", cp.MASTERCHAIN, 396842, 396843, True, 1)
    starts = [at for _url, at in nodes.starts]
    assert len(starts) >= 6
    assert all(later - earlier >= 0.1 - 1e-9 for earlier, later in zip(starts, starts[1:]))
    assert rpc.rate_limited == 0


def test_threads_share_one_pace():
    import threading
    lock, now, starts = threading.Lock(), [0.0], []

    def clock():
        with lock:
            return now[0]

    def sleep(seconds):
        with lock:
            now[0] += seconds

    def post(url, payload, timeout):
        starts.append(clock())
        return {"result": {}}

    rpc = cp.Rpc([NODE_A], post=post, pause=0, rate=4.0, clock=clock, sleep=sleep)
    threads = [threading.Thread(target=rpc.call, args=("getBlockHeader", {})) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    starts.sort()
    # Whatever the interleaving, no two reads start less than the interval apart.
    assert len(starts) == 8 and all(later - earlier >= 0.25 - 1e-9 for earlier, later in zip(starts, starts[1:]))


def test_a_worker_already_waiting_for_its_turn_obeys_a_hold_that_starts_meanwhile():
    clock, starts, fired = Clock(), [], []

    def post(url, payload, timeout):
        starts.append(clock())
        return {"result": {}}

    def sleep(seconds):
        clock.sleep(seconds)
        if not fired:  # while this worker slept for its turn, another worker was refused
            fired.append(clock())
            rpc._refused(0, None)

    rpc = cp.Rpc([NODE_A], post=post, pause=0, rate=10.0, clock=clock, sleep=sleep)
    rpc.call("getBlockHeader", {})
    rpc.call("getBlockHeader", {})  # sleeps 0.1 s for its turn; the hold begins during that sleep
    assert round(fired[0] - starts[0], 6) == 0.1
    assert round(starts[1] - fired[0], 6) == cp.BACKOFF_FIRST


def test_a_rate_limit_error_at_http_200_is_a_refusal_too(tmp_path):
    # The node refuses at HTTP 200 when the method's own budget is used up (the ingress budget,
    # counted per request, refuses at HTTP 429).
    clock = Clock()
    refusal = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32005, "message": "Rate limit exceeded (per-IP)",
                                                     "data": {"schema_version": 1, "reason": "RATE_LIMITED",
                                                              "retryable": True}}}
    nodes, starts, left = FakeNodes(), [], [2]

    def post(url, payload, timeout):
        starts.append(clock())
        if left[0]:
            left[0] -= 1
            return json.loads(json.dumps(refusal))
        return nodes(url, payload, timeout)

    rpc = paced_rpc(post, clock)
    result = cp.collect(rpc, tmp_path / "s.jsonl", cp.MASTERCHAIN, 396842, 396842, False, 1)
    assert (result["fetched"], result["failed"], result["rate_limited"]) == (1, 0, 2)
    assert [round(later - earlier, 6) for earlier, later in zip(starts, starts[1:3])] == [1.0, 2.0]


def test_refusals_of_both_forms_count_as_one_streak():
    clock = Clock()
    refusal = {"error": {"code": -32005, "message": "Rate limit exceeded", "data": {"reason": "RATE_LIMITED"}}}
    starts, forms = [], ["429", "200", "429"]

    def post(url, payload, timeout):
        starts.append(clock())
        if forms:
            if forms.pop(0) == "429":
                raise cp.RateLimited()
            return json.loads(json.dumps(refusal))
        return {"result": {}}

    rpc = paced_rpc(post, clock)
    rpc.call("getBlockHeader", {})
    assert [round(later - earlier, 6) for earlier, later in zip(starts, starts[1:])] == [1.0, 2.0, 4.0]
    assert rpc.rate_limited == 3


def test_a_refusal_holds_back_every_later_read_and_loses_no_block(tmp_path):
    clock = Clock()
    nodes = Refusing(clock, 3)
    rpc = paced_rpc(nodes, clock)
    result = cp.collect(rpc, tmp_path / "s.jsonl", cp.MASTERCHAIN, 396842, 396843, False, 1)
    assert (result["fetched"], result["failed"], result["rate_limited"]) == (2, 0, 3)
    starts = [at for _url, at in nodes.starts]
    # 1 s, 2 s and 4 s after the first, second and third refusal in a row; then the normal pace.
    assert [round(later - earlier, 6) for earlier, later in zip(starts, starts[1:4])] == [1.0, 2.0, 4.0]
    assert round(starts[5] - starts[4], 6) == 0.1


def test_the_back_off_starts_again_after_an_answer():
    clock = Clock()
    nodes = Refusing(clock, 1)
    rpc = paced_rpc(nodes, clock)
    rpc.call("getBlockHeader", {"workchain": -1, "seqno": 396842})
    nodes.left = 1
    before = clock.now
    rpc.call("getBlockHeader", {"workchain": -1, "seqno": 396842})
    assert round(nodes.starts[-1][1] - nodes.starts[-2][1], 6) == 1.0 and clock.now > before


def test_the_wait_the_node_announces_is_used():
    clock = Clock()
    nodes = Refusing(clock, 1, retry_after=7.0)
    paced_rpc(nodes, clock).call("getBlockHeader", {"workchain": -1, "seqno": 396842})
    assert round(nodes.starts[1][1] - nodes.starts[0][1], 6) == 7.0


def test_a_call_gives_up_after_enough_refusals_and_says_why():
    clock = Clock()
    nodes = Refusing(clock, 100)
    rpc = paced_rpc(nodes, clock)
    with pytest.raises(cp.RpcFailed) as caught:
        rpc.call("getBlockHeader", {"workchain": -1, "seqno": 396842})
    assert caught.value.reason == "RATE_LIMITED" and "rate limited" in str(caught.value)
    assert len(nodes.starts) == cp.RATE_LIMIT_TRIES == rpc.rate_limited
    # 1 + 2 + 4 + 8 + 15 + 15 s: the last waits are each longer than the node's 10 s window.
    assert round(nodes.starts[-1][1] - nodes.starts[0][1], 6) == 45.0


def test_a_refusal_at_one_node_moves_the_read_to_the_next_and_holds_only_that_node():
    clock = Clock()
    nodes = Refusing(clock, 1, urls=(NODE_A,))
    rpc = paced_rpc(nodes, clock, urls=(NODE_A, NODE_B))
    rpc.call("getBlockHeader", {"workchain": -1, "seqno": 396842})
    assert [url for url, _at in nodes.starts] == [NODE_A, NODE_B]
    assert nodes.starts[1][1] == nodes.starts[0][1]  # the other node is not held back
    rpc.call("getBlockHeader", {"workchain": -1, "seqno": 396842})
    assert nodes.starts[2][0] == NODE_A and round(nodes.starts[2][1] - nodes.starts[0][1], 6) == 1.0


def test_http_429_is_a_rate_limit_and_other_statuses_are_not(monkeypatch):
    import email.message
    import urllib.error
    import urllib.request

    def refuse(status, retry_after=None):
        headers = email.message.Message()
        if retry_after is not None:
            headers["Retry-After"] = retry_after

        def urlopen(request, timeout):
            raise urllib.error.HTTPError(request.full_url, status, "refused", headers, None)
        monkeypatch.setattr(urllib.request, "urlopen", urlopen)

    refuse(429, "3")
    with pytest.raises(cp.RateLimited) as caught:
        cp.http_post(NODE_A, {}, 1.0)
    assert caught.value.retry_after == 3.0
    for unusable in ("soon", "0", "-2"):
        refuse(429, unusable)
        with pytest.raises(cp.RateLimited) as caught:
            cp.http_post(NODE_A, {}, 1.0)
        assert caught.value.retry_after is None
    refuse(503)
    with pytest.raises(urllib.error.HTTPError):
        cp.http_post(NODE_A, {}, 1.0)


def test_the_rate_must_be_positive():
    for bad in ("0", "-1", "nan", "inf", "fast"):
        with pytest.raises(argparse.ArgumentTypeError):
            cp.positive_rate(bad)
    assert cp.positive_rate("2.5") == 2.5
    with pytest.raises(ValueError):
        cp.Rpc([NODE_A], rate=0)
