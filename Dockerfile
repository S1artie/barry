# syntax=docker/dockerfile:1.20@sha256:26147acbda4f14c5add9946e2fd2ed543fc402884fd75146bd342a7f6271dc1d
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

ARG TARGETARCH
ARG TEST_SUITES_JSON=[]

# This native Debian stage only acquires/extracts foreign package data. It never
# executes an amd64 container, package maintainer script or Android executable.
FROM --platform=$BUILDPLATFORM docker.io/library/debian:trixie-slim@sha256:a72b4433de1cf7d6bae0c4cee74d0547f58601a643b3375f070c51600d63b6b2 AS android-runtime
RUN apt-get update && apt-get install --yes --no-install-recommends \
    python3 ca-certificates dpkg-dev && rm -rf /var/lib/apt/lists/*
COPY tools/container_admin.py /container_admin.py
RUN python3 /container_admin.py download-runtime --output /packages \
    && python3 /container_admin.py prepare-runtime --packages /packages --output /runtime

FROM docker.io/library/ubuntu:26.04@sha256:d66b366dac61b575bee2aef07e9c26e8070096fbe84a3d4d3eb0da069b5d76db AS base-common
ARG BUILDARCH
ARG TARGETARCH
RUN case "$TARGETARCH" in amd64|arm64) ;; *) echo 'Native linux/amd64 or linux/arm64 builder required' >&2; exit 1 ;; esac \
    && if [ "$BUILDARCH" != "$TARGETARCH" ]; then echo "Native linux/$TARGETARCH worker required; found BUILDARCH=$BUILDARCH" >&2; exit 1; fi \
    && apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install --yes --no-install-recommends \
    ca-certificates curl gnupg git tar xz-utils unzip procps tini xdotool util-linux mount passwd \
    python3.14 python3.14-venv python3.14-dev nodejs npm openjdk-17-jdk libatk-wrapper-java-jni \
    build-essential cmake libgl1 libegl1 libopengl0 libfontconfig1 libfreetype6 libdbus-1-3 \
    libx11-xcb1 libxkbcommon0 libxkbcommon-x11-0 libxcb-cursor0 \
    libxcb-icccm4 libxcb-keysyms1 libxcb-image0 libxcb-randr0 \
    libxcb-render-util0 libxcb-shape0 libxcb-shm0 libxcb-sync1 \
    libxcb-xfixes0 libxcb-xinerama0 libxcb-xkb1 xvfb xauth \
    && rm -rf /var/lib/apt/lists/*
RUN set -eu; \
    temporary="$(mktemp -d)"; trap 'rm -rf "$temporary"' EXIT; \
    curl -fsSL https://apt.llvm.org/llvm-snapshot.gpg.key -o "$temporary/llvm.key"; \
    gpg --batch --homedir "$temporary" --with-colons --show-keys "$temporary/llvm.key" > "$temporary/key-info"; \
    fingerprint="$(awk -F: '$1 == "pub" { primary=1; next } primary && $1 == "fpr" { print $10; primary=0 }' "$temporary/key-info")"; \
    if [ "$fingerprint" != 6084F3CF814B57C1CF12EFD515CF4D18AF4F7421 ]; then echo 'Unexpected apt.llvm.org signing key' >&2; exit 1; fi; \
    gpg --batch --homedir "$temporary" --dearmor --output /usr/share/keyrings/llvm-archive-keyring.gpg "$temporary/llvm.key"; \
    printf '%s\n' 'deb [signed-by=/usr/share/keyrings/llvm-archive-keyring.gpg] https://apt.llvm.org/resolute/ llvm-toolchain-resolute-23 main' > /etc/apt/sources.list.d/llvm-23.list; \
    apt-get update; \
    DEBIAN_FRONTEND=noninteractive apt-get install --yes --no-install-recommends llvm-23; \
    rm -rf /var/lib/apt/lists/*
RUN groupadd --gid 10001 barry && useradd --uid 10001 --gid 10001 --create-home --shell /bin/bash barry \
    && install -d -o 10001 -g 10001 /workspace /out
ENV HOME=/home/barry \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    QT_QPA_PLATFORM=offscreen \
    BARRY_PYTHON_LICENSE=/usr/share/doc/python3.14-minimal/copyright \
    BARRY_LLVM_LIPO=/usr/bin/llvm-lipo-23
COPY --chown=10001:10001 . /source/
# Install OS browser libraries using only the maintained locked CLI, in disposable
# administrator storage. The public source and public provisioners stay nonroot.
RUN mkdir /tmp/barry-browser-deps \
    && cp /source/tools/browser/package.json /source/tools/browser/package-lock.json /tmp/barry-browser-deps/ \
    && PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 npm ci --prefix /tmp/barry-browser-deps --ignore-scripts --no-audit --no-fund \
    && node /tmp/barry-browser-deps/node_modules/playwright/cli.js install-deps chromium firefox webkit \
    && rm -rf /tmp/barry-browser-deps /root/.npm /var/lib/apt/lists/*
USER barry
RUN python3.14 /source/tools/check_release.py --export /workspace/project
WORKDIR /workspace/project
RUN python3.14 - "$BUILDARCH" "$TARGETARCH" <<'PY'
import json
from pathlib import Path
import sys
sys.path.insert(0, 'tools')
import build
import check_release
from rust_build_proof import normalize_architecture
expected = {'amd64': ('x86_64', 'linux-x86_64'), 'arm64': ('arm64', 'linux-arm64')}
builder, target = sys.argv[1:]
if builder != target or target not in expected:
    raise SystemExit('Use a native linux/amd64 or linux/arm64 builder')
architecture, host = expected[target]
if normalize_architecture() != architecture or build.host_key() != host:
    raise SystemExit('Observed process differs from required native linux/' + target)
Path('build').mkdir()
with Path('build/container-source-before.json').open('x') as stream:
    json.dump(check_release.source_state(), stream, sort_keys=True)
    stream.write('\n')
PY
RUN python3.14 -m venv .venv

FROM base-common AS base-amd64

FROM base-common AS base-arm64
USER root
RUN apt-get update && apt-get install --yes --no-install-recommends qemu-user \
    && rm -rf /var/lib/apt/lists/*
COPY --from=android-runtime /runtime/ /opt/barry/android-host/runtime/
RUN python3.14 tools/container_admin.py setup-provenance \
    --runtime /opt/barry/android-host/runtime --output /opt/barry/android-host/provenance.json
ENV QEMU_LD_PREFIX=/opt/barry/android-host/runtime \
    BARRY_ANDROID_HOST_PROVENANCE=/opt/barry/android-host/provenance.json
USER barry

FROM base-${TARGETARCH} AS base
ARG BARRY_CI_GOOGLE_MAVEN_MIRROR
# Keep the mirror ID visible to offline Maven when it reads the provisioned repository.
RUN <<'SH'
set -eu
if [ "${BARRY_CI_GOOGLE_MAVEN_MIRROR:-}" = 1 ]; then
    mkdir -p "$HOME/.m2"
    cat > "$HOME/.m2/settings.xml" <<'XML'
<settings>
  <mirrors>
    <mirror>
      <id>google-maven-central</id>
      <url>https://maven-central.storage-download.googleapis.com/maven2/</url>
      <mirrorOf>central</mirrorOf>
    </mirror>
  </mirrors>
</settings>
XML
fi
SH

FROM base AS environment-amd64
ARG TEST_SUITES_JSON
RUN python3.14 tools/container_admin.py run -- \
    .venv/bin/python tools/container_build.py provision --suites-json "$TEST_SUITES_JSON"

FROM base AS environment-arm64
ARG TEST_SUITES_JSON
USER root
RUN --security=insecure python3.14 tools/container_admin.py run -- \
    .venv/bin/python tools/container_build.py provision --suites-json "$TEST_SUITES_JSON"
USER barry

FROM environment-${TARGETARCH} AS environment

# Refresh browser custody on this worker/kernel, never the shared source recipe.
FROM environment AS provision-amd64
RUN python3.14 tools/container_admin.py run -- .venv/bin/python tools/container_build.py refresh

FROM environment AS provision-arm64
USER root
RUN --security=insecure python3.14 tools/container_admin.py run -- .venv/bin/python tools/container_build.py refresh
USER barry

FROM provision-${TARGETARCH} AS provision
ENV CARGO_NET_OFFLINE=true PIP_NO_INDEX=1 npm_config_offline=true

FROM provision AS build-amd64
ARG TEST_SUITES_JSON
ARG SERIAL_BUILD
ARG CI_SNAPSHOT
RUN --network=none env -u SDKROOT -u DEVELOPER_DIR python3.14 tools/container_admin.py run -- \
    .venv/bin/python tools/container_build.py build-and-export --suites-json "$TEST_SUITES_JSON" --output /out/result ${SERIAL_BUILD:+--serial} ${CI_SNAPSHOT:+--snapshot}

FROM provision AS build-arm64
ARG TEST_SUITES_JSON
ARG SERIAL_BUILD
ARG CI_SNAPSHOT
USER root
RUN --network=none --security=insecure env -u SDKROOT -u DEVELOPER_DIR python3.14 tools/container_admin.py run -- \
    .venv/bin/python tools/container_build.py build-and-export --suites-json "$TEST_SUITES_JSON" --output /out/result ${SERIAL_BUILD:+--serial} ${CI_SNAPSHOT:+--snapshot}
USER barry

FROM build-${TARGETARCH} AS build

FROM scratch AS delivery
COPY --from=build /out/result/ /

FROM build AS release
RUN --network=none PYTHONPATH=tools .venv/bin/python - <<'PY'
import os
from pathlib import Path
from docker_distribution import archive_names
from release_version import library_version

if os.environ.get("CI_SNAPSHOT"):
    raise SystemExit("Snapshots are not release artifacts; use --target delivery.")
output = Path('/out/result')
for name in archive_names(library_version(Path.cwd())):
    if not (output / name).is_file():
        raise SystemExit('Release archives were not exported; use --target delivery to retain suite diagnostics.')
PY

FROM scratch AS artifacts
COPY --from=release /out/result/*.tar.zst /
