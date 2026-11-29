# syntax=docker/dockerfile:1
# Zoetale studio and public site (M48): Next.js standalone output. Built by
# the release workflow (not included) and run by the production compose file.
# Only NEXT_PUBLIC_* values (and the build-time /api rewrite target) are build arguments:
# nothing secret goes into the image.

FROM node:22.23.5-alpine AS base
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0 \
    NEXT_TELEMETRY_DISABLED=1
RUN corepack enable
WORKDIR /app

FROM base AS deps
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN --mount=type=cache,id=pnpm-store,target=/root/.local/share/pnpm/store \
    pnpm install --frozen-lockfile

FROM base AS build
COPY --from=deps /app/node_modules ./node_modules
COPY . .
ARG NEXT_PUBLIC_API_BASE_URL=/api/v1
ARG NEXT_PUBLIC_SITE_URL=https://example.com
ARG NEXT_PUBLIC_ADMIN_URL=https://admin.example.com
ARG NEXT_PUBLIC_APP_VERSION=dev
# Next.js writes its /api rewrite at build time; in production Traefik sends /api to the API
# before Next.js sees it, so this only matters for a request that reaches Next.js directly.
# The landing's server-side catalog read (lib/public-catalog.ts) uses it at run time too (below).
ARG API_PROXY_TARGET=http://zoetale-api:8000
ENV NEXT_PUBLIC_API_BASE_URL=$NEXT_PUBLIC_API_BASE_URL \
    NEXT_PUBLIC_SITE_URL=$NEXT_PUBLIC_SITE_URL \
    NEXT_PUBLIC_ADMIN_URL=$NEXT_PUBLIC_ADMIN_URL \
    NEXT_PUBLIC_APP_VERSION=$NEXT_PUBLIC_APP_VERSION \
    API_PROXY_TARGET=$API_PROXY_TARGET
RUN pnpm build

FROM node:22.23.5-alpine AS run
WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0 \
    API_PROXY_TARGET=http://zoetale-api:8000
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
COPY --from=build --chown=node:node /app/public ./public
USER node
EXPOSE 3000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=4 \
    CMD wget -q -O /dev/null http://127.0.0.1:3000/ || exit 1
CMD ["node", "server.js"]
