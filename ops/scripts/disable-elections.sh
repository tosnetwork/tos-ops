#!/usr/bin/env bash
# Stop new stakes for a validator at the end of a round. Run as root.
#
#   disable-elections.sh --name NAME
#
# The counterpart of enable-elections.sh, for OPERATOR.md "Stop staking and
# leave at the end of a round". It disables elections for node NAME in tosctl's
# configuration (tosctl config elections disable, as the user tos-ctl), reads
# the binding back and refuses unless it is disabled, then restarts
# tos-testnet-elections.service: with the file vault the running task cannot
# apply the change by itself (its journal shows "failed to reopen vault") and
# would stake again in the next election.
#
# It never stops either unit. The election task, disabled for new stakes, is
# what recovers the stakes already at the Elector to the pool, and it asks for
# them only while an election is open; the validator keeps its duties until the
# end of the last term it staked for. Both must keep running until the
# coordinator confirms every held stake is back.
#
# Then it reads what the task has logged since the restart, for up to 90 s:
# success is "no active elections" or "elections are finished" (no election
# open) or "node [NAME] skip elections: excluded=true" (an election open);
# "failed to reopen vault", "node [NAME] participate in elections",
# "node [NAME] skip elections: excluded=false", an inactive unit or none of
# these lines is a failure the operator reports to the coordinator before the
# next election opens. Running it again on a disabled binding does the same
# steps and succeeds the same way.
#
# TOS_INSTALL_PREFIX roots /etc/tos and /var/lib/tos-ctl under a directory and
# TOS_DISABLE_ELECTIONS_WAIT shortens the wait (seconds), for the tests only.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
USER_NAME=tos-ctl
PREFIX=${TOS_INSTALL_PREFIX:-}
ENV_FILE=$PREFIX/etc/tos/tosctl.env
DIR=$PREFIX/var/lib/tos-ctl
WAIT=${TOS_DISABLE_ELECTIONS_WAIT:-90}
POLL=5
NAME=""
die() { echo "disable-elections: $*" >&2; exit 1; }
as_ctl() { runuser -u "$USER_NAME" -- "$@"; }
# The task's log lines carry colour codes.
plain() { python3 -c 'import re,sys; sys.stdout.write(re.sub(r"\x1b\[[0-9;]*m", "", sys.stdin.read()))'; }
tell() {
  die "$* Keep ${TOS_UNIT_PREFIX}elections and ${TOS_UNIT_PREFIX}validator running, and tell the coordinator before the next election opens."
}

if [ -n "$PREFIX" ] && [ "$(/usr/bin/id -u)" = 0 ]; then die "TOS_INSTALL_PREFIX is for unprivileged tests only; unset it"; fi
[ "$(id -u)" = 0 ] || die "run as root"
# The units carry the names of the network this host runs (host-naming.sh).
# shellcheck disable=SC1091
. "$HERE/host-naming.sh"
load_host_naming
UNIT=${TOS_UNIT_PREFIX}elections.service
while [ $# -gt 0 ]; do
  case "$1" in
    --name)
      [ $# -ge 2 ] || die "--name needs a value"
      NAME=$2; shift 2 ;;
    *) die "unknown option $1" ;;
  esac
done
[[ "$NAME" =~ ^[a-z0-9][a-z0-9-]{0,30}$ ]] || die "--name must be lower-case letters, digits and dashes"
[[ "$WAIT" =~ ^[0-9]{1,4}$ ]] || die "TOS_DISABLE_ELECTIONS_WAIT must be a whole number of seconds"
[ -f "$ENV_FILE" ] || die "$ENV_FILE is missing; this host was never set up for elections (init-operator.sh)"
[ -d "$DIR" ] || die "$DIR is missing; this host was never set up for elections (init-operator.sh)"
set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a
[ -n "${CONFIG_PATH:-}" ] || die "$ENV_FILE does not set CONFIG_PATH"
[ -f "$CONFIG_PATH" ] || die "tosctl's configuration $CONFIG_PATH is missing"
cd "$DIR"
python3 -c 'import json,sys; c=json.load(open(sys.argv[1])); sys.exit(0 if c.get("pools", {}).get("pool-" + sys.argv[2]) else 1)' \
  "$CONFIG_PATH" "$NAME" || die "pool-$NAME is not configured on this host; check --name"
python3 -c 'import json,sys; c=json.load(open(sys.argv[1])); sys.exit(0 if isinstance(c.get("bindings", {}).get(sys.argv[2]), dict) else 1)' \
  "$CONFIG_PATH" "$NAME" || die "node $NAME has no binding on this host; check --name"

as_ctl tosctl config elections disable "$NAME" \
  || die "tosctl did not disable elections for $NAME (above); nothing was restarted"
python3 -c 'import json,sys; c=json.load(open(sys.argv[1])); sys.exit(0 if c["bindings"][sys.argv[2]].get("enable") is False else 1)' \
  "$CONFIG_PATH" "$NAME" \
  || die "tosctl's configuration does not read back elections disabled for $NAME; nothing was restarted"

# Only what the restarted task logs counts: the old process may have logged
# "failed to reopen vault" a moment ago, which the restart cures.
since=$(date +%s)
systemctl restart "$UNIT" || tell "systemctl restart $UNIT failed."
invocation=$(systemctl show -p InvocationID --value "$UNIT" 2>/dev/null || true)
journal() {
  if [[ "$invocation" =~ ^[0-9a-f]{32}$ ]]; then
    journalctl --since "@$since" "_SYSTEMD_INVOCATION_ID=$invocation" --no-pager -o cat
  else
    journalctl -u "$UNIT" --since "@$since" --no-pager -o cat
  fi | plain
}

node="node \\[$NAME\\]"
failure="failed to reopen vault|$node participate in elections|$node skip elections: excluded=false"
success="no active elections|elections are finished|$node skip elections: excluded=true"
start=$SECONDS
while :; do
  log=$(journal || true)
  found=$(grep -E "$failure" <<<"$log" | tail -3 | cut -c1-200 || true)
  if [ -n "$found" ]; then
    echo "$found" >&2
    tell "the election task logged the above since the restart; elections may not be disabled for $NAME."
  fi
  found=$(grep -E "$success" <<<"$log" | tail -3 | cut -c1-200 || true)
  if [ -n "$found" ]; then
    systemctl is-active --quiet "$UNIT" || tell "$UNIT is not active after the restart."
    echo "$found"
    break
  fi
  [ $((SECONDS - start)) -lt "$WAIT" ] || {
    state=$(systemctl is-active "$UNIT" 2>/dev/null || true)
    journalctl -u "$UNIT" -n 30 --no-pager -o cat | plain | cut -c1-200 >&2 || true
    tell "the election task ($state) reported neither 'no active elections', 'elections are finished' nor 'skip elections: excluded=true' for $NAME within $WAIT s of the restart."
  }
  sleep "$POLL"
done

as_ctl tosctl config elections show
cat <<EOF
disable-elections: elections are disabled for $NAME and the election task applied it.
  - Keep both services running: do not stop ${TOS_UNIT_PREFIX}elections or
    ${TOS_UNIT_PREFIX}validator. The task recovers your held stakes to the pool.
  - Your last stake returns when the next election opens, after the hold period.
  - Wait for the coordinator's confirmation that your pool is in no current or
    pending set and that every held stake is back in the pool.
  - Do not retire this host without the coordinator's approval.
EOF
