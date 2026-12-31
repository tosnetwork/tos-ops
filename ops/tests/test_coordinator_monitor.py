"""Coordinator schedules, no-backfill semantics, user units and risk alarms."""

import copy
import fcntl
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest
from testnet_support import SCRIPTS


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


m = load("coordinator_monitor_tests", "coordinator-monitor.py")
install = load("coordinator_monitor_installer_tests", "install-coordinator-monitor.py")
S = 1_800_000_000  # Exactly on the UTC four-hour grid.


@pytest.fixture(autouse=True)
def restore_umask(monkeypatch):
    monkeypatch.setenv("TOS_ROOT", os.environ.get("TOS_ROOT", ""))
    previous = os.umask(0o077)
    os.umask(previous)
    yield
    os.umask(previous)


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    c = {
        "version": 1,
        "python": sys.executable,
        "tos_root": str(tmp_path / "tos"),
        "fift": str(tmp_path / "fift"),
        "ceremony": str(tmp_path / "ceremony"),
        "genesis_config": str(tmp_path / "global.json"),
        "profile": str(tmp_path / "profile.json"),
        "state_dir": str(tmp_path / "state"),
        "ledger": str(tmp_path / "ledger.jsonl"),
        "first_term": S,
        "end": S + 2 * 86400,
        "team_nodes": [
            {"ssh_alias": "team-validator", "local_port": 18881},
            {"ssh_alias": "team-fullnode", "local_port": 18882},
        ],
        "sync_reports": str(tmp_path / "sync"),
        "onboarding_summaries": str(tmp_path / "onboard"),
        "alert": {
            "token_file": str(tmp_path / "token"),
            "chat_file": str(tmp_path / "chat"),
            "state_dir": str(tmp_path / "relay"),
        },
    }
    zero = {
        "workchain": -1,
        "shard": str(-(2**63)),
        "seqno": 0,
        "root_hash": "11" * 32,
        "file_hash": "22" * 32,
    }
    m.atomic(Path(c["ceremony"]) / "genesis.json", {"global_id": 2, "zero_state": zero})
    m.atomic(c["genesis_config"], {"validator": {"zero_state": zero}})
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    Path(c["state_dir"]).mkdir(mode=0o700)
    for path in ("jobs", "rpc-locks"):
        (Path(c["state_dir"]) / path).mkdir(parents=True, mode=0o700)
    return c


class Runner:
    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail

    def __call__(self, argv, **kwargs):
        self.calls.append((list(map(str, argv)), kwargs))
        if self.fail and self.fail(argv):
            raise RuntimeError("injected command failure")
        return "{}"


class Reader:
    def __init__(self, unavailable=0, team=None, flagged=None, installed=False, fail=False):
        self.unavailable, self.team, self.flagged = unavailable, team or [], flagged or []
        self.installed, self.fail = installed, fail

    def snapshot(self, now):
        if self.fail:
            raise ValueError("team disagreement")
        return {
            "parameters": [86400, 43200, 7200, 21600],
            "current": {"utime_since": S - 86400, "utime_until": S},
            "next": {"utime_since": S} if self.installed else None,
            "max_validators": 20,
            "block": {"seqno": 123},
        }

    def participants(self):
        return {
            "election_id": S,
            "elect_close": S - 7200,
            "team_without_stake": self.team,
            "status": "FLAG" if self.flagged else "OK",
            "flagged": self.flagged,
            "participants": [{"name": f"node-{i}", "pool": "-1:" + f"{i:064x}"} for i in range(20)],
        }

    def sync(self, participants, now):
        return [
            dict(p, status="UNSYNCED" if i < self.unavailable else "SYNCED")
            for i, p in enumerate(participants)
        ]


def alerts(c):
    return m.read_json(Path(c["state_dir"]) / "alerts.json", {})


def test_day_schedule_from_config_not_two_hour_defaults():
    times = m.election_times(
        {"utime_since": S - 86400, "utime_until": S}, [86400, 43200, 7200, 21600]
    )
    assert times == {
        "since": S - 86400,
        "term": S,
        "open": S - 43200,
        "close": S - 7200,
        "sync": S - 14400,
        "result": S - 6300,
    }
    # A specially sized bootstrap term uses its real until, not a fabricated duration.
    assert (
        m.election_times(
            {"utime_since": S - 100000, "utime_until": S}, [86400, 43200, 7200, 21600]
        )["term"]
        == S
    )


@pytest.mark.parametrize(
    "params", [[7200, 43200, 7200, 21600], [86400, 7200, 43200, 0], [86400, 43200, 0, 21600]]
)
def test_bad_election_schedule_is_refused(params):
    with pytest.raises(ValueError):
        m.election_times({"utime_since": S - 86400, "utime_until": S}, params)


@pytest.mark.parametrize(
    "bad,total,risk",
    [(6, 20, False), (7, 20, True), (20, 20, True), (7, 21, False), (8, 21, True), (1, 3, False)],
)
def test_strict_third_threshold(bad, total, risk):
    assert m.halt_risk(bad, total) is risk


def test_grid_and_handover_dispatch_are_independent_and_only_once(cfg):
    run = Runner()
    m.scheduler(cfg, S, run)
    instances = [argv[-1] for argv, _ in run.calls]
    assert set(instances) == {
        f"tos-coordinator-sample@{kind}-{S}.service" for kind in ("scheduled", "handover")
    }
    assert all(argv[:3] == ["systemctl", "--user", "start"] for argv, _ in run.calls)
    m.scheduler(cfg, S + 1, run)
    assert len(run.calls) == 2
    m.scheduler(cfg, S + 14400, run)
    assert run.calls[-1][0][-1] == f"tos-coordinator-sample@scheduled-{S + 14400}.service"


def test_dispatch_cannot_wait_on_a_slow_monitor(cfg):
    with (Path(cfg["state_dir"]) / "tick.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run = Runner()
        m.scheduler(cfg, S, run)
        assert len(run.calls) == 2
        assert all("alert-relay.py" not in " ".join(argv) for argv, _ in run.calls)


def test_persistent_wakeup_marks_missed_samples_without_backfill(cfg):
    run = Runner()
    m.scheduler(cfg, S + 91, run)
    assert not run.calls
    assert len(alerts(cfg)) == 2
    assert all("PENDING" in x["text"] and "backfill" in x["text"] for x in alerts(cfg).values())
    m.scheduler(cfg, S + 14400, run)
    assert len(run.calls) == 1  # The next live sample, never the old two.


@pytest.mark.parametrize("failing", ["collect", "tally"])
def test_worker_failure_is_terminal_pending_and_notified(cfg, failing):
    name = f"scheduled-{S}"
    path = Path(cfg["state_dir"]) / "jobs" / (name + ".json")
    m.atomic(path, {"state": "dispatching", "started": S})
    run = Runner(fail=lambda argv: failing in argv)
    with pytest.raises(RuntimeError):
        m.worker(cfg, name, now=lambda: S, runner=run)
    assert m.read_json(path)["state"] == "failed"
    assert "PENDING" in alerts(cfg)[name]["text"]
    assert any("alert-relay.py" in " ".join(argv) for argv, _ in run.calls)
    before = len(run.calls)
    with pytest.raises(ValueError):
        m.worker(cfg, name, now=lambda: S + 1, runner=run)
    assert len(run.calls) == before


def test_alert_send_failure_is_durable_and_later_drained(cfg):
    m.issue(cfg, "sample-failed", "sample FAILED, PENDING")
    assert m.flush_alerts(cfg, Runner(fail=lambda argv: True)) is False
    assert alerts(cfg)["sample-failed"]["sent"] is False
    good = Runner()
    assert m.flush_alerts(cfg, good) is True
    assert alerts(cfg)["sample-failed"]["sent"] is True
    assert good.calls[0][1]["input"] == "COORDINATOR sample FAILED, PENDING"


def test_open_election_checks_team_and_every_participant_flag(cfg):
    run = Runner()
    m.tick(cfg, Reader(team=["O1"], flagged=["-1:foreign"]), now=S - 36000, runner=run)
    assert f"team-{S}" in alerts(cfg) and f"participants-{S}" in alerts(cfg)
    m.tick(cfg, Reader(), now=S - 35000, runner=run)
    assert alerts(cfg)[f"team-{S}"]["active"] is False
    assert alerts(cfg)[f"participants-{S}"]["active"] is False


def test_close_plus_fifteen_requires_matching_next_set(cfg):
    m.tick(cfg, Reader(), now=S - 6301, runner=Runner())
    assert f"result-{S}" not in alerts(cfg)
    m.tick(cfg, Reader(), now=S - 6300, runner=Runner())
    assert "election failed" in alerts(cfg)[f"result-{S}"]["text"]
    m.tick(cfg, Reader(installed=True), now=S - 6200, runner=Runner())
    assert alerts(cfg)[f"result-{S}"]["active"] is False


@pytest.mark.parametrize("bad", [6, 7])
def test_first_term_sync_alarm_at_close_minus_two_hours(cfg, bad):
    m.tick(cfg, Reader(unavailable=bad), now=S - 14400, runner=Runner())
    assert ("first-term-risk" in alerts(cfg)) is (bad == 7)
    if bad == 7:
        assert "first term at risk of halting" in alerts(cfg)["first-term-risk"]["text"]
    report = m.read_json(Path(cfg["state_dir"]) / "first-election-sync.json")
    assert len(report["rows"]) == 20
    assert report["observed_at"] == S - 14400


def test_two_node_failure_alerts_and_never_fabricates_a_pass(cfg):
    for i in range(m.MONITOR_ALERT_AFTER):
        m.tick(cfg, Reader(fail=True), now=S - 36000 + 60 * i, runner=Runner())
    assert "UNKNOWN" in alerts(cfg)["monitor"]["text"]
    assert "ALERT" in (Path(cfg["state_dir"]) / "status.txt").read_text()
    m.scheduler(cfg, S, Runner())  # Independent even while network reads fail.
    assert (Path(cfg["state_dir"]) / "jobs" / f"scheduled-{S}.json").exists()


@pytest.mark.parametrize("failing_check", ["participants", "sync"])
def test_monitor_incident_recovers_only_after_every_check_succeeds(cfg, failing_check):
    class FailingCheck(Reader):
        def participants(self):
            if failing_check == "participants":
                raise ValueError("participant read failed")
            return super().participants()

        def sync(self, participants, now):
            raise ValueError("sync read failed")

    run = Runner()
    start = S - 14400
    for i in range(m.MONITOR_ALERT_AFTER):
        m.tick(cfg, FailingCheck(), now=start + 60 * i, runner=run)
    assert set(alerts(cfg)) == {"monitor"}
    assert alerts(cfg)["monitor"]["active"] is True
    assert len(run.calls) == 1
    assert "checks FAILED" in run.calls[0][1]["input"]
    assert "RECOVERED" not in run.calls[0][1]["input"]

    later = start + 60 * m.MONITOR_ALERT_AFTER
    m.tick(cfg, Reader(), now=later, runner=run)
    assert alerts(cfg)["monitor"]["active"] is False
    assert len(run.calls) == 2
    sent = run.calls[1][1]["input"].splitlines()
    assert "RECOVERED monitor" in sent
    # The first sync check really ran more than two minutes after its deadline.
    assert any("first-election sync deadline was missed" in line for line in sent)
    m.tick(cfg, Reader(), now=later + 60, runner=run)
    assert len(run.calls) == 2


def test_monitor_alerts_only_after_consecutive_failures(cfg):
    run = Runner()
    start = S - 36000
    for i in range(m.MONITOR_ALERT_AFTER - 1):
        m.tick(cfg, Reader(fail=True), now=start + 60 * i, runner=run)
        assert "monitor" not in alerts(cfg)
        assert run.calls == []
    failures = m.read_json(Path(cfg["state_dir"]) / "monitor-failures.json")
    assert failures == {"count": m.MONITOR_ALERT_AFTER - 1, "first": start}
    m.tick(cfg, Reader(fail=True), now=start + 60 * m.MONITOR_ALERT_AFTER, runner=run)
    assert alerts(cfg)["monitor"]["active"] is True
    assert len(run.calls) == 1
    assert f"for {m.MONITOR_ALERT_AFTER} consecutive ticks" in run.calls[0][1]["input"]
    # Further failures neither repeat the page nor reset the incident.
    m.tick(cfg, Reader(fail=True), now=start + 60 * (m.MONITOR_ALERT_AFTER + 1), runner=run)
    assert len(run.calls) == 1


def test_one_success_resets_the_failure_count_without_any_page(cfg):
    run = Runner()
    now = S - 36000
    for _ in range(3):
        for _ in range(m.MONITOR_ALERT_AFTER - 1):
            m.tick(cfg, Reader(fail=True), now=now, runner=run)
            now += 60
        m.tick(cfg, Reader(), now=now, runner=run)
        now += 60
        assert m.read_json(Path(cfg["state_dir"]) / "monitor-failures.json") == {"count": 0}
    assert "monitor" not in alerts(cfg)
    assert run.calls == []


@pytest.mark.parametrize("content", ["not json", "[]", '{"count": -4}', '{"count": true}'])
def test_unreadable_failure_counter_restarts_at_one(cfg, content):
    (Path(cfg["state_dir"]) / "monitor-failures.json").write_text(content)
    m.tick(cfg, Reader(fail=True), now=S - 36000, runner=Runner())
    failures = m.read_json(Path(cfg["state_dir"]) / "monitor-failures.json")
    assert failures == {"count": 1, "first": S - 36000}
    assert "monitor" not in alerts(cfg)


def test_templates_render_and_are_valid_user_units(cfg, tmp_path):
    units = install.render(cfg, tmp_path / "config.json")
    assert "Persistent=true" in units["tos-coordinator-scheduler.timer"]
    assert "dispatch" in units["tos-coordinator-scheduler.service"]
    assert "tick" in units["tos-coordinator-monitor.service"]
    assert "StrictHostKeyChecking=yes" in units["tos-coordinator-tunnel-1.service"]
    assert "ExitOnForwardFailure=yes" in units["tos-coordinator-tunnel-2.service"]
    assert "team-validator" in units["tos-coordinator-tunnel-1.service"]
    assert "team-fullnode" in units["tos-coordinator-tunnel-2.service"]
    paths = []
    for name, text in units.items():
        path = tmp_path / name
        path.write_text(text)
        paths.append(str(path))
    instance = tmp_path / f"tos-coordinator-sample@scheduled-{S}.service"
    instance.write_text(units["tos-coordinator-sample@.service"])
    paths.append(str(instance))
    result = subprocess.run(
        ["systemd-analyze", "--user", "verify", *paths], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_configuration_refuses_duplicate_team_identity_and_unsafe_paths(cfg, tmp_path):
    path = tmp_path / "config.json"
    m.atomic(path, cfg)
    assert m.config(path) == cfg
    cfg["team_nodes"][1]["ssh_alias"] = cfg["team_nodes"][0]["ssh_alias"]
    m.atomic(path, cfg)
    with pytest.raises(ValueError, match="different SSH"):
        m.config(path)


def test_configuration_marks_at_most_one_certificate_source(cfg, tmp_path):
    path = tmp_path / "config.json"
    cfg["team_nodes"][1]["certificates"] = True
    m.atomic(path, cfg)
    assert m.config(path) == cfg
    assert m.certificate_source(cfg) == m.urls(cfg)[1]
    for bad, match in (({"certificates": False}, "SSH alias"), ({"other": 1}, "SSH alias")):
        trial = copy.deepcopy(cfg)
        trial["team_nodes"][0].update(bad)
        m.atomic(path, trial)
        with pytest.raises(ValueError, match=match):
            m.config(path)
    cfg["team_nodes"][0]["certificates"] = True
    m.atomic(path, cfg)
    with pytest.raises(ValueError, match="at most one team node"):
        m.config(path)


@pytest.mark.parametrize("marked", [None, 1])
def test_collect_passes_the_certificate_source(cfg, tmp_path, marked):
    if marked is not None:
        cfg["team_nodes"][marked]["certificates"] = True
    run = Runner()
    m.collect(cfg, "scheduled", S, tmp_path / "root", tmp_path / "ledger.jsonl", runner=run)
    argv = run.calls[0][0]
    assert "collect" in argv
    if marked is None:
        assert "--certificates-from" not in argv
    else:
        i = argv.index("--certificates-from")
        assert argv[i + 1] == m.urls(cfg)[marked]
        assert argv.count("--rpc") == 2


def test_installer_only_calls_user_manager(cfg, tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    m.atomic(path, cfg)
    for key in ("fift", "profile", "genesis_config"):
        Path(cfg[key]).touch()
    for key in ("token_file", "chat_file"):
        Path(cfg["alert"][key]).touch(mode=0o600)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    calls = []

    def fake_run(argv, **kw):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="yes\n", stderr="")

    monkeypatch.setattr(install.subprocess, "run", fake_run)
    assert install.main(["--config", str(path), "--start"]) == 0
    assert all("--user" in x for x in calls if x[0] != "loginctl")
    assert any("tos-coordinator-scheduler.timer" in x for x in calls)
    assert (tmp_path / "xdg/systemd/user/tos-coordinator-sample@.service").is_file()


def test_live_dry_run_cannot_touch_the_reward_ledger(cfg, tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    m.atomic(path, cfg)
    calls = []
    monkeypatch.setattr(m, "Reader", lambda c: Reader())
    monkeypatch.setattr(
        m, "collect", lambda c, kind, start, root, ledger: calls.append((root, ledger))
    )
    monkeypatch.setattr(m.time, "time", lambda: S - 36000)
    assert m.main(["--config", str(path), "dry-run", "--live"]) == 0
    assert len(calls) == 1
    assert calls[0][1].is_relative_to(Path(cfg["state_dir"]) / "dry-run")
    assert calls[0][1] != Path(cfg["ledger"])
    assert not Path(cfg["ledger"]).exists()
    assert not list((Path(cfg["state_dir"]) / "jobs").glob("*.json"))


def test_reported_head_is_correlated_on_both_nodes_not_inferred_from_onboarding(cfg):
    from types import SimpleNamespace

    import testnet_lib as lib

    reader = m.Reader.__new__(m.Reader)
    reader.c, reader.lib = cfg, lib
    fields = ("workchain", "shard", "seqno", "root_hash", "file_hash")
    reader.checker = SimpleNamespace(full_id=lambda v: tuple(str(v[x]) for x in fields))
    name, pool, now = "node-1", "-1:" + "a" * 64, S - 14400
    participant = [{"name": name, "pool": pool}]
    m.atomic(
        Path(cfg["onboarding_summaries"]) / (name + ".json"),
        {"name": name, "pool": pool, "elections_unit": "active"},
    )
    assert reader.sync(participant, now)[0]["status"] == "UNKNOWN"
    head = {
        "workchain": -1,
        "shard": str(lib.MASTERCHAIN_SHARD),
        "seqno": 123,
        "root_hash": "a" * 64,
        "file_hash": "b" * 64,
    }
    report = {"version": 1, "name": name, "pool": pool, "observed_at": now, "head": head}
    path = Path(cfg["sync_reports"]) / (name + ".json")
    m.atomic(path, report)
    calls = []

    def rpc(url, method, **params):
        calls.append((url, method))
        return head if method == "lookupBlock" else {"gen_utime": now - 5}

    reader.rpc = rpc
    assert reader.sync(participant, now)[0]["status"] == "SYNCED"
    assert {u for u, _ in calls} == set(m.urls(cfg))
    report["observed_at"] = now - 601
    m.atomic(path, report)
    calls.clear()
    assert reader.sync(participant, now)[0]["status"] == "UNKNOWN" and not calls
    report["observed_at"] = now
    report["head"] = dict(head, root_hash="c" * 64)
    m.atomic(path, report)
    assert reader.sync(participant, now)[0]["status"] == "UNSYNCED"


@pytest.mark.parametrize("mode", ["absent", "one_absent", "transport_failure", "different"])
def test_snapshot_distinguishes_absent_next_set_from_rpc_failure(cfg, monkeypatch, mode):
    import base64
    from types import SimpleNamespace

    import testnet_lib as lib

    reader = m.Reader.__new__(m.Reader)
    reader.c, reader.lib = cfg, lib
    reader.checker = SimpleNamespace(
        check=lambda *a, **kw: {"height": 99, "block": {"seqno": 99}},
        decode_config34=lambda raw: {"utime_since": S - 86400, "utime_until": S},
    )

    def boc(values, width):
        return base64.b64encode(
            lib.serialize_boc(lib.cell_from_bits("".join(f"{n:0{width}b}" for n in values)))
        ).decode()

    params = {
        15: boc([86400, 43200, 7200, 21600], 32),
        16: boc([20, 20, 4], 16),
        34: boc([1], 8),
        36: boc([2], 8),
    }

    def rpc(url, method, **args):
        assert args["seqno"] == 99
        if args["param"] == 36:
            if mode == "transport_failure":
                raise lib.RpcError(url, method, -1, "UPSTREAM_UNAVAILABLE", "timeout", True)
            if mode == "absent" or (mode == "one_absent" and url == m.urls(cfg)[0]):
                raise lib.RpcError(url, method, -32004, "CONFIG_PARAM_ABSENT", "absent", False)
        raw = params[args["param"]]
        if mode == "different" and args["param"] == 34 and url == m.urls(cfg)[1]:
            raw = params[36]
        return {"config": {"bytes": raw}}

    reader.rpc = rpc
    reader.open_election = lambda: None
    if mode == "absent":
        assert reader.snapshot(S - 36000)["next"] is None
    else:
        with pytest.raises((ValueError, lib.RpcError)):
            reader.snapshot(S - 36000)


def test_sync_deadline_is_not_delayed_by_the_regular_five_minute_poll(cfg):
    reader = Reader(unavailable=7)
    m.tick(cfg, reader, now=S - 14401, runner=Runner())
    assert not (Path(cfg["state_dir"]) / "first-election-sync.json").exists()
    m.tick(cfg, reader, now=S - 14400, runner=Runner())
    assert "first-term-risk" in alerts(cfg)


def test_retained_set_still_discovers_a_postponed_election(cfg):
    class Postponed(Reader):
        def snapshot(self, now):
            result = super().snapshot(now)
            result["open"] = {"election_id": S + 86400, "elect_close": S + 86400 - 7200}
            return result

        def participants(self):
            result = super().participants()
            result["election_id"] += 86400
            result["elect_close"] += 86400
            result["team_without_stake"] = ["O1"]
            return result

    m.tick(cfg, Postponed(), now=S + 86400 - 36000, runner=Runner())
    assert f"team-{S + 86400}" in alerts(cfg)


def test_monitor_rpc_is_read_only_and_preserves_getter_method_parameter(cfg):
    from types import SimpleNamespace

    reader = m.Reader.__new__(m.Reader)
    calls = []
    reader.pacers = {u: SimpleNamespace(wait=lambda: None) for u in m.urls(cfg)}
    reader.lib = SimpleNamespace(rpc=lambda *args, **params: calls.append((args, params)))
    reader.rpc(m.urls(cfg)[0], "runGetMethod", method="participant_list", stack=[])
    assert calls[0][1]["method"] == "participant_list"
    with pytest.raises(ValueError, match="non-read-only"):
        reader.rpc(m.urls(cfg)[0], "sendBoc", boc="untrusted")
    assert len(calls) == 1


def test_state_is_bound_to_the_ceremony_and_global_config(cfg):
    m.bind_identity(cfg)
    identity = m.read_json(Path(cfg["state_dir"]) / "identity.json")
    global_config = m.read_json(cfg["genesis_config"])
    global_config["validator"]["zero_state"]["root_hash"] = "33" * 32
    m.atomic(cfg["genesis_config"], global_config)
    with pytest.raises(ValueError, match="different zero states"):
        m.bind_identity(cfg)
    assert m.read_json(Path(cfg["state_dir"]) / "identity.json") == identity
    genesis_path = Path(cfg["ceremony"]) / "genesis.json"
    genesis = m.read_json(genesis_path)
    genesis["zero_state"] = global_config["validator"]["zero_state"]
    m.atomic(genesis_path, genesis)
    with pytest.raises(ValueError, match="another genesis"):
        m.bind_identity(cfg)


def test_slow_alert_send_cannot_block_dispatch_or_drop_new_alerts(cfg):
    with (Path(cfg["state_dir"]) / "notify.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        m.scheduler(cfg, S + 91, Runner())
        assert len(alerts(cfg)) == 2
        assert m.flush_alerts(cfg, Runner()) is False
    m.issue(cfg, "existing", "existing failure")

    def sending(argv, **kwargs):
        m.issue(cfg, "arrived-during-send", "new failure")
        return "{}"

    m.flush_alerts(cfg, sending)
    assert alerts(cfg)["arrived-during-send"]["sent"] is False


@pytest.mark.parametrize("state", ["failed", "dispatching", "collecting"])
def test_crash_between_intent_and_completion_never_restarts_collection(cfg, state):
    name = f"scheduled-{S}"
    m.atomic(Path(cfg["state_dir"]) / "jobs" / (name + ".json"), {"state": state, "started": S})
    runner = Runner()
    m.scheduler(cfg, S + m.JOB_LIMIT + 1, runner)
    assert not runner.calls
    assert "PENDING" in alerts(cfg)[name]["text"]


def test_unknown_sync_counts_conservatively_and_cannot_be_diluted_by_extra_candidates(cfg):
    class Unknown(Reader):
        def participants(self):
            result = super().participants()
            result["participants"].append({"name": "extra", "pool": "-1:" + "f" * 64})
            return result

        def sync(self, participants, now):
            rows = super().sync(participants, now)
            return [
                dict(row, status="UNKNOWN") if row["status"] == "UNSYNCED" else row for row in rows
            ]

    m.tick(cfg, Unknown(unavailable=7), now=S - 14400, runner=Runner())
    text = alerts(cfg)["first-term-risk"]["text"]
    assert "first term at risk of halting" in text
    assert "at most 20 elected" in text and "UNKNOWN" in text


def test_pacing_locks_are_runtime_only_and_reset_with_the_boot(cfg, tmp_path, monkeypatch):
    first = m.runtime_locks()
    assert first.is_relative_to(Path(os.environ["XDG_RUNTIME_DIR"]))
    assert not first.is_relative_to(Path(cfg["state_dir"]))
    (first / "old-monotonic.lock").write_text("9999999999")
    next_boot = tmp_path / "next-runtime"
    next_boot.mkdir(mode=0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(next_boot))
    assert not (m.runtime_locks() / "old-monotonic.lock").exists()


def test_concurrent_status_writes_use_separate_temporary_files(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = tmp_path / "status.txt"
    barrier = Barrier(2)
    replace = m.os.replace

    def together(source, target):
        barrier.wait(timeout=5)
        return replace(source, target)

    monkeypatch.setattr(m.os, "replace", together)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(m.atomic, path, value) for value in ("ALERT\n", "OK\n")]
        for future in futures:
            future.result()
    assert path.read_text() in ("ALERT\n", "OK\n")
    assert list(tmp_path.iterdir()) == [path]
