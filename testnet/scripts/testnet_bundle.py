"""The one-file operator submission for the public testnet, and the coordinator's intake of it.

Written for you, the validator operator: this is exactly what the bundle holds,
what it never holds, and how both are enforced. The coordinator's side
(`testnet-coordinator.py intake`) reads the same file list from this module.

WHAT `testnet-operator.py bundle` DOES, STEP BY STEP
  1. Loads the network profile of the installed tos-ops bundle (/opt/tos-testnet).
  2. Reads your post-build preflight report (the --preflight file) and refuses
     unless it has no FAIL, `sha256` and `sha256-backend` PASS and the disk floor
     is the profile's (a standby seat, --standby: run with --role validator
     --role archive, against the archive floor). A --local --listen-seconds run
     writes this same complete report: pass it directly as --preflight to carry
     the UDP proof, without merging reports. Intake requires both role UDP ports
     PASS when the filed application says forwarding.
  3. Reads your clock line (the --clock file, from check-clock.py) and refuses
     unless it starts with "clock ok:".
  4. Checks every binary of the release against its SHA256SUMS and reads
     BUILD-INFO and /etc/tos/TOSCTL-BUILD-INFO; both must name the pinned commit.
  5. Reads your operator wallet's public address (init-operator.sh --wallet-only
     prints it; nothing else from the wallet is read).
  6. Derives your staking pool locally from public inputs only: the pinned pool
     code (its hash is in the profile), the pool owner address from your seat
     notification and your operator wallet address.
  7. Builds record.json from your node's config.json and `tos-pq-consensus-key
     show` (which prints only the public key), with the pool as validator id.
  8. Scans every file for private material and refuses to package if any is
     found (see below).
  9. Writes bundle-<node>.tar: sorted entries, fixed time stamps and owners, so
     the same inputs always give the same bytes and the same sha256.
  With --final (December 4) it instead checks that your tos-ops checkout is the
  final ceremony revision, that it differs from the preparation revision only in
  testnet/network/profile.json and Markdown, that the installed profile.json has
  the announced SHA-256, and that global-config.json has the announced SHA-256,
  and writes bundle-<node>-final.tar.

WHAT IS COLLECTED, AND WHY (the complete list: BUNDLE_FILES below)
  manifest.json         node name, operator label, network, pinned tos commit,
                        bundle format, and the SHA-256 and size of every other
                        file: lets the coordinator detect a damaged or edited file.
  preflight.json        your post-build preflight report as preflight.py wrote
                        it: pass/fail per check, OS and architecture, CPU model
                        and count, CPU SHA-256 flags, memory and free disk in GiB,
                        NTP state, ufw and port state, public IPv4: shows the host
                        meets the floors.
  clock.txt             the one check-clock.py line (daemon, sources, offset):
                        shows the clock is NTP-disciplined.
  SHA256SUMS            digests of the five release binaries: compared with the
                        team's reference build for the same Ubuntu release.
  BUILD-INFO            pinned commit, build host name, CPU model, compiler,
                        Ubuntu release, build flags, build time: says which
                        reference build to compare with.
  TOSCTL-BUILD-INFO     pinned commit and tosctl's SHA-256: the same comparison
                        for tosctl.
  wallet-address.txt    your operator wallet's PUBLIC address (`op-<node>
                        -1:<hex>`): the validator role of your pool.
  pool.json             the pool address and the public inputs it was derived
                        from (pool code hash, pool owner, operator wallet): the
                        coordinator derives it again and must get the same.
  record.json           your node's public genesis record: operator label, pool
                        (validator id), ADNL id, public consensus key and its key
                        id, public IPv4:port: goes into genesis-records.json.
  final.json (--final)  tos-ops revision, the changed file names, the installed
                        profile.json SHA-256 and the global-config.json SHA-256:
                        shows you run the final ceremony revision and the
                        published global config.
  The --final bundle holds only manifest.json, wallet-address.txt and final.json.

WHAT IS NEVER COLLECTED
  No mnemonic or seed phrase, no private key of any kind, no consensus seed
  (pq-consensus.seed), no vault file or vault master key (/etc/tos/tosctl.env,
  /var/lib/tos-ctl), no password, no shell history, no environment variables, no
  other file from your host, and no real name, e-mail address or ID document.
  How this is enforced:
    - an allowlist: only the files named above are ever written into the tar,
      each built or copied by this code from a fixed source, and intake refuses
      a tar holding any other name, a directory or a link;
    - a private-material scan of every file before packing (and again at
      intake): words such as mnemonic, private key, secret key, vault, master
      key, password or a PEM private key block; a run of 12 or more short
      lower-case words (a seed phrase); and the actual bytes of this host's
      consensus seed and vault master key, in hex and base64. A hit refuses to
      package and names the file. This scan is a best-effort safety net over
      free text, not a proof: the allowlist and the fixed file contents are
      the guarantee;
    - you can inspect the tar before sending it:
        tar -tvf bundle-<node>.tar                  # list the files
        tar -xOf bundle-<node>.tar record.json      # print one file

WHAT YOU SEE, AND WHAT THE COORDINATOR SEES
  On your screen after `bundle`:
    bundle-<node>.tar  sha256=<64 hex>
    contents: manifest.json, preflight.json, clock.txt, SHA256SUMS, BUILD-INFO,
      TOSCTL-BUILD-INFO, wallet-address.txt, pool.json, record.json
    pool -1:<64 hex> (owner -1:<64 hex>, operator wallet -1:<64 hex>)
    send bundle-<node>.tar and this sha256 privately to your coordinator
  The coordinator's intake status table (status.md), one row per seat:
    | node   | status   | problems                                   |
    | ext-01 | accepted |                                            |
    | ext-02 | failed   | checksums: validator-engine differs ...    |
  and, for a failing node, a reply ready to send (replies/<node>.txt):
    Hello, your bundle for ext-02 (sha256 <...>) was checked and is not
    accepted yet:
     - <what is wrong> Fix: <what to do>
    Please fix the items above, run testnet-operator.py bundle again and send
    the new bundle-ext-02.tar with its sha256 before 2026-12-03 12:00 UTC.

WHERE IT GOES
  Send the tar and its sha256 privately to your coordinator (the person named in
  your seat notification) by Discord direct message, never in a public channel.
  It holds public information only: everything in it ends up in, or is checked
  against, public records.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import testnet_lib as lib

FORMAT = "tos-testnet.operator-bundle.v1"
KIND_PREPARATION = "preparation"
KIND_FINAL = "final"

MANIFEST = "manifest.json"
PREFLIGHT = "preflight.json"
CLOCK = "clock.txt"
SUMS = "SHA256SUMS"
BUILD_INFO = "BUILD-INFO"
TOSCTL_BUILD_INFO = "TOSCTL-BUILD-INFO"
INSTALLED_BINARIES = (
    "generate-random-id",
    "lite-client",
    "tos-pq-consensus-key",
    "tosctl",
    "validator-engine",
    "validator-engine-console",
)
WALLET = "wallet-address.txt"
POOL = "pool.json"
RECORD = "record.json"
FINAL = "final.json"

# The allowlist: what each kind of bundle holds, and nothing else. The module
# docstring lists the same files; a test keeps the two equal.
BUNDLE_FILES = {
    KIND_PREPARATION: (
        MANIFEST,
        PREFLIGHT,
        CLOCK,
        SUMS,
        BUILD_INFO,
        TOSCTL_BUILD_INFO,
        WALLET,
        POOL,
        RECORD,
    ),
    KIND_FINAL: (MANIFEST, WALLET, FINAL),
}
MAX_FILE_BYTES = 256 * 1024
MAX_BUNDLE_BYTES = 2 * 1024 * 1024

NODE_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,30}")
SUMS_LINE = re.compile(r"([0-9a-f]{64})  ([A-Za-z0-9._-]+)")
HEX64 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class PublishedRelease:
    """The exact signed manifest bytes and the checksums they contain."""

    manifest: bytes
    sums: dict[str, str]

    @property
    def manifest_sha256(self) -> str:
        return hashlib.sha256(self.manifest).hexdigest()

    @property
    def manifest_check(self) -> str:
        return f"SHA256SUMS sha256={self.manifest_sha256}"


UBUNTU_RELEASE = re.compile(r"Ubuntu (\d{2}\.\d{2})")
SINGLE_NOMINATOR_CODE = Path("crypto/smartcont/single-nominator-pool/single-nominator-code.hex")

# The private-material scan. Words that name secrets, matched case-insensitively.
PRIVATE_WORDS = re.compile(
    r"mnemonic|seed[ _-]?phrase|recovery[ _-]?phrase|private[ _-]?key|secret[ _-]?key"
    r"|master[ _-]?key|vault|password|passphrase|BEGIN [A-Z ]*PRIVATE|pq-consensus\.seed"
    r"|\.pk\b|tosctl\.env",
    re.IGNORECASE,
)
# A seed phrase: 12 or more short lower-case words separated only by blanks or commas.
SEED_PHRASE = re.compile(r"(?<![\w-])(?:[a-z]{3,8}[ \t,\n]+){11,}[a-z]{3,8}(?![\w-])")


class BundleRefused(lib.TestnetError):
    """The bundle would hold, or holds, something it must not."""


# ---------------------------------------------------------------- pool derivation


def address_bits(address: str) -> str:
    workchain, account = lib.check_raw_address(address).split(":")
    return "100" + format(int(workchain) & 0xFF, "08b") + format(int(account, 16), "0256b")


def pool_address(code: lib.Cell, owner: str, operator: str) -> str:
    """The masterchain address of the single-nominator pool of this owner and operator.

    The StateInit is the pinned code and a data cell of the two addresses, owner
    first, exactly as testnet-elections.py pool_address and tosctl build it.
    """
    data = lib.cell_from_bits(address_bits(owner) + address_bits(operator))
    state_init = lib.cell_from_bits("00110", [code, data])
    return f"-1:{state_init.hash().hex()}"


def pinned_pool_code(tos_root: Path, profile: dict) -> lib.Cell:
    """The pool code from a tos checkout, refused unless its hash is the profile's."""
    path = Path(tos_root) / SINGLE_NOMINATOR_CODE
    try:
        code = lib.parse_boc(bytes.fromhex(path.read_text().strip()))
    except (OSError, ValueError) as exc:
        raise lib.TestnetError(f"cannot read the pinned pool code {path}: {exc}") from exc
    expected = profile_pool_code_hash(profile)
    if code.hash().hex() != expected:
        raise lib.TestnetError(
            f"{path} has code hash {code.hash().hex()}, not the profile's pool_code_hash "
            f"{expected}: use the tos checkout at the pinned commit"
        )
    return code


def profile_pool_code_hash(profile: dict) -> str:
    value = profile.get("elections", {}).get("pool_code_hash")
    if not isinstance(value, str) or not HEX64.fullmatch(value):
        raise lib.TestnetError("the profile has no elections.pool_code_hash")
    return value


def masterchain(address: str, what: str) -> str:
    address = lib.check_raw_address(address)
    if not address.startswith("-1:"):
        raise lib.TestnetError(f"{what} {address} is not in the masterchain")
    return address


# ---------------------------------------------------------------- the file formats


def parse_sums(text: str) -> dict[str, str]:
    sums: dict[str, str] = {}
    for line in text.splitlines():
        found = SUMS_LINE.fullmatch(line)
        if not found:
            raise lib.TestnetError(f"{SUMS}: not a `<sha256>  <file>` line: {line[:80]!r}")
        if found.group(2) in sums:
            raise lib.TestnetError(f"{SUMS} names {found.group(2)} twice")
        sums[found.group(2)] = found.group(1)
    if not sums:
        raise lib.TestnetError(f"{SUMS} is empty")
    return sums


def parse_info(text: str, what: str) -> dict[str, str]:
    """BUILD-INFO and TOSCTL-BUILD-INFO: one `key value` per line."""
    info: dict[str, str] = {}
    for line in text.splitlines():
        key, _, value = line.partition(" ")
        if not re.fullmatch(r"[a-z_0-9]+", key) or key in info:
            raise lib.TestnetError(f"{what}: unexpected line {line[:80]!r}")
        info[key] = value.strip()
    return info


def ubuntu_release(build_info: dict[str, str]) -> str:
    found = UBUNTU_RELEASE.search(build_info.get("build_os", ""))
    if not found:
        raise lib.TestnetError(
            f"{BUILD_INFO} names no Ubuntu release: {build_info.get('build_os')!r}"
        )
    return found.group(1)


def preflight_problems(
    report: Any, node: str, profile: dict, exact_floor: bool = True, standby: bool = False
) -> list[str]:
    """Why a post-build preflight report does not count (empty when it does).

    The operator's bundle wants the installed profile's disk floor exactly; the
    coordinator's intake accepts a report run against a floor at or above the
    profile's (the final ceremony revision may lower it, never raise it). A standby
    host's report must be run with --role validator --role archive, against the
    archive floor (it keeps the archive of the whole test).
    """
    if not isinstance(report, dict):
        return ["the preflight report is not a JSON object"]
    problems = []
    if report.get("version") != "tos-testnet.preflight-local.v1":
        problems.append("the preflight report is not a preflight.py --local report")
    if report.get("network") != profile.get("network"):
        problems.append(f"the preflight report is for network {report.get('network')!r}")
    if report.get("name") != node:
        problems.append(f"the preflight report names node {report.get('name')!r}, not {node}")
    roles = report.get("roles")
    if not isinstance(roles, list) or "validator" not in roles:
        problems.append("the preflight report was not run with --role validator")
    if standby and (not isinstance(roles, list) or "archive" not in roles):
        problems.append(
            "a standby host's preflight report must be run with --role validator --role archive"
        )
    table = profile["host_requirements"]["roles"]
    kinds = ("validator", "archive") if standby else ("validator",)
    floor = max(table[kind]["min_disk_free_gib"] for kind in kinds)
    floors = report.get("floor")
    reported = floors.get("min_disk_free_gib") if isinstance(floors, dict) else None
    if (
        not isinstance(reported, int)
        or isinstance(reported, bool)
        or (reported != floor if exact_floor else reported < floor)
    ):
        problems.append(
            f"the preflight report's disk floor is {reported} GiB, not the profile's "
            f"{floor} GiB: run it with the installed tos-ops bundle"
        )
    results = report.get("results")
    if not isinstance(results, list) or not all(
        isinstance(r, dict)
        and all(isinstance(r.get(k), str) for k in ("check", "status", "detail"))
        for r in results
    ):
        return problems + ["the preflight report's results are not preflight.py results"]
    status = {r["check"]: r["status"] for r in results}
    for r in results:
        if isinstance(r, dict) and r.get("status") == "FAIL":
            problems.append(f"preflight FAIL {r.get('check')}: {r.get('detail')}")
    for check in ("sha256", "sha256-backend", "disk"):
        if status.get(check) != "PASS":
            problems.append(
                f"preflight {check} is {status.get(check) or 'missing'}, not PASS"
                + (" (run the preflight after the build)" if check == "sha256-backend" else "")
            )
    if report.get("passed") is not True:
        problems.append("the preflight report is not passed")
    return problems


def forwarding_instructions(node: str, standby: bool = False) -> str:
    """The same complete preflight is the UDP proof and the bundle's --preflight input."""
    roles = "--role validator" + (" --role archive" if standby else "")
    report = f"/tmp/preflight-udp-{node}.json"
    return (
        "Prove UDP ingress yourself from another machine with a public IPv4, after the build. "
        "Install tcpdump on the node if needed (sudo apt-get install -y tcpdump). "
        "Run these at the same tos-ops commit (OPERATOR.md, the udp step):\n"
        "On your node (listen for 120 seconds):\n"
        f"sudo python3 /opt/tos-testnet/scripts/preflight.py --local --name {node} "
        f"{roles} --public-ip <PUBLIC_IPV4> --listen-seconds 120 "
        f"--expect-from <SENDER_NAME>@<SENDER_IPV4> --out {report}\n"
        "On the other machine, within those 120 seconds:\n"
        "python3 testnet/scripts/preflight.py --send-probes --name <SENDER_NAME> "
        f"--to <PUBLIC_IPV4> {roles}\n"
        "Both udp:30001 and udp:31001 must be PASS. Use this complete post-build report "
        f"with testnet-operator.py bundle{' --standby' if standby else ''} "
        f"--preflight {report} (alongside the other bundle arguments). "
        "It must be in the December 3 bundle; the coordinator does not send these probes."
    )


def clock_problems(text: str) -> list[str]:
    lines = text.strip().splitlines()
    if len(lines) != 1 or not lines[0].startswith("clock ok:"):
        return [f"the clock line is not `clock ok: ...`: {text.strip()[:160]!r}"]
    return []


# ---------------------------------------------------------------- the private-material scan


def secret_forms(secrets: list[bytes]) -> list[str]:
    """The spellings a secret could take in a text file: hex and base64."""
    forms: list[str] = []
    for secret in secrets:
        if len(secret) < 16:
            continue
        forms += [secret.hex(), base64.b64encode(secret).decode().rstrip("=")]
        forms.append(base64.urlsafe_b64encode(secret).decode().rstrip("="))
        text = secret.decode("ascii", "ignore").strip()
        if len(text) >= 16 and re.fullmatch(r"[0-9A-Za-z+/=_-]+", text):
            forms.append(text)
    return forms


def scan_private(files: dict[str, bytes], secrets: list[bytes] = ()) -> None:
    """Refuse a file set that names, or holds, private material."""
    forms = [f.lower() for f in secret_forms(list(secrets))]
    for name, data in sorted(files.items()):
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise BundleRefused(
                f"{name} is not UTF-8 text; a bundle holds text files only"
            ) from exc
        if "\x00" in text:
            raise BundleRefused(f"{name} holds binary data")
        found = PRIVATE_WORDS.search(text)
        if found:
            raise BundleRefused(
                f"{name} contains {found.group(0)!r}, which looks like private material; "
                "nothing was packaged"
            )
        if SEED_PHRASE.search(text):
            raise BundleRefused(
                f"{name} contains a run of 12 or more short words, which looks like a seed "
                "phrase; nothing was packaged"
            )
        lowered = text.lower()
        for form in forms:
            if form in lowered:
                raise BundleRefused(
                    f"{name} contains a secret of this host (the consensus seed or the vault "
                    "key); nothing was packaged"
                )


# ---------------------------------------------------------------- the tar


def manifest(kind: str, node: str, label: str, profile: dict, revision: str, files) -> dict:
    return {
        "format": FORMAT,
        "kind": kind,
        "node": node,
        "operator_label": label,
        "network": profile.get("network"),
        "tos_revision": revision,
        "files": {
            name: {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
            for name, data in sorted(files.items())
        },
    }


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def pack(kind: str, files: dict[str, bytes], secrets: list[bytes] = ()) -> bytes:
    """The bundle's bytes: exactly the allowlisted files, scanned, in a fixed order."""
    allowed = BUNDLE_FILES[kind]
    if sorted(files) != sorted(allowed):
        raise BundleRefused(f"a {kind} bundle holds exactly {list(allowed)}, not {sorted(files)}")
    scan_private(files, secrets)
    return pack_files(allowed, files)


def pack_files(order, files: dict[str, bytes]) -> bytes:
    """A deterministic tar of exactly these files: fixed order, time stamps, modes, owners."""
    if sorted(files) != sorted(order):
        raise BundleRefused(f"the package holds exactly {list(order)}, not {sorted(files)}")
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name in order:
            data = files[name]
            if len(data) > MAX_FILE_BYTES:
                raise BundleRefused(f"{name} is {len(data)} bytes, above {MAX_FILE_BYTES}")
            info = tarfile.TarInfo(name)
            info.size, info.mtime, info.mode = len(data), 0, 0o644
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def read_tar(data: bytes) -> dict[str, bytes]:
    """The regular files of a tar, read in memory only (nothing is extracted to disk)."""
    if len(data) > MAX_BUNDLE_BYTES:
        raise BundleRefused(f"the file is {len(data)} bytes, above {MAX_BUNDLE_BYTES}")
    files: dict[str, bytes] = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tar:
            for member in tar.getmembers():
                if not member.isreg():
                    raise BundleRefused(f"the tar holds {member.name!r}, which is not a file")
                if member.name in files:
                    raise BundleRefused(f"the tar holds {member.name!r} twice")
                if member.size > MAX_FILE_BYTES:
                    raise BundleRefused(f"{member.name} is above {MAX_FILE_BYTES} bytes")
                handle = tar.extractfile(member)
                files[member.name] = handle.read() if handle else b""
    except tarfile.TarError as exc:
        raise BundleRefused(f"not a readable tar file: {exc}") from exc
    return files


def load_json(data: bytes, what: str) -> Any:
    """JSON from a received file; anything unreadable is a refusal, never a crash."""
    try:
        return json.loads(data)
    except (ValueError, RecursionError) as exc:
        raise BundleRefused(f"{what} is not readable JSON") from exc


def check_manifest_files(meta: dict, files: dict[str, bytes]) -> None:
    """The manifest's `files` is a dict of dicts naming every other file with its SHA-256."""
    listed = meta.get("files")
    if not isinstance(listed, dict) or not all(isinstance(e, dict) for e in listed.values()):
        raise BundleRefused(f"{MANIFEST}: files must map each file name to an object")
    if sorted(listed) != sorted(n for n in files if n != MANIFEST):
        raise BundleRefused(f"{MANIFEST} lists other files than the package holds")
    for name, content in files.items():
        if name != MANIFEST and listed[name].get("sha256") != hashlib.sha256(content).hexdigest():
            raise BundleRefused(f"{name} does not match its SHA-256 in {MANIFEST}")


def installed_binary_problem(measured: Any, release: PublishedRelease) -> str | None:
    if not isinstance(measured, dict) or measured.keys() != set(INSTALLED_BINARIES):
        return "the bundle must report all six installed validator executables"
    for name, entry in measured.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            return f"{name}: no installed executable path"
        path = entry["path"]
        if not Path(path).is_absolute():
            return f"{name}: installed executable path must be absolute"
        expected = release.sums[name]
        if entry.get("sha256") != expected or entry.get("running_sha256", expected) != expected:
            return f"{name}: installed or running executable differs from the signed validator release"
        if path != f"/usr/local/bin/{name}" and entry.get("default_sha256") != expected:
            return f"{name}: missing or incorrect hash for the standard installed executable"
        if entry.get("default_sha256", expected) != expected:
            return f"{name}: installed or running executable differs from the signed validator release"
    return None


def release_preflight_matches(report: Any, release: PublishedRelease) -> bool:
    results = report.get("results") if isinstance(report, dict) else None
    matches = [
        row for row in (results if isinstance(results, list) else [])
        if isinstance(row, dict) and row.get("check") == "validator-release"
    ]
    return (
        len(matches) == 1
        and matches[0].get("status") == "PASS"
        and matches[0].get("detail") == release.manifest_check
    )


def unpack(data: bytes) -> tuple[str, dict[str, bytes]]:
    """Read a bundle in memory only: allowlisted regular files, matching its manifest."""
    files = read_tar(data)
    meta = load_json(files.get(MANIFEST, b""), MANIFEST)
    kind = meta.get("kind") if isinstance(meta, dict) else None
    if not isinstance(kind, str) or kind not in BUNDLE_FILES or meta.get("format") != FORMAT:
        raise BundleRefused(f"{MANIFEST} is not a {FORMAT} manifest")
    extra = sorted(set(files) - set(BUNDLE_FILES[kind]))
    missing = sorted(set(BUNDLE_FILES[kind]) - set(files))
    if extra or missing:
        raise BundleRefused(
            f"a {kind} bundle holds exactly {list(BUNDLE_FILES[kind])}; "
            f"unexpected {extra}, missing {missing}"
        )
    check_manifest_files(meta, files)
    scan_private(files)
    for name in files:
        if name.endswith(".json"):
            value = load_json(files[name], name)
            if name != PREFLIGHT and not isinstance(value, dict):
                raise BundleRefused(f"{name} must be a JSON object")
    return kind, files


# ---------------------------------------------------------------- building (operator)


def check_node(node: str) -> str:
    if not isinstance(node, str) or not NODE_NAME.fullmatch(node):
        raise lib.TestnetError("--name must be lower-case letters, digits and dashes")
    return node


def wallet_line(node: str, wallet: str) -> bytes:
    return f"op-{node} {masterchain(wallet, 'the operator wallet')}\n".encode()


def parse_wallet_line(data: bytes, node: str) -> str:
    words = data.decode().split()
    if len(words) != 2 or words[0] != f"op-{node}":
        raise lib.TestnetError(f"{WALLET} is not `op-{node} <address>`")
    return masterchain(words[1], "the operator wallet")


def build_preparation(
    *,
    profile: dict,
    node: str,
    revision: str,
    preflight: bytes,
    clock: bytes,
    sums: bytes,
    release_digests: dict[str, str],
    build_info: bytes,
    tosctl_info: bytes,
    wallet: str,
    owner: str,
    code: lib.Cell,
    record: dict,
    secrets: list[bytes] = (),
    standby: bool = False,
    published_release: PublishedRelease | None = None,
    installed_binaries: dict | None = None,
) -> bytes:
    """Check every input, then pack the December 3 bundle. Refuses on any problem.
    A standby host (`standby`) must bring a preflight run against the archive floor."""
    check_node(node)
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise lib.TestnetError("--rev must be the full 40-character tos commit")
    try:
        report = json.loads(preflight)
    except ValueError as exc:
        raise lib.TestnetError(f"the preflight report is not JSON: {exc}") from exc
    problems = preflight_problems(report, node, profile, standby=standby)
    problems += clock_problems(clock.decode("utf-8", "replace"))
    if published_release is not None:
        if sums != published_release.manifest or not release_preflight_matches(
            report, published_release
        ):
            problems.append("run preflight with the same signed SHA256SUMS as the bundle")
        if problem := installed_binary_problem(installed_binaries, published_release):
            problems.append(problem)
        if hashlib.sha256(build_info).hexdigest() != published_release.sums[BUILD_INFO]:
            problems.append("BUILD-INFO differs from the signed SHA256SUMS")
    sums_map = parse_sums(sums.decode())
    for name, digest in sorted(sums_map.items()):
        if release_digests.get(name) != digest:
            problems.append(f"the release file {name} does not match its {SUMS} line")
    info = parse_info(build_info.decode(), BUILD_INFO)
    ctl = parse_info(tosctl_info.decode(), TOSCTL_BUILD_INFO)
    for what, value in ((BUILD_INFO, info), (TOSCTL_BUILD_INFO, ctl)):
        if value.get("tos_revision") != revision:
            problems.append(f"{what} names commit {value.get('tos_revision')}, not {revision}")
    if not HEX64.fullmatch(ctl.get("sha256", "")):
        problems.append(f"{TOSCTL_BUILD_INFO} has no sha256 line")
    ubuntu_release(info)
    wallet = masterchain(wallet, "the operator wallet")
    owner = masterchain(owner, "the pool owner")
    pool = pool_address(code, owner, wallet)
    record = lib.check_operator_record(record)
    if f"-1:{record['validator_id']}" != pool:
        problems.append(
            f"record.json names validator id {record['validator_id']}, not the pool {pool}"
        )
    if isinstance(report, dict) and record["address"].rpartition(":")[0] != report.get("public_ip"):
        problems.append(
            f"record.json announces {record['address']}, but the preflight ran for "
            f"{report.get('public_ip')}"
        )
    if problems:
        raise lib.TestnetError("not packaged:\n  - " + "\n  - ".join(problems))
    files = {
        PREFLIGHT: preflight,
        CLOCK: clock,
        SUMS: sums,
        BUILD_INFO: build_info,
        TOSCTL_BUILD_INFO: tosctl_info,
        WALLET: wallet_line(node, wallet),
        POOL: json_bytes(
            {
                "pool": pool,
                "owner": owner,
                "operator_wallet": wallet,
                "pool_code_hash": code.hash().hex(),
            }
        ),
        RECORD: json_bytes(record),
    }
    meta = manifest(KIND_PREPARATION, node, record["operator"], profile, revision, files)
    if published_release is not None:
        meta["installed_binaries"] = installed_binaries
    files[MANIFEST] = json_bytes(meta)
    return pack(KIND_PREPARATION, files, secrets)


ALLOWED_FINAL_CHANGE = "testnet/network/profile.json"


def final_change_problems(changed: list[str]) -> list[str]:
    other = [
        name
        for name in changed
        if not isinstance(name, str) or (name != ALLOWED_FINAL_CHANGE and not name.endswith(".md"))
    ]
    if other:
        return [
            f"the final ceremony revision changes {other} besides {ALLOWED_FINAL_CHANGE} and "
            "Markdown: stop and ask the coordinator"
        ]
    return []


def build_final(
    *,
    profile: dict,
    node: str,
    label: str,
    revision: str,
    wallet: str,
    head: str,
    preparation: str,
    final: str,
    changed: list[str],
    profile_sha256: str,
    installed_profile_sha256: str,
    checkout_profile_sha256: str,
    global_config_sha256: str,
    announced_global_config_sha256: str,
) -> bytes:
    """Check the final ceremony revision and the global config, then pack the December 4 bundle."""
    check_node(node)
    problems = []
    for what, value in (
        ("--prep-revision", preparation),
        ("--final-revision", final),
        ("the checkout's HEAD", head),
    ):
        if not re.fullmatch(r"[0-9a-f]{40}", value or ""):
            problems.append(f"{what} is not a 40-character commit: {value!r}")
    if head != final:
        problems.append(
            f"the tos-ops checkout is at {head}, not the final ceremony revision {final}"
        )
    problems += final_change_problems(changed)
    for what, value in (
        ("the installed /opt/tos-testnet/network/profile.json", installed_profile_sha256),
        ("the checkout's testnet/network/profile.json", checkout_profile_sha256),
    ):
        if value != profile_sha256:
            problems.append(
                f"{what} has SHA-256 {value}, not the announced {profile_sha256}: copy the final "
                "revision into /opt/tos-testnet again (packet section 3.5, step 7)"
            )
    if global_config_sha256 != announced_global_config_sha256:
        problems.append(
            f"global-config.json has SHA-256 {global_config_sha256}, not the announced "
            f"{announced_global_config_sha256}: do not activate; tell the coordinator"
        )
    if problems:
        raise lib.TestnetError("not packaged:\n  - " + "\n  - ".join(problems))
    files = {
        WALLET: wallet_line(node, wallet),
        FINAL: json_bytes(
            {
                "ops_revision": head,
                "preparation_revision": preparation,
                "changed_files": sorted(changed),
                "profile_sha256": installed_profile_sha256,
                "global_config_sha256": global_config_sha256,
            }
        ),
    }
    files[MANIFEST] = json_bytes(manifest(KIND_FINAL, node, label, profile, revision, files))
    return pack(KIND_FINAL, files)


# ---------------------------------------------------------------- intake (coordinator)

ROSTER_FORMAT = "tos-testnet.roster.v1"
REFERENCE_FORMAT = "tos-testnet.reference-build.v1"
INTAKE_FORMAT = "tos-testnet.intake.v1"
BUNDLE_NAME = re.compile(r"bundle-([a-z0-9][a-z0-9-]{0,30}?)(-final)?\.tar")


class Problem:
    """One reason a bundle is not accepted, with the fix the reply tells the operator."""

    def __init__(self, check: str, text: str, fix: str):
        self.check, self.text, self.fix = check, text, fix

    def as_dict(self) -> dict:
        return {"check": self.check, "problem": self.text, "fix": self.fix}


FIX_REBUNDLE = "Run testnet-operator.py bundle again and send the new file."
FIX_PREFLIGHT = (
    "Fix each FAIL (OPERATOR.md section 2), run the preflight again after the build with "
    "/var/lib/tos-build kept and a new --out file, then run testnet-operator.py bundle with it."
)
FIX_CLOCK = (
    "Run setup-time.sh (with a nearby NTP server), wait until check-clock.py prints "
    "`clock ok:`, save that line and run testnet-operator.py bundle with it."
)
FIX_BUILD = (
    "Do not edit any file. Check that you built the pinned tos commit with "
    "build-node-binaries.sh and build-tosctl.sh from the preparation revision on Ubuntu "
    "24.04 or 26.04 (OPERATOR.md section 3); if you did, keep /var/lib/tos-build and tell "
    "your coordinator, who will compare the builds."
)
FIX_POOL = (
    "Use the pool owner address from your seat notification exactly (--pool-owner) and the "
    "operator wallet init-operator.sh --wallet-only printed on this host, then run "
    "testnet-operator.py bundle again."
)
FIX_PRIVATE = (
    "Do not send this file again and do not share it further. Run testnet-operator.py bundle "
    "from the published tos-ops revision without editing anything; if it still refuses, tell "
    "your coordinator. If a key or seed may have left your host, tell your coordinator now."
)
FIX_SEAT = (
    "Only seated operators can be registered. If you believe you hold a seat, reply with your "
    "seat notification; otherwise no action is needed."
)
FIX_DUPLICATE = (
    "Every validator needs its own host, public IPv4, node identity, consensus key and operator "
    "wallet. Prepare this host with its own (OPERATOR.md sections 3 and 4) and send a new bundle."
)


def load_roster(path: Path) -> dict[str, dict]:
    roster = json.loads(Path(path).read_text())
    if not isinstance(roster, dict) or roster.get("format") != ROSTER_FORMAT:
        raise lib.TestnetError(f"{path} is not a {ROSTER_FORMAT} roster")
    return roster["nodes"]


def load_reference(path: Path) -> dict:
    ref = json.loads(Path(path).read_text())
    if not isinstance(ref, dict) or ref.get("format") != REFERENCE_FORMAT:
        raise lib.TestnetError(f"{path} is not a {REFERENCE_FORMAT} reference build")
    for key in ("tos_revision", "ubuntu", "sha256sums", "tosctl_sha256"):
        if key not in ref:
            raise lib.TestnetError(f"{path} lacks {key}")
    return ref


def reference_from_build(sums: bytes, build_info: bytes, tosctl_info: bytes) -> dict:
    """A reference build file from a team host's release SHA256SUMS, BUILD-INFO and TOSCTL-BUILD-INFO."""
    info = parse_info(build_info.decode(), BUILD_INFO)
    ctl = parse_info(tosctl_info.decode(), TOSCTL_BUILD_INFO)
    if info.get("tos_revision") != ctl.get("tos_revision"):
        raise lib.TestnetError("BUILD-INFO and TOSCTL-BUILD-INFO name different commits")
    return {
        "format": REFERENCE_FORMAT,
        "tos_revision": info.get("tos_revision"),
        "ubuntu": ubuntu_release(info),
        "build_os": info.get("build_os"),
        "sha256sums": parse_sums(sums.decode()),
        "tosctl_sha256": ctl.get("sha256"),
    }


def reply_text(node: str, digest: str, problems: list[Problem], reply_by: str, final: bool) -> str:
    what = "final bundle" if final else "bundle"
    lines = [
        "Hello,",
        "",
        f"your {what} for {node} (sha256 {digest}) was checked and is not accepted yet:",
        "",
    ]
    for p in problems:
        lines.append(f" - {p.text}")
        lines.append(f"   Fix: {p.fix}")
    command = "testnet-operator.py bundle --final" if final else "testnet-operator.py bundle"
    suffix = "-final" if final else ""
    lines += [
        "",
        f"Please fix the items above, run {command} again and send the new "
        f"bundle-{node}{suffix}.tar with its sha256 before {reply_by}.",
        "Never send a mnemonic, seed, private key, vault file or password: the bundle needs none.",
    ]
    return "\n".join(lines) + "\n"


def missing_reply(node: str, reply_by: str, final: bool) -> str:
    what = "final bundle (testnet-operator.py bundle --final)" if final else "bundle"
    return (
        f"Hello,\n\nwe have not received the {what} for {node} yet. Please send "
        f"bundle-{node}{'-final' if final else ''}.tar and its sha256 before {reply_by}, "
        "or tell us if you are withdrawing so the seat can be offered to the waiting list.\n"
    )


def check_preparation_bundle(
    node: str,
    files: dict[str, bytes],
    seat: dict | None,
    profile: dict,
    code: lib.Cell,
    tos_commit: str,
    waivers: dict,
    published_release: PublishedRelease | None = None,
) -> tuple[list[Problem], dict]:
    """The per-bundle checks of a December 3 bundle. Returns problems and the parsed facts."""
    problems: list[Problem] = []
    facts: dict = {}
    meta = json.loads(files[MANIFEST])
    if meta.get("node") != node:
        problems.append(
            Problem(
                "node",
                f"the bundle names node {meta.get('node')!r}, but it was filed for {node}",
                "Run testnet-operator.py bundle with --name set to the node name in your seat "
                "notification.",
            )
        )
    if seat is None or seat.get("status") not in ("seated", "standby"):
        problems.append(
            Problem("seat", f"{node} is not a seated node in the coordinator's roster", FIX_SEAT)
        )
        return problems, facts
    standby = seat.get("status") == "standby"
    facts["kind"] = "standby" if standby else "seat"
    try:
        report = json.loads(files[PREFLIGHT])
    except ValueError:
        report = None
    for text in preflight_problems(report, node, profile, exact_floor=False, standby=standby):
        problems.append(Problem("preflight", text, FIX_PREFLIGHT))
    mode = seat.get("public_ipv4")
    if mode not in ("yes", "no", "forwarding", "unknown"):
        problems.append(
            Problem(
                "application",
                "the roster lacks the filed application's public_ipv4 answer",
                "Coordinator: regenerate intake-apply from the filed application packages with "
                "this tos-ops revision and use its roster; do not infer the answer from the bundle.",
            )
        )
    elif mode == "forwarding":
        results = report.get("results") if isinstance(report, dict) else None
        for port in (30001, 31001):
            check = f"udp:{port}"
            lines = (
                [r for r in results if isinstance(r, dict) and r.get("check") == check]
                if isinstance(results, list)
                else []
            )
            if len(lines) != 1 or lines[0].get("status") != "PASS":
                problems.append(
                    Problem(
                        "udp",
                        f"forwarding application requires exactly one {check} PASS result",
                        forwarding_instructions(node, standby),
                    )
                )
    recorded = waivers.get(node, {})
    if isinstance(report, dict) and (report.get("waive") or {}) != recorded:
        problems.append(
            Problem(
                "preflight",
                f"the preflight report claims waivers {report.get('waive')}, but the coordinator "
                f"recorded {recorded or 'none'}",
                "Run the preflight with exactly the --waive the coordinator gave you (or none).",
            )
        )
    for text in clock_problems(files[CLOCK].decode("utf-8", "replace")):
        problems.append(Problem("clock", text, FIX_CLOCK))
    try:
        info = parse_info(files[BUILD_INFO].decode(), BUILD_INFO)
        ctl = parse_info(files[TOSCTL_BUILD_INFO].decode(), TOSCTL_BUILD_INFO)
        sums = parse_sums(files[SUMS].decode())
        ubuntu = ubuntu_release(info)
        # Only a completely parsed build enters the facts, all at once: the checksum
        # comparison never sees half of one.
        facts.update(sums=sums, tosctl_sha256=ctl.get("sha256"), ubuntu=ubuntu)
        # BUILD-INFO is the operator's file: its Ubuntu release must be the one the
        # preflight found on the host, so a bundle cannot pick its own reference.
        results = report.get("results") if isinstance(report, dict) else None
        os_seen = [
            r["detail"]
            for r in (results if isinstance(results, list) else [])
            if isinstance(r, dict) and r.get("check") == "os"
        ]
        if published_release is None and not any(
            re.search(rf"\b{re.escape(ubuntu)}\b", str(d)) for d in os_seen
        ):
            problems.append(
                Problem(
                    "build",
                    f"{BUILD_INFO} says Ubuntu {ubuntu}, but the preflight's os check "
                    f"found {os_seen[0] if os_seen else 'nothing'}",
                    FIX_BUILD,
                )
            )
        if published_release is not None:
            published_sums = published_release.sums
            differ = sorted(n for n in sums.keys() | published_sums.keys()
                            if sums.get(n) != published_sums.get(n))
            if ctl.get("sha256") != published_sums.get("tosctl") and "tosctl" not in differ:
                differ.append("tosctl")
            build_digest = published_sums["BUILD-INFO"]
            if hashlib.sha256(files[BUILD_INFO]).hexdigest() != build_digest:
                differ.append("bundled BUILD-INFO")
            if differ:
                problems.append(Problem(
                    "checksums", f"differs from the signed validator release: {', '.join(differ)}",
                    "Verify and install the announced validator release, then regenerate the bundle.",
                ))
            elif files[SUMS] != published_release.manifest:
                problems.append(Problem(
                    "checksums", "the bundle must carry the exact signed SHA256SUMS", FIX_REBUNDLE,
                ))
            if problem := installed_binary_problem(meta.get("installed_binaries"), published_release):
                problems.append(Problem(
                    "installed-binaries", problem,
                    "Install the signed validator release and regenerate the bundle.",
                ))
            if not release_preflight_matches(report, published_release):
                problems.append(Problem(
                    "preflight", "preflight does not identify the signed validator release",
                    "Run preflight with the announced release, signature and ceremony keyring.",
                ))
        for what, value in ((BUILD_INFO, info), (TOSCTL_BUILD_INFO, ctl)):
            if value.get("tos_revision") != tos_commit:
                problems.append(
                    Problem(
                        "build",
                        f"{what} names commit {value.get('tos_revision')}, not the pinned "
                        f"{tos_commit}",
                        f"Build the pinned tos commit {tos_commit} (OPERATOR.md section 3).",
                    )
                )
    except lib.TestnetError as exc:
        problems.append(Problem("build", str(exc), FIX_BUILD))
    try:
        wallet = parse_wallet_line(files[WALLET], node)
        record = lib.check_operator_record(json.loads(files[RECORD]))
        pool_doc = json.loads(files[POOL])
        owner = masterchain(seat["pool_owner"], "the roster's pool owner")
        expected = pool_address(code, owner, wallet)
        facts.update(
            wallet=wallet, record=record, pool=expected, owner=owner, label=seat["operator_label"]
        )
        if record["operator"] != seat["operator_label"]:
            problems.append(
                Problem(
                    "record",
                    f"record.json names operator label {record['operator']!r}, not "
                    f"{seat['operator_label']!r} from your seat notification",
                    "Run testnet-operator.py bundle with --operator-label set to the label in "
                    "your seat notification.",
                )
            )
        if f"-1:{record['validator_id']}" != expected or pool_doc.get("pool") != expected:
            problems.append(
                Problem(
                    "pool",
                    f"the pool in record.json (-1:{record['validator_id']}) is not the pool of "
                    f"your pool owner {owner} and operator wallet {wallet}, which is {expected}",
                    FIX_POOL,
                )
            )
        if isinstance(report, dict) and record["address"].rpartition(":")[0] != report.get(
            "public_ip"
        ):
            problems.append(
                Problem(
                    "record",
                    f"record.json announces {record['address']}, but the preflight ran for "
                    f"{report.get('public_ip')}",
                    "Use the same public IPv4 for the preflight and the bundle.",
                )
            )
    except (lib.TestnetError, ValueError, KeyError) as exc:
        problems.append(
            Problem("record", f"record.json or the wallet address: {exc}", FIX_REBUNDLE)
        )
    return problems, facts


def checksum_problems(entries: list[dict], references: list[dict], tos_commit: str) -> None:
    """Compare every bundle's checksums with the reference build of its Ubuntu release.

    A release without a team reference is compared among its bundles: they must all
    agree, and the status notes that no team reference was available.
    """
    by_release = {}
    for ref in references:
        if ref["tos_revision"] != tos_commit:
            raise lib.TestnetError(
                f"the reference build for Ubuntu {ref['ubuntu']} is of {ref['tos_revision']}, "
                f"not the pinned {tos_commit}"
            )
        if ref["ubuntu"] in by_release:
            raise lib.TestnetError(f"two reference builds for Ubuntu {ref['ubuntu']}")
        by_release[ref["ubuntu"]] = ref
    peers: dict[str, list[dict]] = {}
    for entry in entries:
        facts = entry["facts"]
        if not all(k in facts for k in ("sums", "tosctl_sha256", "ubuntu")):
            # Its build files did not parse; that is already this bundle's problem.
            continue
        ref = by_release.get(facts["ubuntu"])
        if ref is None:
            peers.setdefault(facts["ubuntu"], []).append(entry)
            continue
        differ = sorted(
            n
            for n in set(ref["sha256sums"]) | set(facts["sums"])
            if ref["sha256sums"].get(n) != facts["sums"].get(n)
        )
        if facts["tosctl_sha256"] != ref["tosctl_sha256"]:
            differ.append("tosctl")
        if differ:
            entry["problems"].append(
                Problem(
                    "checksums",
                    f"checksums differ from the team's Ubuntu {facts['ubuntu']} reference build "
                    f"for: {', '.join(differ)}",
                    FIX_BUILD,
                )
            )
        else:
            entry["notes"].append(f"checksums equal the team's Ubuntu {facts['ubuntu']} reference")
    for release, group in sorted(peers.items()):
        shapes = {
            json.dumps([e["facts"]["sums"], e["facts"]["tosctl_sha256"]], sort_keys=True)
            for e in group
        }
        for entry in group:
            if len(group) == 1:
                entry["unverified"] = True
                entry["notes"].append(
                    f"unverified: no team reference for Ubuntu {release} and no other Ubuntu "
                    f"{release} bundle to compare with; add a reference build (`reference`) "
                    "and run the intake again"
                )
            elif len(shapes) > 1:
                entry["problems"].append(
                    Problem(
                        "checksums",
                        f"no team reference exists for Ubuntu {release}, and the {len(group)} "
                        f"Ubuntu {release} builds received do not agree with each other",
                        FIX_BUILD,
                    )
                )
            else:
                entry["notes"].append(
                    f"no team reference for Ubuntu {release}: compared with {len(group) - 1} "
                    f"other Ubuntu {release} build(s), equal"
                )


DUPLICATE_FIELDS = (
    ("operator wallet", lambda f: f.get("wallet")),
    ("pool", lambda f: f.get("pool")),
    ("ADNL id", lambda f: (f.get("record") or {}).get("adnl_id")),
    ("consensus key", lambda f: (f.get("record") or {}).get("key_id")),
    ("public IPv4", lambda f: ((f.get("record") or {}).get("address") or "").rpartition(":")[0]),
)


def duplicate_problems(entries: list[dict]) -> None:
    for label, read in DUPLICATE_FIELDS:
        seen: dict[str, list[dict]] = {}
        for entry in entries:
            value = read(entry["facts"])
            if value:
                seen.setdefault(value, []).append(entry)
        for value, group in seen.items():
            if len(group) < 2:
                continue
            for entry in group:
                others = sorted(e["node"] for e in group if e is not entry)
                entry["problems"].append(
                    Problem(
                        "duplicate",
                        f"your {label} {value} is also in the bundle of {', '.join(others)}",
                        FIX_DUPLICATE,
                    )
                )


def check_final_bundle(
    node: str, files: dict[str, bytes], accepted: dict | None, expect: dict
) -> list[Problem]:
    problems: list[Problem] = []
    if accepted is None:
        return [
            Problem(
                "seat",
                f"{node} has no accepted December 3 bundle, so it is not a registered validator",
                FIX_SEAT,
            )
        ]
    meta = json.loads(files[MANIFEST])
    if meta.get("node") != node:
        problems.append(
            Problem("node", f"the bundle names node {meta.get('node')!r}", FIX_REBUNDLE)
        )
    try:
        wallet = parse_wallet_line(files[WALLET], node)
        if wallet != accepted["wallet"]:
            problems.append(
                Problem(
                    "wallet",
                    f"the operator wallet {wallet} is not the registered {accepted['wallet']}",
                    "Run the final bundle on the same host and wallet you registered.",
                )
            )
        final = json.loads(files[FINAL])
    except (lib.TestnetError, ValueError) as exc:
        return problems + [Problem("final", str(exc), FIX_REBUNDLE)]
    step9 = "Follow packet section 3.5, step 7, then run testnet-operator.py bundle --final again."
    if final.get("ops_revision") != expect["final"]:
        problems.append(
            Problem(
                "revision",
                f"your tos-ops checkout is at {final.get('ops_revision')}, not the final "
                f"ceremony revision {expect['final']}",
                step9,
            )
        )
    if final.get("preparation_revision") != expect["preparation"]:
        problems.append(
            Problem(
                "revision",
                f"the bundle compared with preparation revision "
                f"{final.get('preparation_revision')}, not {expect['preparation']}",
                step9,
            )
        )
    for text in final_change_problems(list(final.get("changed_files") or [])):
        problems.append(Problem("revision", text, step9))
    if final.get("profile_sha256") != expect["profile_sha256"]:
        problems.append(
            Problem(
                "profile",
                f"your installed profile.json has SHA-256 {final.get('profile_sha256')}, not the "
                f"announced {expect['profile_sha256']}",
                step9,
            )
        )
    if final.get("global_config_sha256") != expect["global_config_sha256"]:
        problems.append(
            Problem(
                "global-config",
                f"your global-config.json has SHA-256 {final.get('global_config_sha256')}, not "
                f"the announced {expect['global_config_sha256']}",
                "Do not activate. Download the genesis archive again, compare the SHA-256 from "
                "both channels (packet section 3.3) and run the final bundle again.",
            )
        )
    return problems


def check_one_bundle(
    entry, data, final, roster, profile, code, tos_commit, waivers, final_expect, accepted_before,
    published_release=None,
) -> None:
    kind, files = unpack(data)
    expected_kind = KIND_FINAL if final else KIND_PREPARATION
    if kind != expected_kind:
        entry["problems"].append(
            Problem("bundle", f"this is a {kind} bundle, not a {expected_kind} one", FIX_REBUNDLE)
        )
        return
    node = entry["node"]
    if final:
        accepted = (accepted_before or {}).get(node)
        entry["problems"] += check_final_bundle(node, files, accepted, final_expect)
    else:
        problems, facts = check_preparation_bundle(
            node, files, roster.get(node), profile, code, tos_commit, waivers, published_release
        )
        entry["problems"] += problems
        entry["facts"] = facts


def run_intake(
    bundle_dir: Path,
    roster: dict[str, dict],
    profile: dict,
    code: lib.Cell,
    tos_commit: str,
    references: list[dict],
    waivers: dict,
    reply_by: str,
    final_expect: dict | None = None,
    accepted_before: dict | None = None,
    *,
    published_release: PublishedRelease | None = None,
) -> dict:
    """Check every bundle in bundle_dir; returns the status of every seat and every bundle."""
    final = final_expect is not None
    entries: list[dict] = []
    for path in sorted(Path(bundle_dir).iterdir()):
        if path.is_dir() or not path.name.endswith(".tar"):
            continue
        named = BUNDLE_NAME.fullmatch(path.name)
        if not named or bool(named.group(2)) != final:
            raise lib.TestnetError(
                f"{path.name}: file each received bundle as bundle-<node>"
                f"{'-final' if final else ''}.tar, named after the seat that sent it"
            )
        node = named.group(1)
        entry = {
            "node": node,
            "file": path.name,
            "sha256": None,
            "problems": [],
            "notes": [],
            "facts": {},
        }
        entries.append(entry)
        if path.stat().st_size > MAX_BUNDLE_BYTES:
            entry["problems"].append(
                Problem("bundle", f"{path.name} is above {MAX_BUNDLE_BYTES} bytes", FIX_REBUNDLE)
            )
            continue
        data = path.read_bytes()
        entry["sha256"] = hashlib.sha256(data).hexdigest()
        try:
            check_one_bundle(
                entry,
                data,
                final,
                roster,
                profile,
                code,
                tos_commit,
                waivers,
                final_expect,
                accepted_before,
                published_release,
            )
        except BundleRefused as exc:
            private = "private" in str(exc) or "seed" in str(exc) or "secret" in str(exc)
            entry["problems"].append(
                Problem(
                    "private" if private else "bundle",
                    str(exc),
                    FIX_PRIVATE if private else FIX_REBUNDLE,
                )
            )
        except (
            lib.TestnetError,
            ValueError,
            TypeError,
            AttributeError,
            KeyError,
            RecursionError,
        ) as exc:
            # One malformed bundle is refused by name; the others are still checked.
            entry["problems"].append(
                Problem(
                    "bundle",
                    f"{path.name} could not be read ({type(exc).__name__}: {str(exc)[:200]})",
                    FIX_REBUNDLE,
                )
            )
            entry["facts"] = {}
    if not final:
        if published_release is None:
            checksum_problems(entries, references, tos_commit)
        duplicate_problems(entries)
    received = {e["node"] for e in entries}
    expected_nodes = (
        sorted(accepted_before or {})
        if final
        else sorted(n for n, s in roster.items() if s.get("status") in ("seated", "standby"))
    )
    rows = []
    for entry in entries:
        if entry["problems"]:
            status = "failed"
        elif entry.get("unverified"):
            # Nothing the operator can fix: the coordinator needs a reference or a peer.
            status = "unverified"
        else:
            status = "accepted"
        reply = (
            reply_text(entry["node"], entry["sha256"], entry["problems"], reply_by, final)
            if entry["problems"]
            else None
        )
        rows.append(
            {
                "node": entry["node"],
                "status": status,
                "file": entry["file"],
                "sha256": entry["sha256"],
                "problems": [p.as_dict() for p in entry["problems"]],
                "notes": entry["notes"],
                "reply": reply,
                "facts": entry["facts"],
            }
        )
    for node in expected_nodes:
        if node not in received:
            rows.append(
                {
                    "node": node,
                    "status": "missing",
                    "file": None,
                    "sha256": None,
                    "problems": [],
                    "notes": [],
                    "reply": missing_reply(node, reply_by, final),
                    "facts": {},
                }
            )
    rows.sort(key=lambda r: r["node"])
    return {"kind": KIND_FINAL if final else KIND_PREPARATION, "rows": rows}


def status_markdown(result: dict) -> str:
    lines = [
        f"# Bundle intake ({result['kind']})",
        "",
        "| node | status | problems | notes |",
        "| --- | --- | --- | --- |",
    ]
    for row in result["rows"]:
        problems = "<br>".join(f"{p['check']}: {p['problem']}" for p in row["problems"])
        notes = "<br>".join(row["notes"])
        lines.append(f"| {row['node']} | {row['status']} | {problems} | {notes} |")
    states = ("accepted", "unverified", "failed", "missing")
    counts = {s: sum(r["status"] == s for r in result["rows"]) for s in states}
    lines += ["", ", ".join(f"{counts[s]} {s}" for s in states)]
    return "\n".join(lines) + "\n"
