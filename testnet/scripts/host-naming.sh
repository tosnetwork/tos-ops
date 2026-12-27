# shellcheck shell=bash disable=SC2034
# The names a host's services, install tree and firewall table carry. Sourced
# by the host scripts; host_naming.py is the same reader for Python.
#
#   . "$HERE/host-naming.sh"; load_host_naming
#
# A host is a test network host unless the root-owned marker
# /etc/tos/network.env says otherwise. `install-node.sh prepare --network
# mainnet` writes the marker; nothing else does. Without it every name is the
# test network's, exactly as before the marker existed.
#
# The marker holds these four lines and nothing else, in any order:
#   TOS_NETWORK_KIND=mainnet|testnet
#   TOS_UNIT_PREFIX=...      the kind's unit prefix, nothing else is admitted
#   TOS_INSTALL_ROOT=...     the kind's install root, nothing else is admitted
#   TOS_PROFILE=/abs/path    the network profile the host scripts read
# It is read as text and never executed: a line that is not KEY=value of plain
# path characters, an unknown or repeated key, a missing key, or a prefix or
# root that is not the kind's is refused, and so is a marker that is a link,
# that root does not own, or that group or others may write.
#
# load_host_naming sets TOS_NETWORK_KIND, TOS_UNIT_PREFIX, TOS_INSTALL_ROOT,
# TOS_NFT_TABLE, TOS_PROFILE (empty without a marker) and TOS_PROFILE_FILE (the
# profile's path on this host, empty without a marker), then refuses a host
# whose marker is contradicted by installed units or an install tree of the
# other kind. load_host_naming_as KIND is for install-node.sh prepare alone:
# KIND is what a host without a marker is about to become (empty: a test
# network host). A marker always wins over it.
#
# TOS_INSTALL_PREFIX roots the host paths under a directory, for the tests
# that run the scripts unprivileged; a run whose effective uid is 0 refuses it.
#
# Failures go through the caller's die() when it has one.

NAMING_TESTNET_PREFIX=tos-testnet-
NAMING_TESTNET_ROOT=/opt/tos-testnet
NAMING_TESTNET_TABLE=tos_testnet
NAMING_MAINNET_PREFIX=tos-
NAMING_MAINNET_ROOT=/opt/tos
NAMING_MAINNET_TABLE=tos
# Every unit the installers set up, by the name it has after the prefix.
NAMING_UNIT_ROLES=(validator fullnode dht elections wallet-index rpc)
NAMING_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

naming_die() {
  if declare -F die >/dev/null; then die "$@"; fi
  echo "host-naming: $*" >&2
  exit 1
}

# Set the kind's fixed names. $1 = testnet|mainnet.
naming_set_kind() {
  case "$1" in
    testnet)
      TOS_UNIT_PREFIX=$NAMING_TESTNET_PREFIX TOS_INSTALL_ROOT=$NAMING_TESTNET_ROOT
      TOS_NFT_TABLE=$NAMING_TESTNET_TABLE ;;
    mainnet)
      TOS_UNIT_PREFIX=$NAMING_MAINNET_PREFIX TOS_INSTALL_ROOT=$NAMING_MAINNET_ROOT
      TOS_NFT_TABLE=$NAMING_MAINNET_TABLE ;;
    *) naming_die "network kind must be mainnet or testnet, got '$1'" ;;
  esac
  TOS_NETWORK_KIND=$1
}

# Whether a marker owned by uid $1 can be trusted: root's, or, under the
# unprivileged test prefix $2 only, the invoking user's ($3).
naming_owner_trusted() {
  [ "$1" = 0 ] && return 0
  [ -n "$2" ] && [ "$1" = "$3" ]
}

# A profile path as the marker may name it: absolute, plain path characters,
# no empty, `.` or `..` component.
naming_profile_path_ok() {
  local LC_ALL=C
  [[ "$1" =~ ^(/[A-Za-z0-9_-][A-Za-z0-9._-]*)+$ ]]
}

# Read and check the marker $1 written under the test prefix $2 (may be empty).
naming_read_marker() {
  local LC_ALL=C marker=$1 prefix=$2 facts owner mode line key value number=0
  local kind="" unit_prefix="" root="" profile="" seen=" "
  if [ ! -f "$marker" ] || [ -L "$marker" ]; then naming_die "$marker is not a regular file"; fi
  facts=$(stat -c '%u %a' -- "$marker") || naming_die "cannot stat $marker"
  owner=${facts%% *} mode=${facts##* }
  naming_owner_trusted "$owner" "$prefix" "$(/usr/bin/id -u)" \
    || naming_die "$marker is owned by uid $owner, not root; refusing to trust it"
  [[ "$mode" =~ ^[0-7]{3,4}$ ]] || naming_die "cannot read the mode of $marker"
  [ $(( 8#$mode & 8#022 )) -eq 0 ] \
    || naming_die "$marker (mode $mode) is writable by group or others; refusing to trust it"
  while IFS= read -r line || [ -n "$line" ]; do
    number=$((number + 1))
    [[ "$line" =~ ^([A-Z_]+)=([A-Za-z0-9/._-]*)$ ]] \
      || naming_die "$marker line $number is not KEY=value of plain path characters"
    key=${BASH_REMATCH[1]} value=${BASH_REMATCH[2]}
    case "$seen" in *" $key "*) naming_die "$marker names $key twice" ;; esac
    seen="$seen$key "
    case "$key" in
      TOS_NETWORK_KIND) kind=$value ;;
      TOS_UNIT_PREFIX) unit_prefix=$value ;;
      TOS_INSTALL_ROOT) root=$value ;;
      TOS_PROFILE) profile=$value ;;
      *) naming_die "$marker has the unknown key $key" ;;
    esac
  done < "$marker"
  for key in TOS_NETWORK_KIND TOS_UNIT_PREFIX TOS_INSTALL_ROOT TOS_PROFILE; do
    case "$seen" in *" $key "*) ;; *) naming_die "$marker lacks $key" ;; esac
  done
  case "$kind" in
    mainnet|testnet) ;;
    *) naming_die "$marker: TOS_NETWORK_KIND must be mainnet or testnet, got '$kind'" ;;
  esac
  naming_set_kind "$kind"
  [ "$unit_prefix" = "$TOS_UNIT_PREFIX" ] \
    || naming_die "$marker: a $kind host's unit prefix is $TOS_UNIT_PREFIX, not '$unit_prefix'"
  [ "$root" = "$TOS_INSTALL_ROOT" ] \
    || naming_die "$marker: a $kind host's install root is $TOS_INSTALL_ROOT, not '$root'"
  naming_profile_path_ok "$profile" \
    || naming_die "$marker: TOS_PROFILE must be an absolute path of plain components, got '$profile'"
  TOS_PROFILE=$profile
}

# Refuse a host that carries the other kind's units or install tree: a host is
# one or the other. $1 = the kind this host is (or is about to become), $2 =
# the test prefix. A test network host is not searched for a main network
# install tree: that path is too plain a name to read as evidence. For the
# same reason load_host_naming searches a test network host for mainnet units
# only when a marker says it is one: a host without a marker is left exactly
# as it was before markers existed, whatever unit files it has.
naming_check_host() {
  local kind=$1 units=$2/etc/systemd/system path role
  if [ "$kind" = mainnet ]; then
    for path in "$units/$NAMING_TESTNET_PREFIX"*; do
      [ -e "$path" ] || [ -L "$path" ] || continue
      naming_die "a mainnet host cannot carry the test network unit $path; a host runs one network"
    done
    path=$2$NAMING_TESTNET_ROOT
    if [ -e "$path" ] || [ -L "$path" ]; then
      naming_die "a mainnet host cannot carry the test network install tree $path; a host runs one network"
    fi
    return 0
  fi
  for role in "${NAMING_UNIT_ROLES[@]}"; do
    path=$units/$NAMING_MAINNET_PREFIX$role.service
    if [ -e "$path" ] || [ -L "$path" ]; then
      naming_die "$path is a mainnet unit, but $2/etc/tos/network.env makes this a test network host; a host runs one network"
    fi
  done
}

load_host_naming_as() {
  local prefix=${TOS_INSTALL_PREFIX:-}
  if [ -n "$prefix" ] && [ "$(/usr/bin/id -u)" = 0 ]; then
    naming_die "TOS_INSTALL_PREFIX is for unprivileged tests only; unset it"
  fi
  NAMING_MARKER=$prefix/etc/tos/network.env
  TOS_PROFILE="" TOS_PROFILE_FILE=""
  if [ -e "$NAMING_MARKER" ] || [ -L "$NAMING_MARKER" ]; then
    naming_read_marker "$NAMING_MARKER" "$prefix"
    TOS_PROFILE_FILE=$prefix$TOS_PROFILE
    naming_check_host "$TOS_NETWORK_KIND" "$prefix"
  else
    naming_set_kind "${1:-testnet}"
    [ "$TOS_NETWORK_KIND" != mainnet ] || naming_check_host mainnet "$prefix"
  fi
}

load_host_naming() { load_host_naming_as ""; }

# A unit's name on this host. $1 = validator, fullnode, dht, elections,
# wallet-index or rpc.
naming_unit() { echo "$TOS_UNIT_PREFIX$1.service"; }

# Refuse a profile whose kind is not this host's. $1 = the profile's path.
naming_check_profile() {
  local kind
  kind=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("kind", "testnet"))' "$1") \
    || naming_die "cannot read the network kind of the profile $1"
  [ "$kind" = "$TOS_NETWORK_KIND" ] \
    || naming_die "the profile $1 describes a $kind network, but this is a $TOS_NETWORK_KIND host"
}

# Print the unit $2 (its name on this host) from the unit templates in $1. A
# test network host gets the shipped file; a mainnet host gets the same file
# with only the names rewritten (host_naming.py render).
naming_unit_text() {
  local source=$1/$NAMING_TESTNET_PREFIX${2#"$TOS_UNIT_PREFIX"}
  if [ "$TOS_NETWORK_KIND" = mainnet ]; then
    python3 "$NAMING_HERE/host_naming.py" render "$source"
  else
    cat "$source"
  fi
}

# For a tool that belongs to a test network only. $1 = why it has no place on
# a main network host.
naming_refuse_mainnet() {
  [ "$TOS_NETWORK_KIND" != mainnet ] \
    || naming_die "refused on a mainnet host (${NAMING_MARKER}): $1"
}
