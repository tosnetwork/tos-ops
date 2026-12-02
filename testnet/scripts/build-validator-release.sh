#!/usr/bin/env bash
# Build an unsigned validator release from a reviewed immutable builder image.
set -euo pipefail

usage() {
  echo 'usage: build-validator-release.sh IMAGE@sha256:DIGEST TOS_COMMIT NEW_OUTPUT_DIR [JOBS]' >&2
  exit 2
}

[[ $# = 3 || $# = 4 ]] || usage
IMAGE=$1 REV=$2 OUT=$3 JOBS=${4:-4}
[[ "$IMAGE" =~ ^[^[:space:]@]+@sha256:[0-9a-f]{64}$ ]] || usage
[[ "$REV" =~ ^[0-9a-f]{40}$ && "$JOBS" =~ ^[1-9][0-9]*$ ]] || usage
[ ! -e "$OUT" ] && [ ! -L "$OUT" ] || { echo "$OUT already exists" >&2; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
OPS_REV=$(git -C "$HERE" rev-parse HEAD)
git -C "$HERE" diff --quiet HEAD -- build-node-binaries.sh build-tosctl.sh \
  trace-release-link.py build-validator-release.sh ../release || {
  echo "commit the release recipe before running it" >&2
  exit 1
}
STAGE=$(mktemp -d "$(dirname "$OUT")/.validator-release.XXXXXX")
CONTAINER=
cleanup() {
  if [ -n "$CONTAINER" ]; then docker rm -f "$CONTAINER" >/dev/null; fi
  rm -rf -- "$STAGE"
}
trap cleanup EXIT

docker pull --platform linux/amd64 "$IMAGE"
CONTAINER=$(docker create --platform linux/amd64 --hostname tos-release --entrypoint /bin/bash \
  "$IMAGE" /release-build.sh "$REV" "$IMAGE" "$OPS_REV" "$JOBS")
for script in build-node-binaries.sh build-tosctl.sh trace-release-link.py; do
  docker cp "$HERE/$script" "$CONTAINER:/$script"
done
docker cp "$HERE/../release/build-in-container.sh" "$CONTAINER:/release-build.sh"
docker cp "$HERE/../release/check-release-links.py" "$CONTAINER:/check-release-links.py"
docker start -a "$CONTAINER"
[ "$(docker inspect --format '{{.State.ExitCode}}' "$CONTAINER")" = 0 ]
docker cp "$CONTAINER:/output/." "$STAGE"
# Reserve the destination before exposing the verified output.
mkdir -- "$OUT"
mv -- "$STAGE/release" "$STAGE/evidence" "$OUT/"
echo "Unsigned release and build evidence: $OUT"
