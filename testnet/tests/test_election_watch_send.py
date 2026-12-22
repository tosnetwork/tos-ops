"""The election watch's delivery: at least one attempt per event, one id each."""

import fcntl
import json
import subprocess
import types

import election_watch as watch
import election_watch_send as send
import pytest

DAY = 1797897600
E = DAY + 86400
CLOSE = DAY + 22 * 3600
POOLS = {name: format(i + 1, "064x") for i, name in enumerate("ABCD")}
ROSTER = {"commit": "c" * 40, "seats": POOLS}


def at(hhmm):
    hours, minutes = hhmm.split(":")
    return DAY + int(hours) * 3600 + int(minutes) * 60


class World:
    """A state directory, slots fed into it, and a sender that records."""

    def __init__(self, tmp_path):
        self.dir = tmp_path / "watch"
        self.lock = tmp_path / "notify.lock"
        self.seqno = 1000
        self.messages = []
        self.refuse = set()
        self.down = False
        self.receipts = set()

    def slot(self, time, members, election=E):
        self.seqno += 100
        s = at(time)
        record = {
            "s": s,
            "r": s,
            "status": watch.USABLE,
            "b": {"seqno": self.seqno, "root_hash": "r", "file_hash": "f", "utime": s - 5},
            "election": election,
            "close": CLOSE if election else 0,
            "members": sorted(POOLS[m] for m in members),
            "roster": ROSTER if election else None,
        }
        receipts = frozenset(self.receipts)
        return watch.commit(self.dir, lambda state: watch.advance(state, record, receipts))

    def span(self, first, last, members):
        for s in range(at(first), at(last) + 1, 300):
            self.slot(f"{(s - DAY) // 3600:02d}:{(s - DAY) % 3600 // 60:02d}", members)

    def sender(self, text):
        head = text.split("\n")[0]
        event_id = head[head.index("[") + 1 : head.rindex("]")]
        if self.down or event_id in self.refuse:
            raise send.SendError("no")
        self.messages.append(text)

    def dispatch(self, sender=None):
        return send.dispatch(self.dir, self.lock, sender or self.sender)

    def state(self):
        with watch.locked(self.dir) as load:
            return load()

    def ids(self):
        return [m.split("\n")[0].split("[")[1].rstrip("]") for m in self.messages]


def w1(seat, time):
    return f"W1:{E}:{seat}:{at(time)}"


def two_seats_missing(world, last="12:30"):
    world.slot("12:05", "")
    world.span("12:10", last, "CD")


def test_nothing_pending_sends_nothing(tmp_path):
    world = World(tmp_path)
    assert world.dispatch() == {"busy": False, "sent": [], "failed": [], "left": 0}
    world.slot("12:05", "")
    assert world.dispatch()["sent"] == [] and world.messages == []


def test_an_event_is_sent_once_and_marked(tmp_path):
    world = World(tmp_path)
    two_seats_missing(world)
    merged = f"established:{at('12:30')}:{w1('A', '12:30')},{w1('B', '12:30')}"
    assert world.dispatch() == {"busy": False, "sent": [merged], "failed": [], "left": 0}
    assert world.ids() == [merged]
    assert "seat A" in world.messages[0] and "seat B" in world.messages[0]
    assert world.dispatch()["sent"] == [] and len(world.messages) == 1
    assert [e["sent"] for e in world.state()["events"]] == [True]


def test_a_crash_after_the_send_sends_the_same_id_again(tmp_path, monkeypatch):
    world = World(tmp_path)
    two_seats_missing(world)

    def crash(directory, change):
        raise KeyboardInterrupt

    monkeypatch.setattr(send.watch, "commit", crash)
    with pytest.raises(KeyboardInterrupt):
        world.dispatch()
    monkeypatch.undo()
    assert len(world.messages) == 1 and watch.pending(world.state())
    world.dispatch()
    assert len(world.ids()) == 2 and world.ids()[0] == world.ids()[1]
    assert not watch.pending(world.state())


def test_f16_a_refused_merged_alert_does_not_hold_back_the_reminders(tmp_path):
    world = World(tmp_path)
    two_seats_missing(world, "13:00")
    merged = f"established:{at('12:30')}:{w1('A', '12:30')},{w1('B', '12:30')}"
    reminders = [f"reminder:{at('13:00')}:{w1(seat, '12:30')}" for seat in "AB"]
    world.refuse.add(merged)
    out = world.dispatch()
    assert out == {"busy": False, "sent": reminders, "failed": [merged], "left": 1}
    out = world.dispatch()
    assert out["failed"] == [merged] and out["sent"] == [] and world.ids() == reminders
    world.refuse.clear()
    assert world.dispatch()["sent"] == [merged]
    assert world.ids() == reminders + [merged], "the same id, delivered late"


def test_an_outage_costs_two_attempts_per_call_and_loses_nothing(tmp_path):
    world = World(tmp_path)
    two_seats_missing(world, "13:00")
    world.down = True
    attempts = []

    def sender(text):
        attempts.append(text)
        world.sender(text)

    out = world.dispatch(sender)
    assert len(attempts) == send.MAX_FAILURES_PER_CALL == 2
    assert len(out["failed"]) == 2 and out["left"] == 3 and out["sent"] == []
    world.down = False
    assert len(world.dispatch()["sent"]) == 3 and not watch.pending(world.state())


def test_one_call_sends_a_bounded_number_and_the_next_call_the_rest(tmp_path):
    world = World(tmp_path)
    world.slot("12:05", "")
    world.span("12:10", "12:30", "CD")
    # Six more half-hours: a reminder per alert each, only the latest of each pending.
    world.span("12:35", "15:30", "CD")
    assert len(watch.pending(world.state())) == 3
    watch.commit(
        world.dir,
        lambda state: state["events"].extend(
            {
                "id": f"recovered:{n}:x{n}",
                "kind": "recovered",
                "due": n,
                "alerts": [f"x{n}"],
                "sent": False,
            }
            for n in range(10)
        ),
    )
    out = world.dispatch()
    assert len(out["sent"]) == send.MAX_PER_CALL and out["left"] == 13 - send.MAX_PER_CALL
    assert world.dispatch()["left"] == 0 and len(world.messages) == 13


def test_events_go_out_oldest_first(tmp_path):
    world = World(tmp_path)
    two_seats_missing(world, "13:00")
    world.dispatch()
    assert [i.split(":")[0] for i in world.ids()] == ["established", "reminder", "reminder"]


def test_the_message_is_rendered_when_it_is_sent(tmp_path):
    """Delivery was down while A came back: the late first message says so."""
    world = World(tmp_path)
    two_seats_missing(world)
    world.down = True
    world.dispatch()
    world.slot("12:35", "ACD")
    world.slot("12:40", "ACD")
    world.down = False
    world.dispatch()
    first = world.messages[0]
    assert f"history: {w1('A', '12:30')}" in first and f"history: {w1('B', '12:30')}" not in first
    assert world.ids()[1] == f"recovered:{at('12:40')}:{w1('A', '12:30')}"


def test_an_acknowledgement_stops_only_the_named_alert_and_nothing_queued_for_it(tmp_path):
    world = World(tmp_path)
    two_seats_missing(world)
    world.dispatch()
    world.down = True
    world.span("12:35", "13:00", "CD")
    world.dispatch()
    world.receipts.add(w1("B", "12:30"))
    world.slot("13:05", "CD")
    world.down = False
    world.dispatch()
    assert world.ids()[1:] == [f"reminder:{at('13:00')}:{w1('A', '12:30')}"]
    world.span("13:10", "13:30", "CD")
    world.dispatch()
    assert world.ids()[2:] == [f"reminder:{at('13:30')}:{w1('A', '12:30')}"]
    assert world.state()["alerts"][w1("B", "12:30")]["open"] is True


def test_the_sending_lock_is_shared_and_never_waited_for(tmp_path):
    world = World(tmp_path)
    two_seats_missing(world)
    with world.lock.open("a") as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        assert world.dispatch() == {"busy": True, "sent": [], "failed": [], "left": 0}
        assert world.messages == []
    assert len(world.dispatch()["sent"]) == 1


def test_the_state_lock_is_free_during_a_send(tmp_path):
    world = World(tmp_path)
    two_seats_missing(world)
    seen = []

    def sender(text):
        with (world.dir / "state.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            seen.append("free")
        with world.lock.open("a") as lock, pytest.raises(BlockingIOError):
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        world.sender(text)

    world.dispatch(sender)
    assert seen == ["free"] and len(world.messages) == 1


def test_undelivered_events_survive_the_history_bound(tmp_path, monkeypatch):
    monkeypatch.setattr(watch, "KEEP_SENT_EVENTS", 2)
    world = World(tmp_path)
    two_seats_missing(world)
    merged = f"established:{at('12:30')}:{w1('A', '12:30')},{w1('B', '12:30')}"
    world.refuse.add(merged)
    for hour in range(13, 20):
        world.span(f"{hour - 1}:35", f"{hour}:30", "CD")
        world.dispatch()
    events = world.state()["events"]
    assert merged in [e["id"] for e in events if not e["sent"]]
    assert len([e for e in events if e["sent"]]) <= 2 + 2
    world.refuse.clear()
    assert merged in world.dispatch()["sent"]


def test_fit_keeps_the_id_line_and_whole_lines():
    head = "ELECTION-WATCH ALERT [established:1:a,b]"
    lines = [head] + [f"line {n} " + "x" * 90 for n in range(40)] + ["Do not restart."]
    text = "\n".join(lines)
    assert send.fit(text, len(text)) == text
    out = send.fit(text, 1000)
    assert len(out) <= 1000 and out.split("\n")[0] == head
    body = out.split("\n")[1:-1]
    assert body == lines[1 : 1 + len(body)] and len(body) >= 8
    assert (
        out.split("\n")[-1] == f"({41 - len(body)} more lines not shown; the state file has them)"
    )
    assert send.fit(text, 50) == head
    assert send.fit("x" * 5000, 100) == "x" * 100


def test_fit_uses_the_limit_to_the_last_character():
    lines = ["HEAD [id]", "one", "two", "three" * 20]
    wanted = "HEAD [id]\none\ntwo\n(1 more lines not shown; the state file has them)"
    assert send.fit("\n".join(lines), len(wanted)) == wanted
    assert send.fit("\n".join(lines), len(wanted) - 1).startswith("HEAD [id]\none\n(2 more")


def test_a_message_too_long_for_the_relay_is_shortened_not_stuck(tmp_path):
    roster = {
        "commit": "c" * 40,
        "seats": {f"ext-{n:02d}": format(n + 1, "064x") for n in range(40)},
    }
    world = World(tmp_path)
    for index, time in enumerate(("12:05", "12:10", "12:15", "12:20", "12:25", "12:30")):
        s = at(time)
        record = {
            "s": s,
            "r": s,
            "status": watch.USABLE,
            "b": {"seqno": 2000 + index, "root_hash": "r", "file_hash": "f", "utime": s - 5},
            "election": E,
            "close": CLOSE,
            "members": [],
            "roster": roster,
        }
        watch.commit(world.dir, lambda state, record=record: watch.advance(state, record))
    world.dispatch()
    assert len(world.messages) == 1 and len(world.messages[0]) <= send.TEXT_LIMIT
    assert world.messages[0].startswith("ELECTION-WATCH ALERT [established:")
    assert "more lines not shown" in world.messages[0]


def test_the_relay_sender_passes_the_text_on_stdin_and_reflects_nothing():
    seen = []

    def run(argv, **kwargs):
        seen.append((argv, kwargs))
        return types.SimpleNamespace(returncode=0, stdout="SENT\n", stderr="")

    alert = {"token_file": "/k/token", "chat_file": "/k/chat", "state_dir": "/var/alert"}
    sender = send.relay_sender("/usr/bin/python3", "/opt/alert-relay.py", alert, run=run)
    assert sender("hello") is None
    assert seen[0][0] == [
        "/usr/bin/python3",
        "/opt/alert-relay.py",
        "notify",
        "--token-file",
        "/k/token",
        "--chat-file",
        "/k/chat",
        "--state-dir",
        "/var/alert",
        "--text-file",
        "-",
    ]
    assert seen[0][1]["input"] == "hello" and seen[0][1]["timeout"] == send.SEND_TIMEOUT_SECONDS
    assert seen[0][1]["check"] is False and "hello" not in json.dumps(seen[0][0])


@pytest.mark.parametrize(
    "outcome",
    [
        1,
        2,
        subprocess.TimeoutExpired("x", 1),
        FileNotFoundError("python"),
        PermissionError("token"),
    ],
)
def test_the_relay_sender_fails_without_details(outcome):
    def run(argv, **kwargs):
        if isinstance(outcome, Exception):
            raise outcome
        return types.SimpleNamespace(returncode=outcome, stdout="", stderr="token=SECRET")

    sender = send.relay_sender(
        "p", "r", {"token_file": "t", "chat_file": "c", "state_dir": "s"}, run=run
    )
    with pytest.raises(send.SendError) as caught:
        sender("hello")
    assert "SECRET" not in str(caught.value) and "hello" not in str(caught.value)
