# Mainnet validator operator guide

**Status: draft of 2027-01-01.** Mainnet is running and its values are filled in
below. Do not install from this draft yet: we still have to run the guide on a
clean server, and to rehearse the `tos` commit it names. The first validator
started the chain with `e03a7fc1b`. We announce the final version before the first
partners join.

This guide is for a partner validator on TOS mainnet. It is complete for the
normal path: prepare a server, follow the chain, join the elections, keep the
node healthy, leave. Where a subject is the same on every TOS network, it links
to the [test network operator guide](OPERATOR.md) for the background. **Names and
times in that guide are the test network's; use the ones here.**

The tools live in the repository's `ops/` directory and serve both networks. What
makes a host a mainnet host is `--network mainnet` in
[step 4](#4-build-and-prepare).

Every step gives the command, what you must see, and when to stop. If a command
refuses or the result differs, stop and send us the output. Read it first: it must
not hold a password, a private key, recovery words or the contents of
`/etc/tos/tosctl.env`. Remove such a part and say that you did. Do not try a
variation.

## Mainnet at a glance

| | Mainnet |
| --- | --- |
| Genesis | 2027-01-01 00:00:00 UTC (`1798761600`) |
| Partner validators join | from 2027-01-15, in small groups |
| Network id (global id) | 1 |
| `tos` commit | `43f038379bb06bbc399740c91fda2f0ba96ef94b` |
| `tos-ops` commit | `67fa06f043744b3288e5970095f7257bb7449c64` |
| Zero state root hash | `2292b5300915fd0f09fe5ffd3377824b2ced7cea36ae73344dcd03163f53ced3` |
| Zero state file hash | `4a710495e985f43cf95f2a53e1704fee908c0ade605fc79692062b878eb23b72` |
| SHA-256 of the genesis [global config](network/global-config-mainnet.json) | `44678f0a928ce0210f6405f0b80e897cb3b68cf9b638f9c8d380d0f338ebc7c5` |
| Install directory | `/opt/tos` |
| Services | `tos-validator`, `tos-elections` |
| Term | 65,536 s, about 18 h 12 min |
| Stake per term | 10,002 TOS, from your pool |
| Public ports | UDP 30001 and 31001, nothing else |

Take a commit or a checksum from this table or from our announcement, never from
another operator. If the two differ, stop and ask. The one exception is a newer
global config, which names a recent starting block: it has its own SHA-256, in the
announcement that brings the file. Its zero state is always the one above.

### What differs from the test network

| | Test network | Mainnet |
| --- | --- | --- |
| Service names | `tos-testnet-*` | `tos-*` |
| Install directory | `/opt/tos-testnet` | `/opt/tos` |
| Term | 24 h, always at 00:00 UTC | 65,536 s: the time of day moves every term |
| Resets | each round is a new chain | none: this chain and your keys are permanent |
| Clearing a host | `retire-host.sh` | refused on a mainnet host |
| Standby seats | possible | none |

A server runs one network. A server that ran the test network must be reinstalled
or [cleared](#if-this-server-ran-the-test-network) first; the mainnet install
refuses otherwise. **Never reuse a test network key, wallet or database.**

## Who does what

- **You** administer the server alone. You hold the consensus seed and the
  operator wallet, and keep the node online.
- **We** (the coordinator) hold the pool owner key, send the stake and the fee
  money, and check results on our own nodes.
- **We never log in to your server.** We never ask for a seed, a private key, a
  vault file or a password. Treat such a request as an attack and report it.

Your operator wallet orders stakes and pays fees. It cannot withdraw the stake.
Each seat has an operator wallet of its own: one that serves another seat, also yours,
is refused.

**Where to talk.** Questions go in the private mainnet validators channel. IP
addresses and the files this guide asks for go by direct message. Report an
urgent problem in both at once.

## The path

| Step | Who | When |
| --- | --- | --- |
| 1. [Server requirements](#1-server-requirements) | you | now |
| 2. [Clock, firewall and host check](#2-clock-firewall-and-host-check) | you | before the acceptance test |
| 3. [Acceptance test and agreement](#3-acceptance-test-and-agreement) | both | before you join |
| 4. [Build and prepare](#4-build-and-prepare) | you | after we send your node name and pool owner address |
| 5. [Send your bundle](#5-send-your-bundle) | you, then we check it | after step 4 |
| 6. [Start the node and synchronize](#6-start-the-node-and-synchronize) | you | as early as you can: a full sync takes days |
| 7. [Join the elections](#7-join-the-elections) | both | at the time we agree with your group |
| 8. [Daily checks](#8-daily-checks) | you | from then on |

## 1. Server requirements

- Dedicated bare-metal server, not a VPS
- 6 physical CPU cores with SHA extensions
- 32 GB RAM (64 GB recommended)
- 1 TB NVMe
- Static public IPv4 on the network card
- 1 Gbit/s, unmetered
- Ubuntu 24.04 LTS or 26.04 LTS
- An outbound MTU of at least 1468 bytes (standard Ethernet has 1500)

The host check in step 2 enforces lower floors than this list. A PASS there does
not replace the list.

## 2. Clock, firewall and host check

### If this server ran the test network

Skip this part on a server that never ran it. The simplest way is to reinstall
Ubuntu. Otherwise clear the server before you go on:

1. Retire the test node with `retire-host.sh`, as [After the last term: retire the
   host](OPERATOR.md#after-the-last-term-retire-the-host) describes. It needs our
   approval for your host and deletes the test node's keys and database.
2. The script leaves the test network's service files and tools in place, and the
   mainnet install refuses a server that has them. Remove them only after the
   script has finished without an error:

   ```bash
   if systemctl is-active --quiet 'tos-testnet-*'; then
     echo 'STOP: a test network service still runs'
   else
     sudo rm -rf /etc/systemd/system/tos-testnet-* /opt/tos-testnet
     sudo systemctl daemon-reload
   fi
   ls -d /etc/systemd/system/tos-testnet-* /opt/tos-testnet
   ```

   The last command must say `No such file or directory` for both. If you see
   `STOP`, nothing was removed: send us the output of `systemctl list-units
   'tos-testnet-*'`.
3. Remove any cron line of your own that names `/opt/tos-testnet`.

### Install the tools

Use the commit named above. The block also works when `~/tos-ops` is still there
from the test network:

```bash
sudo apt-get update
sudo apt-get install -y git ca-certificates python3
OPS_COMMIT='67fa06f043744b3288e5970095f7257bb7449c64'
test -d "$HOME/tos-ops/.git" \
  || git clone https://github.com/tosnetwork/tos-ops.git "$HOME/tos-ops"
git -C "$HOME/tos-ops" fetch origin
git -C "$HOME/tos-ops" rev-parse --verify "$OPS_COMMIT^{commit}" \
  && test ! -e /opt/tos && sudo install -d -m 0755 /opt/tos \
  && (set -o pipefail
      git -C "$HOME/tos-ops" -c tar.umask=0022 archive "$OPS_COMMIT" ops \
        | sudo tar -x --no-same-owner --strip-components=1 -C /opt/tos) \
  && echo installed
```

You must see the commit you asked for, then `installed`. The files come from that
commit, not from the files in `~/tos-ops`. Without `installed`, do not go on: the
commit is missing, or `/opt/tos` already exists. Send us the output.

**Clock.**

```bash
sudo /opt/tos/scripts/setup-time.sh
python3 /opt/tos/scripts/check-clock.py
```

The last line must start with `clock ok:`. To add a server near you, name it:
`setup-time.sh time.cloudflare.com`. A warning names an added server that does
not answer.

**Firewall.** Admit UDP 30001 and 31001 from anywhere and SSH from your own
addresses. TCP 30002 (the console) must stay closed: it listens on every address.
Open the two UDP ports in your provider's firewall too. An nftables example comes
with the tools:

```bash
sudo cp /opt/tos/firewall/tos.nft /root/tos.nft
```

Edit the `tcp dport 22` line in `/root/tos.nft` to your own address range, keep a
second SSH session and the provider's console open, and load it with `sudo nft -f
/root/tos.nft`. The file does not load itself after a reboot; arrange that with
your system's own means.

**Host check.**

```bash
sudo python3 /opt/tos/scripts/preflight.py --local \
  --profile /opt/tos/network/profile-mainnet.json \
  --name <NODE_NAME> --role validator --public-ip <PUBLIC_IPV4> \
  --out /tmp/preflight-<NODE_NAME>.json
```

Until we give you your node name in step 3, use a short name of your own here, with
small letters, digits and hyphens. It only labels this report.

There must be no `FAIL`. Fix every `FAIL` and run again with a new `--out` name.
Expected warnings at this stage: `udp` (a host cannot prove its own ingress),
`ufw` when you use nftables, and `sha256-backend` (`not yet verifiable`) until the
node is built in step 4.

## 3. Acceptance test and agreement

We send you its steps and the addresses to test against. It
adds a disk speed limit (95th percentile of a synchronous 4 KiB write at most 10
ms) and a QUIC test to every current validator. After it passes, we sign the
partner agreement and send you the two values step 4 needs.

## 4. Build and prepare

You need two values from us first: your **node name** and your **pool owner
address**. The address starts with `0:`, followed by 64 hex digits: the pool
belongs to a post-quantum wallet that signs on an offline machine of ours. `<OPERATOR_LABEL>` below is the public name you chose. The node cannot start without the pool that is derived from them.

**Do this first if the server ever built `tosctl`,** for the test network too.
Old objects can otherwise end up in the new binary. On a new server it does
nothing:

```bash
sudo test ! -e /var/lib/tos-build/tosctl-target \
  || sudo mv -T /var/lib/tos-build/tosctl-target /var/lib/tos-build/tosctl-target.old
```

Then build:

```bash
TOS_COMMIT='43f038379bb06bbc399740c91fda2f0ba96ef94b'
sudo /opt/tos/scripts/build-node-binaries.sh --rev "$TOS_COMMIT" --role validator
sudo /opt/tos/scripts/build-tosctl.sh --rev "$TOS_COMMIT"
```

Then prepare the host. **`--network mainnet` is what makes it a mainnet host.**

```bash
sudo /opt/tos/scripts/install-node.sh prepare --role validator --network mainnet \
  --profile /opt/tos/network/profile-mainnet.json \
  --public-ip <PUBLIC_IPV4> \
  --release "/var/lib/tos-build/release-$TOS_COMMIT" --rev "$TOS_COMMIT" \
  && grep -x TOS_NETWORK_KIND=mainnet /etc/tos/network.env \
  && sudo /opt/tos/scripts/init-operator.sh --name <NODE_NAME> --wallet-only
```

The wallet is made only if the server was prepared for mainnet.

You must see:

- `TOS_NETWORK_KIND=mainnet`;
- the public consensus key (`algorithm mldsa44`, `key_id`, `public`);
- as the last line, `op-<NODE_NAME>` and your operator wallet's address.

`prepare` creates your consensus key on the server. Do not run it twice and do
not delete its files.

**Backups.**

| What | Back it up? |
| --- | --- |
| Consensus seed, `/var/lib/tos/validator/keys/pq-consensus.seed` | Yes: encrypted and offline, made by you alone. **Never run it on two servers at once.** |
| Operator wallet, `/var/lib/tos-ctl` and `/etc/tos/tosctl.env` | No. It holds fee money only and never leaves the server. |
| Node database, `/var/lib/tos/validator` | Never copy or restore it. It holds the record of what your node has signed. |

## 5. Send your bundle

The bundle is one file with public facts about your server and node. It holds no
key.

```bash
TOS_COMMIT='43f038379bb06bbc399740c91fda2f0ba96ef94b'
if sudo test -e /root/tos-bundle; then
  sudo mv -T /root/tos-bundle "/root/tos-bundle.$(date -u +%Y%m%dT%H%M%SZ)"
fi &&
sudo install -d -m 0700 /root/tos-bundle &&
sudo python3 /opt/tos/scripts/preflight.py --local --name <NODE_NAME> \
  --role validator --public-ip <PUBLIC_IPV4> --out /root/tos-bundle/preflight.json &&
python3 /opt/tos/scripts/check-clock.py | sudo tee /root/tos-bundle/clock.txt &&
sudo python3 /opt/tos/scripts/tos-operator.py bundle \
  --name <NODE_NAME> --operator-label <OPERATOR_LABEL> --rev "$TOS_COMMIT" \
  --pool-owner=<POOL_OWNER_ADDRESS> --preflight /root/tos-bundle/preflight.json \
  --clock /root/tos-bundle/clock.txt --out-dir /root/tos-bundle
```

The first lines move an older report aside, from the test network or an earlier
run, so the bundle only ever holds a fresh one. If a check fails, the block stops
there; fix it and run the whole block again.

Run it before you start the node, and after the build: the preflight must show
`sha256-backend` as PASS. After a restart of the server, wait until
`check-clock.py` says `clock ok` (we measured 5 to 8 minutes).

You must see `bundle-<NODE_NAME>.tar sha256=…` and `pool -1:<64 hex>`. The 64 hex
digits are your **validator id**. Send the file and its SHA-256 by direct
message, not in public: it holds your IP address.

## 6. Start the node and synchronize

Wait until we confirm your bundle. Download the global config. If our announcement
names a newer one, take its link and its SHA-256 instead of these two:

```bash
GLOBAL_CONFIG="$HOME/global-config-mainnet.json"
CONFIG_SHA256='44678f0a928ce0210f6405f0b80e897cb3b68cf9b638f9c8d380d0f338ebc7c5'
curl -fsSL -o "$GLOBAL_CONFIG" \
  https://raw.githubusercontent.com/tosnetwork/tos-ops/1c2e39538c278889fd5ad12c8776526124f19180/ops/network/global-config-mainnet.json
```

In the same terminal, check it and start:

```bash
VALIDATOR_ID='<64_HEX_DIGITS>'
printf '%s  %s\n' "$CONFIG_SHA256" "$GLOBAL_CONFIG" | sha256sum --check \
  && sudo /opt/tos/scripts/install-node.sh activate --role validator \
       --global-config "$GLOBAL_CONFIG" --sha256 "$CONFIG_SHA256" \
       --validator-id "$VALIDATOR_ID"
systemctl is-active tos-validator
sudo sh -c 'grep -h "post-quantum consensus custody" /var/log/tos/validator/node.log*'
```

You must see `active`, and a custody line with your validator id.

**Do not pass `--genesis-ceremony`.** That option is only for the validator that
created the chain.

### How long it takes

| Start | What to expect |
| --- | --- |
| From the first block | The chain makes about 2.4 blocks a second. In a rehearsal, servers in Japan with a peer in France fetched about 10 a second. A chain that is two weeks old then takes 4 to 5 days. |
| From a recent state | The published config can name a recent starting block. In a rehearsal the state itself took 12 seconds and the remaining 11,000 blocks took 16 minutes. |

So start as early as you can, and always use the newest published config for a
new install. A node that is already running does not need a newer one.

### Is it synchronized?

```bash
sudo bash -c 'set -a; . /etc/tos/tosctl.env; set +a; cd /var/lib/tos-ctl; runuser -u tos-ctl -- tosctl node status'
date -u
sudo python3 /opt/tos/scripts/check-host-disk.py --min-free-gib 20
```

1. `Last MC block` is the block height of your node. It rises when you ask again.
2. `Block time` is within two minutes of `date -u`. A block that recent means that
   your node has caught up with the network. **Do not go by `Sync status`:** it
   says `synced` whenever the node answers, even when it is far behind.
3. `unit_active` is `active` and `head_age_seconds` is below 120.

An error such as `node not synced` is normal until the first sync has finished.

### Is it on the right chain?

Check this once, after the first sync:

```bash
curl -fsS --max-time 5 http://127.0.0.1:8081/ -H 'Content-Type: application/json' \
  --data '{"jsonrpc":"2.0","id":1,"method":"getMasterchainInfo","params":{}}' \
  | python3 -m json.tool
```

`result.init` shows the zero state, in base64:

- `root_hash`: `IpK1MAkV/Q8J/l/9M3eCSyztfOo2rnM0Tc0DFj9TztM=`
- `file_hash`: `SnEElemF9Dz5XypT4XBP7pCMCt5gX8eWkgYrh46yO3I=`

## 7. Join the elections

**Just before we start**, look for the custody line:

```bash
sudo sh -c '{ journalctl -u tos-validator -o cat --no-pager; cat /var/log/tos/validator/node.log*; } \
  | grep -a "post-quantum consensus custody" | tail -n 1'
```

If it shows your validator id, go on. The node writes this line only when it
starts, and hours of running push it out of the log. If nothing is printed,
tell us, and restart the node when we agree. Your node is not in the validator set
yet, so this restart affects nobody. Wait until it is synchronized again and look
once more:

```bash
sudo systemctl restart tos-validator
```

Without the line, the next command refuses with `node reports no post-quantum
consensus custody line`.

Then run the QUIC test of the acceptance test once more, to the validators we
name.

We send the fee money, create your pool and send your stake. The first partner
validators join together, because a set of two validators would stop whenever one
of them is offline. We agree the time with your group, and everybody must be
reachable. When we hand over, run:

```bash
sudo python3 /opt/tos/scripts/tos-operator.py onboard --name <NODE_NAME> \
  --pool=<POOL_ADDRESS> --owner=<POOL_OWNER_ADDRESS> --out /tmp/onboard-<NODE_NAME>.json
systemctl is-active tos-elections
sudo journalctl -u tos-elections -n 40 --no-pager
```

`<POOL_ADDRESS>` is `-1:` followed by your validator id. You must see a JSON
summary with `"elections_unit": "active"`. Send us that file **before the next
election opens**.

From then on the server stakes by itself. In a rehearsal the stake reached the
election contract within a minute of the opening.

Your first term starts after the first election you take part in. We then send a
second stake to your pool; you do nothing for it. Two are needed because the
first is still locked when the next election opens.

### The election clock

Every term starts 65,536 s after the previous one. For a term that starts at S:

| Event | Time |
| --- | --- |
| Election opens | S − 32,768 s (9 h 6 min before) |
| Election closes | S − 8,192 s (2 h 17 min before) |
| Term starts, handover | S |
| Term ends | S + 65,536 s (18 h 12 min after) |
| Stake can return to the pool | S + 98,304 s (27 h 18 min after) |

**The time of day moves every term.** Print the planned times of the current and
the next term, in UTC:

```bash
python3 - <<'PY'
import time
G, T = 1798761600, 65536
n = max(0, (int(time.time()) - G) // T)
utc = lambda t: time.strftime("%Y-%m-%d %H:%M", time.gmtime(t))
for k in (n, n + 1):
    s = G + k * T
    print(f"term {k}: starts {utc(s)}, ends {utc(s + T)}; "
          f"next election {utc(s + T - 32768)} to {utc(s + T - 8192)}, id {s + T}")
PY
```

This is the plan. A late election would move all later times. The log of
`tos-elections` shows the real closing time while an election is open.

**The quiet time for maintenance** runs from 15 minutes after a handover until
the next election opens, about 8 hours 50 minutes.

## 8. Daily checks

```bash
python3 /opt/tos/scripts/check-clock.py
systemctl is-active tos-validator tos-elections
systemctl show tos-validator tos-elections -p Id -p NRestarts
sudo python3 /opt/tos/scripts/check-host-disk.py --min-free-gib 20 --cpu-sample 3
sudo journalctl -u tos-elections --since '-20 hours' --no-pager | grep -E 'ERROR|stake found in elector' | tail -20
sudo bash -c 'set -a; . /etc/tos/tosctl.env; set +a; cd /var/lib/tos-ctl; runuser -u tos-ctl -- tosctl wallet ls'
```

| Check | Good | Act when |
| --- | --- | --- |
| Clock | `clock ok:` | anything else: run `setup-time.sh` |
| Services | `active` twice | not active: [section 10](#10-when-something-is-wrong) |
| Restarts | the number does not grow | it grows |
| Head age | below 120 s | above, for more than 5 minutes |
| Free disk | far above 20 GiB | below 100 GiB: tell us |
| Stake | `stake found in elector` with the `election_id` of the election that is open now | missing 30 minutes after the opening: tell us at once |
| Operator wallet | above 15 TOS | below: tell us, we top it up. A term costs about 1.44 TOS |

**Look at the stake in every election,** 30 minutes after it opens. An election
opens every 18 hours, so one look a day misses some. The [schedule](#the-election-clock)
prints the opening time and the election id. A line with an older id is from an
earlier election.

Never print or send `/etc/tos/tosctl.env`.

**Alarms.** We cannot see your server. Set up your own alerts, at least for: the
clock, a stopped service, head age, free disk and a missing stake. For the clock, put this line in
`/etc/cron.d/tos-clock`, and forward `tos-clock` errors to yourself:

```text
*/10 * * * * root python3 /opt/tos/scripts/check-clock.py --quiet --boot-grace 900 || logger -p user.err -t tos-clock "clock not NTP-disciplined"
```

**System updates.** Keep security updates on. The install defers the restart of
every `tos-` service, so an update does not restart your node. A new kernel needs
a reboot: plan it with us, in the quiet time.

## 9. Upgrades and restarts

We announce every upgrade with the commit, the deadline and a slot for each
validator. **One validator at a time**, and never before your slot. Ask before
any restart of a node that is running well.

```bash
sudo /opt/tos/scripts/upgrade-node.sh build --rev <NEW_COMMIT>
```

Run `build` any time before your slot; the node keeps running. In your slot:

```bash
sudo /opt/tos/scripts/upgrade-node.sh swap --rev <NEW_COMMIT> --coordinator-approved
```

Pass `--coordinator-approved` only in the slot we gave you. Without it the script
applies the test network's fixed hours, which mean nothing on mainnet. For the
same reason ignore a `12:00 UTC` in its messages: the limit is the opening of the
next election. It must
end with `UPGRADE OK`; send us the lines it prints. In a rehearsal each validator
was offline for about 45 seconds.

This updates the node only, not `tosctl`. When an upgrade needs a new `tosctl` too,
the announcement says so and gives its commands and its checks.

If it fails, do not repeat it and do not reinstall an older version. Send us the
output.

Leave `/opt/tos` as it is unless we name a new `tos-ops` commit.

## 10. When something is wrong

| What you see | What to do |
| --- | --- |
| `tos-elections` stopped or restarting | Read `sudo journalctl -u tos-elections -n 40`. It restarts itself and waits until the node is synchronized. If it still fails with a synchronized node, send us the lines: without it no stake is sent. |
| `tos-validator` stopped | Read `sudo journalctl -u tos-validator -n 100`. The service restarts itself after a crash. After exit status 2 it does not: that is a refusal. Do not force it; send us the line. |
| Head does not rise | Run `tosctl node status` as in [section 6](#is-it-synchronized) twice, a minute apart. If `Last MC block` is the same, send us that height and the UTC time at once: we tell you whether the network moves. Meanwhile check your disk, clock and network. |
| Head far behind after downtime | Wait. In a rehearsal a validator caught up in 4 minutes after 18 minutes offline. `tos-elections` may restart until the node is synchronized; that is normal. |
| Stake missing in an open election | Send us the last 40 lines of `tos-elections`. Do not send anything from the wallet. |
| Disk filling | Tell us before free space falls below 100 GiB. Never delete files under `/var/lib/tos`. |
| A key may be exposed | Stop `tos-elections` and `tos-validator`, then tell us. |
| Server lost | Tell us before you rebuild. The new server gets new keys. **Do not start the old seed anywhere** until we have agreed how. |

Never reset the database, delete a lock, or copy a database to make an error go
away. With a report, send the UTC time, your node name, the last height, the
service status and the log lines. Remove IP addresses in a public place.

**Moving to another server** follows [Move a validator to a new
host](OPERATOR.md#move-a-validator-to-a-new-host), with three changes: use
`/opt/tos` and `tos-*`, add `--network mainnet --profile
/opt/tos/network/profile-mainnet.json` to `prepare`, and agree the time with us
first.

## 11. Leaving

1. Tell us at least three days ahead. We must keep enough validators in the set.
2. In the quiet time, after the election for your last term has closed:

   ```bash
   sudo /opt/tos/scripts/disable-elections.sh --name <NODE_NAME>
   ```

3. **Keep both services running.** Your node must sign until its last term ends,
   and `tos-elections` brings the last stake back to the pool. Allow two days.
4. Stop the services only when we confirm that your pool is in no validator set
   and every stake has returned.

Mainnet has no script that wipes a host. We send you the last steps for the
server then. Destroy the consensus seed and its backup only after our
confirmation.

## Before you ask

- [ ] The two UDP ports are open at the provider **and** on the server
- [ ] `check-clock.py` says `clock ok`
- [ ] `/etc/tos/network.env` says `mainnet`
- [ ] The global config's SHA-256 is the published one
- [ ] The custody line shows your validator id
