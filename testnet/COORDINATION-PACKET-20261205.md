# December 1–4 coordination packet · December 5, 2026 public testnet

The coordinator's template for the packet the [invitation](ANNOUNCEMENT-20261205.md) promises for December 1–4, and the seat notifications sent before it. Copy it outside the repository, fill in every `<...>` field, and send the same packet to every seated operator. Fields marked **PROPOSED** are the coordinator's proposal, which the owner confirms; the others follow from the repository and the owner's decisions.

All times are UTC, with JST (UTC+9) in brackets. The invitation, the [operator guide](OPERATOR.md), the [reward terms](VALIDATOR-REWARD-TERMS.md) and the [reward acceptance rules](REWARD-ACCEPTANCE-20261205.md) on `main` stay authoritative; the packet adds the values that were open until registration closed.

## 1. Seat selection (coordinator, December 1)

Registration closed at 2026-11-30 15:00:00 UTC (00:00 JST on December 1; the last minute was 23:59 JST). Seats follow the invitation's rule ("How seats are assigned"): hardware first, then registration order, then the waiting list; 19 external seats, one per operator.

1. Put the registrations in a CSV outside the repository with the columns `seat-selection.py` documents (name, registration time with its UTC offset, OS, architecture, vCPUs, RAM, OS-visible memory if stated, disk type, free disk, public IPv4, SHA-256 acceleration, independence, duplicate). Use the time each registration reached the coordinator. Mark `duplicate_of` on every later registration by the same operator, and `independent=no` for the team's own members, contractors and nodes.
2. Run the worksheet, keeping its output outside the repository too (it holds personal data):

   ```bash
   python3 testnet/scripts/seat-selection.py <APPLICANTS.csv> --out <RESULT.json>
   ```

   It prints the 19 seats, the waiting list in order, the ineligible applicants with every failed item, the recruitment gate (at least five distinct independent external applicants who qualify) and E with its disk floor. Exit status 1 means the gate failed: the campaign does not proceed (invitation, "Pre-launch recruitment threshold"), and the owner announces that instead of sending seat notifications.
3. Send each applicant one of the notifications in section 4.

The hardware items are the invitation's recruitment requirement: 8 vCPUs or more; 12 GB RAM or more, at least 11 GiB OS-visible; an SSD/NVMe with at least 160 GiB free; a public IPv4 address or approved UDP forwarding; hardware SHA-256 acceleration; Linux on x86-64 or arm64. The supported OS is Ubuntu 24.04 or 26.04 LTS. An applicant on another Linux keeps the seat and reinstalls before the preflight. Items the registration form did not ask for (disk type, IPv4, SHA-256 acceleration, OS-visible memory) are confirmed by the December 1–4 preflight, and failing it loses the seat.

## 2. Disk floor for the actual set size

The 160 GiB floor in `network/profile.json` (`host_requirements`, retention note) is for N = 21 validators. The packet's floor is set from the registered set, N = 2 + E ([CEREMONY.md](CEREMONY.md), "Stake, weight and funding"). Never set it below what this arithmetic gives.

Each finality certificate and each masterchain block proof carries k = ceil(2N/3) ML-DSA-44 signatures of 2,420 bytes. The two signature-dependent rates are scaled linearly in k between the measured 4-validator values (k = 3) and the full-set estimate (k = 14):

```text
k            = ceil(2N / 3)
consensus(k) = 0.70 + 2.10 x (k - 3) / 11    GB/h   consensus data and states (2.8 at k = 14)
archive(k)   = 0.25 + 0.20 x (k - 3) / 11    GB/h   archive slices            (0.45 at k = 14)
size_GB      = 30 h x consensus(k) + 54 h x archive(k) + 8 GB (two 4 h load windows) + 12 GB (base)
floor_GiB    = ceil10( size_GB x 1.15 x 10^9 / 2^30 + 20 )
```

- 30 h and 54 h are how long consensus data and states, and archive slices, are held (`retention` note).
- 0.70 GB/h at k = 3 is the measured 0.56–0.62 GB/h of consensus data with 4–5 validators, plus states. 0.25 GB/h is the measured archive rate with 4 validators. 2.8 and 0.45 GB/h are the profile's N = 21 estimates.
- 1.15 is the 15 % headroom for the estimate. 20 GiB is the level at which operators and the load guard stop. `ceil10` rounds up to the next 10 GiB.
- At N = 21 this reproduces the profile's basis: 84 + 24 + 8 + 12 = 128 GB, 137 GiB with headroom, 157 GiB with the stop level, floor 160 GiB.

| E | N | k | size (GB) | need (GiB) | floor (GiB free) |
| --- | --- | --- | --- | --- | --- |
| 5 | 7 | 5 | 67.9 | 92.7 | 100 |
| 8 | 10 | 7 | 81.3 | 107.1 | 110 |
| 11 | 13 | 9 | 94.8 | 121.5 | 130 |
| 14 | 16 | 11 | 108.2 | 135.9 | 140 |
| 15–16 | 17–18 | 12 | 114.9 | 143.0 | 150 |
| 17–19 | 19–21 | 13–14 | 121.6–128.3 | 150.2–157.4 | 160 |

`seat-selection.py` prints the floor for its E with the same formula. Seat selection uses the announced 160 GiB whatever E is (owner decision, 2026-11-29). The packet floor is what the preflight checks: set `host_requirements.roles.validator.min_disk_free_gib` to it in the profile change of section 5. The CEREMONY.md section 8 measurement in the first 48 h can raise it.

## 3. The packet

Send this, filled in, to every seated operator by the time in section 3.4. Send the global config checksum separately as section 3.3 describes.

### 3.1 Network and pinned commits

| Field | Value | Constraint |
| --- | --- | --- |
| Network, epoch | `tos-public-testnet`, campaign epoch `<9>` | The next epoch after epoch 8 |
| Global id | 2 | `network/profile.json` |
| AUTH network tag | rule `TOS-AUTH-NETWORK-TAG-v1;network=tos-public-testnet;global_id=2;epoch=<9>`, value `<SHA-256 of the rule>` | Recompute with `testnet_lib.derive_auth_network_tag`; for epoch 9 it is `99556af086d422bbcdec8d40f0bafee0fe5330ac8858f5ae319c470d4f8c74f3` |
| `tos` commit | `<40-character commit>` | At or after the v2026.12 release commit `b4d6c8e8a08651ea9132c9a3196316226740d251`, which contains ConfigParam 84 (tos #513), the T16 lock caps (#515), the max factor 1–100 (#511), `wallet send --valid-until` (#521), the static GSL release (#526) and the kqueue fix (#527). Use the release tag unless a later main commit is required. |
| `tos-ops` commit | `<40-character commit>` | Current `main` at packet time, at or after tos-ops #123 (contains #108, #111, #113, #114) and the profile change of section 5 |
| Release | `v2026.12` or `<later tag>` | arm64 operators: arm64 acceptance of the release is still owed; confirm the arm64 build with the coordinator before preparing the host |
| Disk floor | `<floor>` GiB free for N = `<2 + E>` | Section 2 |
| Your node name and operator label | `<node name>`, `<operator label>` | Unique per operator |
| Coordinator contact | `<handle>` | One named person, plus the official channel for urgent problems |

### 3.2 Launch time and the first election (PROPOSED: T = 2026-12-05 00:00:00 UTC)

T is the genesis time (`--epoch` of `testnet-coordinator.py genesis`). With the profile's 24 h schedule (ConfigParam 15: 86400 / 43200 / 7200 / 21600, initial set 86400 s):

| Event | Offset | Time (PROPOSED T) |
| --- | --- | --- |
| Genesis, team validators produce blocks | T | 2026-12-05 00:00 (09:00 JST) |
| Activation deadline for external validators | T + 6 h | 2026-12-05 06:00 (15:00 JST) |
| First election opens | T + 12 h | 2026-12-05 12:00 (21:00 JST) |
| Onboarding summary due | T + 20 h | 2026-12-05 20:00 (12-06 05:00 JST) |
| First election closes; result key block | T + 22 h | 2026-12-05 22:00 (12-06 07:00 JST) |
| Term 1 takes office | T + 24 h | 2026-12-06 00:00 (09:00 JST) |
| Term-1 stake recoverable | T + 54 h | 2026-12-07 06:00 (15:00 JST) |
| Term 13 takes office | T + 13 × 24 h | 2026-12-18 00:00 (09:00 JST) |
| End of the test (14 days) | T + 14 × 24 h | 2026-12-19 00:00 (09:00 JST) |

Every later election k (for term k, starting at S = T + 24 h × k) opens at S − 12 h, closes at S − 2 h, and its stake is recoverable at S + 30 h. Validators keep running after the end of the test until the coordinator confirms that they have no current or pending duties (the election service keeps staking, so the term after the end is also elected).

Why 00:00 UTC (PROPOSED): the first election window (12:00–22:00 UTC) covers the afternoon and evening in Europe and Africa, the daytime in the Americas and the evening and early morning in Asia, and the handover at 09:00 JST falls in the coordinator's working day.

### 3.3 Global config and checksum delivery

1. After genesis (section 5), the coordinator publishes the public genesis files: `global-config.json`, the zero state, `genesis.json` and `genesis-records.json`, as one archive at `<URL>`.
2. The coordinator sends the SHA-256 of `global-config.json`, and the zero state's root and file hashes, **over a second channel**, separate from the one carrying the files:
   - in the official channel's announcement post, from the coordinator's account; **and**
   - in a direct message to each operator from their coordinator.
3. The operator checks that the two copies match each other and the downloaded file (`sha256sum global-config.json`), then activates with `install-node.sh activate --sha256 <PUBLISHED_SHA256>` ([OPERATOR.md](OPERATOR.md), section 5). The installer refuses any other digest. A mismatch means stop and tell the coordinator; do not activate.

### 3.4 Day-by-day schedule, December 1–4 (PROPOSED)

| Day (UTC) | Coordinator | Operator |
| --- | --- | --- |
| Dec 1 (Tue) | By 12:00 (21:00 JST): seat selection (section 1) and seat notifications (section 4) to every applicant; packet sections 3.1 and 3.2 to seated operators | Reply to the seat notification; prepare the VPS (OS, disk, firewalls); install the pinned tos-ops bundle; start the build |
| Dec 2 (Wed) | Answer questions; send external UDP probes to each host that asks; offer vacated seats to the waiting list | By 12:00 (21:00 JST): confirm the seat. By 23:59 (12-03 08:59 JST): send the preflight report (`preflight.py --local`), the clock line and, on x86-64, the `sha_ni` check |
| Dec 3 (Thu) | Compare release checksums; derive each pool from the operator wallet address and send the pool address; by 12:00 (21:00 JST): last waiting-list promotion | By 12:00: build done, send the operator wallet address. By 23:59 (12-04 08:59 JST): send `record.json` |
| Dec 4 (Fri) | By 06:00: profile change (section 5) reviewed and merged; manifest, genesis and global config; by 12:00 (21:00 JST): publish the genesis files and send the checksum (section 3.3) | Verify the checksum; prepare activation; confirm availability for T and the first election window |
| Dec 5 (Sat) | T = 00:00: genesis; fund operator wallets, deploy and fund pools; check each operator's onboarding on chain | Activate by T + 6 h; confirm synchronization; run `testnet-operator.py onboard` when the pool and owner addresses arrive; send the onboarding summary by T + 20 h |

A seat whose operator has not confirmed by Dec 2 12:00, or whose preflight still fails or whose `record.json` has not arrived by Dec 3 23:59, is vacated and offered to the next applicant on the waiting list. Promotions stop at Dec 3 12:00: after that a promoted applicant cannot finish the preflight, build and record before the manifest. E is the number of `record.json` files accepted by Dec 3 23:59, and it is fixed when the manifest is built; after genesis, a vacated seat cannot be refilled (onboarding requires the pool in `genesis-records.json`).

### 3.5 Operator steps and deadlines

| # | Step | Guide | Deadline (PROPOSED) |
| --- | --- | --- | --- |
| 1 | Confirm the seat and your availability for T and the first election window | Section 4 | Dec 2 12:00 |
| 2 | Ubuntu 24.04/26.04 LTS, disk at the packet floor, inbound UDP 30001 and 31001 open in the provider and host firewalls, TCP 30002 closed | [Invitation](ANNOUNCEMENT-20261205.md#register-and-prepare-your-vps), [OPERATOR.md §2](OPERATOR.md#2-host-requirements-clock-and-preflight) | Dec 2 23:59 |
| 3 | Install the pinned tos-ops bundle; NTP (`check-clock.py` prints `clock ok:`) | OPERATOR.md §2 | Dec 2 23:59 |
| 4 | Preflight report, no FAIL; SHA-256 acceleration confirmed | OPERATOR.md §2 | Dec 2 23:59 |
| 5 | Build the pinned `tos` commit and `tosctl`; keep `/var/lib/tos-build` until the checksums are compared | [OPERATOR.md §3](OPERATOR.md#3-build-the-pinned-binaries-and-prepare) | Dec 3 12:00 |
| 6 | Operator wallet (`init-operator.sh --wallet-only`); send the public address | [Invitation](ANNOUNCEMENT-20261205.md#create-your-first-operator-wallet) | Dec 3 12:00 |
| 7 | Check the pool address uses your wallet; create and send `record.json` | [OPERATOR.md §4](OPERATOR.md#4-staking-account-and-public-record) | Dec 3 23:59 |
| 8 | Verify the global config checksum from both channels | Section 3.3 | Before activation |
| 9 | Activate; confirm the custody line names your pool and the head advances | [OPERATOR.md §5](OPERATOR.md#5-activate-and-verify-custody-and-synchronization) | T + 6 h |
| 10 | Run `testnet-operator.py onboard`; send the summary | [OPERATOR.md §6](OPERATOR.md#6-onboard-for-elections) | T + 20 h |
| 11 | Confirm stake acceptance and, at T + 24 h, active-set membership; send the first cycle report | [Test plan](ANNOUNCEMENT-20261205.md#test-plan-for-each-election-cycle) | Within 24 h of the end of term 1 |

Send every output privately to your coordinator. Never send a mnemonic, consensus seed, wallet key, vault credential or password.

## 4. Seat notification templates

Send exactly one to each applicant by Dec 1 12:00 UTC, privately, in English. Replace every `<...>`. Do not include another applicant's name or details.

### 4.1 Seat confirmed

```text
Subject: TOS public testnet (December 5, 2026): your validator seat is confirmed

Hello <operator name>,

Thank you for registering. Your registration meets the hardware requirement, and
you have external validator seat <n> of 19 for the TOS public testnet that starts
on December 5, 2026. Seats were assigned by the published rule: hardware first,
then the time your registration reached us.

Please reply by 2026-12-02 12:00 UTC (21:00 JST) to confirm that you will take
the seat and that you can be reachable at genesis, <T in UTC>, and during the
first election window, <T + 12 h> to <T + 22 h> UTC. If you do not confirm by
then, the seat is offered to the next applicant on the waiting list.

The seat stays yours if your host passes the local preflight during
December 1-4. Please confirm these items with it:
<list from the worksheet's "confirm" and notes for this applicant, or "none">

Your node name is <node name> and your operator label is <operator label>.
The coordination packet with the pinned commits, the disk floor and the full
schedule follows <in this message / by 2026-12-01 12:00 UTC>. The steps and their
deadlines are in that packet; the first ones are the preflight report by
2026-12-02 23:59 UTC and your operator wallet address by 2026-12-03 12:00 UTC.

Your coordinator is <coordinator handle>. Send every report and record to them
privately. The TOS team never logs in to your VPS, and nobody will ever ask you
for a key, a seed, a password or a payment.

The reward conditions are in the Validator Reward Terms and the reward acceptance
rules on the main branch of tosnetwork/tos-ops. A seat does not by itself qualify
you for the reward.
```

### 4.2 Waiting list

```text
Subject: TOS public testnet (December 5, 2026): you are on the waiting list, position <p>

Hello <operator name>,

Thank you for registering. Your registration meets the hardware requirement, but
all 19 external validator seats went to qualified applicants whose registrations
reached us earlier. You are number <p> on the waiting list.

How the waiting list works: if a seated operator withdraws, fails the local
preflight, or does not send their records in time, the seat is offered to the
first applicant on the list, then the next, in registration order. Seats can be
offered until 2026-12-03 12:00 UTC (21:00 JST). If we offer you one, you will have
<12> hours to accept it, and you then follow the same steps and deadlines as the
other seated operators, with less time: please keep your VPS available until
then. If no seat is offered to you by that time, you will not take part in this
test, and you are not part of its milestone or reward.

You may withdraw from the list at any time by telling us. After genesis you can
still run an observer node; ask your coordinator, <coordinator handle>.

Nobody will ever ask you for a key, a seed, a password or a payment.
```

### 4.3 Not eligible

```text
Subject: TOS public testnet (December 5, 2026): your registration does not meet the requirement

Hello <operator name>,

Thank you for registering. Seats in this test are assigned first by the hardware
requirement published in the invitation, and the details you sent at registration
do not meet it:

<one line per failed item from the worksheet, for example:
 - 6 vCPUs; the requirement is 8 or more
 - 150 GiB free disk; the requirement is an SSD/NVMe with at least 160 GiB free>

The requirement is: 8 vCPUs or more; 12 GB RAM or more (at least 11 GiB visible
to the OS); an SSD/NVMe with at least 160 GiB free; a public IPv4 address or
approved UDP forwarding; hardware SHA-256 acceleration; Linux (Ubuntu 24.04 or
26.04 LTS) on x86-64 or arm64.

If we recorded a detail differently from what you sent at registration, reply by
2026-12-01 23:59 UTC with your original registration message and we will check
it again. Changes made to a host after the registration deadline cannot be
taken into account for this test.

You are welcome to run an observer node after genesis, and to register for a
later test; ask your coordinator, <coordinator handle>.

Nobody will ever ask you for a key, a seed, a password or a payment.
```

For an applicant who was not eligible because they are not independent, or because the registration duplicates another, send the same template with that item only ("one operator holds at most one seat"; "the team's own members and contractors cannot take part"). For a late registration, the item is "registered after 2026-11-30 23:59 JST".

## 5. After the seats are fixed (coordinator)

These follow [CEREMONY.md](CEREMONY.md), "Stake, weight and funding" and section 5.

1. Plan with the number of accepted records E:

   ```bash
   python3 testnet/scripts/testnet-coordinator.py plan --external-validators <E> \
     --write <PLANNED-PROFILE.json>
   ```

   It refuses when no safe plan exists. Copy the four `set_in_profile` values into `network/profile.json`: `elections.external_validators`, `elections.team_stake_multiple`, `elections.bootstrap_wallet_tos` and `genesis.total_supply_tos` (at E = 19: 19, `"10"`, 780,877 and 781,877).
2. In the same profile change:
   - `host_requirements.roles.validator.min_disk_free_gib`: the floor from section 2, and the matching sentence in the `host_requirements` note;
   - `genesis.auth_network_tag`: `campaign_epoch`, `rule` and `value` for the new epoch (section 3.1), and the note;
   - `genesis.source_date_epoch`: T, and `status` and `status_note` for the new epoch.
3. Review and merge the profile change; it is part of the pinned tos-ops commit.
4. Pools, manifest (`--external` once per accepted record), genesis with `TOS_AUTH_NETWORK_TAG` set, global config, then publish (section 3.3).
5. The team's two validator hosts need the pinned release, including a `tosctl` with tos #511 (team onboarding probes for max factor 10.0 and refuses an older one), and disks of at least 200 GB that pass the packet floor without a waiver.
