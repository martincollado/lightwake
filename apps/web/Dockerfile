# SPDX-License-Identifier: AGPL-3.0-or-later
# Build from the repository root: docker build -f apps/web/Dockerfile .
# The context needs the root pnpm workspace (apps/web consumes packages/canvas-ui through
# `workspace:*` and its `source` export condition), so it cannot be built from apps/web alone.
# Multi-arch friendly (linux/amd64, linux/arm64): no architecture-specific steps.

ARG PNPM_VERSION=11.3.0

FROM node:26-slim@sha256:0266f6c9d930c7e62881a56f737231ea23fc02b0e96703da0784a09032f71389 AS base
ARG PNPM_VERSION
ENV PNPM_HOME=/pnpm \
    PATH=/pnpm:$PATH \
    CI=true
RUN npm install -g pnpm@${PNPM_VERSION} && npm cache clean --force
WORKDIR /app

# Manifests only, so the dependency layers are cached until a lockfile or package.json changes.
FROM base AS manifests
COPY pnpm-lock.yaml pnpm-workspace.yaml ./
COPY apps/web/package.json ./apps/web/package.json
COPY packages/canvas-ui/package.json ./packages/canvas-ui/package.json

FROM manifests AS build
RUN --mount=type=cache,id=pnpm-store,target=/pnpm/store \
    pnpm install --frozen-lockfile --filter lightwake-web...
COPY apps/web ./apps/web
COPY packages/canvas-ui ./packages/canvas-ui
# Nothing secret is needed to build: configuration is read at runtime (src/lib/config.ts).
RUN pnpm --filter lightwake-web run build

# The Mac runner, served by this image as a PEP 503 index at /runner/simple/ (docs/runner.md):
# `uvx --index https://<host>/runner/simple/ lightwake-local ...` works without PyPI or a git
# remote. The wheel holds no secrets (AGPL code). It is built standalone (--no-sources: the
# workspace source of the dev-only lightwake-domain does not exist here) and stamped with the
# build time as a `.postN` release, because uv caches a wheel by version.
FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS runner-wheels
ENV UV_LINK_MODE=copy
RUN pip install --no-cache-dir uv
WORKDIR /src
COPY apps/local ./local
COPY scripts/build_runner_index.py ./build_runner_index.py
RUN python build_runner_index.py --stamp local/pyproject.toml \
    && uv build --wheel --no-sources --out-dir /wheels ./local \
    && python build_runner_index.py /wheels /out/simple

FROM node:26-slim@sha256:0266f6c9d930c7e62881a56f737231ea23fc02b0e96703da0784a09032f71389 AS runtime
ENV NODE_ENV=production \
    HOST=0.0.0.0 \
    PORT=4321

# Release version (scripts/release.sh passes it; ADR-034). Read at runtime as LIGHTWAKE_VERSION.
ARG APP_VERSION=dev
ENV LIGHTWAKE_VERSION=$APP_VERSION

RUN groupadd --gid 1001 app \
    && useradd --uid 1001 --gid 1001 --no-create-home --shell /usr/sbin/nologin app

WORKDIR /app/apps/web
# No node_modules: astro.config.ts sets `ssr.noExternal: true`, so dist/server bundles better-auth,
# pg, nodemailer, react... and the runtime image is just node + dist (no bare imports remain).
COPY --from=build --chown=1001:1001 /app/apps/web/dist ./dist
COPY --from=runner-wheels --chown=1001:1001 /out/simple ./dist/client/runner/simple
COPY --chown=1001:1001 apps/web/package.json ./package.json

USER 1001:1001
EXPOSE 4321

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD ["node", "-e", "fetch('http://127.0.0.1:4321/healthz').then(r=>process.exit(r.ok?0:1),()=>process.exit(1))"]

CMD ["node", "./dist/server/entry.mjs"]
