# syntax=docker/dockerfile:1.7
#
# TrackLedger web image: static SPA plus an /api reverse proxy.
#
# Built for linux/amd64 (Synology DS1621+).

# ---------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------
FROM node:24-alpine AS builder

ARG TRACKLEDGER_VERSION=dev
ARG TRACKLEDGER_BUILD_SHA=""

WORKDIR /build

# `npm ci` installs exactly what the lockfile pins and fails if package.json and
# the lockfile disagree — which is what makes the build reproducible.
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY tsconfig.json vite.config.ts postcss.config.cjs eslint.config.js index.html ./
COPY src ./src

# The version is compiled into the bundle, then compared at runtime against what
# the API reports, so a mismatched two-image deployment is visible on the status
# page (TECHNICAL_ARCHITECTURE.md §3.1).
ENV TRACKLEDGER_VERSION=${TRACKLEDGER_VERSION} \
    TRACKLEDGER_BUILD_SHA=${TRACKLEDGER_BUILD_SHA}

RUN npm run build

# Also written as a file, so the deployed version can be checked with curl
# without loading the SPA.
RUN printf '{"component":"web","version":"%s","build_sha":"%s"}\n' \
      "${TRACKLEDGER_VERSION}" "${TRACKLEDGER_BUILD_SHA}" > dist/version.json

# ---------------------------------------------------------------------------
# Runtime
# ---------------------------------------------------------------------------
FROM nginx:1.29-alpine AS runtime

ARG TRACKLEDGER_VERSION=dev
ARG TRACKLEDGER_BUILD_SHA=""

LABEL org.opencontainers.image.title="TrackLedger web" \
      org.opencontainers.image.description="Self-hosted music library reconciliation — web interface" \
      org.opencontainers.image.source="https://github.com/martynjsimpson/trackLedger" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.version="${TRACKLEDGER_VERSION}" \
      org.opencontainers.image.revision="${TRACKLEDGER_BUILD_SHA}"

COPY nginx.conf /etc/nginx/nginx.conf
COPY --from=builder /build/dist /usr/share/nginx/html

# nginx:alpine ships an unprivileged nginx user at 101. Running as that user with
# a read-only root filesystem is why nginx.conf redirects every writable path
# into /tmp, which Compose mounts as a tmpfs.
USER 101:101

HEALTHCHECK --interval=15s --timeout=4s --start-period=5s --retries=3 \
    CMD ["/bin/sh", "-c", "wget -qO- http://127.0.0.1:8080/healthz >/dev/null || exit 1"]

EXPOSE 8080
