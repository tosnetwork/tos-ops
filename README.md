# tos-ops

[2026-12-05 public testnet genesis and validator invitation](testnet/ANNOUNCEMENT-20261205.md)

Operations tools and runbooks for TOS networks: host preparation, installation,
activation and retirement; the genesis ceremony; staking pools, journaled
funding, validator onboarding and withdrawals; monitoring, alerting and
cross-node checks.

This repository holds no node source code or operational keys. Scripts that need
node code, binaries or Python modules locate a separate **tos** checkout through
`TOS_ROOT` or explicit path arguments. Keys and generated ceremony/runtime output
belong outside the repository.

**Agent entry point:** [AGENTS.md](AGENTS.md). **Validator operators:**
[Join and monitor a public testnet validator](ops/OPERATOR.md#start-here).

**Start here:** [network bring-up](ops/CEREMONY.md) ·
[onboarding](ops/CEREMONY.md#81-onboarding-a-genesis-validator-for-elections) ·
[fee top-ups](ops/CEREMONY.md#topping-up-an-operator-wallet) ·
[reset](ops/CEREMONY.md#9-resetting-the-testnet) ·
[alerts](ops/README.md#alerts).

## Test environment

CI ([`.github/workflows/tests.yml`](.github/workflows/tests.yml)) runs both
suites on every pull request and every push to main. It builds tos at the
commit in [`.github/tos-revision`](.github/tos-revision), the node revision
[MAINNET-OPERATOR.md](ops/MAINNET-OPERATOR.md) tells operators to build, with only the targets the tests use. To move tos-ops to a
newer tos, change that file in its own pull request; its run shows whether the
scripts still agree with that tos.

Use a built tos checkout and its Python environment, then install this
repository's exact, hash-locked test dependencies (including real ML-DSA-44
verification):

```bash
uv pip install --python "$TOS_ROOT/.venv/bin/python" --require-hashes -r requirements-test.txt
TOS_ROOT="$TOS_ROOT" "$TOS_ROOT/.venv/bin/python" -m pytest -q ops/tests local/tests
```

Regenerate the lock deliberately after changing `requirements-test.in`:

```bash
uv pip compile --python-version 3.14 --generate-hashes --output-file requirements-test.txt requirements-test.in
```

Pytest generates fresh TL bindings from the selected `TOS_ROOT` schemas into a
temporary directory under this worktree's `.pytest_cache`. Tests and their child
processes use those bindings; no generated file in the separate checkout is
modified. This prevents an old generated API from disguising the current node
schema. Operational driver setup still needs its own current bindings.

The two CON-01 certificate suites never skip cryptography. Unless both explicit
verifier path/hash variables are supplied, their session fixture compiles the
small verification-only C helper using `CC` (default `cc`) and the trusted
OpenSSL >= 3.5 under `$TOS_ROOT/build/third-party/openssl`, or `OPENSSL_PREFIX`.
The generated helper is hashed and executed through the same sealed snapshot as
an explicitly pinned helper. This requires Linux memfd/sealing support; the
libc binding is used when standalone Python omits `os.memfd_create`.

## Layout

### `local/` — disposable development network

One-host PQ validators, observers, DHT and lite client, with optional election
rotation and test traffic. Development keys, funding and privacy parameters must
never be used on a public network.

| Entry | Purpose |
| --- | --- |
| [README.md](local/README.md) | Setup, retention, service layout and health-stack rebinding. |
| [OPERATIONS.md](local/OPERATIONS.md) | Election, transfer and development shielded-pool traffic procedures. |
| [setup-local.sh](local/scripts/setup-local.sh) | Install/reset the local chain; `--clean` deletes the previous `/data` contents. |
| [local-ctl.sh](local/scripts/local-ctl.sh) | Start, stop, inspect and check the local services. |
| [local-pq-elections.py](local/scripts/local-pq-elections.py) | Drive local elections with retained submission and acceptance evidence. |
| [local-pq-transfers.py](local/scripts/local-pq-transfers.py) / [local-pq-privacy.py](local/scripts/local-pq-privacy.py) | Generate and verify ordinary transfers / development-key pool operations. |
| [health-deploy.py](local/scripts/health-deploy.py) | Configure and verify the local health-monitoring stack. |
| [health-observe.py](local/scripts/health-observe.py) | Collect MCP node snapshots using bounded observation grants. |
| [health-pki.py](local/scripts/health-pki.py) | Check, rotate and recover the development monitoring PKI. |
| [systemd/](local/systemd/) | Node and lite-client templates, plus the user PKI-rotation timer. |
| [health/](local/health/) | Local monitoring rule inventory. |
| [host-nic/](local/host-nic/README.md) | Host-specific NIC watchdog and offload units. |

Tests: [local/tests/](local/tests/). From the repository root, with a built tos
checkout and its Python environment/test bindings prepared:

```bash
TOS_ROOT="$TOS_ROOT" "$TOS_ROOT/.venv/bin/python" -m pytest -q local/tests
```

### `ops/` — public testnet operations

Multi-host tooling with a public [network profile](ops/network/profile.json),
[example inventory](ops/network/inventory.example.json) and per-role services.
Real inventories and ceremony directories stay outside the tree.

| Entry | Purpose |
| --- | --- |
| [OPERATOR.md](ops/OPERATOR.md) | Operator tasks, custody, maintenance and incident response. |
| [MAINNET-OPERATOR.md](ops/MAINNET-OPERATOR.md) | Mainnet partner validators: install, synchronize, join, daily checks, upgrades, leaving. Draft until after genesis. |
| [CEREMONY.md](ops/CEREMONY.md) | Authoritative bring-up, onboarding, value-operation and reset procedures. |
| [README.md](ops/README.md) | Roles, monitoring, alert setup and verification guidance. |
| [preflight.py](ops/scripts/preflight.py) / [setup-time.sh](ops/scripts/setup-time.sh) | Check host resources, UDP reachability and time synchronization: over SSH for team hosts, `--local` by an operator on their own host. |
| [quic-probe.py](ops/scripts/quic-probe.py) | From an operator's host, send tokenless QUIC Initials to other validators' UDP 31001 and report replies, loss and round trip, paced under the node's per-address admission limit; `--source-port 31001` before the node starts. Tests whether new QUIC connections can start, which the UDP ingress probes do not; a target that fails is probed again from a new source port per packet, to see whether the loss follows the one flow (`LIMITED`) or new flows are lost too (`FAIL`). |
| [build-node-binaries.sh](ops/scripts/build-node-binaries.sh) / [build-tosctl.sh](ops/scripts/build-tosctl.sh) | Build pinned node/operator binaries on their destination hosts. |
| [fetch-release.py](ops/scripts/fetch-release.py) | Production binary path: fetch a role's binaries from a tos GitHub release, verify them against `SHA256SUMS` and `release-provenance.json`, and write a release directory `install-node.sh` accepts. Its `tosctl` role does the same for tosctl alone, from a release that publishes it. |
| [install-tosctl.sh](ops/scripts/install-tosctl.sh) | Production tosctl path: install tosctl from the directory `fetch-release.py --role tosctl` wrote, re-verified against the pinned commit, without a Rust toolchain on the host. |
| [remove-old-builds.sh](ops/scripts/remove-old-builds.sh) | After an upgrade: remove other revisions' build trees and releases and `/opt/tos-testnet.old`, keeping the running revision and every log. |
| [tok01-signer.py](ops/scripts/tok01-signer.py) | Signer adapter for tos `scripts/tok01-lifecycle.py --sender-command`: wallet v1 senders, keys 0600, returns only after the sender's seqno moved. |
| [install-node.sh](ops/scripts/install-node.sh) | Prepare, install binaries and activate validator, full-node, rpc (wallet index and public RPC beside a full node) or DHT roles. |
| [host-naming.sh](ops/scripts/host-naming.sh) / [host_naming.py](ops/scripts/host_naming.py) | The one place the host scripts take unit names, the install tree and the firewall table from: the test network's, or the mainnet names on a host whose marker `/etc/tos/network.env` says so (`install-node.sh prepare --network mainnet`, [production/README.md](production/README.md#preparing-a-mainnet-host)). |
| [tos-operator.py](ops/scripts/tos-operator.py) / [tos-dht.py](ops/scripts/tos-dht.py) | Produce operator and signed DHT public records; `onboard` runs an operator's host-side election onboarding on their own host ([validator_host.py](ops/scripts/validator_host.py) holds the steps). |
| [tos-coordinator.py](ops/scripts/tos-coordinator.py) | Validate records and generate the manifest, genesis and global config. |
| [tos-governance.py](ops/scripts/tos-governance.py) | Change a ConfigParam by a validator vote: `propose`, `sign` (node consoles), `vote`, `status`, `adopted`; each send a journaled operation. |
| [tos-elections.py](ops/scripts/tos-elections.py) / [tos_ops.py](ops/scripts/tos_ops.py) | `pool` (staking pool before genesis), `fund`, `onboard` (`--no-host` for an operator-run host: chain checks only, no SSH), `withdraw`, and manual `reconcile`, `record`, `resubmit`, `baseline`, `retry`; durable journals and two-validator settlement. |
| [check-nodes.py](ops/scripts/check-nodes.py) | Compare independent nodes' network identity, fresh full block IDs and selected configuration. |
| [check-handover.py](ops/scripts/check-handover.py) | `collect` (read-only, paced, journaled) and offline `verify` of a validator-set handover: every block's certificate against its header-selected set; extended terms reported. Uses `dilithium-py` to verify ML-DSA-44, ML-DSA-65 and ML-DSA-87. |
| [consensus-participation.py](ops/scripts/consensus-participation.py) | Blocks created per validator, from chain data. `collect` reads block headers and masterchain block creators from a node's JSON-RPC into a resumable store file (read-only); `produced` counts each validator's masterchain blocks against the median validator, counting only blocks whose header carries the given set's `validator_list_hash_short`, and with `collect --slots` gives the share of each validator's leader slots the final chain passed over. The JSON-RPC serves no creator for basechain blocks, so there is no per-validator basechain figure. `leader-skip` and `certificates` read one validator's log and are **indicative only**; `members` lists a set. |
| [watch-nodes.py](ops/scripts/watch-nodes.py) / [check-host-disk.py](ops/scripts/check-host-disk.py) | Retain host/node samples and report anomalies. |
| [alert-relay.py](ops/scripts/alert-relay.py) | Telegram alerts, acknowledgements, silence windows and coordinator/peer heartbeats. |
| [enable-elections.sh](ops/scripts/enable-elections.sh) / [disable-elections.sh](ops/scripts/disable-elections.sh) | On a validator host: set the election policy and start the election task; at the end of a round, stop new stakes, restart the task so it applies that and check its log, without stopping either service. |
| [upgrade-node.sh](ops/scripts/upgrade-node.sh) | On a validator host: build an announced tos commit while the node runs, then stop, install, start and check it in the scheduled slot. |
| [upgrade-service-node.sh](ops/scripts/upgrade-service-node.sh) | On a full node or DHT host: stop, install, start and check a built release, and put the previous one back when a service does not stay up. |
| [retire-host.sh](ops/scripts/retire-host.sh) | Archive evidence, then retire a host bound to the explicitly confirmed old zero state. |
| [systemd/testnet/](ops/systemd/testnet/) / [firewall/testnet/](ops/firewall/testnet/) | Node, elections and alert units, the rpc role's `tos-testnet-wallet-index` and `tos-testnet-rpc` units; inbound firewall example. |
| [rehearse-loopback.sh](ops/scripts/rehearse-loopback.sh) | Rehearse genesis and node activation on an isolated loopback network. |

Tests: [ops/tests/](ops/tests/); operation mutation controls are in
[mutants.py](ops/tests/mutants.py). From the repository root:

```bash
TOS_ROOT="$TOS_ROOT" "$TOS_ROOT/.venv/bin/python" -m pytest -q ops/tests
```

Optional tool tests skip, and say why, unless their tool is present. Supply
`shellcheck` on the interpreter's path (`shellcheck-py` provides the binary),
`TOS_BIN` pointing at a tos build's `build/utils` (for `generate-random-id`), and
`PROOF_VERIFY_LIBRARY` set to the built `libtosproofverify.so` (target `tos-proof-embedded`; see
[production/scripts](production/scripts/README.md)).

The two CON-01 certificate suites verify real ML-DSA signatures and refuse to
skip. The normal test session builds their verifier as described above. To use an
already built, independently pinned helper instead, set both
`CON01_SIGNATURE_VERIFIER` and `CON01_SIGNATURE_VERIFIER_SHA256`; an incomplete or
wrong pin is refused. See [the audit build instructions](ops/acceptance/con01_history/README.md#build-and-reproduce)
for standalone use outside pytest.

### `production/` — designs and templates

[Production-Node.md](production/Production-Node.md) covers roles, custody,
retention, joining, validator lifecycle and monitoring; its
[gap register](production/Production-Node.md#12-gaps-before-this-procedure-can-be-followed)
records the procedure's limits. This directory is **not an accepted production
deployment**.
Only production operator tooling, shaped like upstream TON's, belongs there; test
harnesses, experiments and acceptance evidence live in `ops/` (BR1 and CON-01
under [ops/acceptance](ops/acceptance/)).

- [README.md](production/README.md): scope and prerequisites for using the templates.
- [Hardware-and-Hosting.md](production/Hardware-and-Hosting.md): proposed capacity and hosting-diversity requirements.
- [Mainnet global config](ops/network/global-config-mainnet.json), the file a node needs to join TOS mainnet (genesis 2027-01-01 00:00:00 UTC). SHA-256: `44678f0a928ce0210f6405f0b80e897cb3b68cf9b638f9c8d380d0f338ebc7c5`.
- [Mainnet units](ops/systemd/) and [firewall example](ops/firewall/tos.nft) are copied directly by the [installers](production/README.md#preparing-a-mainnet-host).

The read-only [network checker](production/scripts/README.md) verifies explicit
network identity, held-anchor PQ finality and Elector results over HTTP. Follow
its [pinned verifier build](production/scripts/README.md#build-the-verifier) and
review the [evidence and availability limits](ops/acceptance/evidence/README.md).
Its fixture and mutation tests are in `ops/tests`; there is no production
deployment acceptance suite here.

Root files: [AGENTS.md](AGENTS.md) (`CLAUDE.md` links to it) and
[.gitignore](.gitignore) contain working guidance and output/secret exclusions.

## Workflows

### Bring up a network

1. Follow [CEREMONY.md steps 0–4](ops/CEREMONY.md#0-before-anything-coordinator): pin the tos revision, preflight hosts, prepare validators/DHT, derive each validator's staking pool from its operator wallet and exchange public records.
2. Follow [steps 5–7](ops/CEREMONY.md#5-coordinator-manifest-genesis-global-config): generate and publish genesis/config, activate, then compare nodes.
3. For a disposable local chain instead, use [local initialization](local/README.md#initialize).

### Onboard, top up or withdraw

1. Follow [onboarding §8.1](ops/CEREMONY.md#81-onboarding-a-genesis-validator-for-elections), including both-validator checks and readiness before enabling elections.
2. For later fee money, follow [fee top-ups](ops/CEREMONY.md#topping-up-an-operator-wallet): a journaled `top-up` from the pool owner to the recorded operator wallet (before the bootstrap [sweep](ops/CEREMONY.md#sweeping-the-bootstrap-wallet) a `fund` out of its 50 TOS margin may still serve); the stake principal stays in the pool. The bootstrap wallet is swept to the ConfigParam 5 blackhole once two elected sets hold the four stakes, and is never a funding source after that.
3. Use the same [§8.1 operation procedures](ops/CEREMONY.md#81-onboarding-a-genesis-validator-for-elections) for withdrawal or interrupted operations. Inspect `reconcile`; verify evidence with `record`, resubmit only the original message, or explicitly `retry` a terminal failure. A baseline is a deliberate history acknowledgement, not an automatic recovery.

### Retire and reset

1. Follow [§9](ops/CEREMONY.md#9-resetting-the-testnet): confirm the ended epoch's zero state and archive evidence before retirement.
2. Preserve the previous ceremony records, then start a new ceremony with fresh identities and the documented previous-epoch checks. Local resets use the separate [local reset checklist](local/README.md#startup-checklist-after-a-reset).

### Check and observe

1. Use [live-chain checks](ops/CEREMONY.md#7-coordinator-the-chain-is-live) with `check-nodes.py` against at least two independent endpoints; agreement is observation, not a consensus proof.
2. Follow [network watching](ops/README.md#watching-the-network) for ongoing host samples, and [local health rebinding](local/README.md#rebinding-the-local-health-stack) after a development-chain reset.

### Relay alerts

1. Follow [alert setup](ops/README.md#alerts) for the coordinator and peer units, private credentials and heartbeat monitoring.
2. Use its silence/unsilence and acknowledgement procedures; the peer watches the coordinator's heartbeat, not the chain itself.

## Working rules

- Write English. Never commit keys, seeds, tokens, certificates, inventories with secrets, personal data or personal home paths.
- Accept paths through arguments or `TOS_ROOT`; do not embed an operator's machine layout.
- Keep generated genesis, journals, receipts, logs, databases, backups and build output outside the tree. Review staged changes even when `.gitignore` covers a filename.
- Small changes land directly on `main`; larger changes use a PR and review. Record the tos revision used for verification. Test the relevant environment before pushing.
- Keep disposable keys, faucet funding and development drivers in `local/`; do not copy them into public-network deployments.
