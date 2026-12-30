# syntax=docker/dockerfile:1.7
#
# TrackLedger backend image.
#
# One image, several commands: API, workers and the migration task all run from
# this image with different arguments (TECHNICAL_ARCHITECTURE.md §3.1). Only the
# command differs, so there is no chance of the API and a worker disagreeing
# about the schema they were built against.
#
# Built for linux/amd64 (Synology DS1621+). ARM64 comes later, after dependency
# and runtime testing.

# ---------------------------------------------------------------------------
# Builder: resolve dependencies into a self-contained virtualenv
# ---------------------------------------------------------------------------
FROM python:3.13-slim-trixie AS builder

# uv installed from PyPI at a pinned version. An unpinned installer would make
# the image non-reproducible, which defeats the point of committing a lockfile.
# From PyPI rather than a container image, so the build depends on no second
# registry and needs no registry credentials.
ARG UV_VERSION=0.13.10
RUN pip install --no-cache-dir "uv==${UV_VERSION}"

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_NO_CACHE=1

# Same path as the runtime stage: console scripts bake an absolute shebang,
# so a venv built at /build and copied to /app leaves every entry point
# pointing at an interpreter that does not exist.
WORKDIR /app

# Dependencies first, in their own layer, so editing application code does not
# re-resolve the whole dependency tree on every build.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project --no-dev --no-editable

COPY trackledger ./trackledger
COPY README.md ./
# --no-editable: uv installs the workspace project as an editable link by
# default, which points at source the runtime stage does not copy. The
# result is a venv whose entry point raises ModuleNotFoundError. This
# installs the package properly, so the venv is self-contained.
RUN uv sync --locked --no-dev --no-editable

# ---------------------------------------------------------------------------
# keyfinder-cli: musical key. Not in Debian, so compiled here from unmodified,
# checksummed source, which is also shipped in the image. See
# docs/adr/0101-key-comes-from-libkeyfinder-built-by-us-and-run-as-a-separate-program.md
# ---------------------------------------------------------------------------
FROM python:3.13-slim-trixie AS keyfinder

ADD --checksum=sha256:98be5db0e1bebf5891d61f53740d77927a88568ae34b7949ccbbf1663443bd6a \
    https://github.com/mixxxdj/libkeyfinder/archive/a409c7447e9f440a12627ff4a540a43e41b48a55.tar.gz \
    /src/libkeyfinder-2.2.6.tar.gz
ADD --checksum=sha256:8c8085b7628d410ce486860c9f57020a2ec3c21b18ba52c3aa1c719129cbae2a \
    https://github.com/evanpurkhiser/keyfinder-cli/archive/3546595255ce7f4b80d52cb7a5e4e9cc342705a5.tar.gz \
    /src/keyfinder-cli-1.2.0.tar.gz

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        cmake g++ make pkg-config \
        libfftw3-dev libavcodec-dev libavformat-dev libavutil-dev libswresample-dev \
    && rm -rf /var/lib/apt/lists/*

RUN set -eu; \
    mkdir -p /build/libkeyfinder /build/keyfinder-cli; \
    tar -xzf /src/libkeyfinder-2.2.6.tar.gz -C /build/libkeyfinder --strip-components=1; \
    tar -xzf /src/keyfinder-cli-1.2.0.tar.gz -C /build/keyfinder-cli --strip-components=1; \
    cmake -S /build/libkeyfinder -B /build/lib -DCMAKE_BUILD_TYPE=Release \
        -DBUILD_SHARED_LIBS=OFF -DBUILD_TESTING=OFF -DCMAKE_INSTALL_PREFIX=/build/prefix; \
    cmake --build /build/lib --parallel 2 --target install; \
    cmake -S /build/keyfinder-cli -B /build/cli -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_PREFIX_PATH=/build/prefix; \
    cmake --build /build/cli --parallel 2; \
    install -D -s -m 0755 /build/cli/keyfinder-cli /out/usr/local/bin/keyfinder-cli; \
    install -D -m 0644 /build/keyfinder-cli/LICENSE /src/keyfinder-cli-1.2.0.tar.gz \
        -t /out/usr/share/doc/keyfinder-cli; \
    install -D -m 0644 /build/libkeyfinder/LICENSE /src/libkeyfinder-2.2.6.tar.gz \
        -t /out/usr/share/doc/libkeyfinder; \
    echo "1.2.0 (libKeyFinder 2.2.6)" > /out/usr/share/doc/keyfinder-cli/VERSION; \
    /out/usr/local/bin/keyfinder-cli -h

# ---------------------------------------------------------------------------
# Runtime
# ---------------------------------------------------------------------------
FROM python:3.13-slim-trixie AS runtime

ARG TRACKLEDGER_VERSION=0.0.0-dev
ARG TRACKLEDGER_BUILD_SHA=""

LABEL org.opencontainers.image.title="TrackLedger backend" \
      org.opencontainers.image.description="Self-hosted music library reconciliation — API and workers" \
      org.opencontainers.image.source="https://github.com/martynjsimpson/trackLedger" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.version="${TRACKLEDGER_VERSION}" \
      org.opencontainers.image.revision="${TRACKLEDGER_BUILD_SHA}"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH" \
    TRACKLEDGER_BUILD_SHA="${TRACKLEDGER_BUILD_SHA}"

# A fixed, unprivileged UID/GID. Named explicitly rather than left to the base
# image so NAS ACLs can be set against a known value, and so the mapping does
# not drift when the base image changes.
RUN groupadd --system --gid 10001 trackledger \
    && useradd --system --uid 10001 --gid trackledger --home-dir /app --no-create-home trackledger

# Audio decoding and acoustic fingerprinting, for release 0.3's decoded-audio
# comparison and Chromaprint fingerprints. Both are invoked as **separate
# programs**, never linked, and both are optional at runtime: with neither
# installed the image still runs and the mechanisms that need them report
# `unavailable` with the reason. See docs/adr/0016-ffmpeg-and-chromaprint-as-separate-programs.md
# for the licence position — Debian's ffmpeg is built --enable-gpl, and these
# are unmodified Debian packages aggregated into the image, not linked into
# TrackLedger. The SBOM published with each release records the exact versions.
#
# --no-install-recommends matters here: the recommends of these two pull in
# documentation and a long tail of unrelated tooling.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg \
        libchromaprint-tools \
    && rm -rf /var/lib/apt/lists/*

# Links the FFmpeg and FFTW libraries installed above; nothing more is needed.
COPY --from=keyfinder /out/ /

WORKDIR /app
COPY --from=builder --chown=root:root /app/.venv /app/.venv

# The mount points. Created so the container starts cleanly when a volume is not
# supplied, and owned by root so an unprivileged process cannot write to an
# empty, unmounted directory and be misled into thinking storage is working.
RUN mkdir -p /music /assets && chown root:root /music /assets

USER trackledger:trackledger

# The container health check. /health deliberately touches no dependency: a
# liveness probe that fails during a database outage turns a recoverable outage
# into a restart loop. Readiness is a separate endpoint, used by Compose
# dependencies rather than by the restart policy.
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys,os; port=os.environ.get('TRACKLEDGER_API_PORT','8000'); sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{port}/api/v1/health', timeout=4).status == 200 else 1)"]

EXPOSE 8000

ENTRYPOINT ["trackledger"]
CMD ["api"]
