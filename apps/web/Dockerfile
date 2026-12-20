# syntax=docker/dockerfile:1
# Web image (Next.js standalone output). Build context = apps/web:
#   docker build -t controls-web apps/web
# Staging serves web from Vercel; this image is for `make up` and self-hosted installs.

FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM node:22-alpine AS build
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
# Forces `output: "standalone"` without touching next.config.ts (see runbook).
ENV NEXT_PRIVATE_STANDALONE=true
# NEXT_PUBLIC_* values are inlined at build time.
ARG NEXT_PUBLIC_INGEST_URL=http://localhost:8000
ENV NEXT_PUBLIC_INGEST_URL=$NEXT_PUBLIC_INGEST_URL
ARG NEXT_PUBLIC_SUPABASE_URL=
ENV NEXT_PUBLIC_SUPABASE_URL=$NEXT_PUBLIC_SUPABASE_URL
ARG NEXT_PUBLIC_SUPABASE_ANON_KEY=
ENV NEXT_PUBLIC_SUPABASE_ANON_KEY=$NEXT_PUBLIC_SUPABASE_ANON_KEY
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN npm run build

FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
# Brief 295: patched OS packages, and no npm/yarn in the runtime image (it only runs `node server.js`; their bundled
# packages were the image scan's findings).
RUN apk upgrade --no-cache && rm -rf /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/corepack /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack /opt/yarn*
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
COPY --from=build --chown=node:node /app/public ./public
USER node
EXPOSE 3000
HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=5 \
    CMD ["sh", "-c", "wget -qO- http://127.0.0.1:${PORT}/ >/dev/null || exit 1"]
CMD ["node", "server.js"]
