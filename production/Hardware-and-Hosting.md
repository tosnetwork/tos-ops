# Production hardware and hosting (proposal)

**Requirements proposal, not an accepted or measured production profile.**
Use [Production-Node.md](Production-Node.md) for the design and acceptance gaps.
Public-testnet admission uses [profile.json](../testnet/network/profile.json),
not this proposal. [OPERATOR.md](../testnet/OPERATOR.md#2-host-requirements-clock-and-preflight)
is the implemented testnet host procedure.

## 1. Physical configuration

### 1.1 Validator

Proposed starting profile, subject to representative-load measurements:

| Resource | Proposal / verification |
| --- | --- |
| Host | Dedicated bare metal in a data center, one validator identity per host; no shared VPS, no residential connection, no unknown CPU/disk tenants |
| CPU | At least 6 physical cores with hardware SHA-256 visible to the OS. x86-64 needs SHA-NI, SSSE3, SSE4.1 and SSE4.2. arm64 needs AES, PMULL, SHA1 and SHA2. Prefer high single-core performance because the engine's one shared I/O (poll) thread runs QUIC processing alongside ADNL socket readiness and HTTP connection I/O. Record the CPU model, instruction baseline and frequency policy. |
| Frequency | For comparable release measurements: performance governor, boost disabled; not an instruction to retune a live validator |
| RAM | 64 GiB recommended, at least 32 GiB, ECC preferred; measure node RSS, caches, page cache and peak recovery needs |
| Storage | NVMe, required, at least 500 GB, 1 TB recommended (a validator keeps about one day of blocks and states, and on the public testnet its data stayed near 50 GiB; the larger size is a margin for higher load), enough capacity for TTLs plus GC/serializer lag and recovery reserve; isolate logs where practical. SATA SSDs are not accepted: on a testnet host with two of them in software RAID 1 a synchronous write took 25 to 35 ms and the validator created a block in only about half of its leader slots (testnet/README.md, "Why NVMe is required") |
| Endurance | Measure sustained writes and rated TBW/DWPD; keep replacement headroom |
| Public address | Static public IPv4 configured on the host's own interface; no NAT or port forwarding |
| Network | At least 1 Gbit/s symmetric and unmetered, with at least 200 Mbit/s of sustained upload available to the node |
| UDP path | ADNL (30001) and QUIC (31001) UDP not filtered, shaped or rate-limited anywhere on the path; before activation, probe every current validator from the host with `testnet/scripts/quic-probe.py` (tos-ops #167), at least 60 probes per target, and expect about 0% loss to each; a sample is not enough, because a path can cut QUIC to some hosting networks and not others (section 1.4) |
| Latency | Round-trip time to most other validators at most about 50–80 ms; prefer the region where most validators run |
| UDP buffers | `net.core.rmem_max` and `net.core.wmem_max` at least 33554432 (32 MiB) |
| Time | Selected reachable NTP source; a synchronization flag alone is insufficient |
| OS and binaries | The supported production validator platform is Ubuntu 24.04 LTS on x86-64 or arm64. Use the [approved release binaries for the host architecture](Production-Node.md#10-releases-upgrades-and-restarts). |

These are candidate floors, not a promise that 32 GiB or a particular disk size
supports every validator count/load. Section 1.4 records the observations behind
the hosting, address, network, latency and buffer rows. The original 21-validator sizing exercise
remains a measurement requirement, not completed evidence. Testnet VMs are
permitted for testnet; their timing/capacity observations are not release evidence.

### 1.2 Other roles

- Full/RPC nodes need their own query-throughput, sync and retention capacity.
  Keep public client load away from validators.
- Archive nodes need storage and cache sizing for their actual retention. Permanent
  CellDb and long-retention cache behavior must be reviewed before enabling them.
- DHT bootstrap, monitoring and tooling can use smaller VMs after measurement;
  keep independent failure domains rather than placing every service together.

### 1.3 Disk endurance

Historical single-host development measurements recorded about 190 GB/day of
writes per validator under transfer/privacy load. This is a workload observation,
not a production upper bound. Short retention removes old data; it does not reduce
all writes. Check drive model, wear indicators, replacement policy and growth at
representative load. Alert on remaining capacity and write rate separately.

### 1.4 Public-testnet observations (December 2026)

Twenty validators, one evening of term 2 (76 minutes), with no user load. The
measure is the share of the basechain and masterchain notarize/finalize
certificates accepted by one observing validator that contain a validator's
signature. A certificate needs signatures carrying at least two-thirds of the
total weight; once that quorum is available it can omit other valid votes, and
it can carry more than the minimum. A low share can indicate that a
validator's votes reached the certificate producers late or not at all, but it
does not by itself prove silence or show the cause.

This is an observation, not a controlled comparison: host class, NAT, loss,
latency and contention varied together.

| Host class | Validators | Share of certificates |
| --- | --- | --- |
| Dedicated data-center host, public IPv4 on the interface, RTT 7–40 ms to the others | 11 | 96.6–100%; 10 of them at least 98.9% |
| Residential connection behind NAT | 5 | 0–94%; three of them at 0–20% |
| Shared VPS | 4 | one at 98.5%; three at 0% |

What the observations show:

- **Inclusion differed strongly by host and path class; more CPU threads did
  not guarantee high inclusion.** The residential hosts with the lowest shares
  had 24–32-thread desktop CPUs; three 12-thread Zen 2 data-center hosts
  appeared in at least 98.9% of certificates.
- **Shared VPS results vary within one plan.** Three VPSs of the same plan and
  provider gave 98.5%, 0% and 0%. One showed jitter from the provider's first
  hop, which the tenant cannot fix.
- **Some residential paths drop QUIC.** On two residential hosts, QUIC (UDP
  31001) did not pass in either direction, or stopped after about a dozen
  packets per flow, while ADNL (UDP 30001) between the same hosts worked.
  The probe in the UDP path row screens for this before a host joins; it
  checks reachability of handshake packets, not a complete session or
  sustained throughput. From one of these paths the cut depended on the
  destination: new flows passed to every validator on two hosting networks
  and were cut to every validator on three others, which is why the probe
  covers every current validator.
- **High latency came with loss.** The one host about 156 ms from the others
  also had 20% probe loss and appeared in about 20% of certificates; latency
  alone was not isolated.
- **Upload is sustained.** Validators reported about 60–90 Mbit/s each way at 20
  validators; one host with a saturated upload queued 1.75 MiB in the QUIC send
  queue. [Validator.md](https://github.com/tosnetwork/tos/blob/main/doc/Validator.md#bandwidth)
  records the averages and peaks.
- **The default UDP buffers dropped packets.** With 212992-byte buffers one
  validator counted about 5,700 send-buffer errors a minute; after raising the
  limits to 32 MiB and restarting it counted none.

What they do not show: the hosting, latency and path rows in section 1.1 are
operating targets informed by these observations, not thresholds the window
proves necessary or sufficient. CPU, memory and disk headroom were never tested
under load. Hosts with about 16 GiB of memory voted normally on this idle network; the
32 GiB floor and 64 GiB recommendation are a margin, not a measured need. Revisit
every row after the load measurements in section 5.

## 2. Bare metal or VM

Choose dedicated hardware for reproducible production qualification. A VM's
reported resources do not prove isolated CPU/storage or host frequency policy.
Record virtualization and label testnet measurements accordingly. Never restart a
validator to explore tuning: qualify it on a non-validator first.

## 3. Shared failure domains

Count provider, ASN, building/region, jurisdiction and upstream transit exposure,
not only hostnames or validator count. Historical incidents on other networks
motivated the original proposal; their old stake-share figures are not a current
TOS inventory or a deployment check. This repository contains no automatic ASN
weight/concentration auditor.

## 4. Hosting rules for TOS

### 4.1 The limit the protocol sets

Read the pinned tos `tos/quorum.h` and actual ConfigParam 34 weights before a
maintenance plan. If the quorum is `ceil(2W/3)`, the maximum unavailable weight
that still leaves quorum is `floor(W/3)`; **more** than that prevents progress.
Keep operational reserve below the boundary. On a four-member equal-weight set,
two offline validators can halt progress. Upgrade one at a time and prove it
healthy before the next.

### 4.2 Operating targets

The earlier concentration targets remain proposals: less than 25% effective
weight at one ASN/provider, at most 15% at one data center, less than 33% in one
jurisdiction. A small four-validator network cannot meet every percentage target;
place its validators in independent domains and record the exception. Recompute
exposure from live stake weights after each election; equal counts do not imply
equal weight. No script here enforces these targets.

### 4.3 Choosing a provider

Before renting, verify current terms permit validators, declared CPU/drive models,
NVMe endurance/replacement, dedicated resources, unfiltered UDP and actual route
reachability. Confirm both provider security groups and host firewall. Verify
that the public IPv4 address is assigned to the host's own interface and that
no provider NAT or port forwarding is involved; a NAT-backed host does not meet
this proposal. (The public testnet admits verified forwarding; see
[OPERATOR.md](../testnet/OPERATOR.md#2-host-requirements-clock-and-preflight).
That exception does not carry over to production.) Keep console
access for recovery. Do not commit real provider accounts, addresses or credentials.

### 4.4 Spread the rest of the network too

Use independent DHT bootstraps, RPC/snapshot sources and chain observers. A
provider outage must not silence every alert path. Testnet's alert peer checks a
heartbeat only, so it does not satisfy independent chain-observer coverage.

### 4.5 Keep an inventory

Keep the approved private inventory outside this repository: roles, public
identities, provider/ASN/site, resource model, jurisdiction and verification date.
Use the testnet preflight only for its actual checks, after review. Its
`--profile` option changes preflight floors. The December 5 campaign uses its
own host and network requirements, and its source-build wrapper targets
x86-64-v2.
Use the approved release path for production validators on either architecture.

### 4.6 Be ready to move

Rehearse a human-approved host migration with authenticated network state,
verified binaries and a safe custody transfer. Fence the old host so it cannot
restart before activating the same identity elsewhere. Never clone a live
signer's database/key onto another active node. Preserve duties and held-stake
recovery through the move.

## 5. Open items

- Measure capacity/endurance and recovery at the intended validator count and load.
- Approve hardware, resource limits and release-test conditions.
- Maintain a verified private inventory and a concentration-check procedure.
- Rehearse loss of a provider, a disk and a signing host without losing custody
  or the chain's quorum.

No production host is approved by this document alone. Stop on a failed check;
retain sanitized evidence and obtain an explicit decision before deployment.
