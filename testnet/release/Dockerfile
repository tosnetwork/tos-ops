FROM ubuntu@sha256:b7521181b30c566b297c6b60a0a59124213353c05552c67c76285ffef2866486

ARG DEBIAN_FRONTEND=noninteractive
# Ubuntu publishes a signed archive snapshot and apt.llvm.org publishes this
# exact toolchain build. Operators use the resulting image by its OCI digest.
ARG UBUNTU_SNAPSHOT=20261202T180000Z
ARG LLVM_VERSION=1:21.1.8~++20251221032922+2078da43e25a-1~exp1~20251221153059.70
COPY toolchain/ /opt/tos-toolchain/

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates=20240203 \
      openssl=3.0.13-0ubuntu3.17 libssl3t64=3.0.13-0ubuntu3.17 \
    && printf '%s\n' \
      "deb [check-valid-until=no] https://snapshot.ubuntu.com/ubuntu/$UBUNTU_SNAPSHOT noble main universe" \
      "deb [check-valid-until=no] https://snapshot.ubuntu.com/ubuntu/$UBUNTU_SNAPSHOT noble-updates main universe" \
      "deb [check-valid-until=no] https://snapshot.ubuntu.com/ubuntu/$UBUNTU_SNAPSHOT noble-security main universe" \
      > /etc/apt/sources.list \
    && rm -f /etc/apt/sources.list.d/ubuntu.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
      autoconf automake binutils build-essential cmake curl g++-13 gawk gcc-13 \
      git gnupg gperf libblas-dev libgflags-dev libgmp-dev libgsl-dev=2.7.1+dfsg-6ubuntu2 \
      libjemalloc-dev libreadline-dev libssl-dev libtool ninja-build pkg-config python3 \
      python3-dev texinfo wget xz-utils zlib1g-dev \
    && bash /opt/tos-toolchain/scripts/install-llvm-toolchain.sh --check-key \
      /opt/tos-toolchain/scripts/keys/apt-llvm-org.asc \
    && gpg --batch --dearmor -o /usr/share/keyrings/apt-llvm-org.gpg \
      /opt/tos-toolchain/scripts/keys/apt-llvm-org.asc \
    && printf '%s\n' \
      'deb [signed-by=/usr/share/keyrings/apt-llvm-org.gpg] https://apt.llvm.org/noble/ llvm-toolchain-noble-21 main' \
      > /etc/apt/sources.list.d/apt-llvm-org.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends "clang-21=$LLVM_VERSION" \
      "lld-21=$LLVM_VERSION" "llvm-21=$LLVM_VERSION" \
    && rm -rf /var/lib/apt/lists/*

ENV RUSTUP_HOME=/opt/rust/rustup CARGO_HOME=/opt/rust/cargo
RUN bash /opt/tos-toolchain/scripts/install-rust-toolchain.sh \
    && /opt/rust/cargo/bin/rustc +1.100.0 --version

# The validator links GSL statically. Keep its corresponding source available
# for the release, using the same Ubuntu source and hashes as the tos workflow.
COPY gsl-source.sha256 /opt/tos-toolchain/gsl-source.sha256
RUN mkdir /opt/gsl-source \
    && cd /opt/gsl-source \
    && while read -r digest file; do \
      curl -fSsL --retry 3 "https://archive.ubuntu.com/ubuntu/pool/universe/g/gsl/$file" -o "$file"; \
    done < /opt/tos-toolchain/gsl-source.sha256 \
    && sha256sum --check --strict /opt/tos-toolchain/gsl-source.sha256

ENV PATH=/opt/rust/cargo/bin:/usr/sbin:/usr/bin:/sbin:/bin
