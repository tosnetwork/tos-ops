# December 1–4 coordination packet · December 5, 2026 public testnet

> **Owner decision 2026-12-02.** For this campaign every applicant has a seat (20 seats, one by owner exception; no standby seats, no waiting list). The seats are published in [`network/seats-20261205.json`](network/seats-20261205.json) instead of individual notifications, and operators send no seat confirmation. Sections 1.1 step 3 and 4 (the notices and the 18:00 confirmation) do not apply this time; the templates stay for later campaigns. Bundle intake must use the roster that includes seat 20, where seat 20 is recorded as `forwarding` so that intake requires its UDP proof. The seat list and its test landed on `main` after the preparation revision `d02612c9`, so the Dec 4 final ceremony revision must be the profile change committed directly on top of `d02612c9` (section 5, step 3), not a later `main` merge commit: `bundle --final` accepts only `testnet/network/profile.json` and Markdown as changes.

The coordinator's template for the packet the [invitation](ANNOUNCEMENT-20261205.md) promises for December 1–4, and the seat notifications sent before it. Copy it outside the repository, fill in every `<...>` field, and send the same packet to every seated operator. The launch time, the schedule and the deadlines below were confirmed by the team on 2026-11-30; the application package and the one-file bundle (owner decisions 69 and 70) moved seat selection to December 2 and replaced the operators' separate December 2–3 reports with one file. The other values follow from the repository and the team's decisions.

All times are UTC, with JST (UTC+9) in brackets. The invitation, the [operator guide](OPERATOR.md), the [reward terms](VALIDATOR-REWARD-TERMS.md) and the [reward acceptance rules](REWARD-ACCEPTANCE-20261205.md) on `main` stay authoritative; the packet adds the values that were open until registration closed.

## 1. Seat selection (coordinator, December 2)

Seats follow the invitation's rule ("How seats are assigned"): hardware first, then application order, then the waiting list; 20 external seats, one per operator (21 validators less the team's one; owner decision 65, 2026-11-30).

### 1.1 Application packages (owner decision 70)

Every applicant sends **one application package** by **2026-12-01 23:59 UTC**: `apply-<discord handle>.tar` from `testnet-operator.py apply` ([APPLY.md](APPLY.md)). It holds their answers (Discord handle, operator label, individual or organization, time zone, availability, independence, terms read), the detected hardware, and the pre-build preflight result. It holds no IP address, wallet or key; the [APPLY.md](APPLY.md#what-the-package-holds) table lists every field. There is no applicant CSV to type in.

**Where the coordinator commands run.** Every `testnet-coordinator.py` and `testnet-elections.py` step in this packet (`apply-file`, `intake-apply`, `roster`, `reference`, `intake`, `plan`, `manifest`, `genesis`) runs on the coordinator's machine with the tos Python environment: `"$TOS_ROOT/.venv/bin/python" testnet/scripts/testnet-coordinator.py ...`, `TOS_ROOT` set to a built tos checkout (it imports `pytosiq_core` and uses fift). On a plain Ubuntu host, such as an operator's validator or a team node, these steps stop with `ModuleNotFoundError`. Operators only ever run `testnet-operator.py apply` and `bundle`, `preflight.py` and `check-clock.py`, which need the system `python3`.

1. File each package as it arrives, with the time it reached you (the applicant's clock is not used):

   ```bash
   python3 testnet/scripts/testnet-coordinator.py apply-file <apply-HANDLE.tar> \
     --into <APPLICATIONS_DIR> --received <ISO 8601 time the Discord message arrived>
   ```

2. At 2026-12-02 00:00 UTC, run the intake. It checks every package (a malformed one is listed in `refused.txt` by file name, and the rest are still judged), groups the packages of one Discord handle so the latest one before the deadline is judged (its availability answers included), lists identical host fingerprints under different handles in `host-matches.txt` for you to decide (cloned images can share a machine id; never tell an applicant about another), builds `seat-selection.py`'s applicant table, runs it, creates one pool owner per seat (the roster) and writes one notification per applicant:

   ```bash
   python3 testnet/scripts/testnet-coordinator.py intake-apply <APPLICATIONS_DIR> --out <SELECTION_DIR> \
     --tos-commit <FULL_TOS_COMMIT> --ops-commit <FULL_TOS_OPS_COMMIT> \
     --coordinator '<coordinator handle>' --ceremony ./ceremony --tos-root "$TOS_ROOT" \
     --fift "$TOS_ROOT/build/crypto/fift"
   ```

   `--tos-commit` and `--ops-commit` are required, each the full 40-character commit: every seat and standby notice names them under "Build exactly these revisions" (APPLY.md promises the build commit with the seat notification). `--ops-commit` is the preparation revision operators install and build with.

   `<SELECTION_DIR>` (outside the repository; personal data) then holds `applicants.csv` (the `seat-selection.py` input), `seats.json` and `selection.txt` (its result), `roster.json` (node name `ext-NN` for a seat and `sb-NN` for a standby seat, the applicant's operator label, filed `public_ipv4` answer and pool owner address), and `notifications/seat-*.txt`, `standby-*.txt`, `waiting-*.txt` and `not-eligible-*.txt`. Exit status 1 means the recruitment gate failed. Intake uses the roster's filed
   `public_ipv4` answer: a forwarding seat or standby must submit exactly one
   PASS for each of `udp:30001` and `udp:31001`. The operator runs the listener
   and sends probes from another machine with a public IPv4, at the same
   preparation commit ([OPERATOR.md, the UDP step](OPERATOR.md#2-host-requirements-clock-and-preflight));
   the coordinator does not probe for them. The listener writes a complete
   post-build report, supplied directly to `bundle --preflight`.

   If a roster predates this field, `intake` refuses it. Rerun `intake-apply`
   from the filed application packages into a new selection directory with this
   revision and the same ceremony (its existing pool-owner keys are reused),
   and use the resulting roster. Never fill the answer from a submitted bundle.
3. Send the notifications by **2026-12-02 06:00 UTC**. Seated and standby operators confirm with one line by **2026-12-02 18:00 UTC**. For a waiting-list promotion, rerun `roster` with `--vacate <node>` and `--promote <applicant>` and send the promoted applicant the seat notification with the new owner address.

### 1.1a Standby seats (owner ruling 2026-12-01)

Every participating validator is rewarded. The qualified applicants after the 20 validator seats, in the same order and up to `elections.max_standby` (40), get a **standby seat** if their application states at least 320 GiB free (the archive floor; `intake-apply` reads it from the application). The others, and everyone beyond the cap, form the **overflow list** in the same order; an applicant with 160 to 319 GiB stays eligible for a validator seat. Vacancies before Dec 3 12:00: a vacated validator seat goes to standby #1 (`roster --vacate <node> --promote <standby #1>`; the standby keeps its node, label and pool owner and becomes a seat), and every standby slot a promotion or a vacancy frees is refilled by `roster` from the overflow list, in order, with the first applicant who stated 320 GiB; only when no standby is left does a seat go to the first overflow applicant. A standby seat gets a node name, a label and a pool owner like a seat, sends the same Dec 3 bundle (with `--standby`, which requires a preflight run with `--role validator --role archive` against the 320 GiB archive floor), is checked by the same `intake`, and its pool is registered in `genesis-records.json` and listed in `standby-set.json`. The zero-state set stays the team's. `plan --intake` funds every accepted standby pool (`elections.standby_validators`): at onboarding only the operator funding and the owner's reserve and deployment (the pool holds no principal and its election task stays idle), and, since any standby may be promoted, a seat's principal and second unit each, sent only by `promote` and `second-unit` (CEREMONY "Vacancy and promotion"), plus the margin. The election rule, the disk floor, the retention and the reward are in the profile's `elections.standby_note`, OPERATOR.md "Standby seats" and the [reward acceptance rules](REWARD-ACCEPTANCE-20261205.md), section 8. The standby notice says all of it to the applicant.

The pool owner address in each seat notification is what lets the operator derive their own staking pool on their host; the owner's key stays in `ceremony/secret/`.

### 1.2 Manual fallback: an applicant table

If an applicant cannot run `apply`, the coordinator can still add a row to `applicants.csv` by hand and run `seat-selection.py` on it as below, then `roster --seats <RESULT.json>`.

Applications that arrive as free text in Discord (or the recruitment channel), not through a form, follow these rules. An application counts from the operator's **complete application**: the message that includes all the requested hardware details (OS, architecture, CPU count, memory and free disk). An earlier question or partial message, such as "my CPU lacks SHA-NI, is that OK?", is not an application, and its time does not count.

1. Put the complete applications in a CSV outside the repository, one row each, with the columns `seat-selection.py` documents (name, application time with its UTC offset, OS, architecture, vCPUs, RAM, OS-visible memory if stated, disk type, free disk, public IPv4, SHA-256 acceleration, independence, duplicate). `registered_at` is the time the complete application reached the coordinator (its Discord message time). If one operator sent several complete applications, for example to correct a detail, give each its own row and link them with `duplicate_of` (blank on one of the operator's rows, that row's name on the others): the script judges the **latest complete application before the deadline**, ranked by its own time, and lists the others as not eligible. Mark `independent=no` for the team's own members, contractors and nodes.
2. Run the worksheet, keeping its output outside the repository too (it holds personal data):

   ```bash
   python3 testnet/scripts/seat-selection.py <APPLICANTS.csv> --deadline 2026-12-02T00:00:00Z \
     --out <RESULT.json>
   ```

   The deadline is decision 70's (the last minute is 2026-12-01 23:59 UTC), the same one `intake-apply` uses, and also the script's default. It prints the 20 seats, the waiting list in order, the ineligible applicants with every failed item, the recruitment gate (at least five distinct independent external applicants who qualify) and E with its disk floor. Exit status 1 means the gate failed: the campaign does not proceed (invitation, "Pre-launch recruitment threshold"), and the team announces that instead of sending seat notifications.
3. Send each applicant one of the notifications in section 4.

The hardware items are the invitation's recruitment requirement: 6 vCPUs or more; 12 GB RAM or more, at least 11 GiB OS-visible; an SSD/NVMe with at least 160 GiB free; a public IPv4 address or approved UDP forwarding; hardware SHA-256 acceleration; Linux on x86-64 or arm64. The supported OS is Ubuntu 24.04 or 26.04 LTS. An applicant on another Linux keeps the seat and reinstalls before the preflight. Items the invitation did not ask applicants for (disk type, IPv4, SHA-256 acceleration, OS-visible memory) are confirmed by the December 1–4 preflight, and failing it loses the seat. The preflight checks the SHA-256 acceleration itself: its `sha256` line fails a validator host whose CPU flags lack it (not waivable), and its `sha256-backend` line, once the node is built, checks that the built node selects the hardware backend; before the build that line is a WARN, "not yet verifiable, re-run after build".

## 2. Disk floor for the actual set size

The 160 GiB floor in `network/profile.json` (`host_requirements`, retention note) is for N = 21 validators. The packet's floor is set from the registered set, N = 1 + E, the team's one validator and E external ones ([CEREMONY.md](CEREMONY.md), "Stake, weight and funding"). Never set it below what this arithmetic gives.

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
| 5 | 6 | 4 | 61.2 | 85.6 | 90 |
| 6–8 | 7–9 | 5–6 | 67.9–74.6 | 92.7–99.9 | 100 |
| 9 | 10 | 7 | 81.3 | 107.1 | 110 |
| 10–11 | 11–12 | 8 | 88.0 | 114.3 | 120 |
| 12–14 | 13–15 | 9–10 | 94.8–101.5 | 121.5–128.7 | 130 |
| 15 | 16 | 11 | 108.2 | 135.9 | 140 |
| 16–17 | 17–18 | 12 | 114.9 | 143.0 | 150 |
| 18–20 | 19–21 | 13–14 | 121.6–128.3 | 150.2–157.4 | 160 |

`seat-selection.py` prints the floor for its E with the same formula. Seat selection uses the announced 160 GiB whatever E is (team decision, 2026-11-29). The packet floor is what the preflight checks: set `host_requirements.roles.validator.min_disk_free_gib` to it in the profile change of section 5. The CEREMONY.md section 8 measurement in the first 48 h can raise it.

## 3. The packet

Send this, filled in, to every seated operator by the time in section 3.4. Send the global config checksum separately as section 3.3 describes.

The packet names two tos-ops revisions, because the profile depends on E, and E is fixed only when the records close (Dec 3 23:59):

- The **preparation revision** goes out on Dec 1, with [APPLY.md](APPLY.md) for applicants and sections 3.1 and 3.2 for the seated. Applicants run `apply` from it; operators install it and use it to build, run the preflight, create the operator wallet and make the bundle (which creates `record.json`). Its profile still has the E-dependent values unset (`null`), and its validator disk floor is the full-set 160 GiB.
- The **final ceremony revision** goes out on Dec 4 at 12:00 with the genesis files (section 3.3). It adds the section 5 profile change. Operators update to it before activation (section 3.5, step 7).

The final ceremony revision differs from the preparation revision only in `testnet/network/profile.json` (and in Markdown, if documentation changed). It sets the E values, the disk floor for N, the AUTH tag and the genesis time. The `tos` commit is the same in both, so the binaries and `tosctl` are not rebuilt. If anything else has to change, the Dec 4 message says exactly which files changed and what operators must do; otherwise nothing else changes.

### 3.1 Network and pinned commits

| Field | Value | Constraint |
| --- | --- | --- |
| Network, epoch | `tos-public-testnet`, campaign epoch `<9>` | The next epoch after epoch 8 |
| Global id | 2 | `network/profile.json` |
| AUTH network tag | rule `TOS-AUTH-NETWORK-TAG-v1;network=tos-public-testnet;global_id=2;epoch=<9>`, value `<SHA-256 of the rule>` | Recompute with `testnet_lib.derive_auth_network_tag`; for epoch 9 it is `99556af086d422bbcdec8d40f0bafee0fe5330ac8858f5ae319c470d4f8c74f3` |
| `tos` commit | `<40-character commit>` | At or after the v2026.12 release commit `b4d6c8e8a08651ea9132c9a3196316226740d251`, which contains ConfigParam 84 (tos #513), the T16 lock caps (#515), the max factor 1–100 (#511), `wallet send --valid-until` (#521), the static GSL release (#526) and the kqueue fix (#527). Use the release tag unless a later main commit is required. |
| `tos-ops` preparation revision (Dec 1) | `<40-character commit>` | Current `main` on Dec 1, at or after tos-ops #123 (so it contains #108, #111, #113 and #114) and at or after the one-team-validator change of owner decision 65 (genesis set of 1, 20 external seats, equal stakes). The E-dependent profile values are still `null`. |
| `tos-ops` final ceremony revision (Dec 4 12:00) | `<40-character commit>`, with the SHA-256 of its `testnet/network/profile.json` | The preparation revision plus the section 5 profile change, merged to `main`. It differs from the preparation revision only in `testnet/network/profile.json` and Markdown. |
| Release | `v2026.12` or `<later tag>` | arm64 operators: arm64 acceptance of the release is still owed; confirm the arm64 build with the coordinator before preparing the host |
| Disk floor | Preparation: 160 GiB free (N = 21). Final: `<floor>` GiB free for N = `<1 + E>` | Section 2. The final floor is never above 160 GiB, so a host that passed the preflight on the preparation revision still meets it. |
| Your node name and operator label | `<node name>`, `<operator label>` | Unique per operator |
| Coordinator contact | `<handle>` | One named person, plus the official channel for urgent problems |

### 3.2 Launch time and the first election (T = 2026-12-05 00:00:00 UTC)

T is the genesis time (`--epoch` of `testnet-coordinator.py genesis`). With the profile's 24 h schedule (ConfigParam 15: 86400 / 43200 / 7200 / 21600, initial set 86400 s):

| Event | Offset | Time |
| --- | --- | --- |
| Genesis, the team's one validator produces blocks | T | 2026-12-05 00:00 (09:00 JST) |
| Activation deadline for external validators | T + 6 h | 2026-12-05 06:00 (15:00 JST) |
| First election opens | T + 12 h | 2026-12-05 12:00 (21:00 JST) |
| Onboarding summary due | T + 20 h | 2026-12-05 20:00 (12-06 05:00 JST) |
| First election closes; result key block | T + 22 h | 2026-12-05 22:00 (12-06 07:00 JST) |
| Second units sent to every pool (coordinator, `second-unit`) | T + 22 h to T + 36 h | 2026-12-05 22:00 to 2026-12-06 12:00 |
| Term 1 takes office | T + 24 h | 2026-12-06 00:00 (09:00 JST) |
| Term-1 stake recoverable | T + 54 h | 2026-12-07 06:00 (15:00 JST) |
| Term 13 takes office | T + 13 × 24 h | 2026-12-18 00:00 (09:00 JST) |
| End of the test (14 days) | T + 14 × 24 h | 2026-12-19 00:00 (09:00 JST) |

Every later election k (for term k, starting at S = T + 24 h × k) opens at S − 12 h, closes at S − 2 h, and its stake is recoverable at S + 30 h. At the end of the test the election service would keep staking, and each new stake renews the validator's duties. So the coordinator tells each operator when to stop new staking, following the leaving procedure in [OPERATOR.md §9](OPERATOR.md#9-incidents-leaving-and-retirement). The validator keeps signing through its current and pending duties until the coordinator confirms that none remain and the held stakes are recovered ([reward acceptance rules](REWARD-ACCEPTANCE-20261205.md), R8).

Why 00:00 UTC: the first election window (12:00–22:00 UTC) covers the afternoon and evening in Europe and Africa, the daytime in the Americas and the evening and early morning in Asia, and the handover at 09:00 JST falls in the coordinator's working day.

### 3.3 Global config and checksum delivery

1. After genesis (section 5), the coordinator publishes the public genesis files: `global-config.json`, the zero state, `genesis.json` and `genesis-records.json`, as one archive at `<URL>`.
2. The coordinator sends, **over a second channel** separate from the one carrying the files, the SHA-256 of `global-config.json`, the zero state's root and file hashes, the final ceremony revision and the SHA-256 of its `testnet/network/profile.json`:
   - in the official channel's announcement post, from the coordinator's account; **and**
   - in a direct message to each operator from their coordinator.
3. The operator checks that the two copies match each other and the downloaded file (`sha256sum global-config.json`), updates to the final ceremony revision (section 3.5, step 7), then activates with `install-node.sh activate --sha256 <PUBLISHED_SHA256>` ([OPERATOR.md](OPERATOR.md), section 5). The installer refuses any other digest. A mismatch means stop and tell the coordinator; do not activate.

### 3.4 Day-by-day schedule, December 1–4

| Day (UTC) | Coordinator | Operator |
| --- | --- | --- |
| Dec 1 (Tue) | Publish the preparation revision and [APPLY.md](APPLY.md); file every application package as it arrives (`apply-file`, section 1.1). Start the reference builds on both team hosts (section 5, step 5) | By 23:59 (12-02 08:59 JST): send the application package (`testnet-operator.py apply`) |
| Dec 2 (Wed) | 00:00: `intake-apply` (seats, roster, pool owners, notifications); by 06:00 (15:00 JST): send the notifications, with packet sections 3.1 and 3.2 to the seated; answer questions; check the forwarding applicants' own UDP proof in their bundles; give vacated seats to standby #1 and refill standby slots from the overflow list (section 1.1a) | By 18:00 (12-03 03:00 JST): confirm the seat with one line. Prepare the VPS (OS, disk, firewalls), install the tos-ops bundle at the preparation revision, build, prepare, create the operator wallet; forwarding applicants prove UDP ingress from another public-IPv4 machine |
| Dec 3 (Thu) | From the first bundle on, run `intake` (section 5, step 0) after each arrival and send each failing operator its ready-made reply; by 12:00: last promotion; at 23:59: final `intake --register` | By 12:00 (21:00 JST): send **one file**, `bundle-<node>.tar` (`testnet-operator.py bundle`, [OPERATOR.md](OPERATOR.md#the-one-file-submission)). If the coordinator replies, fix and resend by 23:59 (12-04 08:59 JST) |
| Dec 4 (Fri) | By 06:00: `plan --intake`, profile change (section 5) reviewed and merged, which makes the final ceremony revision; `manifest --intake`, genesis and global config; by 12:00 (21:00 JST): publish the genesis files and send the checksums and the final ceremony revision (section 3.3); `intake --final` as the final bundles arrive | Verify the checksums; update to the final ceremony revision (section 3.5, step 7); send `bundle-<node>-final.tar` (`bundle --final`); prepare activation |
| Dec 5 (Sat) | T = 00:00: genesis; fund operator wallets, deploy and fund seat pools with one stake each and standby pools with none; check each operator's onboarding on chain; 2 h before each election closes, `participants` (section 5 step 6): each seat without a stake is vacated and standby #1 promoted (CEREMONY "Vacancy and promotion"); once election 1's result is final, the second units (`second-unit`, every seat pool, by T + 36 h: time-critical, a seat pool without it misses election 2) | Activate by T + 6 h; confirm synchronization; run `testnet-operator.py onboard` when the pool and owner addresses arrive; send the onboarding summary by T + 20 h |

A seat whose operator has not confirmed by Dec 2 18:00, or that has no bundle by Dec 3 12:00, or whose bundle is still not accepted by Dec 3 23:59, is vacated and goes to standby #1 (then #2, in order); the freed standby slot goes to the first overflow applicant who stated 320 GiB free, and only when no standby is left does a seat go to the first overflow applicant (section 1.1a). Promotions stop at Dec 3 12:00; an applicant promoted on Dec 3 sends the bundle by Dec 3 23:59, after which nobody can still build and send one before the manifest. E is the number of bundles `intake` accepts by Dec 3 23:59 (`intake.json`), and it is fixed when the manifest is built; after genesis, a vacated seat cannot be refilled (onboarding requires the pool in `genesis-records.json`).

### 3.5 Operator steps and deadlines

Before December 5 you contact the coordinator three times, each with one message: the application package (Dec 1), the one-line seat confirmation (Dec 2) and **one bundle** (Dec 3), then the final bundle on Dec 4. Everything else is done on your host.

| # | Step | Guide | Deadline |
| --- | --- | --- | --- |
| 0 | Send the application package (`testnet-operator.py apply`) | [APPLY.md](APPLY.md) | Dec 1 23:59 |
| 1 | Confirm the seat with one line (`I confirm seat <node> and that I operate no other seat in this test`) and your availability for T and the first election window | Section 4 | Dec 2 18:00 |
| 2 | Ubuntu 24.04/26.04 LTS, disk at the packet floor, inbound UDP 30001 and 31001 open in the provider and host firewalls, TCP 30002 closed | [Invitation](ANNOUNCEMENT-20261205.md#register-and-prepare-your-vps), [OPERATOR.md §2](OPERATOR.md#2-host-requirements-clock-and-preflight) | Before the bundle |
| 3 | Install the tos-ops bundle at the preparation revision; NTP (`check-clock.py` prints `clock ok:`) | OPERATOR.md §2 | Before the bundle |
| 4 | Build the pinned `tos` commit and `tosctl`, `install-node.sh prepare`, operator wallet (`init-operator.sh --wallet-only`); keep `/var/lib/tos-build` until the coordinator accepts the bundle | [OPERATOR.md §3–§4](OPERATOR.md#3-build-the-pinned-binaries-and-prepare) | Before the bundle |
| 5 | **Send one file**: run the post-build preflight and the clock check, then `testnet-operator.py bundle` (it derives your pool from the pool owner address in your seat notification, builds `record.json` and packs the checksums); send `bundle-<node>.tar` and its sha256 | [OPERATOR.md](OPERATOR.md#the-one-file-submission) | Dec 3 12:00 |
| 6 | Verify the global config checksum from both channels | Section 3.3 | Before activation |
| 7 | Update the bundle to the final ceremony revision and verify it (below). Do not rebuild. Send `bundle-<node>-final.tar` (`bundle --final`), which repeats these checks | Section 3, below | Dec 4; at the latest before activation (T + 6 h) |
| 8 | Activate; confirm the custody line names your pool and the head advances | [OPERATOR.md §5](OPERATOR.md#5-activate-and-verify-custody-and-synchronization) | T + 6 h |
| 9 | Run `testnet-operator.py onboard`; send the summary | [OPERATOR.md §6](OPERATOR.md#6-onboard-for-elections) | T + 20 h |
| 10 | Confirm stake acceptance and, at T + 24 h, active-set membership; send the first cycle report | [Test plan](ANNOUNCEMENT-20261205.md#test-plan-for-each-election-cycle) | Within 24 h of the end of term 1 |

**What the bundle holds, in plain words.** The Dec 3 bundle holds: a manifest (your node name and label, the network, the tos commit and each file's SHA-256); your post-build preflight report (pass or fail per check, CPU flags, memory, free disk in GiB, your public IPv4); the clock line; the release `SHA256SUMS`, `BUILD-INFO` and `TOSCTL-BUILD-INFO`; your operator wallet's **public** address; your pool and the public inputs it was derived from; and `record.json` (your public consensus key, ADNL id and public IPv4:port). The Dec 4 bundle holds the manifest, the wallet address and the revision and checksum checks. **Never collected:** no mnemonic or seed phrase, no private key, no consensus seed, no vault file or credential, no password, no shell history, no environment variables, no other file, and no real name, e-mail address or ID document. The tool packs only these files and refuses to package anything that looks like private material (a best-effort check over free text, not a proof), and you can inspect it first with `tar -tvf bundle-<node>.tar`.

**Manual fallback.** If `bundle` cannot run on a host, the coordinator may accept the old separate submissions: the post-build preflight report, the clock line, `SHA256SUMS`, `BUILD-INFO`, `TOSCTL-BUILD-INFO`, the operator wallet address and `record.json` made with `testnet-operator.py record` ([OPERATOR.md §4](OPERATOR.md#4-staking-account-and-public-record)), and runs `testnet-elections.py pool` for that operator itself.

**Step 7: update to the final ceremony revision.** In the checkout from [OPERATOR.md §2](OPERATOR.md#2-host-requirements-clock-and-preflight), step 1, run the following. Both values come from the Dec 4 message.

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

- The `diff --name-only` output lists only `testnet/network/profile.json`, apart from Markdown files. If it lists anything else, the Dec 4 message must say what to do about it; if it does not, stop and ask the coordinator.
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

`--out-dir` must lie outside the tos-ops checkout (the tool refuses one inside it; `/root/tos-bundle` is the directory from [OPERATOR.md](OPERATOR.md#the-one-file-submission)). Send `bundle-<NODE_NAME>-final.tar` and its sha256. Never send a mnemonic, consensus seed, wallet key, vault credential or password.

## 4. Seat notification templates

Send exactly one to each applicant by **Dec 2 06:00 UTC**, privately, in English. `intake-apply` writes them ready to send (`notifications/`, section 1.1), filled in from `testnet_apply.py` with each applicant's values and the seat's pool owner address; only the coordinator handle is a placeholder unless `--coordinator` is given. The templates below are the manual fallback: replace every `<...>`. Do not include another applicant's name or details.

### 4.1 Seat confirmed

```text
Subject: TOS public testnet (December 5, 2026): your validator seat is confirmed

Hello <operator name>,

Thank you for registering. Your application meets the hardware requirement, and
you have external validator seat <n> of 20 for the TOS public testnet that starts
on December 5, 2026. Seats were assigned by the published rule: hardware first,
then the time your complete application reached us (your latest one before the
deadline, if you sent more than one).

This test checks real decentralization: the team runs one validator with the
same stake and weight as yours, so the network moves only while two thirds of
the elected validators are online. If more than a third are offline at once,
the network halts. If they come back before the term ends it may resume;
otherwise it is restarted from a new genesis. Please keep your node up
and tell us before any planned downtime.

One person or organization may hold only one seat under
VALIDATOR-REWARD-TERMS.md ("Eligibility"); seats found to share an operator
are judged under those terms, and bundle intake (`testnet-coordinator.py intake`)
already refuses a shared operator wallet, pool, ADNL id, consensus key or public IPv4.

Please reply by 2026-12-02 18:00 UTC (12-03 03:00 JST) with one line,
"I confirm seat <node> and that I operate no other seat in this test",
to confirm that you will take the seat and that you can be
reachable at genesis, <T in UTC>, and during the first election window,
<T + 12 h> to <T + 22 h> UTC. If you do not confirm by then, the seat goes to
the first standby seat in order.

The seat stays yours if your host passes the local preflight during
December 1-4. Please confirm these items with it:
<list from the worksheet's "confirm" and notes for this applicant, or "none">

Your node name is <node name>, your operator label is <operator label> and your
pool owner address is <pool owner address> (public; your staking pool is derived
on your host from it and your operator wallet). The coordination packet follows
in this message. It has the pinned tos commit, the tos-ops preparation revision
to build and prepare with, the disk floor and the full schedule. After the build,
send ONE file by 2026-12-03 12:00 UTC: bundle-<node name>.tar from
`testnet-operator.py bundle`. The final ceremony revision follows with the
genesis files on 2026-12-04 12:00 UTC; then send bundle-<node name>-final.tar
from `bundle --final`.

Your coordinator is <coordinator handle>. Send every file to them privately by
Discord direct message. The TOS team never logs in to your VPS, and nobody will ever ask you
for a key, a seed, a password or a payment.

The reward conditions are in the Validator Reward Terms and the reward acceptance
rules on the main branch of tosnetwork/tos-ops. A seat does not by itself qualify
you for the reward.
```

The generated standby notice requests the same one-seat declaration, using the
standby node name.

### 4.2 Waiting list (the overflow list)

```text
Subject: TOS public testnet (December 5, 2026): you are on the waiting list, position <p>

Hello <operator name>,

Thank you for registering. Your application meets the hardware requirement, but
all 20 external validator seats went to qualified applicants whose complete
applications reached us earlier, and <every standby seat was taken | a standby
seat needs at least 320 GiB free and your application stated less>. You are
number <p> on the waiting list.

How the waiting list works: a vacated validator seat goes first to the standby
seats, in order. A standby seat freed that way, or vacated, goes to the first
applicant on the list whose application stated at least 320 GiB free; once no
standby seat is left, a vacated validator seat goes to the first applicant on
the list, then the next, in application order. Seats can be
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
requirement published in the invitation, and the details in your application
(your latest complete one before the deadline) do not meet it:

<one line per failed item from the worksheet, for example:
 - 6 vCPUs; the requirement is 8 or more
 - 150 GiB free disk; the requirement is an SSD/NVMe with at least 160 GiB free>

The requirement is: 6 vCPUs or more; 12 GB RAM or more (at least 11 GiB visible
to the OS); an SSD/NVMe with at least 160 GiB free; a public IPv4 address or
approved UDP forwarding; hardware SHA-256 acceleration; Linux (Ubuntu 24.04 or
26.04 LTS) on x86-64 or arm64.

If you think a detected value is wrong, reply by 2026-12-02 18:00 UTC and we will
check it again. Changes made to a host after the registration deadline cannot be
taken into account for this test.

You are welcome to run an observer node after genesis, and to register for a
later test; ask your coordinator, <coordinator handle>.

Nobody will ever ask you for a key, a seed, a password or a payment.
```

For an applicant who was not eligible because they are not independent, or because the registration duplicates another, send the same template with that item only ("one operator holds at most one seat"; "the team's own members and contractors cannot take part"). For a late application, the item is "received after 2026-12-01 23:59 UTC".

## 5. After the seats are fixed (coordinator)

These follow [CEREMONY.md](CEREMONY.md), "Stake, weight and funding" and section 5.

0. **Bundle intake and replies (Dec 3).** File each received bundle as `bundle-<node>.tar` in one directory, under the seat that sent it (the node name from the roster, whatever the sender called the file). After each arrival, run the intake into a new output directory:

   ```bash
   python3 testnet/scripts/testnet-coordinator.py intake <BUNDLES_DIR> --roster <SELECTION_DIR>/roster.json \
     --tos-commit <TOS_COMMIT> --tos-root "$TOS_ROOT" --reference <REFERENCE-24.04.json> \
     [--reference <REFERENCE-26.04.json>] [--waivers <WAIVERS.json>] --out <INTAKE_DIR_n>
   ```

   The reference files come from the two team hosts' builds (step 5): `testnet-coordinator.py reference --release /var/lib/tos-build/release-<TOS_COMMIT> --out <REFERENCE.json>`. Ubuntu releases without a team reference are compared among their own bundles and noted as such. `<INTAKE_DIR_n>/status.md` is the table to read; `replies/<node>.txt` is the ready-to-send English reply for every failing or missing operator (what is wrong and how to fix it). Send each, wait for the corrected bundle, replace the file and run the intake again. Each operator's bundle is checked for: no preflight FAIL, `sha256`, `sha256-backend` and `disk` PASS, only recorded waivers; `clock ok`; checksums equal to the reference for the same Ubuntu release; a valid `record.json` whose pool derives from the operator wallet and the seat's pool owner; a seated node; no wallet, pool, ADNL id, consensus key or IPv4 shared with another bundle; no file outside the allowlist and nothing that looks like private material. At Dec 3 23:59 run it a last time with `--register --ceremony ./ceremony --fift "$TOS_ROOT/build/crypto/fift"`: that records every accepted pool through `testnet-elections.py pool` (the same derivation), and `intake.json` holds E and the accepted records for steps 1 and 4. On Dec 4 run `intake --final --accepted <INTAKE_DIR>/intake.json --prep-revision ... --final-revision ... --profile-sha256 ... --global-config-sha256 ...` on the final bundles.
1. Plan with the number of accepted records E:

   ```bash
   python3 testnet/scripts/testnet-coordinator.py plan --intake <INTAKE_DIR>/intake.json \
     --write <PLANNED-PROFILE.json>
   ```

   (`--external-validators <E> --standby-validators <S>` instead of `--intake` is the manual fallback.) It refuses when no plan exists, for E above 20 and for S above `elections.max_standby` (40). Copy the four `set_in_profile` values into `network/profile.json`: `elections.external_validators`, `elections.standby_validators`, `elections.bootstrap_wallet_tos` and `genesis.total_supply_tos` (at E = 20, S = 0: 20, 0, 420,841 and 421,841; at E = 5, S = 0: 5, 0, 120,241 and 121,241; at E = 20, S = 40: 20, 40, 1,222,282 and 1,223,282). The plan also simulates the standby rule: with every pool staking, no standby is elected while the 21 places are full; with one seat absent, the earliest standby is elected and every weight is equal. Every pool, the team's included, stakes one unit; the plan's `liveness` gives the stall threshold to announce (at E = 20: 14 of 21 validators must be online, 8 offline at once halt the network).
2. In the same profile change:
   - `host_requirements.roles.validator.min_disk_free_gib`: the floor from section 2, and the matching sentence in the `host_requirements` note;
   - `genesis.auth_network_tag`: `campaign_epoch`, `rule` and `value` for the new epoch (section 3.1), and the note;
   - `genesis.source_date_epoch`: T, and `status` and `status_note` for the new epoch.
3. Review and merge the profile change. Its merge commit on `main` is the final ceremony revision. Before sending it, check that `git diff --name-only <PREPARATION_REVISION> <FINAL_CEREMONY_REVISION>` (the whole repository) lists only `testnet/network/profile.json` and Markdown, and record the SHA-256 of its `testnet/network/profile.json` for section 3.3. If `main` gained other changes since the preparation revision, do not send that merge commit. Either commit the profile change directly on top of the preparation revision, push that commit and send it, or list the extra files in the Dec 4 message with what operators must do about them.
4. Pools (the team validator's with `testnet-elections.py pool`; the accepted external ones are already recorded by `intake --register`), manifest (the team validator's record as the only positional record, the genesis set of 1; `--intake <INTAKE_DIR>/intake.json` for the accepted seat and standby records, or `--external` and `--standby` once per record as the manual fallback; it also writes `standby-set.json`), genesis with `TOS_AUTH_NETWORK_TAG` set, global config, then publish (section 3.3). On Dec 5 onboard the team pool with `testnet-elections.py onboard --host --ssh-key` like any team host; it stakes one unit with max factor 3.0, the same as every external pool. Standby pools are onboarded like external ones (`onboard --no-host`); `testnet-elections.py` reads `standby-set.json`, funds them with the standby amounts and hands the operator `testnet-operator.py onboard ... --standby`, and `second-unit` sends the standby second unit. From term 1, run `testnet-coordinator.py standby-probe --targets <STANDBY-TARGETS.json> --global-config <global-config.json> --lite-client <RELEASE>/lite-client --out <standby-samples.jsonl>` at every sample time (00/04/08/12/16/20 UTC), with each standby's node name, public IPv4:30003 and the lite server key from its onboarding summary; it is read-only and is the standby availability measurement of the [reward acceptance rules](REWARD-ACCEPTANCE-20261205.md), section 8. `participants` treats standby pools as registered and flags a standby pool that stakes above the standby amount.
5. The team runs two hosts, each with a disk of at least 200 GB that passes the packet floor without a waiver, both on the pinned release:
   - **Team validator** (O1): the genesis set. `install-node.sh prepare --role validator`, a record and a pool like every validator, activated with `--genesis-ceremony`.
   - **Team full node** (O2): does not validate, registers no record and no pool. `install-node.sh prepare --role fullnode` and `activate --role fullnode` with the same global config; its operator JSON-RPC on loopback 8081 is the second team node that `signer-tally.py collect` and `check-handover.py` read through an SSH tunnel (they refuse fewer than two agreeing team nodes), beside the team validator's. Bring it up and synchronized before the first sample (term 1, T + 24 h).
   - **Reference builds** (Dec 1–2): both team hosts run Ubuntu 24.04 and build the pinned `tos` commit with `build-node-binaries.sh` and `build-tosctl.sh` exactly as operators do (OPERATOR.md §3; `--role fullnode` builds the same five binaries as `--role validator`). The two `SHA256SUMS` must agree with each other; the full node's is the reference that operators' 24.04 checksums are compared with on Dec 3. A 26.04 reference needs a 26.04 build host; until one exists, 26.04 operators' checksums are compared with each other and recorded as such.
6. **Staged funding and the seat registry (owner decision 68).** Onboarding funds each pool with one stake (`pool_tos`, 10,008 TOS); the second unit (10,002) goes out only after election 1's result is final: `testnet-elections.py second-unit --name <name>` for every onboarded pool, team and external, between T + 22 h and T + 36 h (CEREMONY.md §8.1, step 6). Before every election closes, run `testnet-elections.py participants`: it lists the open election's participants and flags any pool that is not a registered seat (`genesis-records.json`: the team pool and the seated external pools); exit 1 means a flag. A flag cannot be blocked on chain; announce it in the official channel and record it. **The test assumes fewer than 7 of the 20 owners collude; with staged funding, election 1 cannot be captured by funding alone.**
