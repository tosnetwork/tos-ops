> Historical archive. Use commands and paths at the revisions specified in this document.

# Coordination packet · Epoch 10, December 21, 2026 public testnet

The coordinator's template for the packet of the Epoch 10 round, which the [invitation](ANNOUNCEMENT-20261221.md) describes, and for the published seat list. Copy it outside the repository, fill in every `<...>` field, and send the same packet to every seated operator. It is derived from the packet of the December 5 round ([COORDINATION-PACKET-20261205.md](COORDINATION-PACKET-20261205.md)), which stays as that round's record; the application package and the standby mechanism it describes are not used in Epoch 10.

All times are UTC, with JST (UTC+9) in brackets. The invitation, the [operator guide](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md), the [reward terms](VALIDATOR-REWARD-TERMS.md) and the [reward acceptance rules](REWARD-ACCEPTANCE-20261221.md) on `main` stay authoritative; the packet adds the values that were open until applications closed.

## 1. Seat selection (coordinator, December 19)

The published seat list replaces individual seat confirmations. One seat per operator. This round has no standby seats (S = 0), waiting list or replacement queue. E is fixed on December 20 from the accepted bundles. The elected set has N = 1 + E validators; the profile's capacity is 20 external validators (`elections.max_external_validators`, under the 21-validator limit).

**Where the coordinator commands run.** Every `testnet-coordinator.py` and `testnet-elections.py` step in this packet (`roster`, `reference`, `intake`, `plan`, `manifest`, `genesis`) runs on the coordinator's machine with the tos Python environment: `"$TOS_ROOT/.venv/bin/python" testnet/scripts/testnet-coordinator.py ...`, `TOS_ROOT` set to a built tos checkout (it imports `pytosiq_core` and uses fift). On a plain Ubuntu host, such as an operator's validator or a team node, these steps stop with `ModuleNotFoundError`. Operators only ever run `testnet-operator.py bundle`, `preflight.py` and `check-clock.py`, which need the system `python3`.

### 1.1 Applications by direct message

Epoch 10 takes applications by Discord direct message until **2026-12-19 00:00 UTC** ([APPLY.md](APPLY.md)); there is no application package. An application counts from the operator's **complete application**: the message that includes the requested details (operator label, individual or organization, the server and its hardware, the public IPv4 answer). An earlier question or partial message is not an application, and its time does not count.

1. Put the complete applications in a CSV outside the repository, one row each, with the columns `seat-selection.py` documents (name, application time with its UTC offset, OS, architecture, vCPUs, RAM, OS-visible memory if stated, disk type, free disk, public IPv4, SHA-256 acceleration, independence, duplicate). `registered_at` is the time the complete application reached the coordinator (its Discord message time). If one operator sent several complete applications, give each its own row and link them with `duplicate_of`: the script judges the **latest complete application before the deadline**, ranked by its own time, and lists the others as not eligible. Mark `independent=no` for the team's own members, contractors and nodes.
   The worksheet fails a row whose OS, architecture or free disk is empty. An applicant who did not state one of them is asked for it before the worksheet runs; a missing answer is not a refusal by itself. The bundle preflight later measures all three on the host.
2. Run the worksheet, keeping its output outside the repository too (it holds personal data):

   ```bash
   python3 testnet/scripts/seat-selection.py <APPLICANTS.csv> --deadline 2026-12-19T00:00:00Z \
     --out <RESULT.json>
   ```

   It prints the selected seats, the ineligible applicants with every failed item, its recruitment gate and E with its disk floor. The gate it reports (at least five distinct independent external applicants who qualify) is the condition the December 5 invitation set; the Epoch 10 invitation sets none, so an exit status 1 from the gate is reported to the team and does not by itself stop the round.
3. Create one pool owner per seat (the roster):

   ```bash
   python3 testnet/scripts/testnet-coordinator.py roster --seats <RESULT.json> --out <SELECTION_DIR>/roster.json \
     --names <SELECTION_DIR>/names.json --labels <SELECTION_DIR>/labels.json \
     --ceremony ./ceremony --tos-root "$TOS_ROOT" --fift "$TOS_ROOT/build/crypto/fift"
   ```

   **Node names.** An operator who took part in the December 5 round keeps the node name of that round; a new operator gets the next free name from `ext-21`. A name whose operator did not apply stays unused. Only the name is kept: keys, wallets, vault, pool and node database are all new (section 4). `names.json` maps every seated applicant's worksheet name to its node name, and `labels.json` maps it to the operator label the applicant gave (a returning operator's label of the December 5 round unless they asked for another); both are JSON objects, written by hand from the application record and kept with the worksheet, outside the repository. The command refuses a missing, unknown, malformed or repeated node name.

   `roster.json` holds, per seat, the node name `ext-NN`, the applicant's operator label, the `public_ipv4` answer and the pool owner address. Intake uses the roster's `public_ipv4` answer: a forwarding seat must submit exactly one PASS for each of `udp:30001` and `udp:31001`. The operator runs the listener and sends probes from another machine with a public IPv4, at the same preparation commit ([OPERATOR.md, the UDP step](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#2-host-requirements-clock-and-preflight)); the coordinator does not probe for them. Never fill the answer from a submitted bundle.
4. Write the public seat list from the roster and commit it:

   ```bash
   python3 testnet/scripts/testnet-coordinator.py seat-list --roster <SELECTION_DIR>/roster.json \
     --out testnet/network/seats-20261221.json --selected-utc 2026-12-19 \
     --note "Published seats of the December 21, 2026 public testnet (Epoch 10). Find your entry by the operator label you applied with. Public values only."
   ```

   It copies the node name, the operator label and the pool owner address of every seat and nothing else; read the file once before committing to confirm no applicant name, address or contact is in it. The commits to build and the deadlines are in the setup instructions, not in this file.
5. Publish the seat list, `network/seats-20261221.json`, and send the setup instructions with this packet's sections 3.1 and 3.2. Do not send individual seat-confirmation requests or treat a missing reply as a vacancy.

The public pool owner address in the published seat list lets each seated operator derive their own staking pool on their host; the owner's key stays in `ceremony/secret/`.

The hardware items are the invitation's recruitment requirement: 6 vCPUs or more; 12 GB RAM or more, at least 11 GiB OS-visible; an NVMe disk with at least 160 GiB free; a public IPv4 address or approved UDP forwarding; hardware SHA-256 acceleration; Linux on x86-64. The supported OS is Ubuntu 24.04 or 26.04 LTS. Items an applicant did not state are confirmed by the preflight in the bundle, and failing it loses the seat. The preflight checks the SHA-256 acceleration itself: its `sha256` line fails a validator host whose CPU flags lack it (not waivable), and its `sha256-backend` line, once the node is built, checks that the built node selects the hardware backend; before the build that line is a WARN, "not yet verifiable, re-run after build".

### 1.2 General standby mechanism (not used in this round)

Epoch 10 has S = 0 and no overflow or waiting list. The general mechanism for a round that allocates standbys is described in [the December 5 packet, section 1.1a](COORDINATION-PACKET-20261205.md#11a-general-standby-mechanism-not-used-this-campaign), CEREMONY "Vacancy and promotion" and OPERATOR.md "Standby seats".

## 2. Disk floor for the actual set size

The 160 GiB floor in `network/profile.json` (`host_requirements`, retention note) also covers a full set: both N = 20 and the capacity N = 21 require 14 signatures. The packet's floor is set from the registered set, N = 1 + E, the team's one validator and E external ones ([CEREMONY.md](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/CEREMONY.md), "Stake, weight and funding"). Never set it below what this arithmetic gives.

Each finality certificate and each masterchain block proof carries k = ceil(2N/3) ML-DSA-44 signatures of 2,420 bytes. The two signature-dependent rates are scaled linearly in k between the measured 4-validator values (k = 3) and the full-set estimate (k = 14):

```text
k            = ceil(2N / 3)
consensus(k) = 0.70 + 2.10 x (k - 3) / 11    GB/h   consensus data and states (2.8 at k = 14)
archive(k)   = 0.25 + 0.20 x (k - 3) / 11    GB/h   archive slices            (0.45 at k = 14)
size_GB      = 30 h x consensus(k) + 54 h x archive(k) + 8 GB (two 4 h load windows) + 12 GB (base)
floor_GiB    = ceil10( size_GB x 1.15 x 10^9 / 2^30 + 20 )
```

- 30 h and 54 h are how long consensus data and states, and archive slices, are held (`retention` note).
- 0.70 GB/h at k = 3 is the measured 0.56–0.62 GB/h of consensus data with 4–5 validators, plus states. 0.25 GB/h is the measured archive rate with 4 validators. 2.8 and 0.45 GB/h are the profile's 14-signature estimates, also applicable at N = 20.
- 1.15 is the 15 % headroom for the estimate. 20 GiB is the level at which operators and the load guard stop. `ceil10` rounds up to the next 10 GiB.
- At N = 20 this reproduces the profile's basis: 84 + 24 + 8 + 12 = 128 GB, 137 GiB with headroom, 157 GiB with the stop level, floor 160 GiB.

| E | N | k | size (GB) | need (GiB) | floor (GiB free) |
| --- | --- | --- | --- | --- | --- |
| 5 | 6 | 4 | 61.2 | 85.6 | 90 |
| 6–8 | 7–9 | 5–6 | 67.9–74.6 | 92.7–99.9 | 100 |
| 9 | 10 | 7 | 81.3 | 107.1 | 110 |
| 10–11 | 11–12 | 8 | 88.0 | 114.3 | 120 |
| 12–14 | 13–15 | 9–10 | 94.8–101.5 | 121.5–128.7 | 130 |
| 15 | 16 | 11 | 108.2 | 135.9 | 140 |
| 16–17 | 17–18 | 12 | 114.9 | 143.0 | 150 |
| 18–19 | 19–20 | 13–14 | 121.6–128.3 | 150.2–157.4 | 160 |

`seat-selection.py` prints the floor for its E with the same formula. Seat selection uses the announced 160 GiB whatever E is (team decision, 2026-11-29, kept for Epoch 10). The packet floor is what the preflight checks: set `host_requirements.roles.validator.min_disk_free_gib` to it in the profile change of section 5. The CEREMONY.md section 8 measurement in the first 48 h can raise it.

## 3. The packet

Send this, filled in, to every seated operator by the time in section 3.4. Send the global config checksum separately as section 3.3 describes.

The packet names two tos-ops revisions, because the profile depends on E, and E is fixed only when the bundles close (Dec 20 12:00):

- The **preparation revision** is named in the setup instructions, sent after applications close on Dec 19. Operators install it and use it to build, run the preflight, create the operator wallet and make the bundle (which creates `record.json`). Its validator disk floor is the full-set 160 GiB.
- The **final ceremony revision** goes out on Dec 20 between 12:00 and 18:00 with the genesis files (section 3.3). It adds the section 5 profile change. Operators update to it before activation (section 3.5, step 7).

The final ceremony revision differs from the preparation revision only in `testnet/network/profile.json` (and in Markdown, if documentation changed). It sets the E values, the disk floor for N, and the genesis time. The `tos` commit is the same in both, so the binaries and `tosctl` are not rebuilt. Any other changed path is refused by `bundle --final`; describing extra files in a message cannot waive that guard. Build the final revision on the preparation revision, not on current main.

### 3.1 Network and pinned commits

| Field | Value | Constraint |
| --- | --- | --- |
| Network, epoch | `tos-public-testnet`, campaign epoch `10` | The next epoch after epoch 9 |
| Global id | 2 | `network/profile.json` |
| Global version | 17 at genesis | `genesis.global_version`; consensus signatures ML-DSA-44 (`genesis.pq_consensus_suites` 1), basechain gas credit 32,000 (`genesis.basechain_gas_credit`) |
| AUTH network tag | rule `TOS-AUTH-NETWORK-TAG-v1;network=tos-public-testnet;global_id=2;epoch=10`, value `39b4481b190549fc6f9f83f37ca3a8590e35b6af8a877dc0880754ae7640bee3` | Recompute with `testnet_lib.derive_auth_network_tag` |
| `tos` commit | `36126bf18bffe93ff892749833298bb172984bf2` | Build node binaries and tosctl from this pinned source commit; do not substitute a moving main or an older release artifact. |
| `tos-ops` preparation revision | `<40-character commit>`, as in the setup instructions | Fixed preparation base: one genesis validator, equal stakes. |
| `tos-ops` final ceremony revision (Dec 20, 12:00–18:00) | `<40-character commit>`, with the SHA-256 of its `testnet/network/profile.json` | A branch from the exact preparation revision, plus Markdown corrections and the December 20 profile commit. It differs from the preparation revision only in `testnet/network/profile.json` and Markdown; verify the actual artifact commit, not a PR merge commit with unrelated changes. |

| Release | Source build of the pinned `tos` commit above | Compare release checksums for the same OS and architecture; confirm the arm64 build with the coordinator before preparing an arm64 host. |
| Disk floor | Preparation: 160 GiB free (also covers a full set). Final: `<floor>` GiB free for N = `<1 + E>` | Section 2. The final floor is never above 160 GiB, so a host that passed the preflight on the preparation revision still meets it. |
| Your node name and operator label | `<node name>`, `<operator label>` | Unique per operator |
| Coordinator contact | `<handle>` | One named person, plus the official channel for urgent problems |

### 3.2 Launch time and the first election (T = 2026-12-21 00:00:00 UTC)

For N = 1 + E equal-weight validators, ceil(2N/3) must be online; for example,
at N = 20, 14 online are needed and 7 offline halt the chain. In the 2026-12-03 local PQ
rehearsal, an 18-minute halt within one term resumed automatically 234 seconds
after the offline validators returned, with no manual step. A halt spanning an
election window or term end remains exception X5: a coordinator decision within
12 hours whether to restart from a new genesis ([CEREMONY.md](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/CEREMONY.md#liveness-what-keeps-blocks-final)).

T is the genesis time (`--epoch` of `testnet-coordinator.py genesis`). With the profile's 24 h schedule (ConfigParam 15: 86400 / 43200 / 7200 / 21600, initial set 86400 s):

| Event | Offset | Time |
| --- | --- | --- |
| Genesis, the team's one validator produces blocks | T | 2026-12-21 00:00 (09:00 JST) |
| Activation deadline for external validators | T + 6 h | 2026-12-21 06:00 (15:00 JST) |
| First election opens | T + 12 h | 2026-12-21 12:00 (21:00 JST) |
| Onboarding summary due | T + 20 h | 2026-12-21 20:00 (12-22 05:00 JST) |
| First election closes; result key block | T + 22 h | 2026-12-21 22:00 (12-22 07:00 JST) |
| Second units sent to every pool (coordinator, `second-unit`) | T + 22 h to T + 36 h | 2026-12-21 22:00 to 2026-12-22 12:00 |
| Term 1 takes office | T + 24 h | 2026-12-22 00:00 (09:00 JST) |
| Term-1 stake recoverable | T + 54 h | 2026-12-23 06:00 (15:00 JST) |
| Term 6 takes office | T + 6 × 24 h | 2026-12-27 00:00 (09:00 JST) |
| End of the test (7 days) | T + 7 × 24 h | 2026-12-28 00:00 (09:00 JST) |

Every later election k (for term k, starting at S = T + 24 h × k) opens at S − 12 h, closes at S − 2 h, and its stake is recoverable at S + 30 h. At the end of the test the election service would keep staking, and each new stake renews the validator's duties. So the coordinator tells each operator when to stop new staking, following the leaving procedure in [OPERATOR.md §9](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#9-incidents-leaving-and-retirement). The validator keeps signing through its current and pending duties until the coordinator confirms that none remain and the held stakes are recovered ([reward acceptance rules](REWARD-ACCEPTANCE-20261221.md), R8).

Why 00:00 UTC: the first election window (12:00–22:00 UTC) covers the afternoon and evening in Europe and Africa, the daytime in the Americas and the evening and early morning in Asia, and the handover at 09:00 JST falls in the coordinator's working day.

### 3.3 Global config and checksum delivery

1. After genesis (section 5), the coordinator publishes the public genesis files: `global-config.json`, the zero state, `genesis.json` and `genesis-records.json`, as one archive at `<URL>`.
2. The coordinator sends, **over a second channel** separate from the one carrying the files, the SHA-256 of `global-config.json`, the zero state's root and file hashes, the final ceremony revision and the SHA-256 of its `testnet/network/profile.json`:
   - in the official channel's announcement post, from the coordinator's account; **and**
   - in a direct message to each operator from their coordinator.
3. The operator checks that the two copies match each other and the downloaded file (`sha256sum global-config.json`), updates to the final ceremony revision (section 3.5, step 7), then activates with `install-node.sh activate --sha256 <PUBLISHED_SHA256>` ([OPERATOR.md](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md), section 5). The installer refuses any other digest. A mismatch means stop and tell the coordinator; do not activate.

### 3.4 Day-by-day schedule, December 19–21

| Day (UTC) | Coordinator | Operator |
| --- | --- | --- |
| Dec 19 (Sat) | 00:00: applications close. Seat selection and roster (section 1.1); publish the seat list and send the setup instructions with sections 3.1 and 3.2. Start the reference builds on both team hosts (section 5, step 5). From about 12:35: per-host approvals to clear hosts of the previous round | Use the published seat list. A returning operator clears the previous round's host only after the approval for that host. Prepare the VPS (OS, disk, firewalls), install the preparation revision, build, prepare, create the operator wallet; forwarding applicants prove UDP ingress from another public-IPv4 machine |
| Dec 20 (Sun) | From the first bundle on, run `intake` (section 5, step 0) after each arrival and send each failing operator its ready-made reply; at 12:00: final `intake --register`, confirm E, run `plan --intake`, and add the reviewed profile commit on the final branch from the preparation revision (section 5); `manifest --intake`, genesis and global config; between 12:00 and 18:00 (21:00 to 12-21 03:00 JST): publish the genesis files and send the checksums and the final ceremony revision (section 3.3); `intake --final` as the final bundles arrive | By 06:00 (15:00 JST): send **one file**, `bundle-<node>.tar` (`testnet-operator.py bundle`, [OPERATOR.md](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#the-one-file-submission)). If the coordinator replies, fix and resend by 12:00 (21:00 JST). After the genesis files arrive: verify the checksums; update to the final ceremony revision (section 3.5, step 7); by 22:00 (12-21 07:00 JST) send `bundle-<node>-final.tar` (`bundle --final`); prepare activation |
| Dec 21 (Mon) | T = 00:00: genesis; fund operator wallets and seat pools with one stake each; no standby allocations; check each operator's onboarding on chain; 2 h before each election closes, `participants` (section 5 step 6): record absent seats and exceptions, contact the operator, and preserve the pool principal; a missed election does not vacate a seat and `vacate` is not run in this round; once election 1's result is final, the second units (`second-unit`, every seat pool, by T + 36 h: time-critical, a seat pool without it misses election 2) | Activate by T + 6 h; confirm synchronization; run `testnet-operator.py onboard` when the pool and owner addresses arrive; send the onboarding summary by T + 20 h |

No individual seat-confirmation deadline applies: the seat list is published.
A bundle still not accepted by December 20 12:00 UTC is not counted in E. There
is no standby or waiting list to refill an absent seat. Confirm E from
`intake.json` before building the manifest; after genesis admission still
requires the pool in `genesis-records.json`.

### 3.5 Operator steps and deadlines

Before December 21 you submit **one bundle** (Dec 20, 06:00), then the final bundle (Dec 20, 22:00), each by pull request to [testnet-reports](https://github.com/tosnetwork/testnet-reports#epoch-10-registration-bundles) as `epoch10/<node>/bundle-<node>.tar` (`-final.tar`), from the GitHub account on record for your seat. A submitted bundle is public; it holds your host's public IPv4 address and no secret. The published seat list replaces individual seat confirmations. Everything else is done on your host.

| # | Step | Guide | Deadline |
| --- | --- | --- | --- |
| 1 | Find your node name, operator label and public pool owner address on the published seat list; no individual confirmation reply | Section 4 | Before the bundle |
| 2 | Ubuntu 24.04/26.04 LTS, disk at the packet floor, inbound UDP 30001 and 31001 open in the provider and host firewalls, TCP 30002 closed | [Invitation](ANNOUNCEMENT-20261221.md#register-and-prepare-your-vps), [OPERATOR.md §2](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#2-host-requirements-clock-and-preflight) | Before the bundle |
| 3 | Install the tos-ops bundle at the preparation revision; NTP (`check-clock.py` prints `clock ok:`) | OPERATOR.md §2 | Before the bundle |
| 4 | Build the pinned `tos` commit and `tosctl`, `install-node.sh prepare`, operator wallet (`init-operator.sh --wallet-only`); keep `/var/lib/tos-build` until the coordinator accepts the bundle | [OPERATOR.md §3–§4](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#3-build-the-pinned-binaries-and-prepare) | Before the bundle |
| 5 | **Send one file**: run the post-build preflight and the clock check, then `testnet-operator.py bundle` (it derives your pool from the pool owner address in the published seat list, builds `record.json` and packs the checksums); submit `bundle-<node>.tar` by pull request, its sha256 in the description | [OPERATOR.md](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#the-one-file-submission) | Dec 20 06:00 |
| 6 | Verify the global config checksum from both channels | Section 3.3 | Before activation |
| 7 | Update the bundle to the final ceremony revision and verify it (below). Do not rebuild. Send `bundle-<node>-final.tar` (`bundle --final`), which repeats these checks | Section 3, below | Dec 20 22:00; at the latest before activation (T + 6 h) |
| 8 | Activate; confirm the custody line names your pool and the head advances | [OPERATOR.md §5](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#5-activate-and-verify-custody-and-synchronization) | T + 6 h |
| 9 | Run `testnet-operator.py onboard`; send the summary | [OPERATOR.md §6](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#6-onboard-for-elections) | T + 20 h |
| 10 | Confirm stake acceptance and, at T + 24 h, active-set membership; send the first cycle report | [Test plan](ANNOUNCEMENT-20261221.md#test-plan-for-each-election-cycle) | Within 24 h of the end of term 1 |

**What the bundle holds, in plain words.** The first bundle holds: a manifest (your node name and label, the network, the tos commit and each file's SHA-256); your post-build preflight report (pass or fail per check, CPU flags, memory, free disk in GiB, your public IPv4); the clock line; the release `SHA256SUMS`, `BUILD-INFO` and `TOSCTL-BUILD-INFO`; your operator wallet's **public** address; your pool and the public inputs it was derived from; and `record.json` (your public consensus key, ADNL id and public IPv4:port). The final bundle holds the manifest, the wallet address and the revision and checksum checks. **Never collected:** no mnemonic or seed phrase, no private key, no consensus seed, no vault file or credential, no password, no shell history, no environment variables, no other file, and no real name, e-mail address or ID document. The tool packs only these files and refuses to package anything that looks like private material (a best-effort check over free text, not a proof), and you can inspect it first with `tar -tvf bundle-<node>.tar`.

**Manual fallback.** If `bundle` cannot run on a host, the coordinator may accept the old separate submissions: the post-build preflight report, the clock line, `SHA256SUMS`, `BUILD-INFO`, `TOSCTL-BUILD-INFO`, the operator wallet address and `record.json` made with `testnet-operator.py record` ([OPERATOR.md §4](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#4-staking-account-and-public-record)), and runs `testnet-elections.py pool` for that operator itself.

**Step 7: update to the final ceremony revision.** In the checkout from [OPERATOR.md §2](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#2-host-requirements-clock-and-preflight), step 1, run the following. Both values come from the coordinator's messages: the preparation revision from the setup instructions, the final one from the December 20 message.

```bash
PREP_COMMIT='<PREPARATION_REVISION>'
FINAL_COMMIT='<FINAL_CEREMONY_REVISION>'
git -C "$HOME/tos-ops" fetch origin
git -C "$HOME/tos-ops" diff --name-only "$PREP_COMMIT" "$FINAL_COMMIT"
git -C "$HOME/tos-ops" checkout --detach "$FINAL_COMMIT"
git -C "$HOME/tos-ops" rev-parse HEAD
sudo cp -a "$HOME/tos-ops/testnet/." /opt/tos-testnet/
sudo chown -R root:root /opt/tos-testnet
sha256sum /opt/tos-testnet/network/profile.json
```

Check three things:

- The `diff --name-only` output lists only `testnet/network/profile.json`, apart from Markdown files. If it lists anything else, stop and ask the coordinator: no message can waive this, and the final bundle is refused when a script changed (section 3).
- `rev-parse` prints the final ceremony revision.
- The `profile.json` SHA-256 equals the one sent over both channels (section 3.3).

Do not rerun the build or `install-node.sh prepare`: the `tos` commit, the binaries, `tosctl`, the operator wallet and `record.json` stay as they are.

Then make the final bundle, which repeats the three checks and the global config checksum (section 3.3) and refuses on any mismatch:

```bash
sudo python3 /opt/tos-testnet/scripts/testnet-operator.py bundle --final \
  --name <NODE_NAME> --operator-label <OPERATOR_LABEL> --rev <TOS_COMMIT> \
  --prep-revision "$PREP_COMMIT" --final-revision "$FINAL_COMMIT" \
  --profile-sha256 <PROFILE_SHA256> --ops-checkout "$HOME/tos-ops" \
  --global-config <PATH/global-config.json> --global-config-sha256 <PUBLISHED_SHA256> \
  --out-dir /root/tos-bundle
```

`--out-dir` must lie outside the tos-ops checkout (the tool refuses one inside it; `/root/tos-bundle` is the directory from [OPERATOR.md](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#the-one-file-submission)). Submit `bundle-<NODE_NAME>-final.tar` by pull request, its sha256 in the description. Never send a mnemonic, consensus seed, wallet key, vault credential or password.

## 4. Published seats and applicant replies

### 4.1 Published seat list

The seat list is published instead of sending individual seat confirmations.
Each seated operator takes the node name, operator label and public pool owner
address from that list and uses the commits and deadlines in section 3. No
one-line confirmation is requested and no missing reply vacates a seat.
One person or organization may operate only one seat under the eligibility
terms; intake refuses a shared operator wallet, pool, ADNL id, consensus key or
public IPv4. No other applicant's private application details are published.

### 4.2 No waiting list in this round

S = 0: no standby or waiting-list notice is sent, and no replacement is promised.
The general standby procedure is retained in section 1.2, CEREMONY and OPERATOR
for campaigns that explicitly allocate standbys. It is not an Epoch 10 task.

### 4.3 Not eligible

```text
Subject: TOS public testnet (Epoch 10, December 21, 2026): your application does not meet the requirement

Hello <operator name>,

Thank you for applying. Seats in this test require the hardware published in
the invitation, and the details in your application (your latest complete one
before the deadline) do not meet it:

<one line per failed item from the worksheet, for example:
 - 4 vCPUs; the requirement is 6 or more
 - 150 GiB free disk; the requirement is an SSD/NVMe with at least 160 GiB free>

The requirement is: 6 vCPUs or more; 12 GB RAM or more (at least 11 GiB visible
to the OS); an NVMe disk with at least 160 GiB free; a public IPv4 address or
approved UDP forwarding; hardware SHA-256 acceleration; Ubuntu 24.04 or
26.04 LTS on x86-64.

If you think a value is wrong, reply by 2026-12-19 18:00 UTC and we will
check it again.

You are welcome to run an observer node after genesis, and to register for a
later test; ask your coordinator, <coordinator handle>.

Nobody will ever ask you for a key, a seed, a password or a payment.
```

For an applicant who was not eligible because they are not independent, or because the registration duplicates another, send the same template with that item only ("one operator holds at most one seat"; "the team's own members and contractors cannot take part"). For a late application, the item is "received after 2026-12-19 00:00 UTC".

### 4.4 One-seat declaration (later campaigns only)

Not used for Epoch 10: the published seat list replaces it (section 4.1). For
a later campaign that sends individual seat or standby notices, the notices
`intake-apply` generates from `testnet_apply.py` ask each seated operator to
reply with exactly this line, using the node name from their notice:

> `I confirm seat <node> and that I operate no other seat in this test`

## 5. After the seats are fixed (coordinator)

These follow [CEREMONY.md](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/CEREMONY.md), "Stake, weight and funding" and section 5.

0. **Bundle intake and replies (Dec 20).** Bundles arrive as pull requests in [testnet-reports](https://github.com/tosnetwork/testnet-reports#epoch-10-registration-bundles). Before taking a file, confirm the pull request's author is the account recorded for the seat in that repository's `epoch10/seats.json` (its check refuses any other) and that the pull request changes only `epoch10/<node>/`. Fetch the file at the pull request's head commit, compare its sha256 with the description, and file it as `bundle-<node>.tar` in one directory, under the seat that sent it. Post each reply as a comment on the pull request and merge it once the bundle is accepted; the head commit's time is the submission time. After each arrival, run the intake into a new output directory:

   ```bash
   python3 testnet/scripts/testnet-coordinator.py intake <BUNDLES_DIR> --roster <SELECTION_DIR>/roster.json \
     --tos-commit <TOS_COMMIT> --tos-root "$TOS_ROOT" --reference <REFERENCE-24.04.json> \
     [--reference <REFERENCE-26.04.json>] [--waivers <WAIVERS.json>] --out <INTAKE_DIR_n>
   ```

   The reference files come from the two team hosts' builds (step 5): `testnet-coordinator.py reference --release /var/lib/tos-build/release-<TOS_COMMIT> --out <REFERENCE.json>`. Ubuntu releases without a team reference are compared among their own bundles and noted as such. `<INTAKE_DIR_n>/status.md` is the table to read; `replies/<node>.txt` is the ready-to-send English reply for every failing or missing operator (what is wrong and how to fix it). Send each, wait for the corrected bundle, replace the file and run the intake again. Each operator's bundle is checked for: no preflight FAIL, `sha256`, `sha256-backend` and `disk` PASS, only recorded waivers; `clock ok`; checksums equal to the reference for the same Ubuntu release; a valid `record.json` whose pool derives from the operator wallet and the seat's pool owner; a seated node; no wallet, pool, ADNL id, consensus key or IPv4 shared with another bundle; no file outside the allowlist and nothing that looks like private material. At Dec 20 12:00 run it a last time with `--register --ceremony ./ceremony --fift "$TOS_ROOT/build/crypto/fift"`: that records every accepted pool through `testnet-elections.py pool` (the same derivation), and `intake.json` holds E and the accepted records for steps 1 and 4. Later on Dec 20 run `intake --final --accepted <INTAKE_DIR>/intake.json --prep-revision ... --final-revision ... --profile-sha256 ... --global-config-sha256 ...` on the final bundles.
1. Plan with the number of accepted records E:

   ```bash
   python3 testnet/scripts/testnet-coordinator.py plan --intake <INTAKE_DIR>/intake.json \
     --write <PLANNED-PROFILE.json>
   ```

   (`--external-validators <E> --standby-validators 0` is the manual fallback.)
   Copy the four `set_in_profile` values into `network/profile.json`:
   `elections.external_validators`, `elections.standby_validators`,
   `elections.bootstrap_wallet_tos` and `genesis.total_supply_tos`. S = 0 for this
   round. For example, at E = 19 the planner returns 19, 0, 400,801 and
   401,801; use the actual planner output for the E of December 20, not this
   example. The `liveness` result gives the required online count:
   ceil(2N/3) for N = 1 + E; for example, at N = 20, 14 online are needed and 7 offline halt.

2. In the same profile change:
   - `host_requirements.roles.validator.min_disk_free_gib`: the floor from section 2, and the matching sentence in the `host_requirements` note;
   - `genesis.auth_network_tag`: `campaign_epoch`, `rule` and `value` for the new epoch (section 3.1), and the note;
   - `genesis.source_date_epoch`: T, and `status` and `status_note` for the new epoch.
3. Review the profile change and commit it on a final branch descended
   directly from the preparation revision named in the setup instructions.
   Do not merge current main into that branch. The December 20 profile commit is
   the artifact revision; before sending it, check the whole-repository
   `git diff --name-only <PREPARATION_REVISION> <FINAL_CEREMONY_REVISION>` lists
   only `testnet/network/profile.json` and Markdown, and record the profile's
   SHA-256. A PR merge commit on main is not automatically the artifact pin.
   Extra script, test, unit or other changes are refused by `bundle --final`;
   never instruct operators to override this refusal.

4. Pools (the team validator's with `testnet-elections.py pool`; the accepted external ones are already recorded by `intake --register`), manifest (the team validator's record as the only positional record, the genesis set of 1; `--intake <INTAKE_DIR>/intake.json` for the accepted seat and standby records, or `--external` and `--standby` once per record as the manual fallback; it also writes `standby-set.json`), genesis with `TOS_AUTH_NETWORK_TAG` set, global config, then publish (section 3.3). On Dec 21 onboard the team pool with `testnet-elections.py onboard --host --ssh-key` like any team host; it stakes one unit with max factor 3.0, the same as every external pool. With S = 0, keep `standby-set.json` empty; no standby onboarding, standby second-unit funding or standby availability probe is scheduled. General standby operation remains in section 1.1a and CEREMONY.
5. The team validator and non-signing full node/RPC run on separate team hosts, both on the pinned release and meeting their disk floors:
   - **Team validator** (O1): the one-validator genesis set, on a dedicated host with about 412 GiB free; no disk waiver is needed. `install-node.sh prepare --role validator`, a record and a pool like every validator, activated with `--genesis-ceremony`.
   - **Non-signing team full node/RPC**: does not validate, registers no record and no pool. `install-node.sh prepare --role fullnode` and `activate --role fullnode` with the same global config; its operator JSON-RPC on loopback 8081 is the second team node that `signer-tally.py collect` and `check-handover.py` read through an SSH tunnel (they refuse fewer than two agreeing team nodes), beside the team validator's. Bring it up and synchronized before the first sample (term 1, T + 24 h).
   - **Reference builds** (Dec 19): both team hosts run Ubuntu 24.04 and build the pinned `tos` commit with `build-node-binaries.sh` and `build-tosctl.sh` exactly as operators do (OPERATOR.md §3; `--role fullnode` builds the same five binaries as `--role validator`). The two `SHA256SUMS` must agree with each other; the full node's is the reference that operators' 24.04 checksums are compared with on Dec 20. A 26.04 reference needs a 26.04 build host; until one exists, 26.04 operators' checksums are compared with each other and recorded as such.
6. **Staged funding and the seat registry (owner decision 68).** Onboarding funds each pool with one stake (`pool_tos`, 10,008 TOS); the second unit (10,002) goes out only after election 1's result is final: `testnet-elections.py second-unit --name <name>` for every onboarded pool, team and external, between T + 22 h and T + 36 h (CEREMONY.md §8.1, step 6). Before every election closes, run `testnet-elections.py participants`: it lists the open election's participants and flags any pool that is not a registered seat (`genesis-records.json`: the team pool and the seated external pools); exit 1 means a flag. A flag cannot be blocked on chain; announce it in the official channel and record it. For Epoch 10 (S = 0), a "seat without stake" alert prompts contact with the operator, never `vacate`: the pool keeps its principal and the operator stakes again in the next election. Missed samples count under the normal availability rule, subject to existing exceptions; a missed election does not automatically trigger pro-rata payment. Voluntary withdrawal under reward terms section 8 is unchanged. **The test assumes fewer than 7 external owners collude; with staged funding, election 1 cannot be captured by funding alone.**
