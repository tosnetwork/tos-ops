> Historical archive. Use commands and paths at the revisions specified in this document.

# Individual reward acceptance rules · December 5–19, 2026 public testnet

**Status: replaced on 2026-12-24 by the [final rule](#final-rule-2026-12-24): everyone who took part receives the full reward.** Earlier status: **confirmed by the team on 2026-11-30; amended on 2026-12-19 in the participants' favor: the final feedback is no longer required (section 5), the read check R3 is waived for every seat, and the performance window R4 counts as met for every seat (section 3).** This document is what the [invitation](ANNOUNCEMENT-20261205.md) promises "before testing begins on December 5": the exact uptime threshold, how it is measured, the requested tests, the exceptions, the evidence and feedback required, and how to claim.

These rules decide only whether a participant's **testing work** qualifies. They do not change the status of the [Validator Reward Terms and Eligibility Policy](VALIDATOR-REWARD-TERMS.md), which remains a draft. Who may take part and be paid (age, sanctions, team members, identity and tax documents, individuals and organizations, one reward per individual or organization, a reward for every qualified validator seat and standby seat) is set by that policy, and where the two differ, the policy prevails. The collective [external participation milestone](ANNOUNCEMENT-20261205.md#external-participation-milestone) is a separate determination.

**December allocation:** the published seat list replaces individual seat
confirmations. There are no standby seats (S = 0) or waiting list this campaign;
section 8 is the general standby mechanism, not a December allocation. E is
confirmed on December 4 from the accepted December 3 23:59 UTC intake.

All times are UTC. "Term k" is the k-th elected validator set: it takes office at T + 24 h × k, where T is the genesis time in the coordination packet ([COORDINATION-PACKET-20261205.md](COORDINATION-PACKET-20261205.md)). A 14-day test has 13 terms.

## Final rule (2026-12-24)

**Every external operator who took part in the December 5–19, 2026 round with a machine receives the full reward of 1,000 mainnet TOS.** No other test or performance condition applies: uptime, report count, requested tests, upgrades and the leaving procedure do not reduce or remove it.

- **Took part** means that the operator's validator was in the elected validator set for at least one term, as the chain records it.
- **These 19 seats took part:** ext-01 to ext-18 and ext-20. There is no partial reward.
- **This rule replaces** the requirements A1–A5, R1–R8 and the uptime threshold in sections 1 to 5 and 7, the per-item judging in section 6, and every exemption granted under them. Those sections stay below as the record of the earlier rules; no result is judged by them any more.
- **Still in force:** the claim steps in section 6 (items 5 and 6) and the [reward policy](VALIDATOR-REWARD-TERMS.md): payment after mainnet launch, eligibility, identity and sanctions checks, one reward per individual or organization in each campaign, and disqualification for misconduct (policy section 7).
- **Missing from the list?** Tell the coordinator by the end of the dispute period in section 6, with your seat name and a term you were elected in.

## 1. Summary

A seated operator qualifies when **all** of the following are PASS (a standby seat's operator under section 8):

| # | Requirement | Threshold | Rationale |
| --- | --- | --- | --- |
| A1 | Onboarded in time | The Elector accepted the pool's stake in election 1 (for term 1), or in election 2 when election 1 was missed for an excused reason (section 4) | The test is about external validators carrying the network from the first elected term. |
| A2 | Uptime | **At least 85 %** of the assessed samples (section 2) show the validator elected **and** signing | 15 % of about 91 samples is 13: one outage of up to about a day, including a missed election and so one term out of the set (7 samples), fits; a second such outage or chronic absence does not. |
| A3 | No early stop | The validator keeps signing until the coordinator confirms the release. New staking stops only when the coordinator says so, following the leaving procedure in [OPERATOR.md §9](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#9-incidents-leaving-and-retirement) (section 3, R8). | Stopping a validator that is still in a set can halt the network, and every new stake renews its duties, so release needs a coordinated stop of new staking first. |
| A4 | Requested tests | R1–R8 in section 3 are PASS | Ties the reward to the [per-cycle test plan](ANNOUNCEMENT-20261205.md#test-plan-for-each-election-cycle). |
| A5 | Evidence and feedback | At least **4** cycle reports (section 5). The final feedback is no longer required (amended 2026-12-19) | Enough reports to cover the first term, the first stake recovery and the last week. |

Each requirement is recorded as PASS, FAIL or PENDING. Missing evidence stays PENDING, never PASS. A participant is QUALIFIED only when A1–A5 are all PASS.

## 2. Uptime: what is measured and how

### 2.1 What chain data can show

The coordinator reads the chain only through the team's own nodes (it never touches an operator's host). From them it can verify, per validator:

1. **Accepted stake.** The Elector's record of the pool's stake for an identified election ([CEREMONY.md](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/CEREMONY.md), section 8.1 and "Election task history").
2. **Elected-set membership.** ConfigParam 34 at each term-start key block, and ConfigParam 32 after it. `check-handover.py collect` and `verify` already read and compare these across at least two nodes.
3. **Signing.** Every masterchain block has a finality certificate holding ceil(2N/3) ML-DSA-44 signatures from the set the block's header names. `check-handover.py verify` checks every signature against that set and computes the signer list of each certificate. A signature from a validator in a verified certificate proves that the validator was online, synchronized and voting at that block.

A certificate carries a quorum, not every member, so one certificate without a validator's signature proves nothing. The measure is therefore **coverage over a window**: whether a validator signed at least one verified certificate among many consecutive blocks.

What chain data cannot show: a validator's local head, restarts, disk or clock. Those come from the operator's own reports (section 5) and count as supporting evidence, not as uptime.

### 2.2 Samples

- **Sample window:** 600 consecutive masterchain blocks (about 5 minutes at about 2 blocks a second), read from at least two team nodes that agree on every block.
- **Schedule:** one window at 00:00, 04:00, 08:00, 12:00, 16:00 and 20:00 UTC every day, from the start of term 1 to the end of the test. That is 6 a day, 78 for 13 terms. Each term's handover window (600 blocks from the block at the term's `utime_since`) is an additional sample for that term: about 91 samples in all.
- **A sample counts for a validator** when its pool is in that block range's validator set (the header-selected ConfigParam 34) and its signature is in at least one verified certificate in the window. In a handover sample only the incoming set counts (the set whose `utime_since` is the sample start, and the blocks it selects), so a signature on the outgoing set's last blocks gives no credit for the new term.
- **Assessed samples** are all samples from the start of term 1 to the end of the test, minus excused samples (section 4). A sample in a term the validator was **not elected** to is assessed and counts as missed unless the non-election is excused: an offline validator leaves the set at the next election, and that must not hide the outage.
- **Uptime = counted samples / assessed samples.** The threshold is 85 % (A2). Example: with 91 assessed samples, at least 78 must count (ceil(0.85 × 91) = 78).
- **Rationale for 4 h and 600 blocks:** a 4 h grid catches any outage longer than 4 h, and the 600-block window makes it very unlikely that a validator that is voting is absent from every certificate. A shorter grid adds RPC load on the team nodes without changing the result for real outages.

### 2.3 Measurement tools

- **Per-validator signing is measured with [`signer-tally.py`](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/scripts/signer-tally.py)** (`schedule`, `collect`, `tally`, `summary`; see [README.md, "Tallying signers per validator"](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/README.md#tallying-signers-per-validator-uptime-samples)). It reads each sample read-only through two team nodes and verifies every certificate against the header-selected set with `check-handover.py`'s verification. It records each sample's per-validator result (`in_set`, `signed_any`) in an append-only ledger, and `summary` computes A2 from the ledger, the schedule and the coordinator's excuses file. It judges a sample only when every block in the window has a verified certificate; otherwise the sample stays PENDING.
- **Samples are collected live.** Nodes serve certificates only while they keep consensus data (about 24 h on this profile), so `collect` runs from a timer at every sample time and before each handover, and a missed collection stays PENDING and is never backfilled. The coordinator follows [README.md, "Coordinator procedure: collect live, never backfill"](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/README.md#coordinator-procedure-collect-live-never-backfill).
- Elected-set membership and accepted stakes are read with the existing tools: `check-handover.py collect` and `verify` (ConfigParam 34 and 32 at each handover), the Elector and ConfigParam reads in `testnet-elections.py`, and `watch-testnet.py` for chain progress.
- A sample that has been collected but not yet judged by the tally is PENDING, and so is the uptime result that depends on it. No sample is counted as signed or missed without a verified result.

## 3. Requested tests (from the per-cycle test plan)

Each item cites the [test plan for each election cycle](ANNOUNCEMENT-20261205.md#test-plan-for-each-election-cycle).

| # | Requested test | PASS when | How often |
| --- | --- | --- | --- |
| R1 | **First cycle**: onboarding, stake acceptance and the first handover | A cycle report for term 1 (or term 2 under an excused A1) with stake acceptance, the handover result and the active-set membership | First cycle, as the plan says |
| R2 | **First stake recovery**: the cycle after the first, without reconfiguring the wallet | A cycle report that records the recovery of the term-1 stake (due at the start of term 2 + 6 h) as PASS, or the coordinator's on-chain reason it is still held | Second cycle, as the plan says |
| R3 | **Read check before and after a handover**, as separate runs | Both runs reported with UTC time, successes/20, median and p95, first and last heads | **Waived for every seat** (amended 2026-12-19): a seat without the two runs still passes A4. Originally: at least once during the test |
| R4 | **Coordinated performance window**, when the coordinator schedules one while the validator is elected | Local snapshot just before and after the window, and the read check when requested, in a report | **Counts as met for every seat** (amended 2026-12-19): not every window of December 12 was announced to operators before it ran, so the snapshots could not be required. Originally: every window scheduled for an elected validator; not applicable otherwise |
| R5 | **Clock** | Every cycle report includes the `check-clock.py` line from the report's UTC time; any `clock NOT OK` was reported to the coordinator when seen | Every report |
| R6 | **Mandatory upgrades** announced in the official channel | Applied by the announced deadline, in the slot the coordinator scheduled | Every mandatory upgrade |
| R7 | **Incident reporting** | A node outage, failed election step or low disk was reported with the UTC time, node name, pool address and last head, at the latest in the next cycle report | Every incident |
| R8 | **End of test and leaving**, following the leaving procedure in [OPERATOR.md §9](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#9-incidents-leaving-and-retirement) | Last cycle report sent. New staking stopped when the coordinator said so, and not before. The validator kept signing through all current and pending duties until the coordinator confirmed that none remain and the held stakes are recovered. The host was then retired with `retire-host.sh` as instructed. **FAIL** if the validator stopped signing before the release, or if new staking stopped before the coordinator's instruction (an excused case under section 4 aside). | Required |

An item the coordinator did not schedule for a participant (for example R4) is recorded NOT APPLICABLE and does not block qualification.

## 4. Exceptions

An excused sample is removed from the assessed samples (it neither counts nor counts against). Excuses are recorded with the reason and the evidence.

| # | Exception | Effect |
| --- | --- | --- |
| X1 | **Network-wide stall**: the masterchain does not advance during the window, or an election closes with no next validator set, from the moment the coordinator announces the stall until it announces that the network continues. This includes a stall caused by validators, external ones included, going offline at the same time so that more than a third of the elected weight is missing | Excused for every validator that was online when the stall began. A validator counts as online then if any verified certificate in the hour before the last masterchain block carries its signature (a certificate holds a quorum, not every member, so a shorter look-back is not evidence of absence). A validator with no such signature is not excused: its stall samples count as missed. A borderline case (for example signatures only early in that hour, or an operator report that its node was up) goes to the shared-absence review below before it is recorded |
| X2 | **Team-caused outage**: the team's validator, its full node, a DHT host or the coordinator's node is down so that the sample cannot be read, or the coordinator's funding, pool deployment or stake-principal transfer for that pool came after the window it was needed for | Excused for every affected validator |
| X3 | **Coordinator-scheduled downtime**: an upgrade slot, restart or recovery exercise the coordinator scheduled for that validator | Excused for that validator, inside the scheduled slot plus 1 h |
| X4 | **Election outcome not caused by the operator**: the stake was submitted in the window but not elected for a reason the coordinator traces to the Elector or the configuration (for example a postponed election) | Excused for the terms affected |
| X5 | **Restart from a new genesis**: the samples between the announced stall and the new genesis. In the 2026-12-03 rehearsal on a local PQ network, the chain stopped as soon as more than one third of validator weight went offline and resumed by itself 234 seconds after those validators returned: an 18-minute halt within one term, with no manual step. A halt spanning an election window or the end of a term remains exception X5: the coordinator decides within 12 hours whether to restart from a new genesis. | Excused for everyone except a validator that X1 does not excuse, whose samples in this period count as missed; assessment continues on the new network after the replacement seat list and genesis records are published |
| X6 | **Test ended early by the team** | The thresholds apply to the period that ran |

**How a stall is recorded.** During a stall no blocks are made, so `signer-tally.py` judges none of its samples and leaves them PENDING; nothing is inferred. The coordinator records the outcome explicitly in the excuses file, one entry per stalled sample: an X1 (or X5) entry naming the validators that were online, which excuses them, and an X1 (or X5) entry with `"effect": "missed"` naming each validator that was not, with the reason and the evidence (the signatures found, or not found, in the hour before the halt). `summary` then counts those samples as missed for that validator, shows the reason and evidence, and refuses such an entry for a sample it judged.

**Not excused:** a VPS provider outage, a host reboot, a full disk, a clock fault, a missed upgrade, or a maintenance period the operator chose. The 15 % allowance in A2 covers these. Telling the coordinator before planned maintenance is still required (R7), because it lets the coordinator check quorum.

A validator whose operator reports show its services active and its head agreeing with a reference node, but which is absent from every certificate in a sample, can ask for a review within the dispute period (section 6). The coordinator then checks whether the absence was shared by other validators at the same time (a measurement problem, excused for all affected) or not (the sample stays missed).

## 5. Evidence and feedback

- **Cycle reports:** the [report template](ANNOUNCEMENT-20261205.md#send-one-report-per-observed-cycle), plus the `check-clock.py` line (R5). **At least 4 reports**, of which one covers the first cycle (R1), one the first stake recovery (R2), and one a term that starts on or after 2026-12-15. Send each within 24 h of the end of the cycle it describes.
- **Final feedback: no longer required** (amended 2026-12-19). The cycle reports in the [reports repository](https://github.com/tosnetwork/testnet-reports) are the evidence the team reads, and A5 is judged on them alone. A note on what failed, what was unclear or what should change before mainnet is still welcome, in a report's "Incident or unresolved item" line or as an issue in tos-ops; it does not affect qualification.
- **Send privately** to your coordinator, as for the other records. Never include a mnemonic, consensus seed, wallet key, vault credential or password.
- Evidence is judged against chain records: a report that contradicts the chain is corrected by the chain, and fabricated or altered evidence disqualifies (policy section 7).

## 6. Decision, disputes and claim

1. **Per-participant record.** For each seated operator the coordinator records A1–A5, R1–R8, the counted and assessed samples, every excuse with its reason, and the evidence references (public block ids, election ids, report receipt times). The record holds public data and the operator name only.
2. **Notification.** By **2027-01-05**, the coordinator tells each participant their result: QUALIFIED, NOT QUALIFIED (with the failed items) or PENDING (with what is missing).
3. **Dispute.** Within **14 days** of that notification, a participant may send evidence that a sample or item was judged wrongly. The coordinator re-judges once and records the outcome; that decision is final for the testing work.
4. **Publication.** The team publishes the number of qualified participants and the basis, without private data.
5. **Claim.** Nothing is claimed now and nothing is collected now. After mainnet launch, the paying entity publishes the claim instructions and a claim window of at least 90 days in the official channels and notifies each qualified participant at their registered contact handle. Identity verification, sanctions screening, tax forms and the payment address are completed then, through the announced channel only ([policy](VALIDATOR-REWARD-TERMS.md) sections 4 and 6). Keep your contact handle current with your coordinator until then.
6. **What never happens:** nobody asks for a key, seed, password or payment, in any channel, at any stage.

## 7. Summary of the values

| Item | Value |
| --- | --- |
| Uptime threshold (A2) | 85 % of assessed samples (ceil(0.85 × assessed) must count) |
| Sample window and schedule (2.2) | 600 blocks, every 4 h at 00/04/08/12/16/20 UTC, plus each handover |
| Not elected counts as missed unless excused (2.2) | Yes |
| Minimum cycle reports (A5) | 4, including first cycle, first recovery and one term from 2026-12-15 |
| Final feedback deadline | none: no longer required (amended 2026-12-19) |
| Result notification | by 2027-01-05 |
| Dispute period | 14 days after notification |
| Exceptions X1–X6 and the not-excused list | As in section 4 |
| Standby seats (section 8) | S = 0 this campaign; general rule only. While a standby: a sample counts when its lite server was synced (newest block at most 60 s old). From its promotion: the seat's rules. One availability figure, the same 85 % |

## 8. Standby seats (owner ruling 2026-12-01)

**Not used in December:** S = 0, no standby seats and no waiting list. The
following general rules apply only to a campaign that allocates standbys; they
remain documented so the mechanism is not lost. A **standby seat** runs the validator role with a public lite server and the archive of the whole test. Its pool holds no stake until the coordinator promotes it into a vacated seat (standby #1 first, CEREMONY "Vacancy and promotion"); from its promotion on it is a validator seat in every respect. A standby operator qualifies for the same 1,000 TOS when all of the following are PASS:

| # | Requirement | Threshold |
| --- | --- | --- |
| S1 | Onboarded in time | The onboarding summary (`testnet-operator.py onboard --standby`, with the lite server's public key) by T + 20 h, with the election task active on the unfunded pool |
| S2 | Availability | **At least 85 %** of the assessed samples count. The samples are those of section 2.2 (00/04/08/12/16/20 UTC and each handover), from the start of term 1 to the end of the test. While a standby, a sample counts when the coordinator's `standby-probe` found its lite server answering with a newest masterchain block at most 60 s old. From the first term after its promotion, a sample counts exactly by the validator rule of section 2.2; the samples between the promotion and that term count by the lite server rule |
| S3 | No early stop | The node and its lite server stay up until the coordinator's release; once promoted, as A3 |
| S4 | Requested tests | Once promoted, R1, R2, R4 and R8 for the terms it was elected to (NOT APPLICABLE otherwise); R5, R6 and R7 always; R3 is waived as for validators (amended 2026-12-19) |
| S5 | Evidence and feedback | As A5 |

- **Promotion.** A promoted standby is judged from its promotion on by the seat criteria (section 2); its standby days before then count under S2's lite server rule.
- **A vacated seat.** December has S = 0: a missed election does not vacate the seat, the coordinator does not run `vacate`, and the pool keeps its principal so the operator can stake again in the next election. Missed samples count under the normal availability rule (section 2.2), with the same exceptions as before; no automatic pro-rata reduction applies. Only in a campaign that allocates standbys does a seat with no stake at the check before close, and no recorded exception, go to standby #1 permanently with pro-rata payment for the vacated operator ([policy](VALIDATOR-REWARD-TERMS.md) section 2, "Losing a seat"). Voluntary withdrawal under policy section 8 is unchanged.
- **How the standby sample is measured.** `testnet-coordinator.py standby-probe` runs at each sample time from the coordinator's machine. It connects, read-only, to each standby's public lite server (the address and public key from its onboarding summary), runs `lite-client -c last` and records the newest masterchain block it reports and its age. It never logs in to the host and reads nothing private. A missed probe stays PENDING and is never backfilled.
- **Days elected count as validator days.** A term in which the promoted standby was elected is judged exactly as a validator seat's term (section 2.2); the two kinds of sample add up to one availability figure.
- **Pro rata and withdrawal** ([policy](VALIDATOR-REWARD-TERMS.md) section 8) apply to standby seats exactly as to validator seats.
- The exceptions of section 4 apply; an outage of the coordinator's probing machine is a team-caused outage (X2) for every standby sample it misses.
