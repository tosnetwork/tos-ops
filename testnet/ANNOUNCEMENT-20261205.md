> Historical archive. Use commands and paths at the revisions specified in this document.

# TOS Public Testnet Validator Invitation · December 5, 2026

We invite external operators to run a validator in the next TOS public testnet. You register before genesis and join the validator set from the first election: it is open from 12 to 22 hours after launch, and the elected set takes office 24 hours after launch. You can apply even if you are new to TOS and have no wallet or tokens. You will need a Linux VPS you administer, time to prepare it before launch, and to be available for the first election. This is a new network with its own genesis; it does not continue any earlier TOS testnet.

## Official schedule (JST / UTC+9)

| Date | Activity |
| --- | --- |
| November 23, 2026 | Registration opens |
| December 2, 2026, 08:59 JST (December 1, 23:59 UTC) | Application package deadline ([How to apply](APPLY.md)) |
| December 2, 2026 | Seats published in the [seat list](network/seats-20261205.json); nothing to confirm |
| December 3, 2026, 21:00 JST (12:00 UTC) | One bundle after the build |
| December 4, 2026 | Final bundle; preparation and coordination |
| December 5, 2026 | Public testnet starts |
| December 19, 2026 | Public testnet ends |

**Testing duration: 14 days (December 5–19, 2026).** Genesis is scheduled for December 5 00:00 UTC, term 1 for December 6 00:00 UTC, and the end for December 19 00:00 UTC; verify the final packet before activation. The dates above are Japan Standard Time (JST, UTC+9); election times and your reports use UTC.

**This document is the authoritative version.** Read this invitation, the [operator guide](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md) and the [reward terms](VALIDATOR-REWARD-TERMS.md) on the `main` branch of `tosnetwork/tos-ops`. Copies on any other branch, in chats or in older posts may be out of date. During December 1–4 the coordinator gives you the exact `tos` and `tos-ops` commits to build and run. Those pinned commits are what you install, even if `main` moves on afterwards.

### What changed since the first version

If you read an earlier copy, check these changes:

- **How to apply.** Every applicant, including those who registered by message before November 30, sends **one application package** made by `testnet-operator.py apply` by **2026-12-01 23:59 UTC**. It detects your hardware and asks a few questions; it holds no IP address, wallet or key. The seats are published on December 2 in the [seat list](network/seats-20261205.json), with nothing to confirm; this campaign has no standby seats (S = 0) or waiting list. A seated operator then sends **one file** after the build, by December 3 12:00 UTC, and a final one on December 4. See [How to apply](APPLY.md).

- **Election schedule.** The first election is now open from **12 to 22 hours after launch**, and the first elected set takes office **24 hours after launch**. It used to open about 5 hours after launch. After that, every elected set serves **24 hours**, instead of 2 hours. See [Activate and join the first election](#activate-and-join-the-first-election).
- **Disk.** Plan for **at least 160 GiB free**. A 250 GB SSD/NVMe is recommended, and 200 GB is the minimum. The first version said 60 GiB free.
  - **Why it went up:** the earlier figure came from a 4-validator network. Each finality certificate carries signatures from two thirds of the validators, and each post-quantum signature is 2,420 bytes. A set of 20 validators needs 14 signatures per certificate, about 4.7 times the three-signature basis of a 4-validator set. Block archives are also kept about twice as long as first assumed.
  - **The 160 GiB estimate also covers a set of 20 validators.** The final floor is set in the December 1–4 packet, from the number of validators who actually register, and is not set below what that set needs. A smaller set needs less.
  - **If you already rented a smaller disk,** most providers let you enlarge it or attach a volume without moving to a new server. Do that rather than replacing the host. Ask your coordinator if you are unsure.
  - A 160 GB disk is below the full-set minimum, because it cannot leave 160 GiB free once the system and the build are installed. See step 2 of [Register and prepare your VPS](#register-and-prepare-your-vps).
- **Clock.** NTP must stay on for the whole test, and the clock must stay within 100 ms (step 4 below).
- **Reward terms.** One set of reward terms applies to every participant in every country: the [policy](VALIDATOR-REWARD-TERMS.md).

## Registration, launch and reward conditions

**Pre-launch recruitment threshold (December 1).** At least **five distinct independent external validator applicants** must send an application package by the December 1, 23:59 UTC deadline and be confirmed as credible candidates. The TOS organizer, team-controlled nodes and duplicate accounts operated by the same person do not count. **If fewer than five qualify by the deadline, this public test campaign will not proceed, and no rewards will be paid under this campaign.** Five applications are a minimum recruitment gate, not proof of test success or a guarantee of launch; technical and safety readiness must also be confirmed.

**External-participation success threshold.** The technical milestone requires **at least five independent external operators** to successfully synchronize nodes, have their stakes accepted by the Elector, enter an elected validator set, and actually perform validation duties during an elected term. One operator counts once regardless of how many VPS instances, wallets, pools, or validators they operate. The coordinator verifies the results against chain records and supporting operational evidence. See the [external participation milestone](#external-participation-milestone).

**Individual reward is a separate determination.** **Changed on 2026-12-24: every operator who was elected for at least one term receives the full reward** ([final rule](REWARD-ACCEPTANCE-20261205.md#final-rule-2026-12-24)). The conditions in this paragraph on uptime, tests and evidence no longer apply. The announced reward is **1,000 mainnet TOS per qualified participant**, an individual or an organization, paid **after the mainnet launch**, and not paid in testnet tokens. Registering, preparing hardware, or appearing in an election does not automatically qualify anyone. Individual eligibility requires approved onboarding, participation during the assigned **14-day test**, acceptable node uptime and synchronization, completion of requested tests, and supporting evidence/feedback. The team will publish the exact uptime threshold, acceptance method, exceptions and claim instructions **before testing begins on December 5**. Until those rules and the participant's results are verified, individual reward qualification is pending. A participant running multiple nodes cannot claim more than one participation reward, and an individual who takes part for an organization cannot also claim one as an individual. The collective success threshold does not by itself determine anyone's individual reward outcome.

**Where the reward comes from.** The reward is funded from the staking rewards that validators operated by the TOS team earn on mainnet. It is not a new issuance or an allocation from the genesis supply, and it does not change the token economics. It is paid out as those rewards accrue, so payment starts after mainnet launch and may arrive in instalments; mainnet has no fixed launch date, and if it has not launched by December 31, 2027, or the paying entity announces before then that it will not launch, no reward is payable. **Every participating validator can receive the reward (owner ruling 2026-12-01):** each qualified external seated operator receives 1,000 TOS. The final seat count comes from the December 3 23:59 UTC intake and is confirmed on December 4; there are no standby seats or waiting list in this campaign.

**Eligibility, tax and terms.** One set of rules applies to every participant in every country: the [Validator Reward Terms and Eligibility Policy](VALIDATOR-REWARD-TERMS.md). It is a draft and will be final before December 5. If it and this invitation differ on any matter the policy covers, the policy wins.

- **U.S. persons are not excluded.** U.S. citizens and U.S. tax residents must meet the same eligibility conditions as everyone else.
- **Who can take part:** individuals and organizations, one reward each (see the policy).
- **Who cannot take part:**
  - sanctioned persons, and people located in or resident in a country or region under country-wide or region-wide sanctions (see the policy);
  - the team's own members and contractors.
- **Before payment:**
  - identity verification, which enforces one reward per individual or organization and sanctions screening;
  - a tax form, only where the law that applies to the paying entity requires one;
  - a mainnet address you control.

  These are collected only after mainnet launch, through an announced channel. Nobody will ever ask you for a key, a seed or a payment.
- **Tax is your responsibility.** The campaign is open worldwide, and at this stage TOS has no market price and no value in any fiat currency. Each participant, individual or organization, reports the reward under the law of its own country or region. Many tax authorities, the U.S. IRS among them, treat tokens received for services as income at their market value when received. The paying entity may report payments to tax authorities and withhold tax where the law requires. Nothing here is legal or tax advice.
- **No legal conclusion yet.** No conclusion has been reached that the reward complies with the law of any particular jurisdiction. The token's classification, the reward source, the paying entity and the services terms are not yet settled, and the policy may change for a jurisdiction where the law requires it.
- **Changes to the campaign.** The team may change or cancel this campaign before December 5 by announcing it in the official channels. After that, the team changes the published rules only to correct errors or where the law requires it, and every change is announced. A change that reduces your reward or adds conditions applies only if the law requires it; if you do not accept it you may withdraw and are paid pro rata for your verified test days.

**Costs and key safety.** No TOS purchase or mainnet deposit is required. Testnet TOS has no value, and the testnet may be paused, reset or ended early. Participants cover their own VPS and networking costs unless separately agreed. Never send the coordinator, support staff, or other participants your mnemonic, consensus seed, wallet private key or vault credentials.

**Your data.** The team keeps your operator name, contact handle, time zone, VPS public IP address and the public records you send, only for the purposes in section 9 of the [policy](VALIDATOR-REWARD-TERMS.md): running this test, verifying results, one reward per individual or organization, sanctions screening, tax compliance and paying rewards. Public chain data stays public. Test data needed for rewards is kept until your reward is paid or forfeited; see section 9 of the policy for deletion.

## Start here

Send your application package by December 1, 23:59 UTC ([How to apply](APPLY.md)). If you get a seat, find your entry in the [seat list](network/seats-20261205.json), work through the VPS setup and wallet creation below, and send one bundle by December 3, 12:00 UTC and the final bundle on December 4. After launch, use the [election-cycle test plan](#test-plan-for-each-election-cycle) and send your results to the coordinator.

## What you will run

A validator is a server that synchronizes the chain and uses a consensus key to participate in block validation during its assigned term. An operator wallet pays the transaction fees for election and stake recovery messages. A separate staking pool holds the principal and is your validator's on-chain identity.

You can start with a zero-balance wallet. The coordinator allocates testnet TOS for operator fees and provides the stake principal through the pool owner. You create and control your operator wallet and consensus key on your own VPS. The coordinator manages the pool-owner wallet. Participation requires no token purchase or mainnet deposit.

## Register and prepare your VPS

1. Apply with one application package: on the VPS, run `testnet-operator.py apply` from the tos-ops preparation revision, check the file with `tar -tvf`, and send it by Discord direct message to your coordinator by **2026-12-01 23:59 UTC** ([How to apply](APPLY.md)). It asks your Discord handle, operator label, whether you apply as an individual or an organization, time zone, availability and independence, and detects the hardware itself; it holds no IP address, wallet or key. The official Discord entry is https://discord.tos.network. Never submit passwords or private keys. Ask for help if you have never prepared a Linux server. The seats are published on December 2 in the [seat list](network/seats-20261205.json); there is nothing to confirm.
2. Use a dedicated VPS with Ubuntu 24.04 LTS or 26.04 LTS (the host build is verified on both; a later LTS release after confirming it with the coordinator), sudo access, provider console access, and a public IPv4 address or approved UDP forwarding. **Recruitment requirement: 6 vCPUs or more, 12 GB RAM or more (at least 11 GiB OS-visible memory), and an SSD/NVMe with at least 160 GiB free.** Allow capacity for database growth, logs and snapshots (a 250 GB or larger SSD/NVMe recommended, 200 GB at least: the 20-validator estimate is about 128 GB of disk at once, including logs and binaries), with at least 200 Mbps symmetric bandwidth and about 70 TB of monthly transfer in and out combined, unmetered preferred. (Corrected on 2026-12-06 from 10 Mbps, which was far too low. Validators measured on this testnet use 110 to 130 Mbps in and 70 to 80 Mbps out on average, with peaks above 200 Mbps; see [Bandwidth](https://github.com/tosnetwork/tos/blob/main/doc/Validator.md#bandwidth).) If elections stall, the database grows quickly; see [If elections or block production stall](#if-elections-or-block-production-stall). The automated preflight checks the same **6 vCPU** minimum. Hardware SHA-256 acceleration is required. If you use arm64, confirm the supported build or release artifact with the coordinator before proceeding. [CPU requirements](https://github.com/tosnetwork/tos/blob/main/doc/Validator.md#cpu-instruction-set)
3. The published seat list, [`network/seats-20261205.json`](network/seats-20261205.json), gives your node name, operator label and pool owner address, and the pinned `tos` and `tos-ops` commits. Install the pinned operations bundle, synchronize the system clock, and prepare the validator and `tosctl` using the operator guide. You build the node and `tosctl` from source on your VPS; allow an hour or more for the build, and keep the build directory under `/var/lib/tos-build` until the coordinator has compared your release checksums. Allow inbound UDP 30001 and 31001 in both the provider and host firewalls. Keep console TCP 30002 closed to public traffic, and keep RPC 8081 and metrics 9100 on loopback. **The TOS team never logs in to, or runs commands on, your VPS.** You build, configure and run your node yourself, by hand or with the tos-ops scripts, and send the coordinator only the one bundle the operator guide describes, which holds public information only. Do not give the team SSH or any other access, and do not run a command someone sends you unless it is in the operator guide or you understand what it does. Keep private keys and passwords private. Then check the host yourself after the build; the report goes into your bundle:

   ```bash
   sudo python3 /opt/tos-testnet/scripts/preflight.py --local --name <YOUR_NODE_NAME> \
     --role validator --public-ip <YOUR_VPS_PUBLIC_IPV4> --out /tmp/preflight-<YOUR_NODE_NAME>.json
   ```

   Fix every FAIL and rerun with a new `--out` file. The UDP line stays a warning until a probe from outside proves your ports are reachable; forwarding applicants must prove this themselves from another machine with a public IPv4, using the same tos-ops preparation commit, and include the listener's complete post-build report in the December 3 bundle. The coordinator does not send these probes. [Host preparation, preflight and the UDP probe test](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#2-host-requirements-clock-and-preflight)

4. **Keep your clock on NTP for the whole test.** Validators join from many time zones, and consensus reads each machine's clock, so every validator must keep its clock disciplined by NTP (ntpsec, which the setup installs and configures) with a selected time source, at all times and not only during setup, within 100 ms of NTP time. All testnet times are **UTC**, whatever your local time zone; your VPS may keep any time zone setting. Check it every day and after every reboot, and set the 10-minute alarm from the operator guide:

   ```bash
   python3 /opt/tos-testnet/scripts/check-clock.py
   ```

   Expected: one line starting `clock ok:` and exit status 0. A `clock NOT OK:` line means your validator's votes lag (a clock behind) or its blocks are held back by the others (a clock ahead): fix it and tell the coordinator. The first activation of the node and the start of the election service refuse a clock that fails this check; restarts and reboots are not gated, so keep checking daily. [Clock](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#2-host-requirements-clock-and-preflight)

## Create your first operator wallet

After installing `tosctl`, run this on your VPS. Replace the placeholder with the node name assigned by the coordinator.

```bash
NODE_NAME='<YOUR_NODE_NAME>'
sudo /opt/tos-testnet/scripts/init-operator.sh --name "$NODE_NAME" --wallet-only
```

Wait for the command to finish. The final line prints `op-<YOUR_NODE_NAME> <WALLET_ADDRESS>`. The wallet key stays in the operator vault on your VPS. Keep the vault, `/etc/tos/tosctl.env`, wallet keys and consensus seed private.

**Then send one file.** `testnet-operator.py bundle` derives your staking pool (your **validator ID**) on your VPS from your public wallet address and your pool owner address from the [seat list](network/seats-20261205.json), creates your public validator record, and packs it with the post-build preflight report, the clock line and the build checksums into `bundle-<YOUR_NODE_NAME>.tar`. Inspect it with `tar -tvf` and send it with its sha256 to your coordinator by **December 3, 12:00 UTC**. It holds no mnemonic, seed, private key, vault credential or password, and the tool refuses to package anything that looks like one. The commands, and exactly what the file holds: [the one-file submission](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#the-one-file-submission). On December 4, after the final ceremony revision arrives, send the final bundle (`bundle --final`).

If the coordinator asks you to use the manual fallback instead, the coordinator derives the pool from your public wallet address and sends you the pool address; confirm that it used your wallet address, then create your public validator record on the same VPS. Replace the three placeholders before running the commands.

```bash
VALIDATOR_ID='<POOL_ADDRESS_FROM_COORDINATOR>'
OPERATOR_LABEL='<YOUR_OPERATOR_LABEL>'
PUBLIC_IPV4='<YOUR_VPS_PUBLIC_IPV4>'
sudo -u tos python3 /opt/tos-testnet/scripts/testnet-operator.py record \
  --db /var/lib/tos/validator \
  --seed /var/lib/tos/validator/keys/pq-consensus.seed \
  --validator-id="$VALIDATOR_ID" --operator "$OPERATOR_LABEL" \
  --address "$PUBLIC_IPV4:30001" --out /tmp/record.json
```

Send **`/tmp/record.json`** to the coordinator and confirm receipt and validation before genesis. If you need to view the public record first, run `sudo -u tos cat /tmp/record.json`. If a command fails, send the error and stop at that step until the coordinator helps you resolve it. It contains your public identity and network address. Run this consensus identity on only one host. [Wallet, staking pool and validator record instructions](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#4-staking-account-and-public-record)

## Activate and join the first election

1. **Verify the genesis packet.** The coordinator supplies the global config, public genesis files, expected zero-state identity and a SHA-256 checksum for the config over a separate authenticated channel. Verify the checksum and activate the validator during the agreed window. [Activation commands](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#5-activate-and-verify-custody-and-synchronization)
2. **Confirm synchronization.** Check that the node service is active, the custody log names your pool, and your local chain head advances after launch. Ask the coordinator to compare your node against a reference node for network identity and agreement on a recent block.
3. **Onboard for elections.** The coordinator funds your operator wallet, deploys and funds your pool from the pool owner, and then sends you the pool and owner addresses. You then run the onboarding on your own VPS. It checks the pool on chain, configures `tosctl` for it, confirms that your node's custody names the pool, and starts the election service. It is safe to rerun.

   ```bash
   sudo python3 /opt/tos-testnet/scripts/testnet-operator.py onboard --name <YOUR_NODE_NAME> \
     --pool=<POOL_ADDRESS> --owner=<POOL_OWNER_ADDRESS> --out /tmp/onboard-<YOUR_NODE_NAME>.json
   ```

   Send `/tmp/onboard-<YOUR_NODE_NAME>.json` to the coordinator, who checks the result on chain. The election service submits the pool's stake during the window. [Election onboarding and wallet balance check](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#6-onboard-for-elections)
4. **Confirm your term.** Ask the coordinator to verify that the Elector accepted your pool's stake for the first election and that your pool appears in the active validator set once the new term starts.

Each elected set serves **24 hours**. The first election opens **12 hours after genesis**, accepts stakes for **10 hours** (until 22 hours after genesis), and hands over to the elected set **24 hours after genesis** if the election succeeds. After that, an election opens every 24 hours, 12 hours before each handover, and closes 2 hours before it, so the window is longer than a night anywhere and every time zone has waking hours inside it; a 14-day test has about 13 terms. A stake is returned 6 hours after its term ends. All times are UTC. Plan your availability using the final times confirmed by the coordinator.

### How the network depends on you

This test is meant to show whether the network runs when it is really decentralized. The launch set is the team's **one** validator, so the chain starts without waiting for anyone. From the first election on, the team runs one validator with **ordinary weight**: it stakes the same amount as every external validator, and every elected validator carries the same voting weight. A block is final only with at least two thirds of the weight. **With 2 or more external validators elected, the external validators can finalize blocks without the team, and the team can never finalize alone.** For N = 1 + E elected validators, ceil(2N/3) must be online; at N = 20 that is 14 online, and 7 offline halt the chain. Staking more buys no extra weight: every pool counts at most one unit and holds exactly one seat, so a group of operators acting together has only as many votes as it has seats (at N = 20, 7 could halt the network and finalizing needs 14). The election service stakes as soon as each window opens, 12 hours before the next term, so a validator that fails after that is in the next set too: it counts as offline weight for up to about 36 hours. Keep your node up and report an outage at once.

**Stall risk, stated plainly.** If more than a third of the elected weight is offline at once, the network halts. In the 2026-12-03 rehearsal on a local PQ network, the chain stopped as soon as more than one third of validator weight went offline and resumed by itself 234 seconds after those validators returned: an 18-minute halt within one term, with no manual step. A halt spanning an election window or the end of a term remains exception X5: the coordinator decides within 12 hours whether to restart from a new genesis. See [exception X5](REWARD-ACCEPTANCE-20261205.md#4-exceptions). This can happen if many external validators go offline together, and finding out whether it does is part of what this test measures.

### If elections or block production stall

Two things can stop the network. If too much weight is offline at once, blocks stop. If an election does not conclude, blocks continue but no key block is made, old state is not cleaned up, and the database grows much faster than usual. In either case:

- Keep the node and election service running. Do not delete the database, reinstall or rotate keys.
- Watch free disk space every few hours and tell the coordinator before it falls below 20 GiB.
- A stall starts when it is seen: an election window that closes (2 hours before its handover) with no next validator set, or blocks that stop. The coordinator announces it at once in the official channel, and within 12 hours of that moment whether the network continues, restarts from a new genesis or ends. A restart means a new seat list and a new public record; the coordinator will tell you which steps to repeat.

## Monitor your validator during the test

- Check node and election service status, chain progress, restarts, free disk space, the clock (`check-clock.py`, daily) and operator wallet fee balance.
- At each election, confirm stake acceptance and active-set membership. Check stake recovery when it is due. Report an expired term even if blocks are still advancing.
- If chain progress stalls, an election fails, fees run low or disk usage grows unexpectedly, report the UTC time, node name, public pool address, last chain head and relevant sanitized log lines. If the outcome of a transaction is unclear, ask the coordinator to reconcile the original attempt before retrying.
- Tell the coordinator before scheduled maintenance or leaving so they can check your active duties and outstanding stakes.
- Upgrades are announced in the official channel with the new pinned commit, the deadline and whether the upgrade is mandatory. Upgrade one validator at a time as the coordinator schedules it, following the [upgrade steps](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#8-upgrade-rollback-and-key-rotation).
- For an urgent problem (your node is down, a stake looks wrong, a key may be exposed), post in the official channel and contact your coordinator directly. If you suspect a key is exposed, stop the validator first.

[Daily checks, log commands and fee monitoring](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#7-daily-checks-and-fee-top-ups)

If you contact the team after genesis, ask about running an observer node. The current automated onboarding tool requires the pool to be listed in the genesis records. The team will communicate a separate process for admitting new validators to a running network once that process has been verified.

## External participation milestone

**This is a collective technical acceptance gate, distinct from the individual 1,000 TOS reward decision.** A successful external-validator test requires **at least five independent external operators**. The TOS organizer and core-team-controlled validators do not count. Different accounts, machines, public IPs and pools do not necessarily represent different operators; one person controlling multiple nodes counts once. The coordinator must also confirm genuine operational independence through an appropriate operator-side check, since chain records alone cannot prove who controls a machine.

For **each counted operator**, the coordinator must retain evidence of all five steps:

1. **Independent onboarding:** one distinct external operator controls the validator host and consensus key, with a verified public staking pool and validator ID; the team never had access to that host. No private keys are collected.
2. **Node synchronization:** the validator joined the correct testnet and its recent block identity agrees with independently checked reference nodes.
3. **Accepted stake:** the Elector accepted that pool's stake in an identified election. Mere funding or submission is not sufficient.
4. **Election and actual duties:** the pool entered the active elected validator set and the validator actually performed duties during that elected term. Being a candidate or merely appearing in a proposed set is not sufficient.
5. **Recorded verification:** the coordinator cross-checks the election and active-set/key-block records with available term-participation evidence, timestamps the outcome, and marks it PASS, FAIL or PENDING. Missing evidence stays PENDING, not PASS.

The team may declare this external-participation milestone **successful only when at least five different external operators have verified PASS results**. The team publishes the count and verification basis without disclosing private keys or unrelated private operator information. The published seat list identifies the external seats; E is confirmed on December 4 from the final intake. This campaign has no standby seats or waiting list.

**December seat allocation.** The seat list has been published instead of
individual seat confirmations. Seats follow the hardware and complete-application
order rule. Only accepted bundles from the December 3 23:59 UTC intake determine
E, confirmed on December 4; N = 1 + E includes the team validator. There are no
standby seats (S = 0), no waiting list and no replacement queue this campaign.
One person or organization may hold only one seat under the eligibility policy;
seats found to share an operator are judged under those terms. Bundle intake
refuses a shared operator wallet, pool, ADNL id, consensus key or public IPv4.

1. **Hardware first.** An applicant qualifies only if the hardware their application package detected meets the recruitment requirement above: 6 vCPUs or more, 12 GB RAM or more (at least 11 GiB OS-visible), an SSD/NVMe with at least 160 GiB free, a public IPv4 address (or approved UDP forwarding), and hardware SHA-256 acceleration. The local preflight confirms the host during December 1–4, including the SHA-256 acceleration: it fails a validator host whose CPU flags lack it and, once the node is built, checks that the built node selects the hardware backend. An applicant whose host does not pass it loses the seat.
2. **Then application order.** Qualified applicants are ranked by the time their application package reached the coordinator, earliest first (the coordinator's receipt time, not your machine's clock). If you sent more than one package, for example to correct a detail, your latest one before the deadline is judged, and its time is the one ranked. The first 20 receive seats.
3. **Then standby seats.** The next qualified applicants, in the same order and up to 40, get a **standby seat** (owner ruling 2026-12-01) if their application package reports at least 320 GiB free. A standby host runs the same validator node with a public lite server (TCP 30003) and the archive of the whole test, so it needs at least **320 GiB free after the build** instead of 160. Its pool holds no stake until a validator seat does not stake in an election: the coordinator then vacates that seat and promotes the standby seats in order, funding the promoted pool with a seat's stake, and it validates with the same weight as everyone else. **A validator seat with no stake in an election, without an exception the coordinator recorded for it (for example a team-caused failure), goes to standby seat #1 permanently**; its operator is paid pro rata for the verified days before that ([Validator Reward Terms](VALIDATOR-REWARD-TERMS.md), "Losing a seat"). A standby seat qualifies for the same reward ([reward acceptance rules](REWARD-ACCEPTANCE-20261205.md), section 8). See [OPERATOR.md, "Standby seats"](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#standby-seats).
4. **Then the waiting list.** Every other qualified applicant (beyond the 40 standby seats, or with 160 to 319 GiB free) goes on a waiting list in the same order. If a seated operator withdraws, fails the local preflight, or is not ready, until December 3, 12:00 UTC, the seat goes to the standby seats in order (standby seat 1 first), and the standby seat it frees goes to the first applicant on the waiting list with at least 320 GiB free. A vacated standby seat is refilled the same way. Only when no standby seat is left does a vacated validator seat go to the first applicant on the waiting list. The coordinator tells each applicant whether they have a seat, a standby seat or a waiting-list position before December 5.

**Outcome (owner decision 2026-12-02).** 20 operators applied and all 20 have a validator seat, so there are no standby seats and no waiting list. The seats are published in the [seat list](network/seats-20261205.json) instead of individual notifications, and there is nothing to confirm. A seat counts only once its bundle is accepted by intake; a host whose UDP ingress the coordinator asked it to prove must include that proof, as forwarding applicants do.

With no standby seats, a validator seat with no stake in a December election is not vacated: the pool keeps its principal and stakes again in the next election, and missed samples count under the normal availability rule ([OPERATOR.md](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#start-here)). The general standby and promotion mechanisms remain documented in [OPERATOR.md](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#standby-seats) and [CEREMONY.md](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/CEREMONY.md), but are not allocated or operated for this campaign.

One operator holds at most one seat or standby seat. Waiting-list applicants who are not seated before genesis take no part in this test's milestone or reward.

## Test plan for each election cycle

The coordinator posts the election ID and the open, close and handover times in UTC. Each cycle is 24 hours: the window opens 12 hours before the handover and closes 2 hours before it, and the stake from the previous term is recoverable 6 hours after that term ended. Use the live schedule for each cycle. Pick a cycle you can observe in full. Keep the node running between checks and coordinate maintenance in advance. If you miss a checkpoint, mark it as missed and record what you can still verify.

| When | What you do | What counts as a pass |
| --- | --- | --- |
| Before the window opens | Record UTC time, node and election service state, current head, free disk, restart count and operator wallet balance. Ask the coordinator to confirm the current term and fee runway. | Both services are active after onboarding. Your head advances and agrees with a reference node. The balance covers the upcoming election and the coordinator's reserve. |
| While the window is open | Read the election log. Note the election ID, your pool address, any submission result and when it appeared. Ask the coordinator to confirm your pool's accepted stake for that election. | The Elector records the stake for the intended election and pool. Any refusal or uncertainty has a recorded outcome before another attempt. |
| After the window closes | Ask the coordinator for the elected-set result and expected handover time. Record whether your pool was selected. | The election result accounts for the submitted stake. If selected, your pool is listed for the new term. A documented selection outcome is evidence even if you were not selected. |
| After the scheduled handover | Check head progress and service status again. Ask the coordinator for the key-block ID, active-set term and your pool's status. | The new set takes effect at the expected handover, observers agree on the key block, and your pool's active membership matches the election result. |
| When an earlier stake becomes recoverable | Check the election log for recovery activity and confirm the outcome with the coordinator. | The coordinator accounts for the earlier stake in the pool, records the recovery receipt or gives the on-chain reason it is still held. Mark recovery as pending until verified. |
| In a quiet part of the term | Run the short local read check below. Compare it with your own baseline and record the time and any concurrent event. | All requests return a valid head, heights do not go backward, and the head advances across the sample. Record latency and resources for comparison. |

For the first cycle, focus on onboarding, stake acceptance and the first handover. In the next cycle, repeat the checks without reconfiguring the wallet and look for the first due stake recovery. During later cycles, repeat the read check before and after a handover, as separate runs, and compare results. One normal cycle gives a baseline. Repeated checks can reveal growing disk use, declining fee balances or a node that falls behind only around handovers.

### Take a local snapshot

Run these commands on your validator VPS before and after the checkpoints. Copy only public identifiers and relevant, sanitized output into your report.

```bash
date -u '+%Y-%m-%dT%H:%M:%SZ'
systemctl is-active tos-testnet-validator tos-testnet-elections
systemctl show tos-testnet-validator -p NRestarts -p MemoryCurrent
df -h /var/lib/tos
sudo journalctl -u tos-testnet-elections --since '-30 minutes' --no-pager
```

Use the wallet balance command in the election guide. If a service is inactive or you cannot verify an election step, record the result and contact the coordinator with the UTC time and election ID. During initial synchronization, an advancing head still needs to be checked against the reference node. [Operator wallet balance command](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#6-onboard-for-elections)

### Run a short read performance check

Once synchronized, run this on the VPS. It sends one read-only request at a time to localhost, with one second between requests. It uses Python 3 from the setup procedure and requires no wallet balance. Establish a quiet baseline before making comparisons. If you get an error, keep the summary and report it with your snapshot.

```bash
python3 - <<'PYTHON'
import json
import math
import statistics
import time
import urllib.request

url = "http://127.0.0.1:8081/"
body = json.dumps({
    "jsonrpc": "2.0", "id": 1, "method": "getMasterchainInfo", "params": {}
}).encode()
request = urllib.request.Request(
    url, data=body, headers={"Content-Type": "application/json"}
)
latencies = []
heads = []
for sample in range(20):
    start = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            payload = json.load(response)
        if "error" in payload:
            raise ValueError(f"RPC error: {payload['error'].get('code', 'unknown')}")
        heads.append(int(payload["result"]["last"]["seqno"]))
        latencies.append((time.monotonic() - start) * 1000)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Sample {sample + 1} failed ({error})")
    if sample < 19:
        time.sleep(1)

print(f"Successful reads: {len(latencies)}/20")
if latencies:
    ordered = sorted(latencies)
    p95 = ordered[math.ceil(0.95 * len(ordered)) - 1]
    print(f"Local RPC latency: median {statistics.median(ordered):.1f} ms, p95 {p95:.1f} ms")
    print(f"Masterchain head: {heads[0]} -> {heads[-1]}")
    print(f"Head ever moved backward: {any(b < a for a, b in zip(heads, heads[1:]))}")
PYTHON
```

Keep the success count, median and p95, first and last heights, and whether the head moved backward. This is a small sample of local RPC responsiveness and chain progress. Network transaction throughput and finality latency are measured in the coordinated workload below.

### Participate in the coordinated performance window

The coordinator publishes a UTC window, workload, rates, pass criteria and stop conditions. The coordinator operates the transaction generator and funds the designated load wallets. As a validator operator, keep your node online, take the local snapshot just before and after the window, and run the short read check when requested. Record head progress, read errors, memory, restarts and disk change. Report lag, sustained errors, a restart or an election delay immediately.

For the first public load window, use the same workload at **50, 100 and 200 transfers per second**, advancing only after the previous step passes. Start after normal handovers are verified, and run each step between 7 and 11 hours after a handover: after the previous term's stake recovery (6 hours after the handover) and before the next election window opens (12 hours after it), away from both key blocks (the election result about 22 hours, and the handover 24 hours, after the previous handover). For a comparable short ramp, the coordinator records the offered and completed transfers, backlog change, verified inclusion/finality latency, and failures and duplicates. At 100 transfers per second, use the previous ramp's comparison criteria of at least 99% completion within the measurement window and backlog growth of at most 100 transfers, followed by full reconciliation. The coordinator publishes the exact measurement window and gates before the run. Keep a separate result for any later workload that overlaps a handover.

Leave the workload rate and stop decision to the coordinator. Keep the operator wallet available for elections. Schedule restart or recovery exercises separately, after the coordinator verifies which validators can be taken offline while preserving quorum.

### Send one report per observed cycle

Copy this template and send it through the agreed channel. Use `PASS`, `FAIL`, `PENDING` or `NOT RUN` for each result. Include the reason for pending or skipped checks.

```text
Epoch and node name:
Public pool address:
Election ID and observed UTC interval:
Pre-election head, wallet balance, free disk, memory and restarts:
Stake acceptance (result and public receipt or coordinator reference):
Handover (result, key-block ID, active term and membership):
Previous stake recovery (result and receipt, if due):
Read check (UTC, successes/20, median/p95, first and last heads):
Coordinated load window (if any, host observations before and after):
Incident or unresolved item:
```

## When the test ends

After the coordinator announces the end of the test on December 19:

1. Send your last cycle report and any unresolved items.
2. Keep the node running and signing until the coordinator confirms that your validator has no current or pending duties and that your pool's held stakes have been recovered. Stop new staking only when the coordinator tells you to, as the [leaving procedure](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#9-incidents-leaving-and-retirement) describes; until then, keep the election service running. Stopping a validator whose key is still in a set can halt the network.
3. Then retire the host as the coordinator instructs, with the retirement script described in [leaving and retirement](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#9-incidents-leaving-and-retirement). It archives the evidence first and then removes the node and operator state; do not delete the database, keys or vault by hand.
4. Keep the evidence archive for 7 days in case the coordinator asks for it, then delete it. Testnet keys must never be reused on mainnet.

## Frequently asked questions

**Is this the final version of the guide, and which commits do I run?**
- The authoritative documents are this invitation, the [operator guide](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md) and the [reward terms](VALIDATOR-REWARD-TERMS.md), on the `main` branch of `tosnetwork/tos-ops`.
- During December 1–4 the coordinator sends every participant the same packet, with:
  - the full 40-character `tos` and `tos-ops` commits to build;
  - the global config and its SHA-256 checksum;
  - the expected zero-state identity;
  - the exact genesis time.
- Build and install exactly those commits. If the documents change after you receive the packet, the coordinator tells you whether anything you must do has changed.

**When are the genesis time and the first election window confirmed?**
- During December 1–4, in that packet, in UTC.
- With the current schedule the first election is open from 12 to 22 hours after genesis, and your pool takes office 24 hours after genesis.
- Plan to be reachable for the first election window, and at genesis, if you can. Your node must be activated and synchronised before the window opens; being online when the window closes is less important.
- Older copies said the first election opens 5–6 hours after launch. That schedule no longer applies.

**Where do I send my preflight report, public wallet address and public record?**
- Send them **privately to your coordinator**, by direct message or the channel the coordinator names. Do not post them in a group chat.
- The preflight report shows your host's public IP and its configuration.
- Your wallet address and `record.json` are public data, but the coordinator needs them in one place to build genesis and to check what you sent.
- Never send anything secret, in any channel: no mnemonic, consensus seed, wallet key, vault credential or password. Nobody from the team will ever ask for one.

**Is a 160 GB disk enough?**
- Not for a full set. At N = 20, a node is estimated to hold about 128 GB at once, so you need **at least 160 GiB free** after the system and the build are installed. The disk must be at least **200 GB**; **250 GB** is recommended.
- The first version of this invitation said 60 GiB free. That figure came from a 4-validator network; see [What changed since the first version](#what-changed-since-the-first-version).
- The final floor depends on how many validators register. It is set in the December 1–4 packet, and a smaller set needs less.
- If your disk is smaller, enlarge it or attach a volume with your provider; you do not need a new server.
- The preflight refuses a host below the floor in the packet.
- After the coordinator has compared your release checksums, you may remove `/var/lib/tos-build` to free space.

**How do I check that my CPU has the required SHA-256 acceleration?**
- The preflight checks it. Its `sha256` line fails unless `/proc/cpuinfo` shows the hardware SHA-256 features: `sha_ni`, `ssse3`, `sse4_1` and `sse4_2` on x86-64; `aes`, `pmull`, `sha1` and `sha2` on arm64. A failure cannot be waived: some hypervisors hide these flags from the VM, and the node then falls back silently to the slower portable SHA-256 path. Ask your provider for a CPU type that exposes them.
- After the build, its `sha256-backend` line runs the built node's SHA-256 test and must show the hardware backend (`sha-ni` on x86-64). Before the build that line reads "not yet verifiable, re-run after build"; run the preflight again once the build has finished and send that report.
- To look before you rent or prepare a host: on x86-64, `grep -m1 -o -w sha_ni /proc/cpuinfo` must print `sha_ni`.
- On arm64, confirm the supported build with the coordinator before preparing the host.

**My time zone is not UTC. Do I need to change it?**
- No. Every time in this test is UTC; your VPS may keep any time zone setting.
- What matters is that NTP keeps the clock accurate at all times: `check-clock.py` must print `clock ok:`.

**Can the VPS run other software, or another node?**
- Use a dedicated VPS for this validator.
- Do not run another validator, another chain's node, or anything that competes for the disk, CPU or the UDP ports 30001 and 31001.
- The coordinator assigns validator seats, normally one per operator. An operator counts once for the milestone and receives at most one reward, however many validators they run.

**What if I cannot be online for part of the test?**
- Tell your coordinator before scheduled maintenance.
- Your node should stay online for the whole test; you do not have to watch it all the time.
- If it goes down, report it at once. An offline validator can stay in the elected set for up to about 36 hours.
