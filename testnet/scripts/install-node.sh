#!/usr/bin/env bash
# Install and bring up one public testnet node on this host. Run as root.
#
#   install-node.sh prepare  --role validator|fullnode|dht --public-ip IP [--release DIR --rev COMMIT]
#   install-node.sh prepare  --role rpc [--release DIR --rev COMMIT]
#   install-node.sh activate --role validator|fullnode|rpc|dht --global-config FILE --sha256 HEX
#                            [--genesis DIR [--genesis-ceremony]] [--validator-id HEX] [--no-start]
#                            [--cache-bytes N --memory-max SIZE [--memory-high SIZE]]   (validator only)
#                            [--standby [--replace-standby-drop-in OLD_SHA256]]   (validator only)
#   install-node.sh binaries --role validator|fullnode|rpc|dht --release DIR --rev COMMIT
#   install-node.sh needrestart [--check]
#
# needrestart is the one step for a host whose node is running. It installs
# /etc/needrestart/conf.d/50-tos-jobs.conf, which keeps Ubuntu's needrestart
# from restarting tos- services after a package update; prepare and binaries
# install the same file, so only a host prepared before that needs it. It
# writes that one file, restarts nothing and takes no --role. --check writes
# nothing and needs no root: exit status 0 when the policy protects every tos-
# service, 1 when it does not or when that cannot be told. Both read the
# literal restart rules in needrestart.conf and conf.d/*.conf as text and run
# none of it, so a rule elsewhere that restarts a tos- service is reported,
# and the step fails rather than claim protection.
#
# --standby (activate --role validator): a standby host (network/profile.json
# elections.standby_note). It also serves a public lite server on 30003/tcp
# (testnet-operator.py configure --liteserver) and keeps the archive for the
# whole test: the drop-in tos-testnet-validator.service.d/60-standby.conf runs
# the unit's own command with --archive-ttl set to the profile's
# retention.standby archive_ttl (2592000 s).
# A standby elected into the set keeps both; nothing is reinstalled.
# The drop-in is a snapshot of the unit's command: after a unit-template change
# the operator stops the unit and reruns activate --standby with
# --replace-standby-drop-in <SHA-256 of the existing drop-in> (never silent).
#
# Validator resources (activate --role validator only; for a host below the
# profile's memory floor, under a recorded preflight waiver): --cache-bytes N
# lowers both RocksDB caches (CellDb and the shared block cache; 64 MiB up to
# the 1 GiB cap) and --memory-max/--memory-high set the unit's cgroup limits
# (SIZE is bytes or a K/M/G suffix, 1024-based). Each limit must leave at least
# 1 GiB beside the two caches, MemoryHigh must be below MemoryMax, and
# MemoryMax at most the host's MemTotal. They are written as the drop-in
# tos-testnet-validator.service.d/50-resources.conf and recorded in
# /etc/tos/validator-resources.json. Without these options no drop-in is
# written and the unit's 1 GiB defaults apply. A drop-in already there that the
# options do not reproduce exactly is refused, never replaced or ignored.
#
# The release DIR is what build-node-binaries.sh wrote on this host: each host
# compiles its own binaries from the pinned tos commit. --rev is that pinned
# commit; check-release.sh refuses a release built from any other.
#
# prepare, binaries and activate (every role but rpc) raise the kernel's UDP
# buffer ceilings net.core.rmem_max and wmem_max to at least 33554432 in
# /etc/sysctl.d/90-udp-buffer.conf, never lowering either; nothing is written
# when both are already at least that. See install_udp_buffers.
#
# prepare and binaries first run a preflight that writes nothing: it refuses
# while any node or rpc service on this host is active (validator, full node,
# DHT, wallet index, public RPC), verifies the release, and checks the
# accounts and paths. Only then does either step set the clock, add an
# account or install a file.
#
# prepare (before genesis for a genesis validator; any time for other roles):
#   installs release binaries verified against --rev and the release's SHA256SUMS,
#   creates the tos service account and the production layout
#   (/var/lib/tos/<role>, /var/log/tos/<role>), runs the engine's first start
#   with -I <public-ip>:<port> on a placeholder global config, and on a
#   validator generates the PQ consensus seed in place. The seed never leaves
#   this host; only `tos-pq-consensus-key show` output is printed.
#
# activate (after the coordinator publishes the global config):
#   installs the global config only if its SHA-256 matches the published one,
#   places the zero state and base state where the engine finds them (genesis
#   validators and early full nodes), binds the consensus key on a validator
#   to its staking account (--validator-id: the pool genesis names),
#   on a genesis validator (--genesis-ceremony) creates its signing ledger as
#   one that has never signed, starting at this zero state (the node signs
#   nothing without a signing ledger until a fence block, which a new chain
#   whose validators all wait cannot produce),
#   adds the console on 30002/tcp (on every address; the host firewall keeps it
#   closed) and a lite server on a full node, installs the
#   unit and starts it. On a full node it then gives the lite server's own
#   submissions check priority 1 over externals relayed from the network
#   (testnet-operator.py submission-priority).
#   --no-start (full node only) does all of that, enables the unit and does not
#   start it: the database stays a node that has never run, which is what
#   `tosctl node sync bootstrap` installs verified chain data into. Bootstrap
#   starts the unit itself. Starting it by hand instead makes the node sync from
#   genesis, after which bootstrap refuses it.
#
# The rpc role adds the standalone public-RPC services to a full node on the
# same host. Order: prepare --role fullnode (from an rpc release, so the
# services come from the same build), prepare --role rpc, activate --role
# fullnode, activate --role rpc. Both preparations precede the full node's
# activation, since prepare refuses while the full node runs (OPERATOR.md
# section 10).
#   prepare --role rpc   installs the release if given, refuses unless the
#                        services and the full node's binaries are installed,
#                        and creates the tos-rpc service account;
#   activate --role rpc  refuses unless the binaries are installed and the full
#                        node is activated with the same global config, writes
#                        /etc/tos/rpc-liteservers.json (the global config with
#                        the full node's own lite server on loopback as the one
#                        trusted liteserver), installs both units and starts
#                        tos-testnet-wallet-index, then tos-testnet-rpc.
# tos-rpc starts read-only; see OPERATOR.md for enabling submissions.
#
# Nothing here touches a wallet key.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
TESTNET="$(dirname "$HERE")"
PROFILE="$TESTNET/network/profile.json"
# TOS_INSTALL_PREFIX roots every host path under a directory, for the tests
# that run this script unprivileged on a fake host. A run whose effective uid
# is 0 refuses it. The uid comes from the absolute /usr/bin/id: bash takes an
# EUID passed in the environment as an ordinary variable, and a PATH tool can
# be replaced.
PREFIX=${TOS_INSTALL_PREFIX:-}
BIN=$PREFIX/usr/local/bin
ETC=$PREFIX/etc/tos
DB_ROOT=$PREFIX/var/lib/tos
LOG_ROOT=$PREFIX/var/log/tos
UNIT_DIR=$PREFIX/etc/systemd/system
NEEDRESTART_DIR=$PREFIX/etc/needrestart/conf.d
NEEDRESTART_CONF=$PREFIX/etc/needrestart/needrestart.conf
SYSCTL_DIR=$PREFIX/etc/sysctl.d
UDP_BUFFER_CONF=$SYSCTL_DIR/90-udp-buffer.conf
# The kernel ceiling on a socket's buffers (net.core.rmem_max and wmem_max).
# The node's QUIC server asks for 16 MiB receive and send buffers and ADNL
# enlarges its receive buffer, but Linux silently caps both at these limits
# (212,992 bytes by default), and a validator at the default drops inbound
# datagrams under load. OPERATOR.md section 2 step 5 sets the same value.
UDP_BUFFER_BYTES=33554432

die() { echo "install-node: $*" >&2; exit 1; }
if [ -n "$PREFIX" ] && [ "$(/usr/bin/id -u)" = 0 ]; then die "TOS_INSTALL_PREFIX is for unprivileged tests only; unset it"; fi
profile() { python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); [d:=d[k] for k in sys.argv[2:]]; print(d)' "$PROFILE" "$@"; }

# Keep needrestart from restarting tos- units after a package update (Ubuntu
# 24.04 restarts services automatically, also from unattended-upgrades): a node
# restart is announced maintenance. needrestart then lists them as deferred.
install_needrestart_override() {
  install -d -m 0755 -o root -g root "$NEEDRESTART_DIR"
  install -m 0644 -o root -g root "$TESTNET/needrestart/50-tos-jobs.conf" "$NEEDRESTART_DIR/50-tos-jobs.conf"
}

# Whether needrestart's restart rules protect the tos- services, decided from
# the text of its configuration without running any of it (the files are Perl,
# and a check must have no effect). Read: needrestart.conf, then every
# conf.d/*.conf in sorted order, as needrestart loads them.
#
# The reader accepts a small declarative subset and nothing else: every line
# that is not blank or a # comment must be, alone on its line, one of
#   $nrconf{override_rc}{qr(PATTERN)} = 0;          a rule (1 restarts, 0 defers)
#   $nrconf{override_rc} = { qr(PATTERN) => 0, ... };   the rule table, replaced
#   $nrconf{OTHER} = NUMBER or 'STRING';             another setting
#   $nrconf{OTHER} = [ qr(...), ... ];  or { ... };  another table
#   the distribution's loop that loads conf.d (needrestart.conf only)
# A PATTERN has balanced parentheses and no variable or code in it. Any other
# line (a condition, a variable, POD, a here-document, two statements on one
# line) makes the result "unverified": the reader cannot tell whether a rule
# written near it applies, so it never counts one as protection.
#
# needrestart takes the first rule whose pattern matches a unit, in no fixed
# order, so the services are protected only when
#   - a rule that matches every name starting with tos- defers, and
#   - every rule that restarts provably cannot match such a name (it is
#     anchored to a literal prefix that differs from tos-).
# Prints one line per problem and exits 1.
needrestart_policy() {
  python3 - "$NEEDRESTART_CONF" "$NEEDRESTART_DIR" <<'NEEDRESTART_POLICY'
import os
import re
import sys

main, conf_d = sys.argv[1], sys.argv[2]
PREFIX = "tos-"
# One qr(...) body: no bare parenthesis, groups one level deep.
PAT = r"((?:[^()]|\([^()]*\))*)"
ONE = re.compile(r"\$nrconf\{override_rc\}(?:->)?\{qr\(" + PAT + r"\)\}\s*=\s*([01])\s*;")
OPEN = re.compile(r"\$nrconf\{override_rc\}\s*=\s*\{")
ENTRY = re.compile(r"qr\(" + PAT + r"\)\s*=>\s*([01])\s*,?")
SCALAR = re.compile(r"\$nrconf\{(\w+)\}\s*=\s*(?:-?\d+|'[^'\\]*'|\"[\w ,./:-]*\")\s*;")
TABLE = re.compile(r"\$nrconf\{(\w+)\}\s*=\s*([\[{])")
ITEM = re.compile(r"qr(\(.*\)|#[^#]*#)(\s*=>\s*-?\d+)?\s*,?")
CODE = re.compile(r"[$@][\w{]|\(\?")  # interpolation, or an extended group
LITERAL = re.compile(r"\^([A-Za-z0-9_-]+)(.?)")
LOADER = [
    "if(-dq(/etc/needrestart/conf.d)){",
    "foreachmy$fn(sort</etc/needrestart/conf.d/*.conf>){",
    'printSTDERR"$LOGPREFeval$fn\\n"if($nrconf{verbosity}>1);',
    "evaldo{local(@ARGV,$/)=$fn;<>};",
    'die"Errorparsing$fn:$@"if($@);',
    "}",
    "}",
]


def anchored_literal(pattern):
    """The literal text every match must start with, or None when unknown."""
    if "|" in pattern:
        return None
    match = LITERAL.match(pattern)
    if not match:
        return None
    text, after = match.groups()
    if after in ("*", "?", "{"):  # the last character is optional
        text = text[:-1]
    return text or None


def covers_all(pattern):
    text = anchored_literal(pattern)
    return text is not None and pattern == "^" + text and PREFIX.startswith(text)


def cannot_match(pattern):
    text = anchored_literal(pattern)
    return text is not None and any(a != b for a, b in zip(text, PREFIX))


problems = []
rules = {}  # pattern -> (value, where)


def rule(match, where, line):
    if CODE.search(match[1]):
        problems.append(f"unverified {where}: the pattern is not plain text: {line[:80]}")
    else:
        rules[match[1]] = (match[2], where)


files = [main] if os.path.lexists(main) else []
if os.path.isdir(conf_d):
    files += sorted(os.path.join(conf_d, n) for n in os.listdir(conf_d) if n.endswith(".conf"))
for path in files:
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as handle:
            lines = handle.read().splitlines()
    except OSError as exc:
        problems.append(f"unverified {path}: cannot be read ({exc.strerror})")
        continue
    active = [(n, raw.strip()) for n, raw in enumerate(lines, 1)]
    active = [(n, line) for n, line in active if line and not line.startswith("#")]
    block = None  # None, "rules", or the bracket that closes another table
    at = 0
    while at < len(active):
        number, line = active[at]
        where = f"{path}:{number}"
        at += 1
        if block == "rules":
            if line == "};":
                block = None
            elif m := ENTRY.fullmatch(line):
                rule(m, where, line)
            else:
                problems.append(f"unverified {where}: not one literal rule: {line[:80]}")
        elif block:
            if line == block + ";":
                block = None
            elif not ITEM.fullmatch(line) or "nrconf" in line:
                problems.append(f"unverified {where}: not a plain table entry: {line[:80]}")
        elif m := ONE.fullmatch(line):
            rule(m, where, line)
        elif OPEN.fullmatch(line):
            rules, block = {}, "rules"
        elif (m := TABLE.fullmatch(line)) and m[1] != "override_rc":
            block = "]" if m[2] == "[" else "}"
        elif (m := SCALAR.fullmatch(line)) and m[1] != "override_rc":
            pass
        elif path == main and ["".join(x.split()) for _, x in active[at - 1 : at - 1 + len(LOADER)]] == LOADER:
            at += len(LOADER) - 1
        else:
            problems.append(f"unverified {where}: not a line this check can read: {line[:80]}")
    if block:
        problems.append(f"unverified {path}: a table is not closed")

if not any(value == "0" and covers_all(pattern) for pattern, (value, _) in rules.items()):
    problems.append(f"unprotected: no rule defers every service whose name starts with {PREFIX}")
for pattern, (value, where) in sorted(rules.items()):
    if value != "0" and not cannot_match(pattern):
        problems.append(f"conflict {where}: the rule {pattern} restarts and can match a {PREFIX} service")
for problem in problems:
    print(problem)
sys.exit(1 if problems else 0)
NEEDRESTART_POLICY
}

# The step for a running host: no role, no service check, one file.
needrestart_step() {
  local check="" report status
  case "${1-}" in
    "") ;;
    --check) check=1; shift ;;
    *) die "unknown option $1 (needrestart takes only --check)" ;;
  esac
  [ $# -eq 0 ] || die "unknown option $1 (needrestart takes only --check)"
  status=0; report=$(needrestart_policy) || status=$?
  if [ "$status" = 0 ]; then
    echo "needrestart override: in effect: a rule defers every tos- service and no restart rule can match one"
    echo "  read as text, not run: $NEEDRESTART_CONF and $NEEDRESTART_DIR/*.conf; every line in them is a plain setting"
    return 0
  fi
  if [ -n "$check" ]; then
    echo "needrestart override: NOT in effect ($NEEDRESTART_DIR); a package update can restart tos- services:" >&2
    printf '%s\n' "$report" | head -20 | while IFS= read -r line; do echo "  $line" >&2; done
    echo "Install it: sudo $0 needrestart" >&2
    return 1
  fi
  [ "$(id -u)" = 0 ] || die "run as root"
  # The file this script owns is put back as shipped; no other file is touched.
  install_needrestart_override
  status=0; report=$(needrestart_policy) || status=$?
  if [ "$status" != 0 ]; then
    echo "install-node: $NEEDRESTART_DIR/50-tos-jobs.conf is installed, but tos- services are still not protected:" >&2
    printf '%s\n' "$report" | head -20 | while IFS= read -r line; do echo "  $line" >&2; done
    die "another file changes the rules; correct the lines named above and run this step again"
  fi
  echo "needrestart override: installed ($NEEDRESTART_DIR/50-tos-jobs.conf) and in effect; nothing was restarted"
}

[ $# -ge 1 ] || die "usage: install-node.sh prepare|activate|binaries --role ROLE ... | needrestart [--check]"
if [ "$1" = needrestart ]; then shift; needrestart_step "$@"; exit $?; fi
[ "$(id -u)" = 0 ] || die "run as root"
STEP=$1; shift
ROLE="" PUBLIC_IP="" RELEASE="" REV="" GLOBAL_CONFIG="" SHA256="" GENESIS="" VALIDATOR_ID="" NO_START="" CEREMONY=""
CACHE_BYTES="" MEMORY_MAX="" MEMORY_HIGH="" STANDBY="" REPLACE_STANDBY=""
while [ $# -gt 0 ]; do
  case "$1" in
    --standby) STANDBY=1; shift ;;
    --replace-standby-drop-in) REPLACE_STANDBY=${2-}; shift 2 ;;
    --cache-bytes) CACHE_BYTES=${2-}; shift 2 ;;
    --memory-max) MEMORY_MAX=${2-}; shift 2 ;;
    --memory-high) MEMORY_HIGH=${2-}; shift 2 ;;
    --role) ROLE=$2; shift 2 ;;
    --public-ip) PUBLIC_IP=$2; shift 2 ;;
    --release) RELEASE=$2; shift 2 ;;
    --rev) REV=$2; shift 2 ;;
    --global-config) GLOBAL_CONFIG=$2; shift 2 ;;
    --sha256) SHA256=$2; shift 2 ;;
    --genesis) GENESIS=$2; shift 2 ;;
    --validator-id) VALIDATOR_ID=$2; shift 2 ;;
    --no-start) NO_START=1; shift ;;
    --genesis-ceremony) CEREMONY=1; shift ;;
    *) die "unknown option $1" ;;
  esac
done
case "$ROLE" in validator|fullnode|rpc|dht) ;; *) die "--role must be validator, fullnode, rpc or dht" ;; esac
[ -z "$NO_START" ] || [ "$STEP" = activate ] || die "--no-start applies only to activate"
if [ -n "$STANDBY" ]; then
  [ "$STEP" = activate ] && [ "$ROLE" = validator ] || die "--standby applies only to activate --role validator"
  [ -z "$CEREMONY" ] || die "--standby is never a genesis validator (--genesis-ceremony)"
fi
if [ -n "$REPLACE_STANDBY" ]; then
  [ -n "$STANDBY" ] || die "--replace-standby-drop-in applies only with activate --role validator --standby"
  [[ "$REPLACE_STANDBY" =~ ^[0-9a-f]{64}$ ]] || die "--replace-standby-drop-in takes the existing drop-in's SHA-256 (64 hex digits)"
fi
if [ -n "$CEREMONY" ]; then
  [ "$STEP" = activate ] && [ "$ROLE" = validator ] || die "--genesis-ceremony applies only to activate --role validator"
  [ -n "$GENESIS" ] || die "--genesis-ceremony needs --genesis: the ledger starts at that zero state"
fi
RESOURCES=""
if [ -n "$CACHE_BYTES$MEMORY_MAX$MEMORY_HIGH" ]; then
  [ "$STEP" = activate ] && [ "$ROLE" = validator ] \
    || die "--cache-bytes, --memory-max and --memory-high apply only to activate --role validator"
  [ -n "$CACHE_BYTES" ] && [ -n "$MEMORY_MAX" ] || die "--cache-bytes and --memory-max are required together"
  RESOURCES=1
fi
DB="$DB_ROOT/$ROLE"
LOG="$LOG_ROOT/$ROLE"
UNIT="tos-testnet-$ROLE.service"
# The rpc role's services read the co-hosted full node; they own no node DB.
SOURCE_DB="$DB_ROOT/fullnode"
RPC_UNITS=(tos-testnet-wallet-index.service tos-testnet-rpc.service)
# Every unit that runs an installed binary. prepare and binaries refuse while
# any of them is active: a running process keeps the old file open, and its
# next restart would pick up whatever was installed meanwhile.
NODE_UNITS=(tos-testnet-validator tos-testnet-fullnode tos-testnet-dht tos-testnet-wallet-index tos-testnet-rpc)
as_tos() { (cd / && runuser -u tos -- env TOS_BIN="$BIN" "$@"); }
has_console() {
  python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get("control") else 1)' "$DB/config.json"
}

ALL_BINARIES=(validator-engine validator-engine-console dht-server lite-client generate-random-id tos-pq-consensus-key
  tos-rpc tos-wallet-index)
role_binaries() {
  case "$ROLE" in
    dht) echo dht-server generate-random-id ;;
    # The full node's binaries too: the index must run the source node's version.
    rpc) echo validator-engine validator-engine-console lite-client generate-random-id tos-pq-consensus-key \
      tos-rpc tos-wallet-index ;;
    *) echo validator-engine validator-engine-console lite-client generate-random-id tos-pq-consensus-key ;;
  esac
}
require_role_binaries() {
  local name
  for name in $(role_binaries); do
    [ -x "$BIN/$name" ] || die "$BIN/$name is missing; pass --release DIR (for --role $ROLE, a release built with --role $ROLE)"
  done
}

verify_release() {
  local dir=$1
  [ -n "$REV" ] || die "--rev COMMIT is required with --release"
  # shellcheck disable=SC2046 # one word per binary
  bash "$HERE/check-release.sh" "$dir" "$REV" $(role_binaries) || die "release $dir refused"
}

# Run only after preflight verified the release.
install_release() {
  local dir=$1 name
  # Install every binary the release carries, so a host running two roles
  # (a validator and a DHT node) keeps them from one build.
  for name in "${ALL_BINARIES[@]}"; do
    if [ -f "$dir/$name" ]; then
      install -m 0755 -o root -g root "$dir/$name" "$BIN/$name"
    fi
  done
  [ -f "$dir/BUILD-INFO" ] && install -D -m 0644 "$dir/BUILD-INFO" "$ETC/BUILD-INFO"
  return 0
}

tos_can_read_bundle() {
  # The service account runs these scripts; a checkout under a private home is unreadable to it.
  runuser -u tos -- test -r "$HERE/testnet_lib.py" \
    || die "the tos account cannot read $HERE; copy testnet/ to a root-owned, world-readable path such as /opt/tos-testnet"
}

# The checks of prepare and binaries, before either writes anything (no clock
# setup, no account, no install). It changes nothing itself.
preflight() {
  local unit
  for unit in "${NODE_UNITS[@]}"; do
    if systemctl is-active --quiet "$unit"; then die "$unit is running; stop it first"; fi
  done
  if [ "$STEP" = binaries ]; then
    [ -n "$RELEASE" ] || die "--release DIR is required"
  elif [ "$ROLE" = rpc ]; then
    id tos >/dev/null 2>&1 || die "the tos account is missing; prepare the full node first (--role fullnode)"
  else
    [ -n "$PUBLIC_IP" ] || die "--public-ip is required"
    [ -e "$DB/config.json" ] && die "$DB/config.json exists: this node was already prepared"
    # Before the account exists this is checked again right after creating it.
    if id tos >/dev/null 2>&1; then tos_can_read_bundle; fi
  fi
  if [ -n "$RELEASE" ]; then
    verify_release "$RELEASE"
  else
    require_role_binaries
  fi
}

# Raise the UDP buffer ceilings to UDP_BUFFER_BYTES, persistently, never
# lowering either: each limit is written as the larger of its current value and
# UDP_BUFFER_BYTES. Limits already at or above it are left alone, whatever file
# set them. A 90-udp-buffer.conf other than this installer's (the standard one
# of OPERATOR.md section 2 step 5, or the one it would write now) under a low
# limit is refused, never overwritten. A socket keeps the buffer it was created
# with: the node's next start uses the new ceiling.
install_udp_buffers() {
  [ "$ROLE" != rpc ] || return 0
  local want="$UDP_BUFFER_BYTES" rmem wmem low="" key have text standard tmp
  rmem=$(sysctl -n net.core.rmem_max) || die "cannot read net.core.rmem_max"
  wmem=$(sysctl -n net.core.wmem_max) || die "cannot read net.core.wmem_max"
  [[ "$rmem" =~ ^[0-9]+$ ]] || die "net.core.rmem_max reads '$rmem', not a number"
  [[ "$wmem" =~ ^[0-9]+$ ]] || die "net.core.wmem_max reads '$wmem', not a number"
  [ "$rmem" -ge "$want" ] || low=1
  [ "$wmem" -ge "$want" ] || low=1
  if [ -z "$low" ]; then
    echo "udp buffers: net.core.rmem_max and wmem_max are already at least $want"
    return 0
  fi
  local rmem_to=$(( rmem > want ? rmem : want )) wmem_to=$(( wmem > want ? wmem : want ))
  text=$(printf 'net.core.rmem_max = %s\nnet.core.wmem_max = %s' "$rmem_to" "$wmem_to")
  standard=$(printf 'net.core.rmem_max = %s\nnet.core.wmem_max = %s' "$want" "$want")
  if [ -e "$UDP_BUFFER_CONF" ]; then
    have=$(cat "$UDP_BUFFER_CONF")
    if [ "$have" != "$text" ] && [ "$have" != "$standard" ]; then
      die "$UDP_BUFFER_CONF exists with other content and a UDP buffer limit is below $want; set them deliberately (OPERATOR.md section 2 step 5)"
    fi
  fi
  install -d -m 0755 -o root -g root "$SYSCTL_DIR"
  tmp=$(mktemp)
  printf '%s\n' "$text" > "$tmp"
  install -m 0644 -o root -g root "$tmp" "$UDP_BUFFER_CONF"
  rm -f "$tmp"
  sysctl -q -p "$UDP_BUFFER_CONF" || die "sysctl could not apply $UDP_BUFFER_CONF"
  for key in net.core.rmem_max:$rmem_to net.core.wmem_max:$wmem_to; do
    have=$(sysctl -n "${key%%:*}") || die "cannot read ${key%%:*}"
    [ "$have" -ge "${key##*:}" ] || die "${key%%:*} is $have after applying $UDP_BUFFER_CONF, below ${key##*:}"
  done
  echo "udp buffers: net.core.rmem_max $rmem -> $rmem_to, wmem_max $wmem -> $wmem_to ($UDP_BUFFER_CONF); a running node keeps its old buffers until it restarts"
}

# Replace the installed binaries with another verified release.
binaries() {
  install_release "$RELEASE"
  install_needrestart_override
  install_udp_buffers
  "$BIN/$(role_binaries | cut -d' ' -f1)" -V | head -1
}

prepare_rpc() {
  if [ -n "$RELEASE" ]; then install_release "$RELEASE"; fi
  require_role_binaries
  install_needrestart_override
  id tos-rpc >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /nonexistent \
    --shell /usr/sbin/nologin tos-rpc
  echo "next: activate the full node (--role fullnode), then activate --role rpc"
}

prepare() {
  if [ "$ROLE" = rpc ]; then prepare_rpc; return; fi
  # Before anything that can run APT: setup-time.sh may install ntpsec, and the
  # package hook would otherwise restart a running tos- job on an old library.
  install_needrestart_override
  # Time next: consensus timeouts and consensus-key validity read the wall clock.
  bash "$HERE/setup-time.sh" || die "the clock is not following NTP; fix it before preparing a node"
  id tos >/dev/null 2>&1 || useradd --system --home-dir "$DB_ROOT" --shell /usr/sbin/nologin tos
  tos_can_read_bundle
  if [ -n "$RELEASE" ]; then install_release "$RELEASE"; fi
  require_role_binaries
  install -d -m 0755 -o root -g root "$ETC" "$DB_ROOT" "$LOG_ROOT"
  install -d -m 0700 -o tos -g tos "$DB"
  install -d -m 0750 -o tos -g tos "$LOG"
  install_udp_buffers

  if [ "$ROLE" = dht ]; then
    local port; port=$(profile ports dht_udp)
    as_tos python3 "$HERE/testnet-dht.py" prepare --db "$DB" --ip "$PUBLIC_IP" --port "$port" \
      --out "$DB/dht-node.json"
    echo "send $DB/dht-node.json to the coordinator"
    return
  fi

  [ -x "$BIN/validator-engine" ] || die "$BIN/validator-engine is missing; pass --release DIR"
  local pregenesis="$ETC/pregenesis-global-config.json"
  [ -e "$pregenesis" ] || python3 "$HERE/testnet-operator.py" pregenesis-config "$pregenesis"
  local port; port=$(profile ports adnl_udp)
  # The first start writes config.json and the transport keys, logs
  # "check it manually before continue", and exits 0.
  as_tos "$BIN/validator-engine" -C "$pregenesis" -D "$DB" -I "$PUBLIC_IP:$port" -l "$LOG/first-start.log" \
    || die "first start failed; see $LOG/first-start.log"
  [ -f "$DB/config.json" ] || die "first start did not create $DB/config.json"

  if [ "$ROLE" = validator ]; then
    install -d -m 0700 -o tos -g tos "$DB/keys"
    as_tos sh -c "umask 077; '$BIN/tos-pq-consensus-key' generate '$DB/keys/pq-consensus.seed'"
    echo "consensus key (public; the seed stays in $DB/keys):"
    as_tos "$BIN/tos-pq-consensus-key" show "$DB/keys/pq-consensus.seed"
    echo "next: init-operator.sh --wallet-only, the coordinator's pool step, then testnet-operator.py record"
  fi
}

genesis_ceremony() {
  # A genesis validator's identity was created for this zero state and has never
  # signed. The ceremony records that in a complete signing ledger before the
  # first start. Run only for such an identity: never for a key that signed
  # before, on any network. A ledger already there (activate run again, or a
  # node that has run) is left as it is; the tool refuses to overwrite one.
  local genesis=$1 root file
  if [ -e "$DB/consensus/signing-ledger/ledger" ]; then
    echo "install-node: $DB already has a signing ledger; genesis ceremony not repeated"
    return
  fi
  [ -f "$genesis/zerostate.rhash" ] && [ -f "$genesis/zerostate.fhash" ] \
    || die "$genesis/zerostate.rhash and zerostate.fhash are required for the genesis ceremony"
  root=$(od -An -tx1 -v "$genesis/zerostate.rhash" | tr -d ' \n')
  file=$(od -An -tx1 -v "$genesis/zerostate.fhash" | tr -d ' \n')
  as_tos "$BIN/tos-pq-consensus-key" init-signing-ledger --genesis-ceremony "$DB" "$VALIDATOR_ID" "$root" "$file"
}

place_static() {
  # The engine reads the zero state and base state from <db>/static/<FILE HASH HEX>.
  local genesis=$1 name hash
  [ -f "$genesis/genesis.json" ] || die "$genesis/genesis.json is missing"
  install -d -m 0700 -o tos -g tos "$DB/static"
  for name in zerostate basestate0; do
    hash=$(od -An -tx1 -v "$genesis/$name.fhash" | tr -d ' \n' | tr 'a-f' 'A-F')
    [ "$(sha256sum "$genesis/$name.boc" | cut -d' ' -f1 | tr 'a-f' 'A-F')" = "$hash" ] \
      || die "$name.boc does not match its file hash"
    install -m 0644 -o tos -g tos "$genesis/$name.boc" "$DB/static/$hash"
  done
}

install_unit() {
  local unit=${1:-$UNIT}
  install -m 0644 -o root -g root "$TESTNET/systemd/$unit" "$UNIT_DIR/$unit"
  systemctl daemon-reload
  systemd-analyze verify "$UNIT_DIR/$unit"
}

# Run by activate after the global config is verified against --sha256.
activate_rpc() {
  local unit tmp port
  for unit in "${RPC_UNITS[@]}"; do
    if systemctl is-active --quiet "$unit"; then die "$unit is running; stop it first"; fi
  done
  require_role_binaries
  id tos-rpc >/dev/null 2>&1 || die "the tos-rpc account is missing; run prepare --role rpc first"
  [ -f "$SOURCE_DB/config.json" ] || die "$SOURCE_DB/config.json is missing; prepare and activate the full node first"
  [ -f "$SOURCE_DB/console-client/liteserver.pub" ] \
    || die "$SOURCE_DB/console-client/liteserver.pub is missing; activate the full node first"
  cmp -s "$GLOBAL_CONFIG" "$ETC/global-config.json" \
    || die "$ETC/global-config.json is not this global config; activate the full node with it first"
  systemctl is-active --quiet tos-testnet-fullnode || die "tos-testnet-fullnode is not running; start it first"

  port=$(profile ports liteserver_tcp)
  tmp=$(mktemp -u "$ETC/.rpc-liteservers.XXXXXX")
  python3 "$HERE/testnet-operator.py" rpc-config --global-config "$ETC/global-config.json" \
    --liteserver-pub "$SOURCE_DB/console-client/liteserver.pub" --port "$port" --out "$tmp"
  if [ -e "$ETC/rpc-liteservers.json" ] && ! cmp -s "$tmp" "$ETC/rpc-liteservers.json"; then
    rm -f "$tmp"
    die "$ETC/rpc-liteservers.json exists with different content; replace it deliberately"
  fi
  install -m 0644 -o root -g root "$tmp" "$ETC/rpc-liteservers.json"
  rm -f "$tmp"

  # Dependency order: full node, then the index, then the public RPC.
  for unit in "${RPC_UNITS[@]}"; do install_unit "$unit"; done
  for unit in "${RPC_UNITS[@]}"; do
    systemctl enable --now "$unit"
    systemctl --no-pager --lines=5 status "$unit" || true
  done
}

# Validator resources: check the values and render the drop-in and its record
# into a private temporary directory. Changes nothing on the host; refuses
# before activate changes anything.
RES_TMP=""
RES_DROP_IN_DIR="$UNIT_DIR/tos-testnet-validator.service.d"
RES_DROP_IN="$RES_DROP_IN_DIR/50-resources.conf"
check_resources() {
  [ "$ROLE" = validator ] || return 0
  if [ -z "$RESOURCES" ]; then
    [ ! -e "$RES_DROP_IN" ] \
      || die "$RES_DROP_IN exists; pass the values it was written with, or remove it deliberately"
    return 0
  fi
  RES_TMP=$(mktemp -d)
  trap 'rm -rf "$RES_TMP"' EXIT
  python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import testnet_lib as l
try:
    l.write_validator_resources(*sys.argv[2:])
except l.TestnetError as exc:
    sys.exit(f"install-node: {exc}")' \
    "$HERE" "$RES_TMP" "$CACHE_BYTES" "$MEMORY_MAX" "$MEMORY_HIGH" /proc/meminfo || exit 1
  if [ -e "$RES_DROP_IN" ] && ! cmp -s "$RES_TMP/50-resources.conf" "$RES_DROP_IN"; then
    die "$RES_DROP_IN exists with different values; remove it deliberately before writing new ones"
  fi
}

# Run by activate after its other checks: the drop-in (read at the unit's
# daemon-reload in install_unit) and its record.
install_resources() {
  [ -n "$RES_TMP" ] || return 0
  install -d -m 0755 -o root -g root "$RES_DROP_IN_DIR"
  install -m 0644 -o root -g root "$RES_TMP/50-resources.conf" "$RES_DROP_IN"
  install -m 0644 -o root -g root "$RES_TMP/validator-resources.json" "$ETC/validator-resources.json"
  echo "validator resources: $(grep -E '^(Memory|Environment)' "$RES_TMP/50-resources.conf" | tr '\n' ' ')"
}

# A standby validator keeps the archive for the whole test (retention.standby).
# The drop-in replaces the unit's ExecStart with the same command, generated from
# the installed template, in which only `--archive-ttl <validator ttl>` becomes the
# standby value (exactly one occurrence, or it refuses). An existing drop-in with
# other content is refused, never silently replaced: after a change of the unit
# template (systemd/tos-testnet-validator.service) the drop-in no longer matches,
# and the operator stops the unit and reruns activate --standby with
# --replace-standby-drop-in <SHA-256 of the existing drop-in>, which the refusal
# prints; the old drop-in is kept beside the new one as .replaced-<UTC>.
STANDBY_DROP_IN="$RES_DROP_IN_DIR/60-standby.conf"
install_standby() {
  [ -n "$STANDBY" ] || return 0
  local ttl seat_ttl tmp
  ttl=$(profile retention standby archive_ttl)
  seat_ttl=$(profile retention validator archive_ttl)
  [[ "$ttl" =~ ^[1-9][0-9]*$ ]] || die "retention.standby archive_ttl is not a whole number of seconds"
  tmp=$(mktemp)
  python3 - "$TESTNET/systemd/$UNIT" "$seat_ttl" "$ttl" > "$tmp" <<'PY' \
    || { rm -f "$tmp"; die "cannot derive the standby ExecStart from $UNIT"; }
import re, sys
text = open(sys.argv[1]).read()
block = re.search(r"(?ms)^ExecStart=.*?[^\\]\n", text).group(0)
old, new = f"--archive-ttl {sys.argv[2]} ", f"--archive-ttl {sys.argv[3]} "
if block.count(old) != 1:
    sys.exit(f"expected one '{old.strip()}' in ExecStart")
sys.stdout.write("[Service]\nExecStart=\n" + block.replace(old, new))
PY
  if [ -e "$STANDBY_DROP_IN" ] && ! cmp -s "$tmp" "$STANDBY_DROP_IN"; then
    local have
    have=$(sha256sum "$STANDBY_DROP_IN" | cut -d' ' -f1)
    if [ "$REPLACE_STANDBY" != "$have" ]; then
      rm -f "$tmp"
      die "$STANDBY_DROP_IN exists with different content (SHA-256 $have), for example from an older unit template; to replace it, stop the unit and rerun with --replace-standby-drop-in $have"
    fi
    install -m 0644 -o root -g root "$STANDBY_DROP_IN" "$STANDBY_DROP_IN.replaced-$(date -u +%Y%m%dT%H%M%SZ)"
    echo "standby: replacing $STANDBY_DROP_IN (SHA-256 $have, kept beside it as .replaced-<UTC>)"
  elif [ -n "$REPLACE_STANDBY" ]; then
    rm -f "$tmp"
    die "--replace-standby-drop-in: $STANDBY_DROP_IN is missing or already current; nothing to replace"
  fi
  install -d -m 0755 -o root -g root "$RES_DROP_IN_DIR"
  install -m 0644 -o root -g root "$tmp" "$STANDBY_DROP_IN"
  rm -f "$tmp"
  echo "standby: archive_ttl $ttl s, lite server on TCP $(profile ports liteserver_tcp)"
}

activate() {
  check_resources
  # prepare set the clock up (setup-time.sh); a validator starts only while it is
  # still NTP-disciplined, since consensus reads it.
  if [ "$ROLE" = validator ]; then
    python3 "$HERE/check-clock.py" \
      || die "the clock is not NTP-disciplined (above); run setup-time.sh before activating a validator"
  fi
  if [ -n "$NO_START" ] && [ "$ROLE" != fullnode ]; then
    die "--no-start is for a full node that tosctl node sync bootstrap fills; a $ROLE is never bootstrapped"
  fi
  [ -n "$GLOBAL_CONFIG" ] && [ -n "$SHA256" ] || die "--global-config and --sha256 are required"
  [ "$(sha256sum "$GLOBAL_CONFIG" | cut -d' ' -f1)" = "$SHA256" ] || die "global config SHA-256 mismatch"
  python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import json, testnet_lib as l; c=json.load(open(sys.argv[2])); sys.exit("refused: placeholder config" if l.is_pregenesis(c) else 0)' \
    "$HERE" "$GLOBAL_CONFIG"
  if systemctl is-active --quiet "$UNIT"; then die "$UNIT is running; stop it first"; fi
  if [ -e "$ETC/global-config.json" ] && ! cmp -s "$GLOBAL_CONFIG" "$ETC/global-config.json"; then
    die "$ETC/global-config.json exists with different content; replace it deliberately"
  fi
  if [ "$ROLE" = rpc ]; then activate_rpc; return; fi
  install -m 0644 -o root -g root "$GLOBAL_CONFIG" "$ETC/global-config.json"
  [ -f "$DB/config.json" ] || die "$DB/config.json is missing; run prepare first"

  if [ "$ROLE" != dht ]; then
    if [ -n "$GENESIS" ]; then place_static "$GENESIS"; fi
    if [ "$ROLE" = validator ]; then
      [ -n "$VALIDATOR_ID" ] || die "--validator-id (the staking pool's id) is required for a validator"
      as_tos "$BIN/tos-pq-consensus-key" bind-node "$DB" "$DB/keys/pq-consensus.seed" "$VALIDATOR_ID"
      if [ -n "$CEREMONY" ]; then genesis_ceremony "$GENESIS"; fi
    fi
    if ! has_console; then
      install -d -m 0700 -o tos -g tos "$DB/console-client"
      as_tos python3 "$HERE/testnet-operator.py" configure --db "$DB" --role "$ROLE" \
        --client-dir "$DB/console-client" ${STANDBY:+--liteserver}
    fi
  fi
  install_resources
  install_standby
  install_udp_buffers
  install_unit
  if [ -n "$NO_START" ]; then
    systemctl enable "$UNIT"
    if systemctl is-active --quiet "$UNIT"; then die "$UNIT started although --no-start was given"; fi
    echo "$UNIT is installed and enabled but not started; $DB has never run."
    echo "next: tosctl node sync bootstrap (doc/node-data-sync.md in the tos repository), which starts it"
    echo "then: testnet-operator.py submission-priority --db $DB (as tos)"
    return
  fi
  systemctl enable --now "$UNIT"
  systemctl --no-pager --lines=5 status "$UNIT" || true
  if [ "$ROLE" = fullnode ]; then
    # A full node serves clients: check their submissions ahead of relayed externals.
    as_tos python3 "$HERE/testnet-operator.py" submission-priority --db "$DB" \
      || die "the node runs, but its submission priority is not set; rerun testnet-operator.py submission-priority"
  fi
}

case "$STEP" in
  prepare) preflight; prepare ;;
  activate) activate ;;
  binaries) preflight; binaries ;;
  *) die "unknown step $STEP" ;;
esac
