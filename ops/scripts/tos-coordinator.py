#!/usr/bin/env python3
"""The coordinator's side of the public testnet genesis ceremony.

FOR APPLICANTS AND OPERATORS: what happens to the files you send

  Your application package (apply-<discord handle>.tar) and your bundles
  (bundle-<node>.tar, bundle-<node>-final.tar) are read here, in memory, never
  unpacked to disk and never published as they are. tos_apply.py and
  tos_bundle.py list every file and field they hold and everything they
  never hold; the same allowlists are enforced again here, and a package with
  any other file, a link, or anything that looks like private material is
  refused.

  Step by step:
    1. apply-file stamps each application package with the time it reached the
       coordinator (your machine's clock is not used) and files it privately.
    2. intake-apply checks every package, groups packages of one Discord handle
       (identical host fingerprints under different handles are only listed
       for the coordinator, never merged or told), runs seat-selection.py on them
       (hardware first, then receipt time; the latest package before the
       deadline counts), gives the qualified applicants after the 20 seats
       whose application states the archive disk floor free a standby seat (up
       to elections.max_standby; the rest form the overflow list, in order),
       creates each seat's and standby seat's pool owner (roster) and writes
       one notification per applicant: seat or standby seat (with your node
       name, operator label and pool owner address), waiting (overflow) list,
       or not eligible with the reasons.
    3. intake checks every Dec 3 bundle: the preflight (no FAIL; sha256,
       sha256-backend and disk PASS; only the waivers the coordinator
       recorded), the clock line, your checksums against the team's reference
       build for your Ubuntu release, record.json, that your pool derives from
       your operator wallet and your seat's pool owner, that the node is
       seated, and that no wallet, pool, ADNL id, consensus key or IPv4 is
       shared with another bundle. With --final it checks the Dec 4 bundles
       against the announced final revision, profile.json and global config.
    4. What becomes public: only record.json (in genesis-records.json) and the
       pool, owner and operator wallet addresses (in pools.json). Your Discord
       handle, answers, hardware and preflight stay with the coordinator.

  What the coordinator sees, and what you may get back:
    | node   | status   | problems                                    | notes |
    | ext-01 | accepted |                                             | checksums equal the team's Ubuntu 24.04 reference |
    | ext-02 | failed   | pool: the pool in record.json ... is not ... |       |
    Hello,

    your bundle for ext-02 (sha256 <64 hex>) was checked and is not accepted yet:

     - the pool in record.json (-1:<hex>) is not the pool of your pool owner ...
       Fix: Use the pool owner address from your seat notification exactly ...

  Send everything privately to your coordinator by Discord direct message.
  Nobody will ever ask you for a key, a seed, a password or a payment.

COORDINATOR COMMANDS (December 1-4, decisions 69 and 70)

  apply-file PACKAGE --into DIR [--received ISO8601]
      Check and file one received application package with its receipt time
      (default: now).

  intake-apply DIR --out NEW_DIR --tos-commit SHA --ops-commit SHA
               [--deadline 2026-12-02T00:00:00Z] [--seats 20]
               [--coordinator HANDLE] [--ceremony DIR --tos-root DIR --fift PATH]
      Build seat-selection.py's applicant table from the filed packages, run it
      (seats, waiting list, ineligible with reasons, the recruitment gate),
      write applicants.csv, seats.json, selection.txt and the notifications;
      every seat and standby notice names the full tos and tos-ops commits to
      build (--tos-commit, --ops-commit: refused unless both are 40 hex);
      with --ceremony also the roster (roster.json) and its pool owners.
      Exit 1 when the recruitment gate fails. Personal data: keep NEW_DIR
      outside the repository.

  roster --seats RESULT.json --out ROSTER.json --ceremony DIR --tos-root DIR --fift PATH
         [--labels FILE] [--names FILE] [--vacate NODE]... [--promote APPLICANT]...
      Node names (ext-NN), operator labels and one pool owner per seat
      (tos-elections.py's offline owner wallet, made before any bundle so
      the owner address goes into the seat notification). Rerun with --vacate
      and --promote: a vacated seat goes to standby #1 (it keeps its node and
      becomes a seat), and to an overflow applicant only once no standby is
      left; every freed standby slot is refilled from the overflow list, in
      order, with an applicant who stated the archive disk floor free. A node
      name is never reused. --names FILE (JSON, applicant name -> node name)
      sets the node name of every seat when the roster is created, for a round
      whose returning operators keep their names and whose newcomers are
      numbered after them; without it seat N is ext-NN.

  seat-list --roster ROSTER.json --out SEATS.json --selected-utc YYYY-MM-DD --note TEXT
      The public seat list of the round (tos-testnet.seat-list.v1): for every
      seated node its name, operator label and pool owner address, in node
      order, and the same for standby nodes. Nothing else of the roster is
      copied; applicant names stay private. SEATS.json must not exist.

  reference --release DIR [--tosctl-build-info FILE] --out REF.json
      A team reference build (release SHA256SUMS, BUILD-INFO, tosctl digest)
      for one Ubuntu release, checked against the release files.

  standby-probe --targets FILE --global-config FILE --lite-client PATH --out FILE.jsonl
      The standby reward measurement (VALIDATOR-REWARD-TERMS.md): at each
      signer-tally sample time (00, 04, 08, 12, 16 and 20 UTC), ask every
      standby host's public lite server, read-only, for its newest masterchain
      block (`lite-client -c last`) and record it as synced when that block is
      at most 60 s old, else behind or unreachable. FILE lists each standby's
      node name, public IPv4:port and lite server public key (from its
      onboarding summary). One JSON line is appended per run; exit 1 unless every
      host is synced.

  intake DIR --roster ROSTER.json --tos-commit COMMIT --tos-root DIR --out NEW_DIR
         [--reference REF.json]... [--waivers FILE] [--reply-by TEXT]
         [--register --ceremony DIR --fift PATH]
         [--final --accepted INTAKE.json --prep-revision C --final-revision C
          --profile-sha256 H --global-config-sha256 H]
      Check every bundle-<node>.tar in DIR (filed under the seat that sent it)
      and write status.md, status.json, replies/<node>.txt (ready to send) and,
      for Dec 3, accepted/<node>.json and intake.json (E and the accepted
      records). --register records the accepted pools in the ceremony through
      `tos-elections.py pool` (run it once, when the records close). A
      release with no team reference is compared among its bundles; a lone
      bundle of such a release is `unverified` (not accepted, no reply: add a
      reference and rerun). BUILD-INFO's Ubuntu release must be the one the
      bundle's preflight os check found. A malformed bundle is refused by file
      name and the others are still checked. Exit 1 unless every seat is
      accepted.

Every output is public except main-wallet.pk, and nothing is ever overwritten:
a ceremony that has to change an input starts again in a new directory.
wallets.json (wallet label -> public key or address) is only ever extended:
tos-elections.py adds the operator and load-test wallets to it, and a
later reset reads it through --previous-ceremony to refuse reused wallet keys.

  plan --external-validators E | --intake INTAKE.json [--write FILE]
      (--intake takes E from intake's accepted count.) Print what the profile's election parameters imply for E external
      validators (tos_lib.election_plan): the stake every pool places (one
      unit, the team's validator included), every pool's principal and
      funding, the bootstrap wallet (one team pool and E external pools), the
      genesis supply, the resulting weight split and how many validators may
      be offline before the elected set stalls, after checking that a
      team-only election concludes and that the team pool and E external
      pools are all elected with every stake counted in full. E is at most
      elections.max_external_validators (20: 21 seats less the team's one);
      a larger E is refused. The ceremony copies
      elections.external_validators, elections.bootstrap_wallet_tos and
      genesis.total_supply_tos from it into the profile; --write FILE writes
      a copy of the profile with them set (a new file only).

  manifest --ceremony DIR --tos-root DIR [--previous FILE ...]
           [--external RECORD ... | --intake INTAKE.json] RECORD [RECORD ...]
      (--intake gives intake's accepted records as the --external ones.)
      Check the operator records (tos-operator.py record): the positional
      ones are the genesis set, exactly genesis.validators of them in
      validator index order (the team's validator); each --external one is
      a registered external validator, exactly elections.external_validators
      of them, which stands from the first election and is not in the zero
      state. Pack validator-pq.pub from the genesis set: with tos
      scripts/prepare-pq-genesis-manifest.py checked against an independent
      packing when the set is four records, which is all that packer takes,
      and otherwise with the independent packing alone (genesis reads the
      set back from the zero state either way). DIR holds only what
      `tos-elections.py pool` wrote before it (pools.json, wallets.json,
      the pool owners' public files and keys), and the records' validator ids
      must be exactly the staking pools recorded there. Writes
      genesis-set.json (the genesis set) and genesis-records.json (every
      registered record, the genesis set first): onboarding accepts a pool
      genesis-records.json names, and onboards one in genesis-set.json as a
      team pool, over SSH. No two records may share an identity or a host. After
      a reset, pass every earlier epoch's genesis-records.json with
      --previous: all epochs share global id 2, so no validator id, consensus
      key id or ADNL id may be reused. Wallet keys are checked by genesis,
      onboard and load (--previous-ceremony).

  join --ceremony DIR --intake FILE [--tos-commit COMMIT] [--previous FILE ...]
      After genesis: register the accepted external seats of an intake whose
      pools `intake --register` recorded. Writes joined-records.json;
      genesis-records.json stays as it is. Refuses a record that shares an
      identity or a host with any registered validator. Signs and sends nothing;
      `tos-elections.py onboard --no-host` then funds each seat.

  genesis --ceremony DIR --tos-root DIR --tos-build DIR --epoch UNIX_SECONDS
          [--previous-ceremony DIR ...]
      Refuses a tos checkout with uncommitted changes and, when the profile
      names genesis.tos_revision, a checkout whose HEAD is another commit;
      genesis.json records the checkout (tos_revision) and the profile's pin
      (tos_revision_profile).
      Copy the canonical template gen-zerostate.fif, replace only its mainnet
      global id and genesis epoch, the profile's validator schedule
      (ConfigParam 15 and the initial set's lifetime), global version
      (ConfigParam 8) and basechain gas credit (the gas_credit field of
      ConfigParam 21, when the profile names genesis.basechain_gas_credit),
      write the profile's ConfigParam 49 consensus suite
      policy if it names one, define the AUTH
      network tag (tos_lib.patch_template), replace the genesis set size,
      ConfigParam 16 and 17 and the bootstrap balance with the profile's
      (tos_lib.patch_genesis_set; refused until the ceremony has set
      elections.external_validators and the plan values), and run create-state with
      SOURCE_DATE_EPOCH. The tag comes from TOS_AUTH_NETWORK_TAG (64
      hexadecimal digits, as tos tooling takes it) and must equal the
      profile's genesis.auth_network_tag, which is SHA-256 of its rule; a
      tag an earlier epoch's genesis.json recorded is refused. The bootstrap wallet's public key
      is derived from the new main-wallet.pk and, after a reset, checked
      against every earlier epoch's ceremony directory given with
      --previous-ceremony (repeat for each): the bootstrap wallet sits at the
      fixed address -1:111...1 on every epoch, so only a fresh key keeps a
      transfer signed on an earlier epoch from replaying on this one. Then
      create-state runs a second time in a separate directory with the same
      inputs and the same main wallet key, and the step refuses unless every
      output is byte-identical. Then it reads the zero state back (after
      checking its parser against create-state's root hash) and refuses
      unless ConfigParam 8 is the profile's version, ConfigParam 48 is the
      initial AUTH policy for this tag and 48 is in both ConfigParam 9
      (mandatory) and 10 (critical), as the node requires from version 16,
      and ConfigParam 49 is exactly the profile's genesis.pq_consensus_suites
      policy and critical (absent and not critical when the profile names
      none) and admits the algorithm of every genesis validator. It refuses
      unless the gas_credit of ConfigParam 21 (basechain) is the profile's
      (the template's 20000 when it names none) and that of ConfigParam 20
      (masterchain) the template's 10000; genesis.json records both as
      gas_credits.
      It also refuses unless ConfigParam 5 names the blackhole -1:ff...ff,
      burns no fees (0/1) and is critical; the bootstrap wallet -1:111...1 holds
      exactly elections.bootstrap_wallet_tos and the state exactly
      genesis.total_supply_tos (the wallet plus the Elector's and the Config
      contract's 500 TOS each), the balances adding up; and ConfigParam 15 read
      from the state is the profile's schedule; and ConfigParam 16 and 17 are
      the profile's limits and the validator set is exactly the genesis set
      of genesis-set.json, in order, all main validators of equal weight.
      Writes genesis.json (with
      main_wallet_public_key, auth_policy: the tag, its rule and the ConfigParam
      48 cell hash, with a policy the ConfigParam 49 cell hash and mask, and
      bootstrap: the ConfigParam 5 cell hash, the blackhole and the balances),
      main-wallet.pub and wallets.json.

  global-config --ceremony DIR DHT_NODE.json [DHT_NODE.json ...]
      Build global-config.json from the zero state and the signed DHT records
      (tos-dht.py prepare), and its SHA-256.

The epoch is the chain's genesis time: blocks cannot be produced before it,
and the genesis validators are authorized for the profile's
genesis.initial_set_valid_for_seconds after it. Choose
it so that the genesis set's nodes are installed and started before it, and announce it.
"""

from __future__ import annotations

import argparse
import base64
import csv
import datetime
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tos_apply as ta  # noqa: E402
import tos_bundle as tb  # noqa: E402
import tos_lib as lib  # noqa: E402

OUTPUTS = (
    "zerostate.boc",
    "zerostate.rhash",
    "zerostate.fhash",
    "basestate0.boc",
    "basestate0.rhash",
    "basestate0.fhash",
    "main-wallet.addr",
    "elector.addr",
    "config-master.addr",
)


def genesis_published(kind: str) -> tuple[str, ...]:
    """What a genesis publishes into the ceremony directory (genesis.json last); the
    genesis script's name follows the network kind."""
    return OUTPUTS + (
        lib.genesis_script_name(kind),
        "main-wallet.pub",
        "create-state.out",
        "secret/main-wallet.pk",
    )


MAX_EPOCH_AHEAD = 14 * 86400
MAX_EPOCH_BEHIND = 3600


# The genesis set size tos scripts/prepare-pq-genesis-manifest.py packs.
TOS_PACKER_RECORDS = 4

# What `tos-elections.py pool` writes into the ceremony before the manifest, and
# the directory where a person places the public files of an offline owner's wallet
# before `pool --quantum-owner` records the seat.
OWNER_WALLETS_DIR = "owner-wallets"
STAKING_ENTRIES = {
    "pools.json",
    "wallets.json",
    ".wallets.json.lock",
    "pool-owners",
    "secret",
    OWNER_WALLETS_DIR,
    # What `pool --quantum-owner` records of the owner's tool deriving the address.
    "owner-identity-checks.jsonl",
}
STAKING_SECRET = re.compile(r"^pool-owner-[A-Za-z0-9_-]+\.pk$")
# The two public files of an offline owner's wallet, and no other.
OWNER_WALLET_FILES = ("owner-online.json", "wallet-identity.json")
OWNER_KIND_COORDINATOR = "ed25519-coordinator"
OWNER_KIND_OFFLINE = "quantum-offline"
# Written by the manifest step when a seat has an offline owner: the SHA-256 of that
# owner's public files as the manifest saw them. The genesis step compares again.
OWNER_WALLETS_MANIFEST = "owner-wallets.json"


def offline_owner_wallets(ceremony: Path) -> dict[str, tuple[str, str]]:
    """owner wallet name -> (seat, owner address), of every seat pools.json records
    with an offline owner."""
    path = Path(ceremony) / "pools.json"
    pools = json.loads(path.read_text()) if path.is_file() else {}
    wallets: dict[str, tuple[str, str]] = {}
    for seat, entry in pools.items():
        kind = entry.get("owner_kind") if isinstance(entry, dict) else None
        if kind not in (None, OWNER_KIND_COORDINATOR, OWNER_KIND_OFFLINE):
            raise lib.OpsError(f"{path} records {seat} with the unknown owner kind {kind!r}")
        if kind != OWNER_KIND_OFFLINE:
            continue
        wallet = entry.get("owner_wallet")
        if not isinstance(wallet, str) or not wallet or wallet in wallets:
            raise lib.OpsError(
                f"{path} records {seat}'s offline owner without an owner wallet of its own"
            )
        wallets[wallet] = (seat, str(entry.get("owner")))
    return wallets


def owner_wallet_files(ceremony: Path) -> dict[str, dict]:
    """seat -> its offline owner's address, wallet name and the SHA-256 of that
    wallet's two public files, for every seat recorded with an offline owner; or a
    refusal.

    The directory owner-wallets/ holds exactly one directory per such seat, named as
    the seat's record names it, and each holds exactly the two public files as
    regular files. Anything else there is refused: an extra file could be a key put
    in the wrong place, and a directory no record names is a wallet nobody checked."""
    ceremony = Path(ceremony)
    wallets = offline_owner_wallets(ceremony)
    root = ceremony / OWNER_WALLETS_DIR
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        raise lib.OpsError(f"{root} is not a directory")
    present = sorted(e.name for e in root.iterdir()) if root.is_dir() else []
    unnamed = [name for name in present if name not in wallets]
    if unnamed:
        raise lib.OpsError(
            f"{root} holds {unnamed}, which no seat recorded with an offline owner names; "
            "use a new directory"
        )
    found: dict[str, dict] = {}
    read = elections_module().owner_public_bytes
    for wallet, (seat, owner) in sorted(wallets.items(), key=lambda item: item[1]):
        directory = root / wallet
        if directory.is_symlink() or not directory.is_dir():
            raise lib.OpsError(
                f"{seat} is recorded with an offline owner, but its directory {directory} is missing"
            )
        names = sorted(e.name for e in directory.iterdir())
        plain = all((directory / n).is_file() and not (directory / n).is_symlink() for n in names)
        if names != sorted(OWNER_WALLET_FILES) or not plain:
            raise lib.OpsError(
                f"{directory} holds {names}; an offline owner's directory holds exactly the "
                f"regular files {sorted(OWNER_WALLET_FILES)}"
            )
        found[seat] = {
            "owner": owner,
            "owner_wallet": wallet,
            # Read within the size the owner's tool accepts, then hashed.
            "files": {
                n: hashlib.sha256(read(directory / n, "the owner wallet file")).hexdigest()
                for n in names
            },
        }
    return found


def owner_wallets_unchanged(ceremony: Path) -> None:
    """Before a genesis: the offline owners and their public files are the ones the
    manifest step recorded. A ceremony without an offline owner has no record and
    must not have gained one since."""
    ceremony = Path(ceremony)
    path = ceremony / OWNER_WALLETS_MANIFEST
    now = owner_wallet_files(ceremony)
    recorded = json.loads(path.read_text()) if path.is_file() else {}
    if now != recorded:
        changed = sorted(
            seat for seat in set(now) | set(recorded) if now.get(seat) != recorded.get(seat)
        )
        raise lib.OpsError(
            f"the offline owner files of {changed} are not the ones the manifest step "
            f"recorded in {path.name}; start a new ceremony directory"
        )


def staking_ceremony(path: Path) -> Path:
    """The ceremony directory holding only the staking-account outputs, if any."""
    path = Path(path)
    if not path.exists():
        return lib.empty_dir(path)
    extra = sorted(e.name for e in path.iterdir() if e.name not in STAKING_ENTRIES)
    secret = path / "secret"
    if secret.is_dir():
        extra += sorted(
            f"secret/{e.name}" for e in secret.iterdir() if not STAKING_SECRET.match(e.name)
        )
    if extra:
        raise lib.OpsError(
            f"{path} holds {extra}; only the outputs of `tos-elections.py pool` may "
            "precede the manifest, so use a new directory"
        )
    return lib.private_dir(path)


def recorded_staking_accounts(ceremony: Path) -> set[str]:
    """The validator ids (account hex) of the pools `tos-elections.py pool` recorded."""
    path = Path(ceremony) / "pools.json"
    pools = json.loads(path.read_text()) if path.is_file() else {}
    return {
        str(entry["pool"]).split(":")[1].lower()
        for entry in pools.values()
        if isinstance(entry, dict) and str(entry.get("pool", "")).startswith("-1:")
    }


def checked_owner_wallets(
    ceremony: Path, team: set[str], profile: Path | None = None
) -> dict[str, dict]:
    """What the manifest records about the offline owners (owner_wallet_files), after
    each was checked as every later owner command checks it: the public files name
    the seat's owner, its one pool and its operator, on one network, and that
    network is the one `profile` announces, by its global id and its AUTH tag. Only
    a pool of the genesis set, the team's own, may have such an owner."""
    found = owner_wallet_files(ceremony)
    if not found:
        return found
    elections = elections_module()
    pools = json.loads((Path(ceremony) / "pools.json").read_text())
    for seat in found:
        elections.seat_owner(ceremony, seat, profile)
        owner_address_established(ceremony, seat)
        if str(pools[seat].get("pool", "")).split(":")[-1].lower() not in team:
            raise lib.OpsError(
                f"{seat} has an offline owner but is not a pool of the genesis set: only "
                "the team's own pool may have one"
            )
    return found


def owner_address_established(ceremony: Path, seat: str) -> None:
    """Refuse a seat whose offline owner's address the owner's tool has not derived
    from the identity file as it is now (tos-elections.py records that when the
    seat is registered). The validator id of the seat's pool follows from that
    address, and the pool is paid after genesis: an address its keys do not give
    would leave a validator of the genesis set that nobody can ever fund or run.
    Reads only."""
    reason = elections_module().owner_identity_unestablished(ceremony, seat)
    if reason is not None:
        raise lib.OpsError(
            f"{seat}'s offline owner is not admitted: {reason}. Run the seat's "
            "`tos-elections.py pool --quantum-owner ... --owner-tosctl PATH` again: it "
            "asks the owner's tool and records the answer"
        )


def elections_module():
    """tos-elections.py beside this file, for the pool owner and pool steps it owns."""
    spec = importlib.util.spec_from_file_location(
        "testnet_elections", Path(__file__).resolve().with_name("tos-elections.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_intake(path: Path) -> dict:
    """An intake.json the `intake` step wrote: the accepted external validators, seats
    (external_validators) and standby pools (standby_validators)."""
    intake = json.loads(Path(path).read_text())
    if not isinstance(intake, dict) or intake.get("format") != tb.INTAKE_FORMAT:
        raise lib.OpsError(f"{path} is not a {tb.INTAKE_FORMAT} intake file")
    if intake.get("kind") != tb.KIND_PREPARATION:
        raise lib.OpsError(f"{path} is the intake of {intake.get('kind')} bundles")
    accepted = intake.get("accepted") or []
    standby = sum(1 for entry in accepted if entry.get("kind") == "standby")
    intake.setdefault("standby_validators", 0)
    if intake.get("standby_validators") != standby:
        raise lib.OpsError(f"{path}: standby_validators is not the accepted standby count")
    if intake.get("external_validators") != len(accepted) - standby:
        raise lib.OpsError(f"{path}: external_validators is not the accepted seat count")
    return intake


def intake_records(path: Path, kind: str | None = None) -> list[Path]:
    """The accepted records' paths; `kind` "seat" or "standby" selects one kind."""
    intake = read_intake(path)
    return [
        Path(path).resolve().parent / entry["record"]
        for entry in intake["accepted"]
        if kind is None or entry.get("kind", "seat") == kind
    ]


def save_roster(path: Path, nodes: dict) -> None:
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    if tmp.exists() or tmp.is_symlink():
        tmp.unlink()
    lib.write_new_json(tmp, {"format": tb.ROSTER_FORMAT, "nodes": nodes}, 0o600)
    os.replace(tmp, path)


def seat_names(path: Path, applicants: list[str], prefix: str) -> dict[str, str]:
    """The node name chosen for every seated applicant (roster --names).

    A round may keep the node names of an earlier round for returning operators
    and number newcomers after them, so the names are not always consecutive.
    Every seated applicant must be named, no other applicant may be, and each
    name is PREFIX-NN, given once."""
    names = json.loads(path.read_text())
    if not isinstance(names, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in names.items()
    ):
        raise lib.OpsError(f"{path}: --names is a JSON object, applicant name -> node name")
    missing = sorted(set(applicants) - set(names))
    extra = sorted(set(names) - set(applicants))
    if missing:
        raise lib.OpsError(f"{path}: no node name for {', '.join(missing)}")
    if extra:
        raise lib.OpsError(f"{path}: {', '.join(extra)} is not a seated applicant")
    pattern = re.compile(rf"{re.escape(prefix)}-[0-9]{{2}}")
    bad = sorted(v for v in names.values() if not pattern.fullmatch(v))
    if bad:
        raise lib.OpsError(f"{path}: {', '.join(bad)} is not a {prefix}-NN node name")
    repeated = sorted({v for v in names.values() if list(names.values()).count(v) > 1})
    if repeated:
        raise lib.OpsError(f"{path}: node name {', '.join(repeated)} is given twice")
    return names


SEAT_LIST_FORMAT = "tos-testnet.seat-list.v1"


def cmd_seat_list(args: argparse.Namespace) -> None:
    """The public seat list of a round, from the roster: node names, operator labels
    and pool owner addresses. Applicant names and every other roster field stay out."""
    profile = lib.load_profile(args.profile)
    nodes = tb.load_roster(args.roster)
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", args.selected_utc):
        raise lib.OpsError("--selected-utc is a date, YYYY-MM-DD")

    def public(node: str, entry: dict) -> dict:
        if not entry.get("pool_owner"):
            raise lib.OpsError(f"{node} has no pool owner in {args.roster}")
        return {
            "node": node,
            "operator_label": entry["operator_label"],
            "pool_owner": entry["pool_owner"],
        }

    seated = sorted(n for n, e in nodes.items() if e["status"] == "seated")
    standby = sorted(
        (n for n, e in nodes.items() if e["status"] == "standby"),
        key=lambda n: (int(nodes[n].get("standby") or 0), n),
    )
    if not seated:
        raise lib.OpsError(f"{args.roster} has no seated node")
    lib.write_new_json(
        args.out,
        {
            "format": SEAT_LIST_FORMAT,
            "network": profile["network"],
            "note": args.note,
            "selected_utc": args.selected_utc,
            "external_validators": len(seated),
            "standby": [dict(standby=i + 1, **public(n, nodes[n])) for i, n in enumerate(standby)],
            "seats": [dict(seat=i + 1, **public(n, nodes[n])) for i, n in enumerate(seated)],
        },
    )
    print(f"wrote {args.out}: {len(seated)} seats, {len(standby)} standby (public values only)")


def offline_pool_owners(path: Path, nodes: dict, ceremony: Path, previous=()) -> dict[str, str]:
    """roster --pool-owners: node name -> the workchain-0 address of the offline owner
    wallet made for that node. Each node has a wallet of its own, and an owner that
    the roster names already never changes: the operator derives its pool from it.

    Only for seats that join a running network: before genesis only the genesis
    validator's pool may have an offline owner (manifest), and a standby's never."""
    if not (Path(ceremony) / lib.GENESIS_FILE).is_file():
        raise lib.OpsError(
            f"{Path(ceremony) / lib.GENESIS_FILE} is missing: --pool-owners is for seats that "
            "join after genesis"
        )
    given = json.loads(Path(path).read_text())
    if not isinstance(given, dict):
        raise lib.OpsError(f"{path}: --pool-owners is a JSON object, node name -> 0:<64 hex>")
    unknown = sorted(set(given) - set(nodes))
    if unknown:
        raise lib.OpsError(f"{path}: {', '.join(unknown)} is no node of the roster")
    standby = sorted(n for n in given if nodes[n].get("status") == "standby")
    if standby:
        raise lib.OpsError(
            f"{path}: {', '.join(standby)} is a standby: only a seat may have an offline owner"
        )
    owners = {}
    for node, address in sorted(given.items()):
        owner = lib.check_raw_address(address) if isinstance(address, str) else ""
        if not owner.startswith("0:"):
            raise lib.OpsError(f"{path}: {node}'s owner {address!r} is not in workchain 0")
        recorded = nodes[node].get("pool_owner")
        if recorded not in (None, owner):
            raise lib.OpsError(f"{node}'s pool owner is {recorded} in the roster; it never changes")
        owners[node] = owner
    everyone = [owners.get(n, e.get("pool_owner")) for n, e in nodes.items()]
    repeated = sorted({o for o in owners.values() if everyone.count(o) > 1})
    if repeated:
        raise lib.OpsError(f"{path}: {', '.join(repeated)} owns more than one node's pool")
    # What registration asks again later, before the operator builds on the address:
    # other rosters of this ceremony may have given out the owner or the name.
    elections = elections_module()
    pools = elections.read_pools(ceremony)
    epochs = [*previous, *(elections.recorded_history(ceremony) or [])]
    for node, owner in owners.items():
        if node in pools and pools[node].get("owner") != owner:
            raise lib.OpsError(
                f"{path}: the ceremony records {pools[node].get('owner')} as the owner of "
                f"{node}'s pool; it never changes"
            )
        elections.one_owner_wallet_per_seat(pools, node, owner, node)
        paths = elections.pool_owner_paths(ceremony, node)
        if paths["key"].exists() or paths["addr"].exists():
            raise lib.OpsError(
                f"{path}: {node} has an owner key held on this machine; who signs for a seat's "
                "owner never changes"
            )
        elections.owner_is_reserved_for_no_other(Path(ceremony), node, owner)
        elections.wallets_recordable(Path(ceremony), {f"pool-owner-{node}": owner}, epochs)
    return owners


def cmd_roster(args: argparse.Namespace) -> None:
    """Node names, labels and pool owners for the seats; the owners exist before any bundle."""
    profile = lib.load_profile(args.profile)
    global_id = lib.confirmed_global_id(profile)
    seats = json.loads(Path(args.seats).read_text())
    labels = json.loads(Path(args.labels).read_text()) if getattr(args, "labels", None) else {}
    nodes = tb.load_roster(args.out) if Path(args.out).is_file() else {}
    names = None
    if getattr(args, "names", None):
        if nodes:
            raise lib.OpsError("--names applies only when the roster is created")
        names = seat_names(Path(args.names), [s["name"] for s in seats["seats"]], args.prefix)

    def label_for(applicant: str, node: str) -> str:
        """The applicant's own label, else the node name, else the node name with a
        suffix: the first one no node carries yet, so every record's operator is unique
        (manifest's check_operator_set refuses a repeated one)."""
        used = {e["operator_label"] for e in nodes.values()}
        candidates = [labels.get(applicant, node), node]
        candidates += [f"{node}-{n}" for n in range(2, len(nodes) + 3)]
        return next(c for c in candidates if c not in used)

    standby_prefix = getattr(args, "standby_prefix", None) or "sb"
    if not nodes:
        for seat in seats["seats"]:
            node = names[seat["name"]] if names else f"{args.prefix}-{int(seat['seat']):02d}"
            nodes[node] = {
                "seat": seat["seat"],
                "applicant": seat["name"],
                "operator_label": label_for(seat["name"], node),
                "status": "seated",
            }
        # Standby seats (owner ruling 2026-12-01): a node, a label and a pool owner
        # like a seat; their pools stake the standby amount.
        for entry in seats.get("standby", []):
            node = f"{standby_prefix}-{int(entry['standby']):02d}"
            nodes[node] = {
                "seat": None,
                "standby": entry["standby"],
                "applicant": entry["name"],
                "operator_label": label_for(entry["name"], node),
                "status": "standby",
            }
    for node in args.vacate:
        if node not in nodes or nodes[node]["status"] not in ("seated", "standby"):
            raise lib.OpsError(f"{node} is not a seated or standby node of the roster")
        nodes[node]["status"] = "vacated"

    def next_node(prefix: str) -> str:
        numbers = [int(n.rsplit("-", 1)[1]) for n in nodes if n.startswith(f"{prefix}-")]
        return f"{prefix}-{(max(numbers) + 1 if numbers else 1):02d}"

    def standing_standby() -> list[str]:
        """Standby nodes in their standby order (standby #1 first)."""
        return sorted(
            (n for n, e in nodes.items() if e["status"] == "standby"),
            key=lambda n: (int(nodes[n].get("standby") or 0), n),
        )

    overflow = seats.get("waiting_list", [])
    for applicant in args.promote:
        if sum(s["status"] == "seated" for s in nodes.values()) >= len(seats["seats"]):
            raise lib.OpsError("every seat is filled; vacate one first")
        queue = standing_standby()
        promoted = next((n for n in queue if nodes[n]["applicant"] == applicant), None)
        if promoted is not None:
            # A vacated seat goes to standby #1: the standby keeps its node, its
            # label and its pool owner, and now stakes a seat's unit.
            if promoted != queue[0]:
                raise lib.OpsError(
                    f"{applicant} is not standby #1: a vacated seat goes to "
                    f"{nodes[queue[0]]['applicant']} ({queue[0]}) first"
                )
            nodes[promoted]["status"] = "seated"
            nodes[promoted]["promoted_from_standby"] = nodes[promoted].pop("standby", None)
            continue
        if applicant not in {a["name"] for a in overflow}:
            raise lib.OpsError(
                f"{applicant} is neither a standby nor on the overflow list of {args.seats}"
            )
        if queue:
            raise lib.OpsError(
                f"a vacated seat goes to standby #1, {nodes[queue[0]]['applicant']} "
                f"({queue[0]}), before any overflow applicant"
            )
        if any(s["applicant"] == applicant for s in nodes.values()):
            raise lib.OpsError(f"{applicant} already has a node in the roster")
        node = next_node(args.prefix)
        nodes[node] = {
            "seat": None,
            "applicant": applicant,
            "operator_label": label_for(applicant, node),
            "status": "seated",
        }
    # Refill every standby slot a vacancy or a promotion freed, from the overflow
    # list in order, with applicants who stated the standby (archive) disk floor.
    slots = len(seats.get("standby", []))
    numbers = [int(e.get("standby") or 0) for e in nodes.values()]
    for candidate in overflow:
        if len(standing_standby()) >= slots:
            break
        if not candidate.get("standby_eligible"):
            continue
        if any(s["applicant"] == candidate["name"] for s in nodes.values()):
            continue
        node = next_node(standby_prefix)
        number = max(numbers + [0]) + 1
        numbers.append(number)
        nodes[node] = {
            "seat": None,
            "standby": number,
            "applicant": candidate["name"],
            "operator_label": label_for(candidate["name"], node),
            "status": "standby",
        }
    elections = elections_module()
    lib.private_dir(Path(args.ceremony))
    previous = elections.previous_wallets(args)
    applications = {
        applicant["name"]: applicant
        for group in ("seats", "standby", "waiting_list")
        for applicant in seats.get(group, [])
    }
    pool_owners = getattr(args, "pool_owners", None)
    if pool_owners:
        # Reserved as they are given out, so no other roster or key takes them.
        with lib.wallet_records_lock(Path(args.ceremony)):
            if (Path(args.ceremony) / lib.GENESIS_FILE).is_file():
                elections.ceremony_is_of_network(
                    Path(args.ceremony), global_id, "no pool owner is recorded"
                )
            given = offline_pool_owners(pool_owners, nodes, args.ceremony, previous)
            # A node left out would stop this command after the others were recorded.
            for node in sorted(n for n, e in nodes.items() if "pool_owner" not in e):
                if node not in given and elections.owner_key_would_be_new(
                    Path(args.ceremony), node
                ):
                    elections.refuse_new_main_network_owner_key(
                        Path(args.ceremony), node, global_id
                    )
            elections.record_fresh_wallets(
                Path(args.ceremony), {f"pool-owner-{n}": o for n, o in given.items()}, previous
            )
        for node, owner in given.items():
            nodes[node]["pool_owner"] = owner
    for node, entry in sorted(nodes.items()):
        application = applications.get(entry["applicant"], {})
        if "public_ipv4" in application:
            entry["public_ipv4"] = application["public_ipv4"]
        if "pool_owner" not in entry:
            entry["pool_owner"] = elections.ensure_pool_owner(args, node, global_id, previous)
    save_roster(args.out, nodes)
    for node, entry in sorted(nodes.items()):
        print(
            f"{entry['status']:8} {node}  label {entry['operator_label']}  "
            f"pool owner {entry['pool_owner']}  ({entry['applicant']})"
        )
    print(f"wrote {args.out} (personal data: keep it outside the repository)")
    return nodes


def seat_selection_module():
    spec = importlib.util.spec_from_file_location(
        "seat_selection", Path(__file__).resolve().with_name("seat-selection.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def cmd_apply_file(args: argparse.Namespace) -> None:
    """File one received application with the coordinator's own receipt time."""
    data = read_received(Path(args.package))
    profile = lib.load_profile(args.profile)
    parsed = ta.unpack(data, profile["network"])
    selection = seat_selection_module()
    received = selection.parse_time(args.received or utc_now(), "--received")
    stamp = selection.utc_text(received)
    digest = hashlib.sha256(data).hexdigest()
    into = lib.private_dir(Path(args.into))
    for sidecar in into.glob("*.json"):
        if json.loads(sidecar.read_text()).get("sha256") == digest:
            # The same bytes again: its first receipt time stands.
            print(f"already filed as {sidecar.stem}.tar; nothing changed")
            return
    label = parsed[ta.ANSWERS]["operator_label"]
    base = f"{received.strftime('%Y%m%dT%H%M%SZ')}-{label}-{digest[:12]}"
    lib.write_new(into / f"{base}.tar", data, 0o600)
    lib.write_new_json(
        into / f"{base}.json",
        {"received_at": stamp, "sha256": digest, "file": f"{base}.tar"},
        0o600,
    )
    print(
        f"filed {base}.tar: {parsed[ta.ANSWERS]['discord_handle']} ({label}), received {stamp}, "
        f"sha256 {digest}"
    )


MAX_RECEIVED_BYTES = tb.MAX_BUNDLE_BYTES
# seat-selection.py's provisioned-RAM floor (MIN_RAM_GB), which detected memory meets by
# definition: an application is judged by its OS-visible memory (MIN_RAM_VISIBLE_GIB).
PROVISIONED_RAM_GB = 12


# Everything intake-apply and intake write holds applicants' or operators' data
# (handles, answers, hardware, replies, records): owner-only, whatever the umask.
PRIVATE_FILE_MODE = 0o600


def private_out(path: Path) -> Path:
    """A new, empty output directory only its owner can enter (0700)."""
    return lib.empty_dir(Path(path))


def private_subdir(parent: Path, name: str) -> Path:
    return lib.private_dir(Path(parent) / name)


def write_private(path: Path, data: bytes) -> None:
    lib.write_new(path, data, PRIVATE_FILE_MODE)


def write_private_json(path: Path, value) -> None:
    lib.write_new_json(path, value, PRIVATE_FILE_MODE)


def read_received(path: Path) -> bytes:
    """A received file, refused by size before it is read."""
    if path.stat().st_size > MAX_RECEIVED_BYTES:
        raise lib.OpsError(f"{path} is above {MAX_RECEIVED_BYTES} bytes; not a package")
    return path.read_bytes()


def application_rows(
    entries: list[dict], deadline: datetime.datetime, parse_time
) -> tuple[list[dict], list[dict], dict, list[list[str]]]:
    """seat-selection.py rows from filed applications, and the applicants not judged there.

    Applications are grouped automatically by Discord handle only: within a handle
    every row but one names that one in duplicate_of, so seat-selection.py judges
    the handle's latest complete application before the deadline. Availability is
    read from that same judged package; when it says the applicant is not
    available, the handle is listed as not eligible here instead. Identical host
    fingerprints under different handles are only listed for the coordinator to
    decide (strangers on one cloned image share a machine id); they are never
    merged and never named to anyone.
    """
    entries = sorted(entries, key=lambda e: (e["received_at"], e["sha256"]))
    groups: dict[str, list[dict]] = {}
    for e in entries:
        groups.setdefault(e["handle"], []).append(e)
    # Handles compare lower-cased, as the grouping does: `Alice` and `alice` are one.
    hosts: dict[str, dict[str, str]] = {}
    for e in entries:
        hosts.setdefault(e["fingerprint"], {}).setdefault(
            e["handle"], e["answers"]["discord_handle"]
        )
    matches = sorted(sorted(h.values()) for h in hosts.values() if len(h) > 1)
    rows, unavailable, info = [], [], {}
    used: set[str] = set()
    for _handle, members in sorted(groups.items(), key=lambda g: g[1][0]["received_at"]):
        before = [e for e in members if parse_time(e["received_at"], "received_at") < deadline]
        judged = (before or members)[-1]
        if not (judged["answers"]["available_dec1_4"] and judged["answers"]["available_launch"]):
            name = judged["answers"]["discord_handle"]
            unavailable.append(
                {
                    "name": name,
                    "registered_at": judged["received_at"],
                    "failed": [
                        "not available during December 1-4 or at genesis and the first "
                        "election window (as answered)"
                    ],
                }
            )
            info[name] = judged
            continue
        base = None
        for e in members:
            written = e["answers"]["discord_handle"]
            name, n = written, 2
            while name.lower() in used:
                name, n = f"{written} ({n})", n + 1
            used.add(name.lower())
            info[name] = e
            host = e["host"]
            rows.append(
                {
                    "name": name,
                    "registered_at": e["received_at"],
                    "os": host["os"],
                    "arch": host["arch"],
                    "vcpu": str(host["vcpus"]),
                    # A package detects usable memory (/proc/meminfo), never the
                    # provisioned amount: a 12 GB host shows about 11.1 GiB. So detected
                    # memory is judged only by the OS-visible requirement (the next
                    # column); the provisioned-RAM column is set to satisfy its check.
                    "ram_gb": str(max(host["ram_gb"], PROVISIONED_RAM_GB)),
                    "ram_visible_gib": str(host["ram_visible_gib"]),
                    "disk_type": host["disk_type"],
                    "disk_free_gib": str(host["disk_free_gib"]),
                    "public_ipv4": host["public_ipv4"],
                    "sha256_accel": "yes" if host["sha256_accel"] else "no",
                    "independent": "yes" if e["answers"]["independent"] else "no",
                    "duplicate_of": "" if base is None else base,
                }
            )
            base = base or name
    return rows, unavailable, info, matches


def read_filed(sidecar: Path, network: str) -> dict:
    """One filed application, checked; any problem is a refusal naming the file."""
    meta = json.loads(sidecar.read_text())
    data = read_received(sidecar.parent / meta["file"])
    if hashlib.sha256(data).hexdigest() != meta["sha256"]:
        raise lib.OpsError("it changed after it was filed")
    parsed = ta.unpack(data, network)
    return {
        "received_at": meta["received_at"],
        "sha256": meta["sha256"],
        "handle": parsed[ta.ANSWERS]["discord_handle"].lower(),
        "label": parsed[ta.ANSWERS]["operator_label"],
        "fingerprint": parsed[ta.HOST]["host_fingerprint"],
        "answers": parsed[ta.ANSWERS],
        "host": parsed[ta.HOST],
    }


def cmd_intake_apply(args: argparse.Namespace) -> int:
    # Before anything is written: the seat and standby notices name the exact
    # revisions to build, as APPLY.md promises.
    revisions = ta.build_revisions(args.tos_commit, args.ops_commit)
    selection = seat_selection_module()
    network = lib.load_profile(args.profile)["network"]
    entries, refused = [], []
    if not Path(args.applications).is_dir():
        # A mistyped path must not pass for "nobody applied".
        raise lib.OpsError(f"{args.applications} is not a directory of filed applications")
    for sidecar in sorted(Path(args.applications).glob("*.json")):
        try:
            entries.append(read_filed(sidecar, network))
        except (
            lib.OpsError,
            OSError,
            ValueError,
            TypeError,
            AttributeError,
            KeyError,
            RecursionError,
        ) as exc:
            # One malformed package is refused by name; the others are still judged.
            refused.append(f"{sidecar.stem}.tar: refused ({type(exc).__name__}: {str(exc)[:200]})")
    for line in refused:
        print(line)
    if not entries:
        # Zero packages filed, or every one refused: still a complete, empty result
        # (no seats, the gate failed), never a traceback.
        print(f"no readable filed applications in {args.applications}")
    # One deadline for both paths: seat-selection.py's own default, passed explicitly.
    deadline = selection.parse_time(args.deadline or selection.DEFAULT_DEADLINE, "--deadline")
    rows, unavailable, info, matches = application_rows(entries, deadline, selection.parse_time)
    out = private_out(args.out)
    write_private(out / "refused.txt", "".join(f"{r}\n" for r in refused).encode())
    lines = [f"same host fingerprint: {', '.join(m)}" for m in matches]
    write_private(out / "host-matches.txt", "".join(f"{x}\n" for x in lines).encode())
    for line in lines:
        print(f"{line} (decide yourself whether they are one operator; never tell them)")
    table_text = io.StringIO(newline="")
    writer = csv.DictWriter(table_text, fieldnames=selection.COLUMNS)
    writer.writeheader()
    writer.writerows(rows)
    write_private(out / "applicants.csv", table_text.getvalue().encode())
    try:
        # read_applicants refuses an empty table; with no row left to judge (every
        # applicant unavailable, every package refused, or none filed) the selection
        # is the empty one: no seats, and the recruitment gate fails.
        table = selection.read_applicants(out / "applicants.csv") if rows else []
        result = selection.select(table, args.seats, deadline, args.min_disk_free_gib)
    except selection.SelectionError as exc:
        raise lib.OpsError(str(exc)) from exc
    result["ineligible"] += unavailable
    result["applicants"] += len(unavailable)
    result["host_fingerprint_matches"] = matches
    result["refused_packages"] = refused
    # Owner ruling 2026-12-01: the qualified applicants after the seats take standby
    # seats, in the same order, up to elections.max_standby, if their application
    # states the archive floor free; the rest form the overflow list, in order.
    profile = lib.load_profile(args.profile)
    disks = {row["name"]: row["disk_free_gib"] for row in rows}
    result.update(split_standby(result["waiting_list"], disks, profile))
    write_private_json(out / "seats.json", result)
    rendered = selection.render(result) + "\n" + standby_text(result)
    write_private(out / "selection.txt", (rendered + "\n").encode())
    print(rendered)
    labels = {name: e["label"] for name, e in info.items()}
    write_private_json(out / "labels.json", labels)
    nodes = {}
    if args.ceremony:
        nodes = cmd_roster(
            argparse.Namespace(
                profile=args.profile,
                seats=out / "seats.json",
                labels=out / "labels.json",
                out=out / "roster.json",
                ceremony=str(args.ceremony),
                tos_root=str(args.tos_root),
                fift=str(args.fift),
                prefix=args.prefix,
                vacate=[],
                promote=[],
                previous_ceremony=args.previous_ceremony,
            )
        )
    notices = private_subdir(out, "notifications")
    by_applicant = {e["applicant"]: (n, e) for n, e in nodes.items()}

    def handle(name: str) -> str:
        """The Discord handle as the applicant wrote it (a row name may carry a suffix)."""
        return info[name]["answers"]["discord_handle"] if name in info else name

    # One notification per Discord handle: a handle's superseded applications get none.
    notified = {
        handle(a["name"]).lower()
        for a in result["seats"] + result["standby"] + result["waiting_list"]
    }
    for entry in result["standby"]:
        node, roster_entry = by_applicant.get(entry["name"], ("<node name>", {}))
        text = ta.standby_notice(
            dict(entry, name=handle(entry["name"])),
            node,
            roster_entry.get("operator_label", "<operator label>"),
            roster_entry.get("pool_owner", "<pool owner address>"),
            args.coordinator,
            lib.load_profile(args.profile),
            revisions,
        )
        name = f"standby-{ta.file_name(handle(entry['name']))}.txt"
        write_private(notices / name, text.encode())
    for seat in result["seats"]:
        node, entry = by_applicant.get(seat["name"], ("<node name>", {}))
        text = ta.seat_notice(
            dict(seat, name=handle(seat["name"])),
            node,
            entry.get("operator_label", "<operator label>"),
            entry.get("pool_owner", "<pool owner address>"),
            args.coordinator,
            revisions,
        )
        write_private(notices / f"seat-{ta.file_name(handle(seat['name']))}.txt", text.encode())
    for waiting in result["waiting_list"]:
        text = ta.waiting_notice(dict(waiting, name=handle(waiting["name"])), args.coordinator)
        name = f"waiting-{ta.file_name(handle(waiting['name']))}.txt"
        write_private(notices / name, text.encode())
    # The judged application first, so a handle is told its own reasons, not "same operator".
    for applicant in sorted(result["ineligible"], key=lambda a: bool(a.get("duplicate"))):
        who = handle(applicant["name"])
        if who.lower() in notified:
            continue
        notified.add(who.lower())
        text = ta.ineligible_notice(dict(applicant, name=who), args.coordinator)
        write_private(notices / f"not-eligible-{ta.file_name(who)}.txt", text.encode())
    print(
        f"wrote {out}: applicants.csv, seats.json, selection.txt, labels.json, refused.txt, "
        f"host-matches.txt{', roster.json' if nodes else ''} and notifications/ (personal data: "
        "keep it outside the repository)"
    )
    return 0 if result["recruitment_gate"]["passes"] else 1


# What `lite-client -c last` prints about the server's newest masterchain block.
LITE_LAST = re.compile(
    r"latest masterchain block known to server is \(-1,[0-9A-Fa-f]+,(\d+)\)\S*"
    r"(?: created at (\d+))?"
)
# The signer-tally sample times (UTC hours); standby-probe records which it is.
SAMPLE_HOURS = (0, 4, 8, 12, 16, 20)
STANDBY_MAX_AGE_SECONDS = 60


def standby_probe_config(global_config: dict, address: str, key_b64: str) -> dict:
    """The published global config with one lite server: the standby host's own."""
    ip, _, port = address.rpartition(":")
    if not port.isdigit() or not 0 < int(port) < 65536:
        raise lib.OpsError(f"not an IPv4:port lite server address: {address!r}")
    if len(base64.b64decode(key_b64, validate=True)) != 32:
        raise lib.OpsError("a lite server key is 32 bytes of base64")
    config = {k: v for k, v in global_config.items() if k not in ("liteservers", "liteservers_v2")}
    config["liteservers"] = [
        {
            "ip": lib.ip_to_tl(ip),
            "port": int(port),
            "id": {"@type": "pub.ed25519", "key": key_b64},
        }
    ]
    return config


def probe_one(target: dict, global_config: dict, lite_client: str, clock, run) -> dict:
    """One standby host, read-only: its lite server's newest masterchain block and age.
    The age is measured against the clock read when this probe returns, so slow probes
    before it never make a lagging server look synced."""
    row = {"node": target.get("node"), "address": target.get("address")}
    try:
        config = standby_probe_config(
            global_config, str(target["address"]), str(target["liteserver_public_key"])
        )
    except (lib.OpsError, KeyError, ValueError) as exc:
        return dict(row, status="error", why=str(exc))
    with tempfile.TemporaryDirectory(prefix="standby-probe-") as work:
        path = Path(work) / "global-config.json"
        path.write_text(json.dumps(config))
        try:
            out = run(
                [lite_client, "-C", str(path), "-c", "last", "-t", "15", "-r"],
                capture_output=True,
                text=True,
                timeout=40,
            )
        except subprocess.TimeoutExpired:
            return dict(row, status="unreachable", why="lite-client timed out")
    now = int(clock())
    row["probed_utc"] = datetime.datetime.fromtimestamp(now, datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    found = LITE_LAST.search((out.stdout or "") + (out.stderr or ""))
    if not found:
        return dict(row, status="unreachable", why=(out.stderr or out.stdout or "")[-200:])
    seqno = int(found.group(1))
    created = int(found.group(2)) if found.group(2) else None
    age = None if created is None else now - created
    synced = age is not None and age <= STANDBY_MAX_AGE_SECONDS
    return dict(row, status="synced" if synced else "behind", seqno=seqno, created=created, age=age)


def cmd_standby_probe(args: argparse.Namespace, run=subprocess.run, clock=time.time) -> int:
    """Sample every standby host's lite server once (read-only) and record the result."""
    targets = json.loads(Path(args.targets).read_text())
    if not isinstance(targets, list) or not targets:
        raise lib.OpsError(f"{args.targets} is not a nonempty list of standby targets")
    global_config = json.loads(Path(args.global_config).read_text())
    now = int(clock())
    moment = datetime.datetime.fromtimestamp(now, datetime.timezone.utc)
    rows = [probe_one(t, global_config, args.lite_client, clock, run) for t in targets]
    sample = {
        "sample_utc": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "scheduled_sample": moment.hour in SAMPLE_HOURS and moment.minute < 30,
        "max_age_seconds": STANDBY_MAX_AGE_SECONDS,
        "rows": rows,
    }
    with open(args.out, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(sample, sort_keys=True) + "\n")
    os.chmod(args.out, PRIVATE_FILE_MODE)
    for row in rows:
        print(f"{row['node']}: {row['status']} {row.get('age', '')} {row.get('why', '')}".rstrip())
    return 0 if all(r["status"] == "synced" for r in rows) else 1


def archive_floor_gib(profile: dict) -> float:
    """The standby (archive) disk floor, host_requirements.roles.archive."""
    return float(profile["host_requirements"]["roles"]["archive"]["min_disk_free_gib"])


def disk_number(text) -> float | None:
    try:
        value = float(str(text).strip())
    except ValueError:
        return None
    return value if value == value and value >= 0 else None


def split_standby(qualified: list[dict], disks: dict[str, str], profile: dict) -> dict:
    """Standby seats and the overflow list from the qualified applicants after the
    seats, in their order. A standby seat keeps the archive, so it takes only an
    applicant whose application states at least the archive floor free, up to
    elections.max_standby. Everyone else stays on the overflow list, in order, each
    marked whether it could take a standby slot later (standby_eligible); every one
    of them may be promoted into a validator seat."""
    cap = int(profile["elections"]["max_standby"])
    floor = archive_floor_gib(profile)
    standby, overflow = [], []
    for applicant in qualified:
        entry = {k: v for k, v in applicant.items() if k != "position"}
        disk = disk_number(disks.get(applicant["name"], ""))
        entry["disk_free_gib"] = disk
        entry["standby_eligible"] = disk is not None and disk >= floor
        if entry["standby_eligible"] and len(standby) < cap:
            standby.append(dict(entry, standby=len(standby) + 1))
        else:
            overflow.append(dict(entry, position=len(overflow) + 1))
    return {
        "standby": standby,
        "waiting_list": overflow,
        "max_standby": cap,
        "standby_disk_floor_gib": floor,
    }


def standby_text(result: dict) -> str:
    """The standby part of the selection, after seat-selection.py's own text."""
    lines = [
        f"STANDBY ({len(result['standby'])} of at most {result['max_standby']}; "
        f"at least {result['standby_disk_floor_gib']:g} GiB free disk):"
    ]
    for entry in result["standby"]:
        lines.append(f"  {entry['standby']:2d}. {entry['name']}  {entry['registered_at']}")
    lines.append(
        f"OVERFLOW ({len(result['waiting_list'])}; the waiting list above, renumbered): "
        "qualified applicants beyond the standby seats, or below the standby disk floor"
    )
    for entry in result["waiting_list"]:
        mark = "standby-eligible" if entry["standby_eligible"] else "seat only"
        lines.append(f"  {entry['position']:2d}. {entry['name']}  {mark}")
    lines.append(
        "A vacated seat goes to standby #1 (roster --promote); a freed standby slot goes to "
        "the next standby-eligible overflow applicant (roster refills it)."
    )
    return "\n".join(lines)


def cmd_reference(args: argparse.Namespace) -> None:
    release = Path(args.release)
    sums = (release / tb.SUMS).read_bytes()
    for name, digest in tb.parse_sums(sums.decode()).items():
        if lib.sha256_file(release / name) != digest:
            raise lib.OpsError(f"{release / name} does not match its SHA256SUMS line")
    reference = tb.reference_from_build(
        sums, (release / tb.BUILD_INFO).read_bytes(), Path(args.tosctl_build_info).read_bytes()
    )
    lib.write_new_json(args.out, reference)
    print(
        f"wrote {args.out}: Ubuntu {reference['ubuntu']} reference of {reference['tos_revision']}"
    )


def cmd_intake(args: argparse.Namespace) -> int:
    profile = lib.load_profile(args.profile)
    code = tb.pinned_pool_code(args.tos_root, profile)
    roster = tb.load_roster(args.roster)
    waivers = json.loads(Path(args.waivers).read_text()) if args.waivers else {}
    final_expect = accepted_before = None
    if args.final:
        for flag in ("accepted", "prep_revision", "final_revision", "profile_sha256"):
            if not getattr(args, flag):
                raise lib.OpsError(f"intake --final needs --{flag.replace('_', '-')}")
        if not args.global_config_sha256:
            raise lib.OpsError("intake --final needs --global-config-sha256")
        final_expect = {
            "preparation": args.prep_revision,
            "final": args.final_revision,
            "profile_sha256": args.profile_sha256.lower(),
            "global_config_sha256": args.global_config_sha256.lower(),
        }
        accepted_before = {e["node"]: e for e in read_intake(args.accepted)["accepted"]}
    elif args.register and not args.reference:
        raise lib.OpsError("--register needs the --reference builds")
    references = [tb.load_reference(p) for p in args.reference]
    reply_by = args.reply_by or (
        "your activation (T + 6 h at the latest)"
        if args.final
        else "the bundle deadline in your setup instructions"
    )
    result = tb.run_intake(
        args.bundles,
        roster,
        profile,
        code,
        args.tos_commit,
        references,
        waivers,
        reply_by,
        final_expect,
        accepted_before,
    )
    out = private_out(args.out)
    replies = private_subdir(out, "replies")
    accepted = []
    if not args.final:
        private_subdir(out, "accepted")
    for row in result["rows"]:
        if row["reply"]:
            write_private(replies / f"{row['node']}.txt", row["reply"].encode())
        if row["status"] == "accepted" and not args.final:
            facts = row["facts"]
            write_private_json(out / "accepted" / f"{row['node']}.json", facts["record"])
            accepted.append(
                {
                    "node": row["node"],
                    "kind": facts.get("kind", "seat"),
                    "operator_label": facts["label"],
                    "record": f"accepted/{row['node']}.json",
                    "wallet": facts["wallet"],
                    "pool": facts["pool"],
                    "owner": facts["owner"],
                    "bundle_sha256": row["sha256"],
                }
            )
    standby_count = sum(1 for entry in accepted if entry["kind"] == "standby")
    status = {
        "kind": result["kind"],
        "rows": [{k: v for k, v in r.items() if k != "facts"} for r in result["rows"]],
    }
    write_private_json(out / "status.json", status)
    write_private(out / "status.md", tb.status_markdown(result).encode())
    if not args.final:
        intake = {
            "format": tb.INTAKE_FORMAT,
            "kind": tb.KIND_PREPARATION,
            "tos_revision": args.tos_commit,
            "pool_code_hash": code.hash().hex(),
            "external_validators": len(accepted) - standby_count,
            "standby_validators": standby_count,
            "accepted": accepted,
        }
        write_private_json(out / "intake.json", intake)
        if args.register:
            register_pools(args, profile, accepted)
    print(tb.status_markdown(result), end="")
    print(f"wrote {out}: status.md, status.json and replies/ (a ready-to-send reply per node)")
    if not args.final:
        print(
            f"E = {len(accepted) - standby_count} seats and S = {standby_count} standby "
            f"accepted. Next: `plan --intake {out / 'intake.json'}`, then "
            f"`manifest --intake {out / 'intake.json'}` once the pools are registered"
        )
    return 0 if all(r["status"] == "accepted" for r in result["rows"]) else 1


def register_pools(args: argparse.Namespace, profile: dict, accepted: list[dict]) -> None:
    """Record every accepted pool in the ceremony through `tos-elections.py pool`."""
    for flag in ("ceremony", "fift"):
        if not getattr(args, flag):
            raise lib.OpsError(f"--register needs --{flag}")
    elections = elections_module()
    global_id = lib.confirmed_global_id(profile)
    offline = [entry["node"] for entry in accepted if entry["owner"].startswith("0:")]
    if offline and not getattr(args, "owner_tosctl", None):
        raise lib.OpsError(
            f"--register needs --owner-tosctl for the offline owner of {', '.join(offline)}"
        )
    if offline and not (Path(args.ceremony) / lib.GENESIS_FILE).is_file():
        raise lib.OpsError(
            f"{Path(args.ceremony) / lib.GENESIS_FILE} is missing: a seat with an offline owner "
            f"({', '.join(offline)}) joins after genesis. Nothing was registered"
        )
    standby = [e["node"] for e in accepted if e["node"] in offline and e.get("kind") == "standby"]
    if standby:
        raise lib.OpsError(
            f"{', '.join(standby)} is a standby: only a seat may have an offline owner. Nothing "
            "was registered"
        )
    for entry in accepted:
        # An offline owner's public files are in owner-wallets/NODE/, placed by a person
        # after the bundle named the operator wallet that the identity file must name.
        owner = entry["owner"] if entry["node"] in offline else None
        result = elections.stake_pool(
            argparse.Namespace(
                name=entry["node"],
                operator=entry["wallet"],
                ceremony=str(args.ceremony),
                tos_root=str(args.tos_root),
                fift=str(args.fift),
                previous_ceremony=args.previous_ceremony,
                profile=args.profile,
                quantum_owner=owner,
                owner_wallet=entry["node"] if owner else None,
                owner_tosctl=args.owner_tosctl if owner else None,
            ),
            global_id,
        )
        if result["pool"] != entry["pool"] or result["owner"] != entry["owner"]:
            raise lib.OpsError(
                f"{entry['node']}: the ceremony derives pool {result['pool']} (owner "
                f"{result['owner']}), not the bundle's {entry['pool']} (owner {entry['owner']})"
            )


def cmd_plan(args: argparse.Namespace) -> None:
    profile = lib.load_profile(args.profile)
    # The tag every owner wallet of this network is made for: refused here as the
    # registration of a pool would refuse it, before wallets are made for it.
    lib.profile_auth_network_tag(profile)
    intake = getattr(args, "intake", None)
    if (args.external_validators is None) == (intake is None):
        raise lib.OpsError("give exactly one of --external-validators and --intake")
    if intake is None:
        external, standby = args.external_validators, getattr(args, "standby_validators", 0) or 0
    else:
        if getattr(args, "standby_validators", None):
            raise lib.OpsError("--intake gives the standby count; do not pass --standby")
        given = read_intake(intake)
        external, standby = given["external_validators"], given["standby_validators"]
    plan = lib.election_plan(profile, external=external, standby=standby)
    settings = {
        "elections.external_validators": plan["external_validators"],
        "elections.standby_validators": plan["standby_validators"],
        "elections.bootstrap_wallet_tos": plan["bootstrap_wallet_tos"],
        "genesis.total_supply_tos": plan["total_supply_tos"],
    }
    print(json.dumps({"plan": plan, "set_in_profile": settings}, indent=2))
    if args.write:
        planned = json.loads(Path(args.profile).read_text())
        for dotted, value in settings.items():
            section, key = dotted.split(".")
            planned[section][key] = value
        # The written profile must load and pass the same check before it is used.
        lib.write_new_json(args.write, planned)
        lib.load_profile(args.write)
        lib.election_plan(lib.load_profile(args.write))
        print(f"wrote {args.write}")


def cmd_manifest(args: argparse.Namespace) -> None:
    profile = lib.load_profile(args.profile)
    limits = lib.genesis_limits(profile)
    plan = lib.election_plan(profile)
    ceremony = staking_ceremony(args.ceremony)
    genesis_set = [json.loads(Path(p).read_text()) for p in args.records]
    external_paths = list(args.external)
    standby_paths = list(getattr(args, "standby", None) or [])
    intake = getattr(args, "intake", None)
    if intake is not None:
        if external_paths or standby_paths:
            raise lib.OpsError(
                "give the external records with --intake or --external/--standby, not both"
            )
        external_paths = intake_records(intake, "seat")
        standby_paths = intake_records(intake, "standby")
    external = [json.loads(Path(p).read_text()) for p in external_paths]
    standby = [json.loads(Path(p).read_text()) for p in standby_paths]
    if len(genesis_set) != limits["validators"]:
        raise lib.OpsError(
            f"the genesis set is genesis.validators = {limits['validators']} records, "
            f"not {len(genesis_set)}"
        )
    if len(external) != plan["external_validators"]:
        raise lib.OpsError(
            f"the profile registers {plan['external_validators']} external validators "
            f"(elections.external_validators), not the {len(external)} --external records given"
        )
    if len(standby) != plan.get("standby_validators", 0):
        raise lib.OpsError(
            f"the profile registers {plan.get('standby_validators', 0)} standby pools "
            f"(elections.standby_validators), not the {len(standby)} --standby records given"
        )
    # One check over every registered record: no identity or host is shared
    # between the genesis set, the external validators and the standby pools.
    records = lib.check_operator_set(genesis_set + external + standby)
    genesis_set = records[: len(genesis_set)]
    standby_set = records[len(genesis_set) + len(external) :]
    staking = recorded_staking_accounts(ceremony)
    for record in records:
        if record["validator_id"] not in staking:
            raise lib.OpsError(
                f"{record['operator']} names validator id {record['validator_id']}, which is "
                "no staking pool `tos-elections.py pool` recorded in this ceremony"
            )
    unnamed = staking - {r["validator_id"] for r in records}
    if unnamed:
        raise lib.OpsError(
            f"pools.json records pools no record names: {sorted(v[:16] for v in unnamed)}; "
            "every recorded pool must be a registered validator"
        )
    previous = [json.loads(Path(p).read_text()) for p in args.previous]
    lib.check_fresh_identities(records, previous)
    owner_wallets = checked_owner_wallets(
        ceremony, {r["validator_id"] for r in genesis_set}, args.profile
    )
    if owner_wallets:
        # The first output: a rerun after an interruption is refused like any other.
        lib.write_new_json(ceremony / OWNER_WALLETS_MANIFEST, owner_wallets)
    lib.write_new_json(ceremony / "operators.json", lib.manifest_input(genesis_set))
    lib.write_new_json(ceremony / "genesis-set.json", genesis_set)
    lib.write_new_json(ceremony / "genesis-records.json", records)
    # The standby pools among the registered ones (tos-elections.py funds and
    # onboards them with the standby amounts).
    lib.write_new_json(ceremony / "standby-set.json", standby_set)
    independent = lib.pack_manifest(genesis_set)
    if len(genesis_set) == TOS_PACKER_RECORDS:
        packer = args.tos_root / "scripts/prepare-pq-genesis-manifest.py"
        lib.run(
            [
                sys.executable,
                str(packer),
                str(ceremony / "operators.json"),
                str(ceremony / "validator-pq.pub"),
            ]
        )
        packed = (ceremony / "validator-pq.pub").read_bytes()
        if packed != independent:
            raise lib.OpsError("the tos packer and the independent packing disagree")
    else:
        # The tos packer accepts exactly four records. Another genesis set is packed
        # here only; genesis then reads the validator set back from the zero state
        # and refuses unless it is exactly these records in this order.
        lib.write_new(ceremony / "validator-pq.pub", independent)
    for index, record in enumerate(genesis_set):
        print(
            f"validator {index}: {record['operator']} key_id {record['key_id']} at {record['address']}"
        )
    for record in records[len(genesis_set) :]:
        print(
            f"external (from the first election): {record['operator']} validator id "
            f"{record['validator_id']} at {record['address']}"
        )
    print(f"validator-pq.pub sha256 {lib.sha256_file(ceremony / 'validator-pq.pub')}")


def cmd_join(args: argparse.Namespace) -> None:
    """Register the accepted external seats of an intake on a network that already runs.

    The genesis records stay as they are; joined-records.json holds the new ones, and
    from then on `tos-elections.py onboard --no-host` treats each like an external
    seat registered at genesis. Nothing is signed or sent here."""
    profile = lib.load_profile(args.profile)
    elections = elections_module()
    ceremony = Path(args.ceremony)
    if not (ceremony / lib.GENESIS_FILE).is_file():
        raise lib.OpsError(
            f"{ceremony / lib.GENESIS_FILE} is missing: before genesis, register validators "
            "with `manifest`"
        )
    intake = read_intake(args.intake)
    if intake["standby_validators"]:
        raise lib.OpsError("a standby pool is registered only before genesis (manifest)")
    if not intake["accepted"]:
        raise lib.OpsError(f"{args.intake} accepts no validator")
    if elections.standby_queue(ceremony):
        raise lib.OpsError("a standby pool is waiting: it takes a free seat first (promote)")
    made = json.loads((ceremony / lib.GENESIS_FILE).read_text())
    if made.get("global_id") != lib.confirmed_global_id(profile):
        raise lib.OpsError(
            f"{args.profile} is a profile of another network than {ceremony}: give --profile"
        )
    running = (
        args.tos_commit
        or (profile["genesis"].get("tos_revision") or {}).get("value")
        or made.get("tos_revision")
    )
    if intake.get("tos_revision") != running:
        raise lib.OpsError(
            f"{args.intake} checked builds of {intake.get('tos_revision')}, not of {running}; "
            "when the network was upgraded since genesis, name its commit with --tos-commit"
        )
    genesis = json.loads((ceremony / "genesis-records.json").read_text())
    previous = [json.loads(Path(p).read_text()) for p in args.previous]
    with lib.wallet_records_lock(ceremony):
        path = ceremony / lib.JOINED_RECORDS_FILE
        joined = json.loads(path.read_text()) if path.is_file() else []
        pools = elections.read_pools(ceremony)
        new = []
        for entry, source in zip(intake["accepted"], intake_records(args.intake), strict=True):
            record = lib.check_operator_record(json.loads(source.read_text()))
            recorded = str(pools.get(entry["node"], {}).get("pool", ""))
            if recorded != f"-1:{record['validator_id']}":
                raise lib.OpsError(
                    f"{entry['node']}'s record names validator id {record['validator_id']}, but "
                    f"the ceremony records {recorded or 'no pool'} for it: run `intake --register`"
                )
            if record in joined:
                continue
            kind = pools[entry["node"]].get("owner_kind")
            if (
                lib.confirmed_global_id(profile) == lib.MAINNET_GLOBAL_ID
                and kind != elections.ops.OWNER_KIND_OFFLINE
            ):
                raise lib.OpsError(
                    f"{entry['node']}'s pool owner key is held by the coordinator: on the main "
                    "network a pool that joins after genesis has an offline post-quantum owner "
                    "(OWNER-WALLET.md)"
                )
            new.append(record)
        # One check over every record, so a new seat shares no identity or host with
        # any validator that is already registered.
        lib.check_operator_set(genesis + joined + new)
        lib.check_fresh_identities(new, previous)
        seats = (
            elections.registered_validator_ids(ceremony)
            - elections._validator_ids(ceremony, elections.GENESIS_SET_FILE)
            - elections.vacated_validator_ids(ceremony)
            # No standby waits any more (above): the unpromoted ones were skipped.
            - (
                elections.standby_validator_ids(ceremony)
                - elections.promoted_validator_ids(ceremony)
            )
        ) | {r["validator_id"] for r in new}
        most = int(profile["elections"]["max_external_validators"])
        if len(seats) > most:
            raise lib.OpsError(
                f"{len(seats)} external seats exceed elections.max_external_validators {most}"
            )
        if new:
            tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            if tmp.exists() or tmp.is_symlink():
                tmp.unlink()
            lib.write_new_json(tmp, joined + new)
            os.replace(tmp, path)
            # Money may follow at once: the new name must survive a power loss too.
            directory = os.open(ceremony, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    for record in new:
        print(
            f"joined: {record['operator']} validator id {record['validator_id']} at "
            f"{record['address']}"
        )
    print(f"{len(new)} new, {len(joined) + len(new)} joined after genesis: {path}")
    print("Next: tos-elections.py onboard --no-host --name NODE, for each of them")


def tos_revision(tos_root: Path) -> str:
    try:
        head = subprocess.run(
            ["git", "-C", str(tos_root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "-C", str(tos_root), "status", "--porcelain", "--untracked-files=no"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        raise lib.OpsError(f"cannot read the tos revision: {exc}") from exc
    if dirty:
        raise lib.OpsError(
            "the tos checkout has uncommitted changes; a ceremony runs from a commit"
        )
    return head


def create_state(run_dir: Path, args: argparse.Namespace, script: Path) -> str:
    env = dict(os.environ, SOURCE_DATE_EPOCH=str(args.epoch))
    # create-state runs inside run_dir, so a path relative to the caller's
    # directory (`--ceremony ./ceremony`) would name nothing there.
    run_dir, script = run_dir.resolve(), script.resolve()
    args = argparse.Namespace(
        **{**vars(args), "tos_build": args.tos_build.resolve(), "tos_root": args.tos_root.resolve()}
    )
    result = subprocess.run(
        [
            str(args.tos_build / "crypto/create-state"),
            "-I",
            str(args.tos_root / "crypto/fift/lib"),
            "-I",
            str(args.tos_build / "crypto/smartcont"),
            "-I",
            str(args.tos_root / "crypto/smartcont"),
            "-s",
            str(script),
        ],
        cwd=run_dir,
        env=env,
        capture_output=True,
        text=True,
    )
    (run_dir / "create-state.log").write_text(result.stdout + result.stderr)
    if result.returncode != 0:
        raise lib.OpsError(f"create-state failed in {run_dir}; see create-state.log")
    return result.stdout


def wallet_key_deriver(args: argparse.Namespace):
    """Derive a wallet private key file's public key with this build's fift."""
    fift = args.tos_build / "crypto/fift"
    fift_lib = args.tos_root / "crypto/fift/lib"
    return lambda key: lib.wallet_public_key(fift, fift_lib, key)


def cmd_genesis(args: argparse.Namespace) -> None:
    profile = lib.load_profile(args.profile)
    kind = lib.network_kind(profile)
    script_name = lib.genesis_script_name(kind)
    global_id = lib.confirmed_global_id(profile)
    ceremony = args.ceremony
    derive_public = wallet_key_deriver(args)
    previous = [lib.previous_wallets(d, derive_public) for d in args.previous_ceremony]
    manifest = ceremony / "validator-pq.pub"
    if not manifest.is_file():
        raise lib.OpsError(f"{manifest} is missing; run the manifest step first")
    owner_wallets_unchanged(ceremony)
    if (ceremony / "genesis.json").exists():
        raise lib.OpsError("this ceremony already has a genesis; start a new ceremony directory")
    # A genesis that stopped while publishing leaves some of these and no
    # genesis.json; a rerun would overwrite the saved key. Refuse it outright.
    leftover = [name for name in genesis_published(kind) if (ceremony / name).exists()]
    if leftover:
        raise lib.OpsError(
            f"an earlier genesis attempt published {', '.join(leftover)}; nothing is "
            "overwritten: start a new ceremony directory"
        )
    if kind == lib.KIND_MAINNET:
        # A main network's genesis time is decided once and recorded; a mistyped
        # --epoch would otherwise give another, equally valid zero state.
        decided = profile["genesis"].get("source_date_epoch")
        if args.epoch != decided:
            raise lib.OpsError(
                f"--epoch {args.epoch} is not the mainnet profile's "
                f"genesis.source_date_epoch {decided}"
            )
        # An older or edited profile can be consistent in itself with another supply.
        supply = profile["genesis"].get("total_supply_tos")
        if supply != lib.MAINNET_TOTAL_SUPPLY_TOS:
            raise lib.OpsError(
                f"the profile's genesis.total_supply_tos {supply} is not the main network's "
                f"decided {lib.MAINNET_TOTAL_SUPPLY_TOS}"
            )
    now = int(time.time())
    if args.epoch < now - MAX_EPOCH_BEHIND or args.epoch > now + MAX_EPOCH_AHEAD:
        raise lib.OpsError(
            "the epoch must lie between one hour ago and fourteen days ahead; "
            "an old epoch leaves the initial set expired before the first election"
        )
    auth_tag = lib.supplied_auth_network_tag(profile, os.environ)
    auth_entry = lib.profile_auth_network_tag(profile)
    # The owner wallets the manifest pinned must be of the network this genesis
    # creates: a wallet made for another AUTH tag could never sign on it.
    for seat, _ in offline_owner_wallets(ceremony).values():
        elections_module().seat_owner(ceremony, seat, args.profile)
        owner_address_established(ceremony, seat)
    for earlier in args.previous_ceremony:
        recorded = previous_auth_tag(earlier)
        if recorded == auth_tag:
            raise lib.OpsError(
                f"{earlier} already used AUTH network tag {auth_tag.hex()}; every epoch needs its own"
            )
    limits = lib.genesis_limits(profile)
    plan = lib.election_plan(profile)
    if not (ceremony / "genesis-set.json").is_file():
        raise lib.OpsError("genesis-set.json is missing; run the manifest step first")
    genesis_set = lib.check_operator_set(
        json.loads((ceremony / "genesis-set.json").read_text()), limits["validators"]
    )
    revision = tos_revision(args.tos_root)
    pinned_revision = lib.profile_tos_revision(profile)
    if pinned_revision is not None and revision != pinned_revision:
        raise lib.OpsError(
            f"the tos checkout is at {revision}, but the profile's genesis.tos_revision is "
            f"{pinned_revision}; run the ceremony from the pinned commit"
        )
    template = args.tos_root / profile["genesis"]["template"]
    original = template.read_text()
    schedule = lib.validator_schedule(profile)
    global_version, consensus_suites = lib.profile_genesis_consensus(profile)
    basechain_gas_credit = lib.profile_basechain_gas_credit(profile)
    patched = lib.patch_genesis_set(
        lib.patch_template(
            original,
            global_id,
            args.epoch,
            schedule,
            auth_tag,
            global_version=global_version,
            pq_consensus_suites=consensus_suites,
            basechain_gas_credit=basechain_gas_credit,
            kind=kind,
        ),
        limits,
        plan["bootstrap_wallet_tos"],
    )

    runs = [ceremony / "run-a", ceremony / "run-b"]
    for run_dir in runs:
        lib.empty_dir(run_dir)
        shutil.copyfile(manifest, run_dir / "validator-pq.pub")
        lib.write_new(run_dir / script_name, patched.encode())
    stdout = create_state(runs[0], args, runs[0] / script_name)
    wallet_key = runs[0] / "main-wallet.pk"
    if not wallet_key.is_file():
        raise lib.OpsError("create-state did not write main-wallet.pk")
    os.chmod(wallet_key, 0o600)
    # Before the key is used again or anything is published.
    main_public = derive_public(wallet_key)
    bootstrap = {lib.BOOTSTRAP_WALLET_LABEL: lib.WALLET_PUBKEY_PREFIX + main_public.hex()}
    lib.check_fresh_wallets(bootstrap, previous)
    lib.write_new(runs[1] / "main-wallet.pk", wallet_key.read_bytes(), 0o600)
    create_state(runs[1], args, runs[1] / script_name)
    for name in OUTPUTS:
        a, b = runs[0] / name, runs[1] / name
        if not a.is_file() or a.read_bytes() != b.read_bytes():
            raise lib.OpsError(f"{name} differs between two runs with the same inputs")

    # Everything is validated and the summary built from run-a, before anything
    # is moved or published.
    built = runs[0]
    rhash = (built / "zerostate.rhash").read_bytes()
    fhash = (built / "zerostate.fhash").read_bytes()
    gas_credits = lib.gas_credits_record(
        lib.zero_state_gas_credits((built / "zerostate.boc").read_bytes(), basechain_gas_credit)
    )
    lib.zero_state_retired_params((built / "zerostate.boc").read_bytes())
    auth = lib.zero_state_auth_policy(
        (built / "zerostate.boc").read_bytes(),
        rhash,
        global_id,
        global_version,
        auth_tag,
        consensus_suites,
    )
    auth["network_tag_rule"] = auth_entry["rule"]
    auth["network_tag_status"] = auth_entry["status"]
    wallet_nanotos, total_nanotos = lib.genesis_supply_targets(profile)
    bootstrap_check = lib.zero_state_bootstrap(
        (built / "zerostate.boc").read_bytes(), wallet_nanotos, total_nanotos, schedule
    )
    genesis_set_check = lib.check_zero_state_genesis_set(
        (built / "zerostate.boc").read_bytes(), limits, genesis_set
    )
    valid_for = schedule["initial_set_valid_for"]
    utc = datetime.timezone.utc

    def at(seconds: int) -> str:
        return datetime.datetime.fromtimestamp(args.epoch + seconds, utc).isoformat()

    summary = {
        "network": profile["network"],
        "kind": kind,
        "global_id": global_id,
        "global_version": global_version,
        "source_date_epoch": args.epoch,
        "genesis_utc": at(0),
        "initial_set_valid_until_utc": at(valid_for),
        "election_params": {name: schedule[name] for name in lib.ELECTION_PARAM_NAMES},
        "first_election": {
            "opens_utc": at(valid_for - schedule["elections_start_before"]),
            "closes_utc": at(valid_for - schedule["elections_end_before"]),
            "set_takes_office_utc": at(valid_for),
        },
        "main_wallet_public_key": main_public.hex(),
        "auth_policy": auth,
        "gas_credits": gas_credits,
        "bootstrap": bootstrap_check,
        "genesis_set": genesis_set_check,
        "election_plan": plan,
        "zero_state": lib.zero_state_entry(rhash, fhash),
        "zero_state_hex": {"root_hash": rhash.hex(), "file_hash": fhash.hex()},
        "basestate0_hex": {
            "root_hash": (built / "basestate0.rhash").read_bytes().hex(),
            "file_hash": (built / "basestate0.fhash").read_bytes().hex(),
        },
        "sha256": {
            # run-a holds byte-identical copies of the manifest and the script.
            name: lib.sha256_file(built / name)
            for name in (
                "validator-pq.pub",
                "zerostate.boc",
                "basestate0.boc",
                script_name,
            )
        },
        "template": {
            "path": profile["genesis"]["template"],
            "sha256": lib.sha256_file(template),
            "replaced": [
                # A mainnet genesis keeps the template's own global id line.
                *([] if kind == lib.KIND_MAINNET else ["global id"]),
                "genesis epoch",
                "genesis epoch check",
                "election params",
                "initial set lifetime",
                "AUTH network tag (inserted after the first line)",
                *(
                    []
                    if global_version == lib.TEMPLATE_GLOBAL_VERSION
                    else ["ConfigParam 8 global version"]
                ),
                *(
                    []
                    if basechain_gas_credit == lib.TEMPLATE_GAS_CREDIT
                    else ["ConfigParam 21 basechain gas_credit"]
                ),
                *(
                    []
                    if consensus_suites is None
                    else [
                        "ConfigParam 49 consensus suite policy (inserted after ConfigParam 8)",
                        "ConfigParam 10 (49 added to the critical parameters)",
                    ]
                ),
                *lib.GENESIS_SET_REPLACED,
            ],
        },
        "tos_revision": revision,
        **({} if pinned_revision is None else {"tos_revision_profile": pinned_revision}),
        "create_state_sha256": lib.sha256_file(args.tos_build / "crypto/create-state"),
        "reproduced": "two independent create-state runs produced identical outputs",
    }

    # Publication: never overwrites (each target was checked absent above and is
    # written with write_new); genesis.json, written last, marks it complete.
    secret = lib.private_dir(ceremony / "secret")
    try:
        os.link(wallet_key, secret / "main-wallet.pk")
    except FileExistsError as exc:
        raise lib.OpsError(f"{secret / 'main-wallet.pk'} exists; nothing is overwritten") from exc
    os.remove(wallet_key)
    os.remove(runs[1] / "main-wallet.pk")
    for name in OUTPUTS:
        lib.write_new(ceremony / name, (built / name).read_bytes())
    lib.write_new(ceremony / script_name, patched.encode())
    lib.write_new(ceremony / "main-wallet.pub", main_public)
    lib.write_new(ceremony / "create-state.out", stdout.encode())
    lib.record_wallets(ceremony, bootstrap)
    lib.write_new_json(ceremony / "genesis.json", summary)
    print(json.dumps(summary, indent=2))
    print(
        f"main-wallet.pk is the only secret output: {secret / 'main-wallet.pk'} (0600). Move it offline."
    )


def previous_auth_tag(ceremony: Path) -> bytes | None:
    """The AUTH network tag an earlier epoch's genesis.json recorded, if it had one."""
    path = Path(ceremony) / "genesis.json"
    if not path.is_file():
        # Refused by previous_wallets unless the directory records a wallet.
        return None
    recorded = json.loads(path.read_text()).get("auth_policy", {}).get("network_tag_hex")
    return None if recorded is None else bytes.fromhex(recorded)


def cmd_global_config(args: argparse.Namespace) -> None:
    profile = lib.load_profile(args.profile)
    genesis = json.loads((args.ceremony / "genesis.json").read_text())
    nodes = [json.loads(Path(p).read_text()) for p in args.dht_nodes]
    config = lib.global_config(genesis["zero_state"], nodes, profile)
    out = args.ceremony / "global-config.json"
    lib.write_new_json(out, config)
    digest = lib.sha256_file(out)
    lib.write_new(
        args.ceremony / "global-config.json.sha256", f"{digest}  global-config.json\n".encode()
    )
    print(f"global-config.json sha256 {digest}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--profile", type=Path, default=lib.PROFILE_PATH)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("plan")
    p.add_argument("--external-validators", type=int)
    p.add_argument(
        "--standby-validators", type=int, default=0, help="with --external-validators: S"
    )
    p.add_argument("--intake", type=Path, help="intake.json: E and S are its accepted counts")
    p.add_argument("--write", type=Path)
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("roster")
    p.add_argument("--seats", type=Path, required=True, help="seat-selection.py --out result")
    p.add_argument("--out", type=Path, required=True, help="the roster (created or updated)")
    p.add_argument("--ceremony", required=True)
    p.add_argument("--tos-root", required=True)
    p.add_argument("--fift", required=True)
    p.add_argument("--prefix", default="ext")
    p.add_argument("--labels", type=Path, help="JSON: applicant name -> chosen operator label")
    p.add_argument(
        "--names",
        type=Path,
        help="JSON: applicant name -> node name, for every seat; only when the roster is created",
    )
    p.add_argument(
        "--pool-owners",
        type=Path,
        help="JSON: node name -> address of its offline owner wallet (0:<64 hex>), one wallet "
        "for each node; no owner key is made here for these nodes",
    )
    p.add_argument("--vacate", action="append", default=[], help="a node whose seat is vacated")
    p.add_argument(
        "--promote",
        action="append",
        default=[],
        help="standby #1's applicant, or an overflow applicant once no standby is left",
    )
    p.add_argument("--previous-ceremony", action="append", default=[])
    p.set_defaults(func=cmd_roster)

    p = sub.add_parser("seat-list")
    p.add_argument("--roster", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True, help="the public seat list (must not exist)")
    p.add_argument("--selected-utc", required=True, help="the date the seats were decided")
    p.add_argument("--note", required=True, help="one public sentence naming the round")
    p.set_defaults(func=cmd_seat_list)

    p = sub.add_parser("apply-file")
    p.add_argument("package", type=Path, help="a received apply-<discord handle>.tar")
    p.add_argument("--into", type=Path, required=True, help="the directory of filed applications")
    p.add_argument("--received", help="when it reached you, ISO 8601 with offset (default: now)")
    p.set_defaults(func=cmd_apply_file)

    p = sub.add_parser("intake-apply")
    p.add_argument("applications", type=Path, help="the directory apply-file filed into")
    p.add_argument("--out", type=Path, required=True, help="a new directory for the results")
    p.add_argument(
        "--deadline",
        help="packages received at or after it are late (default: seat-selection.py's "
        "DEFAULT_DEADLINE, 2026-12-02T00:00:00Z: the last minute is 2026-12-01 23:59 UTC)",
    )
    p.add_argument("--seats", type=int, default=20)
    p.add_argument("--min-disk-free-gib", type=float, default=160)
    p.add_argument("--coordinator", default="<coordinator handle>")
    p.add_argument(
        "--tos-commit",
        required=True,
        help="the full 40-character tos commit operators build (named in every seat and "
        "standby notice)",
    )
    p.add_argument(
        "--ops-commit",
        required=True,
        help="the full 40-character tos-ops commit operators install (named in every seat "
        "and standby notice)",
    )
    p.add_argument("--ceremony", type=Path, help="with --tos-root and --fift: make the roster")
    p.add_argument("--tos-root", type=Path)
    p.add_argument("--fift", type=Path)
    p.add_argument("--prefix", default="ext")
    p.add_argument("--previous-ceremony", action="append", default=[])
    p.set_defaults(func=cmd_intake_apply)

    p = sub.add_parser("standby-probe")
    p.add_argument(
        "--targets",
        type=Path,
        required=True,
        help="JSON list of {node, address IPv4:port, liteserver_public_key} (from onboarding)",
    )
    p.add_argument("--global-config", type=Path, required=True)
    p.add_argument("--lite-client", required=True, help="the release's lite-client")
    p.add_argument("--out", type=Path, required=True, help="JSON lines, one sample appended")
    p.set_defaults(func=cmd_standby_probe)

    p = sub.add_parser("reference")
    p.add_argument("--release", type=Path, required=True)
    p.add_argument("--tosctl-build-info", type=Path, default=Path("/etc/tos/TOSCTL-BUILD-INFO"))
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(func=cmd_reference)

    p = sub.add_parser("intake")
    p.add_argument("bundles", type=Path, help="the directory of received bundle-<node>.tar files")
    p.add_argument("--roster", type=Path, required=True)
    p.add_argument("--tos-commit", required=True)
    p.add_argument("--tos-root", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True, help="a new directory for the results")
    p.add_argument("--reference", type=Path, action="append", default=[])
    p.add_argument("--waivers", type=Path, help="JSON: node -> {check: reason} recorded waivers")
    p.add_argument("--reply-by", help="the deadline the replies name")
    p.add_argument("--register", action="store_true", help="record the accepted pools")
    p.add_argument("--ceremony", type=Path)
    p.add_argument("--fift", type=Path)
    p.add_argument("--previous-ceremony", action="append", default=[])
    p.add_argument(
        "--owner-tosctl",
        metavar="PATH",
        help="--register, for nodes with an offline owner: the owner wallet's own tool, which "
        "derives the address from owner-wallets/NODE/wallet-identity.json",
    )
    p.add_argument("--final", action="store_true", help="final bundles")
    p.add_argument("--accepted", type=Path, help="--final: the intake.json of the first bundles")
    p.add_argument("--prep-revision")
    p.add_argument("--final-revision")
    p.add_argument("--profile-sha256")
    p.add_argument("--global-config-sha256")
    p.set_defaults(func=cmd_intake)

    p = sub.add_parser("manifest")
    p.add_argument("--ceremony", type=Path, required=True)
    p.add_argument("--tos-root", type=Path, required=True)
    p.add_argument(
        "--external",
        type=Path,
        action="append",
        default=[],
        help="an external validator's record (repeat for each): registered before genesis, "
        "not in the zero state, elected from the first election",
    )
    p.add_argument(
        "--previous",
        type=Path,
        action="append",
        default=[],
        help="genesis-records.json of an earlier testnet epoch (repeat for each); a reset "
        "genesis must reuse none of their identities",
    )
    p.add_argument(
        "--intake",
        type=Path,
        help="intake.json: its accepted seats and standby pools are the --external and "
        "--standby records",
    )
    p.add_argument(
        "--standby",
        type=Path,
        action="append",
        default=[],
        help="a standby pool's record (repeat for each): registered like --external, and "
        "funded and onboarded with the standby amounts",
    )
    p.add_argument("records", nargs="+", help="the genesis set's records, in index order")
    p.set_defaults(func=cmd_manifest)

    p = sub.add_parser("join")
    p.add_argument("--ceremony", type=Path, required=True)
    p.add_argument(
        "--intake", type=Path, required=True, help="intake.json with the seats that join"
    )
    p.add_argument(
        "--tos-commit",
        help="the commit the network runs now, when it was upgraded since genesis (default: "
        "the commit it was made with)",
    )
    p.add_argument(
        "--previous",
        type=Path,
        action="append",
        default=[],
        help="genesis-records.json of an earlier network (repeat for each); a joining seat "
        "must reuse none of their identities",
    )
    p.set_defaults(func=cmd_join)

    p = sub.add_parser("genesis")
    p.add_argument("--ceremony", type=Path, required=True)
    p.add_argument("--tos-root", type=Path, required=True)
    p.add_argument("--tos-build", type=Path, required=True)
    p.add_argument("--epoch", type=int, required=True)
    p.add_argument(
        "--previous-ceremony",
        type=Path,
        action="append",
        default=[],
        help="ceremony directory of an earlier testnet epoch (repeat for each); the bootstrap "
        "wallet key must be fresh",
    )
    p.set_defaults(func=cmd_genesis)

    p = sub.add_parser("global-config")
    p.add_argument("--ceremony", type=Path, required=True)
    p.add_argument("dht_nodes", nargs="+")
    p.set_defaults(func=cmd_global_config)

    args = parser.parse_args(lib.cli_argv(argv))
    try:
        status = args.func(args)
    except lib.OpsError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    # A command that returns its result to internal callers has succeeded.
    return status if isinstance(status, int) else 0


if __name__ == "__main__":
    sys.exit(main())
