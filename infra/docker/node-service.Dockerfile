# syntax=docker/dockerfile:1
# Shared image build for the NestJS target services. Build context: repository root.
#   docker build -f infra/docker/node-service.Dockerfile --build-arg SERVICE=inventory-service .
#
# 1. prune:   turbo keeps only the service and its workspace dependencies (with a pruned lockfile)
# 2. build:   install (cached on the lockfile), compile, then `pnpm deploy` a production-only bundle
# 3. runtime: slim image with the bundle, running as the non-root `node` user

ARG NODE_IMAGE=node:22-bookworm-slim

FROM ${NODE_IMAGE} AS base
ENV PNPM_HOME=/pnpm \
    PATH=/pnpm:$PATH \
    CI=true \
    TURBO_TELEMETRY_DISABLED=1 \
    COREPACK_ENABLE_DOWNLOAD_PROMPT=0
RUN corepack enable
WORKDIR /repo

# ---------------------------------------------------------------- prune
FROM base AS prune
ARG SERVICE
COPY . .
RUN pnpm dlx turbo@2.11.13 prune "@faultline/${SERVICE}" --docker

# ---------------------------------------------------------------- build
FROM base AS build
ARG SERVICE
COPY --from=prune /repo/out/json/ ./
RUN --mount=type=cache,id=pnpm-store,target=/pnpm/store \
    pnpm install --frozen-lockfile
COPY --from=prune /repo/out/full/ ./
COPY tsconfig.node.base.json eslint.node.mjs ./
RUN pnpm turbo run build --filter="@faultline/${SERVICE}..." \
 && pnpm --filter "@faultline/${SERVICE}" deploy --prod /out

# ---------------------------------------------------------------- runtime
FROM ${NODE_IMAGE} AS runtime
ARG SERVICE
ENV NODE_ENV=production \
    SERVICE_NAME=${SERVICE}
WORKDIR /app
COPY --from=build --chown=node:node /out ./
USER node
HEALTHCHECK --interval=10s --timeout=3s --start-period=15s --retries=3 \
  CMD ["node", "-e", "fetch(`http://127.0.0.1:${process.env.PORT}/healthz`).then(r=>process.exit(r.ok?0:1),()=>process.exit(1))"]
# The OTel preload must run before the app so express, pg, ioredis etc. are instrumented.
CMD ["node", "--import", "@faultline/service-kit/otel", "dist/main.js"]
