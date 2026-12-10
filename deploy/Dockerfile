# The LOTUS web app and API in one container, for a server where `npm run network:up` runs the
# Fabric network beside it (docs/DEPLOY.md). Build context: the repository root, filtered by
# Dockerfile.dockerignore beside this file, which only BuildKit (docker buildx) reads.
#   docker buildx build -f deploy/Dockerfile -t lotus/web .

# Package manifests only, so the dependency layers are rebuilt only when they change.
FROM node:22.23.4-alpine3.24 AS manifests
WORKDIR /src
COPY . .
RUN find . ! -type d ! -name package.json ! -name package-lock.json -delete && find . -type d -empty -delete

# The web app's bundle, built with development tools the final image leaves out.
FROM node:22.23.4-alpine3.24 AS web
WORKDIR /lotus
COPY --from=manifests /src ./
RUN npm ci --ignore-scripts --no-audit --no-fund --workspace apps/web
COPY . .
RUN npm run build

# The API's runtime packages. They include what the demo seed needs to build proofs (snarkjs).
FROM node:22.23.4-alpine3.24 AS dependencies
WORKDIR /lotus
COPY --from=manifests /src ./
RUN npm ci --omit=dev --ignore-scripts --no-audit --no-fund --workspace apps/api

FROM node:22.23.4-alpine3.24
ENV NODE_ENV=production HOST=0.0.0.0 PORT=8787
WORKDIR /lotus
COPY --from=dependencies /lotus ./
COPY packages packages
COPY apps/api/src apps/api/src
COPY scripts scripts
COPY network/lib/settings.ts network/lib/
COPY deploy/connect-fabric.ts deploy/
COPY --from=web /lotus/apps/web/dist apps/web/dist
# /data holds the persistent volume; .lotus-demo-data receives the demo's patient link file.
RUN mkdir -p /data .lotus-demo-data && chown node:node /data .lotus-demo-data
USER node
EXPOSE 8787
# Healthy once the web server answers. The ledger's own state shows in the app, not here, so a
# Fabric hiccup never takes the site off the proxy.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD node -e "fetch('http://127.0.0.1:8787/api/session').then((r) => process.exit(r.ok ? 0 : 1), () => process.exit(1))"
CMD ["sh", "-c", "node deploy/connect-fabric.ts && exec node apps/api/src/main.ts fabric --web"]
