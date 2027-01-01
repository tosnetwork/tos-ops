#!/usr/bin/env bash
# Move a full node or DHT host to another tos commit. Run as root.
#
#   upgrade-service-node.sh check --rev COMMIT
#   upgrade-service-node.sh swap  --rev COMMIT [--node-is-behind]
#
# For a host that runs no validator: a full node, a DHT node, or both, with or
# without the wallet index and the public RPC. A validator is moved with
# upgrade-node.sh. Build the release first, on this host, while the services
# run (build-node-binaries.sh --role fullnode|rpc|dht, with --with-dht where a
# DHT node runs beside a full node).
#
# check verifies the release and the host and changes nothing.
#
# swap does the same checks, copies the installed binaries aside, stops the
# node's services, installs, and starts them in order: DHT, full node, wallet
# index, RPC. Every started service must run the new commit, and its process
# must live on for a minute: systemd starts a crashed service again, so that it
# is active says little. The full node's head must be above the one before the
# stop, recent and rising. When a service does not start or does not live on,
# the previous binaries are put back and the services are started again. A full
# node that runs but is not level in time is left running and reported: the
# network, not the version, can be the reason. Run again for a commit that runs
# already, swap stops nothing and makes the same checks.
#
# Going back is the same command with the previous commit, whose release
# directory stays in place. A full node that is behind is refused, because a
# restart seldom helps it; --node-is-behind lifts that, to go back from a
# version that does not follow the chain. Databases, keys and configuration files are not
# touched, but a node may rewrite its own config.json; the one from before is
# kept beside the log.
#
# One DHT host at a time, and some minutes apart: when the DHT nodes of a small
# network restart together, other nodes cannot look addresses up for minutes.
# This script sees one host only and cannot check that.
#
# TOS_INSTALL_PREFIX roots the host paths under a directory and
# TOS_UPGRADE_WAIT / TOS_UPGRADE_POLL shorten the waits (seconds), for the
# tests only.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
PREFIX=${TOS_INSTALL_PREFIX:-}
WORK=$PREFIX/var/lib/tos-build
DB=$PREFIX/var/lib/tos/fullnode
BIN=$PREFIX/usr/local/bin
WAIT=${TOS_UPGRADE_WAIT:-600}
POLL=${TOS_UPGRADE_POLL:-5}
MAX_HEAD_AGE=120

# Output may go to a closed SSH session: failing to print must not end a swap.
LOG=""
note() { [ -z "$LOG" ] || echo "$(date -u +%FT%T) $*" >>"$LOG" || true; }
say() { note "$*"; echo "upgrade-service-node: $*" 2>/dev/null || true; }
die() { note "$*"; echo "upgrade-service-node: $*" >&2 || true; exit 1; }

if [ -n "$PREFIX" ] && [ "$(/usr/bin/id -u)" = 0 ]; then die "TOS_INSTALL_PREFIX is for unprivileged tests only; unset it"; fi
[ "$(id -u)" = 0 ] || die "run as root"
# shellcheck disable=SC1091
. "$HERE/host-naming.sh"
load_host_naming
[ $# -ge 1 ] || die "usage: upgrade-service-node.sh check|swap --rev COMMIT [--node-is-behind]"
STEP=$1; shift
case "$STEP" in check|swap) ;; *) die "unknown step $STEP; use check or swap" ;; esac
REV="" BEHIND=0
while [ $# -gt 0 ]; do
  case "$1" in
    --rev) [ $# -ge 2 ] || die "--rev needs a value"; REV=$2; shift 2 ;;
    --node-is-behind) BEHIND=1; shift ;;
    *) die "unknown option $1" ;;
  esac
done
[[ "$REV" =~ ^[0-9a-f]{40}$ ]] || die "--rev must be the full 40-character commit id"
[[ "$WAIT" =~ ^(0|[1-9][0-9]{0,3})$ && "$POLL" =~ ^(0|[1-9][0-9]{0,2})$ ]] || die "TOS_UPGRADE_WAIT and TOS_UPGRADE_POLL must be whole seconds"
RELEASE=$WORK/release-$REV
SAVED=$WORK/before-service-$REV

# Also true for a unit that waits for its automatic restart ("activating").
in_use() {
  local state
  state=$(systemctl is-active "$1" 2>/dev/null) || true
  case "$state" in inactive|failed|unknown|"") return 1 ;; esac
}
running() { systemctl is-active --quiet "$1"; }

# The program a role's service runs.
program() {
  case "$1" in
    dht) echo dht-server ;;
    fullnode) echo validator-engine ;;
    wallet-index) echo tos-wallet-index ;;
    rpc) echo tos-rpc ;;
  esac
}

# In the order in which they are started.
ROLES=()
find_roles() {
  local role unit
  for role in validator elections; do
    unit=$(naming_unit "$role")
    if in_use "$unit" || systemctl is-enabled --quiet "$unit" 2>/dev/null; then
      die "$unit belongs to a validator host; use upgrade-node.sh there. Nothing was stopped."
    fi
  done
  for role in dht fullnode wallet-index rpc; do
    unit=$(naming_unit "$role")
    if running "$unit"; then
      ROLES+=("$role")
    elif in_use "$unit" || systemctl is-enabled --quiet "$unit" 2>/dev/null; then
      die "$unit is set up on this host but not running; settle that first. Nothing was stopped."
    fi
  done
  [ "${#ROLES[@]}" -gt 0 ] || die "no full node or DHT service runs on this host"
}
has() { [[ " ${ROLES[*]} " == *" $1 "* ]]; }

# What install-node.sh is asked for: the role whose release holds all of them.
install_role() {
  if has wallet-index || has rpc; then echo rpc; elif has fullnode; then echo fullnode; else echo dht; fi
}

# Every program that a release can hold.
NAMES="validator-engine validator-engine-console dht-server lite-client generate-random-id tos-pq-consensus-key tos-rpc tos-wallet-index"
BINARIES=()
release_ok() {
  local role
  BINARIES=(generate-random-id)
  if [ "$(install_role)" != dht ]; then
    BINARIES+=(validator-engine validator-engine-console lite-client tos-pq-consensus-key)
  fi
  if [ "$(install_role)" = rpc ]; then BINARIES+=(tos-rpc tos-wallet-index); fi
  if has dht; then BINARIES+=(dht-server); fi
  bash "$HERE/check-release.sh" "$RELEASE" "$REV" "${BINARIES[@]}" || return 1
  # The RPC and the index have no version option; the digests cover them.
  for role in dht fullnode; do
    has "$role" || continue
    "$RELEASE/$(program "$role")" -V 2>/dev/null | grep -F "$REV" >/dev/null \
      || { echo "$RELEASE/$(program "$role") does not run here or does not report $REV" >&2; return 1; }
  done
  # install-node.sh installs whatever a release carries. A program that stays
  # behind would run another version than its neighbours at its next start, and
  # one that is new here would be left over when the previous ones are put back.
  for role in $NAMES; do
    if [ -e "$BIN/$role" ] && [ ! -e "$RELEASE/$role" ]; then
      echo "$BIN/$role is installed here, but the release has none" >&2
      return 1
    elif [ ! -e "$BIN/$role" ] && [ -e "$RELEASE/$role" ]; then
      echo "the release has $role, which is not installed here; build for this host's roles only" >&2
      return 1
    fi
  done
}

# Files that are the same are left alone.
copy_binaries() {
  local from=$1 to=$2 path name status=0
  for path in "$from"/*; do
    name=$(basename "$path")
    [[ " $NAMES " == *" $name "* ]] || continue
    cmp -s "$path" "$to/$name" || install -m 0755 "$path" "$to/$name" || status=1
  done
  return "$status"
}

installed() {
  local name
  for name in "${BINARIES[@]}"; do cmp -s "$RELEASE/$name" "$BIN/$name" || return 1; done
}

# "HEAD AGE" of the running full node, whole numbers; without AGE, or nothing,
# if unknown.
head_and_age() {
  local report=""
  report=$(python3 "$HERE/check-host-disk.py" --db "$DB" --unit '' --min-free-gib 0 2>/dev/null) || true
  python3 -c '
import json, sys
try:
    r = json.loads(sys.argv[1])
    print(int(r["head_seqno"]), end=" ")
    print(int(r["head_age_seconds"]), end="")
except (ValueError, KeyError, TypeError):
    pass
' "$report"
}

main_pid() {
  local pid
  pid=$(systemctl show -p MainPID --value "$(naming_unit "$1")") || return 1
  [[ "$pid" =~ ^[1-9][0-9]*$ ]] || return 1
  echo "$pid"
}

# The running process of a role was started from this file. $1 = role, $2 = directory.
runs_from() {
  local pid
  pid=$(main_pid "$1") || return 1
  cmp -s "$PREFIX/proc/$pid/exe" "$2/$(program "$1")"
}
all_run_from() {
  local role
  for role in "${ROLES[@]}"; do runs_from "$role" "$1" || return 1; done
}

# A service that crashed and was started again is active, but has another process.
processes() {
  local role list=""
  for role in "${ROLES[@]}"; do
    running "$(naming_unit "$role")" || return 1
    list+="$role=$(main_pid "$role") " || return 1
  done
  echo "$list"
}

# Adds the process to STARTED right after the start, so that a crash at any time
# after it shows.
start_role() {
  local unit
  unit=$(naming_unit "$1")
  systemctl "${2:-start}" "$unit" || return 1
  STARTED+="$1=$(main_pid "$1") " || return 1
  sleep $((3 * POLL))
  running "$unit"
}

# The started processes are still the same ones after a minute.
live_on() {
  local i
  for ((i = 0; i <= 12; i++)); do
    [ "$(processes)" = "$STARTED" ] || return 1
    [ "$i" = 12 ] || sleep "$POLL"
  done
}

stop_all() {
  local i units=()
  for ((i = ${#ROLES[@]} - 1; i >= 0; i--)); do units+=("$(naming_unit "${ROLES[i]}")"); done
  systemctl stop "${units[@]}"
}

STOPPED=0  # 1 while a failure puts the previous binaries back
restore() {
  local role down=""
  [ "$STOPPED" = 1 ] || return 0
  STOPPED=0
  say "NOT UPGRADED: putting the previous binaries back"
  stop_all || true
  if ! copy_binaries "$SAVED" "$BIN"; then
    say "THE SERVICES ARE DOWN: the previous binaries in $SAVED could not be put back"
    return 0
  fi
  if [ -f "$SAVED/BUILD-INFO" ]; then install -m 0644 "$SAVED/BUILD-INFO" "$PREFIX/etc/tos/BUILD-INFO" || true; fi
  # restart: one that could not be stopped still runs the new program.
  STARTED=""
  for role in "${ROLES[@]}"; do
    { start_role "$role" restart && runs_from "$role" "$SAVED"; } || down+=" $(naming_unit "$role")"
  done
  if [ -n "$down" ]; then
    say "NOT RUNNING the previous version after it was put back:$down"
  elif ! live_on; then
    say "THE PREVIOUS VERSION DOES NOT STAY UP: it was put back and started, but a service ended; see systemctl status"
  else
    say "the previous version runs again"
  fi
}

host_ok() {
  local age="" role pid
  BEFORE=0
  # install-node.sh asks the same, but only once the services are down.
  naming_check_profile "${TOS_PROFILE_FILE:-$HERE/../network/profile.json}"
  find_roles
  # The swap proves with it what runs afterwards.
  for role in "${ROLES[@]}"; do
    pid=$(main_pid "$role") && [ -r "$PREFIX/proc/$pid/exe" ] \
      || die "the running program of $(naming_unit "$role") cannot be read. Nothing was stopped."
  done
  release_ok || die "no usable release of $REV in $RELEASE; build it first. Nothing was stopped."
  if has fullnode; then
    read -r BEFORE age <<<"$(head_and_age)" || true
    if [ "$BEHIND" = 0 ]; then
      [ -n "$age" ] || die "the full node's head could not be read; if it was just started, wait two minutes. Nothing was stopped."
      [ "$age" -le "$MAX_HEAD_AGE" ] || die "the full node is $age s behind. Nothing was stopped."
    fi
    BEFORE=${BEFORE:-0}
  fi
}

# The started processes live on, and the full node follows the chain. Ends the
# script when they do not; restore runs then if a failure is to be undone.
watch() {
  local first="" head="" age="" deadline
  say "watching the services for $((12 * POLL)) s"
  live_on || die "a service did not stay up with $REV"
  HEAD="no full node here"
  has fullnode || return 0
  say "waiting for the full node's head (up to $WAIT s)"
  deadline=$((SECONDS + WAIT))
  while :; do
    head="" age=""
    read -r head age <<<"$(head_and_age)" || true
    # After the head: a service can end while it is read.
    [ "$(processes)" = "$STARTED" ] || die "a service did not stay up with $REV"
    # The first head after the start can be read from the database: only a
    # rise above it shows new blocks.
    if [ -n "$head" ] && [ -z "$first" ]; then first=$head; fi
    if [ -n "$age" ] && [ "$head" -gt "$BEFORE" ] && [ "$head" -gt "$first" ] && [ "$age" -le "$MAX_HEAD_AGE" ]; then break; fi
    if [ "$SECONDS" -ge "$deadline" ]; then
      STOPPED=0
      die "the services run $REV, but after $WAIT s the full node's head is '${head:-unknown}' (before: $BEFORE), age '${age:-unknown}' s. They were left running. See whether the network makes blocks; to go back: swap --rev PREVIOUS_COMMIT --node-is-behind"
    fi
    sleep "$POLL"
  done
  HEAD=$head
}

swap() {
  local role unit
  exec 9>"$WORK/upgrade-node.lock" || die "$WORK cannot be written. Nothing was stopped."
  flock -n 9 || die "another swap is running on this host. This one stopped nothing."
  LOG=$WORK/swap-service-$REV.log
  : >>"$LOG" || { LOG=""; die "the log in $WORK cannot be written. Nothing was stopped."; }
  if installed && all_run_from "$RELEASE"; then
    say "$REV is installed and running; nothing is stopped. Checking it"
    STARTED=$(processes) || die "a service did not stay up with $REV"
    watch
    report_ok
    return 0
  fi
  { rm -rf "$SAVED" && mkdir "$SAVED" && copy_binaries "$BIN" "$SAVED"; } \
    || die "the installed binaries could not be copied to $SAVED. Nothing was stopped."
  # What runs is what is known to work; the installed file can be another one.
  for role in "${ROLES[@]}"; do
    runs_from "$role" "$BIN" \
      || say "note: $(naming_unit "$role") does not run the installed program. After a failure the one that runs is put back; the other tools and BUILD-INFO stay those of the installed version"
    install -m 0755 "$PREFIX/proc/$(main_pid "$role")/exe" "$SAVED/$(program "$role")" \
      || die "the running program of $(naming_unit "$role") could not be copied. Nothing was stopped."
  done
  if [ -f "$PREFIX/etc/tos/BUILD-INFO" ]; then
    cp "$PREFIX/etc/tos/BUILD-INFO" "$SAVED/BUILD-INFO" || die "BUILD-INFO could not be copied. Nothing was stopped."
  fi
  if has fullnode; then
    install -m 0600 "$DB/config.json" "$WORK/config-before-$REV.json" \
      || die "$DB/config.json could not be copied. Nothing was stopped."
  fi
  say "roles: ${ROLES[*]}; head before the stop: $BEFORE; log: $LOG"

  # From here on a closed session or Ctrl-C must not leave the services down.
  trap '' HUP INT TERM PIPE
  trap restore EXIT
  STOPPED=1
  STARTED=""
  stop_all || die "the services did not stop"
  bash "$HERE/install-node.sh" binaries --role "$(install_role)" --release "$RELEASE" --rev "$REV" >>"$LOG" 2>&1 \
    || die "install-node.sh refused: $(tail -n 1 "$LOG")"
  installed || die "the installed binaries are not those of $RELEASE"
  for role in "${ROLES[@]}"; do
    unit=$(naming_unit "$role")
    start_role "$role" || die "$unit does not stay active with $REV"
    runs_from "$role" "$RELEASE" || die "$unit does not run $REV"
    say "$unit runs $REV"
  done
  watch
  STOPPED=0
  report_ok
}

report_ok() {
  note "UPGRADE OK, head $HEAD"
  cat <<EOF || true
UPGRADE OK
  commit    $REV
  time      $(date -u +%FT%TZ)
  services  ${ROLES[*]}
  head      $HEAD
EOF
}

host_ok
if [ "$STEP" = check ]; then
  say "CHECK OK: ${ROLES[*]} can be moved to $REV. Nothing was changed."
else
  swap
fi
