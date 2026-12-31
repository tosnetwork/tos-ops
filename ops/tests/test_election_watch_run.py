"""The election watch's programs: poll, the watcher, the daily message, status.

Time, the clock check, the two sources, the roster and the relay are injected;
the state is a real directory."""

import fcntl
import json
import subprocess
import types
from pathlib import Path

import election_watch as watch
import election_watch_read as read
import election_watch_run as run
import election_watch_send as send
import pytest
from test_election_watch_read import CONFIG, POOLS, ROSTER, E, Net, S, stack


class World:
    def __init__(self, tmp_path, send_messages=True, alive_hour=23):
        self.net = Net()
        self.time = S + 3
        self.synced = True
        self.relayed = []
        self.relay_down = False
        self.tmp = tmp_path
        self.setup = run.Setup(
            directory=tmp_path / "watch",
            receipts=tmp_path / "receipts",
            sending_lock=tmp_path / "notify.lock",
            config=CONFIG,
            send=send_messages,
            # S is 05:20 UTC: with hour 23 no test meets the daily message by accident.
            alive_hour_utc=alive_hour,
            now=lambda: self.time,
            clock_synced=lambda: self.synced,
            rpc=self.net.rpc,
            roster=self.net.get_roster,
            relay=self.relay,
        )

    def relay(self, text):
        if self.relay_down:
            raise send.SendError("down")
        self.relayed.append(text)

    def at(self, slot, offset=3, members="BCD", election=E):
        """Move to `offset` seconds into slot number `slot` (0 is S), with both
        sources 100 blocks further and 5 s behind the time of the read."""
        self.time = S + slot * 300 + offset
        for source in (self.net.one, self.net.two):
            source.head = 5000 + slot * 100
            source.lag = -(slot * 300 + offset - 5)
            source.stack = stack(members, election)
        self.net.calls.clear()

    def poll(self, slot, **kw):
        self.at(slot, **kw)
        return run.poll(self.setup)

    def state(self):
        with watch.locked(self.setup.directory) as load:
            return load()

    def heads(self):
        return [t.split("\n")[0] for t in self.relayed]


def test_poll_reads_the_open_slot_once_and_commits_it(tmp_path):
    world = World(tmp_path)
    assert run.poll(world.setup) == f"slot {S}: usable"
    assert len(world.net.calls) == 6
    record = world.state()["slots"][str(S)]
    assert record["r"] == S + 3 and record["status"] == watch.USABLE
    world.net.calls.clear()
    world.time = S + 63
    assert run.poll(world.setup) == "no slot due" and world.net.calls == []


def test_poll_outside_the_deadline_sends_nothing(tmp_path):
    world = World(tmp_path)
    world.time = S + 120
    assert run.poll(world.setup) == "no slot due"
    assert world.net.calls == [] and world.state()["slots"] == {}
    world.time = S + 119
    world.net.one.lag = world.net.two.lag = -114
    assert run.poll(world.setup) == f"slot {S}: usable"


def test_poll_records_an_unsynchronised_clock_without_a_request(tmp_path):
    world = World(tmp_path)
    world.synced = False
    assert run.poll(world.setup) == f"slot {S}: unusable (clock)"
    assert world.net.calls == []
    assert world.state()["slots"][str(S)]["reason"] == "clock"


def test_the_clock_is_checked_before_the_time_is_read(tmp_path):
    world = World(tmp_path)
    order = []
    setup = run.Setup(
        **{
            **world.setup.__dict__,
            "clock_synced": lambda: order.append("clock") or True,
            "now": lambda: order.append("time") or world.time,
        }
    )
    run.poll(setup)
    assert order[:2] == ["clock", "time"]


def test_a_result_that_arrives_after_the_watcher_marked_the_slot_is_discarded(tmp_path):
    world = World(tmp_path)
    original = world.net.rpc

    def slow(url, method, /, **params):
        if method == "runGetMethod" and str(S) not in world.state()["slots"]:
            watch.commit(
                world.setup.directory,
                lambda state: watch.advance(state, {"s": S, "status": watch.MISSING}),
            )
        return original(url, method, **params)

    setup = run.Setup(**{**world.setup.__dict__, "rpc": slow})
    assert run.poll(setup) == f"slot {S}: result discarded, the slot already has a record"
    assert world.state()["slots"][str(S)] == {"s": S, "status": watch.MISSING}


def test_the_poll_passes_the_stored_high_water_mark(tmp_path):
    world = World(tmp_path)
    world.poll(0)
    world.at(1)
    world.net.one.head = world.net.two.head = 5000
    assert run.poll(world.setup) == f"slot {S + 300}: unusable (no progress)"


def absent_until(world, last, members="BCD"):
    for slot in range(0, last + 1):
        world.poll(slot, members="" if slot == 0 else members)


def test_poll_delivers_what_the_slot_produced(tmp_path):
    world = World(tmp_path)
    absent_until(world, 5)
    alert = f"W1:{E}:A:{S + 1500}"
    assert world.heads() == [f"ELECTION-WATCH ALERT [established:{S + 1500}:{alert}]"]
    assert not watch.pending(world.state())


def test_an_acknowledgement_in_the_owners_file_stops_the_reminder(tmp_path):
    world = World(tmp_path)
    absent_until(world, 10)
    world.setup.receipts.write_text(f"W1:{E}:A:{S + 1500}\n")
    world.poll(11)
    assert len(world.relayed) == 1, "the reminder due at the eleventh slot is not produced"
    assert world.state()["alerts"][f"W1:{E}:A:{S + 1500}"]["open"] is True


def test_without_an_acknowledgement_the_reminder_goes_out(tmp_path):
    world = World(tmp_path)
    absent_until(world, 11)
    assert world.heads()[1] == (
        f"ELECTION-WATCH REMINDER (not acknowledged) [reminder:{S + 3300}:W1:{E}:A:{S + 1500}]"
    )


def test_the_watcher_marks_a_slot_missing_only_after_its_deadline(tmp_path):
    world = World(tmp_path)
    world.poll(0)
    world.time = S + 300 + 119
    assert run.mark_missing(world.setup) == []
    world.time = S + 300 + 120
    assert run.mark_missing(world.setup) == [S + 300]
    assert world.state()["slots"][str(S + 300)] == {"s": S + 300, "status": watch.MISSING}
    assert run.mark_missing(world.setup) == []


def test_the_watcher_leaves_a_slot_the_poller_recorded(tmp_path):
    world = World(tmp_path)
    world.poll(0)
    world.poll(1)
    world.time = S + 300 + 125
    assert run.mark_missing(world.setup) == []
    assert world.state()["slots"][str(S + 300)]["status"] == watch.USABLE


def test_f8_one_missed_slot_alone_alerts_nobody(tmp_path):
    world = World(tmp_path)
    world.poll(0)
    world.time = S + 300 + 125
    out = run.watch_once(world.setup)
    assert out["marked_missing"] == [S + 300] and world.relayed == []
    world.poll(2)
    world.poll(3)
    world.poll(4)
    assert world.relayed == [] and not world.state()["alerts"]


def test_f8_variant_two_missed_slots_in_a_row_open_w0_through_the_watcher(tmp_path):
    world = World(tmp_path)
    world.poll(0)
    world.time = S + 300 + 125
    run.watch_once(world.setup)
    assert world.relayed == []
    world.time = S + 600 + 125
    out = run.watch_once(world.setup)
    assert out["marked_missing"] == [S + 600]
    assert world.heads() == [f"ELECTION-WATCH ALERT [established:{S + 600}:W0:{S + 600}]"]


def test_f11_every_other_slot_missed_opens_w0_at_the_fourth(tmp_path):
    world = World(tmp_path)
    world.poll(0)
    world.time = S + 300 + 125
    run.watch_once(world.setup)
    world.poll(2)
    assert world.relayed == []
    world.time = S + 900 + 125
    run.watch_once(world.setup)
    assert world.heads() == [f"ELECTION-WATCH ALERT [established:{S + 900}:W0:{S + 900}]"]


def test_the_watcher_catches_up_after_it_was_itself_down(tmp_path):
    world = World(tmp_path)
    world.poll(0)
    world.time = S + 1500 + 125
    out = run.watch_once(world.setup)
    assert out["marked_missing"] == [S + 300, S + 600, S + 900, S + 1200, S + 1500]
    assert len(world.relayed) == 1 and "W0:" in world.relayed[0]


def test_the_watcher_delivers_what_the_poller_could_not(tmp_path):
    world = World(tmp_path)
    world.relay_down = True
    absent_until(world, 5)
    assert world.relayed == [] and len(watch.pending(world.state())) == 1
    world.relay_down = False
    world.time += 60
    out = run.watch_once(world.setup)
    assert len(out["delivery"]["sent"]) == 1 and len(world.relayed) == 1


def test_shadow_mode_sends_nothing_and_keeps_every_message(tmp_path):
    world = World(tmp_path, send_messages=False, alive_hour=1)
    absent_until(world, 5)
    world.time = S + 1500 + 7200
    run.alive(world.setup)
    assert world.relayed == []
    lines = [
        json.loads(line) for line in (world.setup.directory / "shadow.log").read_text().splitlines()
    ]
    assert [line["text"].split("\n")[0].split(" [")[0] for line in lines] == [
        "ELECTION-WATCH ALERT",
        "ELECTION-WATCH running",
    ]
    assert lines[0]["at"] == S + 1503
    assert not watch.pending(world.state()), (
        "nothing is left to flood out when sending is turned on"
    )


def test_a_shadow_log_that_cannot_be_written_leaves_the_event_pending(tmp_path):
    world = World(tmp_path, send_messages=False)
    absent_until(world, 4)
    (world.setup.directory / "shadow.log").mkdir()
    world.poll(5)
    assert len(watch.pending(world.state())) == 1


def day(text):
    return text.split("[alive:")[1].split("]")[0]


def test_the_daily_message_goes_out_once_a_day_at_or_after_its_hour(tmp_path):
    world = World(tmp_path, alive_hour=1)
    midnight = S - S % 86400
    world.time = midnight + 3599
    assert run.alive(world.setup) is False and world.relayed == []
    world.time = midnight + 3600
    assert run.alive(world.setup) is True
    assert world.relayed[0].split("\n") == [
        f"ELECTION-WATCH running [alive:{day(world.relayed[0])}]",
        "no slot recorded yet",
        "open alerts: 0",
        "messages waiting: 0",
    ]
    world.time = midnight + 86399
    assert run.alive(world.setup) is False and len(world.relayed) == 1
    world.time = midnight + 86400 + 3600
    assert run.alive(world.setup) is True and len(world.relayed) == 2
    assert day(world.relayed[1]) != day(world.relayed[0])


def test_the_daily_message_reports_the_state(tmp_path):
    world = World(tmp_path, alive_hour=1)
    world.relay_down = True
    absent_until(world, 5)
    world.relay_down = False
    world.time = S + 1500 + 20
    assert run.alive(world.setup) is True
    lines = world.relayed[0].split("\n")
    assert lines[1] == f"newest slot {S + 1500}: usable"
    assert lines[2] == f"open alerts: 1 (W1:{E}:A:{S + 1500})"
    assert lines[3] == "messages waiting: 1"


def test_a_daily_message_that_was_not_taken_is_tried_again(tmp_path):
    world = World(tmp_path, alive_hour=1)
    world.time = S - S % 86400 + 7200
    world.relay_down = True
    assert run.alive(world.setup) is False
    with world.setup.sending_lock.open("a") as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        world.relay_down = False
        assert run.alive(world.setup) is False and world.relayed == []
    assert run.alive(world.setup) is True and len(world.relayed) == 1
    assert run.alive(world.setup) is False


def test_a_damaged_daily_record_does_not_stop_the_message(tmp_path):
    world = World(tmp_path, alive_hour=1)
    world.time = S - S % 86400 + 7200
    world.setup.directory.mkdir()
    for content in ("not json", "[]", '{"day": 5}'):
        (world.setup.directory / "alive.json").write_text(content)
        assert run.alive(world.setup) is True


def test_the_watcher_sends_the_daily_message_too(tmp_path):
    world = World(tmp_path, alive_hour=5)
    world.poll(0)
    world.time = S + 60
    assert run.watch_once(world.setup)["alive_sent"] is True
    assert run.watch_once(world.setup)["alive_sent"] is False
    assert world.heads() == ["ELECTION-WATCH running [alive:2026-12-22]"]


def test_status_names_what_a_person_needs(tmp_path):
    world = World(tmp_path)
    world.relay_down = True
    absent_until(world, 5)
    alert = f"W1:{E}:A:{S + 1500}"
    world.setup.receipts.write_text(f"{alert}\nW1:{E}:Z:1\n")
    out = run.status(world.setup)
    assert out["send"] is True and out["high_water"] == 5500
    assert out["open_alerts"] == [alert] and out["acknowledged"] == [alert]
    assert out["waiting"] == [f"established:{S + 1500}:{alert}"]
    assert [slot["s"] for slot in out["newest_slots"]] == [S + 600, S + 900, S + 1200, S + 1500]
    assert out["newest_slots"][-1] == {
        "s": S + 1500,
        "r": S + 1503,
        "status": "usable",
        "reason": None,
        "election": E,
    }
    json.dumps(out)


GOOD = {
    "version": 1,
    "state_dir": "/var/lib/watch",
    "elector": "-1:" + "3" * 64,
    "roster": {"repo": "/srv/memo", "commit": "a" * 40, "path": "rosters/epoch.json"},
    "receipts": "/var/lib/watch-receipts",
    "send": False,
    "alive_hour_utc": 0,
}


def test_a_good_watch_configuration(tmp_path):
    path = tmp_path / "watch.json"
    path.write_text(json.dumps(GOOD))
    assert run.watch_config(path) == GOOD


@pytest.mark.parametrize(
    "change",
    [
        lambda w: w.update(version=2),
        lambda w: w.pop("send"),
        lambda w: w.update(extra=1),
        lambda w: w.update(state_dir="relative/dir"),
        lambda w: w.update(state_dir=5),
        lambda w: w.update(state_dir=str(Path(run.__file__).resolve().parents[1] / "state")),
        lambda w: w.update(receipts="receipts"),
        lambda w: w.update(elector="-1:" + "3" * 63),
        lambda w: w.update(elector="0:" + "3" * 64),
        lambda w: w.update(elector="-1:" + "A" * 64),
        lambda w: w.update(elector=None),
        lambda w: w.update(roster=None),
        lambda w: w["roster"].update(repo="memo"),
        lambda w: w["roster"].update(commit="a" * 39),
        lambda w: w["roster"].update(commit="HEAD"),
        lambda w: w["roster"].update(commit="main"),
        lambda w: w["roster"].update(path="/etc/passwd"),
        lambda w: w["roster"].update(path="../x.json"),
        lambda w: w["roster"].update(path="a/../../x.json"),
        lambda w: w["roster"].update(path="--output=x"),
        lambda w: w["roster"].update(path=""),
        lambda w: w["roster"].update(path=5),
        lambda w: w["roster"].update(extra="x"),
        lambda w: w.update(send="yes"),
        lambda w: w.update(send=1),
        lambda w: w.update(alive_hour_utc=24),
        lambda w: w.update(alive_hour_utc=-1),
        lambda w: w.update(alive_hour_utc=True),
        lambda w: w.update(alive_hour_utc="0"),
    ],
)
def test_a_bad_watch_configuration_is_refused(tmp_path, change):
    w = json.loads(json.dumps(GOOD))
    change(w)
    path = tmp_path / "watch.json"
    path.write_text(json.dumps(w))
    with pytest.raises(watch.WatchError):
        run.watch_config(path)


def test_an_unreadable_watch_configuration_is_refused(tmp_path):
    for content in (None, "not json", "[]"):
        path = tmp_path / "watch.json"
        if content is not None:
            path.write_text(content)
        with pytest.raises(watch.WatchError):
            run.watch_config(path)


@pytest.mark.parametrize(
    "outcome,expected",
    [
        ((0, "yes\n"), True),
        ((0, "no\n"), False),
        ((0, ""), False),
        ((1, "yes\n"), False),
        (subprocess.TimeoutExpired("timedatectl", 5), False),
        (FileNotFoundError("timedatectl"), False),
    ],
)
def test_the_kernel_clock_check(outcome, expected):
    seen = []

    def fake(argv, **kwargs):
        seen.append((argv, kwargs["timeout"]))
        if isinstance(outcome, Exception):
            raise outcome
        return types.SimpleNamespace(returncode=outcome[0], stdout=outcome[1])

    assert run.kernel_clock_synced(fake) is expected
    assert seen == [
        (
            ["timedatectl", "show", "--property=NTPSynchronized", "--value"],
            run.CLOCK_TIMEOUT_SECONDS,
        )
    ]


class FakeMonitor:
    """What build() takes from the coordinator monitor, without a network."""

    def __init__(self, tmp_path, zero=None):
        self.root = tmp_path / "monitor-state"
        self.root.mkdir(mode=0o700)
        zero = zero or ["-1", "-9223372036854775808", "0", "zero-root", "zero-file"]
        (self.root / "identity.json").write_text(json.dumps({"global_id": 2, "zero_state": zero}))
        self.locks = tmp_path / "locks"
        self.locks.mkdir()
        self.bound = []
        self.waits = []

    def config(self, path):
        return {
            "tos_root": "/tos-root",
            "state_dir": str(self.root),
            "python": "/py",
            "alert": {"token_file": "/t", "chat_file": "/c", "state_dir": "/a"},
            "team_nodes": [{"local_port": 18881}, {"local_port": 18882}],
        }

    def bind_identity(self, c):
        self.bound.append(c["state_dir"])

    def urls(self, c):
        return [f"http://localhost:{n['local_port']}" for n in c["team_nodes"]]

    def runtime_locks(self):
        return self.locks

    def tool(self, name):
        assert name == "check-handover.py"
        outer = self

        class Pacer:
            def __init__(self, interval, lock):
                self.interval, self.lock = interval, lock

            def wait(self):
                outer.waits.append((self.interval, self.lock.name))

        return types.SimpleNamespace(Pacer=Pacer)


def write_watch(tmp_path, **changes):
    w = {
        **json.loads(json.dumps(GOOD)),
        "state_dir": str(tmp_path / "watch-state"),
        "receipts": str(tmp_path / "receipts"),
        **changes,
    }
    path = tmp_path / "watch.json"
    path.write_text(json.dumps(w))
    return path


def test_build_takes_sources_identity_pacing_and_relay_from_the_monitor(tmp_path, monkeypatch):
    monitor = FakeMonitor(tmp_path)
    monkeypatch.setattr(run, "_monitor", lambda: monitor)
    monkeypatch.setenv("TOS_ROOT", "before")
    calls = []
    lib = __import__("testnet_lib")
    monkeypatch.setattr(
        lib, "rpc", lambda url, method, /, **params: calls.append((url, method, params)) or "R"
    )
    setup = run.build(tmp_path / "monitor.json", write_watch(tmp_path))
    assert monitor.bound == [str(monitor.root)]
    assert setup.config == read.Config(
        ("http://localhost:18881", "http://localhost:18882"),
        (-1, "-9223372036854775808", 0, "zero-root", "zero-file"),
        "-1:" + "3" * 64,
    )
    assert setup.sending_lock == monitor.root / "notify.lock"
    assert (
        setup.directory == tmp_path / "watch-state"
        and setup.directory.stat().st_mode & 0o777 == 0o700
    )
    assert setup.send is False and setup.alive_hour_utc == 0
    assert setup.rpc("http://localhost:18882", "runGetMethod", method="m", seqno=5) == "R"
    assert calls == [("http://localhost:18882", "runGetMethod", {"method": "m", "seqno": 5})]
    import hashlib

    name = "rpc-" + hashlib.sha256(b"http://localhost:18882").hexdigest()[:16] + ".lock"
    assert monitor.waits == [(0.6, name)], "the monitor's own pacing lock for that node"
    assert abs(setup.now() - __import__("time").time()) < 5


def test_build_refuses_a_shared_or_open_state_directory(tmp_path, monkeypatch):
    monitor = FakeMonitor(tmp_path)
    monkeypatch.setattr(run, "_monitor", lambda: monitor)
    monkeypatch.setenv("TOS_ROOT", "before")
    with pytest.raises(watch.WatchError, match="its own directory"):
        run.build(tmp_path / "m.json", write_watch(tmp_path, state_dir=str(monitor.root)))
    loose = tmp_path / "loose"
    loose.mkdir(mode=0o755)
    loose.chmod(0o755)
    with pytest.raises(watch.WatchError, match="mode 0700"):
        run.build(tmp_path / "m.json", write_watch(tmp_path, state_dir=str(loose)))


def test_build_binds_the_watch_directory_to_one_network(tmp_path, monkeypatch):
    monitor = FakeMonitor(tmp_path)
    monkeypatch.setattr(run, "_monitor", lambda: monitor)
    monkeypatch.setenv("TOS_ROOT", "before")
    path = write_watch(tmp_path)
    setup = run.build(tmp_path / "m.json", path)
    bound = json.loads((setup.directory / "identity.json").read_text())
    assert bound == {
        "zero_state": [-1, "-9223372036854775808", 0, "zero-root", "zero-file"],
        "elector": "-1:" + "3" * 64,
    }
    watch.commit(
        setup.directory, lambda state: watch.advance(state, {"s": S, "status": watch.MISSING})
    )
    run.build(tmp_path / "m.json", path)  # the same network again: accepted

    # The monitor moves to a new genesis; the watch's directory was not replaced.
    other = dict(json.loads((monitor.root / "identity.json").read_text()))
    other["zero_state"][3] = "another-root"
    (monitor.root / "identity.json").write_text(json.dumps(other))
    before = (setup.directory / "state.json").read_bytes()
    with pytest.raises(watch.WatchError, match="another network"):
        run.build(tmp_path / "m.json", path)
    assert (setup.directory / "state.json").read_bytes() == before
    assert json.loads((setup.directory / "identity.json").read_text()) == bound

    with pytest.raises(watch.WatchError, match="another network"):
        run.build(tmp_path / "m.json", write_watch(tmp_path, elector="-1:" + "5" * 64))


def test_build_refuses_a_directory_with_state_and_no_identity(tmp_path, monkeypatch):
    monitor = FakeMonitor(tmp_path)
    monkeypatch.setattr(run, "_monitor", lambda: monitor)
    monkeypatch.setenv("TOS_ROOT", "before")
    path = write_watch(tmp_path)
    directory = tmp_path / "watch-state"
    directory.mkdir(mode=0o700)
    (directory / "state.json").write_text("{}")
    with pytest.raises(watch.WatchError, match="without an identity"):
        run.build(tmp_path / "m.json", path)
    assert not (directory / "identity.json").exists()
    (directory / "state.json").unlink()
    (directory / "identity.json").write_text("not json")
    with pytest.raises(watch.WatchError, match="cannot be read"):
        run.build(tmp_path / "m.json", path)


def test_the_built_roster_reader_names_the_pinned_commit(tmp_path, monkeypatch):
    monitor = FakeMonitor(tmp_path)
    monkeypatch.setattr(run, "_monitor", lambda: monitor)
    monkeypatch.setenv("TOS_ROOT", "before")
    seen = []
    monkeypatch.setattr(
        read, "load_roster", lambda repo, commit, path: seen.append((repo, commit, path)) or ROSTER
    )
    setup = run.build(tmp_path / "m.json", write_watch(tmp_path))
    assert setup.roster() == ROSTER and seen == [("/srv/memo", "a" * 40, "rosters/epoch.json")]


def test_main_prints_one_line_and_fails_on_a_refusal(tmp_path, monkeypatch, capsys):
    def refuse():
        raise ValueError("configuration must match\nsecond line")

    monkeypatch.setattr(run, "_monitor", refuse)
    assert (
        run.main(
            ["--config", str(tmp_path / "m.json"), "--watch", str(tmp_path / "w.json"), "watch"]
        )
        == 1
    )
    out = capsys.readouterr()
    assert out.out == "" and out.err.startswith(
        "election watch refused (ValueError): configuration must match"
    )
    assert "Traceback" not in out.err


def test_main_runs_each_command(tmp_path, monkeypatch, capsys):
    world = World(tmp_path)
    monkeypatch.setattr(run, "build", lambda config, w: world.setup)
    argv = ["--config", "m.json", "--watch", "w.json"]
    assert run.main([*argv, "poll"]) == 0
    assert capsys.readouterr().out.strip() == f"slot {S}: usable"
    world.time = S + 400
    assert run.main([*argv, "watch"]) == 0
    assert json.loads(capsys.readouterr().out)["marked_missing"] == []
    world.time = S + 425
    assert run.main([*argv, "watch"]) == 0
    assert json.loads(capsys.readouterr().out)["marked_missing"] == [S + 300]
    assert run.main([*argv, "status"]) == 0
    assert json.loads(capsys.readouterr().out)["newest_slots"][-1]["status"] == "missing"


def test_pools_and_roster_come_from_the_readers_fixtures():
    assert ROSTER["seats"] == POOLS
