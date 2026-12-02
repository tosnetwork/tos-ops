# Reproducible validator releases

This is the opt-in release procedure for a ceremony after the December 5,
2026 testnet. Follow the ceremony's approved instructions and pinned tos-ops
revision. A later ceremony can choose this procedure once the owner approves
the build and release evidence.

Local toolchain differences made some builds across twenty-plus validators
disagree even at the same source revision. A pinned build container gives the
team and independent rebuilders the same compilers, linker, system libraries
and package versions. Operators can install the verified release without
building it. Runtime dependencies still come from each validator's host.

## Prepare the builder image

Use a fresh linux/amd64 runner with Docker. Build the image from the checked-in
recipe and the reviewed upstream toolchain bootstrap files. The image uses a
pinned Ubuntu manifest, a signed Ubuntu package snapshot, a pinned LLVM package
version and the upstream-pinned Rust toolchain.

~~~sh
TOS_ROOT=/path/to/tos
TOOLCHAIN_REV=dbbe385b5d8db79ad3556521f1ff17571505c22b
CONTEXT=$(mktemp -d)
mkdir "$CONTEXT/toolchain"
cp testnet/release/Dockerfile testnet/release/gsl-source.sha256 "$CONTEXT/"
(
  set -o pipefail
  git -C "$TOS_ROOT" archive "$TOOLCHAIN_REV" \
    rust-toolchain.toml scripts/install-rust-toolchain.sh \
    scripts/install-llvm-toolchain.sh scripts/keys/apt-llvm-org.asc \
    | tar -xf - -C "$CONTEXT/toolchain"
)
docker build --platform linux/amd64 -t "$BUILDER_TAG" "$CONTEXT"
~~~

Use a registry the ceremony approves. Publish that candidate image after
review and record its linux/amd64 manifest digest. The release builder accepts
`repository@sha256:<digest>` only. The image digest locks all transitive package
versions, and the build records those versions in `PACKAGES`. A toolchain
update requires a new builder image and a new independent comparison.

## Build and publish

Run at the announced tos-ops commit. `OUTPUT` must be a new directory and
`TOS_COMMIT` must be the full tos commit. `BUILDER_IMAGE` is the immutable image
reference above.

~~~sh
testnet/scripts/build-validator-release.sh "$BUILDER_IMAGE" "$TOS_COMMIT" "$OUTPUT" 8
~~~

The builder compiles in a fresh container without host build mounts or caches.
It pins Clang's GCC installation and selects GNU ld.bfd for C/C++. It also pins
the C and C++ compilers and ld.bfd for `tosctl` and creates a clean Cargo target
directory. Keep `evidence/links/` with the build evidence. It records the
compiler-driver invocation and output, and hashes the inputs reported by ld
in encounter order. `release/BUILD-INFO` binds the source commits and builder
image to the files listed in `release/SHA256SUMS`.

`evidence/link-targets.json` maps all six shipped executables and the backend
probe to their link records. Release packaging requires each record to identify
an actual linked output with the same digest as the packaged file.

Before the first rollout, a team build and an independent build on a separate
runner must agree on the six validator executables and the backend probe.
Compare those entries from both `SHA256SUMS` files. Link logs can contain
temporary paths, so use the logs for diagnosis and compare the executable
hashes for the release decision. Keep the two results with the approval
record and exercise the operator procedure on a clean supported host.

Have the authorized release signer detached-sign `release/SHA256SUMS`.
Publish the exact `release/` contents and place `SHA256SUMS.asc` alongside
that directory. Announce the tos commit, release location and expected key
fingerprint through the existing authenticated ceremony channel. Operators
need a trusted keyring obtained through that channel. The source archive
`gsl-source.tar`, licenses and notices accompany the release. Keep previous
digests and releases available for a separately approved rollback.

## Install or reproduce

Get the release and detached signature for the announced revision. Follow
the Ubuntu runtime dependency and hardware requirements in
[the operator guide](../OPERATOR.md). Run these commands only when the
ceremony has selected the published-release workflow.

Keep the unpacked release in a directory writable only by the administrator
who verifies it. On Noble the runtime packages include libreadline8t64,
libjemalloc2, libblas3, libssl3t64, libstdc++6 and libgcc-s1. Install gpgv for
signature verification.

~~~sh
SCRIPTS=/opt/tos-testnet/scripts
python3 "$SCRIPTS/validator_release.py" "$RELEASE" --rev "$TOS_COMMIT" \
  --keyring "$KEYRING" --signature "$SIGNATURE"
sudo "$SCRIPTS/install-node.sh" prepare --role validator --public-ip "$PUBLIC_IP" \
  --release "$RELEASE" --rev "$TOS_COMMIT" \
  --release-keyring "$KEYRING" --release-signature "$SIGNATURE"
sudo "$SCRIPTS/install-tosctl.sh" --release "$RELEASE" --rev "$TOS_COMMIT" \
  --release-keyring "$KEYRING" --release-signature "$SIGNATURE"
sudo python3 "$SCRIPTS/preflight.py" --local --name "$NODE" \
  --role validator --public-ip "$PUBLIC_IP" --out "$PREFLIGHT" \
  --published-release "$RELEASE" --release-rev "$TOS_COMMIT" \
  --release-keyring "$KEYRING" --release-signature "$SIGNATURE"
~~~

Keep the verified release directory available for preflight. Add
`--release "$RELEASE" --release-keyring "$KEYRING" --release-signature "$SIGNATURE"`
to `testnet-operator.py bundle`. Use the usual UDP listener flags for
forwarding seats. Preflight runs the probe and vectors covered by the signature
and records the exact `SHA256SUMS` digest. Its `library-paths` check reports unowned
`libgcc_s` and `libstdc++` paths in common search directories and the loader
cache, with resolved paths and package ownership. A WARN is diagnostic.
The cache and common directories do not show what a running service selected.
Use link evidence for build-time selection and the service's mapped libraries
for runtime selection.

Operators who want to reproduce the build can run the same build command and
compare the executable hashes with the signed list. The published release
remains the comparison target even on a different supported Ubuntu version.

## Coordinator intake

Use the normal preparation intake command with the following three options
in place of `--reference`.

~~~sh
--published-release "$RELEASE" --release-keyring "$KEYRING" --release-signature "$SIGNATURE"
~~~

Intake verifies the signed release first. It compares every bundle against
the same release manifest and tosctl digest, and checks that preflight used
the same signed release. The bundle also reports the hashes of the six
installed executables. The operator's tool measures systemd's effective
`ExecStart` for loaded validator and elections units, and hashes the process
executable when a main PID exists. Before a unit is installed, the tool
checks the standard installed path. These checks describe the host at bundle
creation. The normal network, clock, custody and host checks still apply.
