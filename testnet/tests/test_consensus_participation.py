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
    key = lambda position: rows[order[position]]["key_id"].lower()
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
