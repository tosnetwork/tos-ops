"""The election watch's decisions, on the design's worked examples.

Each test feeds fixed slot records and reads the events: no clock, no network.
Times are HH:MM on one UTC day; a slot's block is 5 s older than the slot and
100 blocks above the previous one unless a test says otherwise."""

import copy
import json
import subprocess
import sys
from pathlib import Path

import election_watch as watch
import pytest

DAY = 1797897600
E = DAY + 86400
CLOSE = DAY + 22 * 3600
POOLS = {name: format(i + 1, "064x") for i, name in enumerate("ABCD")}
ROSTER = {"commit": "c" * 40, "seats": POOLS}


def at(hhmm: str) -> int:
    hours, minutes = hhmm.split(":")
    return DAY + int(hours) * 3600 + int(minutes) * 60


def hhmm(s: int) -> str:
    return f"{(s - DAY) // 3600:02d}:{(s - DAY) % 3600 // 60:02d}"


class Run:
    """One history: slots fed in order, the events each produced, by slot."""

    def __init__(self, roster=ROSTER):
        self.state = watch.new_state()
        self.roster = roster
        self.seqno = 1000
        self.events = {}
        self.receipts = set()

    def usable(self, time, members, election=E, lag=5):
        self.seqno += 100
        record = {
            "s": at(time),
            "r": at(time),
            "status": watch.USABLE,
            "b": {
                "seqno": self.seqno,
                "root_hash": f"r{self.seqno}",
                "file_hash": f"f{self.seqno}",
                "utime": at(time) - lag,
            },
            "election": election,
            "close": CLOSE if election else 0,
            "members": sorted(POOLS[m] for m in members),
            "roster": self.roster if election else None,
        }
        return self.feed(record)

    def bad(self, time, reason="source unreachable (S2)"):
        return self.feed({"s": at(time), "r": at(time), "status": watch.UNUSABLE, "reason": reason})

    def missing(self, time):
        return self.feed({"s": at(time), "status": watch.MISSING})

    def feed(self, record):
        events = watch.advance(self.state, record, frozenset(self.receipts))
        self.events[hhmm(record["s"])] = [e["id"] for e in events]
        # Whatever happened, the state must survive a trip to disk unchanged.
        assert json.loads(json.dumps(self.state)) == self.state
        return [e["id"] for e in events]

    def span(self, first, last, members, **kw):
        """Every slot from first to last inclusive, same input."""
        out = {}
        for s in range(at(first), at(last) + 1, 300):
            out[hhmm(s)] = self.usable(hhmm(s), members, **kw)
        return out

    def open_alerts(self):
        return sorted(i for i, a in self.state["alerts"].items() if a["open"])

    def all_events(self):
        return {t: ids for t, ids in self.events.items() if ids}


def w1(seat, time):
    return f"W1:{E}:{seat}:{at(time)}"


def f2_until(run, last):
    """F2's history: the record appears with no member, then A never stakes."""
    run.usable("12:05", "")
    if at(last) >= at("12:10"):
        run.span("12:10", last, "BCD")


def test_f1_everyone_stakes_no_alert():
    run = Run()
    run.usable("12:05", "")
    assert run.state["elections"][str(E)]["first_seen"] == at("12:05") - 5
    run.span("12:10", "13:00", "ABCD")
    assert run.all_events() == {} and run.open_alerts() == []


def test_f2_one_seat_missing_alert_reminder_recovery():
    run = Run()
    f2_until(run, "12:55")
    # 12:20 is exactly 900 s after first sight: not yet a violation.
    assert run.events["12:20"] == [] and run.events["12:25"] == []
    assert run.events["12:30"] == [f"established:{at('12:30')}:{w1('A', '12:30')}"]
    # Continued absence opens nothing new.
    assert all(run.events[t] == [] for t in ("12:35", "12:40", "12:45", "12:50", "12:55"))
    assert run.usable("13:00", "BCD") == [f"reminder:{at('13:00')}:{w1('A', '12:30')}"]
    assert run.usable("13:05", "ABCD") == []
    assert run.usable("13:10", "ABCD") == [f"recovered:{at('13:10')}:{w1('A', '12:30')}"]
    assert run.open_alerts() == []
    run.span("13:15", "14:00", "ABCD")
    assert all(not ids for t, ids in run.events.items() if t > "13:10")


def test_f3_two_seats_missing_one_merged_first_message():
    run = Run()
    run.usable("12:05", "")
    run.span("12:10", "12:55", "CD")
    merged = f"established:{at('12:30')}:{w1('A', '12:30')},{w1('B', '12:30')}"
    assert run.events["12:30"] == [merged]
    # Reminders are per alert.
    assert sorted(run.usable("13:00", "CD")) == [
        f"reminder:{at('13:00')}:{w1('A', '12:30')}",
        f"reminder:{at('13:00')}:{w1('B', '12:30')}",
    ]


def test_merge_threshold_is_the_larger_of_two_and_a_third():
    assert [watch._threshold(n) for n in (1, 2, 4, 6, 7, 17, 40)] == [2, 2, 2, 2, 3, 6, 14]


def test_f4_an_unusable_slot_breaks_adjacency():
    run = Run()
    f2_until(run, "12:25")
    assert run.bad("12:30") == []
    assert run.usable("12:35", "BCD") == []
    assert run.usable("12:40", "BCD") == [f"established:{at('12:40')}:{w1('A', '12:40')}"]
    assert not [i for i in run.state["alerts"] if i.startswith("W0")]


def test_f5_sources_disagree_w0_opens_and_repeats():
    run = Run()
    run.usable("02:50", "", election=0)
    run.usable("02:55", "", election=0)
    assert run.bad("03:00", "sources disagree") == []
    assert run.bad("03:05", "sources disagree") == [f"established:{at('03:05')}:W0:{at('03:05')}"]
    for t in ("03:10", "03:15", "03:20", "03:25", "03:30"):
        assert run.bad(t, "sources disagree") == []
    assert run.bad("03:35", "sources disagree") == [f"reminder:{at('03:35')}:W0:{at('03:05')}"]
    text = watch.render(run.state["events"][0], run.state)
    assert "sources disagree" in text and "Do not restart a validator" in text


def test_f6_a_stale_head_after_restart_opens_w0():
    run = Run()
    run.bad("03:00", "source stale (S1, 400 s)")
    assert run.bad("03:05", "source stale (S1, 700 s)") == [
        f"established:{at('03:05')}:W0:{at('03:05')}"
    ]


def test_w0_closes_on_two_adjacent_usable_slots():
    run = Run()
    run.bad("03:00")
    run.bad("03:05")
    assert run.usable("03:10", "", election=0) == []
    assert run.usable("03:15", "", election=0) == [f"recovered:{at('03:15')}:W0:{at('03:05')}"]


def test_f7_record_disappears_while_the_seat_is_absent():
    run = Run()
    f2_until(run, "22:10")
    reminders = [t for t, ids in run.events.items() if any(i.startswith("reminder") for i in ids)]
    assert reminders == [hhmm(s) for s in range(at("13:00"), at("22:00") + 1, 1800)]
    assert run.events["22:05"] == [] and run.events["22:10"] == []
    ended = run.usable("22:15", "", election=0)
    assert ended == [f"terminated:{at('22:15')}:{w1('A', '12:30')}"]
    text = watch.render(run.state["events"][-1], run.state)
    assert (
        "absent" in text and "close time has passed" in text and "no statement about close" in text
    )
    assert run.open_alerts() == []
    assert run.usable("22:20", "", election=0) == []


def test_the_close_note_depends_on_the_last_usable_block_time():
    run = Run()
    f2_until(run, "22:00")
    reminder = next(e for e in run.state["events"] if e["id"].startswith(f"reminder:{at('22:00')}"))
    # 22:00's block is 21:59:55: before close.
    assert "close time has passed" not in watch.render(reminder, run.state)


def test_f8_one_missing_slot_alone_opens_nothing():
    run = Run()
    run.usable("12:05", "")
    assert run.missing("12:10") == []
    assert run.usable("12:15", "BCD") == []
    assert run.open_alerts() == []


def test_f8_variant_two_missing_slots_open_w0():
    run = Run()
    run.usable("12:05", "")
    run.missing("12:10")
    assert run.missing("12:15") == [f"established:{at('12:15')}:W0:{at('12:15')}"]


def test_a_late_result_cannot_replace_a_missing_marker():
    run = Run()
    run.usable("12:05", "")
    run.missing("12:10")
    before = copy.deepcopy(run.state)
    with pytest.raises(watch.WatchError, match="already has a record"):
        run.usable("12:10", "BCD")
    assert run.state == before


def test_f10_late_start_counts_from_first_sight():
    run = Run()
    run.span("14:00", "14:25", "BCD")
    assert run.state["elections"][str(E)]["first_seen"] == at("14:00") - 5
    assert run.all_events() == {"14:25": [f"established:{at('14:25')}:{w1('A', '14:25')}"]}


def test_f11_alternating_failure_opens_w0_and_no_w1():
    run = Run()
    f2_until(run, "12:25")
    run.bad("12:30")
    run.usable("12:35", "BCD")
    assert run.bad("12:40") == [f"established:{at('12:40')}:W0:{at('12:40')}"]
    assert not [i for i in run.state["alerts"] if i.startswith("W1")]


def test_w0_b_needs_four_recorded_slots():
    run = Run()
    run.usable("12:25", "", election=0)
    run.bad("12:30")
    assert run.usable("12:35", "", election=0) == []
    assert run.open_alerts() == []


def test_f12_present_once_before_the_record_disappears():
    run = Run()
    f2_until(run, "22:05")
    assert run.usable("22:10", "ABCD") == []
    ended = run.usable("22:15", "", election=0)
    assert ended == [f"terminated:{at('22:15')}:{w1('A', '12:30')}"]
    text = watch.render(run.state["events"][-1], run.state)
    assert ": present" in text and "absent" not in text and "RECOVERED" not in text


def test_f13_acknowledgement_names_one_alert():
    run = Run()
    run.usable("12:05", "")
    run.span("12:10", "12:40", "CD")
    assert run.events["12:35"] == [] and run.events["12:40"] == []
    run.usable("12:45", "ACD")
    assert run.usable("12:50", "ACD") == [f"recovered:{at('12:50')}:{w1('A', '12:30')}"]
    run.receipts.add(w1("B", "12:30"))
    run.usable("12:55", "ACD")
    out = run.span("13:00", "13:15", "ACD")
    assert all(ids == [] for ids in out.values()), "A is closed and B acknowledged: no reminder"
    assert run.open_alerts() == [w1("B", "12:30")]
    run.usable("13:20", "CD")
    assert run.usable("13:25", "CD") == [f"established:{at('13:25')}:{w1('A', '13:25')}"]
    run.span("13:30", "13:50", "CD")
    assert run.usable("13:55", "CD") == [f"reminder:{at('13:55')}:{w1('A', '13:25')}"]


def test_a_new_alert_needs_two_violations_after_the_closure():
    run = Run()
    f2_until(run, "12:30")
    run.usable("12:35", "ABCD")
    assert run.usable("12:40", "ABCD") == [f"recovered:{at('12:40')}:{w1('A', '12:30')}"]
    assert run.usable("12:45", "BCD") == []
    assert run.usable("12:50", "BCD") == [f"established:{at('12:50')}:{w1('A', '12:50')}"]


def test_f14_unreadable_roster_at_first_sight():
    run = Run()
    run.usable("12:00", "", election=0)
    run.bad("12:05", "roster")
    assert run.bad("12:10", "roster") == [f"established:{at('12:10')}:W0:{at('12:10')}"]
    assert str(E) not in run.state["elections"]
    run.usable("12:15", "BCD")
    assert run.state["elections"][str(E)]["first_seen"] == at("12:15") - 5


def test_the_roster_is_frozen_at_first_sight():
    run = Run()
    run.usable("12:05", "")
    run.roster = {"commit": "d" * 40, "seats": {k: v for k, v in POOLS.items() if k != "A"}}
    run.span("12:10", "12:30", "BCD")
    assert run.events["12:30"] == [f"established:{at('12:30')}:{w1('A', '12:30')}"]
    assert run.state["elections"][str(E)]["roster"]["commit"] == "c" * 40


def test_f15_restart_between_slots_keeps_adjacency(tmp_path):
    """The state on disk is all there is: reload it between every two slots."""
    run = Run()
    f2_until(run, "12:25")
    watch.commit(tmp_path, lambda state: state.update(run.state))
    record = {
        "s": at("12:30"),
        "r": at("12:30") + 3,
        "status": watch.USABLE,
        "b": {
            "seqno": run.seqno + 100,
            "root_hash": "r",
            "file_hash": "f",
            "utime": at("12:30") - 5,
        },
        "election": E,
        "close": CLOSE,
        "members": sorted(POOLS[m] for m in "BCD"),
        "roster": ROSTER,
    }
    events = watch.commit(tmp_path, lambda state: watch.advance(state, record))
    assert [e["id"] for e in events] == [f"established:{at('12:30')}:{w1('A', '12:30')}"]
    with watch.locked(tmp_path) as load:
        assert [e["id"] for e in watch.pending(load())] == [e["id"] for e in events]


def test_f15_variant_a_missed_slot_during_the_restart_breaks_it():
    run = Run()
    f2_until(run, "12:25")
    run.missing("12:30")
    assert run.usable("12:35", "BCD") == []
    assert run.usable("12:40", "BCD") == [f"established:{at('12:40')}:{w1('A', '12:40')}"]


def test_f16_an_undelivered_merged_alert_does_not_block_reminders():
    run = Run()
    run.usable("12:05", "")
    run.span("12:10", "13:00", "CD")
    ids = [e["id"] for e in watch.pending(run.state)]
    merged = f"established:{at('12:30')}:{w1('A', '12:30')},{w1('B', '12:30')}"
    assert ids == [
        merged,
        f"reminder:{at('13:00')}:{w1('A', '12:30')}",
        f"reminder:{at('13:00')}:{w1('B', '12:30')}",
    ]
    watch.mark_sent(run.state, ids[1])
    assert [e["id"] for e in watch.pending(run.state)] == [ids[0], ids[2]]


def test_only_the_latest_unsent_reminder_of_an_alert_stays_pending():
    run = Run()
    f2_until(run, "13:30")
    waiting = [e["id"] for e in watch.pending(run.state) if e["kind"] == "reminder"]
    assert waiting == [f"reminder:{at('13:30')}:{w1('A', '12:30')}"]


def test_an_unsent_reminder_is_dropped_once_its_alert_is_acknowledged():
    """Delivery was down at 13:00; the owner acknowledged before it came back."""
    run = Run()
    f2_until(run, "13:00")
    reminder = f"reminder:{at('13:00')}:{w1('A', '12:30')}"
    assert reminder in [e["id"] for e in watch.pending(run.state)]
    run.receipts.add(w1("A", "12:30"))
    run.usable("13:05", "BCD")
    assert reminder not in [e["id"] for e in watch.pending(run.state)]
    assert run.open_alerts() == [w1("A", "12:30")], "an acknowledgement does not close the alert"


def test_an_unsent_reminder_is_dropped_once_its_alert_is_closed():
    run = Run()
    f2_until(run, "13:00")
    run.usable("13:05", "ABCD")
    run.usable("13:10", "ABCD")
    waiting = [e["id"] for e in watch.pending(run.state)]
    assert not [i for i in waiting if i.startswith("reminder")]
    assert f"recovered:{at('13:10')}:{w1('A', '12:30')}" in waiting


def test_a_closed_alert_in_an_unsent_message_is_named_history():
    run = Run()
    run.usable("12:05", "")
    run.span("12:10", "12:30", "CD")
    run.usable("12:35", "ACD")
    run.usable("12:40", "ACD")
    merged = run.state["events"][0]
    assert merged["kind"] == "established" and not merged["sent"]
    text = watch.render(merged, run.state)
    assert f"history: {w1('A', '12:30')}" in text and f"history: {w1('B', '12:30')}" not in text


def test_slots_a_newer_record_skips_are_marked_missing_first():
    """The poller wrote 12:15 before the watcher had marked 12:10: the gap is
    recorded as missing, in order, and counts for W0."""
    run = Run()
    run.usable("12:05", "", election=0)
    assert run.bad("12:15") == [f"established:{at('12:15')}:W0:{at('12:15')}"]
    assert run.state["slots"][str(at("12:10"))] == {"s": at("12:10"), "status": watch.MISSING}
    assert [n["status"] for n in run.state["alerts"][f"W0:{at('12:15')}"]["evidence"]] == [
        watch.MISSING,
        watch.UNUSABLE,
    ]
    assert watch.missing_slots(at("12:15") + 130, run.state) == []


def test_a_gap_carries_its_own_alerts_and_reminders():
    """Nothing ran from 12:35 to 13:05, not even the watcher. The next record
    first accounts for every skipped slot: W0 opens where two were missing and
    the 13:00 reminder keeps its own due slot."""
    run = Run()
    f2_until(run, "12:30")
    out = run.usable("13:10", "BCD")
    assert out == [
        f"established:{at('12:40')}:W0:{at('12:40')}",
        f"reminder:{at('13:00')}:{w1('A', '12:30')}",
        f"reminder:{at('13:10')}:W0:{at('12:40')}",
    ]
    assert run.usable("13:15", "BCD") == [f"recovered:{at('13:15')}:W0:{at('12:40')}"]


def test_a_gap_breaks_w1_adjacency():
    run = Run()
    f2_until(run, "12:25")
    assert not [i for i in run.usable("12:35", "BCD") if i.startswith("established:") and "W1" in i]
    assert run.usable("12:40", "BCD") == [f"established:{at('12:40')}:{w1('A', '12:40')}"]


def test_a_very_long_gap_is_filled_only_as_far_as_records_are_kept():
    run = Run()
    run.usable("01:00", "", election=0)
    run.usable("20:00", "", election=0)
    assert len(run.state["slots"]) == watch.KEEP_SLOTS
    assert min(int(k) for k in run.state["slots"]) == at("20:00") - (watch.KEEP_SLOTS - 1) * 300
    # The outage is reported once, from the oldest slots still accounted for, and
    # nineteen hours of reminders are not replayed.
    assert [e["id"] for e in run.state["events"]] == [
        f"established:{at('18:50')}:W0:{at('18:50')}",
        f"reminder:{at('19:20')}:W0:{at('18:50')}",
        f"reminder:{at('19:50')}:W0:{at('18:50')}",
    ]


def test_reminders_are_produced_on_missing_slots_too():
    """With the poller dead the watcher's missing markers still carry the repeats."""
    run = Run()
    f2_until(run, "12:30")
    for t in ("12:35", "12:40", "12:45", "12:50", "12:55"):
        run.missing(t)
    assert f"reminder:{at('13:00')}:{w1('A', '12:30')}" in run.missing("13:00")
    assert run.events["12:40"] == [f"established:{at('12:40')}:W0:{at('12:40')}"]


def test_another_election_id_terminates_and_starts_fresh():
    run = Run()
    f2_until(run, "12:30")
    other = E + 86400
    out = run.usable("12:35", "BCD", election=other)
    assert out == [f"terminated:{at('12:35')}:{w1('A', '12:30')}"]
    assert run.state["elections"][str(other)]["first_seen"] == at("12:35") - 5


@pytest.mark.parametrize(
    "change,message",
    [
        (lambda r: r.update(s=r["s"] + 1), "not a multiple"),
        (lambda r: r.update(status="fine"), "unknown slot status"),
        (lambda r: r.pop("r"), "read time"),
        (lambda r: r.update(r=r["s"] - 1), "read time"),
        (lambda r: r.update(r=r["s"] + 120), "read time"),
        (lambda r: r.update(r=True), "read time"),
        (lambda r: r.update(status=watch.UNUSABLE), "reason and nothing else"),
        (lambda r: r.update(status=watch.MISSING), "nothing else"),
        (lambda r: r.update(members=["zz"]), "hex pool ids"),
        (lambda r: r.update(members=[POOLS["A"], POOLS["A"]]), "listed twice"),
        (lambda r: r.update(members=["f" * 64]), "hex pool ids"),
        (lambda r: r.update(roster=None), "roster names"),
        (lambda r: r.update(roster={"commit": "", "seats": POOLS}), "commit is missing"),
        (
            lambda r: r.update(roster={"commit": "c", "seats": {"A": POOLS["A"], "B": POOLS["A"]}}),
            "same pool",
        ),
        (lambda r: r.update(roster={"commit": "c", "seats": {}}), "1 to 256 seats"),
        (lambda r: r.update(roster={"commit": "c", "seats": {"A:1": POOLS["A"]}}), "separator"),
        (lambda r: r["b"].update(utime=True), "full block id"),
        (lambda r: r.update(extra=1), "exactly"),
        (lambda r: r.update(election=0), "without an election"),
    ],
)
def test_a_malformed_record_is_refused_and_changes_nothing(change, message):
    run = Run()
    run.usable("12:05", "")
    before = copy.deepcopy(run.state)
    record = {
        "s": at("12:10"),
        "r": at("12:10"),
        "status": watch.USABLE,
        "b": {"seqno": 9999, "root_hash": "r", "file_hash": "f", "utime": at("12:10") - 5},
        "election": E,
        "close": CLOSE,
        "members": [POOLS["B"]],
        "roster": copy.deepcopy(ROSTER),
    }
    change(record)
    with pytest.raises(watch.WatchError, match=message):
        watch.advance(run.state, record)
    assert run.state == before


def test_an_unusable_record_needs_its_read_time_too():
    state = watch.new_state()
    for record in (
        {"s": at("12:10"), "status": watch.UNUSABLE, "reason": "clock"},
        {"s": at("12:10"), "r": at("12:10") + 120, "status": watch.UNUSABLE, "reason": "clock"},
        {"s": at("12:10"), "r": at("12:10"), "status": watch.UNUSABLE, "reason": ""},
        {"s": at("12:10"), "r": at("12:10"), "status": watch.UNUSABLE},
        {"s": at("12:10"), "r": at("12:10"), "status": watch.UNUSABLE, "reason": 5},
        {"s": at("12:10"), "r": at("12:10"), "status": watch.MISSING},
    ):
        with pytest.raises(watch.WatchError):
            watch.advance(state, record)
    assert state == watch.new_state()
    watch.advance(
        state,
        {"s": at("12:10"), "r": at("12:10") + 119, "status": watch.UNUSABLE, "reason": "clock"},
    )


def test_order_and_high_water_are_enforced():
    run = Run()
    run.usable("12:10", "", election=0)
    with pytest.raises(watch.WatchError, match="older than the newest"):
        run.bad("12:05")
    run.seqno -= 100
    with pytest.raises(watch.WatchError, match="high-water"):
        run.usable("12:15", "", election=0)


def test_due_and_missing_slots():
    state = watch.new_state()
    assert watch.due_slot(at("12:10") + 119, state) == at("12:10")
    assert watch.due_slot(at("12:10") + 120, state) is None
    assert watch.missing_slots(at("12:10") + 119, state) == [at("12:05")]
    assert watch.missing_slots(at("12:10") + 120, state) == [at("12:10")]
    watch.advance(state, {"s": at("12:10"), "status": watch.MISSING})
    assert watch.due_slot(at("12:10") + 5, state) is None
    assert watch.missing_slots(at("12:20") + 120, state) == [at("12:15"), at("12:20")]
    # A long outage is not replayed slot by slot.
    assert len(watch.missing_slots(at("12:10") + 86400, state)) == watch.KEEP_SLOTS


def test_a_long_run_stays_bounded():
    run = Run()
    f2_until(run, "22:10")
    assert len(run.state["slots"]) == watch.KEEP_SLOTS
    assert len(run.state["events"]) <= watch.KEEP_SENT_EVENTS + 2


def test_receipts_file(tmp_path):
    path = tmp_path / "receipts"
    assert watch.read_receipts(path) == frozenset()
    path.write_text(f"# owner\n{w1('A', '12:30')}  # seen\n\n  W0:{at('03:05')}\n")
    assert watch.read_receipts(path) == {w1("A", "12:30"), f"W0:{at('03:05')}"}


def test_commit_stores_nothing_when_the_change_is_refused(tmp_path):
    watch.commit(
        tmp_path, lambda state: watch.advance(state, {"s": at("12:10"), "status": watch.MISSING})
    )
    before = (tmp_path / "state.json").read_bytes()
    with pytest.raises(watch.WatchError):
        watch.commit(
            tmp_path,
            lambda state: watch.advance(state, {"s": at("12:10"), "status": watch.MISSING}),
        )
    assert (tmp_path / "state.json").read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["state.json", "state.lock"]


def test_another_state_version_is_refused(tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"version": 99}))
    with pytest.raises(watch.WatchError, match="another version"):
        watch.commit(tmp_path, lambda state: None)


def test_a_slot_of_another_record_between_two_violations_breaks_adjacency():
    """The record vanished for one slot and came back: the slot without it is not
    a violation of this election, so two more adjacent ones are needed."""
    run = Run()
    f2_until(run, "12:25")
    assert run.usable("12:30", "", election=0) == []
    assert run.usable("12:35", "BCD") == []
    assert run.usable("12:40", "BCD") == [f"established:{at('12:40')}:{w1('A', '12:40')}"]
    assert run.state["elections"][str(E)]["first_seen"] == at("12:05") - 5


OTHER_WRITER = """
import sys
sys.path.insert(0, sys.argv[1])
import election_watch as watch
from pathlib import Path
try:
    watch.commit(Path(sys.argv[2]), lambda state: watch.advance(state, {"s": int(sys.argv[3]), "status": watch.MISSING}))
    print("written")
except watch.WatchError:
    print("refused")
"""


def test_a_second_writer_waits_for_the_lock_and_then_sees_the_first_record(tmp_path):
    """Poller and watcher both go for one slot: the second waits, then is refused.
    The other writer is a separate program, so it shares nothing but the files."""
    slot = at("12:10")
    scripts = str(Path(watch.__file__).parent)
    with watch.locked(tmp_path) as load:
        state = load()
        other = subprocess.Popen(
            [sys.executable, "-I", "-c", OTHER_WRITER, scripts, str(tmp_path), str(slot)],
            stdout=subprocess.PIPE,
            text=True,
        )
        with pytest.raises(subprocess.TimeoutExpired):
            other.wait(1.0)
        watch.advance(
            state, {"s": slot, "r": slot + 119, "status": watch.UNUSABLE, "reason": "poller"}
        )
        watch._write_atomic(tmp_path / "state.json", state)
    out, _ = other.communicate(timeout=30)
    assert out.strip() == "refused"
    with watch.locked(tmp_path) as load:
        assert load()["slots"][str(slot)]["status"] == watch.UNUSABLE
