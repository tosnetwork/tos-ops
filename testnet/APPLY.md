# How to apply · TOS public testnet, December 5, 2026

A short, Discord-ready guide. The [invitation](ANNOUNCEMENT-20261205.md) has the full conditions and the [reward terms](VALIDATOR-REWARD-TERMS.md) the reward rules.

**Deadline: send your application package by 2026-12-01 23:59 UTC.** The seats are published on 2026-12-02 in the [seat list](network/seats-20261205.json); there is nothing to confirm.

**Use exactly the commit shown below, `3ae056d5299393a7ca82dcb9031cd11c8bf9d9c3`**, the current application revision. Packages made at the earlier announced commits 04bb2b0409dd09a59f66242de5620cefa5daf18c, 7037582a54a6e891319e242e6179afb50e0de081 and 2178a4196d1013f22739cc9805c91717aeed4385 stay valid; the package format and the application and preflight checks are unchanged. Revisions before 04bb2b04 report a preflight `time` FAIL on hosts where `localhost` also resolves to `::1` even when ntpsec is synchronized. The commits for building the node are in the seat list, [`network/seats-20261205.json`](network/seats-20261205.json).

## Copy and paste

```text
How to apply for the TOS public testnet (December 5, 2026)

1. On the Linux VPS you will run the validator on (Ubuntu 24.04 or 26.04 LTS):

   sudo apt-get update && sudo apt-get install -y git python3
   git clone https://github.com/tosnetwork/tos-ops.git "$HOME/tos-ops"
   git -C "$HOME/tos-ops" checkout --detach 3ae056d5299393a7ca82dcb9031cd11c8bf9d9c3
   mkdir -p "$HOME/tos-apply"
   sudo python3 "$HOME/tos-ops/testnet/scripts/testnet-operator.py" apply \
     --out-dir "$HOME/tos-apply"

2. Answer the questions (Discord handle, operator label, individual or
   organization, time zone, availability, independence, terms read).
   The tool detects your hardware itself and makes ONE file:
   ~/tos-apply/apply-<your Discord handle>.tar, and prints its sha256. The file is
   yours and readable only by you (mode 0600). It writes nothing inside the
   tos-ops checkout (it refuses to).

3. Look inside before you send it:

   tar -tvf "$HOME/tos-apply/apply-<your Discord handle>.tar"
   tar -xOf "$HOME/tos-apply/apply-<your Discord handle>.tar" host.json

4. Send the file and its sha256 to your coordinator by Discord direct message
   before 2026-12-01 23:59 UTC. Never post it in a public channel.

It holds no IP address, no wallet, no key, no password and no other file.
Nobody will ever ask you for a key, a seed, a password or a payment.
```

## If your application answered forwarding

If no public IPv4 is on the host's interfaces and you answered `forwarding`,
prove ingress yourself **after the build**, using another machine with a public
IPv4 and the same tos-ops preparation commit. The commands are in [OPERATOR.md, the UDP step](OPERATOR.md#2-host-requirements-clock-and-preflight).
The coordinator does not send these probes. The listener's complete report must
show `udp:30001` and `udp:31001` PASS; pass it directly as `bundle --preflight`
for the December 3 bundle. Non-forwarding applicants may keep the UDP WARN.
This is not an extra file in the application package.

## What the package holds

Four files, and nothing else can be added (the tool refuses, and so does the coordinator's intake):

| File | What is in it |
| --- | --- |
| `manifest.json` | the package format, your operator label, the network, and the SHA-256 and size of each other file |
| `answers.json` | your answers to the questions |
| `host.json` | the detected hardware: OS and version, architecture, vCPUs, CPU model, RAM (GB) and OS-visible memory (GiB), whether the disk reports itself rotational and its type, free disk under `/var/lib` (GiB), whether a public IPv4 address is present (`yes`, `forwarding`, `no` or `unknown`, never the address), the CPU's SHA-256 flags, and a host fingerprint (a SHA-256 of `/etc/machine-id`: the coordinator sees when two applications share a machine id without seeing the id; cloned images can share one, so it is only a hint for the coordinator, never shown to anyone else) |
| `preflight.json` | the pre-build preflight result (PASS, WARN or FAIL per check) with every IPv4 address removed |

**Never collected:** no IP address, no wallet, no key, no mnemonic or seed phrase, no consensus seed, no vault file or credential, no password, no shell history, no environment variables, no other file, and no real name, e-mail address or ID document. The tool writes only the four files above, scans them for private material and for any IPv4 address, and refuses to package on a hit. The scan is a best-effort safety net over free text, not a proof; look inside the file yourself before sending it.

Pre-build preflight lines such as `time` (NTP not yet set up), `sha256-backend` (not yet built) or `disk` may show WARN or FAIL now; seats are judged on the hardware requirement, and you fix the rest during December 2–3. Memory is judged by what the OS sees, at least 11 GiB (a 12 GB plan typically shows about 11.1 GiB); you are not asked to type it.

## Options

- `--answers FILE.json` answers the questions from a file (keys: `discord_handle`, `operator_label`, `entity`, `organization` for an organization only, `time_zone`, `available_dec1_4`, `available_launch`, `independent`, `read_terms`).
- `--ipv4-forwarding yes|no` answers, without asking, whether your provider forwards a public IPv4 address when none is on the host's interfaces.
- `--out-dir DIR` is where the package goes (default: the current directory). It must exist and lie outside the tos-ops checkout: the package holds your answers, so the tool refuses a directory inside the checkout, where it could end up committed.

Running `apply` again gives the same file apart from live measurements (free disk, the NTP offset in the preflight lines), so its sha256 may change. If you change an answer, send the new file: the coordinator judges your latest package received before the deadline.

## After you apply

The seats are published in [`network/seats-20261205.json`](network/seats-20261205.json) (owner decision 2026-12-02): every applicant has a seat, so there are no individual seat notifications and no confirmation to send. Find your entry by the operator label you applied with; it gives your node name and pool owner address, and the file gives the `tos` and `tos-ops` commits to build and the deadlines. Then send one bundle after the build (by 2026-12-03 12:00 UTC) and a final bundle on December 4. The steps are in the [operator guide](OPERATOR.md#the-one-file-submission).

One person or organization may hold only one seat under
[Validator Reward Terms, "Eligibility"](VALIDATOR-REWARD-TERMS.md#3-eligibility); seats found to share an operator
are judged under those terms, and bundle intake (`testnet-coordinator.py intake`)
already refuses a shared operator wallet, pool, ADNL id, consensus key or public IPv4.

**Every participating validator is rewarded.** The qualified applicants after the 20 validator seats, up to 40, get a **standby seat**: the same validator node with a public lite server (TCP 30003) and the archive of the whole test, so a standby seat goes only to an applicant whose application package reports **at least 320 GiB free** (it measures your disk; plan for 320 GiB free after the build). An applicant with 160 to 319 GiB stays on the waiting list in order and can still take a vacated validator seat once no standby seat is left; a vacated validator seat goes to the standby seats first, in order. A standby holds no stake until a validator seat does not stake in an election: then the coordinator vacates that seat and promotes the standby seats in order, funding the promoted pool with a seat's stake. A standby qualifies for the same 1,000 TOS reward. See [OPERATOR.md, "Standby seats"](OPERATOR.md#standby-seats).
