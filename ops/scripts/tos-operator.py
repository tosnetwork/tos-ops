#!/usr/bin/env python3
"""What a genesis validator operator runs on their own hosts.

FOR YOU, THE OPERATOR: `bundle`, the one file you send before genesis

  sudo python3 {install_root}/scripts/tos-operator.py bundle \\
    --name <NODE_NAME> --operator-label <OPERATOR_LABEL> --rev <TOS_COMMIT> \\
    --pool-owner <POOL_OWNER_ADDRESS> --preflight /root/tos-bundle/preflight.json \\
    --clock /root/tos-bundle/clock.txt --out-dir /root/tos-bundle

  What it does, step by step:
    1. reads the post-build preflight report you made (--preflight) and refuses
       unless it has no FAIL and `sha256`, `sha256-backend` and `disk` PASS;
    2. reads your saved check-clock.py line (--clock); it must be `clock ok:`;
    3. checks the release binaries against SHA256SUMS and reads BUILD-INFO and
       /etc/tos/TOSCTL-BUILD-INFO (both must name --rev);
    4. reads your operator wallet's public address (init-operator.sh
       --wallet-only, which creates the wallet only if it does not exist yet);
    5. derives your staking pool locally from the pinned pool code (hash in the
       profile), --pool-owner and that wallet address: no round-trip;
    6. builds record.json with that pool as validator id, from config.json and
       `tos-pq-consensus-key show` (public key only, run as the seed's owner);
    7. scans every file for private material and refuses to package on a hit;
    8. writes bundle-<NODE_NAME>.tar (deterministic: same inputs, same sha256)
       and prints its sha256.
  With --final (the final bundle) it checks your tos-ops checkout is the final
  ceremony revision (rev-parse; diff --name-only limited to profile.json and
  Markdown), the installed profile.json SHA-256 and the global-config.json
  SHA-256, and writes bundle-<NODE_NAME>-final.tar.
  A standby seat adds --standby: step 1 then wants a preflight run with
  --role validator --role archive (the archive disk floor); the bundle holds the
  same files, nothing more.

  Exactly what is collected (tos_bundle.BUNDLE_FILES; a test keeps this
  list equal to the code):
    manifest.json        node name, operator label, network, tos commit, and the
                         SHA-256 and size of each file below
    preflight.json       your post-build preflight report: pass/fail per check,
                         OS, CPU model and count, CPU SHA-256 flags, memory and
                         free disk in GiB, NTP, ufw and port state, public IPv4
    clock.txt            the check-clock.py line: NTP daemon, sources, offset
    SHA256SUMS           the release binaries' digests (compared with the team's
                         reference build for your Ubuntu release)
    BUILD-INFO           commit, build host name, CPU model, compiler, Ubuntu
                         release, flags, build time (selects the reference)
    TOSCTL-BUILD-INFO    commit and tosctl's SHA-256 (same comparison)
    wallet-address.txt   your operator wallet's PUBLIC address (your pool's
                         validator role)
    pool.json            your pool and its public inputs: code hash, pool owner,
                         operator wallet (the coordinator derives it again)
    record.json          your public genesis record: operator label, pool,
                         ADNL id, public consensus key and key id, public
                         IPv4:port (goes into genesis-records.json)
  The --final bundle holds only manifest.json, wallet-address.txt and final.json
  (tos-ops revision, changed file names, profile.json and global-config.json
  SHA-256).

  Never collected: no mnemonic or seed phrase, no private key, no consensus
  seed, no vault file or vault master key, no password, no shell history, no
  environment variables, no other file, and no real name, e-mail address or ID
  document. Enforced by the allowlist above (nothing else can be packed, and
  the coordinator's intake refuses any other name), by the private-material
  scan (secret words, PEM private keys, a seed-phrase-like run of words, and
  this host's actual consensus seed and vault master key in hex and base64:
  a hit refuses to package; a best-effort net over free text, not a proof),
  and by you: inspect the tar before sending it,
    tar -tvf bundle-<NODE_NAME>.tar
    tar -xOf bundle-<NODE_NAME>.tar record.json

  What you see:
    bundle-<NODE_NAME>.tar  sha256=<64 hex>
    contents: manifest.json, preflight.json, clock.txt, SHA256SUMS, BUILD-INFO, TOSCTL-BUILD-INFO, wallet-address.txt, pool.json, record.json
    pool -1:<64 hex> (owner -1:<64 hex>, operator wallet -1:<64 hex>)
    inspect it with: tar -tvf bundle-<NODE_NAME>.tar; tar -xOf bundle-<NODE_NAME>.tar record.json
    send bundle-<NODE_NAME>.tar and this sha256 privately to your coordinator
  What the coordinator sees (tos-coordinator.py intake) and may send back:
    | node   | status   | problems                                      |
    | ext-02 | failed   | preflight: preflight sha256-backend is WARN ...  |
    Hello, your bundle for ext-02 (sha256 <...>) was checked and is not
    accepted yet:
     - preflight sha256-backend is WARN, not PASS (run the preflight after the build)
       Fix: <what to do>

  Where it goes: send the tar and its sha256 privately to your coordinator (the
  person named in your seat notification) by Discord direct message. It holds
  public information only. tos_bundle.py has the full description.

FOR YOU, THE APPLICANT: `apply`, the application package (before the build)

  sudo python3 ~/tos-ops/ops/scripts/tos-operator.py apply \\
    --out-dir ~/tos-apply [--answers FILE.json]
  (`apply` and `bundle` refuse an --out-dir, or a default current directory,
  inside the tos-ops checkout.)

  Step by step: asks the questions it cannot detect (Discord handle, operator
  label, individual or organization, time zone, availability, independence,
  terms read) and asks again on a bad answer; reads the host facts with
  preflight.py's read-only facts script and the disk's rotational flag; judges
  them with the preflight floors (pre-build) and removes every IPv4 address;
  scans for private material and any IPv4 address; writes apply-<discord handle>.tar
  (reproducible apart from live measurements such as free disk and the NTP
  offset) and prints its sha256.
  Collected (tos_apply.APPLY_FILES): manifest.json, answers.json (your
  answers), host.json (OS, architecture, vCPUs, CPU model, RAM and visible
  memory, disk type and free GiB, public IPv4 yes/forwarding/no/unknown but
  never the address, SHA-256 flags, a hashed host fingerprint),
  preflight.json (pre-build result without addresses).
  Never collected: no IP address, no wallet, no key, no seed or mnemonic, no
  vault credential, no password, no shell history, no environment variables,
  no other file, and no real name, e-mail address or ID document.
  What you see:
    apply-<discord handle>.tar  sha256=<64 hex>
    contents: manifest.json, answers.json, host.json, preflight.json
    detected: Ubuntu 24.04 x86_64, 8 vCPUs, ... SHA-256 acceleration yes
    inspect it with: tar -tvf apply-<discord handle>.tar; tar -xOf apply-<discord handle>.tar host.json
  Send it privately to your coordinator by Discord direct message before
  2026-12-01 23:59 UTC. tos_apply.py has the full description; APPLY.md
  the short guide.

Subcommands, in ceremony order:

  pregenesis-config OUT
      Write the placeholder global config the engine's first start needs
      before the real one exists (see tos_lib.pregenesis_config).

  record --db DIR --seed FILE --validator-id ID --operator NAME --address IP:PORT
      Build the operator's public genesis record from the node database the
      first start created and the consensus seed beside it. ID is the staking
      account, the pool `tos-elections.py pool` derived for this
      validator (64 hex digits or -1:<64 hex digits>); it is the validator id
      genesis records and the node is bound to. The output holds public
      values only and is what the operator sends to the coordinator.

  rotation-record --db DIR --seed FILE --validator-id ID --algorithm SUITE
                  --committee current|next --anchor FILE --request FILE --material DIR
      Verify a selected v17 consensus key against the proved CP34 or CP36
      at the coordinator's named block, then print a public rotation record.

  configure --db DIR --role validator|fullnode --client-dir DIR
      Phase 2 of the first start, with the node stopped: add a loopback-only
      console (and, on a full node, a lite server) to config.json. The console
      client key is written to --client-dir for the operator; the server keys
      go into the node keyring.

  submission-priority --db DIR [--priority N] [--wait SECONDS]
      On a running full node, give externals submitted to its own lite server
      check priority N (default 1) over externals relayed from the network,
      through the node's console (`set-ext-message-pool-options-json`, which
      validates and persists the setting). Every other pool option is kept.
      Retries until the console answers or --wait expires.

  rpc-config --global-config FILE --liteserver-pub FILE --port N --out FILE
      The liteserver configuration tos-rpc trusts on an rpc host: the
      published global config with its liteservers replaced by the co-hosted
      full node's own lite server on 127.0.0.1:N (the key `configure` wrote to
      the full node's client dir as liteserver.pub). Refuses the placeholder
      config and an existing FILE.

  master-wallet --config FILE [--require]
      What init-operator.sh does about tosctl's master wallet, which the
      election task needs: prints `set` when FILE (tosctl-config.json) has
      none, `keep` when it has exactly the epoch-5 record (vault key
      master-wallet-secret, V3R2, subwallet 42, workchain 0), and refuses any
      other master wallet. --require refuses unless it is configured.

  onboard --name NAME --pool=POOL --owner=OWNER [--tos-root DIR] [--rpc URL] [--out FILE]
      POOL and OWNER are masterchain addresses, -1:<64 hex>; give them with `=`
      (a separate token starting with "-" is otherwise taken for an option). A
      space-separated -1: address after an option is joined to it before
      parsing (tos_lib.cli_argv), so both forms work here.
      As root, on the operator's own validator host, after the coordinator
      reports its steps done (tos-elections.py onboard --no-host): every
      host-side step of election onboarding, each skipped when its result is
      already there, so a rerun changes nothing:
        1. init-operator.sh --name NAME (console key, node registration,
           tosctl's master wallet, the operator wallet op-NAME);
        2. reads POOL from this host's own node (loopback JSON-RPC, or --rpc):
           refuses unless it is active, runs the pinned single-nominator code
           (crypto/smartcont/single-nominator-pool/single-nominator-code.hex
           in --tos-root, default /var/lib/tos-build/tos, the same file the
           coordinator pins), its validator role is op-NAME, its owner role
           is --owner, and it holds a stake (elections.stake_tos) above its
           storage reserve (the coordinator sends the second unit after
           election 1);
        3. activates op-NAME (`tosctl wallet activate`: the wallet deploys
           itself from the fee money the coordinator sent; nothing else is
           sent) unless it is active, refusing while it holds no fee money;
        4. register pool-NAME and verify any existing binding;
        5. the node's latest `post-quantum consensus custody` line must name
           POOL as its validator id;
        6. create a missing binding and run enable-elections.sh --name NAME
           unless the election task is already running with this binding
           enabled; refuses unless the
           unit is active at the end.
      Existing disabled bindings require --reenable-elections even after
      interrupted setup. Do not supply it after an intentional exit.
      Prints a JSON summary of public facts (written to --out too) to send to
      the coordinator, who checks the result on chain.
      --standby (a standby seat): step 2 checks that the pool holds no principal
      (only its deployment credit; the coordinator funds it only when it promotes
      you into a vacated seat), step 6 runs enable-elections.sh --standby (a
      seat's stake; the task stays idle until the pool is funded),
      and the summary also carries this host's lite server PUBLIC key
      (console-client/liteserver.pub), which the coordinator's standby-probe
      connects with, read-only. No private key is read.
      --moved (a seat moved to this new host, OPERATOR.md section 9): step 2
      also counts the Elector's credit for the pool (compute_returned_stake),
      which the election task recovers before it stakes; it refuses while a
      stake of the old host is still frozen.

Nothing here generates or reads a wallet key.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import ipaddress
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import preflight  # noqa: E402
import tos_apply as ta  # noqa: E402
import tos_bundle as tb  # noqa: E402
import tos_lib as lib  # noqa: E402
import tos_ops as ops  # noqa: E402
import validator_host as vh  # noqa: E402

BIN = Path(os.environ.get("TOS_BIN", "/usr/local/bin"))


def tool(name: str) -> str:
    path = BIN / name
    if not path.is_file() or not os.access(path, os.X_OK):
        raise lib.TestnetError(f"{path} is not an executable; set TOS_BIN to the release binaries")
    return str(path)


def cmd_pregenesis_config(args: argparse.Namespace) -> None:
    profile = lib.load_profile(args.profile)
    lib.write_new_json(args.out, lib.pregenesis_config(profile))
    print(
        f"wrote {args.out}: for the first start only; replace it with the published global config"
    )


def as_key_owner(seed: Path, argv: list[str], euid=None, stat=os.stat) -> list[str]:
    """`argv` run as the owner of the consensus key file when this process is root.

    tos-pq-consensus-key refuses a key file owned by another user, and the seed
    belongs to the node's user (`tos`). `bundle` runs as root (it reads ufw state
    and the operator tool), so the key tool is started as that owner with setpriv,
    by numeric uid and gid with no supplementary groups, exactly as the manual path
    runs `sudo -u tos ... record`. A seed owned by root, or a non-root caller, runs
    the tool directly and the tool makes its own ownership check.
    """
    euid = os.geteuid() if euid is None else euid
    try:
        info = stat(seed)
    except OSError:
        return argv  # the key tool reports a missing or unreadable file itself
    if euid != 0 or info.st_uid == 0:
        return argv
    return [
        "setpriv",
        f"--reuid={info.st_uid}",
        f"--regid={info.st_gid}",
        "--clear-groups",
        "--",
        *argv,
    ]


def build_record(db: Path, seed: Path, validator_id: str, operator: str, address: str) -> dict:
    """The public genesis record from the node's config.json and the seed's public key.

    `tos-pq-consensus-key show` prints only the public key and its id, and runs as
    the key file's owner (as_key_owner); the seed itself never leaves the host.
    """
    config = json.loads((Path(db) / "config.json").read_text())
    adnl = lib.validator_adnl_id(config)
    seed = Path(os.path.abspath(seed))
    # cwd "/": the key owner may not be allowed into root's working directory.
    argv = as_key_owner(seed, [tool("tos-pq-consensus-key"), "show", str(seed)])
    report = lib.run(argv, cwd="/")
    key_id, public = lib.parse_consensus_key_report(report.stdout)
    record = lib.check_operator_record(
        {
            "operator": operator,
            "validator_id": validator_id.removeprefix("-1:"),
            "adnl_id": adnl.hex(),
            "public_key": public.hex(),
            "key_id": key_id.hex(),
            "address": address,
        }
    )
    engine_addrs = [
        f"{ipaddress.IPv4Address(a['ip'] % 2**32)}:{a['port']}" for a in config.get("addrs", [])
    ]
    if address not in engine_addrs:
        raise lib.TestnetError(
            f"{address} is not the address this node announces ({engine_addrs}); "
            "rerun the first start with -I <public-ip>:<port>"
        )
    return record


def cmd_record(args: argparse.Namespace) -> None:
    record = build_record(args.db, args.seed, args.validator_id, args.operator, args.address)
    if args.out:
        lib.write_new_json(args.out, record)
    print(json.dumps(record, indent=2))


def cmd_rotation_record(args: argparse.Namespace) -> None:
    production = Path(__file__).resolve().parents[2] / "production"
    if not (production / "network_check.py").is_file():
        raise lib.TestnetError("run rotation-record from a complete tos-ops checkout")
    sys.path.insert(0, str(production))
    from network_check import decode_set

    algorithm = next(
        value for value, name in lib.PQ_CONSENSUS_NAMES.items() if name == args.algorithm
    )
    param = 34 if args.committee == "current" else 36
    validator = lib.parse_hex(args.validator_id.removeprefix("-1:"), 32, "validator id").hex()
    executable = (
        str(args.proof_verifier.resolve()) if args.proof_verifier else tool("tos-proof-verify")
    )
    if args.proof_verifier and not os.access(executable, os.X_OK):
        raise lib.TestnetError(f"{executable} is not an executable proof verifier")
    verified = lib.run(
        [
            executable,
            "verify",
            "--anchor",
            str(args.anchor),
            "--request",
            str(args.request),
            "--material",
            str(args.material),
        ]
    )
    try:
        proof = json.loads(verified.stdout)
        if proof["status"] != "verified" or proof["mode"] != "historical":
            raise lib.TestnetError("rotation requires a verified historical block proof")
        if proof.get("interface") != "tos-proof-verify/1":
            raise lib.TestnetError("rotation requires proof interface tos-proof-verify/1")
        config = {
            item["index"]: lib.parse_boc(base64.b64decode(item["boc"], validate=True))
            for item in proof["config_params"]
            if item["index"] in (8, param)
        }
        block, anchor = proof["target"], proof["anchor"]
    except (KeyError, TypeError, ValueError) as exc:
        raise lib.TestnetError("invalid rotation proof output") from exc
    if 8 not in config or param not in config:
        raise lib.TestnetError(f"rotation proof must include ConfigParams 8 and {param}")
    version, _ = lib.config_version(config[8])
    if version < 17:
        raise lib.TestnetError(f"rotation record requires v17 or later, proved v{version}")
    members = decode_set(config[param])["validators"]
    found = next((row for row in members if row["id"] == validator), None)
    if found is None:
        raise lib.TestnetError(f"validator id is absent from proved ConfigParam {param}")

    try:
        local_config = json.loads((args.db / "config.json").read_text())
    except (OSError, ValueError) as exc:
        raise lib.TestnetError(f"cannot read validator config: {exc}") from exc
    adnl = lib.validator_adnl_id(local_config).hex()
    seed = Path(os.path.abspath(args.seed))
    argv = [tool("tos-pq-consensus-key"), "show", str(seed), "--algorithm", args.algorithm]
    public_report = lib.run(as_key_owner(seed, argv), cwd="/")
    key_id, public = lib.parse_consensus_key_report(public_report.stdout, algorithm)
    if (algorithm, key_id.hex(), public.hex(), adnl) != (
        found["algorithm"],
        found["key_id"],
        found["public_key"],
        found["adnl"],
    ):
        raise lib.TestnetError(f"selected key or ADNL does not match proved ConfigParam {param}")
    record = {
        "schema": "tos-validator-rotation-record/1",
        "anchor": anchor,
        "block": block,
        "committee_param": param,
        "validator_id": validator,
        "adnl_id": adnl,
        "algorithm_id": algorithm,
        "key_id": key_id.hex(),
        "public_key": public.hex(),
    }
    if args.out:
        try:
            lib.write_new_json(args.out, record)
        except OSError as exc:
            raise lib.TestnetError(f"cannot write rotation record: {exc}") from exc
    print(json.dumps(record, indent=2))


def new_keypair(workdir: Path, name: str) -> tuple[bytes, bytes, bytes]:
    """(private TL bytes, public TL bytes, short id) from generate-random-id -m keys."""
    lib.run([tool("generate-random-id"), "-m", "keys", "-n", str(workdir / name)])
    private = (workdir / name).read_bytes()
    public = (workdir / f"{name}.pub").read_bytes()
    if not private.startswith(lib.ED25519_PRIVATE_TL_PREFIX) or len(private) != 36:
        raise lib.TestnetError("generate-random-id wrote an unexpected private key format")
    if not public.startswith(lib.ED25519_PUBLIC_TL_PREFIX) or len(public) != 36:
        raise lib.TestnetError("generate-random-id wrote an unexpected public key format")
    return private, public, lib.adnl_short_id(public[4:])


def hold_config_lock(db: Path) -> int:
    """Take the engine's own configuration lock, or refuse because a node holds it.

    The engine holds a POSIX fcntl write lock on <db>/config.json.lock for its
    whole life, and tos-pq-consensus-key bind-node takes the same lock. Holding
    it here is what makes editing config.json safe; a file merely existing
    proves nothing.
    """
    import fcntl

    fd = os.open(db / "config.json.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        os.close(fd)
        raise lib.TestnetError(
            f"{db}/config.json.lock is held: the node (or bind-node) is running; stop it first"
        ) from exc
    return fd


def cmd_configure(args: argparse.Namespace) -> None:
    profile = lib.load_profile(args.profile)
    ports = profile["ports"]
    db = args.db
    config_path = db / "config.json"
    lock = hold_config_lock(db)
    if (db / "config.json.tmp").exists():
        raise lib.TestnetError(
            "config.json.tmp exists: an earlier write did not finish; inspect it first"
        )
    config = json.loads(config_path.read_text())
    if config.get("control"):
        raise lib.TestnetError("config.json already has a console; phase 2 has run")
    keyring = db / "keyring"
    if not keyring.is_dir():
        raise lib.TestnetError(f"{keyring} is missing; run the first start first")
    client_dir = lib.private_dir(args.client_dir)
    with tempfile.TemporaryDirectory(prefix="tos-keys-") as tmp:
        work = Path(tmp)
        server_private, server_public, server_id = new_keypair(work, "console-server")
        client_private, client_public, client_id = new_keypair(work, "console-client")
        lib.write_new(keyring / server_id.hex().upper(), server_private, 0o600)
        lib.write_new(client_dir / "client", client_private, 0o600)
        lib.write_new(client_dir / "client.pub", client_public, 0o644)
        lib.write_new(client_dir / "server.pub", server_public, 0o644)
        config["control"] = [
            {
                "@type": "engine.controlInterface",
                "id": lib.b64(server_id),
                "port": ports["console_tcp"],
                "allowed": [
                    {"@type": "engine.controlProcess", "id": lib.b64(client_id), "permissions": 15}
                ],
            }
        ]
        # A full node serves a lite server; so does a standby validator (--liteserver),
        # whose lite server is how the coordinator measures it and how users read
        # the archive it keeps.
        lite = args.role == "fullnode" or getattr(args, "liteserver", False)
        if lite:
            lite_private, lite_public, lite_id = new_keypair(work, "liteserver")
            lib.write_new(keyring / lite_id.hex().upper(), lite_private, 0o600)
            lib.write_new(client_dir / "liteserver.pub", lite_public, 0o644)
            config["liteservers"] = [
                {
                    "@type": "engine.liteServer",
                    "id": lib.b64(lite_id),
                    "port": ports["liteserver_tcp"],
                }
            ]
        elif config.get("liteservers"):
            raise lib.TestnetError(
                "a seat validator serves no lite server; remove it from config.json"
            )
    tmp_path = db / "config.json.tmp"
    lib.write_new(tmp_path, (json.dumps(config, indent=2) + "\n").encode(), 0o600)
    shutil.copymode(config_path, tmp_path)
    os.replace(tmp_path, config_path)
    dir_fd = os.open(db, os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)
    os.close(lock)
    print(
        f"console on TCP {ports['console_tcp']}: firewall it to loopback; client keys in {client_dir}"
    )
    if args.role == "fullnode" or getattr(args, "liteserver", False):
        print(
            f"lite server on TCP {ports['liteserver_tcp']}; publish {client_dir / 'liteserver.pub'}"
        )


LOOPBACK = "127.0.0.1"


def rpc_liteserver_config(global_config: dict, liteserver_pub: bytes, port: int) -> dict:
    """The global config with one trusted liteserver: the local full node's, on loopback."""
    if not isinstance(global_config, dict) or not isinstance(global_config.get("validator"), dict):
        raise lib.TestnetError("the global config has no validator section")
    if lib.is_pregenesis(global_config):
        raise lib.TestnetError("refused: placeholder config")
    if len(liteserver_pub) != 36 or not liteserver_pub.startswith(lib.ED25519_PUBLIC_TL_PREFIX):
        raise lib.TestnetError("the lite server key is not a generate-random-id Ed25519 public key")
    if not 0 < port < 65536:
        raise lib.TestnetError(f"lite server port {port} is out of range")
    config = {k: v for k, v in global_config.items() if k not in ("liteservers", "liteservers_v2")}
    config["liteservers"] = [
        {
            "ip": lib.ip_to_tl(LOOPBACK),
            "port": port,
            "id": {"@type": "pub.ed25519", "key": lib.b64(liteserver_pub[4:])},
        }
    ]
    return config


# tosctl service (the election task) refuses to start without a master wallet,
# and `tosctl config generate` no longer writes an implied one. The record is the
# one the generated configuration used to carry and epoch 5 ran with: the vault
# key master-wallet-secret, wallet V3R2, subwallet 42, workchain 0. The service
# creates that key in the vault on its first start, as it did then; nothing here
# creates or reads a key. init-operator.sh configures it with
# `tosctl config master-wallet set` and checks the result with --require.
MASTER_WALLET = {
    "key": {"name": "master-wallet-secret"},
    "version": "V3R2",
    "subwallet_id": 42,
    "workchain": 0,
}


def master_wallet_action(config: dict) -> str:
    """'set' when the configuration has no master wallet yet, 'keep' when it has
    exactly MASTER_WALLET; refuses anything else, so a configured master wallet,
    which may hold funds, is never replaced."""
    if "master_wallet" not in config:
        raise lib.TestnetError("the tosctl configuration has no master_wallet field")
    current = config["master_wallet"]
    if current is None:
        return "set"
    if current == MASTER_WALLET:
        return "keep"
    # The record may carry key material (tosctl accepts an inline private key or
    # key pair), so the refusal names only the fields that differ and the key's
    # kind, never a value.
    if isinstance(current, dict):
        differ = sorted(
            field
            for field in set(current) | set(MASTER_WALLET)
            if current.get(field) != MASTER_WALLET.get(field)
        )
        kind = key_kind(current.get("key"))
    else:
        differ, kind = ["(not a record)"], "unknown"
    raise lib.TestnetError(
        f"a different master wallet is configured (fields that differ: {', '.join(differ)}; "
        f"key kind: {kind}); expected the vault key master-wallet-secret, V3R2, subwallet 42, "
        "workchain 0; it is never replaced"
    )


def key_kind(key) -> str:
    """The kind of a tosctl KeyConfig, from its shape only (never its contents)."""
    if isinstance(key, dict):
        if set(key) == {"name"}:
            return "vault key"
        if "pvt_key" in key:
            return "inline private key"
        if "pub_key" in key:
            return "public key"
        return "unknown"
    if isinstance(key, str):
        return "inline key pair"
    return "unknown"


def cmd_master_wallet(args: argparse.Namespace) -> None:
    try:
        config = json.loads(args.config.read_text())
    except (OSError, ValueError) as exc:
        raise lib.TestnetError(
            f"cannot read the tosctl configuration {args.config}: {exc}"
        ) from None
    if not isinstance(config, dict):
        raise lib.TestnetError(f"{args.config} is not a tosctl configuration")
    action = master_wallet_action(config)
    if args.require and action != "keep":
        raise lib.TestnetError(f"{args.config} has no master wallet configured")
    print(action)


# A full node serving clients checks its own lite server's submissions and every external the
# network relays to it with the same checkers. Under load the relayed re-checks fill the queue
# and the node refuses its own clients' new messages; a positive priority lets those go first.
# -1 keeps a field's current value.
def submission_priority_options(priority: int) -> dict:
    if not 0 <= priority <= 1000:
        raise lib.TestnetError(f"priority {priority} is outside 0..1000")
    return {
        "max_mempool_messages": -1,
        "num_regular_checkers": -1,
        "num_priority_checkers": -1,
        "max_admission_waiters": -1,
        "max_ext_msg_per_addr": -1,
        "max_ext_msg_per_addr_time_window": -1.0,
        "local_ls_message_priority": priority,
    }


def console_argv(db: Path, port: int, command: str) -> list[str]:
    client_dir = db / "console-client"
    return [
        tool("validator-engine-console"),
        "-a",
        f"{LOOPBACK}:{port}",
        "-k",
        str(client_dir / "client"),
        "-p",
        str(client_dir / "server.pub"),
        "-c",
        command,
        "-t",
        "10",
    ]


def cmd_submission_priority(args: argparse.Namespace) -> None:
    profile = lib.load_profile(args.profile)
    options = submission_priority_options(args.priority)
    deadline = time.monotonic() + args.wait
    with tempfile.TemporaryDirectory(prefix="tos-pool-") as tmp:
        path = Path(tmp) / "ext-message-pool-options.json"
        path.write_text(json.dumps(options) + "\n")
        path.chmod(0o644)
        argv = console_argv(
            args.db, profile["ports"]["console_tcp"], f"set-ext-message-pool-options-json {path}"
        )
        while True:
            try:
                result = subprocess.run(argv, capture_output=True, text=True, timeout=30)
                accepted = result.returncode == 0 and "success" in result.stdout.split()
                detail = (result.stderr.strip() or result.stdout.strip())[-300:]
            except subprocess.TimeoutExpired:
                accepted, detail = False, "the console did not answer within 30 s"
            if accepted:
                break
            if time.monotonic() >= deadline:
                raise lib.TestnetError(f"the console did not accept the pool options: {detail}")
            time.sleep(2)
    print(f"externals submitted to this node's lite server now check at priority {args.priority}")


def cmd_rpc_config(args: argparse.Namespace) -> None:
    try:
        global_config = json.loads(args.global_config.read_text())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise lib.TestnetError(f"cannot read {args.global_config}: {exc}") from None
    try:
        public = args.liteserver_pub.read_bytes()
    except OSError as exc:
        raise lib.TestnetError(f"cannot read {args.liteserver_pub}: {exc}") from None
    lib.write_new_json(args.out, rpc_liteserver_config(global_config, public, args.port))
    print(f"wrote {args.out}: tos-rpc trusts the lite server on {LOOPBACK}:{args.port}")


# ---------------------------------------------------------------- onboard (the operator's host)

NANO = 10**9
# init-operator.sh's and enable-elections.sh's rule for NAME.
NODE_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,30}")
# What the pool keeps for storage (MIN_TOS_FOR_STORAGE in single-nominator-code.fc).
POOL_STORAGE_NANOTOS = NANO
WAIT_ACTIVE_SECONDS = 120
# The Elector (ConfigParam 1 of the testnet genesis; tos-elections.py ELECTOR).
ELECTOR = "-1:" + "3" * 64
# The pinned single-nominator code (the coordinator derives and checks the pool from
# the same file), in the tos checkout build-tosctl.sh built this host's tosctl from.
SINGLE_NOMINATOR_CODE = Path("crypto/smartcont/single-nominator-pool/single-nominator-code.hex")
DEFAULT_TOS_ROOT = Path("/var/lib/tos-build/tos")


def pinned_pool_code_hash(tos_root: Path) -> bytes:
    path = Path(tos_root) / SINGLE_NOMINATOR_CODE
    try:
        text = path.read_text().strip()
    except OSError as exc:
        raise lib.TestnetError(
            f"cannot read the pinned pool code {path}: pass --tos-root, the tos checkout "
            "at the ceremony commit"
        ) from exc
    return lib.parse_boc(bytes.fromhex(text)).hash()


class NodeReader:
    """Chain reads from this host's own node; nothing is sent through it here."""

    def __init__(self, url: str, rpc=lib.rpc):
        self.url = url
        self.rpc = lib.retrying_reads(rpc)

    def account(self, address: str) -> tuple[str, int]:
        info = self.rpc(self.url, "getAddressInformation", address=address)
        return info["state"], int(info["balance"])

    def pool_roles(self, address: str) -> tuple[str, str]:
        result = self.rpc(self.url, "runGetMethod", address=address, method="get_roles", stack=[])
        return vh.decode_pool_roles(result, address)

    def elector_credit(self, pool: str) -> int:
        """What the Elector holds ready for the pool to recover (compute_returned_stake:
        unfrozen stakes and bonuses, in `credits` until RECOVER_STAKE takes them)."""
        account = int(pool.split(":")[1], 16)
        result = self.rpc(
            self.url,
            "runGetMethod",
            address=ELECTOR,
            method="compute_returned_stake",
            stack=[["num", str(account)]],
        )
        if result.get("exit_code") != 0:
            raise lib.TestnetError(f"compute_returned_stake exited {result.get('exit_code')}")
        stack = result.get("stack") or []
        if len(stack) != 1 or not isinstance(stack[0], list | tuple) or stack[0][0] != "num":
            raise lib.TestnetError(f"compute_returned_stake returned {stack!r}, not one number")
        credit = int(str(stack[0][1]), 0)
        if credit < 0:
            raise lib.TestnetError(f"compute_returned_stake returned a negative credit {credit}")
        return credit

    def code_hash(self, address: str) -> bytes | None:
        """The representation hash of the account's code (None without code)."""
        info = self.rpc(self.url, "getAddressInformation", address=address)
        code = info.get("code") or ""
        return lib.parse_boc(base64.b64decode(code)).hash() if code else None


def onboard_host(args: argparse.Namespace, host, reader, profile: dict, sleep=time.sleep) -> dict:
    """The host-side onboarding steps, in order, each decided by what is already there."""
    name = args.name or ""
    if not NODE_NAME.fullmatch(name):
        raise lib.TestnetError("--name must be lower-case letters, digits and dashes")
    pool = lib.check_raw_address(args.pool)
    if not pool.startswith("-1:"):
        raise lib.TestnetError(f"the pool {pool} is not in the masterchain")
    if not args.owner:
        raise lib.TestnetError("--owner is required: the pool owner the coordinator named")
    expected_owner = lib.check_raw_address(args.owner)
    pinned_code = pinned_pool_code_hash(getattr(args, "tos_root", None) or DEFAULT_TOS_ROOT)
    standby = bool(getattr(args, "standby", False))
    moved = bool(getattr(args, "moved", False))
    if standby and moved:
        raise lib.TestnetError(
            "--moved and --standby exclude each other: a moved seat already stood in elections"
        )
    stake = int(profile["elections"]["stake_tos"]) * NANO
    check_standby_role(standby, pool, reader, profile)

    def step(text: str) -> None:
        print(f"== {name}: {text}", flush=True)

    step("operator tool (init-operator.sh)")
    wallet = vh.operator_wallet(
        host.run(f"{vh.names(host).scripts}/init-operator.sh --name {shlex.quote(name)}"), name
    )
    step(f"operator wallet {wallet}")

    step(f"the pool {pool}, read on this node")
    pool_state, pool_balance = reader.account(pool)
    if pool_state != "active":
        raise lib.TestnetError(
            f"the pool is {pool_state} on this node: the coordinator has not deployed it yet, or "
            "this node is not synchronized; rerun after the coordinator's hand-off"
        )
    code_hash = reader.code_hash(pool)
    if code_hash != pinned_code:
        raise lib.TestnetError(
            f"the pool runs code {code_hash.hex() if code_hash else None}, not the pinned "
            f"single-nominator code {pinned_code.hex()}: tell the coordinator (nothing was changed)"
        )
    owner, validator = reader.pool_roles(pool)
    if validator != wallet:
        raise lib.TestnetError(
            f"the pool's validator role is {validator}, not this host's op-{name} {wallet}: "
            "this host cannot stake for it; "
            + (
                "the coordinator has not pointed the pool at this host's wallet yet "
                "(change-validator), or it named another wallet; "
                if moved
                else ""
            )
            + "tell the coordinator (nothing was changed)"
        )
    if owner != expected_owner:
        raise lib.TestnetError(f"the pool's owner is {owner}, not {expected_owner}")
    # Staged funding: onboarding sends one stake; the second unit follows election 1.
    # A standby pool holds none until promotion (check_standby_role). A seat moved to
    # a new host has its principal at the Elector: its election task recovers the
    # credit before it stakes, so the credit counts. A stake still frozen does not.
    credit = reader.elector_credit(pool) if moved else 0
    if moved and pool_balance - POOL_STORAGE_NANOTOS + credit < stake:
        raise lib.TestnetError(
            f"the pool holds {pool_balance / NANO:.9f} TOS and the Elector {credit / NANO:.9f} TOS "
            f"for it to recover, less than a stake of {stake / NANO:.9f} and its reserve: a stake "
            "of the old host is still frozen. Rerun after its term ends and the stake unfreezes "
            "(nothing was changed)"
        )
    if not standby and not moved and pool_balance - POOL_STORAGE_NANOTOS < stake:
        raise lib.TestnetError(
            f"the pool holds {pool_balance / NANO:.9f} TOS, less than a stake of "
            f"{stake / NANO:.9f} and its reserve: the coordinator has not sent the principal yet "
            "(a standby pool holds none until promotion and onboards with --standby)"
        )

    vh.check_onboard_permission(host, name, args)
    wallet_state, wallet_balance = reader.account(wallet)
    if wallet_state != "active":
        if wallet_balance < ops.ACTIVATION_FEE_NANOTOS:
            raise lib.TestnetError(
                f"op-{name} holds {wallet_balance / NANO:.9f} TOS: the coordinator has not sent "
                f"its fee money yet (fund-op-{name})"
            )
        # No value moves: the wallet deploys itself from its own credit.
        step("activate the operator wallet")
        host.tosctl(f"wallet activate --name op-{name}", 150)
        waited = 0
        while True:
            wallet_state, wallet_balance = reader.account(wallet)
            if wallet_state == "active":
                break
            if waited >= WAIT_ACTIVE_SECONDS:
                raise lib.TestnetError(
                    f"op-{name} did not become active within {WAIT_ACTIVE_SECONDS} s"
                )
            sleep(3)
            waited += 3

    # A moved seat's pool is registered by address alone: its address was derived
    # from the old host's wallet, so tosctl's own derivation check cannot pass. The
    # checks above (active, the pinned code, the owner, this host's wallet as the
    # validator role) stand in for it, before the pool or the binding changes.
    pending = vh.configure_pool(host, name, pool, owner, step, moved=moved)

    step("custody: the node signs for the pool")
    vh.check_custody(host, pool)

    step("election task")
    task = vh.names(host).elections_unit
    unit = host.run(f"systemctl is-active {task} || true").strip()
    created = vh.finish_binding(host, name, pool, owner, step, pending, moved=moved)
    # A running task may still lack a newly created or repaired binding.
    if not created and unit == "active" and vh.elections_enabled(host, name):
        step(f"{task} is already running; not restarted")
    else:
        flag = " --standby" if standby else ""
        flag += vh.activation_option(host, name, args, created)
        print(
            host.run(
                f"{vh.names(host).scripts}/enable-elections.sh --name {shlex.quote(name)}{flag}"
            ),
            end="",
        )
        unit = host.run(f"systemctl is-active {task} || true").strip()
    if unit != "active":
        raise lib.TestnetError(
            f"{task} is {unit or 'unknown'} after enable-elections.sh; check "
            f"`journalctl -u {task}` and rerun"
        )
    if not vh.elections_enabled(host, name):
        raise lib.TestnetError(
            f"{task} runs, but tosctl's configuration has elections disabled for "
            f"{name} after enable-elections.sh: the task would not stake. Check `tosctl config "
            "bind ls` and rerun"
        )
    return {
        "name": name,
        "operator_wallet": wallet,
        "operator_state": wallet_state,
        "operator_nanotos": wallet_balance,
        "pool": pool,
        "owner": owner,
        "pool_nanotos": pool_balance,
        "custody_validator_id": pool.split(":")[1],
        "elections_unit": unit,
        "standby": standby,
        "moved": moved,
        "elector_credit_nanotos": credit,
        # A standby host's public lite server key, which the coordinator's
        # standby-probe connects with (read-only); public, never a private key.
        "liteserver_public_key": standby_liteserver_key() if standby else None,
    }


STANDBY_LITESERVER_PUB = Path("/var/lib/tos/validator/console-client/liteserver.pub")


def check_standby_role(standby: bool, pool: str, reader, profile: dict) -> None:
    """Refuse, before anything changes, an onboard whose --standby disagrees with the
    pool's funding. The coordinator funds each pool from the registry
    (standby-set.json): a seat pool holds a seat's stake before its first election, a
    standby pool holds nothing but its deployment credit until the coordinator
    promotes it (tos-elections.py promote). So --standby is refused on a funded
    pool, and a seat's onboarding on an unfunded one."""
    cap = lib.standby_pool_cap_nanotos(profile)
    _state, balance = reader.account(pool)
    if standby and balance > cap:
        raise lib.TestnetError(
            f"the pool holds {balance / NANO:.9f} TOS, more than a standby pool's deployment "
            f"credit ({cap / NANO:.9f}): an unpromoted standby holds no principal. If you were "
            "promoted, your election task already stakes; otherwise tell the coordinator "
            "(nothing was changed)"
        )
    # A seat's onboarding on an unfunded pool stops at onboard_host's funding check,
    # before the pool is configured or the election task enabled.


def standby_liteserver_key(path: Path = STANDBY_LITESERVER_PUB) -> str:
    """The base64 Ed25519 public key of this host's lite server (activate --standby)."""
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        raise lib.TestnetError(
            f"{path} is missing: activate the standby host with install-node.sh activate "
            "--role validator --standby, which adds the lite server"
        ) from exc
    if len(data) != 36 or not data.startswith(lib.ED25519_PUBLIC_TL_PREFIX):
        raise lib.TestnetError(f"{path} is not a generate-random-id Ed25519 public key")
    return lib.b64(data[4:])


def cmd_onboard(args: argparse.Namespace, host=None, reader=None) -> None:
    if os.geteuid() != 0:
        raise lib.TestnetError("run onboard as root on the validator host")
    profile = lib.load_profile(args.profile)
    url = args.rpc or f"http://127.0.0.1:{profile['ports']['json_rpc_loopback']}/jsonRPC"
    if args.out is not None and (args.out.exists() or args.out.is_symlink()):
        raise lib.TestnetError(f"{args.out} already exists; it is never overwritten")
    result = onboard_host(args, host or vh.LocalHost(), reader or NodeReader(url), profile)
    print(json.dumps(result, indent=2))
    if args.out is not None:
        lib.write_new_json(args.out, result)
        print(f"wrote {args.out}: send it to the coordinator")


VALIDATOR_DB = Path("/var/lib/tos/validator")
TOSCTL_ENV = Path("/etc/tos/tosctl.env")
TOSCTL_BUILD_INFO = Path("/etc/tos/TOSCTL-BUILD-INFO")
BUILD_DIR = Path("/var/lib/tos-build")


def host_secrets(seed: Path, env: Path = TOSCTL_ENV) -> list[bytes]:
    """This host's consensus seed and vault master key, only to make sure no bundle holds them.

    They are compared with the bundle's text in memory and never written anywhere.
    """
    secrets = []
    try:
        secrets.append(Path(seed).read_bytes())
    except OSError:
        pass
    try:
        for line in Path(env).read_text().splitlines():
            for found in re.finditer(r"master_key=([0-9A-Za-z+/=_-]+)", line):
                secrets.append(found.group(1).encode())
    except OSError:
        pass
    return secrets


def operator_wallet_address(host, name: str) -> str:
    """The operator wallet's public address, as init-operator.sh --wallet-only prints it.

    The script is idempotent: on a host where the wallet exists it only reads the
    address (`tosctl wallet ls --offline`); nothing else of the wallet is read.
    """
    scripts = vh.names(host).scripts
    output = host.run(f"{scripts}/init-operator.sh --name {shlex.quote(name)} --wallet-only")
    return vh.operator_wallet(output, name)


def release_digests(release: Path, names) -> dict[str, str]:
    digests = {}
    for name in names:
        path = Path(release) / name
        if path.is_file():
            digests[name] = lib.sha256_file(path)
    return digests


def ops_checkout(path: Path) -> Path | None:
    """The tos-ops git checkout `path` lies in, if any (a directory with .git and this tool)."""
    for directory in [path, *path.parents]:
        if (directory / ".git").exists() and (
            (directory / "ops" / "scripts" / "tos-operator.py").is_file()
            or (directory / "testnet" / "scripts" / "testnet-operator.py").is_file()
        ):
            return directory
    return None


# A package holds your answers and host facts: owner-only.
PACKAGE_MODE = 0o600


def owner_only(path: Path, out_dir: Path) -> None:
    """0600, owned by whoever owns the output directory.

    `apply` and `bundle` run as root (sudo); a package written into the operator's
    own directory (~/tos-apply) is handed to that directory's owner, so they can
    inspect and send it without sudo while nobody else can read it.
    """
    os.chmod(path, PACKAGE_MODE)
    owner = Path(out_dir).stat()
    if os.geteuid() == 0 and (owner.st_uid, owner.st_gid) != (0, 0):
        os.chown(path, owner.st_uid, owner.st_gid)


def write_bundle(out_dir: Path, filename: str, data: bytes) -> str:
    """Write the package atomically, owner-only; the same inputs give the same bytes."""
    out_dir = check_out_dir(out_dir)
    target = out_dir / filename
    digest = hashlib.sha256(data).hexdigest()
    if target.is_symlink():
        raise lib.TestnetError(f"{target} is a symlink")
    if target.is_file() and target.read_bytes() == data:
        # Also tightens a package an earlier tool version left readable to others.
        owner_only(target, out_dir)
        return digest
    tmp = out_dir / f".{filename}.{os.getpid()}.tmp"
    if tmp.exists() or tmp.is_symlink():
        tmp.unlink()
    lib.write_new(tmp, data, PACKAGE_MODE)
    owner_only(tmp, out_dir)
    os.replace(tmp, target)
    return digest


def check_out_dir(out_dir: Path) -> Path:
    """An existing directory outside any tos-ops checkout; checked before any question."""
    out_dir = Path(out_dir)
    if not out_dir.is_dir():
        raise lib.TestnetError(f"--out-dir {out_dir} is not a directory; create it first")
    checkout = ops_checkout(out_dir.resolve())
    if checkout is not None:
        # The package holds personal data (Discord handle, answers, host facts): it
        # must never land in a tree that could be committed.
        raise lib.TestnetError(
            f"--out-dir {out_dir} is inside the tos-ops checkout {checkout}; pass --out-dir "
            "with a directory outside it, for example: mkdir -p ~/tos-apply and "
            "--out-dir ~/tos-apply"
        )
    return out_dir


def bundle_preparation(args: argparse.Namespace, host, profile: dict) -> tuple[str, bytes]:
    name = tb.check_node(args.name)
    for flag in ("pool_owner", "preflight", "clock"):
        if not getattr(args, flag):
            raise lib.TestnetError(f"bundle needs --{flag.replace('_', '-')}")
    owner = (
        lib.check_raw_address(args.pool_owner)
        if ":" in args.pool_owner
        else vh.raw_from_friendly(args.pool_owner)
    )
    release = args.release or BUILD_DIR / f"release-{args.rev}"
    sums = (Path(release) / tb.SUMS).read_bytes()
    names = tb.parse_sums(sums.decode())
    preflight = Path(args.preflight).read_bytes()
    report = json.loads(preflight)
    public_ip = report.get("public_ip") if isinstance(report, dict) else None
    if args.public_ip and args.public_ip != public_ip:
        raise lib.TestnetError(f"--public-ip {args.public_ip} is not the preflight's {public_ip}")
    code = tb.pinned_pool_code(args.tos_root, profile)
    wallet = operator_wallet_address(host, name)
    pool = tb.pool_address(code, owner, wallet)
    db = args.db
    seed = args.seed or db / "keys" / "pq-consensus.seed"
    record = build_record(
        db, seed, pool, args.operator_label, f"{public_ip}:{profile['ports']['adnl_udp']}"
    )
    data = tb.build_preparation(
        profile=profile,
        node=name,
        revision=args.rev,
        preflight=preflight,
        clock=Path(args.clock).read_bytes(),
        sums=sums,
        release_digests=release_digests(release, names),
        build_info=(Path(release) / tb.BUILD_INFO).read_bytes(),
        tosctl_info=Path(args.tosctl_build_info).read_bytes(),
        wallet=wallet,
        owner=owner,
        code=code,
        record=record,
        secrets=host_secrets(seed, args.tosctl_env),
        standby=bool(getattr(args, "standby", False)),
    )
    return f"bundle-{name}.tar", data


def git(checkout: Path, *argv: str) -> str:
    return lib.run(["git", "-C", str(checkout), *argv]).stdout.strip()


def bundle_final(args: argparse.Namespace, host, profile: dict) -> tuple[str, bytes]:
    name = tb.check_node(args.name)
    tb.refuse_main_network_final(profile)
    for flag in ("prep_revision", "final_revision", "profile_sha256", "global_config"):
        if not getattr(args, flag):
            raise lib.TestnetError(f"--final needs --{flag.replace('_', '-')}")
    if not args.global_config_sha256 or not args.ops_checkout:
        raise lib.TestnetError("--final needs --global-config-sha256 and --ops-checkout")
    checkout = Path(args.ops_checkout)
    head = git(checkout, "rev-parse", "HEAD")
    changed = git(
        # The whole repository: only ops/network/profile.json and Markdown may change.
        checkout,
        "diff",
        "--name-only",
        args.prep_revision,
        args.final_revision,
    ).splitlines()
    data = tb.build_final(
        profile=profile,
        node=name,
        label=args.operator_label,
        revision=args.rev,
        wallet=operator_wallet_address(host, name),
        head=head,
        preparation=args.prep_revision,
        final=args.final_revision,
        changed=changed,
        profile_sha256=args.profile_sha256.lower(),
        installed_profile_sha256=lib.sha256_file(args.profile),
        checkout_profile_sha256=lib.sha256_file(checkout / "ops" / "network" / "profile.json"),
        global_config_sha256=lib.sha256_file(args.global_config),
        announced_global_config_sha256=args.global_config_sha256.lower(),
    )
    return f"bundle-{name}-final.tar", data


def cmd_bundle(args: argparse.Namespace, host=None) -> None:
    if host is None:
        if os.geteuid() != 0:
            raise lib.TestnetError("run bundle as root on the validator host")
        host = vh.LocalHost()
    check_out_dir(args.out_dir)
    profile = lib.load_profile(args.profile)
    build = bundle_final if args.final else bundle_preparation
    filename, data = build(args, host, profile)
    digest = write_bundle(args.out_dir, filename, data)
    kind, files = tb.unpack(data)
    print(f"{filename}  sha256={digest}")
    print(f"contents: {', '.join(tb.BUNDLE_FILES[kind])}")
    if kind == tb.KIND_PREPARATION:
        pool = json.loads(files[tb.POOL])
        print(
            f"pool {pool['pool']} (owner {pool['owner']}, operator wallet "
            f"{pool['operator_wallet']})"
        )
    shown = tb.RECORD if kind == tb.KIND_PREPARATION else tb.FINAL
    print(f"inspect it with: tar -tvf {filename}; tar -xOf {filename} {shown}")
    print(f"send {filename} and this sha256 privately to your coordinator")


ROTATIONAL_SCRIPT = (
    'src=$(findmnt -no SOURCE -T /var/lib 2>/dev/null); [ -n "$src" ] && '
    'lsblk -nso ROTA "$src" 2>/dev/null | tr -d " "; true'
)


def apply_facts(run=None) -> tuple[dict, str, bytes]:
    """This host's preflight facts, disk rotational flags and machine id (read only)."""
    run = run or (lambda command: preflight.local_runner(None, command, 60))
    facts = preflight.parse_facts(run(preflight.FACTS_SCRIPT).stdout)
    rotational = run(ROTATIONAL_SCRIPT).stdout
    try:
        machine_id = Path("/etc/machine-id").read_bytes()
    except OSError:
        machine_id = b""
    return facts, rotational, machine_id


def cmd_apply(args: argparse.Namespace, run=None, ask_line=input, say=print) -> None:
    if run is None and os.geteuid() != 0:
        raise lib.TestnetError("run apply as root (sudo): the firewall and ports are read as root")
    check_out_dir(args.out_dir)
    profile = lib.load_profile(args.profile)
    if args.answers:
        answers = ta.check_answers(json.loads(Path(args.answers).read_text()))
    else:
        say("TOS public testnet application. Answer each question; nothing is sent anywhere.")
        answers = ta.ask(ask_line, say)
    facts, rotational, machine_id = apply_facts(run)
    forwarding = None
    if not any(
        ipaddress.IPv4Address(a).is_global
        for a in facts.get("ipv4", "").split()
        if ta.IPV4_TEXT.fullmatch(a)
    ):
        if args.ipv4_forwarding is not None:
            forwarding = args.ipv4_forwarding == "yes"
        elif not args.answers:
            while True:
                text = ask_line(
                    "No public IPv4 address is on this host's interfaces. Does your provider give "
                    "it a public IPv4 address through NAT or UDP forwarding? (y/n): "
                )
                try:
                    forwarding = ta.yes_no(text)
                    break
                except ValueError as exc:
                    say(f"  not accepted: {exc}")
    host = ta.detect_host(facts, rotational, machine_id, forwarding)
    checked = preflight.Host(
        name=answers["operator_label"], address="0.0.0.0", roles=["validator"], ssh_user=""
    )
    results = ta.preflight_summary(preflight.evaluate_host(checked, facts, profile))
    data = ta.pack(answers, host, results, profile["network"])
    filename = f"apply-{answers['discord_handle']}.tar"
    digest = write_bundle(args.out_dir, filename, data)
    say(f"{filename}  sha256={digest}")
    say(f"contents: {', '.join(ta.APPLY_FILES)}")
    say(ta.summary_line(host))
    say(f"inspect it with: tar -tvf {filename}; tar -xOf {filename} {ta.HOST}")
    say(f"send {filename} and this sha256 privately to your coordinator")


class BundleHelp(argparse.Action):
    """Resolve the example only for help, after parsing any explicit profile."""

    def __call__(self, parser, namespace, values, option_string=None):
        try:
            root = tb.install_root(lib.load_profile(namespace.profile))
        except (OSError, ValueError, lib.TestnetError) as exc:
            parser.error(str(exc))
        if parser.description:  # absent when Python strips docstrings
            parser.description = parser.description.replace("{install_root}", root)
        parser.print_help()
        parser.exit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, add_help=False
    )
    parser.add_argument(
        "-h", "--help", action=BundleHelp, nargs=0, help="show this help message and exit"
    )
    parser.add_argument("--profile", type=Path, default=lib.PROFILE_PATH)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("pregenesis-config")
    p.add_argument("out", type=Path)
    p.set_defaults(func=cmd_pregenesis_config)

    p = sub.add_parser("record")
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--seed", type=Path, required=True)
    p.add_argument("--validator-id", required=True, help="the staking account (pool) id")
    p.add_argument("--operator", required=True)
    p.add_argument("--address", required=True, help="<public-ipv4>:<adnl-udp-port>")
    p.add_argument("--out", type=Path)
    p.set_defaults(func=cmd_record)

    p = sub.add_parser("rotation-record")
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--seed", type=Path, required=True)
    p.add_argument("--validator-id", required=True, help="the staking account (pool) id")
    p.add_argument("--algorithm", choices=tuple(lib.PQ_CONSENSUS_NAMES.values()), required=True)
    p.add_argument("--committee", choices=("current", "next"), required=True)
    p.add_argument("--anchor", type=Path, required=True)
    p.add_argument("--request", type=Path, required=True)
    p.add_argument("--material", type=Path, required=True)
    p.add_argument(
        "--proof-verifier", type=Path, help="path to the verified tos-proof-verify binary"
    )
    p.add_argument("--out", type=Path)
    p.set_defaults(func=cmd_rotation_record)

    p = sub.add_parser("configure")
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--role", choices=("validator", "fullnode"), required=True)
    p.add_argument("--client-dir", type=Path, required=True)
    p.add_argument(
        "--liteserver",
        action="store_true",
        help="validator only: also serve a public lite server (a standby host)",
    )
    p.set_defaults(func=cmd_configure)

    p = sub.add_parser("submission-priority")
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--priority", type=int, default=1)
    p.add_argument("--wait", type=float, default=120.0, help="seconds to wait for the console")
    p.set_defaults(func=cmd_submission_priority)

    p = sub.add_parser("rpc-config")
    p.add_argument("--global-config", type=Path, required=True)
    p.add_argument("--liteserver-pub", type=Path, required=True)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(func=cmd_rpc_config)

    p = sub.add_parser("master-wallet")
    p.add_argument("--config", type=Path, required=True, help="tosctl-config.json")
    p.add_argument("--require", action="store_true", help="refuse unless it is configured")
    p.set_defaults(func=cmd_master_wallet)

    p = sub.add_parser("onboard")
    p.add_argument(
        "--reenable-elections",
        action="store_true",
        help="explicitly resume bidding for an existing disabled binding, including interrupted setup",
    )
    p.add_argument("--name", required=True, help="the node name (op-NAME, pool-NAME)")
    p.add_argument("--pool", required=True, help="the pool (validator id) as -1:<64 hex>")
    p.add_argument(
        "--owner", required=True, help="the pool owner the coordinator named, checked on chain"
    )
    p.add_argument(
        "--tos-root",
        type=Path,
        default=DEFAULT_TOS_ROOT,
        help="the tos checkout at the ceremony commit (for the pinned pool code)",
    )
    p.add_argument("--rpc", help="this node's JSON-RPC (default: the loopback listener)")
    p.add_argument("--out", type=Path, help="also write the summary here (new file)")
    p.add_argument(
        "--standby",
        action="store_true",
        help="a standby pool: checks it holds no principal and enables elections with --standby",
    )
    p.add_argument(
        "--moved",
        action="store_true",
        help="a seat moved to this new host: counts the Elector's credit for the pool "
        "toward its stake, and registers the pool in tosctl by its address alone, having "
        "first checked its code, owner and validator role on chain (its address was derived "
        "from the old host's wallet, which tosctl would refuse); a rerun repairs a host "
        "an earlier version left registered with the owner (OPERATOR.md, move a validator "
        "to a new host)",
    )
    p.set_defaults(func=cmd_onboard)

    p = sub.add_parser("bundle")
    p.add_argument("--name", required=True, help="your node name from the seat notification")
    p.add_argument(
        "--operator-label", required=True, help="your operator label from the seat notification"
    )
    p.add_argument("--rev", required=True, help="the pinned tos commit (40 characters)")
    p.add_argument("--pool-owner", help="the pool owner address from the seat notification")
    p.add_argument("--preflight", type=Path, help="the post-build preflight.py --local report")
    p.add_argument("--clock", type=Path, help="a file holding check-clock.py's output line")
    p.add_argument("--public-ip", help="optional: refused unless it is the preflight's")
    p.add_argument("--release", type=Path, help="default /var/lib/tos-build/release-<rev>")
    p.add_argument("--tosctl-build-info", type=Path, default=TOSCTL_BUILD_INFO)
    p.add_argument("--tos-root", type=Path, default=DEFAULT_TOS_ROOT)
    p.add_argument("--db", type=Path, default=VALIDATOR_DB)
    p.add_argument("--seed", type=Path, help="default <db>/keys/pq-consensus.seed")
    p.add_argument("--tosctl-env", type=Path, default=TOSCTL_ENV)
    p.add_argument("--out-dir", type=Path, default=Path("."))
    p.add_argument("--final", action="store_true", help="the final-revision bundle")
    p.add_argument(
        "--standby",
        action="store_true",
        help="a standby seat: the preflight must be run with --role validator --role archive",
    )
    p.add_argument("--prep-revision", help="--final: the preparation revision")
    p.add_argument("--final-revision", help="--final: the final ceremony revision")
    p.add_argument("--profile-sha256", help="--final: the announced profile.json SHA-256")
    p.add_argument("--ops-checkout", type=Path, help="--final: your tos-ops git checkout")
    p.add_argument("--global-config", type=Path, help="--final: the downloaded global-config.json")
    p.add_argument("--global-config-sha256", help="--final: the announced SHA-256")
    p.set_defaults(func=cmd_bundle)

    p = sub.add_parser("apply")
    p.add_argument("--answers", type=Path, help="answer the questions from this JSON file")
    p.add_argument(
        "--ipv4-forwarding",
        choices=("yes", "no"),
        help="only when no public IPv4 is on an interface: the provider forwards one",
    )
    p.add_argument("--out-dir", type=Path, default=Path("."))
    p.set_defaults(func=cmd_apply)

    args = parser.parse_args(lib.cli_argv(argv))
    try:
        args.func(args)
    except lib.TestnetError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
