# Multi-stage frontend Dockerfile.
# dev    — hot-reload dev server (used by docker compose)
# builder — production Next.js build
# runner  — minimal standalone production image

ARG NODE_VERSION=22

# ---- base: Node + pnpm ----
FROM node:${NODE_VERSION}-alpine AS base
# Exact pnpm version = "packageManager" in package.json. --ignore-scripts: no package
# lifecycle scripts run at install time (none of our dependencies need one to build).
RUN npm install -g --ignore-scripts pnpm@9.15.4
ENV NEXT_TELEMETRY_DISABLED=1

# ---- deps: install all dependencies ----
FROM base AS deps
WORKDIR /app
# Exact versions from the lockfile; fails if it's out of date with package.json.
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile --ignore-scripts

# ---- dev: mount source via volume, run next dev ----
FROM base AS dev
WORKDIR /app
# node_modules live in a named volume that outlives the image, so every start brings them in line
# with the lockfile (about two seconds when nothing changed). confirm-modules-purge=false: pnpm replaces
# an outdated node_modules without asking, because there may be no terminal to answer in.
EXPOSE 3000
ENV NODE_ENV=development
# WATCHPACK_POLLING: enable only if hot-reload stops working without it.
# Docker Desktop with VirtioFS supports native filesystem events, so polling
# is usually unnecessary and adds latency to each rebuild.
# ENV WATCHPACK_POLLING=true
CMD ["sh", "-c", "pnpm install --frozen-lockfile --ignore-scripts --config.confirm-modules-purge=false && pnpm dev"]

# ---- builder: production build ----
FROM base AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN pnpm build

# ---- runner: minimal production image ----
FROM node:${NODE_VERSION}-alpine AS runner
WORKDIR /app

ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1

RUN addgroup --system --gid 1001 nodejs \
    && adduser --system --uid 1001 nextjs

COPY --from=builder /app/public ./public
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static

USER nextjs
EXPOSE 3000
ENV PORT=3000
ENV HOSTNAME="0.0.0.0"
CMD ["node", "server.js"]
