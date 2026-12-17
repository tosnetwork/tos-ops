"""Run with TOSCTL_TEST_BIN set to an absolute CLI path. No validator or vault needed."""

import json
import os
import shlex
import subprocess
from pathlib import Path

import pytest
import testnet_lib as lib
import validator_host as vh

CLI = os.environ.get("TOSCTL_TEST_BIN")
pytestmark = pytest.mark.skipif(not CLI, reason="set TOSCTL_TEST_BIN for the real CLI matrix")


@pytest.mark.parametrize("mode", ["fresh", "direct", "moved", "implicit"])
def test_pool_registration_cli(tmp_path, mode):
    address, owner = ("-1:" + pair * 32 for pair in ("11", "22"))
    path = tmp_path / "config.json"
    key = {"name": "fixture"}
    node = {"server_address": "127.0.0.1:1", "server_key": key, "client_key": key, "timeouts": 1}
    wallet = {"key": key, "version": "V4R2", "subwallet_id": 42}
    binding = {"wallet": "op-node-1", "enable": False, "status": "idle"}
    moved = mode in ("moved", "implicit")
    pools = {}
    if moved:
        binding.update(pool="pool-node-1", enable=True)
        pools["pool-node-1"] = {"kind": "snp", "address": address, "owner": owner}
    if mode == "implicit":
        del binding["status"]
    cfg = {
        "nodes": {"node-1": node},
        "wallets": {"op-node-1": wallet},
        "chain_rpc": {"urls": ["http://127.0.0.1:0/"]},
        "http": {},
        "bindings": {} if mode == "fresh" else {"node-1": binding},
        "pools": pools,
    }
    path.write_text(json.dumps(cfg))

    class Host:
        def run(self, command):
            if command.startswith("cat "):
                return path.read_text()
            assert command.startswith("systemctl is-active ")
            return "inactive"

        def tosctl(self, arguments):
            assert Path(CLI).is_absolute()
            result = subprocess.run(
                [CLI, *shlex.split(arguments)],
                cwd=tmp_path,
                env={"CONFIG_PATH": str(path)},
                capture_output=True,
                text=True,
                timeout=20,
            )
            if result.returncode:
                raise lib.TestnetError(result.stderr + result.stdout)
            return result.stdout

    host = Host()

    def configure():
        pending = vh.configure_pool(host, "node-1", address, owner, lambda _: None, moved=moved)
        vh.finish_binding(host, "node-1", address, owner, lambda _: None, pending, moved=moved)

    if mode == "direct":
        before = path.read_bytes()
        # Legacy CLI lacks checked conversion. Current CLI cannot verify an offline wallet.
        with pytest.raises(
            lib.TestnetError, match="upgrade tosctl|cannot confirm direct stake recovery"
        ):
            configure()
        assert path.read_bytes() == before
        return

    configure()
    saved = json.loads(path.read_text())
    assert saved["pools"]["pool-node-1"]["address"] == address
    assert saved["pools"]["pool-node-1"].get("owner") == (None if moved else owner)
    assert saved["bindings"]["node-1"]["pool"] == "pool-node-1"
    if moved and "repair-moved" in host.tosctl("config pool --help").split():
        assert saved["bindings"]["node-1"]["enable"] is True
    before = path.read_bytes()
    configure()
    assert path.read_bytes() == before
