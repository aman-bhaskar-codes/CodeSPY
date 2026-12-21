# A pinned React starter whose dependencies are installed once, here, from the lockfile.
# Only the first stage reaches the network; the image that results needs none to typecheck,
# test or build, and is run with --network=none.
FROM node:24.22.1-bookworm AS deps
WORKDIR /starter
COPY package.json package-lock.json ./
# Lifecycle scripts stay off: nothing a package ships runs while the image is built.
RUN npm ci --ignore-scripts --no-audit --no-fund

FROM node:24.22.1-bookworm
ENV NODE_ENV=development npm_config_offline=true npm_config_update_notifier=false
WORKDIR /starter
COPY --from=deps /starter/node_modules ./node_modules
COPY package.json package-lock.json index.html tsconfig.json vite.config.ts build.cjs ./
COPY src ./src
USER node
