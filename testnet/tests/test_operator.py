import base64
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import testnet_lib as lib
from chainbuild import bits, hashmap, pq_key_root
from testnet_support import SCRIPTS

spec = importlib.util.spec_from_file_location("testnet_operator", SCRIPTS / "testnet-operator.py")
operator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(operator)

HOLD_LOCK = """
import fcntl, os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o600)
fcntl.lockf(fd, fcntl.LOCK_EX)
print("held", flush=True)
time.sleep(60)
"""


def test_config_lock_held_by_another_process_is_refused(tmp_path):
    holder = subprocess.Popen(
        [sys.executable, "-c", HOLD_LOCK, str(tmp_path / "config.json.lock")],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "held"
        with pytest.raises(lib.TestnetError, match="is held"):
            operator.hold_config_lock(tmp_path)
    finally:
        holder.kill()
        holder.wait()
    fd = operator.hold_config_lock(tmp_path)
    os.close(fd)


def test_validator_adnl_id_is_the_single_category_zero_key():
    first = lib.b64(b"\x01" * 32)
    second = lib.b64(b"\x02" * 32)
    config = {"adnl": [{"id": first, "category": 0}, {"id": second, "category": 1}]}
    assert lib.validator_adnl_id(config) == b"\x01" * 32
    config["adnl"].append({"id": second, "category": 0})
    with pytest.raises(lib.TestnetError, match="exactly one"):
        lib.validator_adnl_id(config)


def record_args(tmp_path, monkeypatch, validator_id):
    """A first-start config.json announcing 1.2.3.4:30001 and the real key report."""
    db = tmp_path / "db"
    db.mkdir()
    (db / "config.json").write_text(
        json.dumps(
            {
                "adnl": [{"id": lib.b64(b"\x05" * 32), "category": 0}],
                "addrs": [{"ip": int.from_bytes(bytes([1, 2, 3, 4]), "big"), "port": 30001}],
            }
        )
    )
    report = (Path(__file__).parent / "data" / "consensus-key-report.txt").read_text()
    monkeypatch.setattr(operator, "tool", lambda name: name)
    monkeypatch.setattr(
        operator.lib, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 0, report, "")
    )
    return operator.argparse.Namespace(
        db=db,
        seed=db / "keys" / "pq-consensus.seed",
        validator_id=validator_id,
        operator="operator-1",
        address="1.2.3.4:30001",
        out=tmp_path / "record.json",
    )


def test_record_names_the_staking_account_as_the_validator_id(tmp_path, monkeypatch):
    pool = "ab" * 32
    operator.cmd_record(record_args(tmp_path, monkeypatch, f"-1:{pool}"))
    record = json.loads((tmp_path / "record.json").read_text())
    assert record["validator_id"] == pool and record["adnl_id"] == "05" * 32
    assert lib.check_operator_record(record) == record


@pytest.mark.parametrize(
    ("suite", "committee", "param"), [(1, "current", 34), (6, "next", 36), (5, "next", 36)]
)
def test_rotation_record_matches_the_selected_key_to_the_proved_committee(
    tmp_path, monkeypatch, capsys, suite, committee, param
):
    name = lib.PQ_CONSENSUS_NAMES[suite]
    pool = "ab" * 32
    adnl = "05" * 32
    public = b"p" * lib.PQ_CONSENSUS_LENGTHS[suite][0]
    key = lib.pq_key_id(public, suite).hex()
    weight = 1000
    descriptor = (
        bits(0xB3, 8)
        + bits(int(pool, 16), 256)
        + bits(suite, 16)
        + bits(int(key, 16), 256)
        + bits(weight, 64)
        + bits(int(adnl, 16), 256)
    )
    members = bits(0x12, 8) + bits(100, 32) + bits(200, 32) + bits(1, 16) + bits(1, 16)
    vset = lib.cell_from_bits(
        members + bits(weight, 64) + "1", [hashmap({0: (descriptor, [pq_key_root(public)])}, 16)]
    )
    version = lib.cell_from_bits(bits(0xC4, 8) + bits(17, 32) + bits(0, 64))
    target = {
        "workchain": -1,
        "shard": "8000000000000000",
        "seqno": 55,
        "root_hash": "cd" * 32,
        "file_hash": "ef" * 32,
    }
    proof = {
        "status": "verified",
        "mode": "historical",
        "interface": "tos-proof-verify/1",
        "target": target,
        "anchor": dict(target, kind="zerostate", seqno=0),
        "config_params": [
            {"index": index, "boc": lib.b64(lib.serialize_boc(cell))}
            for index, cell in ((8, version), (param, vset))
        ],
    }
    args = record_args(tmp_path, monkeypatch, pool)
    selected = tmp_path / "successor.seed"
    calls = []
    controls = {
        "wrong_key": False,
        "bad_evidence": False,
        "missing_interface": False,
        "foreign_interface": False,
        "v16": False,
    }

    def run(argv, **kwargs):
        calls.append(argv)
        if argv[1] == "verify":
            result = dict(proof, status="refused" if controls["bad_evidence"] else "verified")
            if controls["missing_interface"]:
                del result["interface"]
            if controls["foreign_interface"]:
                result["interface"] = "tos-proof-verify/2"
            if controls["v16"]:
                v16 = lib.cell_from_bits(bits(0xC4, 8) + bits(16, 32) + bits(0, 64))
                result["config_params"] = [
                    {"index": 8, "boc": lib.b64(lib.serialize_boc(v16))},
                    proof["config_params"][1],
                ]
            output = json.dumps(result)
        else:
            assert argv == ["tos-pq-consensus-key", "show", str(selected), "--algorithm", name]
            shown = b"q" * len(public) if controls["wrong_key"] else public
            output = f"algorithm {name}\nkey_id {lib.pq_key_id(shown, suite).hex()}\npublic {shown.hex()}"
        return subprocess.CompletedProcess(argv, 0, output, "")

    monkeypatch.setattr(operator.lib, "run", run)
    command = [
        "rotation-record",
        "--db",
        str(args.db),
        "--seed",
        str(selected),
        "--validator-id",
        pool,
        "--algorithm",
        name,
        "--committee",
        committee,
        "--anchor",
        str(tmp_path / "anchor"),
        "--request",
        str(tmp_path / "request"),
        "--material",
        str(tmp_path),
        "--out",
        str(args.out),
    ]
    assert operator.main(command) == 0
    output = json.loads(args.out.read_text())
    assert output["committee_param"] == param and output["block"] == target
    assert output["anchor"] == proof["anchor"]
    assert output["key_id"] == key and output["algorithm_id"] == suite
    assert output["validator_id"] == pool and output["adnl_id"] == adnl
    capsys.readouterr()
    assert operator.main(command) == 1
    refused = capsys.readouterr()
    assert "already exists" in refused.err
    assert refused.out == ""
    assert json.loads(args.out.read_text()) == output
    args.out.unlink()
    missing_parent = tmp_path / "missing-parent" / "record.json"
    assert operator.main([*command[:-1], str(missing_parent)]) == 1
    refused = capsys.readouterr()
    assert "cannot write rotation record" in refused.err
    assert refused.out == ""
    assert not missing_parent.exists()
    for case, message, expected in (
        ("wrong_key", "does not match", ["verify", "show"]),
        ("bad_evidence", "requires a verified historical block proof", ["verify"]),
        ("missing_interface", "requires proof interface tos-proof-verify/1", ["verify"]),
        ("foreign_interface", "requires proof interface tos-proof-verify/1", ["verify"]),
        ("v16", "requires v17 or later", ["verify"]),
    ):
        controls[case] = True
        calls.clear()
        assert operator.main(command) == 1
        assert message in capsys.readouterr().err
        assert [argv[1] for argv in calls] == expected
        assert not args.out.exists()
        controls[case] = False
    (args.db / "config.json").write_text(
        json.dumps({"adnl": [{"id": lib.b64(b"n" * 32), "category": 0}]})
    )
    assert operator.main(command) == 1
    assert "does not match" in capsys.readouterr().err
    assert not args.out.exists()
    calls.clear()
    unknown = [value if value != name else "unknown" for value in command]
    with pytest.raises(SystemExit, match="2"):
        operator.main(unknown)
    assert not calls


class Owned:
    def __init__(self, uid, gid):
        self.st_uid, self.st_gid = uid, gid


def test_the_key_tool_runs_as_the_seed_owner_when_root():
    """tos-pq-consensus-key refuses a key file owned by another user, and the seed is
    owned by the node's user (tos): as root, the tool is started as that owner."""
    argv = ["/usr/local/bin/tos-pq-consensus-key", "show", "/var/lib/tos/validator/keys/s"]
    switched = operator.as_key_owner(Path("s"), argv, euid=0, stat=lambda p: Owned(998, 997))
    assert switched == ["setpriv", "--reuid=998", "--regid=997", "--clear-groups", "--", *argv]
    # Not root, or a root-owned seed: the tool runs directly and checks ownership itself.
    assert operator.as_key_owner(Path("s"), argv, euid=1000, stat=lambda p: Owned(998, 997)) == argv
    assert operator.as_key_owner(Path("s"), argv, euid=0, stat=lambda p: Owned(0, 0)) == argv


def key_tool_calls(tmp_path, monkeypatch):
    """record_args with a real seed file, and the key tool's calls recorded."""
    args = record_args(tmp_path, monkeypatch, "-1:" + "ab" * 32)
    args.seed.parent.mkdir()
    args.seed.write_bytes(b"\x01" * 32)
    seen = []
    report = (Path(__file__).parent / "data" / "consensus-key-report.txt").read_text()

    def run(argv, **kwargs):
        seen.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, report, "")

    monkeypatch.setattr(operator.lib, "run", run)
    return args, seen


def assert_runs_as(seen, args, uid, gid):
    argv, kwargs = seen[0]
    assert argv[:5] == ["setpriv", f"--reuid={uid}", f"--regid={gid}", "--clear-groups", "--"]
    assert argv[5:] == ["tos-pq-consensus-key", "show", str(args.seed.resolve())]
    assert kwargs == {"cwd": "/"}


def test_bundle_reads_the_public_key_as_the_seed_owner(tmp_path, monkeypatch):
    """The real ownership of the rehearsal: root runs bundle and the seed belongs to
    the node's user, so the key tool must not run as root. The owner and euid are
    injected, so the test does not depend on the uid running it."""
    args, seen = key_tool_calls(tmp_path, monkeypatch)
    original = operator.as_key_owner
    monkeypatch.setattr(
        operator,
        "as_key_owner",
        lambda seed, argv: original(seed, argv, euid=0, stat=lambda p: Owned(999, 998)),
    )
    record = operator.build_record(args.db, args.seed, args.validator_id, "op", args.address)
    assert record["validator_id"] == "ab" * 32
    assert_runs_as(seen, args, 999, 998)


@pytest.mark.skipif(os.geteuid() != 0, reason="chown to another uid needs root")
def test_bundle_as_root_switches_to_the_real_seed_owner(tmp_path, monkeypatch):
    """As root, with the seed really owned by another uid: no injection at all."""
    args, seen = key_tool_calls(tmp_path, monkeypatch)
    os.chown(args.seed, 65534, 65534)
    operator.build_record(args.db, args.seed, args.validator_id, "op", args.address)
    assert_runs_as(seen, args, 65534, 65534)


@pytest.mark.parametrize("bad", ["ab" * 31, "00" * 32, "0:" + "ab" * 32])
def test_record_refuses_a_malformed_validator_id(tmp_path, monkeypatch, bad):
    with pytest.raises(lib.TestnetError, match="validator_id"):
        operator.cmd_record(record_args(tmp_path, monkeypatch, bad))
    assert not (tmp_path / "record.json").exists()


def test_configure_adds_a_console_and_keys(tmp_path, monkeypatch):
    """Needs generate-random-id; point TOS_BIN at a release or build directory to run it."""
    bin_dir = Path(os.environ.get("TOS_BIN", "/usr/local/bin"))
    if not os.access(bin_dir / "generate-random-id", os.X_OK):
        pytest.skip("generate-random-id not available")
    monkeypatch.setattr(operator, "BIN", bin_dir)
    db = tmp_path / "db"
    (db / "keyring").mkdir(parents=True, mode=0o700)
    db.chmod(0o700)
    (db / "config.json").write_text(json.dumps({"adnl": [], "control": [], "liteservers": []}))
    (db / "config.json").chmod(0o600)
    args = operator.argparse.Namespace(
        profile=lib.PROFILE_PATH, db=db, role="fullnode", client_dir=tmp_path / "client"
    )
    operator.cmd_configure(args)
    config = json.loads((db / "config.json").read_text())
    server = config["control"][0]
    assert server["port"] == 30002
    assert server["allowed"][0]["permissions"] == 15
    assert config["liteservers"][0]["port"] == 30003
    server_key = db / "keyring" / lib.parse_b64(server["id"], 32, "id").hex().upper()
    assert server_key.stat().st_mode & 0o777 == 0o600
    client_pub = (tmp_path / "client" / "client.pub").read_bytes()
    assert lib.b64(lib.adnl_short_id(client_pub[4:])) == server["allowed"][0]["id"]
    with pytest.raises(lib.TestnetError, match="already has a console"):
        operator.cmd_configure(args)


# ---------------------------------------------------------------- tosctl's master wallet

EPOCH5_MASTER_WALLET = {
    "key": {"name": "master-wallet-secret"},
    "version": "V3R2",
    "subwallet_id": 42,
    "workchain": 0,
}


def tosctl_config(tmp_path, master_wallet):
    """A tosctl-config.json as `tosctl config generate` writes it (master_wallet
    null) or as `config master-wallet set` leaves it."""
    path = tmp_path / "tosctl-config.json"
    path.write_text(json.dumps({"wallets": {}, "pools": {}, "master_wallet": master_wallet}))
    return path


def run_master_wallet(path, *extra):
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "testnet-operator.py"),
            "master-wallet",
            "--config",
            str(path),
            *extra,
        ],
        capture_output=True,
        text=True,
    )


def test_the_master_wallet_record_is_epoch_5s():
    assert operator.MASTER_WALLET == EPOCH5_MASTER_WALLET


def test_a_generated_configuration_gets_the_master_wallet(tmp_path):
    result = run_master_wallet(tosctl_config(tmp_path, None))
    assert (result.returncode, result.stdout.strip()) == (0, "set")
    # Not yet configured: --require refuses.
    assert run_master_wallet(tosctl_config(tmp_path, None), "--require").returncode == 1


def test_the_master_wallet_step_is_idempotent(tmp_path):
    path = tosctl_config(tmp_path, EPOCH5_MASTER_WALLET)
    for extra in ((), ("--require",)):
        result = run_master_wallet(path, *extra)
        assert (result.returncode, result.stdout.strip()) == (0, "keep")


@pytest.mark.parametrize(
    "change",
    [
        {"key": {"name": "op-node-1"}},
        {"version": "V4R2"},
        {"subwallet_id": 0},
        {"workchain": -1},
    ],
)
def test_a_different_master_wallet_is_never_replaced(tmp_path, change):
    path = tosctl_config(tmp_path, dict(EPOCH5_MASTER_WALLET, **change))
    before = path.read_bytes()
    result = run_master_wallet(path)
    assert result.returncode == 1
    assert "a different master wallet is configured" in result.stderr
    assert result.stdout == ""
    assert path.read_bytes() == before


def test_a_configuration_without_the_field_is_refused(tmp_path):
    path = tmp_path / "tosctl-config.json"
    path.write_text(json.dumps({"wallets": {}}))
    result = run_master_wallet(path)
    assert result.returncode == 1 and "no master_wallet field" in result.stderr


def test_init_operator_configures_and_checks_the_master_wallet():
    """init-operator.sh asks the helper, sets exactly MASTER_WALLET with tosctl,
    then requires it, before the operator wallet; it never passes --force."""
    script = (SCRIPTS / "init-operator.sh").read_text()
    ask = script.index('testnet-operator.py" master-wallet --config "$CONFIG_PATH")')
    setter = script.index(
        "as_ctl tosctl config master-wallet set --secret-name master-wallet-secret --version V3R2"
    )
    require = script.index('master-wallet --config "$CONFIG_PATH" --require')
    wallet = script.index('tosctl wallet create --name "op-$NAME"')
    assert ask < setter < require < wallet
    assert "--force" not in script
    # The set happens only on the helper's "set", outside the --wallet-only branches.
    assert 'if [ "$master_action" = set ]; then' in script
    # subwallet 42 and workchain 0 are the command's defaults (tosctl master_wallet_cmd.rs).
    assert "--subwallet-id" not in script and "--workchain 0" not in script


SECRET_MARKER = "5ec7e75ec7e75ec7e75ec7e75ec7e75ec7e75ec7e75ec7e75ec7e75ec7e75ec7"


@pytest.mark.parametrize(
    ("key", "kind"),
    [
        (
            {"type_id": 1, "pvt_key": base64.b64encode(bytes.fromhex(SECRET_MARKER)).decode()},
            "inline private key",
        ),
        (SECRET_MARKER + SECRET_MARKER, "inline key pair"),
        ({"name": "secret-" + SECRET_MARKER}, "vault key"),
    ],
)
def test_the_refusal_never_prints_the_configured_record(tmp_path, key, kind):
    """tosctl accepts inline key material in a master-wallet record; a refusal
    names only the differing fields and the key's kind."""
    path = tosctl_config(tmp_path, dict(EPOCH5_MASTER_WALLET, key=key))
    result = run_master_wallet(path)
    assert result.returncode == 1
    assert "fields that differ: key" in result.stderr
    assert f"key kind: {kind}" in result.stderr
    b64 = base64.b64encode(bytes.fromhex(SECRET_MARKER)).decode()
    for marker in (SECRET_MARKER, b64, SECRET_MARKER[:16]):
        assert marker not in result.stdout and marker not in result.stderr


# ---------------------------------------------------------------- submission priority


def test_submission_priority_changes_only_the_local_priority():
    options = operator.submission_priority_options(1)
    assert options.pop("local_ls_message_priority") == 1
    assert options and all(value == -1 for value in options.values())


@pytest.mark.parametrize("bad", [-1, 1001])
def test_submission_priority_refuses_a_value_out_of_range(bad):
    with pytest.raises(lib.TestnetError, match="outside"):
        operator.submission_priority_options(bad)


def test_submission_priority_uses_the_nodes_own_console_keys(tmp_path, monkeypatch):
    monkeypatch.setattr(operator, "tool", lambda name: name)
    argv = operator.console_argv(tmp_path, 30002, "set-ext-message-pool-options-json /x.json")
    assert argv[1:5] == ["-a", "127.0.0.1:30002", "-k", str(tmp_path / "console-client" / "client")]
    assert argv[5:7] == ["-p", str(tmp_path / "console-client" / "server.pub")]
    assert argv[7:9] == ["-c", "set-ext-message-pool-options-json /x.json"]


def priority_args(tmp_path, wait):
    return operator.argparse.Namespace(profile=lib.PROFILE_PATH, db=tmp_path, priority=1, wait=wait)


def test_submission_priority_retries_until_the_console_accepts(tmp_path, monkeypatch):
    sent = []

    def console(argv, **kwargs):
        options = json.loads(Path(argv[-3].split()[-1]).read_text())
        sent.append(options)
        accepted = len(sent) == 3
        return subprocess.CompletedProcess(argv, 0, "success\n" if accepted else "", "")

    monkeypatch.setattr(operator, "tool", lambda name: name)
    monkeypatch.setattr(operator.subprocess, "run", console)
    monkeypatch.setattr(operator.time, "sleep", lambda seconds: None)
    operator.cmd_submission_priority(priority_args(tmp_path, wait=60))
    assert len(sent) == 3
    assert sent[-1]["local_ls_message_priority"] == 1


def test_submission_priority_refuses_when_the_console_never_accepts(tmp_path, monkeypatch):
    monkeypatch.setattr(operator, "tool", lambda name: name)
    monkeypatch.setattr(
        operator.subprocess,
        "run",
        lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "connection refused"),
    )
    monkeypatch.setattr(operator.time, "sleep", lambda seconds: None)
    with pytest.raises(lib.TestnetError, match="did not accept"):
        operator.cmd_submission_priority(priority_args(tmp_path, wait=0))


def test_submission_priority_treats_a_hung_console_as_a_failed_attempt(tmp_path, monkeypatch):
    def hung(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs.get("timeout"))

    monkeypatch.setattr(operator, "tool", lambda name: name)
    monkeypatch.setattr(operator.subprocess, "run", hung)
    monkeypatch.setattr(operator.time, "sleep", lambda seconds: None)
    with pytest.raises(lib.TestnetError, match="did not answer within 30 s"):
        operator.cmd_submission_priority(priority_args(tmp_path, wait=0))
