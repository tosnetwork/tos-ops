#!/usr/bin/env bash
# Build the node binaries from source on the host that will run them. Run as root.
#
#   build-node-binaries.sh --rev <tos commit> --role validator|fullnode|rpc|dht [--jobs N] [--with-dht]
#
# The rpc role is a full node host that also runs the standalone public-RPC
# services: tos-wallet-index reads the full node's database on this host and
# tos-rpc may only reach the index over loopback, so all three run here. Its
# release carries the full node's binaries plus tos-rpc and tos-wallet-index,
# built from one commit (the index must match the source node's version and
# database layout). It needs a tos commit that has the services/ targets.
#
# Every host compiles its own binaries from the pinned tos commit instead of
# receiving them from another machine. A binary built for one CPU can stop
# with SIGILL on another: RocksDB defaults to -march=native, and a build made
# on a newer Xeon used instructions these hosts do not have. The build here
# follows tos CI and targets x86-64-v2 (TOS_ARCH and RocksDB PORTABLE), so a
# provider that live-migrates the VM to an older CPU does not break it either.
#
# Steps: install the prerequisites from tos BUILD.md; install clang-21 with
# tos scripts/install-llvm-toolchain.sh, which checks the apt.llvm.org key
# committed in tos; clone tos at --rev with its submodules; configure a
# production Release build; build the role's targets (a validator also builds
# test-pq-slhdsa-vectors, which stays in the build tree for preflight.py's
# SHA-256 backend check and is not in the release); write
# /var/lib/tos-build/release-<rev>/ with the binaries, SHA256SUMS and
# BUILD-INFO. Install them with `install-node.sh binaries --release <dir> --rev <commit>`.
#
# The source checkout is reused on a rerun only if it is at --rev with no
# local changes; otherwise the script refuses.
set -euo pipefail

TOS_REPO_URL=${TOS_REPO_URL:-https://github.com/tosnetwork/tos.git}
WORK=/var/lib/tos-build
REV="" ROLE="" JOBS="" WITH_DHT=0 PINNED_BUILDER=0
die() { echo "build-node-binaries: $*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "run as root"
while [ $# -gt 0 ]; do
  case "$1" in
    --rev) REV=$2; shift 2 ;;
    --role) ROLE=$2; shift 2 ;;
    --jobs) JOBS=$2; shift 2 ;;
    --with-dht) WITH_DHT=1; shift ;;
    --pinned-builder) PINNED_BUILDER=1; shift ;;
    *) die "unknown option $1" ;;
  esac
done
[[ "$REV" =~ ^[0-9a-f]{40}$ ]] || die "--rev must be a full 40-character commit id"
case "$ROLE" in
  validator|fullnode) TARGETS=(validator-engine validator-engine-console lite-client generate-random-id tos-pq-consensus-key) ;;
  rpc) TARGETS=(validator-engine validator-engine-console lite-client generate-random-id tos-pq-consensus-key tos-rpc tos-wallet-index) ;;
  dht) TARGETS=(dht-server generate-random-id) ;;
  *) die "--role must be validator, fullnode, rpc or dht" ;;
esac
[ "$WITH_DHT" = 1 ] && TARGETS+=(dht-server)

# One compile job per 2.5 GiB of memory, at most one per core: the large
# translation units need about 2 GiB each.
if [ -z "$JOBS" ]; then
  mem_gib=$(awk '/MemTotal/ {print int($2 / 1048576)}' /proc/meminfo)
  JOBS=$(( mem_gib * 2 / 5 ))
  [ "$JOBS" -ge 1 ] || JOBS=1
  [ "$JOBS" -le "$(nproc)" ] || JOBS=$(nproc)
fi

export DEBIAN_FRONTEND=noninteractive
if [ "$PINNED_BUILDER" = 0 ]; then
  apt-get update -qq
  apt-get install -y -qq \
    build-essential git cmake ninja-build ccache autoconf automake libtool texinfo \
    pkg-config python3 python3-dev libgflags-dev libreadline-dev libgsl-dev libblas-dev \
    libgslcblas0 libjemalloc-dev libssl-dev libgmp-dev gperf gawk wget curl lsb-release \
    software-properties-common gnupg >/dev/null
fi

install -d -m 0755 "$WORK"
SRC=$WORK/tos
if [ "$PINNED_BUILDER" = 1 ]; then
  [ ! -e "$SRC" ] || die "the release builder needs a fresh source directory"
  git init -q "$SRC"
  git -C "$SRC" remote add origin "$TOS_REPO_URL"
  git -C "$SRC" fetch -q --depth=1 origin "$REV"
elif [ -d "$SRC/.git" ]; then
  git -C "$SRC" fetch -q origin
  [ -z "$(git -C "$SRC" status --porcelain)" ] || die "$SRC has local changes"
else
  git clone -q "$TOS_REPO_URL" "$SRC"
fi
git -C "$SRC" -c advice.detachedHead=false checkout -q "$REV"
[ "$(git -C "$SRC" rev-parse HEAD)" = "$REV" ] || die "checkout is not at $REV"
git -C "$SRC" submodule sync -q --recursive
git -C "$SRC" submodule update -q --init --recursive
# Build timestamps embedded in third-party code (OpenSSL's "built on", which
# its configure step writes while cmake configures) take the commit time, so
# every host builds the same bytes from one commit and toolchain and the
# hosts' SHA256SUMS can be compared.
SOURCE_DATE_EPOCH=$(git -C "$SRC" log -1 --format=%ct "$REV")
export SOURCE_DATE_EPOCH

TOOLCHAIN=()
if [ "$PINNED_BUILDER" = 1 ]; then
  [ "$ROLE" = validator ] || die "--pinned-builder requires --role validator"
  : "${TOS_LINK_TRACE_DIR:?set by the validator release builder}"
  launcher="$(dirname "$(realpath "$0")")/trace-release-link.py"
  gcc_dir=/usr/lib/gcc/x86_64-linux-gnu/13
  TOOLCHAIN=(
    "-DCMAKE_C_FLAGS=--gcc-install-dir=$gcc_dir"
    "-DCMAKE_CXX_FLAGS=--gcc-install-dir=$gcc_dir"
    "-DCMAKE_EXE_LINKER_FLAGS=--ld-path=/usr/bin/ld.bfd"
    "-DCMAKE_SHARED_LINKER_FLAGS=--ld-path=/usr/bin/ld.bfd"
    "-DCMAKE_MODULE_LINKER_FLAGS=--ld-path=/usr/bin/ld.bfd"
    "-DCMAKE_C_LINKER_LAUNCHER=$launcher"
    "-DCMAKE_CXX_LINKER_LAUNCHER=$launcher"
    -DTOS_USE_LLD=OFF
  )
  export CCACHE_DISABLE=1
else
  command -v clang++-21 >/dev/null || bash "$SRC/scripts/install-llvm-toolchain.sh" 21
fi

BUILD=$WORK/build-$REV
# Link GSL statically, as the release does, when the source defines the
# option; the binaries then need no GSL package on any supported Ubuntu. The
# build record claims it only after the build proves it (below).
STATIC_GSL=()
if grep -q '^option(TOS_STATIC_GSL ' "$SRC/CMakeLists.txt"; then
  STATIC_GSL=(-DTOS_STATIC_GSL=ON)
fi
cmake -S "$SRC" -B "$BUILD" -G Ninja "${STATIC_GSL[@]}" "${TOOLCHAIN[@]}" \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_C_COMPILER=clang-21 -DCMAKE_CXX_COMPILER=clang++-21 \
  -DTOS_ARCH=x86-64-v2 -DPORTABLE=x86-64-v2 \
  -DTOS_USE_JEMALLOC=ON -DTOS_PRODUCTION_BUILD=ON >"$WORK/cmake-$REV.log"
echo "building ${TARGETS[*]} with $JOBS jobs"
cmake --build "$BUILD" --parallel "$JOBS" --target "${TARGETS[@]}" >"$WORK/build-$REV.log" 2>&1 \
  || die "build failed; see $WORK/build-$REV.log"
if [ "$ROLE" = validator ]; then
  # Not part of the release: preflight.py runs it from this build tree, built
  # from the same commit and configuration as the node, to show which SHA-256
  # backend the node selects on this host (tos doc/Validator.md, "CPU
  # instruction set"; the node does not check it at start-up).
  cmake --build "$BUILD" --parallel "$JOBS" --target test-pq-slhdsa-vectors >>"$WORK/build-$REV.log" 2>&1 \
    || die "building test-pq-slhdsa-vectors failed; see $WORK/build-$REV.log"
fi

STATIC_GSL_FLAG=""
if [ "${#STATIC_GSL[@]}" -gt 0 ]; then
  # An unused -D is cached as UNINITIALIZED, not BOOL, so this proves the
  # source honoured the option.
  grep -qx 'TOS_STATIC_GSL:BOOL=ON' "$BUILD/CMakeCache.txt" \
    || die "TOS_STATIC_GSL was requested but the build did not take it"
  STATIC_GSL_FLAG=" TOS_STATIC_GSL=ON"
fi

declare -A PATHS=(
  [validator-engine]=validator-engine/validator-engine
  [validator-engine-console]=validator-engine-console/validator-engine-console
  [lite-client]=lite-client/lite-client
  [generate-random-id]=utils/generate-random-id
  [tos-pq-consensus-key]=crypto/pq/tos-pq-consensus-key
  [dht-server]=dht-server/dht-server
  [tos-rpc]=services/tos-rpc
  [tos-wallet-index]=services/tos-wallet-index
)
OUT=$WORK/release-$REV
rm -rf "$OUT.tmp"
install -d -m 0755 "$OUT.tmp"
for t in $(printf '%s\n' "${TARGETS[@]}" | sort -u); do
  install -m 0755 "$BUILD/${PATHS[$t]}" "$OUT.tmp/$t"
  if [ -n "$STATIC_GSL_FLAG" ]; then
    needed=$(readelf -d "$OUT.tmp/$t") || die "readelf cannot read $t"
    if grep -q 'NEEDED.*libgsl' <<<"$needed"; then
      die "$t links GSL dynamically although the build is static-GSL"
    fi
  fi
done
(cd "$OUT.tmp" && sha256sum $(ls | grep -v -E '^(SHA256SUMS|BUILD-INFO)$') > SHA256SUMS)
{
  echo "tos_revision $REV"
  echo "host $(hostname)"
  echo "cpu $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2- | sed 's/^ //')"
  echo "compiler $(clang++-21 --version | head -1)"
  echo "build_os $(. /etc/os-release && echo "$PRETTY_NAME")"
  echo "flags TOS_ARCH=x86-64-v2 PORTABLE=x86-64-v2 TOS_PRODUCTION_BUILD=ON TOS_USE_JEMALLOC=ON Release$STATIC_GSL_FLAG"
  if [ "$PINNED_BUILDER" = 1 ]; then
    echo "built $(date -ud "@$SOURCE_DATE_EPOCH" +%FT%TZ)"
  else
    echo "built $(date -u +%FT%TZ)"
  fi
} > "$OUT.tmp/BUILD-INFO"
rm -rf "$OUT"
mv "$OUT.tmp" "$OUT"
"$OUT/$(printf '%s\n' "${TARGETS[@]}" | head -1)" -V | head -1
echo "release $OUT"
