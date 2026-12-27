#!/usr/bin/env bash
# Upgrade a validator host to a newer tos commit in two steps. Run as root.
#
#   upgrade-node.sh build --rev COMMIT [--jobs N]
#   upgrade-node.sh swap  --rev COMMIT [--coordinator-approved]
#
# The commands of OPERATOR.md section 8 with their checks. The coordinator
# names COMMIT and each host's slot; this script chooses neither.
#
# build: any time. It runs build-node-binaries.sh at low priority in its own
# systemd unit while the node keeps running, so a lost SSH session does not end
# it: run the same command again to follow it. It stops and installs nothing.
#
# swap: only in the slot. Before it stops anything it verifies the release and
# refuses if the node is not healthy, if another node service or another swap
# runs here, or
# outside 02:00-11:30 UTC or within the signing samples (03:55-04:35 and
# 07:55-08:35 UTC); --coordinator-approved lifts only the time check. Then it
# stops the election task and the validator, installs, and starts the
# validator. If installing fails, it puts the previous binaries back and starts
# both services again. A closed session or Ctrl-C does not interrupt a swap; its
# messages are also in /var/lib/tos-build/swap-COMMIT.log. The election task starts only after the node has logged its
# consensus custody, for the same validator id as before if the logs still
# hold it, and its head is recent, above the head before the stop and has risen
# since the start. Run again after a failure: it continues with what is missing
# and still compares with what it recorded before the stop. It does not decide
# whether the node is on the right chain: it prints the block id, which the
# coordinator compares with another node.
#
# Database, keys, wallets and tosctl are not touched. The previous release
# directory stays in place; going back to it is the coordinator's decision.
#
# TOS_INSTALL_PREFIX roots the host paths under a directory and
# TOS_UPGRADE_WAIT / TOS_UPGRADE_POLL shorten the waits (seconds), for the
# tests only.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
PREFIX=${TOS_INSTALL_PREFIX:-}
WORK=$PREFIX/var/lib/tos-build
LOGS=$PREFIX/var/log/tos/validator
BIN=$PREFIX/usr/local/bin
WAIT=${TOS_UPGRADE_WAIT:-300}
POLL=${TOS_UPGRADE_POLL:-5}
BUILD_UNIT=tos-upgrade-build.service
BINARIES=(validator-engine validator-engine-console lite-client generate-random-id tos-pq-consensus-key)
MAX_HEAD_AGE=120
BUILD_FREE_GIB=25

# Output may go to a closed SSH session: failing to print must not end a swap.
# Once a swap has begun, every message also goes to its log.
LOG=""
note() { [ -z "$LOG" ] || echo "$(date -u +%FT%T) $*" >>"$LOG" || true; }
say() { note "$*"; echo "upgrade-node: $*" 2>/dev/null || true; }
die() { note "$*"; echo "upgrade-node: $*" >&2 || true; exit 1; }

if [ -n "$PREFIX" ] && [ "$(/usr/bin/id -u)" = 0 ]; then die "TOS_INSTALL_PREFIX is for unprivileged tests only; unset it"; fi
[ "$(id -u)" = 0 ] || die "run as root"
# The units carry the names of the network this host runs (host-naming.sh).
# shellcheck disable=SC1091
. "$HERE/host-naming.sh"
load_host_naming
VALIDATOR=${TOS_UNIT_PREFIX}validator.service
ELECTIONS=${TOS_UNIT_PREFIX}elections.service
OTHER_UNITS=("${TOS_UNIT_PREFIX}fullnode" "${TOS_UNIT_PREFIX}dht" "${TOS_UNIT_PREFIX}wallet-index" "${TOS_UNIT_PREFIX}rpc")
[ $# -ge 1 ] || die "usage: upgrade-node.sh build|swap --rev COMMIT"
STEP=$1; shift
REV="" JOBS="" APPROVED=0
while [ $# -gt 0 ]; do
  case "$1" in
    --rev) [ $# -ge 2 ] || die "--rev needs a value"; REV=$2; shift 2 ;;
    --jobs) [ $# -ge 2 ] || die "--jobs needs a value"; JOBS=$2; shift 2 ;;
    --coordinator-approved) APPROVED=1; shift ;;
    *) die "unknown option $1" ;;
  esac
done
[[ "$REV" =~ ^[0-9a-f]{40}$ ]] || die "--rev must be the full 40-character commit id the coordinator announced"
[[ "$WAIT" =~ ^(0|[1-9][0-9]{0,3})$ && "$POLL" =~ ^(0|[1-9][0-9]{0,2})$ ]] || die "TOS_UPGRADE_WAIT and TOS_UPGRADE_POLL must be whole seconds"
RELEASE=$WORK/release-$REV

STATE=$WORK/swap-$REV.state
SAVED=$WORK/before-$REV

# The engine must also run on this host and name the commit: the builder
# publishes the directory before it first runs the engine.
release_ok() {
  bash "$HERE/check-release.sh" "$RELEASE" "$REV" "${BINARIES[@]}" || return 1
  "$RELEASE/validator-engine" -V 2>/dev/null | grep -F "$REV" >/dev/null \
    || { echo "$RELEASE/validator-engine does not run here or does not report $REV" >&2; return 1; }
}

# Every binary, not only the engine: an install can stop halfway.
installed() {
  local name
  for name in "${BINARIES[@]}"; do cmp -s "$RELEASE/$name" "$BIN/$name" || return 1; done
}

# Files that are the same are left alone: a file that could not be replaced
# must not keep the others from being put back.
copy_binaries() {
  local name status=0
  for name in "${BINARIES[@]}"; do
    cmp -s "$1/$name" "$2/$name" || install -m 0755 "$1/$name" "$2/$name" || status=1
  done
  return "$status"
}

# GiB free where the build writes, which can be another disk than the node's.
build_free_gib() {
  local dir=$WORK
  [ -d "$dir" ] || dir=$(dirname "$dir")
  df -Pk "$dir" | awk 'NR == 2 { print int($4 / 1048576) }'
}

# The masterchain block the node reports, for the coordinator to compare.
block_id() {
  curl -fsS --max-time 5 http://127.0.0.1:8081/ -H 'Content-Type: application/json' \
    --data '{"jsonrpc":"2.0","id":1,"method":"getMasterchainInfo","params":{}}' 2>/dev/null \
    | python3 -c '
import json, sys
last = json.load(sys.stdin)["result"]["last"]
print(int(last["seqno"]), last["root_hash"], last["file_hash"])
' 2>/dev/null || echo "not readable; send the getMasterchainInfo answer"
}

# "HEAD AGE" of the running node, whole numbers; nothing if either is unknown.
head_and_age() {
  local report=""
  report=$(python3 "$HERE/check-host-disk.py" --min-free-gib 0 2>/dev/null) || true
  python3 -c '
import json, sys
try:
    r = json.loads(sys.argv[1])
    print(int(r["head_seqno"]), int(r["head_age_seconds"]))
except (ValueError, KeyError, TypeError):
    pass
' "$report"
}

# "TIME ID" of the newest consensus custody line in the node logs; the time is
# the UTC second, as YYYY-MM-DDTHH:MM:SS, and orders as text.
last_custody() {
  { grep -hs "post-quantum consensus custody: validator_id " "$LOGS"/node.log* || true; } | python3 -c '
import re, sys
found = re.findall(r"\[(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d)[^\n]*validator_id ([0-9a-f]{64})", sys.stdin.read())
if found:
    day, clock, who = max(found)
    print(day + "T" + clock, who)
'
}

build() {
  local free
  if [ -d "$RELEASE" ] && release_ok 2>/dev/null; then
    say "already built and verified: $RELEASE"
  else
    if ! systemctl is-active --quiet "$BUILD_UNIT"; then
      free=$(build_free_gib) || free=""
      [[ "$free" =~ ^[0-9]+$ ]] || die "the free space for $WORK could not be read"
      [ "$free" -ge "$BUILD_FREE_GIB" ] || die "only $free GiB is free for $WORK; the build needs $BUILD_FREE_GIB GiB, so that the node keeps its 20 GiB"
      if [ -z "$JOBS" ]; then
        JOBS=3
        [ "$(nproc)" -ge 3 ] || JOBS=$(nproc)
      fi
      [[ "$JOBS" =~ ^[1-9][0-9]?$ ]] || die "--jobs must be a number from 1 to 99"
      # The unit is named tos-, so needrestart does not restart it (the build
      # installs that rule before it runs APT).
      systemd-run --quiet --collect --unit="$BUILD_UNIT" -p Nice=10 -p CPUWeight=20 -p IOSchedulingClass=idle \
        "$HERE/build-node-binaries.sh" --rev "$REV" --role validator --jobs "$JOBS" \
        || die "the build could not be started"
    fi
    say "building; this takes 30 to 90 minutes and the node keeps running."
    say "You may close this session; run the same command again to follow it."
    while systemctl is-active --quiet "$BUILD_UNIT"; do sleep "$POLL"; done
    release_ok || die "the build of $REV did not finish; see $WORK/build-$REV.log and: journalctl -u $BUILD_UNIT"
  fi
  say "BUILD OK. Nothing was stopped or installed. Wait for your slot, then run the swap step."
}

# 10# keeps 08 and 09 from being read as octal.
time_ok() {
  local clock minute
  clock=$(date -u +%H%M)
  minute=$((10#${clock:0:2} * 60 + 10#${clock:2:2}))
  [ "$minute" -ge 120 ] && [ "$minute" -lt 690 ] || return 1
  if [ "$minute" -ge 235 ] && [ "$minute" -lt 275 ]; then return 1; fi
  if [ "$minute" -ge 475 ] && [ "$minute" -lt 515 ]; then return 1; fi
}

# Also true for a unit that waits for its automatic restart ("activating").
in_use() {
  local state
  state=$(systemctl is-active "$1" 2>/dev/null) || true
  case "$state" in inactive|failed|unknown) return 1 ;; esac
}

require_time() {
  [ "$APPROVED" = 1 ] || time_ok \
    || die "it is $(date -u +%H:%M) UTC: outside 02:00-11:30 UTC or within a signing sample (03:55-04:35, 07:55-08:35). Restart only in your slot. Nothing was stopped."
}

STOPPED=0     # 1 while this script keeps the services down
INSTALLING=0  # 1 while the installed binaries can be a mix
ELECTIONS_WANTED=0
start_elections() {
  if [ "$ELECTIONS_WANTED" = 1 ]; then systemctl start "$ELECTIONS"; fi
}
restore() {
  [ "$STOPPED" = 1 ] || return 0
  STOPPED=0
  say "NOT UPGRADED: putting the previous state back"
  if [ "$INSTALLING" = 1 ]; then
    if ! copy_binaries "$SAVED" "$BIN"; then
      say "THE VALIDATOR IS DOWN: the previous binaries in $SAVED could not be put back; tell the coordinator now"
      return 0
    fi
  fi
  rm -rf "$SAVED" || true
  if ! systemctl start "$VALIDATOR"; then
    say "THE VALIDATOR IS DOWN: $VALIDATOR did not start, and the election task was not started; tell the coordinator now"
    return 0
  fi
  start_elections || say "could not start $ELECTIONS; tell the coordinator now"
  say "the previous version was started again"
}

swap() {
  local units=("$VALIDATOR") unit before=0 head age first="" started="" custody="" old_id="" now deadline state
  release_ok || die "no verified release of $REV on this host; run the build step first. Nothing was stopped."
  exec 9>"$WORK/upgrade-node.lock" || die "$WORK cannot be written. Nothing was stopped."
  flock -n 9 || die "another swap is running on this host. This one stopped nothing."
  for unit in "${OTHER_UNITS[@]}"; do
    ! in_use "$unit" || die "$unit also runs on this host; ask the coordinator for a plan. Nothing was stopped."
  done
  # Enabled by enable-elections.sh; a host that never ran it has no task.
  if systemctl is-enabled --quiet "$ELECTIONS" || in_use "$ELECTIONS"; then ELECTIONS_WANTED=1; fi
  # What a swap that did not finish recorded before its stop.
  if [ -f "$STATE" ]; then
    read -r before started state old_id <"$STATE" || die "$STATE cannot be read; tell the coordinator. Nothing was stopped."
    [ "$state" = 0 ] || ELECTIONS_WANTED=1
  fi
  LOG=$WORK/swap-$REV.log
  : >>"$LOG" || { LOG=""; die "the log in $WORK cannot be written. Nothing was stopped."; }

  if installed && systemctl is-active --quiet "$VALIDATOR"; then
    say "$REV is already installed and the validator is running; checking it"
    trap '' HUP INT TERM PIPE
  else
    require_time
    before="" age=""
    read -r before age <<<"$(head_and_age)" || true
    [ -n "$age" ] || die "the node's head could not be read. If it was started within the last two minutes, wait and run this again; otherwise tell the coordinator. Nothing was stopped."
    [ "$age" -le "$MAX_HEAD_AGE" ] || die "the node is $age s behind; tell the coordinator. Nothing was stopped."
    if [ -z "$old_id" ] || [ "$old_id" = - ]; then read -r _ old_id <<<"$(last_custody)" || true; fi
    # The node runs on what is installed now, so an older copy is of no use.
    { rm -rf "$SAVED" && mkdir "$SAVED" && copy_binaries "$BIN" "$SAVED"; } \
      || die "the installed binaries could not be copied to $SAVED. Nothing was stopped."
    say "head before the stop: $before; log: $LOG"

    # From here on a closed session or Ctrl-C must not leave the node down.
    trap '' HUP INT TERM PIPE
    trap restore EXIT
    started=$(date -u +%FT%T)
    echo "$before $started $ELECTIONS_WANTED ${old_id:--}" >"$STATE" || die "$STATE cannot be written. Nothing was stopped."
    require_time
    STOPPED=1
    # A host without the election unit must not fail here.
    if [ "$ELECTIONS_WANTED" = 1 ]; then units=("$ELECTIONS" "$VALIDATOR"); fi
    systemctl stop "${units[@]}" || die "the services did not stop"
    INSTALLING=1
    bash "$HERE/install-node.sh" binaries --role validator --release "$RELEASE" --rev "$REV" >>"$LOG" 2>&1 \
      || die "install-node.sh refused: $(tail -n 1 "$LOG")"
    installed || die "the installed binaries are not those of $RELEASE"
    # The logs are compared by the second: the new process must log its custody
    # in a later one than the recorded stop.
    sleep 1
    systemctl start "$VALIDATOR" || die "$VALIDATOR did not start"
    STOPPED=0
    rm -rf "$SAVED"
    say "installed; the validator was started. Waiting for its head (up to $WAIT s)"
  fi

  deadline=$((SECONDS + WAIT))
  while :; do
    head="" age="" now="" custody=""
    read -r head age <<<"$(head_and_age)" || true
    read -r now custody <<<"$(last_custody)" || true
    # Only a line after the recorded stop is the new process's. Without a
    # record (this version was already running) any line does.
    if [ -n "$started" ] && ! [[ "$now" > "$started" ]]; then custody=""; fi
    # The node refreshes its reported head only every half minute or so: the
    # head before the stop can be old, and the first one after the start can be
    # read from the database. Only a rise after the start shows new blocks.
    if [ -n "$head" ] && [ -z "$first" ]; then first=$head; fi
    if [ -n "$head" ] && [ "$head" -gt "$before" ] && [ "$head" -gt "$first" ] && [ "$age" -le "$MAX_HEAD_AGE" ] \
      && { [ -n "$custody" ] || [ -z "$started" ]; }; then break; fi
    if [ "$SECONDS" -ge "$deadline" ] && ! systemctl is-active --quiet "$VALIDATOR"; then
      die "THE VALIDATOR IS DOWN: $VALIDATOR does not stay active with $REV. The election task was NOT started by this run. Tell the coordinator now and send: journalctl -u $VALIDATOR -n 50"
    fi
    [ "$SECONDS" -lt "$deadline" ] || die "after $WAIT s: head '${head:-unknown}' (before: $before), age '${age:-unknown}' s, custody '${custody:-not logged}'. The election task was NOT started by this run. Leave the validator running and tell the coordinator."
    sleep "$POLL"
  done
  if [ -n "$old_id" ] && [ "$old_id" != - ] && [ "$custody" != "$old_id" ]; then
    die "custody names $custody, before the upgrade it was $old_id. The election task was NOT started by this run. Tell the coordinator."
  fi
  systemctl is-active --quiet "$VALIDATOR" || die "$VALIDATOR is not active; tell the coordinator"

  if [ "$ELECTIONS_WANTED" = 1 ]; then
    start_elections || die "$ELECTIONS did not start; tell the coordinator before 12:00 UTC"
    # A task that fails while it starts is active only for a moment.
    sleep $((3 * POLL))
    systemctl is-active --quiet "$ELECTIONS" || die "$ELECTIONS does not stay active; tell the coordinator before 12:00 UTC"
    unit=active
  else
    unit="not set up on this host"
  fi
  systemctl is-active --quiet "$VALIDATOR" || die "THE VALIDATOR IS DOWN: $VALIDATOR stopped after its first blocks; tell the coordinator now"
  rm -f "$STATE"
  note "UPGRADE OK, head $head"
  cat <<EOF || true
UPGRADE OK. Paste these lines in your reply to the coordinator:
  commit     $REV
  time       $(date -u +%FT%TZ)
  head       $head
  block      $(block_id)
  custody    ${custody:-not in the current logs}
  validator  active
  elections  $unit
EOF
}

case "$STEP" in
  build) build ;;
  swap) [ -z "$JOBS" ] || die "--jobs applies only to build"; swap ;;
  *) die "unknown step $STEP; use build or swap" ;;
esac
