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
# refuses if the node is not healthy, if another node service runs here, or
# outside 02:00-11:30 UTC or within the signing samples (03:55-04:35 and
# 07:55-08:35 UTC); --coordinator-approved lifts only the time check. Then it
# stops the election task and the validator, installs, and starts the
# validator. If installing fails or the script is interrupted, it starts both
# services again. The election task starts only after the node has logged its
# consensus custody, for the same validator id as before if the logs still
# hold it, and its head is recent, above the head before the stop and has risen
# since the start. Run again after a failure: it continues with what is missing.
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
ENGINE=$PREFIX/usr/local/bin/validator-engine
WAIT=${TOS_UPGRADE_WAIT:-300}
POLL=${TOS_UPGRADE_POLL:-5}
VALIDATOR=tos-testnet-validator.service
ELECTIONS=tos-testnet-elections.service
BUILD_UNIT=tos-upgrade-build.service
OTHER_UNITS=(tos-testnet-fullnode tos-testnet-dht tos-testnet-wallet-index tos-testnet-rpc)
BINARIES=(validator-engine validator-engine-console lite-client generate-random-id tos-pq-consensus-key)
MAX_HEAD_AGE=120
BUILD_FREE_GIB=25

# Output may go to a closed SSH session: failing to print must not end a swap.
say() { echo "upgrade-node: $*" 2>/dev/null || true; }
die() { echo "upgrade-node: $*" >&2 || true; exit 1; }

if [ -n "$PREFIX" ] && [ "$(/usr/bin/id -u)" = 0 ]; then die "TOS_INSTALL_PREFIX is for unprivileged tests only; unset it"; fi
[ "$(id -u)" = 0 ] || die "run as root"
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
[[ "$WAIT" =~ ^[0-9]{1,4}$ && "$POLL" =~ ^[0-9]{1,3}$ ]] || die "TOS_UPGRADE_WAIT and TOS_UPGRADE_POLL must be whole seconds"
RELEASE=$WORK/release-$REV

release_ok() { bash "$HERE/check-release.sh" "$RELEASE" "$REV" "${BINARIES[@]}"; }

# "HEAD AGE" of the running node, whole numbers; nothing if either is unknown.
head_and_age() {
  local report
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
  if [ -d "$RELEASE" ] && release_ok 2>/dev/null; then
    say "already built and verified: $RELEASE"
  else
    if ! systemctl is-active --quiet "$BUILD_UNIT"; then
      python3 "$HERE/check-host-disk.py" --min-free-gib "$BUILD_FREE_GIB" >/dev/null \
        || die "less than $BUILD_FREE_GIB GiB is free (or it could not be read); free space first, the node stops at 20 GiB"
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

STOPPED=0
start_elections() {
  # Enabled by enable-elections.sh; a host that never ran it has no task.
  if systemctl is-enabled --quiet "$ELECTIONS"; then systemctl start "$ELECTIONS"; fi
}
restore() {
  [ "$STOPPED" = 1 ] || return 0
  STOPPED=0
  say "NOT UPGRADED OR INTERRUPTED: starting the services again"
  systemctl start "$VALIDATOR" || say "could not start $VALIDATOR; tell the coordinator now"
  start_elections || say "could not start $ELECTIONS; tell the coordinator now"
}

swap() {
  local unit before head age first="" started="" custody="" old_id="" now deadline log
  release_ok || die "no verified release of $REV on this host; run the build step first. Nothing was stopped."
  for unit in "${OTHER_UNITS[@]}"; do
    if systemctl is-active --quiet "$unit"; then
      die "$unit also runs on this host; ask the coordinator for a plan. Nothing was stopped."
    fi
  done
  if "$ENGINE" -V 2>/dev/null | grep -F "$REV" >/dev/null && systemctl is-active --quiet "$VALIDATOR"; then
    say "$REV is already installed and the validator is running; checking it"
    before=0
  else
    if [ "$APPROVED" = 0 ]; then
      time_ok || die "it is $(date -u +%H:%M) UTC: outside 02:00-11:30 UTC or within a signing sample (03:55-04:35, 07:55-08:35). Restart only in your slot. Nothing was stopped."
    fi
    read -r before age <<<"$(head_and_age)" || true
    [ -n "$age" ] || die "the node's head could not be read. If it was started within the last two minutes, wait and run this again; otherwise tell the coordinator. Nothing was stopped."
    [ "$age" -le "$MAX_HEAD_AGE" ] || die "the node is $age s behind; tell the coordinator. Nothing was stopped."
    read -r _ old_id <<<"$(last_custody)" || true
    log=$WORK/swap-$REV.log
    : >"$log" || die "$log cannot be written. Nothing was stopped."
    say "head before the stop: $before"

    # From here on a closed session or Ctrl-C must not leave the node down.
    trap '' HUP INT TERM PIPE
    trap restore EXIT
    started=$(date -u +%FT%T)
    STOPPED=1
    systemctl stop "$ELECTIONS" "$VALIDATOR" || die "the services did not stop"
    bash "$HERE/install-node.sh" binaries --role validator --release "$RELEASE" --rev "$REV" >"$log" 2>&1 \
      || die "install-node.sh refused: $(tail -n 3 "$log")"
    systemctl start "$VALIDATOR" || die "$VALIDATOR did not start"
    STOPPED=0
    say "installed; the validator was started. Waiting for its head (up to $WAIT s)"
  fi
  "$ENGINE" -V | grep -F "$REV" >/dev/null || die "the installed validator-engine does not report $REV; stop here and tell the coordinator"

  deadline=$((SECONDS + WAIT))
  while :; do
    head="" age="" now="" custody=""
    read -r head age <<<"$(head_and_age)" || true
    read -r now custody <<<"$(last_custody)" || true
    # A line of the process before the stop does not count. On a rerun
    # (nothing was stopped) any line does.
    if [ -n "$started" ] && [[ "$now" < "$started" ]]; then custody=""; fi
    # The node refreshes its reported head only every half minute or so: the
    # head before the stop can be old, and the first one after the start can be
    # read from the database. Only a rise after the start shows new blocks.
    if [ -n "$head" ] && [ -z "$first" ]; then first=$head; fi
    if [ -n "$head" ] && [ "$head" -gt "$before" ] && [ "$head" -gt "$first" ] && [ "$age" -le "$MAX_HEAD_AGE" ] \
      && { [ -n "$custody" ] || [ -z "$started" ]; }; then break; fi
    [ "$SECONDS" -lt "$deadline" ] || die "after $WAIT s: head '${head:-unknown}' (before: $before), age '${age:-unknown}' s, custody '${custody:-not logged}'. The election task was NOT started. Leave the validator running and tell the coordinator."
    sleep "$POLL"
  done
  if [ -n "$old_id" ] && [ "$custody" != "$old_id" ]; then
    die "custody names $custody, before the upgrade it was $old_id. The election task was NOT started. Tell the coordinator."
  fi
  systemctl is-active --quiet "$VALIDATOR" || die "$VALIDATOR is not active; tell the coordinator"

  start_elections || die "$ELECTIONS did not start; tell the coordinator before 12:00 UTC"
  if systemctl is-enabled --quiet "$ELECTIONS"; then
    systemctl is-active --quiet "$ELECTIONS" || die "$ELECTIONS is not active; tell the coordinator before 12:00 UTC"
    unit=active
  else
    unit="not set up on this host"
  fi
  cat <<EOF || true
UPGRADE OK. Paste these lines in your reply to the coordinator:
  commit     $REV
  time       $(date -u +%FT%TZ)
  head       $head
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
