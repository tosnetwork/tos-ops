# Testnet validator operator guide

[Epoch 10 public testnet validator invitation, genesis 2026-12-21](../testnet/ANNOUNCEMENT-20261221.md) · earlier round: [2026-12-05 invitation](../testnet/ANNOUNCEMENT-20261205.md)

Use this guide to run your own validator in a coordinated public testnet
ceremony. You need a dedicated host you administer, running Ubuntu 24.04 LTS or 26.04 LTS (the host build is verified on both; a later LTS release after confirming it with the coordinator), and a registered
seat: at genesis (Epoch 10: December 21, 2026, 00:00 UTC) the genesis validator set is the team's one
validator, and an external validator on the published seat list registers its public record and pool
before genesis (Epoch 10 applications closed on December 19, 00:00 UTC), is written to the
ceremony's `genesis-records.json` but not to the zero state, and stands from the
first election (open from T + 12 h to T + 22 h; the elected set takes office at
T + 24 h). Each elected set then serves 24 h, and each election is open for 10 h
ending 2 h before its term (all times UTC). Your
pool stakes one unit (`elections.stake_tos`, 10,002 TOS), funded by the
coordinator. The team's one pool stakes the same unit, so every elected
validator carries the same weight. A block is final with at least two thirds
of the weight: with N = 1 + E, ceil(2N/3) validators must be online; for example, at N = 20,
14 are needed and 7 offline halt the chain. In the 2026-12-03 rehearsal on a local PQ network, the chain stopped as soon as more than one third of validator weight went offline and resumed by itself 234 seconds after those validators returned: an 18-minute halt within one term, with no manual step. A halt spanning an election window or the end of a term remains exception X5: the coordinator decides within 12 hours whether to restart from a new genesis. See
[Liveness](CEREMONY.md#liveness-what-keeps-blocks-final). The coordinator handles genesis, staking
funds and its side of election onboarding. You administer the host alone, run
every step on it yourself, and hold its consensus key and operator wallet. The
coordinator never logs in to your host.

## Start here

**New to this testnet?** You need no knowledge of earlier rounds. Each round
(an *epoch*) is a new chain from a new genesis, and every participant, new or
returning, generates new keys for it. The words this guide uses without
explaining them each time (seat, pool, unit, term, handover and others) are
listed under [Terms](#terms). Three things to know before you read on:

- **Not admitted yet?** This guide starts once you hold a seat. Use the application
  instructions published for your round. For Epoch 10, the
  [invitation](../testnet/ANNOUNCEMENT-20261221.md) gave the conditions and dates. The
  dates in this guide are those of Epoch 10 (genesis December 21, 2026, end
  December 28, 2026), unless a sentence names an earlier round. A later round
  publishes its own invitation and seat list.
- **The coordinator** is the team member who runs genesis, funds the pools and
  checks reports. You reach the coordinator by Discord direct message, using
  the handle you gave in your application; the coordinator contacts you the
  same way. For Epoch 10 the registration bundle is submitted by pull request
  to [testnet-reports](https://github.com/tosnetwork/testnet-reports#epoch-10-registration-bundles); it is public from then on. Anything else about your host goes only
  by direct message, never in a public channel. The coordinator also
  announces what concerns every operator (windows, upgrades, the end of the
  round) on Discord.
- **Took part in an earlier round?** Nothing from it may be reused: not the
  consensus key or seed, not the operator wallet or vault, not the node
  database. A reset shares the earlier round's replay domain, and the
  coordinator's checks before genesis refuse any validator id, consensus key
  id, ADNL id or wallet an earlier round recorded. Before you prepare the host again, clear it
  with the coordinator's approval as
  [CEREMONY §9](CEREMONY.md#9-resetting-the-testnet) and
  [After the last term: retire the host](#after-the-last-term-retire-the-host)
  describe. Do not delete the old state by hand. If this is your first round,
  skip this step.

During a round you send one short [report per term](#per-term-report), and at
its end you [stop staking and wait for your last stake](#stop-staking-and-leave-at-the-end-of-a-round)
before the host is retired.

For Epoch 10 the seats are published in
[`../testnet/network/seats-20261221.json`](../testnet/network/seats-20261221.json) with the setup
instructions, after applications close: find your entry by your operator label.
It gives your node name and pool owner address; the setup instructions give the
`tos` and `tos-ops` commits to build and the deadlines. There is no individual
seat notification and no confirmation to send: the published file is how you
learn your seat. There are no standby seats (S = 0) and no waiting list; E, the
number of external validators, is fixed from the bundles accepted on December
20. (The December 5 round published
[`../testnet/network/seats-20261205.json`](../testnet/network/seats-20261205.json), and its final
intake accepted E = 19.)

A missed election does not vacate your seat. The coordinator does not
run `vacate` in this round: your pool keeps its principal and you stake again in
the next election. Missed samples count under the round's normal availability rule,
subject to the existing exceptions, rather than an automatic pro-rata reward
reduction. A "seat without stake" alert prompts the coordinator to contact you.
Voluntary withdrawal under reward terms section 8 is unchanged.

One person or organization may hold only one seat under
[Validator Reward Terms, "Eligibility"](../testnet/VALIDATOR-REWARD-TERMS.md#3-eligibility); seats found to share an operator
are judged under those terms, and bundle intake (`tos-coordinator.py intake`)
already refuses a shared operator wallet, pool, ADNL id, consensus key or public IPv4.

1. **Collect the packet.** *The packet* is the set of values the coordinator
   fixes for a round; "your packet" in this guide means these values, wherever
   they reached you. It holds the epoch and launch time in UTC,
   the full `tos` and `tos-ops` commits, the approved hardware and build path,
   your node name and operator label, the staking and fee funding arrangement,
   and a coordinator contact. Before activation it also holds the public genesis files
   and global config, its SHA-256 over a separate authenticated channel, and
   the expected zero-state root and file hashes. Each value has one source.
   For Epoch 10 the setup instructions reach you by direct message after
   applications close:

   | Value | Where it is |
   | --- | --- |
   | Node name, operator label, pool owner address | Your entry in the [seat list](../testnet/network/seats-20261221.json) |
   | The `tos` commit, the `tos-ops` preparation commit, the bundle deadlines | The setup instructions (the seat list's `revisions` and `deadlines` fields repeat them when it carries them) |
   | Epoch number, launch time, the election and term times | [Packet §3.1 and §3.2](../testnet/COORDINATION-PACKET-20261221.md#31-network-and-pinned-commits) |
   | Hardware and build path | The [invitation](../testnet/ANNOUNCEMENT-20261221.md#register-and-prepare-your-vps) and [§2](#2-host-requirements-clock-and-preflight) |
   | Staking and fee funding | The coordinator funds both ([§6](#6-onboard-for-elections)); you buy and send nothing |
   | Genesis files and global config, the global config's SHA-256, the zero-state root and file hashes, the final `tos-ops` revision and its `profile.json` SHA-256 | On December 20 (12:00–18:00 UTC) from the coordinator, as [§5](#5-activate-and-verify-custody-and-synchronization) describes |
   | Your pool address and the command for election onboarding | From the coordinator by direct message after genesis ([§6](#6-onboard-for-elections)) |

   If a value you need is in none of these places, ask the coordinator by
   direct message; do not take it from an older message or another operator.
2. **Confirm your route.** For a new genesis, reserve a seat with the
   coordinator and follow sections 1–7 in order. For an epoch already running,
   ask whether your pool is in its genesis records (`genesis-records.json`; an
   external validator is there but not in `genesis-set.json`). The supplied
   `tos-elections.py onboard` requires that entry. If you are a new
   participant in a running epoch, you can [run an observer](#a-new-full-node-from-a-published-snapshot)
   with the coordinator's full-node instructions while waiting for a genesis
   seat or a reviewed procedure for live admission.
3. **Check each milestone.** A prepared node has a public identity. An
   activated node runs and synchronizes. An accepted stake is recorded by the
   Elector. A validator has duties once its pool appears in the active set
   during that set's term. Use the checks below to tell which step you reached.

Run commands on your validator host unless the guide assigns them to the
coordinator. Replace angle-bracket placeholders with values from your packet.
Commands give a masterchain address as `--option=-1:<hex>`, with the `=`: a
value starting with `-` is otherwise read as another option. The scripts also
accept `--option -1:<hex>`, but tools outside them may not.
Keep inventories, keys and generated records outside the source checkout.
If a command refuses or a transaction times out, retain the error and
coordinate read-only diagnosis before retrying. See [custody and operation
rules](../AGENTS.md#hard-safety-rules).

### Terms

- **Epoch**: one round of the testnet, a new chain from a new genesis, with a
  number (the December 5, 2026 round was epoch 9; the December 21, 2026 round is epoch 10). In §5 and in CEREMONY.md
  "the epoch" also means that chain's genesis time: until the clocks reach it,
  nodes wait at height 0.
- **Ceremony**: the coordinated procedure of [CEREMONY.md](CEREMONY.md) that
  produces a round's genesis files and brings its validators up.
- **Zero state**: the initial state of a chain, made at genesis and identified
  by a root hash and a file hash. A node on another zero state is on another
  network.
- **Global config**: the public file `global-config.json` the coordinator
  publishes for an epoch, installed as `/etc/tos/global-config.json`. It names
  the zero state.
- **Coordinator**: the team member who runs genesis, funds the pools and
  checks reports. "Authorized offline signer" is the coordinator's offline
  signing with the pool owner keys, which never reach a validator host.
- **Seat**: one external validator's place in a round: an entry in the seat
  list with a seat number, a node name, an operator label and a pool owner
  address.
- **Node name**, **operator label**: the name the seat list gives your
  validator, for example `ext-05` (`<NODE_NAME>`), and the short label you
  chose in your application (`<OPERATOR_LABEL>`).
- **Operator wallet**: the wallet on your host that orders stakes and
  recoveries and pays their fees. Its key stays in the operator tool's vault on
  the host. It cannot withdraw the stake.
- **Pool**, **staking account**, **validator id**: the single-nominator pool
  contract that holds your validator's stake. Its address, `-1:<64 hex digits>`,
  is `<POOL_ADDRESS>`; the 64 hex digits alone are `<VALIDATOR_ID>`, the name
  the chain knows your validator by.
- **Pool owner**: the offline wallet that owns your pool. The coordinator
  holds its key; only it can withdraw the pool's principal.
- **Owner decision**: a citation such as "owner decision 69" names a ruling of
  the project owner, who directs the project. It says where a rule comes from
  and is nothing you act on. It is not the pool owner.
- **Approval**: where a step says "with approval" and names nobody, it means
  the explicit go of the person who administers the host, which is you; it is
  written for anyone running commands on your behalf
  ([safety rules](../AGENTS.md#hard-safety-rules)). Where the coordinator must
  agree first, the step names the coordinator.
- **Unit**: one stake, `elections.stake_tos` in
  [`network/profile.json`](network/profile.json): 10,002 TOS.
- **Elector**: the election contract of the chain. It takes stakes while an
  election is open, chooses the next validator set, and holds each stake until
  its term has ended and the hold period has passed.
- **Election**, **term**, **handover**: an election is the window in which
  pools stake for the next term (it opens 12 h and closes 2 h before that
  term); a term is the 24 h an elected set serves; the handover is the moment
  a new set takes office. The invitation's "cycle" is one election with its
  term.
- **ConfigParam 34, 36, 15**: chain configuration entries: 34 is the validator
  set in office, 36 the next set once an election result is installed, 15 the
  election schedule. "Active set" is the set in ConfigParam 34.
- **Key block**: here, the block that installs an election result or starts a
  term.
- **Consensus key**, **seed**: the key your node signs with, generated on the
  host by `install-node.sh prepare`; its secret is the seed file
  `/var/lib/tos/validator/keys/pq-consensus.seed`.
- **Custody line**: the node's log line containing `post-quantum consensus
  custody`, which names the validator id and consensus key the node holds.
- **AUTH policy**: ConfigParam 48, which carries the epoch's network tag. The
  tag changes every epoch, so one epoch's wallets and signed messages do not
  carry over to the next.
- **Bootstrap wallet**: the coordinator's one-time wallet, created at genesis,
  that funds the operator wallets and pool owners for the first elections.
- **Standby**, **vacate**: a standby is a reserve seat without stake that
  takes a vacated seat; to vacate a seat is for the coordinator to withdraw its
  principal. Neither is used in December (S = 0, and `vacate` is not run).
- **Observer**: a full node that follows the chain and does not validate.
- **Operations bundle**, **your bundle**, **application package**: the
  operations bundle is the copy of the tos-ops `ops/` directory installed
  at `/opt/tos-testnet`; your bundle is the file `bundle-<NODE_NAME>.tar` you
  send before genesis (§4); the application package is the file
  `tos-operator.py apply` makes ([How to apply](../testnet/APPLY.md)).
- **Packet**: the set of values the coordinator fixes for a round (step 1
  above).
- **Load window**, **load guard**: a load test the coordinator runs in an
  announced window, and its stop rule, which among other things stops the load
  when a validator's data path has less than 20 GiB free.
- **A1–A5, R1–R8, X1–X6**: item numbers in the
  [reward acceptance rules](../testnet/REWARD-ACCEPTANCE-20261221.md): requirements,
  requested tests and exceptions.
- **The gate**: a check in the coordinator's tools that refuses to move value
  from a wallet while its transaction history holds a transfer it cannot
  explain. It runs on the coordinator's side only.

### Node types

tos-ops supports three node types; the general standby mechanism combines all
three on one host, but no standby is allocated this campaign. Ports, retention and floors follow `network/profile.json` (`ports`,
`retention`, `host_requirements.roles`).
**A validator seat uses only the first row, Validator.** The other rows are
for a full node or a standby host and can be skipped.

| Node type | What it is | Commands | Public ports | Retention | Free disk |
|---|---|---|---|---|---|
| Validator | the validator engine bound to a staking pool; no lite server | `preflight.py --role validator`; `install-node.sh prepare --role validator`, `activate --role validator --validator-id <POOL_ID>`; `tos-operator.py onboard` | UDP 30001, 31001 | `retention.validator`: states and archive about 1 day | 160 GiB |
| Lite server | a full node serving a lite server on TCP 30003 on every address (`tos-operator.py configure` adds it at activation and writes `console-client/liteserver.pub`, the key clients connect with) | `preflight.py --role fullnode`; `install-node.sh prepare --role fullnode`, `activate --role fullnode` | UDP 30001, 31001; TCP 30003 (uncomment its line in `firewall/testnet/tos-testnet.nft` and open it at the provider) | `retention.fullnode`: archive 30 days | 160 GiB |
| Archive node | a lite server node that holds the archive of the whole test: the full node's 30-day `archive_ttl` is longer than the test; activate it with `--genesis` at the epoch start so it holds the archive from block 1 | as the lite server, with `activate --role fullnode --genesis <DIR>`, and the preflight with `--role fullnode --role archive` | as the lite server | `retention.fullnode`: archive 30 days | 320 GiB (`host_requirements.roles.archive`, the whole test estimate at N = 20) |
| Standby seat | validator + lite server + archive on one host ([Standby seats](#standby-seats)) | `preflight.py --role validator --role archive`; `install-node.sh activate --role validator --standby` (the lite server through `configure --liteserver`, the archive through the drop-in `60-standby.conf` with `retention.standby`); `tos-operator.py bundle --standby`, `onboard --standby` | UDP 30001, 31001; TCP 30003 | `retention.standby`: archive 30 days | 320 GiB |

The console (TCP 30002) is never public on any node type. The public RPC role
([section 10](#10-run-the-public-rpc-role)) is a lite server node with the
wallet index and `tos-rpc` beside it. A lite server node with only the 160 GiB
full node floor serves the archive while its disk lasts; one that must hold
the whole test needs the archive floor.

## 1. Agree the network and responsibilities

**Prerequisites:** the coordinator supplies the full 40-character tos commit,
approved profile, epoch/zero-state identity, operator label, authenticated public
artifacts and contact/alert channel. Record these outside the repository.
Use the revisions from the packet on every host.

- **Operator:** administers the host alone. You build and configure the node
  yourself, by hand or with the tos-ops scripts in this guide: preflight (§2),
  build and prepare (§3), the operator wallet and public record (§4),
  activation (§5) and the host-side onboarding steps (§6). You retain the
  consensus seed and the operator wallet's vault, supply the authenticated
  public records, and keep the node live.
- **Coordinator / authorized offline signer:** derives each validator's staking
  pool, generates/publishes genesis, retains the bootstrap and offline pool-owner
  wallets, and sends and journals every onboarding payment (fee money for your
  operator wallet, the pool deployment, the stake principal). The coordinator
  checks your host-side results only from chain state read through its own
  nodes. The pool owner keys stay in the coordinator's signing domain, never on
  the validator host.
- **The coordinator never touches your machine.** No SSH access, no remote
  commands, no SSH tunnel to it, no account on it. Do not create one for the
  coordinator, and treat any request for one as outside this procedure. Hosts the
  team itself operates (for example the DHT hosts) are the only ones the
  coordinator logs in to.
- Only public records cross to the coordinator: the preflight report, the
  release checksums (§3), the operator wallet address, the genesis record and
  the onboarding summary. A
  request for a seed, vault key or mnemonic is not part of onboarding.

Once the operations bundle is installed ([§2, step 1](#2-host-requirements-clock-and-preflight)),
verify commands against it, not an older guide:

```bash
python3 /opt/tos-testnet/scripts/tos-operator.py --help
python3 /opt/tos-testnet/scripts/check-nodes.py --help
```

`tos-elections.py` is the coordinator's script and needs the coordinator's
Python environment; you never run it. The shell installers have no `--help` handler; their usage is in their opening
comments. `onboard`, `activate` and retirement have no dry run. Obtain explicit
human approval after read-only checks; `fund` and `withdraw` support
`--dry-run` and need its review before the live command. `fund --dry-run` signs and saves a private BOC;
it is not a no-signing check and requires signing permission. `fund` and
`withdraw` are the coordinator's commands; you never run them. The "human
approval" is the go of whoever administers the host: on your host, yours
([Terms](#terms), "Approval"); retirement also needs the coordinator's
([§9](#after-the-last-term-retire-the-host)).

## 2. Host requirements, clock and preflight

**Operator prerequisites:** dedicated host, static public IPv4 or verified UDP
forwarding/hairpin NAT, provider console access, root administration and enough
NVMe endurance. For Epoch 10 the
[invitation's](../testnet/ANNOUNCEMENT-20261221.md#register-and-prepare-your-vps) recruitment
requirement governs: **6 vCPUs, 12 GB RAM (at least 11 GiB OS-visible), 160 GiB
free on an SSD/NVMe, a public IPv4 address and Ubuntu 24.04 or 26.04 LTS**. The
validator preflight checks the same CPU count: **6 CPUs, 11 GiB MemTotal, 160
GiB free** on Ubuntu 24.04 or 26.04 LTS. **The disk must be NVMe** for any
host prepared from 2026-12-10 on, so for every Epoch 10 host; the December 5
invitation accepted any SSD (the reason
is in [README.md](README.md#why-nvme)). Use a recommended **250 GB NVMe**
(200 GB at least): a 20-validator set is estimated to hold up to
about 128 GB on disk at once, about 116 GB of it consensus, state and archive data (consensus and states
about 30 h, the archive about 54 h; CEREMONY.md section 8 has the
arithmetic), and the load guard and the stall rules stop at 20 GiB free. The
160 GiB free is measured **after the build**, with the build directory kept
under `/var/lib/tos-build` and the system installed: run the preflight (step 3)
again once §3's build has finished and send that report. After the coordinator
has compared your checksums you may remove `/var/lib/tos-build` to free space. These are installation floors, not a
production capacity guarantee. See [profile](network/profile.json) and
[hardware proposal](../production/Hardware-and-Hosting.md).

1. On a fresh host, install the pinned operations bundle. If
   `/opt/tos-testnet` already exists, do not copy over it here: an
   installation from an earlier round is cleared first (Start here, "Took part
   in an earlier round?"), and one from this round changes only as
   [Update the operations bundle](#update-the-operations-bundle) describes.

   ```bash
   sudo apt-get update
   sudo apt-get install -y git ca-certificates
   git clone https://github.com/tosnetwork/tos-ops.git "$HOME/tos-ops"
   OPS_COMMIT='<APPROVED_TOS_OPS_COMMIT>'
   git -C "$HOME/tos-ops" checkout --detach "$OPS_COMMIT"
   git -C "$HOME/tos-ops" rev-parse HEAD
   sudo install -d -m 0755 /opt/tos-testnet
   sudo cp -a "$HOME/tos-ops/ops/." /opt/tos-testnet/
   sudo chown -R root:root /opt/tos-testnet
   ```

   Compare the printed commit with your packet before using the bundle. Run the commands in order and stop on any error.
2. With approval, set time on the host:

   ```bash
   sudo /opt/tos-testnet/scripts/setup-time.sh
   ntpq -pn 127.0.0.1
   ```

   Expected: ntpsec follows a selected reachable server (`*` in `ntpq`), using
   IPv4. Name `127.0.0.1` when you call `ntpq`: ntpd runs with `-4` and does not
   listen on `::1`, which `localhost` resolves to first on some hosts, and there a
   bare `ntpq` reports "Socket error" even though ntpd is running. `NTPSynchronized=yes` alone is insufficient. On failure fix clock/network
   reachability; do not prepare a node with an unproven clock. `setup-time.sh`
   adds `ntp.nict.jp` beside the Ubuntu pool; on another continent pass a
   nearby server instead, for example `setup-time.sh time.cloudflare.com`; later
   runs without a name keep that choice. A warning names an added server that does
   not answer.

   **Keep the clock disciplined by NTP at all times, not only now.** Consensus
   reads the local clock: a validator validates a candidate no earlier than 300 ms after its
   parent's generation time by its own clock, so a clock behind NTP delays its
   votes by the offset; as leader, a clock ahead of NTP gives its candidates
   future timestamps that the other validators hold until their own clocks
   reach them, slowing the chain (beyond 30 s they refuse them). Keep ntpsec, which
   `setup-time.sh` installs and configures (`install-node.sh prepare` runs it),
   running with a selected source, within **100 ms** of NTP time. ntpsec is the
   supported path: `setup-time.sh` disables chrony and systemd-timesyncd, and
   the checks accept only ntpd. The first `install-node.sh activate --role
   validator` and every `enable-elections.sh` refuse to start on a clock that
   fails this check; a service restart or a reboot is deliberately not gated (it
   must not wait on NTP), so the daily check and the alarm below cover the
   clock from then on.

   **All testnet times are UTC**, whatever your local time zone: launch,
   election windows, handovers and the times in your reports. Your host may keep
   any time zone setting; the kernel clock and NTP are UTC either way. Convert
   published times yourself (`date -u` prints UTC now).

   **Daily check**, and after every reboot:

   ```bash
   python3 /opt/tos-testnet/scripts/check-clock.py
   ```

   Expected, exit status 0:

   ```text
   clock ok: ntpd with 1 selected source, offset -0.412 ms (local minus NTP, limit 100 ms), NTPSynchronized=yes
   ```

   The offset is ntpd's system offset (`ntpq -c "rv 0 offset" 127.0.0.1`, not one
   peer's last sample), written as local clock minus NTP time: positive means
   your clock is ahead. Any `clock NOT OK: ...` line (exit status 1) names what
   is wrong: no `NTPSynchronized=yes`, ntpd not answering, no selected source,
   or an offset beyond 100 ms. Rerun `setup-time.sh` (with a nearby server), check
   outbound UDP 123, and tell the coordinator if it does not recover.

   **Alarm.** Run the same check every 10 minutes from cron so a lapse reaches
   you, not only the daily look; for example `/etc/cron.d/tos-clock`, with a
   15-minute grace after a boot while ntpd selects a source:

   ```text
   */10 * * * * root python3 /opt/tos-testnet/scripts/check-clock.py --quiet --boot-grace 900 || logger -p user.err -t tos-clock "clock not NTP-disciplined"
   ```

   and watch for `tos-clock` in `journalctl -p err`, or forward it to your own
   alerting. The coordinator's monitor raises the same condition for the team's
   hosts.
3. **Run the preflight on this host yourself.** It reads the same facts and
   applies the same floors as the coordinator's preflight of team hosts
   ([§0.5](CEREMONY.md#05-preflight-every-host)), locally, and changes nothing
   (its disk-speed check writes one small temporary file in the data directory and
   removes it):

   ```bash
   sudo python3 /opt/tos-testnet/scripts/preflight.py --local --name <NODE_NAME> \
     --role validator --public-ip <PUBLIC_IPV4> --out /tmp/preflight-<NODE_NAME>.json
   ```

   It checks for Ubuntu 24.04 or 26.04 LTS (it also admits a later LTS release, which needs the
   coordinator's confirmation first), the architecture and x86-64-v2 instructions,
   hardware SHA-256 acceleration (`sha256`: the CPU flags `sha_ni`, `ssse3`, `sse4_1`, `sse4_2` on
   x86-64, `aes`, `pmull`, `sha1`, `sha2` on arm64; a FAIL that cannot be waived, because a hypervisor
   that hides them makes the node fall back silently to the portable path; and, once §3's build is
   done, `sha256-backend`: the built `test-pq-slhdsa-vectors` must select the hardware backend
   with `TOS_REQUIRE_SHA_NI=1` or `TOS_REQUIRE_ARMV8_SHA2=1`, and before the build it reads
   "not yet verifiable, re-run after build"), CPUs,
   memory and free disk against the validator floors, how fast the disk completes a
   small synchronous write (`disk-speed`: 200 writes of 4 KiB, each synced, at most
   10 seconds; a WARN when the 95th percentile is above 10 ms or could not be
   measured. A local NVMe disk shows about 1 ms. A WARN here does not fail the run, but
   the coordinator reads the value, and a disk that slow is the usual reason a node
   falls behind while its free space looks fine), the largest IPv4 packet the host
   sends (`mtu`: the MTU of the interface the kernel resolves an outbound route to, or a
   smaller one that route names; a FAIL below 1468 bytes that cannot be waived, see below), whether the public address
   is on an interface (a WARN behind NAT), NTP (ntpsec's ntpd with a selected
   server, within 100 ms of NTP time; this check cannot be waived), ufw rules
   for UDP 30001/31001 with console 30002 closed, and whether another program
   holds those ports. Expected: no FAIL. Fix every FAIL and rerun with a new
   `--out` file. Do not send it on its own: the report that counts is the one
   run **after §3's build**, with `/var/lib/tos-build` still in place (only then
   is the free disk measured with the build installed and `sha256-backend`
   verifiable), and it goes into the bundle ([§4, the one-file
   submission](#the-one-file-submission)). If the coordinator
   recorded a floor waiver for this host, pass it exactly as given:
   `--waive memory="<REASON>"`. A waiver in your report is only your claim: the
   coordinator compares the report's `waive` entries with its own recorded
   decision and rejects a report with any other. `passed` in the report means
   no FAIL among the checks that were not waived.

   The `udp` line is a WARN until provider ingress is proven, because a host
   cannot prove it from the inside. If your application answered `forwarding`
   (no public IPv4 on the host's interfaces), you **must prove it yourself after
   the build and include it in your first bundle**. The coordinator does not
   send these probes. Non-forwarding applicants may keep the UDP WARN.
   Install tcpdump (`sudo apt-get install -y tcpdump`), start a listener here,
   and send probes **from a different machine you control with a public IPv4**. Probes sent from this host itself never count: the listener
   captures on the default-route interface and ignores loopback and this
   host's own addresses. Name the sender's public address with
   `--expect-from <SENDER_NAME>@<SENDER_IPV4>` to count only its probes. If the forwarded UDP reaches this host
   through a tunnel (WireGuard, for example) and not on the default-route interface, the
   preflight at the pinned commit cannot see it: ask the coordinator, who names a newer
   commit whose `preflight.py` takes `--listen-interface <DEV>`; you run that one script
   from your checkout ([Update the operations bundle](#update-the-operations-bundle), case 2)
   and leave `/opt/tos-testnet` as it is. Otherwise:

   ```bash
   # On this host (captures for 120 s):
   sudo python3 /opt/tos-testnet/scripts/preflight.py --local --name <NODE_NAME> \
     --role validator --public-ip <PUBLIC_IPV4> --listen-seconds 120 \
     --expect-from <SENDER_NAME>@<SENDER_IPV4> --out /tmp/preflight-udp-<NODE_NAME>.json
   # On the different machine, from a tos-ops checkout at the same commit, within those 120 s:
   python3 ops/scripts/preflight.py --send-probes --name <SENDER_NAME> \
     --to <PUBLIC_IPV4> --role validator
   ```

   This listener run writes the **complete** post-build preflight report, not a
   separate UDP-only report. Pass `/tmp/preflight-udp-<NODE_NAME>.json` directly
   as `bundle --preflight` in §4; do not merge or edit its results. For a standby
   seat, add `--role archive` to **both** commands so the report also checks the
   archive floor. Use the same preparation revision on both machines.

   Expected: `udp:30001` and `udp:31001` PASS. Forwarding intake requires both,
   with exactly one result per port; WARN, FAIL or a missing result is refused.
   A FAIL means the probes were
   dropped before the host: open the provider security group or ACL, not the
   console or RPC ports. Do this test: without it, ingress stays unproven until
   the node validates. Sync after activation (§5) shows that your node reaches
   the network, not that the network reaches it; a provider group that admits
   only replies lets a node sync and still miss its validator duties.

   **The network must carry 1468-byte packets unfragmented.** The node sends UDP
   datagrams of up to 1440 bytes (1468 with the IPv4 and UDP headers) and forbids
   fragmentation. Standard Ethernet has an MTU of 1500 and is fine. A host behind a
   tunnel or a provider's overlay network often has less (1380 and 1420 are common):
   there the kernel refuses each large datagram with "Message too long", the node
   drops it silently, and the result is a validator that syncs and stakes but is in
   no finality certificate. No node or host setting works around it; the host needs
   a standard 1500 MTU. The preflight reads the host's own limit. To check the path
   as well, send one unfragmented packet of that size to any public address:

   ```bash
   ping -M do -s 1440 -c 3 <ANY_PUBLIC_IPV4>
   ```

   It must be answered; `message too long` means the host cannot run a validator.

4. Open provider **and host** ingress UDP 30001/31001 for a validator. RPC 8081 and
   exporter 9100 listen on loopback; the console 30002 listens on every address, so
   the host firewall must not admit it (preflight's `ufw` check refuses an allow rule). DHT uses 30300/udp; lite 30003/tcp
   belongs to a full node, or to a standby seat's validator ([node types](#node-types)), never to a seat's validator.

   **Host firewall.** What must hold on a validator host: inbound UDP 30001
   and 31001 are admitted, inbound TCP 30002 is not, and your own SSH access
   stays open. The bundle ships one inbound policy as an example,
   [`firewall/testnet/tos-testnet.nft`](firewall/testnet/tos-testnet.nft) (nftables). Its
   default is to drop, it admits UDP 30001 and 31001, loopback, ICMP and
   replies to connections the host opened, and it admits SSH (TCP 22) only from
   the placeholder range `192.0.2.0/24`. Copy it, replace that range with the
   addresses you administer the host from, leave the full-node, rpc and DHT
   lines commented, and load your copy:

   ```bash
   sudo cp /opt/tos-testnet/firewall/testnet/tos-testnet.nft /root/tos-testnet.nft
   # edit /root/tos-testnet.nft: the "tcp dport 22 ip saddr ..." line
   sudo nft -f /root/tos-testnet.nft
   ```

   Loaded with the placeholder range unchanged, it refuses every new SSH
   connection; keep the provider console at hand and open a second SSH session
   to test before you close the first. The repository has no step that keeps
   the ruleset across a reboot: arrange that with your system's own means and
   check the firewall again after every reboot. If you use `ufw` or another
   firewall instead, give it the same three properties.

   **What the preflight checks.** Its `ufw` line reads only `ufw status`. With
   ufw active it is PASS when the status lists an ALLOW rule for `30001/udp`
   and for `31001/udp` and none for TCP 30002, and FAIL otherwise. With ufw
   inactive or absent it is a WARN, `no host firewall; apply
   firewall/testnet/tos-testnet.nft`, and it stays a WARN after you load the nftables
   file, because the preflight does not read nftables. A WARN does not stop
   the bundle. Its `ports` line checks only that no other program holds UDP
   30001 or 31001. Neither line proves that packets arrive from outside. The
   UDP probe in step 3 proves the provider's side only: its listener captures
   packets before the host firewall sees them.

   Verify the actual bindings:

   ```bash
   sudo ss -lntup
   ```

   A missing UDP mesh probe is a firewall/routing issue, not permission to open
   console/RPC publicly. See [activation networking](CEREMONY.md#6-everyone-activate-before-the-epoch).
5. **Raise the kernel's UDP buffer limits before the node first starts.** The
   node's QUIC server on UDP 31001 asks for a 16 MiB receive and a 16 MiB send
   buffer, and Linux grants at most `net.core.rmem_max` and `net.core.wmem_max`.
   The default limit is 212,992 bytes. At that limit a validator's socket
   overflows and the kernel drops incoming datagrams before the node reads
   them. A block travels as many datagrams, so the node's large messages
   time out and other validators skip its leader slots. On the public testnet
   one validator at the default dropped about one datagram in five.

   `install-node.sh prepare`, `binaries` and `activate` do this for you: they
   write `/etc/sysctl.d/90-udp-buffer.conf` and apply it, unless both limits
   are already at least 33554432 (they never lower a limit, and refuse rather
   than overwrite a different `90-udp-buffer.conf`). So on a host you prepare
   now with this guide there is nothing to type: after §3's `prepare`, run only
   the last command below (`sysctl net.core.rmem_max net.core.wmem_max`) and
   expect `33554432` twice.

   **Only for a host prepared with an older bundle, whose node already
   runs:** such a host needs the commands below once, or gets them at its next `binaries`
   upgrade; either way the running node needs the restart described below.

   ```bash
   printf 'net.core.rmem_max = 33554432\nnet.core.wmem_max = 33554432\n' \
     | sudo tee /etc/sysctl.d/90-udp-buffer.conf
   sudo sysctl --system
   sysctl net.core.rmem_max net.core.wmem_max
   ```

   Expected: both print `33554432`. A socket keeps the buffer it was created
   with, so a node that is **already running** keeps the small buffer until its
   next restart. Restart it once, after telling the coordinator and outside an
   election window and the 00:00 UTC handover:
   `sudo systemctl restart tos-testnet-validator`.

   Check it on a running node, on the node's own UDP sockets:

   ```bash
   sudo ss -u -l -n -m '( sport = :30001 or sport = :31001 )'
   ```

   Expected: `rb` and `tb` near 33554432 on the 31001 socket (the kernel
   reports double the granted 16 MiB), and its drop counter `d` (the last field
   of `skmem`, packets this socket dropped since the node started) no longer
   growing when you read it again a few minutes later. The host-wide
   `RcvbufErrors` in `/proc/net/snmp` counts every UDP socket on the host, so
   it does not by itself show that the node drops packets. See also
   [production node §4.1](../production/Production-Node.md#41-kernel-udp-buffers).
6. **Check that QUIC reaches other validators.** The UDP probes in step 3 prove
   that plain UDP arrives; some paths still drop QUIC on 31001, and the node's
   handshakes then time out while 30001 works. From this host, probe every
   current validator. The probe needs running nodes at the other end, so do
   it once the other validators are activated and before you onboard for
   elections (§6), not during host preparation. The coordinator sends the list of names and IPv4
   addresses by private message; the list is not published. If you have
   reached this point without it, ask the coordinator by direct message. Put one
   `<NAME> <VALIDATOR_IPV4>` pair per line in a file and run:

   ```bash
   python3 /opt/tos-testnet/scripts/quic-probe.py --count 60 --interval 0.5 < validators.txt
   ```

   Probe all of them, not a sample: whether a path cuts QUIC can depend on
   the destination network. From one host in the December 5 round, new flows passed
   to every validator on two hosting networks and were cut after about a
   dozen packets to every validator on three others, so a probe of a few
   validators could pass while the node could not reach most of the set. Use
   at least 60 probes per target; the cut showed after about 13 packets.

   Before the node first starts on this host, add `--source-port 31001`: the
   validator dials from that port, and a firewall or NAT rule can treat it
   differently from the ephemeral port the probe otherwise uses. The first
   line of the output names the source port used.

   It sends tokenless QUIC Initial packets, which a node answers with a
   stateless Retry, and needs no root. Expected: about 0% loss to every target
   and a final `PASS`. Do not stake from this host until every target passes.

   The probe tests whether **new** QUIC connections can start. It is meant for
   a host before its node joins. It says nothing about connections that are
   already up: a validator in the active set is judged by the blocks it
   creates, and a path that drops Initial packets can still carry its
   established connections.

   All probes to one target leave one socket, so they are one UDP flow with
   many Initial packets. To see whether the loss follows that one flow, a
   target that loses too many is probed a second time, afterwards, each packet
   from its own new source port (not with `--source-port`), and the last line
   is one of:

   | Last line | Meaning | What to do |
   | --- | --- | --- |
   | `PASS` | New connections start. | Nothing. |
   | `LIMITED: <names>` (exit status 3) | The one flow lost too many; the later packets from new source ports were answered. This fits a limit on repeated Initial packets on one flow, and it also fits an outage that ended between the two passes. It does not show that a node can reconnect: a node dials every peer from its one QUIC port. | Send the output to the coordinator, who can capture on the target's side. Before the node starts on this host, also run the probe with `--source-port 31001`. |
   | `FAIL: <names>` (exit status 1) | Packets from new source ports are lost too, or the second pass did not run. New connections to these targets do not start reliably from here. | Send the output to the coordinator, who checks the target's side (whether your probes arrive), and repeat from a host on another network. |

   For a target that is not `PASS` the output also says how the loss is
   spread: the first N probes answered and none after, none at all, or
   scattered. Heavy loss to several targets from new source ports as well,
   while a host on another network passes, means this network drops QUIC:
   choose another one before staking from this host.

   A node checks its admission limit for your address before it answers (10
   new connections at once, then one every 0.2 s, whatever the source port),
   and both passes send no faster than one packet per target every 0.25 s. A
   node running on your host, and other users behind the same NAT address,
   share that quota; a probe from a host with a validator in the active set
   was measured at no loss. A missing reply alone does not prove that the path
   lost the packet, which is why the coordinator looks at the target's side.

## 3. Build the pinned binaries and prepare

**Operator, after approval:** set the full ceremony commit, then build on this
host. Use this recipe on the documented x86_64 build path. For arm64, get the
approved revision and hardware-SHA-capable artifact instructions from the
coordinator before preparing the host. See [CPU requirements](https://github.com/tosnetwork/tos/blob/main/doc/Validator.md#cpu-instruction-set).

```bash
TOS_COMMIT='<FULL_40_CHARACTER_COMMIT>'
sudo /opt/tos-testnet/scripts/build-node-binaries.sh --rev "$TOS_COMMIT" --role validator
sudo /opt/tos-testnet/scripts/build-tosctl.sh --rev "$TOS_COMMIT"
sudo /opt/tos-testnet/scripts/install-node.sh prepare --role validator \
  --public-ip <PUBLIC_IPV4> --release "/var/lib/tos-build/release-$TOS_COMMIT" --rev "$TOS_COMMIT"
```

**On a host that built `tosctl` in an earlier round**, move the old build
directory aside before `build-tosctl.sh`. Objects left there from another
commit can end up in the new binary, and its sha256 then differs from every
other host's:

```bash
sudo mv /var/lib/tos-build/tosctl-target "/var/lib/tos-build/tosctl-target.old-$(date -u +%Y%m%d)"
```

`--rev` is refused unless the release's `BUILD-INFO` names that commit. The
build is reproducible for one commit, toolchain and Ubuntu release: compare
the release's `SHA256SUMS` with another host's built from the same commit on
the same Ubuntu release (the `build_os` line of `BUILD-INFO`). Hosts on
different Ubuntu releases build different bytes; that is expected, not a fault.

Build outputs: `/var/lib/tos-build/release-<COMMIT>/{SHA256SUMS,BUILD-INFO}`,
`/etc/tos/TOSCTL-BUILD-INFO`, and build logs in `/var/lib/tos-build`.
Expected: digest verification succeeds; prepare creates the stopped node's
config and prints only consensus public identity. It refuses an existing config.
Do not delete it to rerun preparation. A failed build needs its log examined;
never substitute an unverified executable.

```bash
(cd "/var/lib/tos-build/release-$TOS_COMMIT" && sha256sum --check --strict SHA256SUMS)
cat /etc/tos/BUILD-INFO /etc/tos/TOSCTL-BUILD-INFO
sudo -u tos tos-pq-consensus-key show /var/lib/tos/validator/keys/pq-consensus.seed
```

The release's `SHA256SUMS` and `BUILD-INFO` and `/etc/tos/TOSCTL-BUILD-INFO`
go to the coordinator inside the bundle ([§4](#the-one-file-submission)). They
hold only public digests, the commit and the build host's CPU and Ubuntu
release. The coordinator compares them with the team's reference build from the
same commit on the same Ubuntu release; keep `/var/lib/tos-build` until it
accepts your bundle.

The node runs as `tos`, database/keys under `/var/lib/tos/validator` (0700),
seed owner-only (0600), logs `/var/log/tos/validator` (0750). No pool-owner key
or operator-wallet secret belongs there. Confirm seed identity without displaying
its contents. Arrange the human-only encrypted offline backup; see
[custody](../production/Production-Node.md#31-consensus-key). Never run a second
node from a backup while the first can still sign.

The `show` command above prints only the public identity, the consensus
`key_id` and public key, which `record.json` later carries. It prints nothing
secret.

**What to back up, and what never to copy.**

- **The consensus seed**
  (`/var/lib/tos/validator/keys/pq-consensus.seed`) is the one thing the
  backup above is for. You make it yourself, encrypted and offline: the
  repository supplies no encryption or backup tool, and an unencrypted file or
  a log is not an acceptable intermediate copy. A restored seed must never run
  beside the original.
- **The operator wallet** is not backed up. Its key is in the vault under
  `/var/lib/tos-ctl`, protected by the master key in `/etc/tos/tosctl.env`,
  and that master key never leaves the host. The wallet holds only fee money
  and cannot withdraw the pool's principal, so losing the host loses at most
  that fee money.
- **The node database** (`/var/lib/tos/validator`) is never copied to another
  host and never restored from an older copy: it holds the signing ledger, and
  a copied ledger is detected and distrusted.
- **If the host is lost**, tell the coordinator before you rebuild anything.
  The documented way to continue a seat on another host is
  [Move a validator to a new host](#move-a-validator-to-a-new-host): the new
  host gets a new consensus key and a new operator wallet, and the pool and
  its principal stay as they are.
- A testnet key, seed or wallet is never reused in a later round or on
  mainnet.

## 4. Staking account and public record

The validator is named by its **staking account**: a single-nominator pool whose
owner is an offline wallet the coordinator keeps and whose validator role is
your operator wallet on this host. The genesis records (`genesis-records.json`)
name the pool's address as the validator id, the node is bound to it, and it signs stake authorizations only
for it. The pool is derived from the two wallets, so the operator wallet is made
before genesis.

**Operator on host**, after `build-tosctl.sh`, with approval:

```bash
sudo /opt/tos-testnet/scripts/init-operator.sh --name <NODE_NAME> --wallet-only
```

Expected: the last line is `op-<NODE_NAME> <ADDRESS>`. It creates `tos-ctl`, its
vault and the masterchain operator wallet and needs no running node; the wallet
key stays in the host's vault. You do not need to send the address on its own:
the bundle below carries it.

### The one-file submission

You send the coordinator **one file** after
the build (owner decision 69): `bundle-<NODE_NAME>.tar`, for Epoch 10 by 2026-12-20 06:00 UTC.
It is made on your host from public information only, and it derives your
staking pool locally: no round-trip with the coordinator.

**Operator on host**, after §3 (build, `build-tosctl.sh`, `install-node.sh
prepare`) and `init-operator.sh --wallet-only` above, with `/var/lib/tos-build`
still in place:

```bash
TOS_COMMIT='<FULL_40_CHARACTER_COMMIT>'   # the same commit as in §3; a new shell has lost it
sudo install -d -m 0700 /root/tos-bundle
sudo python3 /opt/tos-testnet/scripts/preflight.py --local --name <NODE_NAME> \
  --role validator --public-ip <PUBLIC_IPV4> --out /root/tos-bundle/preflight.json
python3 /opt/tos-testnet/scripts/check-clock.py | sudo tee /root/tos-bundle/clock.txt
sudo python3 /opt/tos-testnet/scripts/tos-operator.py bundle \
  --name <NODE_NAME> --operator-label <OPERATOR_LABEL> --rev "$TOS_COMMIT" \
  --pool-owner=<POOL_OWNER_ADDRESS> --preflight /root/tos-bundle/preflight.json \
  --clock /root/tos-bundle/clock.txt --out-dir /root/tos-bundle
```

`<NODE_NAME>`, `<OPERATOR_LABEL>` and `<POOL_OWNER_ADDRESS>` are your entry in
[`../testnet/network/seats-20261221.json`](../testnet/network/seats-20261221.json). Keep `--out-dir` outside the tos-ops checkout (`/root/tos-bundle`
here): `bundle` refuses a directory inside it, and so does `bundle --final`.
If your application said `forwarding`, replace the command's `--preflight` file
with `/tmp/preflight-udp-<NODE_NAME>.json` from the post-build UDP listener step
in §2. It is already a complete report; intake requires both UDP ports PASS.
Pass `--waive` to the preflight only as the coordinator recorded
it. A preflight with a FAIL, or one run before the build (`sha256-backend` not
PASS), is refused before anything is packed: fix it and run both again (the
preflight refuses an existing `--out` file, so move the old report aside).
Expected output:

```text
bundle-<NODE_NAME>.tar  sha256=<64 hex>
contents: manifest.json, preflight.json, clock.txt, SHA256SUMS, BUILD-INFO, TOSCTL-BUILD-INFO, wallet-address.txt, pool.json, record.json
pool -1:<64 hex> (owner -1:<64 hex>, operator wallet -1:<64 hex>)
inspect it with: tar -tvf bundle-<NODE_NAME>.tar; tar -xOf bundle-<NODE_NAME>.tar record.json
send bundle-<NODE_NAME>.tar and this sha256 privately to your coordinator
```

Check that the operator wallet printed is the one `init-operator.sh` printed,
inspect the tar, and submit it by pull request to [testnet-reports](https://github.com/tosnetwork/testnet-reports#epoch-10-registration-bundles), as
`epoch10/<NODE_NAME>/bundle-<NODE_NAME>.tar` with its sha256 in the pull request
description. The tool's last line still says "privately": for Epoch 10 the pull
request replaces the direct message, and the bundle is public once submitted
(it holds your host's public IPv4 address). The pull request must come from the
GitHub account on record for your seat. Running `bundle` again with the same
inputs gives the same file. If the coordinator replies in the pull request that
something is wrong, the reply says what and how to fix it; fix it and add the
new bundle to the same pull request by 2026-12-20 12:00 UTC.

**What it does:** checks the preflight report (no FAIL; `sha256`,
`sha256-backend` and `disk` PASS) and the clock line (`clock ok:`); checks each
release binary against `SHA256SUMS` and that `BUILD-INFO` and
`/etc/tos/TOSCTL-BUILD-INFO` name `--rev`; reads the operator wallet's public
address (`init-operator.sh --wallet-only`, idempotent); derives the pool from
the pinned pool code (`/var/lib/tos-build/tos`, whose hash must be the
profile's `elections.pool_code_hash`), the pool owner and the operator wallet;
builds `record.json` with that pool as validator id (as `record` below does;
`tos-pq-consensus-key show` runs as the seed's owner, `tos`, as with `sudo -u
tos` below, because the tool refuses a key file owned by another user, and it
prints only the public key); scans every file for private material; writes
the tar.

**What is collected:** a manifest (node name, operator label, network, tos
commit, each file's SHA-256 and size); the post-build preflight report (pass or
fail per check, OS, CPU model, count and SHA-256 flags, memory, free disk in GiB,
NTP, firewall and port state, your public IPv4); the clock line; the release
`SHA256SUMS`, `BUILD-INFO` (commit, build host name, CPU model, compiler, Ubuntu
release, flags, build time) and `TOSCTL-BUILD-INFO`; your operator wallet's
**public** address; `pool.json` (the pool and its public inputs); `record.json`
(operator label, pool, ADNL id, public consensus key and key id, public
IPv4:port).

**What is never collected:** no mnemonic or seed phrase, no private key, no
consensus seed, no vault file or vault master key, no password, no shell
history, no environment variables, no other file, and no real name, e-mail
address or ID document. The tool packs only the files above and refuses to
package a file that contains secret words, a PEM private key, a seed-phrase-like
run of words, or this host's actual consensus seed or vault key. That scan is
a best-effort safety net over free text, not a proof; the fixed file list is
the guarantee, and your own look inside the tar is the last check.

**The final bundle (Epoch 10: by 2026-12-20 22:00 UTC):** after updating to the final ceremony revision
([Update the operations bundle](#update-the-operations-bundle)),
run `bundle --final` and send `bundle-<NODE_NAME>-final.tar`. It checks the
revision, the changed files, the installed `profile.json` SHA-256 and the
global config SHA-256, and holds only a manifest, the wallet address and those
results.

### Standby seats

**General mechanism, not used in December:** S = 0 and there is no waiting
list or promotion queue. For a campaign that explicitly allocates standbys, a standby host
runs exactly the same validator (same build, `prepare`, operator wallet, bundle
and onboarding), with these differences:

1. **Archive node with a public lite server.** It keeps the archive of the whole
   test (`archive_ttl` 30 days instead of 1) and serves a lite server on
   **TCP 30003**: open it in the provider and host firewalls (the console,
   30002, stays closed). Disk: at least **320 GiB free after the build**
   (`host_requirements.roles.archive`: 84 GB consensus data, 162 GB of archive
   for 15 days at N = 20, 16 GB of load windows and 12 GB base, with 15 %
   headroom and the 20 GiB stop level). Run the preflight with both roles:

   ```bash
   sudo python3 /opt/tos-testnet/scripts/preflight.py --local --name <NODE_NAME> \
     --role validator --role archive --public-ip <PUBLIC_IPV4> \
     --out /root/tos-bundle/preflight.json
   ```

2. **Flags.** `tos-operator.py bundle --standby` (it then requires the
   archive preflight), `install-node.sh activate --role validator --standby
   ...` (it adds the lite server and the archive retention as the drop-in
   `60-standby.conf`) and `tos-operator.py onboard --standby` (it checks that
   your pool holds no principal, enables elections with `--standby` and adds the
   lite server's public key to the summary you send). `onboard` refuses, before
   it changes anything, a `--standby` on a funded pool and a seat's onboarding
   on an unfunded one.
   After a change of the validator unit template the drop-in no longer
   matches, and `activate --standby` refuses it and prints its SHA-256: stop the
   unit and rerun `activate --role validator --standby ...
   --replace-standby-drop-in <that SHA-256>` (the old drop-in is kept beside it
   as `.replaced-<UTC>`); nothing replaces it silently.
3. **No stake until promotion.** Your pool is deployed with no principal, and
   your election task runs set to a seat's stake (10,002 TOS) but stays idle:
   tosctl logs "not enough funds" every 40 s, which is expected. In each
   election the coordinator checks, two hours before it closes, which seats
   have not staked (`tos-elections.py participants`). Such a seat is
   vacated (its owner, the coordinator, takes its principal back) and the
   standby seats are promoted in order, standby #1 first
   (`tos-elections.py promote`): the coordinator funds the promoted pool
   with a seat's stake, your idle task stakes it within a minute, and from then
   on you hold a seat in every respect (second unit, checks, reward criteria).
   If no standby is left, the seat stays empty. Nobody else can fund your pool:
   every pool owner key is the coordinator's, and `participants` flags an
   unpromoted standby pool that holds more than its deployment credit (the
   coordinator withdraws it). A promoted standby keeps the archive retention
   and the lite server; nothing is reinstalled or restarted, and its disk
   floor already holds the whole test.
4. **Before genesis, too, a vacated seat goes to standby #1.** Until
   the first bundle deadline of a round that allocates standbys a seat that is vacated goes to the first standby in
   order, who keeps the node name,
   label and pool owner and onboards as a seat (without `--standby`; the host
   keeps its lite server and archive). The freed standby slot goes to the next
   applicant on the overflow list whose application stated at least 320 GiB
   free.

The coordinator measures an unpromoted standby seat through its public
lite server, read-only (`tos-coordinator.py standby-probe`), at the same
sample times as the validators ([reward acceptance rules](../testnet/REWARD-ACCEPTANCE-20261221.md),
section 8). Nothing else about the bundle changes: it holds the same files.

### Manual fallback: separate submissions

If `bundle` cannot run, send the operator wallet address to the coordinator
through an authenticated channel, with the post-build preflight report, the
clock line and the release checksums (§3).

**Coordinator** runs [step 2](CEREMONY.md#2-coordinator-staking-pools) for it and
returns the pool's validator id. Confirm out of band that the operator wallet it
names is yours.

**Operator on host**, using that validator id:

```bash
sudo -u tos python3 /opt/tos-testnet/scripts/tos-operator.py record \
  --db /var/lib/tos/validator --seed /var/lib/tos/validator/keys/pq-consensus.seed \
  --validator-id=<VALIDATOR_ID> --operator <OPERATOR_LABEL> \
  --address <PUBLIC_IPV4>:30001 --out /tmp/record.json
```

Expected: a public JSON record matching the prepared config's transport address
and consensus identity. Send only this file to the coordinator and verify receipt
out of band. A mismatch is a preparation/identity incident; never edit the record
by hand. The coordinator validates it in the manifest, which refuses a validator
id that is not a recorded pool.

## 5. Activate and verify custody and synchronization

**Prerequisites:** coordinator published complete ceremony artifacts, authenticated
global-config SHA-256 and epoch, and verified your record. Use the directory
containing `genesis.json`, `zerostate.boc`, `basestate0.boc` and their published
file hashes.

**Where the files and hashes come from.** After genesis is made, the
coordinator publishes the public genesis files as one archive
(`global-config.json`, `genesis.json`, `genesis-records.json`,
`zerostate.boc` and `basestate0.boc` with their `.fhash` and `.rhash` files).
The archive's address is not recorded in this repository; you get it from the
coordinator. The checksums come separately from the files, and twice: in the
announcement post of the official channel, from the coordinator's account,
and in a direct message to you. They
are the SHA-256 of `global-config.json`, the zero state's root hash and file
hash, the final `tos-ops` revision and the SHA-256 of its
`ops/network/profile.json`
([packet §3.3](../testnet/COORDINATION-PACKET-20261221.md#33-global-config-and-checksum-delivery);
the Epoch 10 schedule sets this for December 20, 12:00–18:00 UTC). Check that the two copies of
each checksum agree with each other and with the file you downloaded. On any
mismatch, stop and tell the coordinator; do not activate.

**The placeholders.** `<GLOBAL_CONFIG_JSON>` is the path of the downloaded
`global-config.json`. `<PUBLISHED_SHA256>` is its announced SHA-256.
`<PUBLISHED_GENESIS_DIRECTORY>` is the directory you unpacked the archive
into. `<VALIDATOR_ID>` is your pool's address without the leading `-1:`, 64
hex digits: the `pool -1:<64 hex>` line your `bundle` command printed, also in
the bundle's `pool.json`.

**`--genesis-ceremony`: read this before you copy the block.** The option
creates the node's signing ledger as that of an identity that has never
signed, starting at this zero state. It is for exactly one case: a consensus
key generated for this epoch (§3's `prepare`) that has never signed anything,
on a seat registered before genesis and activated with this epoch's genesis
files. That is the case of every seat in a round with a new genesis, Epoch 10 included, and the block
below is written for it. **Never pass it for a key that has signed before, on
any network:** the ledger would then record a signing key as one that never
signed. Leave it out on a host you move a seat to
([§9](#move-a-validator-to-a-new-host)) and whenever the coordinator's
instructions for your case do not name it. Without it the node is safe but
starts signing later: a validator without a signing ledger signs nothing until
a masterchain block generated at least 91 s after it took custody of its key.
Running `activate` a second time does not repeat
the step: an existing ledger is left as it is. If you are not sure which case
you are in, ask the coordinator before activating.

For a fresh genesis identity whose key has never signed, verify
the config digest and activate with explicit approval:

```bash
GLOBAL_CONFIG='<GLOBAL_CONFIG_JSON>'
CONFIG_SHA256='<PUBLISHED_SHA256>'
GENESIS_DIR='<PUBLISHED_GENESIS_DIRECTORY>'
VALIDATOR_ID='<VALIDATOR_ID>'
printf '%s  %s\n' "$CONFIG_SHA256" "$GLOBAL_CONFIG" | sha256sum --check
sudo /opt/tos-testnet/scripts/install-node.sh activate --role validator \
  --global-config "$GLOBAL_CONFIG" --sha256 "$CONFIG_SHA256" \
  --genesis "$GENESIS_DIR" --genesis-ceremony --validator-id "$VALIDATOR_ID"
systemctl is-active tos-testnet-validator
sudo journalctl -u tos-testnet-validator -n 100 --no-pager
sudo sh -c 'grep "post-quantum consensus custody" /var/log/tos/validator/node.log*'
```

Expected: active unit; the custody line names your pool's validator id and the
exact key id/window. The line contains
`post-quantum consensus custody: validator_id <64 hex digits>`, followed by
the key details; the 64 hex digits must be your `$VALIDATOR_ID`, in lower
case. If several lines are printed, the last one counts.
The installer binds the seed while stopped, configures the console (30002/tcp, closed by the host firewall), installs
and verifies the template, and starts the node. It refuses different installed
config content or a mismatched digest. Investigate rather than replace it silently.
Before the announced epoch, height zero can be expected. Follow the local
head check in section 7 and compare your node's zero state and a recent block
ID with the ones the coordinator's [two-node live
check](CEREMONY.md#7-coordinator-the-chain-is-live) of its own nodes publishes;
the coordinator does not connect to your node to do it. Require agreement on
zero state, a common recent block ID and AUTH policy before elections. Use `--genesis-ceremony` only when the
coordinator's instructions call for initializing a fresh genesis signing
ledger.

**Am I synchronized, and on the right chain?** Three things you can check
alone, with commands from [§7](#7-daily-checks-and-fee-top-ups):

1. **Right chain.** In the answer of the `getMasterchainInfo` request,
   `result.init` is the zero state your node runs on. Its root hash and file
   hash must be the two zero-state hashes the coordinator sent. The published
   `genesis.json` gives them in both encodings (`zero_state` in base64,
   `zero_state_hex` in hex), in case the two you compare are written
   differently.
2. **Advancing.** Send the request twice, a few seconds apart, after the
   genesis time: `result.last.seqno` must be higher the second time.
3. **Not behind.** `check-host-disk.py` prints one JSON line. Its
   `unit_active` must read `active`, and its `head_age_seconds` must stay
   under 120, the age at which the coordinator's own watch reports a node as
   behind. A value of `null` means it could not be observed, not zero.

These show that your node follows a chain with the published zero state. They
do not show that it agrees with the other nodes on a recent block: that is
the coordinator's two-node check above. Before your first election, send the
coordinator the `result.last` block ID your node returned, with the UTC time
you read it, and ask for a comparison with its reference nodes.

### A new full node from a published snapshot

**Not needed for a validator seat.** A validator never joins from a snapshot;
this subsection is for a full node (an observer or a lite server host).

A new full node can start from a signed snapshot generation instead of syncing
from genesis. Activate it with `--no-start`, then install the generation with
`tosctl node sync bootstrap` (tos repository, `doc/node-data-sync.md`, section
"Bootstrap a new node"):

```bash
sudo /opt/tos-testnet/scripts/install-node.sh activate --role fullnode \
  --global-config <GLOBAL_CONFIG_JSON> --sha256 <PUBLISHED_SHA256> \
  --genesis <PUBLISHED_GENESIS_DIRECTORY> --no-start
systemctl is-active tos-testnet-fullnode   # inactive: the database has never run
```

`--no-start` does everything `activate` does and enables the unit, but does not
start it. Bootstrap refuses a database that has ever run, so do not start the
unit before bootstrap; bootstrap starts it once the verified data is installed.
If the node starts first, it syncs from genesis as usual. `--no-start` is
refused for every other role: a validator never joins from a snapshot.

## 6. Onboard for elections

**Prerequisites:** the node is activated and synchronized (§5), its custody line
names your pool, and the operator wallet from §4 is unchanged. Nobody but you
logs in to the host, and nothing secret leaves it.

Onboarding is one hand-off in each direction. Every payment is sent and
journaled by the coordinator; your operator wallet sends nothing but its own
deployment.

| # | Who | Runs | Waits for | The other side checks |
|---|-----|------|-----------|-----------------------|
| 1 | Coordinator | `tos-elections.py onboard --no-host` ([§8.1](CEREMONY.md#81-onboarding-a-genesis-validator-for-elections)): fee money to your operator wallet, the pool owner's funding and activation, the pool's deployment from the owner, the stake principal | each step's prerequisite on chain on two of its own nodes | — |
| 2 | Coordinator | stops with exit status 3 and sends you your exact command, pool and owner | the pool deployed with its first stake | you check the pool on your own node (step 3) |
| 3 | Operator | `tos-operator.py onboard` on your host (below) | the pool active with the pinned code, its owner and validator roles as given, a stake in it, fee money in your wallet | — |
| 4 | Operator | sends the printed JSON summary | — | the coordinator reads the chain, not the summary |
| 5 | Coordinator | the same `onboard --no-host` again | your operator wallet active with fee money, the pool unchanged | its own steps are done; your node's binding and election task stay **unverified** until the pool's stake appears in the Elector at the next election |

**Why the pool holds two units.** Terms overlap with the time a stake is
held. The stake for a term that starts at S is sent in the election that opens
at S − 12 h, and after the term ends at S + 24 h the Elector holds it for
`stake_held_for` (21,600 s, 6 h, in [`network/profile.json`](network/profile.json)):
it can be recovered to the pool from S + 30 h. The election for the next term
opens at S + 12 h, while that stake is still at the Elector, so the pool needs
a second unit for it. The first stake is back before the election after that
opens at S + 36 h, so two units are enough. Onboarding funds one unit; the
coordinator sends the second after election 1's result and before election 2
opens, and you do nothing for it. A pool without its second unit misses
election 2.

**Operator, on your host**, after the coordinator's hand-off (step 3):

```bash
sudo python3 /opt/tos-testnet/scripts/tos-operator.py onboard --name <NODE_NAME> \
  --pool=<POOL_ADDRESS> --owner=<POOL_OWNER_ADDRESS> --out /tmp/onboard-<NODE_NAME>.json
```

`<POOL_ADDRESS>` is `-1:<VALIDATOR_ID>`. In order, each step skipped when its
result is already there, so a rerun changes nothing:

1. `init-operator.sh --name <NODE_NAME>` completes `tos-ctl` (console key, node
   registration, tosctl's master wallet) and prints the operator wallet;
2. it reads the pool from your own node and refuses unless it is active, runs
   the pinned single-nominator code (the hash of
   `crypto/smartcont/single-nominator-pool/single-nominator-code.hex` in the
   tos checkout `build-tosctl.sh` used, `/var/lib/tos-build/tos`, or
   `--tos-root`; the same file the coordinator pins), its validator role is
   your operator wallet, its owner is `--owner` (required), and it holds a
   stake above its reserve (the coordinator sends your pool's second unit after
   election 1's result, for election 2 on; you do nothing for it). Before the coordinator's step 2 this refuses with
   "has not deployed it yet" or "has not sent the principal yet"; past step 1
   nothing is changed, rerun it later;
3. it activates the operator wallet (`tosctl wallet activate`: the wallet
   deploys itself from the fee money; nothing else is sent), refusing while the
   wallet holds no fee money;
4. register `pool-<NODE_NAME>` and check any existing binding;
5. the node's latest `post-quantum consensus custody` line must name the pool;
6. recheck the pool and binding, create a missing binding with `config bind add`,
   then run `enable-elections.sh --name <NODE_NAME>` to install and start the election
   task with a fixed stake of `elections.stake_tos` and tosctl's default max factor
   (`elections.external_max_factor`, 3.0), unless the unit is already running
   with this binding enabled. It checks both conditions at the end.

**Do not run `config elections disable` while onboarding is running.** Let
onboarding finish, then follow §9 to stop bidding. Before a new binding exists,
a disable command will report that the binding was not found. Creation and
activation are separate commands. A disable between them cannot be distinguished
from the initial disabled state and could be overwritten by activation.

If a binding already exists with elections disabled, onboarding stops.
After an intentional exit, leave it stopped. If setup was interrupted after
binding creation, verify the node, wallet and pool and confirm with the
coordinator that bidding should resume. Only then repeat the same onboarding
command with `--reenable-elections`. This also applies to direct bindings and
standby seats. Never add the flag to an unattended retry.

A refusal names what is missing. A pool whose validator role is not your wallet
means the pool was derived from another wallet: tell the coordinator; do not
create another wallet. Send `/tmp/onboard-<NODE_NAME>.json` (public facts only)
to the coordinator. You may do the same steps by hand instead, in the same order
and with the same checks (`tos-operator.py --help` lists them); the
coordinator's check in step 5 is the same either way.

**Operator verifies** the host task:

```bash
systemctl is-active tos-testnet-elections
sudo journalctl -u tos-testnet-elections -n 60 --no-pager
```

Expected: the task opens its wallet and pool and reports an election or no active
election. In an election it asks the node for a stake authorization for the pool,
refuses one signed for another account, and sends the pool the order with the
fees only (1.2 TOS); the pool forwards the stake. After the term it recovers the
stake to the pool. The task runs as `tos-ctl` and owns only `/var/lib/tos-ctl`.
Root reads `/etc/tos/tosctl.env` (0600) for it; never display that file. Every
manual host `tosctl` read uses the same identity and working directory, for
example:

```bash
sudo bash -c 'set -a; . /etc/tos/tosctl.env; set +a; cd /var/lib/tos-ctl; runuser -u tos-ctl -- tosctl wallet ls'
```

Expected: `op-<NODE_NAME>` with its balance. A successful stake submission still
needs Elector acceptance **and** the next Config34 activation, checked by the
coordinator.

## 7. Daily checks and fee top-ups

**Operator daily and after every restart/rotation:**

```bash
sudo python3 /opt/tos-testnet/scripts/check-host-disk.py --min-free-gib 20 --cpu-sample 3
systemctl is-active tos-testnet-validator tos-testnet-elections
sudo journalctl -u tos-testnet-elections --since '-1 hour' --no-pager
sudo journalctl -u tos-testnet-validator --since '-1 hour' --no-pager
df -h /var/lib/tos
sudo ss -u -l -n -m '( sport = :30001 or sport = :31001 )'
```

The validator's journal holds only what systemd and the unit's start and stop
write. The engine's own lines go to `/var/log/tos/validator/node.log*`, one
file per thread, rotated at 15 MB with five old files kept, so they cover
hours, not days. Count or search engine messages there; a `journalctl` search
that finds nothing says nothing about the node:

```bash
sudo sh -c 'cat /var/log/tos/validator/node.log* | grep -ciE "<PATTERN>"'
```

These files contain peer addresses. Post counts, not lines, in a public place.

`rb` should be near 33554432 on both sockets, and `tb` as well on 31001 (the
ADNL socket on 30001 enlarges only its receive buffer). The drop counter `d` at
the end of `skmem` should not grow much from one day to the next. A small `rb` means the limit was not raised before the node started
([§2 step 5](#2-host-requirements-clock-and-preflight)). A large buffer that
still drops points at a node that stops reading its socket, for example under
CPU or disk load: tell the coordinator, with the numbers.

Read your local chain head twice, several seconds apart:

```bash
curl -fsS --max-time 5 http://127.0.0.1:8081/ \
  -H 'Content-Type: application/json' \
  --data '{"jsonrpc":"2.0","id":1,"method":"getMasterchainInfo","params":{}}' \
  | python3 -m json.tool
systemctl show tos-testnet-validator -p NRestarts -p MemoryCurrent
```

Look for `result.last.seqno` advancing and `result.init` matching the packet's
zero state. A JSON-RPC `error`, missing result, or a head that stays behind the
coordinator's reference calls for investigation. For an actively advancing
but delayed node, ask the coordinator for the head age from the cross-node
check. Keep RPC on loopback. Use this table at each election and handover:

| Step | Evidence to check |
| --- | --- |
| Election task healthy | The service is active and its journal has recent activity. Investigate repeated errors or low wallet balance before the next window. |
| Stake accepted | The coordinator confirms your pool and stake in the Elector for the intended election ID. |
| Duty started | The coordinator confirms your pool in current ConfigParam 34 with the expected term and an expiry in the future. ConfigParam 36 describes the next set when published. |
| Duty ended or renewed | Confirm the new term and the old stake's recovery when due. Report a stale term even if blocks keep advancing. |

Between your manual checks, know who sees what. Your host's head, restarts,
disk, memory, services and clock are visible only to you: the coordinator
never logs in, and chain data does not show them. The coordinator sees your
pool's stakes, its membership of a set and its signatures on chain, and
contacts you by direct message when your seat has not staked. This guide
installs one alarm on your host, the clock check of §2; anything else you want
to be woken for (a stopped service, low disk) you set up yourself, and if you
forward alerts, confirm that they reach a person. To follow both services while
diagnosing a problem, run the command below and press Ctrl+C to exit the log
viewer.

```bash
sudo journalctl -f -u tos-testnet-validator -u tos-testnet-elections
```
When reporting a fault, provide
UTC time, epoch, host label, public pool ID, last head, service status and
relevant sanitized log lines.

Check head and head age, process memory/restarts, disk and growth, net failures,
peer/transport timeout logs, accepted stakes and the operator wallet balance from §6.
The disk checker prints JSON with null for unavailable observations and exits 1
below a floor. It is not a full peer-count or transaction audit. Persistent peer
timeouts need coordinator cross-node/UDP checks; this bundle has no dedicated
peer-health command. Coordinator watching/alerts: [testnet README](README.md#watching-the-network).

### Per-term report

You file one report for each term your validator serves, as a pull request to
the public repository
[`tosnetwork/testnet-reports`](https://github.com/tosnetwork/testnet-reports).
Its README gives the file name (`epoch<N>/<NODE_NAME>/<NODE_NAME>-R<n>-report.md`,
where `n` is the term), how to submit from the browser without git, and what
must never appear in a public report (IP addresses, host names, keys). Copy its
`TEMPLATE.md`, keep every line, and write a value on the same line after each
colon. An automatic check refuses a report with a missing or empty template
line or without your pool address. The coordinator then compares the report
with the chain and merges it.

Open the pull request **into `tosnetwork/testnet-reports`**, not inside your
own fork. From your fork's branch, this address opens it against the right
repository:

```text
https://github.com/tosnetwork/testnet-reports/compare/main...<YOUR_GITHUB_USER>:testnet-reports:<YOUR_BRANCH>
```

A correctly placed pull request shows `tosnetwork/testnet-reports` at the top
left and, for you, "Merging is blocked" or no merge button, because you have no
push access there. If you can merge it yourself, it is in your fork and the
coordinator never sees it.

Where each line comes from:

| Template line | What to write and where to get it |
| --- | --- |
| Epoch and node name | The epoch number and your node name, for example `epoch 10, ext-05`. |
| Public pool address | Your pool address in the form `-1:<64 hex digits>`, from your seat entry or your bundle. |
| Election ID and observed UTC interval | The election ID is the UTC start of the term as a Unix time. The elections journal prints it as `election_id=` when it builds the stake. Give the UTC interval you observed. |
| Pre-election head, wallet balance, free disk, memory and restarts | The daily checks above, taken before the election window opens: `result.last.seqno`, the operator wallet balance, `df -h /var/lib/tos`, and `NRestarts` with `MemoryCurrent`. |
| Stake acceptance | `PASS` with the elections journal line `stake found in elector` for that `election_id`, the logical time or hash of your pool's stake transaction, or the coordinator's confirmation. The stake for a term is sent in the election window the day before that term. |
| Handover | `PASS` once your pool is in the set that took office at the start of the term. Cite the coordinator's handover confirmation or the key block it names. |
| Previous stake recovery | The transaction in which an earlier stake returned to your pool, when one was due. In your first term write `NOT RUN: none due`. |
| Read check | The result of the short read check in the [invitation's test plan](../testnet/ANNOUNCEMENT-20261221.md#send-one-report-per-observed-cycle). |
| Coordinated load window | Your host observations before and after a load window the coordinator announced. Otherwise `NOT RUN: no window this term`. |
| Incident or unresolved item | One sentence on the same line; `none` if there was none. Details may follow in a list. |
| Clock | The line `check-clock.py` printed and its UTC time. |

Use `PASS`, `FAIL`, `PENDING` or `NOT RUN`, and give the reason for a pending
or skipped check. Write `NOT RUN` with a reason for something you did not
record; do not leave a line empty and do not guess. A report states what you
observed for that term only: a stake sent on the day of a term belongs to the
next term's report.

The operator wallet pays only fees: 1.2 TOS with every stake order and 0.2 TOS
with every recovery, plus its own gas. Onboarding gives it 10 TOS, about two
elections past the first returned stake, and staking rewards never reach it (they
go to the pool and its owner). Ask the coordinator for a journaled
[top-up](CEREMONY.md#topping-up-an-operator-wallet) well before it runs low: from
your pool's owner (`top-up`, after the owner withdrew rewards), or before the
bootstrap wallet is swept a `fund` out of its margin. The principal stays in the
pool.

**The arithmetic.** One term costs the wallet about 1.45 TOS: the stake order
and the later recovery, measured at 1.442 TOS together
(`elections.operator_funding_note` in [`network/profile.json`](network/profile.json)).
The 10 TOS of onboarding were sized to leave about 2.6 TOS, about two more
terms, after the measured cost up to the first stake recovery and an allowance
for one failed submission. A round of 6 terms costs about 6 × 1.45,
some 9 TOS, and a round of 13 terms some 19 TOS, so the 10 TOS may not last a round and top-ups are part of
normal operation. The wallet does not announce a low balance: read it with the
`tosctl wallet ls` command of [§6](#6-onboard-for-elections) in every daily
check. The repository sets no balance at which the coordinator tops up by
itself. A workable rule from the figures above: ask by direct message when the
balance is under 4.5 TOS, which is three terms, and say your node name, the
balance and its UTC time. The top-up is the coordinator's transfer; you run
nothing, and you see it as a higher balance.

**Coordinator note; nothing here is for you to run.** "The gate" is a check in
the coordinator's tools ([Terms](#terms)). The gate explains only fully matched election-task pool messages from their
transaction BOCs. New-stake also requires a genesis-unchanged ConfigParam 15 on
both validators; recovery and maintenance have their own body/value limits. See
[election task history](CEREMONY.md#election-task-history). Other unexplained
transfers still require human reconciliation. Never automatically baseline or
assume every small transfer to the pool is the election task's.

### Operating-system updates

On Ubuntu 24.04, `needrestart` restarts the services that use an updated
library right after the package update, also when `unattended-upgrades`
installs a security update (by default daily between 06:00 and 07:00 host
time). A restart of the node is maintenance the coordinator must know about
first (§9, "Ask before a restart"; [reward terms](../testnet/REWARD-ACCEPTANCE-20261221.md)
R7), and hosts on the same time zone update in the same hour. `install-node.sh
prepare` and `binaries` therefore install
`/etc/needrestart/conf.d/50-tos-jobs.conf`, which defers every `tos-` system
service, including transient `tos-` jobs: needrestart lists it as deferred and
leaves it running on the old library. Keep security updates on. The override
does not cover user services (`systemctl --user`): needrestart groups those
under the user's session and reports them as `NEEDRESTART-SESS`, not by unit
name.

**Only for a host prepared with an older bundle.** A host you prepare now
already has the file; confirm it with the `--check` command below and skip
the rest of this paragraph. A host prepared before this file existed installs it once, with the node
running. The step writes that one file and restarts nothing:

```bash
sudo /opt/tos-testnet/scripts/install-node.sh needrestart
```

To see whether a host has it, without root and without writing anything:

```bash
/opt/tos-testnet/scripts/install-node.sh needrestart --check
```

It prints `needrestart override: installed` and exits 0 when the file on the
host is the shipped file, and `MISSING` or `DIFFERS` with exit status 1
otherwise. The check covers that one file. needrestart also reads
`/etc/needrestart/needrestart.conf` and any other file in
`/etc/needrestart/conf.d`, and a rule there can undo this one; the check
names those files and does not judge them. If you have added needrestart
rules of your own, make sure none of them matches a `tos-` service. An operations bundle older than this step does not know it: run it
from a newer checkout as the coordinator's message says, without replacing
the installed bundle ([Update the operations bundle](#update-the-operations-bundle), case 2).

In the daily check, list the TOS system services still running an old library
(user services do not appear here):

```bash
sudo needrestart -r l -b | grep '^NEEDRESTART-SVC: tos-'
```

Any line means a restart is pending. Agree a window with the coordinator, then
restart one host at a time (elections task after the node, as in §8) and run
the checks above.

## 8. Upgrade, rollback and key rotation

**Prerequisites:** a revision the coordinator announced and a slot the
coordinator scheduled for your host, healthy quorum, no pending
ambiguous transaction, current custody and backups, release notes reviewed.
Build new binaries before stopping anything. Upgrade one validator at a time.

**Who decides, and when.** The coordinator announces an upgrade in the
official channel, with the new pinned commit, the deadline and whether the
upgrade is mandatory, and schedules a slot for each validator so that they
upgrade one at a time. You do not pick a revision or a time yourself. A
mandatory upgrade is applied by the announced deadline, in your slot (reward
rules R6); missed samples inside a scheduled slot and the hour after it are
excused (X3). Whether quorum is healthy is the coordinator's judgment, because
only it knows which other validators are down or upgrading at that moment.
This guide's rule for any planned restart also applies here: outside an
election window (12:00 to 22:00 UTC in the December round) and away from the
00:00 UTC handover ([§2, step 5](#2-host-requirements-clock-and-preflight)).
If your slot falls inside either, ask the coordinator before you start.

```bash
sudo /opt/tos-testnet/scripts/build-node-binaries.sh --rev <NEW_COMMIT> --role validator
sudo systemctl stop tos-testnet-elections tos-testnet-validator
sudo /opt/tos-testnet/scripts/install-node.sh binaries --role validator \
  --release /var/lib/tos-build/release-<NEW_COMMIT> --rev <NEW_COMMIT>
sudo /opt/tos-testnet/scripts/build-tosctl.sh --rev <NEW_COMMIT>
sudo systemctl start tos-testnet-validator
# Verify custody, sync and two-node identity before starting elections.
sudo systemctl start tos-testnet-elections
```

[`upgrade-node.sh`](scripts/upgrade-node.sh) runs these steps with their checks,
except the `tosctl` build, which the coordinator asks for separately when an
upgrade needs it. If the announcement names it, use it instead of the commands
above:

```bash
sudo ./upgrade-node.sh build --rev <NEW_COMMIT>   # any time; the node keeps running
sudo ./upgrade-node.sh swap --rev <NEW_COMMIT>    # only in your slot
```

`swap` stops nothing unless the release verifies, the node is healthy and the
time is allowed. If installing fails, it puts the previous binaries back and
starts the services again. It starts the election task when custody is logged
for the same validator id and the head is recent and rising. It does **not** wait
for the two-node check: it prints the block id of your node, and the coordinator
makes that check from the lines you send. If your session closed during a swap,
read `/var/lib/tos-build/swap-<NEW_COMMIT>.log` and run the same command again.

A host that runs no validator (a full node, a DHT node, or both) is moved with
[`upgrade-service-node.sh`](scripts/upgrade-service-node.sh), from a release built
on that host while its services run:

```bash
sudo ./build-node-binaries.sh --rev <NEW_COMMIT> --role fullnode   # dht, or rpc; --with-dht for both
sudo ./upgrade-service-node.sh check --rev <NEW_COMMIT>            # changes nothing
sudo ./upgrade-service-node.sh swap --rev <NEW_COMMIT>
```

It puts the previous binaries back when a service does not start or does not stay
up. Going back later is the same `swap` with the previous commit; add
`--node-is-behind` when the full node no longer follows the chain. Move one DHT host
at a time and wait some minutes before the next: after a restart of all DHT nodes
together, other nodes cannot look addresses up for minutes.

Of the three checks in the comment, custody and sync are yours: the custody
line and "Am I synchronized, and on the right chain?" in
[§5](#5-activate-and-verify-custody-and-synchronization). The two-node
identity check is the coordinator's, run on its own nodes; you cannot run it.
Send the coordinator the head block ID your node returns and start the
election task when it has confirmed that your node agrees with its reference.

`binaries` and `prepare` refuse, before they write anything, if **any** node or
rpc service on the host is active (validator, full node, DHT, wallet index, public RPC);
include co-hosted DHT/full-node maintenance in the approved plan. Both also
(re)install the needrestart override of §7, and `build-node-binaries.sh`
installs it before its first APT call: the build runs while the node is still
up, so on a host prepared before the override existed its package updates
would otherwise restart a running `tos-` unit. Do not proceed
to the next validator until the coordinator verifies convergence. Preserve build
receipts and the previous release. Stop on exit 2; do not delete a lock or edit
an installed unit to make it start. Template changes require a reviewed installer
rollout, not a hand-edited `ExecStart`.

**Rollback:** no automatic safe downgrade/DB rollback is supplied. Ask the
coordinator to verify protocol and database compatibility before reinstalling a
previous verified release. Never restore an older DB or truncate it under the
same signing identity as a routine rollback; retain forensic evidence first.

**Rotation** (only when the coordinator plans a key rotation with you; a seat
that is not asked to rotate skips from here to
[Update the operations bundle](#update-the-operations-bundle))**:** the pinned node supports multiple consensus keys, but this bundle
has no journaled rotation command. A human coordinates the key schedule, the
retained current/previous/next signing duties and the election proof; the staking
account does not change. Use the exact tos checkout's
`doc/validator-operator-guide.md` ("Rotate the consensus key") and
`tos-pq-consensus-key` usage, with an independently reviewed command plan; never
rerun `activate` over a multi-key node.

For a network that has committed v17, check ConfigParam 49 before
preparing a successor key. Mask bit `0x02` admits ML-DSA-87. Mask bit
`0x04` admits ML-DSA-65 on a build that supports it. Generate and show
the key at a separate path as the account that owns the validator database.
Set `SUITE` to the admitted algorithm, `mldsa65` or `mldsa87`:

```bash
tos-pq-consensus-key generate KEYFILE --algorithm "$SUITE"
tos-pq-consensus-key show KEYFILE --algorithm "$SUITE"
```

Once the election publishes the next validator set, ask the coordinator for
the trusted anchor, the historical request pinned to the full masterchain
block ID, and the raw proof material for ConfigParams 8 and 36. Use the
`tos-proof-verify` binary from the same verified build. Confirm the anchor
and full checkpoint ID with the coordinator. Run the command as the validator
key owner with read access to the complete tos-ops checkout and the proof
inputs. Choose a new output file in an existing directory that account can
write to, or omit `--out` to print the record to standard output.

```bash
python3 /path/to/tos-ops/ops/scripts/tos-operator.py rotation-record \
  --db /var/lib/tos/validator --seed KEYFILE --validator-id POOL_ID \
  --algorithm "$SUITE" --committee next \
  --anchor ANCHOR_JSON --request REQUEST_JSON --material MATERIAL_DIR \
  --proof-verifier /path/to/tos-proof-verify \
  --out /path/to/writable-directory/rotation-record.json
```

The command checks the proved version, pool ID, consensus public key,
key ID, and ADNL against CP36. After the transition, use `--committee current`
with a fresh named proof for ConfigParams 8 and 34. Both commands emit
public data only. Send the record privately to the coordinator. If either
proof or identity check fails, resolve the mismatch before submitting the
record. Keep the current key available until its signing duties end.
Confirm the running node's loaded key through the rotation procedure.
Initial enrollment and genesis continue to use the ML-DSA-44 default.

### Update the operations bundle

The operations bundle at `/opt/tos-testnet` is installed once, at the pinned
`tos-ops` commit ([§2, step 1](#2-host-requirements-clock-and-preflight)).
It is separate from the node binaries: updating it rebuilds nothing and
restarts nothing. There are two cases, and they are handled differently.

1. **The coordinator names a new revision for every operator** (for Epoch
   10, the final ceremony revision sent on December 20). Then you replace the
   installed bundle: in the checkout from §2 step 1, fetch, list the changed
   files between the old and the new revision, check out the new revision,
   confirm the printed commit, and copy `ops/` over `/opt/tos-testnet`
   again. Use the preparation and final revisions sent by the coordinator.

   ```bash
   PREP_COMMIT='<PREPARATION_REVISION>'
   FINAL_COMMIT='<FINAL_CEREMONY_REVISION>'
   git -C "$HOME/tos-ops" fetch origin
   git -C "$HOME/tos-ops" diff --name-only "$PREP_COMMIT" "$FINAL_COMMIT"
   git -C "$HOME/tos-ops" checkout --detach "$FINAL_COMMIT"
   git -C "$HOME/tos-ops" rev-parse HEAD
   sudo cp -a "$HOME/tos-ops/ops/." /opt/tos-testnet/
   sudo chown -R root:root /opt/tos-testnet
   sha256sum /opt/tos-testnet/network/profile.json
   ```

   Verify that HEAD matches the final revision and the profile SHA-256
   matches the value received over both channels. Do not rebuild or rerun prepare.
   Then make the final bundle, which repeats these checks:

   ```bash
   sudo python3 /opt/tos-testnet/scripts/tos-operator.py bundle --final \
     --name <NODE_NAME> --operator-label <OPERATOR_LABEL> --rev <TOS_COMMIT> \
     --prep-revision "$PREP_COMMIT" --final-revision "$FINAL_COMMIT" \
     --profile-sha256 <PROFILE_SHA256> --ops-checkout "$HOME/tos-ops" \
     --global-config <PATH/global-config.json> --global-config-sha256 <PUBLISHED_SHA256> \
     --out-dir /root/tos-bundle
   ```

   For the final ceremony revision the changed files must be only
   `ops/network/profile.json` and Markdown, and `bundle --final` refuses
   anything else.
2. **A coordinator message asks you to run one newer script** (for example
   the `needrestart` step of [§7](#operating-system-updates) on a host whose
   bundle predates it). Then you do not replace the installed bundle: check
   out the commit the message names in your `tos-ops` checkout and run the
   script from that checkout, with the path the message gives.

Without one of these two messages, leave `/opt/tos-testnet` as it is, even
when `main` of `tos-ops` has moved on: the pinned commits are what you run.
If you are not sure which case a message is, ask the coordinator before you
copy anything.

### External-message pool option migration

**Not needed on a host that runs the supplied units unchanged.** It concerns
only service overrides or launch wrappers you added yourself.

Builds containing the external-admission release port remove `-m` and
`--mempool-num`. The supplied local and testnet unit templates do not pass
these options. Before activating such a build, check site-specific service
overrides and launch wrappers privately and remove either spelling from
validator-engine arguments if present.
Keep historical build receipts and approved bundles unchanged.

Pool limits now use the persisted `extraconfig.ext_message_pool_config` settings
or the native console command `set-ext-message-pool-options-json <filename>`.
The console command validates and persists the supplied configuration; use the
reviewed operator access and change procedure. Do not replace the retired flag
with a silently ignored argument.

The release defaults remain 24 regular checkers, zero reserved priority checkers
and local submission priority zero. This migration does not reserve a priority
checker or change the deployed admission settings; those require a separate
configuration decision. It also leaves HTTP and liteserver ingress limits in
place.

### Submission priority on full nodes (owner decision, 2026-11-09)

**Not needed for a validator seat:** this is for a full node that serves
clients.

A full node that serves clients sets local submission priority **1**; validators keep **0**.
A full node checks the externals its own lite server receives and every external the network
relays to it with the same checkers. At priority 0 the relayed re-checks fill the admission
queue under load, and the node refuses its own clients' new messages with
`too many pending external message checks`. At priority 1 its clients' messages take a checker
slot ahead of relayed ones. Relayed externals are still checked; they only wait behind the
node's own clients.

Evidence (local bench, 4 validators and 4 ingress full nodes on one host, 600/s for 180 s,
builds with the overlay and liteserver admission alignment): at priority 0, 59,448 of 108,000
transfers settled, with 18,635 backpressure refusals at the ingress nodes. At priority 1,
84,017 settled, with no backpressure refusals. The remaining loss there is client timeouts and
the nonce gaps they leave. A shared host cannot tell whether that loss is the chain or the host;
the bench result is not a capacity claim.

`install-node.sh activate --role fullnode` applies it after starting the node. After
`--no-start` and `tosctl node sync bootstrap`, and on a full node already running, apply it as
`tos` once the node is up:

```sh
runuser -u tos -- python3 /opt/tos-testnet/scripts/tos-operator.py submission-priority \
  --db /var/lib/tos/fullnode
```

It changes only `local_ls_message_priority` through the node's console, which persists it in
`config.json`. It is not a consensus setting, and the node keeps running.

## 9. Incidents, leaving and retirement

For every row: report at once, by direct message to the coordinator, and for
an urgent problem (the node is down, a stake looks wrong, a key may be
exposed) also in the official channel, with the items listed at the end of
this section. If you suspect that a key is exposed, stop the validator first.

**Where to post.** For a report, the official channel is GitHub: a comment
in the round's coordination issue in
[`tosnetwork/testnet-reports`](https://github.com/tosnetwork/testnet-reports)
(the coordinator names it when the round starts), or a new issue there for a
separate problem. It is watched continuously and is read first. The chat
channel carries the team's announcements and general questions; it is not
watched continuously, so an urgent report posted only there may wait. Never
post a key, a seed or a token in either place.

| Symptom | You, on your host | The coordinator, from its own nodes |
| --- | --- | --- |
| Node down | Inspect `systemctl status` and journal; exit 2 is a refusal, not a retry instruction. Check clock, disk, config identity and custody. Ask before a restart (see below the table). | Checks quorum and your pool's place in the current and next set; schedules a restart slot when one is needed. |
| Head stuck / peers timing out | Read your local head twice (§7) and compare it with the network height the explorer shows. If the explorer rises and your head does not, your node is behind; check your host and its network first, but a peer or a network split can also cause it. If both stand still, tell the coordinator at once. Note head age, shard-client lag and memory (`check-host-disk.py`). Keep logs. Do not reset to cure lag. | Compares fresh full block IDs on two team nodes and checks the UDP mesh between hosts; you cannot run either. |
| Disk filling | Inspect GC progress, key-block/election progress, consensus deletion logs and growth. Escalate before exhaustion, at the latest before free space falls below 20 GiB; never delete live DB/consensus directories. | Says whether an election or key block is overdue, which is what stops cleanup. |
| Wrong network / zero state | Stop and ask; preserve DB/config. Never overwrite config and reuse keys as a shortcut to another genesis. | Confirms the published zero state and what to do next. |
| Stake refused or not confirmed | Retain the query/transaction evidence; inspect the Elector result, the pool balance, the operator wallet's fee balance and the node's custody line (validator id = the pool). Do not resend or clear journals to force acceptance. | Confirms from its own nodes whether the Elector holds your pool's stake for that election ID. |
| Open operation | Nothing: this is a coordinator payment that has not settled. Do not resend anything from your wallet. | Coordinator runs read-only `reconcile`; human chooses verified `record`, original-message `resubmit`, or terminal-failure `retry`. See [recovery](CEREMONY.md#81-onboarding-a-genesis-validator-for-elections). |

**Restarts.** "Ask before a restart" is about a node that is **running**:
restarting it is maintenance, and telling the coordinator first lets it check
quorum, so wait for its answer. A node that has **crashed** is different. The
unit restarts it by itself after 10 seconds (`Restart=on-failure`), except
after exit status 2, which is a refusal that a restart cannot fix. If the
node is down and stays down, the rule is to bring it back fast and report at
once: a failed validator stays in the elected set for up to about 36 hours as
offline weight. Find the cause in the journal first; do not start a node that
exited with status 2, that reports another zero state, or whose key may be
exposed, until the coordinator has answered. The repository sets no time
within which the coordinator answers.

### Stop staking and leave at the end of a round

Leaving has two separate parts: stop sending **new** stakes, then keep
everything running until the stakes already at the Elector have come back.
Stopping a host while its key is still in a set can halt the network, and
stopping the election task early leaves your last stake at the Elector.

Do this when the coordinator announces the end of the round, or after you have
told the coordinator that you are leaving, in the interval the coordinator
gives: after the election for your last term has closed and before the next
election opens.

1. **Disable new stakes, restart the election task and confirm it took
   effect**, with one command:

   ```bash
   sudo /opt/tos-testnet/scripts/disable-elections.sh --name <NODE_NAME>
   ```

   It runs `tosctl config elections disable <NODE_NAME>` as `tos-ctl`, refuses
   unless the configuration reads the binding back as disabled, and restarts
   `tos-testnet-elections`. The restart is required: with the file vault the
   running task cannot apply the change by itself (its journal shows
   `failed to reopen vault`) and would stake again in the next election. The
   restart does not touch the validator, and the script never stops either
   service. It then reads what the restarted task logs, for up to 90 seconds.
   Running it again is safe.

2. **Read its result.** On success it prints the matching log line, your
   binding from `tosctl config elections show` (your node shows **no** for
   enabled) and a reminder of steps 4 to 6. Success depends on the election
   phase:

   - **No election open** (the usual case, since the interval lies between two
     elections): `no active elections`, or `elections are finished` shortly
     after an election has closed. The task prints nothing about your node, so
     there is no `excluded=true` line yet. This is a successful stop.
   - **An election is open**: `node [<NODE_NAME>] skip elections: excluded=true, ...`.

   It exits with an error, and you tell the coordinator before the next
   election opens, if the task logs `failed to reopen vault` after the restart,
   `participate in elections` or `skip elections: excluded=false` for your
   node, none of these lines within 90 seconds, or the unit is not active.
   Do not run onboarding with `--reenable-elections` during exit.

3. **If the script is not available** (an older copy of `/opt/tos-testnet`), do
   the same by hand. Disable new stakes:

   ```bash
   sudo bash -c 'set -a; . /etc/tos/tosctl.env; set +a; cd /var/lib/tos-ctl; runuser -u tos-ctl -- tosctl config elections disable <NODE_NAME>'
   ```

   It prints `Elections disabled for: <NODE_NAME>`. Restart the election task
   (required, for the reason in step 1):

   ```bash
   sudo systemctl restart tos-testnet-elections
   ```

   About a minute later, read the binding and what the task has logged since
   the restart:

   ```bash
   sudo bash -c 'set -a; . /etc/tos/tosctl.env; set +a; cd /var/lib/tos-ctl; runuser -u tos-ctl -- tosctl config elections show'
   sudo journalctl -u tos-testnet-elections --since '-5 min' --no-pager | grep -E 'failed to reopen vault|no active elections|elections are finished|skip elections|participate in elections'
   ```

   Confirm your binding shows **no** for enabled, check only the entries since
   the restart (ignore earlier errors), and judge them as in step 2.

4. **Keep both services running.** Do not run `systemctl stop` on
   `tos-testnet-elections` or `tos-testnet-validator`. The validator has duties
   until the end of the last term it staked for. The election task, although
   disabled for new stakes, is what recovers your stakes to the pool. A stake is
   held for `stake_held_for` (6 h in the December profile) after its term ends,
   and the task asks for it only while an election is open. With the December
   schedule the last stake therefore returns when the next election opens,
   12 hours after the end of your last term, and the chain has to be running
   then. The log `send recover stake` only means a request was sent.
   Check each incoming recovery transaction at the pool address in the explorer.
   Record the transaction hash and amount. Cross-check the pool balance using
   the step 3 shell command with `config pool ls` in place of `config elections show`.

5. **Wait for the coordinator's confirmation** that your pool is in no current
   or pending set and that every held stake is back in the pool. The pool's
   principal belongs to the coordinator's pool owner wallet, which withdraws it;
   you send nothing.

6. **Retire the host** only then, and only with the coordinator's approval, as
   [After the last term: retire the host](#after-the-last-term-retire-the-host) below
   describes. Leaving a round is not itself permission to run the reset script.

The `systemctl stop tos-testnet-elections` step in the host move below belongs
to that procedure only, where the new host takes over the recovery.

### Move a validator to a new host

Move the **seat**, not the identity: the new host gets a new consensus key and a
new operator wallet, and the coordinator points the pool's validator role at the
new wallet. The pool, the validator id and the principal stay as they are. No
key, seed, vault or database leaves the old host, and the new key has never
signed, so the two hosts can never sign as one validator.

Do **not** copy `/var/lib/tos/validator`, `/var/lib/tos-ctl` or
`/etc/tos/tosctl.env` to the new host. A copied signing ledger is detected and
distrusted, and its safety depends on the old host never starting again; the
tos repository's `doc/signing-decision-log.md` forbids copying it between hosts.

1. **Sit out one election.** Before the next window opens, on the old host stop
   only the election task, and tell the coordinator:

   ```bash
   sudo systemctl stop tos-testnet-elections
   ```

   Leave the validator running. A validator leaves the set only at the first
   term whose election it did not stake in, so it keeps its current duties until
   that term begins. Its stakes stay at the Elector for the pool, with no
   deadline, and are recovered later.
2. **Prepare the new host** as for any validator: §2 (requirements, the UDP
   buffer step, preflight with the UDP probe) and §3 (the pinned build), then
   `install-node.sh prepare --role validator`, which generates its consensus
   key, and `init-operator.sh --name <NODE_NAME> --wallet-only`, which creates
   its operator wallet. Send the coordinator the new wallet's address and the
   new key's public `key_id`.
3. **After the term that still lists you has ended**, the coordinator, outside an
   election window, points the pool's validator role at the new wallet
   (CEREMONY.md, `change-validator`, dry run first; its coordinator tools then
   use the new wallet), and tops the new wallet up with fee money
   ([top-up](CEREMONY.md#topping-up-an-operator-wallet)). The top-up can follow
   `change-validator` at once: the new wallet does not have to be activated
   first. It keeps the money as an undeployed address and activates itself from
   it in step 5, so you do not send fee money from the old wallet. The amount is
   limited by what the pool's owner wallet must keep (a withdrawal message and
   its fee); if the owner holds too little, the coordinator first withdraws
   rewards from the pool. From then on only the new host can stake or recover
   for the pool. Stop the old node now; it has no duty left:

   ```bash
   sudo systemctl stop tos-testnet-validator
   ```
4. **Activate the new host** with the pool as its validator id, without
   `--genesis-ceremony` (the new key has never signed). Set `GLOBAL_CONFIG`,
   `CONFIG_SHA256` and `VALIDATOR_ID` first, as in
   [§5](#5-activate-and-verify-custody-and-synchronization); the validator id
   is unchanged, the pool's:

   ```bash
   sudo /opt/tos-testnet/scripts/install-node.sh activate --role validator \
     --global-config "$GLOBAL_CONFIG" --sha256 "$CONFIG_SHA256" --validator-id "$VALIDATOR_ID"
   ```

   Wait until it is in sync (§5): the custody line names the pool and the
   new key.
5. **Onboard with `--moved`**, after your last stake has unfrozen (its term's end
   plus `stake_held_for`):

   ```bash
   sudo python3 /opt/tos-testnet/scripts/tos-operator.py onboard --moved --name <NODE_NAME> \
     --pool=<POOL_ADDRESS> --owner=<POOL_OWNER_ADDRESS> --out /tmp/onboard-<NODE_NAME>.json
   ```

   If the new wallet is not active yet, `onboard` activates it from its own
   balance (the top-up of step 3) and refuses while it holds less than the
   activation fee.

   `--moved` counts what the Elector holds ready for the pool
   (`compute_returned_stake`) toward its stake. It refuses, changing nothing,
   while a stake is still frozen. The election task recovers that credit at
   the next window, then stakes from the new host with the new key.

   `--moved` also registers the pool in tosctl **by its address alone**
   (`config pool add --address`, without `--owner`). A pool's address is derived
   from its owner and the operator wallet it was deployed for, here the old
   host's. Given address and owner, tosctl recomputes the address with this
   host's wallet, finds another one and refuses to open the pool (`calculated
   pool address does not match the defined address`); given the address only, it
   uses it as written. In place of that check, `onboard` itself reads the pool
   on this node before it changes the pool entry or the binding (only the
   idempotent `init-operator.sh` runs earlier) and refuses unless the account is
   active, runs the pinned single-nominator code, and names `--owner` as its
   owner and this host's operator wallet as its validator role. A validator-role
   refusal means the coordinator's `change-validator` has not settled or named
   another wallet.

   If the node already has a direct wallet binding, use a tosctl build
   listing `config bind attach-pool`. Disable future bids, finish all duties
   and recoveries and verify the receipts before stopping the elections
   service. Keep node control and RPC online. Onboarding checks the existing
   wallet's chain obligations before saving the pool and binding together.
   A refusal leaves the registration unchanged. An identical pool entry
   from an interrupted attempt is reusable. Older tools can still onboard
   fresh nodes but cannot perform this checked conversion.

   **Only if an earlier run of `onboard --moved` on this host stopped with the
   message below; otherwise skip this paragraph.** An earlier version of the script registered a moved pool with its owner and
   then stopped at `enable-elections: the election task did not report a pool or
   an election within 60 s`. Run the same command again with the current
   scripts. When tosctl lists `config pool repair-moved`, the script removes
   only the local deployment owner hint after verifying the on-chain roles
   and code. It preserves the pool address, binding and election setting.
   A refusal stops the repair. Only older tools without this command use
   `config bind rm` and `config pool rm` to recreate the registration by
   address. Both paths require exactly
   the entry the earlier version wrote, with the binding idle and the election
   task confirmed stopped (`inactive` or `failed`). Neither path changes a
   wallet or key. A task in automatic restart is still activating. Stop it
   first (`sudo systemctl stop tos-testnet-elections`) and rerun. The two
   conditions are separate. tosctl refuses to delete a binding whose
   staking-lifecycle status is not idle; it keeps that status in its
   configuration from set membership, participation and stake to recover, so a
   stopped task does not make it idle and a running one does not make it
   non-idle. The script then reports the refusal and changes nothing.

   A new binding is disabled until `enable-elections.sh` enables it. The script
   enables a fresh binding in the same run. If a previous run left a disabled
   binding, confirm the handover and repeat `onboard --moved` with
   `--reenable-elections` only when ready to bid. A stopped seat must stay
   disabled until that decision.
6. **Retire the old host** only after the coordinator confirms the recovery and
   the new host's stake. Until then keep it stopped, with its database and keys
   in place. Fee money left in the old operator wallet is yours to move to the new
   one before you retire the host (`tosctl config wallet send`).

### After the last term: retire the host

**Ended-epoch retirement/reset**, only on explicit approval: follow
[CEREMONY §9](CEREMONY.md#9-resetting-the-testnet). The coordinator confirms the
installed old zero-state root, arranges evidence archive collection and fresh
identities for the next epoch. `retire-host.sh` has no dry run: it archives first,
stops/deletes node and operator state, and retains the cross-epoch alert peer.
A nonzero exit means stop and investigate; never remove data by hand.

The approval is the coordinator's, and it is given per host. Epoch 10
ends on 2026-12-28 00:00 UTC (the December 5 round ended on 2026-12-19 00:00 UTC); the sequence from there is:

1. **Send your last term report** and any unresolved items.
2. **Stop new staking when the coordinator says so**, and keep both services
   running, as [Stop staking and leave](#stop-staking-and-leave-at-the-end-of-a-round)
   describes.
3. **Wait for the coordinator's message to your host** that your pool is in no
   current or pending set and that every held stake is back in the pool, and
   that you may retire. That message is the approval; an announcement that the
   round has ended is not. It also gives the ended epoch's zero-state root
   hash.
4. **Compare the root hash** with the one your host runs. This prints it, in
   base64, from the installed global config:

   ```bash
   python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["validator"]["zero_state"]["root_hash"])' /etc/tos/global-config.json
   ```

   If it differs from the coordinator's value, stop and ask: the script
   refuses a mismatch anyway.
5. **Run the script**, as root, with that value:

   ```bash
   sudo /opt/tos-testnet/scripts/retire-host.sh --confirm-zerostate <ROOT_HASH_BASE64>
   ```

   It takes this one option and nothing else. It needs free space for the
   archive: the size of `/var/log/tos` plus 1 GiB. In order, it writes the
   evidence archive, stops and disables every testnet unit, and only then
   deletes the node database with the consensus seed and keys, the node logs,
   the installed global config, the operator tool's vault with
   `/etc/tos/tosctl.env`, and the user `tos-ctl`. If the archive cannot be
   written or read back, or a unit does not stop, it exits before deleting
   anything and says so. The last lines name the archive and the next step.
6. **Keep the evidence archive**,
   `/var/lib/tos-retired/<first 16 hex digits of the root hash>/<host name>-<UTC time>.tar.gz`
   with its `.sha256`, for 7 days in case the coordinator asks for it, then
   delete it. It holds logs, unit journals, kernel logs, the retired global
   config and `BUILD-INFO`, and no database and no key. Its file name carries
   your host name and it holds the node's logs, so send it only privately. The
   coordinator does not fetch it from your host.

What is left on the host afterwards: the installed binaries,
`/var/lib/tos-build`, the time setup, the user `tos` and the operations
bundle. Nothing else of the round survives, and nothing of it may be reused:
a later round starts again from the clock check of §2 with a new consensus
key, a new operator wallet and that round's pinned commits. Whether to keep
the VPS between rounds is your decision; the repository sets no rule. Final
feedback is welcome, and it is not a condition of the reward
([final rule](../testnet/REWARD-ACCEPTANCE-20261221.md#final-rule-2026-12-24)).

Report sanitized UTC times, revision, public identity, service state, operation
IDs/transaction hashes, checks and refusals to the coordinator. No seed, token,
wallet secret or environment dump belongs in an incident report.

## 10. Run the public RPC role

**Not needed for a validator seat.** This section is for a full node host
that serves the public wallet JSON-RPC.

The `rpc` role serves the public wallet JSON-RPC from the standalone services
`tos-wallet-index` and `tos-rpc`, outside every validator process. It is a
**full node host**: the index reads the full node's database on the same host
and `tos-rpc` reaches the index only over loopback, so all three processes run
there. See the pinned tos checkout's `doc/standalone-wallet-services.md` and
`doc/FullNode.md` for what the services do.

| Unit | Account | Listens | Reads | Writes |
| --- | --- | --- | --- | --- |
| `tos-testnet-fullnode` | `tos` | ADNL/QUIC, lite server 30003/tcp, operator JSON-RPC `127.0.0.1:8081` | | `/var/lib/tos/fullnode` |
| `tos-testnet-wallet-index` | `tos` | `127.0.0.1:8083` (tos-rpc only) | `/var/lib/tos/fullnode`, read-only in its mount namespace | `/var/lib/tos-wallet-index` only |
| `tos-testnet-rpc` | `tos-rpc` | `127.0.0.1:8080` (the operator's TLS proxy only) | `/etc/tos/rpc-liteservers.json` | nothing |

The index runs as `tos` because the node database is owner-only; its unit
mounts that database read-only (`ReadOnlyPaths=`) and gives it a separate
`StateDirectory=` that does not overlap it, as the tos document requires. It
listens on 8083, not its default 8081, which the full node's operator JSON-RPC
holds. `tos-rpc` runs as its own non-login account, cannot see
`/var/lib/tos` or the index data, and trusts one liteserver: the full node's own
lite server on `127.0.0.1:30003` (`rpc-liteservers.json` is the published global
config with that entry, written by `install-node.sh activate --role rpc`).
The services follow explicit maintenance stop/start/restart of the full node
(and `tos-rpc` of the index): `PartOf=` carries a stop or restart of the node to
the index and of the index to `tos-rpc`, and `activate --role rpc` enables the
index as wanted by the node and `tos-rpc` as wanted by the index, so starting the
node starts the index and then `tos-rpc` (`After=` orders them). These
directives do not propagate a crash, and `After=` does not require a backend to
have started successfully: after a node crash the index pauses at its cursor and
`tos-rpc` reports backend errors per request. A start of the index while the
node is not active, or of `tos-rpc` while the index is not active, is skipped
(`ExecCondition=`): the unit stays inactive, not failed, and is not retried;
nothing in these units starts a node stopped for maintenance. The lifecycle was
checked with a real systemd 249 user manager
([check-rpc-units-lifecycle.sh](tests/check-rpc-units-lifecycle.sh));
**outstanding:** repeat that check on a systemd 255 / Ubuntu 24.04 host before
rollout.

**Prerequisites:** a tos commit that has the `services/` targets (`tos-rpc` and
`tos-wallet-index`); full-node preflight floors plus the index's memory and disk
(it holds its own RocksDB index; monitor resident memory, cursor lag and disk).
The index replays from masterchain block 1, so the full node must hold the
complete block archive from block 1: activate it with `--genesis` before or at
the epoch start. The supplied full-node template keeps the archive for 30 days
(`--archive-ttl 2592000`, as upstream mytonctrl's liteserver mode): an index started, or rebuilt, after the oldest blocks
were pruned pauses at its cursor and never catches up. Start the index while the
whole archive is still on the host; a longer retention is a reviewed template
change, not a host edit.

With approval, on the rpc host, in this order. Both preparations come before
the full node's activation: `prepare` (like `binaries`) refuses while the full
node, or any other node or rpc service on the host, is active. Both activations
come after them, the full node's first.

<!-- ops/tests/test_rpc_role.py runs this block's install-node.sh lines, in
     this order, on a fake host; keep them runnable. -->
```bash
TOS_COMMIT='<FULL_40_CHARACTER_COMMIT>'
sudo /opt/tos-testnet/scripts/build-node-binaries.sh --rev "$TOS_COMMIT" --role rpc
REL=/var/lib/tos-build/release-$TOS_COMMIT
sudo /opt/tos-testnet/scripts/install-node.sh prepare --role fullnode \
  --public-ip <PUBLIC_IPV4> --release "$REL" --rev "$TOS_COMMIT"
sudo /opt/tos-testnet/scripts/install-node.sh prepare --role rpc
sudo /opt/tos-testnet/scripts/install-node.sh activate --role fullnode \
  --global-config <GLOBAL_CONFIG_JSON> --sha256 <PUBLISHED_SHA256> --genesis <PUBLISHED_GENESIS_DIRECTORY>
sudo /opt/tos-testnet/scripts/install-node.sh activate --role rpc \
  --global-config <GLOBAL_CONFIG_JSON> --sha256 <PUBLISHED_SHA256>
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8083/readyz   # 200 once replay caught up
```

To add the rpc role to a full node that already runs, build `--role rpc` at the
node's commit, `systemctl stop tos-testnet-fullnode`, run
`prepare --role rpc --release "$REL" --rev "$TOS_COMMIT"`,
`systemctl start tos-testnet-fullnode`, then `activate --role rpc` as above.

An rpc release carries the full node's binaries and both services from one
build, so the index always runs the source node's version. `prepare` and
`binaries --role rpc` refuse a release that lacks either service, and
`activate --role rpc` refuses unless both services and the full node's binaries
are installed, the full node runs on the same global config and the tos-rpc
account exists. Production takes the same set from the tos GitHub release with
`fetch-release.py --role rpc`; that requires the release to include
`tos-rpc-linux-<arch>` and `tos-wallet-index-linux-<arch>` in its node build
artifact and build record.

**Exposure.** Only `tos-rpc` is published, through the operator's TLS reverse
proxy on this host, which forwards to `127.0.0.1:8080` and replaces any
client-supplied identity headers. The host firewall opens the proxy's port and
nothing for 8080, 8081 or 8083 (see the rpc block in
[tos-testnet.nft](firewall/testnet/tos-testnet.nft)). The index endpoint and the full
node's operator RPC are never proxy routes. For per-client attribution behind
the proxy, set in the root-owned `/etc/tos/tos-rpc.env`:

```
TOS_RPC_OPTIONS=--trust-proxy-headers --trusted-proxy 127.0.0.1
```

**Read-only by default.** The unit passes `--readonly` unless
`/etc/tos/tos-rpc.env` sets `TOS_RPC_MODE` explicitly. Submissions go to the
full node's operator RPC and require it to run with
`--json-rpc-trust-proxy-headers`, which the supplied full-node template does not
set: enabling writes needs that reviewed template change first, then
`TOS_RPC_MODE=--submission-address 127.0.0.1:8081` and a restart of
`tos-testnet-rpc`. `tos-rpc` refuses (exit 2) a write mode without a loopback
submission backend; do not work around it.

**Upgrade** with the [maintenance procedure](#8-upgrade-rollback-and-key-rotation):
build `--role rpc`, `systemctl stop tos-testnet-fullnode` (which stops the index
and `tos-rpc` with it; check all three are inactive, since `binaries` refuses
while any runs), install with `binaries --role rpc`, then
`systemctl start tos-testnet-fullnode`, which starts the index and `tos-rpc`
after it. **Rebuild the index** only with the index stopped
(`systemctl stop tos-testnet-wallet-index` stops `tos-rpc` too): move
`/var/lib/tos-wallet-index` aside (keep it until the new index is ready), start
the index (it starts `tos-rpc`) and wait for `/readyz`. Never delete or overwrite the node database
for an index problem. `retire-host.sh` stops both services and deletes the
index data and `rpc-liteservers.json` with the retired epoch.
