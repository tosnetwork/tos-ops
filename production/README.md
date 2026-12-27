# Production network: planning only

This directory holds **designs and the mainnet service units, not an accepted
production deployment**. For an independent public-testnet operator use
[OPERATOR.md](../testnet/OPERATOR.md); for any operation read
[AGENTS.md](../AGENTS.md). Do not copy the local/testnet profile into mainnet.

**Scope rule.** Only what a production validator operator needs belongs here,
shaped like upstream TON's operator tooling: install and upgrade, systemd
units, key custody, monitoring and alerting, and a read-only network check.
Test harnesses, load generators, judges, calibration and sweep tools,
acceptance evidence and experiments belong in [`testnet/`](../testnet/README.md)
or [`local/`](../local/README.md), never here. Testnet acceptance tooling and its
evidence are in [`testnet/acceptance/`](../testnet/acceptance/).

| File | Use |
| --- | --- |
| [Production-Node.md](Production-Node.md) | Roles, custody, layout, retention, lifecycle, maintenance and [acceptance gaps](Production-Node.md#12-gaps-before-this-procedure-can-be-followed) |
| [Hardware-and-Hosting.md](Hardware-and-Hosting.md) | Proposed capacity, endurance and failure-domain requirements |
| [systemd/](systemd/) | The units a mainnet host gets, generated from the test network's ([below](#preparing-a-mainnet-host)) |
| [firewall/tos.nft](firewall/tos.nft) | The inbound policy example with the mainnet table, generated the same way |
| [scripts/check-network.py](scripts/README.md) | Read-only network correctness check |

The installer is the test network's,
[`install-node.sh`](../testnet/scripts/install-node.sh), told which network the
host runs; there is no deployment acceptance suite here. The units assume
`/usr/local/bin`, `/etc/tos`, `/var/lib/tos/<role>` and `/var/log/tos/<role>`;
a live installation, network artifacts, release provenance and live acceptance
need separate approval.

## Preparing a mainnet host

A host is a test network host unless it is prepared as a mainnet host:

```bash
sudo install -d -m 0755 /opt/tos
sudo cp -a tos-ops/testnet/. /opt/tos/
sudo chown -R root:root /opt/tos
# put the mainnet network profile at /opt/tos/network/profile.json, or name it with --profile
sudo /opt/tos/scripts/install-node.sh prepare --network mainnet --role validator \
  --public-ip <PUBLIC_IPV4> --release <RELEASE_DIR> --rev <TOS_COMMIT>
```

`prepare --network mainnet` writes the root-owned marker `/etc/tos/network.env`
(kind, unit prefix, install root and the profile's path), and **the marker
decides from then on**: every host script reads its names from it, with no
further option, and the Python tools read the marker's profile when none is
named.

| | Mainnet host | Test network host (no marker) |
| --- | --- | --- |
| Units | `tos-validator`, `tos-fullnode`, `tos-dht`, `tos-elections`, `tos-wallet-index`, `tos-rpc` (`.service`) | `tos-testnet-<role>.service` |
| Install tree | `/opt/tos` | `/opt/tos-testnet` |
| Firewall table | `inet tos` (example left at `/etc/tos/tos.nft`; edit and load it as the operator guide describes) | `inet tos_testnet` |
| Profile | the marker's `TOS_PROFILE`, which must be of kind `mainnet` | the tree's `network/profile.json` |

The role decides which units are installed, exactly as on the test network. A
host is one or the other: `--network mainnet` is refused on a host that has a
`tos-testnet-*` unit or `/opt/tos-testnet`, every script refuses a host whose
units contradict its marker, and the marker is never rewritten. `--standby`,
`retire-host.sh` and `migrate-nonroot-services.sh` refuse on a mainnet host.

There is one set of unit files and one firewall example, the test network's.
A mainnet host's are those files with only the names rewritten
(`host_naming.py render`), done by the installer at install time. The copies
under [systemd/](systemd/) and [firewall/](firewall/) show the result and are
checked by a test; after changing a test network unit, regenerate its copy:

```bash
python3 testnet/scripts/host_naming.py render testnet/systemd/tos-testnet-validator.service \
  > production/systemd/tos-validator.service
```

Node interfaces were checked against tos `85c679c3454f306eb867e25b1960ae3d757bd3dd`.
Available tooling does not establish mainnet readiness. Keep generated state,
keys and private inventory outside the repository.

## Network correctness checks

The read-only [HTTP checker](scripts/README.md) takes an explicit network identity,
compares independent nodes, checks the active and previous Elector results and
reuses the consensus proof verifier from a held anchor. It needs no validator
keys or SSH. Follow its [pinned proof-library build instructions](scripts/README.md#build-the-verifier)
before running it. Its testnet [recorded evidence](../testnet/acceptance/evidence/README.md)
identifies the verifier build and the historical Config32 proof availability
limitation. This tooling does not establish mainnet readiness or replace
deployment acceptance.
