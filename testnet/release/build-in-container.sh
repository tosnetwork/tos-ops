#!/usr/bin/env bash
set -euo pipefail

REV=$1 IMAGE=$2 OPS_REV=$3 JOBS=$4
export LC_ALL=C TZ=UTC HOME=/root
export TOS_REPO_URL=https://github.com/tosnetwork/tos.git
export TOS_LINK_TRACE_DIR=/output/evidence/links
WORK=/var/lib/tos-build
SRC=$WORK/tos
RELEASE=$WORK/release-$REV
[[ "$(dpkg --print-architecture)" = amd64 ]]
[[ ! -e "$WORK" ]]
mkdir -p "$TOS_LINK_TRACE_DIR"
trap 'for log in "$WORK/cmake-$REV.log" "$WORK/build-$REV.log"; do
  if [ -f "$log" ]; then tail -n 60 "$log" >&2; fi
done' ERR

# Both recipes use fresh paths and skip tool installation in this mode.
bash /build-node-binaries.sh --pinned-builder --role validator --rev "$REV" --jobs "$JOBS"
bash /build-tosctl.sh --pinned-builder --rev "$REV" --jobs "$JOBS"
install -m 0755 "$WORK/tosctl" "$RELEASE/tosctl"
install -m 0755 "$WORK/build-$REV/crypto/pq/test-pq-slhdsa-vectors" "$RELEASE/test-pq-slhdsa-vectors"
install -m 0644 "$SRC/test/pq-slhdsa/slh-verify-vectors.txt" "$RELEASE/slh-verify-vectors.txt"
install -m 0644 "$SRC/LICENSE" "$SRC/THIRD_PARTY_NOTICES.md" "$RELEASE/"
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime=@0 \
  -C /opt/gsl-source -cf "$RELEASE/gsl-source.tar" .
dpkg-query -W -f='${binary:Package}\t${Version}\n' | sort > "$RELEASE/PACKAGES"
{
  echo "source validator-release"
  echo "builder_image $IMAGE"
  echo "tos_ops_revision $OPS_REV"
  echo "rust_toolchain 1.100.0"
} >> "$RELEASE/BUILD-INFO"
python3 /check-release-links.py "$TOS_LINK_TRACE_DIR" "$WORK/build-$REV" \
  "$WORK/tosctl-release-target/x86_64-unknown-linux-gnu/release" "$RELEASE" \
  > /output/evidence/link-targets.json
(cd "$RELEASE" && find . -maxdepth 1 -type f ! -name SHA256SUMS -printf '%f\n' | sort \
  | xargs sha256sum > SHA256SUMS)
(cd "$RELEASE" && sha256sum --check --strict --quiet SHA256SUMS)
mv "$RELEASE" /output/release
