#!/usr/bin/env bash
# Make the host's clock follow NTP over IPv4, and prove it does. Run as root, first, on every
# testnet or production host (install-node.sh prepare calls it before anything else).
#
#   setup-time.sh [EXTRA_SERVER ...]
#
# Without an argument the extra servers are those an earlier run added, or ntp.nict.jp on the
# first run, so install-node.sh prepare keeps the servers the operator chose.
#
# Why: on the first testnet hosts ntpsec was installed and "active", and the kernel reported
# NTPSynchronized=yes, but ntpd had no server at all. The VMs carry IPv6 addresses without a
# working IPv6 path; ntpd chose IPv6 servers, unlinked them, and kept nothing. The clocks were
# right only because the hypervisor kept them right, with nothing to correct a drift or a
# migration. Consensus timeouts and key validity (valid_from / expire_at) read the wall clock.
#
# Steps, each idempotent:
#   1. install ntpsec if no ntpd is present; stop and disable systemd-timesyncd and chrony so
#      only one daemon disciplines the clock;
#   2. run ntpd with -4 (IPv4 only: nodes announce IPv4 addresses, and IPv6 may not route);
#   3. add the extra servers (a nearby stratum-1 server by default) beside the distribution pool,
#      and give every `server` line -4: the option of step 2 does not reach the name lookup, so
#      on a host with IPv6 a name can resolve to an IPv6 address that ntpd then never asks;
#   4. restart ntpsec and wait up to 90 s until ntpd has selected a reachable server ("*" in
#      `ntpq -pn`). Exit 1 if it has not, naming what to check. Within the same 90 s the extra
#      servers must answer too; one that does not is named in a warning, and the exit is still 0
#      because the clock follows another server.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "setup-time: run as root" >&2; exit 1; }
SERVERS=("$@")
DEFAULTS=/etc/default/ntpsec
CONF=/etc/ntpsec/ntp.conf
ADDED="# Nearby servers added by setup-time.sh (IPv4)"
if [ ${#SERVERS[@]} -eq 0 ] && [ -f "$CONF" ]; then
  while read -r server; do SERVERS+=("$server"); done < <(awk -v added="$ADDED" '
    $0 == added { on = 1; next }
    on && $1 == "server" { gsub(/"/, ""); print ($2 == "-4" ? $3 : $2); next }
    { on = 0 }' "$CONF" | sort -u)
fi
[ ${#SERVERS[@]} -gt 0 ] || SERVERS=(ntp.nict.jp)

if ! command -v ntpd >/dev/null; then
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ntpsec >/dev/null
fi
for other in systemd-timesyncd chrony; do
  if systemctl is-enabled --quiet "$other" 2>/dev/null || systemctl is-active --quiet "$other" 2>/dev/null; then
    systemctl disable --now "$other" >/dev/null 2>&1 || true
    echo "setup-time: disabled $other (ntpsec disciplines the clock)"
  fi
done

[ -f "$DEFAULTS.orig" ] || cp "$DEFAULTS" "$DEFAULTS.orig"
[ -f "$CONF.orig" ] || cp "$CONF" "$CONF.orig"
python3 - "$DEFAULTS" "$CONF" "$ADDED" "${SERVERS[@]}" <<'EOF'
import re
import sys
from pathlib import Path

defaults, conf, added, servers = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4:]
text = defaults.read_text()
match = re.search(r'^NTPD_OPTS="([^"]*)"', text, re.M)
if match is None:
    text = text.rstrip("\n") + '\nNTPD_OPTS="-4 -g -N"\n'
elif "-4" not in match.group(1).split():
    text = text[: match.start(1)] + "-4 " + match.group(1) + text[match.end(1) :]
defaults.write_text(text)

lines = conf.read_text()
# A line that already chooses its address family, or names an IPv6 address, stays as it is.
lines = re.sub(r"^([ \t]*server[ \t]+)(?!-|\S*:)(?=\S)", r"\1-4 ", lines, flags=re.M)
missing = [s for s in servers if not re.search(rf"^[ \t]*server[ \t]+-4[ \t]+\"?{re.escape(s)}\"?(?!\S)", lines, re.M)]
if missing:
    lines = lines.rstrip("\n") + f"\n\n{added}\n"
    lines += "".join(f"server -4 {s} iburst\n" for s in missing)
conf.write_text(lines)
EOF

systemctl enable ntpsec >/dev/null 2>&1
systemctl restart ntpsec
# Ask ntpd over IPv4 loopback: with -4 it does not listen on ::1, and "localhost" (ntpq's
# default host) may resolve to ::1 first.
NTPQ_HOST=127.0.0.1
# The time limit runs on the uptime: ntpd may step the wall clock while this waits. `left` is
# never 0, so that a last query still gets a second.
uptime_seconds() { cut -d. -f1 /proc/uptime; }
deadline=$(($(uptime_seconds) + 90))
expired() { [ "$(uptime_seconds)" -ge "$deadline" ]; }
left() {
  local seconds=$((deadline - $(uptime_seconds)))
  echo $((seconds > 0 ? seconds : 1))
}
ask() { timeout "$(left)" ntpq "$@" "$NTPQ_HOST" 2>/dev/null; }
# The extra servers, by name or address, that have not answered a single request yet. Fails if
# ntpd could not be asked about every association: that says nothing about the servers.
silent_servers() {
  local list assoc answer answers="" server addresses
  list=$(ask -c associations | awk '$2 ~ /^[0-9]+$/ {print $2}') || return 1
  [ -n "$list" ] || return 1
  for assoc in $list; do
    ! expired || return 1
    answer=$(ask -c "rv $assoc srchost,srcadr,reach" | tr '\n' ' ') || return 1
    [[ "$answer" == *reach=* ]] || return 1
    answers+=$answer$'\n'
  done
  # ntpd asks an address only once: when the pool already uses the address of a named server,
  # the name's own association stays empty. So the name's addresses count as well.
  for server in "${SERVERS[@]}"; do
    ! expired || return 1
    # A lookup cut off by the limit says nothing; any other failure means no such name.
    addresses=$(timeout "$(left)" getent ahostsv4 "$server" | awk '{print $1}' | sort -u | tr '\n' ' ') \
      || { [ $? -ne 124 ] || return 1; addresses=""; }
    awk -v name="srchost=\"$server\"" -v addresses="$addresses" '
      BEGIN { split(addresses, list, " "); for (i in list) wanted["srcadr=" list[i] ","] }
      /reach=0+([, ]|$)/ { next }
      index($0, name) { found = 1 }
      { for (i = 1; i <= NF; i++) if ($i in wanted) found = 1 }
      END { exit !found }' <<<"$answers" || echo "$server"
  done
}
# What the last complete round of queries showed; a round that the limit cuts short adds nothing.
asked=0 silent=""
while :; do
  pause=$(left)
  sleep $((pause < 5 ? pause : 5))
  selected=$(ask -pn | awk '/^\*/ {print $1 " offset " $9 " ms"}') || selected=""
  if [ -n "$selected" ]; then
    if answer=$(silent_servers); then asked=1 silent=$answer; fi
    if { [ "$asked" = 0 ] || [ -n "$silent" ]; } && ! expired; then continue; fi
    reachable=$(ask -pn | awk 'NR > 2 && $1 !~ /POOL|DNS/ && $7 != "0"' | wc -l) || reachable="?"
    echo "setup-time: ntpd IPv4, $reachable reachable servers, selected ${selected#\*}"
    if [ "$asked" = 0 ]; then
      echo "setup-time: WARNING: ntpd did not say whether ${SERVERS[*]} answered; look at: ntpq -pn $NTPQ_HOST" >&2
    elif [ -n "$silent" ]; then
      echo "setup-time: WARNING: no answer from ${silent//$'\n'/ }; the clock follows other servers. Check the name and outbound UDP 123, or name another nearby server" >&2
    fi
    exit 0
  fi
  ! expired || break
done
echo "setup-time: ntpd selected no server within 90 s; check outbound UDP 123 and DNS:" >&2
ask -pn >&2 || true
exit 1
