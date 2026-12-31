> Historical archive. Use commands and paths at the revisions specified in this document.

# How to apply · TOS public testnet, Epoch 10

A short, Discord-ready guide for the round that starts on December 21, 2026.
New and returning operators apply the same way.

| Date (UTC) | Tokyo time | Event |
| --- | --- | --- |
| December 19, 2026, 00:00 | December 19, 09:00 | Applications close |
| December 20, 2026, 06:00 | December 20, 15:00 | Registration bundle due, sent after the build (corrections until 12:00 UTC) |
| December 20, 2026, 22:00 | December 21, 07:00 | Final bundle due |
| December 21, 2026, 00:00 | December 21, 09:00 | Genesis: the round starts |
| December 28, 2026, 00:00 | December 28, 09:00 | The round ends |

The round lasts one week. The reward is 600 TOS per eligible validator operator.
Epoch 10 is a new network from a new genesis: every participant, new or
returning, makes new keys, a new operator wallet and a new pool for it.

**There is no application package in this round.** You apply by Discord direct
message and run nothing on your host until you are accepted.

## Copy and paste

```text
How to apply for the TOS public testnet, Epoch 10 (December 21-28, 2026)

1. Send the coordinator a direct message on Discord before
   2026-12-19 00:00 UTC, with:

   - the name you want to operate under (your operator label)
   - individual or organization
   - your server: provider, location, CPU model and vCPUs, RAM, disk type and size,
     free disk space, the installed OS release and the CPU architecture
   - whether the host has a public IPv4 address, or your provider forwards one
   - whether you have run a validator before, and on which network
   - your time zone

2. Wait for the reply. Accepted operators get the setup instructions by
   direct message after applications close: the commits to build, the seat
   list with your node name, and the sections of the operator guide to follow.

3. Do not send an IP address, a wallet, a key, a seed phrase or a password
   with the application. Never post host details in a public channel.

Nobody will ever ask you for a key, a seed, a password or a payment.
The test coins your pool stakes are provided by the coordinator.
```

The coordinator is the team member who posted the Epoch 10 announcement in the
official Discord; the direct message goes to that account.

## What the host needs

- A dedicated host that you administer alone, with root access and access to the
  provider's console. The coordinator never logs in to it.
- **6 vCPUs, 12 GB RAM (at least 11 GiB visible to the OS), 160 GiB free on an
  NVMe disk** after the build; 250 GB is recommended. The disk must be NVMe.
- A static public IPv4 address, or UDP forwarding by the provider that you can
  prove ([OPERATOR.md, section 2](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#2-host-requirements-clock-and-preflight)).
- Ubuntu 24.04 LTS or 26.04 LTS on x86-64. The preflight in the operator guide
  checks the CPU's SHA-256 extensions together with the figures above.

One person or organization may hold only one seat. Bundle intake refuses a
shared operator wallet, pool, ADNL id, consensus key or public IPv4.

## What the round asks of you

- Prepare and build the host on December 19 and 20, and send the registration
  bundle and the final bundle by the times in the table above.
- Be reachable at genesis and during the first election, which opens 12 hours
  after genesis. The first elected set takes office 24 hours after genesis.
- Keep the validator online for the week. Each term lasts 24 hours.
- Send one short report per term
  ([OPERATOR.md, "Per-term report"](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#per-term-report)).

To see the work before you apply, read ["Start here"](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#start-here)
and ["Terms"](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#terms) in the [operator guide](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md). The
full conditions are in the [invitation](ANNOUNCEMENT-20261221.md), the
[reward acceptance rules](REWARD-ACCEPTANCE-20261221.md) and the
[Validator Reward Terms](VALIDATOR-REWARD-TERMS.md).

## After you are accepted

The setup instructions name the full `tos` and `tos-ops` commits and the seat
list file, `network/seats-20261221.json`. Find your entry in the seat list by your
operator label; it gives your node name and public pool owner address. Then
follow the operator guide at the named `tos-ops` commit, in order: host
requirements and preflight, the build, the operator wallet, and
[the one-file submission](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#the-one-file-submission).

If you ran a validator in the previous round on the same host, clear that host
only after the coordinator's approval for it
([OPERATOR.md, "After the last term: retire the host"](https://github.com/tosnetwork/tos-ops/blob/281668daec8d8ebc6db2e42e092fa421107977bc/testnet/OPERATOR.md#after-the-last-term-retire-the-host)).
Nothing from an earlier round may be reused: the coordinator's checks before
genesis refuse any id or wallet an earlier round recorded.

## Earlier rounds

The December 5, 2026 round took applications as a package made by
`testnet-operator.py apply`, and published its seats in
[`network/seats-20261205.json`](network/seats-20261205.json). That intake is
closed and the package is not used in Epoch 10. The tool and the description of
what it collects remain in `scripts/testnet_apply.py`.
